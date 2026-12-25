"""Applies a human decision to a proposal, in one short transaction.

Lock order is always proposal, then record. Outcomes such as "stale" are
returned rather than raised, because raising would roll back the very row that
records them. The API layer maps outcomes to HTTP after the commit.
"""

import logging
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from qualiguard.clock import Clock
from qualiguard.db import SessionFactory
from qualiguard.domain.rules import MIN_JUSTIFICATION_LENGTH, RequestedChange
from qualiguard.errors import NotFoundError, RuleViolation, UnavailableError
from qualiguard.models import Activity, Proposal, ProposalEvidence, QualityRecord
from qualiguard.services.audit import Actor, record_event
from qualiguard.services.records import assess_against_record, get_record

logger = logging.getLogger(__name__)

Decision = Literal["approve", "reject"]
Outcome = Literal["applied", "rejected", "stale", "already_decided", "blocked"]

LOCK_NOT_AVAILABLE = "55P03"
FIELD_LABELS = {"due_date": "Due date", "owner": "Owner", "status": "Status"}


@dataclass(frozen=True)
class DecisionResult:
    outcome: Outcome
    replayed: bool = False
    code: str | None = None
    message: str | None = None


def decide_proposal(
    sessions: SessionFactory,
    actor: Actor,
    proposal_id: uuid.UUID,
    decision: Decision,
    justification: str | None,
    clock: Clock,
) -> DecisionResult:
    justification = (justification or "").strip() or None
    try:
        with sessions.begin() as session:
            # Never queue behind a stuck transaction for longer than this.
            session.execute(text("SET LOCAL lock_timeout = '5s'"))
            proposal = _lock_proposal(session, actor.workspace_id, proposal_id)
            if proposal.status != "pending":
                result = _stored_outcome(proposal, decision)
            elif decision == "reject":
                result = _reject(session, actor, proposal, justification, clock)
            else:
                result = _approve(session, actor, proposal, justification, clock)
            _record_attempt(session, actor, proposal.record_id, proposal_id, decision, result)
            return result
    except DBAPIError as error:
        _record_failed_attempt(sessions, actor, proposal_id, decision)
        if getattr(error.orig, "sqlstate", None) == LOCK_NOT_AVAILABLE:
            raise UnavailableError(
                "Another decision on this proposal is still running. Try again shortly."
            ) from error
        # A connection lost during COMMIT leaves the outcome unknown, so do not
        # claim that nothing changed. Repeating the same decision is safe.
        raise UnavailableError(
            "The decision could not be confirmed. Reload the proposal, then retry if it is "
            "still pending.",
            code="decision_unconfirmed",
        ) from error


def _lock_proposal(session: Session, workspace_id: uuid.UUID, proposal_id: uuid.UUID) -> Proposal:
    # key_share=True emits FOR NO KEY UPDATE. It still serialises decisions, but
    # lets foreign-key checks through, so auditing a failed attempt cannot block.
    proposal = session.scalar(
        select(Proposal)
        .where(Proposal.workspace_id == workspace_id, Proposal.id == proposal_id)
        .with_for_update(key_share=True)
    )
    if proposal is None:
        raise NotFoundError("Proposal not found.")
    return proposal


def _stored_outcome(proposal: Proposal, decision: Decision) -> DecisionResult:
    """Same decision again returns what happened; the opposite one is a conflict."""
    decided_by_approval = proposal.status in ("applied", "stale")
    if decided_by_approval == (decision == "approve"):
        return DecisionResult(outcome=proposal.status, replayed=True)
    return DecisionResult(
        outcome="already_decided",
        code="already_decided",
        message=f"This proposal is already {proposal.status}.",
    )


def _reject(
    session: Session, actor: Actor, proposal: Proposal, justification: str | None, clock: Clock
) -> DecisionResult:
    _mark_decided(proposal, actor, "rejected", justification, clock)
    record_event(
        session,
        actor,
        "PROPOSAL_REJECTED",
        record_id=proposal.record_id,
        proposal_id=proposal.id,
        data={"justification": justification},
    )
    return DecisionResult(outcome="rejected")


def _approve(
    session: Session, actor: Actor, proposal: Proposal, justification: str | None, clock: Clock
) -> DecisionResult:
    record = get_record(session, actor.workspace_id, proposal.record_id)
    if record.version != proposal.base_version:
        return _mark_stale(session, actor, proposal, record.version, clock)

    change = RequestedChange.from_values(
        {name: values["after"] for name, values in proposal.changes.items()}
    )
    try:
        _recheck_rules(session, proposal, record, change, justification, clock)
    except RuleViolation as violation:
        # Still pending: the reviewer can add a justification or reject it.
        return DecisionResult(outcome="blocked", code=violation.code, message=violation.message)

    new_version = _update_if_unchanged(session, proposal, change, clock)
    if new_version is None:  # another approval committed after our read
        current = session.scalar(
            select(QualityRecord.version).where(QualityRecord.id == proposal.record_id)
        )
        return _mark_stale(session, actor, proposal, current, clock)

    _mark_decided(proposal, actor, "applied", justification, clock)
    proposal.resulting_version = new_version
    _add_change_history(session, actor, proposal, clock)
    record_event(
        session,
        actor,
        "PROPOSAL_APPLIED",
        record_id=proposal.record_id,
        proposal_id=proposal.id,
        data={
            "changes": proposal.changes,
            "version_before": proposal.base_version,
            "version_after": new_version,
            "justification": justification,
        },
    )
    return DecisionResult(outcome="applied")


def _recheck_rules(
    session: Session,
    proposal: Proposal,
    record: QualityRecord,
    change: RequestedChange,
    justification: str | None,
    clock: Clock,
) -> None:
    evidence_ids = session.scalars(
        select(ProposalEvidence.activity_id).where(ProposalEvidence.proposal_id == proposal.id)
    ).all()
    assessment = assess_against_record(
        session, record, change, evidence_ids, clock.business_date()
    )
    if assessment.requires_justification and len(justification or "") < MIN_JUSTIFICATION_LENGTH:
        raise RuleViolation(
            "This change needs a written justification of at least "
            f"{MIN_JUSTIFICATION_LENGTH} characters.",
            code="justification_required",
        )


def _update_if_unchanged(
    session: Session, proposal: Proposal, change: RequestedChange, clock: Clock
) -> int | None:
    """Compare-and-set on version. Returns the new version, or None if we lost a race."""
    now = clock.now()
    values: dict[str, Any] = {"version": QualityRecord.version + 1, "updated_at": now}
    if change.due_date is not None:
        values["due_date"] = change.due_date
    if change.owner is not None:
        values["owner"] = change.owner
    if change.status is not None:
        values["status"] = change.status
        if change.status == "closed":
            values["closed_at"] = now
    return session.scalar(
        update(QualityRecord)
        .where(
            QualityRecord.workspace_id == proposal.workspace_id,
            QualityRecord.id == proposal.record_id,
            QualityRecord.version == proposal.base_version,
        )
        .values(values)
        .returning(QualityRecord.version)
        .execution_options(synchronize_session=False)
    )


def _mark_stale(
    session: Session, actor: Actor, proposal: Proposal, current_version: int, clock: Clock
) -> DecisionResult:
    _mark_decided(proposal, actor, "stale", None, clock)
    proposal.conflicting_version = current_version
    record_event(
        session,
        actor,
        "PROPOSAL_STALE",
        record_id=proposal.record_id,
        proposal_id=proposal.id,
        data={"base_version": proposal.base_version, "current_version": current_version},
    )
    return DecisionResult(outcome="stale")


def _mark_decided(
    proposal: Proposal, actor: Actor, status: str, justification: str | None, clock: Clock
) -> None:
    proposal.status = status
    proposal.decided_by = actor.user_id
    proposal.decided_at = clock.now()
    proposal.decision_justification = justification


def _add_change_history(session: Session, actor: Actor, proposal: Proposal, clock: Clock) -> None:
    for name, values in proposal.changes.items():
        session.add(
            Activity(
                workspace_id=proposal.workspace_id,
                record_id=proposal.record_id,
                occurred_at=clock.now(),
                author=actor.display_name,
                kind=f"{name}_change",
                body=f"{FIELD_LABELS[name]} changed by approved proposal. Reason: "
                f"{proposal.reason}",
                old_value=values["before"],
                new_value=values["after"],
                proposal_id=proposal.id,
            )
        )


def _record_attempt(
    session: Session,
    actor: Actor,
    record_id: uuid.UUID | None,
    proposal_id: uuid.UUID,
    decision: Decision,
    result: DecisionResult,
) -> None:
    record_event(
        session,
        actor,
        "DECISION_ATTEMPTED",
        record_id=record_id,
        proposal_id=proposal_id,
        data={
            "decision": decision,
            "outcome": result.outcome,
            "replayed": result.replayed,
            "code": result.code,
        },
    )


def _record_failed_attempt(
    sessions: SessionFactory, actor: Actor, proposal_id: uuid.UUID, decision: Decision
) -> None:
    """The main transaction rolled back, so the failure needs its own transaction."""
    try:
        with sessions.begin() as session:
            session.execute(text("SET LOCAL lock_timeout = '2s'"))
            record_event(
                session,
                actor,
                "DECISION_ATTEMPTED",
                proposal_id=proposal_id,
                data={"decision": decision, "outcome": "error"},
            )
    except DBAPIError:
        logger.exception("Could not audit failed decision on proposal %s", proposal_id)
