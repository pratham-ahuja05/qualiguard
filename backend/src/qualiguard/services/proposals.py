"""The single path that creates proposals: fixtures now, the MCP service in Phase 2.

It runs on the qg_mcp role, which can insert a pending proposal but cannot
change a quality record or decide anything.
"""

import hashlib
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from qualiguard.clock import Clock
from qualiguard.db import SessionFactory
from qualiguard.domain.rules import RequestedChange
from qualiguard.errors import ConflictError, NotFoundError, RuleViolation
from qualiguard.models import Operation, Proposal, ProposalEvidence, QualityRecord
from qualiguard.services.audit import Actor, record_event
from qualiguard.services.records import assess_against_record, get_record

MAX_REASON_LENGTH = 2000


@dataclass(frozen=True)
class ProposalRequest:
    record_id: uuid.UUID
    observed_version: int
    change: RequestedChange
    reason: str
    evidence_ids: Sequence[uuid.UUID] = field(default_factory=tuple)

    def fingerprint(self) -> str:
        """Same meaning, same hash: key order, evidence order and padding are ignored."""
        canonical = json.dumps(
            {
                "record_id": str(self.record_id),
                "observed_version": self.observed_version,
                "change": self.change.values(),
                "reason": self.reason.strip(),
                "evidence": sorted({str(item) for item in self.evidence_ids}),
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode()).hexdigest()


def issue_operation(sessions: SessionFactory, actor: Actor) -> uuid.UUID:
    """Commit a server-owned key before the work it protects is attempted."""
    with sessions.begin() as session:
        operation = Operation(
            workspace_id=actor.workspace_id, action="propose_update", run_id=actor.run_id
        )
        session.add(operation)
        session.flush()
        return operation.id


def create_proposal(
    sessions: SessionFactory,
    actor: Actor,
    operation_id: uuid.UUID,
    request: ProposalRequest,
    *,
    origin: str,
    clock: Clock,
    notes: Sequence[str] = (),
) -> uuid.UUID:
    """Create a pending proposal, or return the one this operation already created.

    `notes` are trusted remarks for the reviewer, shown before the risk warnings.
    """
    fingerprint = request.fingerprint()
    with sessions.begin() as session:
        # Checked first: a late retry must succeed even if the record has since moved on.
        existing = _find_by_operation(session, actor.workspace_id, operation_id)
        if existing is not None:
            return _same_request_or_conflict(existing, fingerprint)
        _require_issued_operation(session, actor, operation_id)

        record = get_record(session, actor.workspace_id, request.record_id)
        if record.version != request.observed_version:
            raise ConflictError(
                "The record changed after it was read. Read it again before proposing.",
                code="stale_observation",
                details={"observed": request.observed_version, "current": record.version},
            )
        reason = request.reason.strip()
        if not reason or len(reason) > MAX_REASON_LENGTH:
            raise RuleViolation("A reason of 1 to 2000 characters is required.",
                                code="reason_required")
        assessment = assess_against_record(
            session, record, request.change, request.evidence_ids, clock.business_date()
        )

        # If a concurrent retry holds this key, PostgreSQL waits for it to finish here.
        proposal_id = session.scalar(
            pg_insert(Proposal)
            .values(
                workspace_id=actor.workspace_id,
                record_id=record.id,
                origin=origin,
                operation_id=operation_id,
                request_fingerprint=fingerprint,
                base_version=record.version,
                before_snapshot=_snapshot(record),
                changes=_diff(record, request.change),
                reason=reason,
                warnings=[*notes, *assessment.warnings],
                requires_justification=assessment.requires_justification,
                created_by=actor.user_id,
                run_id=actor.run_id,
                tool_call_id=actor.tool_call_id,
                correlation_id=actor.correlation_id,
            )
            .on_conflict_do_nothing(constraint="uq_proposals_operation")
            .returning(Proposal.id)
        )
        if proposal_id is None:
            winner = _find_by_operation(session, actor.workspace_id, operation_id)
            if winner is None:  # unreachable while proposals cannot be deleted
                raise ConflictError("The proposal could not be confirmed. Retry the operation.")
            return _same_request_or_conflict(winner, fingerprint)

        evidence = [
            {
                "workspace_id": actor.workspace_id,
                "proposal_id": proposal_id,
                "record_id": record.id,
                "activity_id": activity_id,
            }
            for activity_id in sorted(set(request.evidence_ids))
        ]
        if evidence:
            session.connection().execute(insert(ProposalEvidence), evidence)
        record_event(
            session,
            actor,
            "PROPOSAL_CREATED",
            record_id=record.id,
            proposal_id=proposal_id,
            data={
                "origin": origin,
                "operation_id": str(operation_id),
                "base_version": record.version,
                "changes": _diff(record, request.change),
            },
        )
        return proposal_id


def _find_by_operation(
    session: Session, workspace_id: uuid.UUID, operation_id: uuid.UUID
) -> Proposal | None:
    return session.scalar(
        select(Proposal).where(
            Proposal.workspace_id == workspace_id, Proposal.operation_id == operation_id
        )
    )


def _same_request_or_conflict(existing: Proposal, fingerprint: str) -> uuid.UUID:
    if existing.request_fingerprint != fingerprint:
        raise ConflictError(
            "This operation key was already used for a different proposal.",
            code="operation_key_reused",
        )
    return existing.id


def _require_issued_operation(session: Session, actor: Actor, operation_id: uuid.UUID) -> None:
    """The key must have been issued for this workspace and this exact run."""
    issued = session.scalar(
        select(Operation.id).where(
            Operation.workspace_id == actor.workspace_id,
            Operation.id == operation_id,
            Operation.run_id.is_not_distinct_from(actor.run_id),
        )
    )
    if issued is None:
        raise NotFoundError("Unknown operation key.", code="unknown_operation")


def _snapshot(record: QualityRecord) -> dict[str, str]:
    return {
        "record_number": record.record_number,
        "title": record.title,
        "priority": record.priority,
        "status": record.status,
        "owner": record.owner,
        "due_date": record.due_date.isoformat(),
    }


def _diff(record: QualityRecord, change: RequestedChange) -> dict[str, dict[str, str]]:
    """Before-values come from PostgreSQL, never from the requester."""
    before = _snapshot(record)
    return {
        name: {"before": before[name], "after": after} for name, after in change.values().items()
    }
