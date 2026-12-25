import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from sqlalchemy import select

from qualiguard.api.deps import Context, CurrentUser, VerifiedActor
from qualiguard.api.routes.records import record_view
from qualiguard.api.schemas import (
    ActivityView,
    AuditEventView,
    DecisionRequest,
    DecisionView,
    ProposalDetail,
    ProposalView,
)
from qualiguard.errors import ConflictError, NotFoundError, RuleViolation
from qualiguard.models import Activity, AuditEvent, Proposal, ProposalEvidence
from qualiguard.services.decisions import decide_proposal
from qualiguard.services.records import get_record

router = APIRouter(prefix="/api/proposals", tags=["proposals"])


@router.get("")
def list_proposals(
    identity: CurrentUser,
    context: Context,
    status: Literal["pending", "applied", "rejected", "stale"] | None = None,
    run_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[ProposalView]:
    query = select(Proposal).where(Proposal.workspace_id == identity.workspace_id)
    if status:
        query = query.where(Proposal.status == status)
    if run_id:
        query = query.where(Proposal.run_id == run_id)
    with context.sessions() as session:
        rows = session.scalars(query.order_by(Proposal.created_at.desc()).limit(limit))
        return [ProposalView.model_validate(row) for row in rows]


@router.get("/{proposal_id}")
def get_proposal(proposal_id: uuid.UUID, identity: CurrentUser, context: Context) -> ProposalDetail:
    workspace_id = identity.workspace_id
    with context.sessions() as session:
        proposal = session.scalar(
            select(Proposal).where(
                Proposal.workspace_id == workspace_id, Proposal.id == proposal_id
            )
        )
        if proposal is None:
            raise NotFoundError("Proposal not found.")
        record = get_record(session, workspace_id, proposal.record_id)
        evidence = session.scalars(
            select(Activity)
            .join(ProposalEvidence, ProposalEvidence.activity_id == Activity.id)
            .where(ProposalEvidence.proposal_id == proposal_id)
            .order_by(Activity.occurred_at)
        )
        audit = session.scalars(
            select(AuditEvent)
            .where(AuditEvent.workspace_id == workspace_id, AuditEvent.proposal_id == proposal_id)
            .order_by(AuditEvent.id)
        )
        return ProposalDetail(
            proposal=ProposalView.model_validate(proposal),
            current=record_view(record, context.clock.business_date()),
            evidence=[ActivityView.model_validate(item) for item in evidence],
            audit=[AuditEventView.model_validate(item) for item in audit],
        )


@router.post("/{proposal_id}/decision")
def decide(
    proposal_id: uuid.UUID, body: DecisionRequest, actor: VerifiedActor, context: Context
) -> DecisionView:
    result = decide_proposal(
        context.sessions, actor, proposal_id, body.decision, body.justification, context.clock
    )
    # The transaction has committed by now, so raising cannot undo a stored outcome.
    if result.outcome == "stale":
        raise ConflictError(
            "The record changed after this proposal was written. Nothing was overwritten.",
            code="proposal_stale",
        )
    if result.outcome == "already_decided":
        raise ConflictError(result.message or "Already decided.", code=result.code)
    if result.outcome == "blocked":
        raise RuleViolation(result.message or "Not allowed.", code=result.code)
    return DecisionView(outcome=result.outcome, replayed=result.replayed)
