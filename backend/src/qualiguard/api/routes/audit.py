"""Read-only history, rebuilt from saved rows. Nothing here calls a model or a tool."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import or_, select

from qualiguard.api.deps import Context, CurrentUser
from qualiguard.api.schemas import (
    AuditEntry,
    AuditEventView,
    ProposalView,
    RecordChange,
    RunAudit,
    RunEventView,
    RunView,
)
from qualiguard.models import Activity, AuditEvent, Proposal, QualityRecord, RunEvent
from qualiguard.services.runs import get_run

router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("")
def list_events(
    identity: CurrentUser,
    context: Context,
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[AuditEntry]:
    """Newest first. Pass the last ID as `before` for the next page."""
    query = _entries().where(AuditEvent.workspace_id == identity.workspace_id)
    if before is not None:
        query = query.where(AuditEvent.id < before)
    with context.sessions() as session:
        return _views(session.execute(query.order_by(AuditEvent.id.desc()).limit(limit)))


@router.get("/runs/{run_id}")
def reconstruct_run(run_id: uuid.UUID, identity: CurrentUser, context: Context) -> RunAudit:
    workspace_id = identity.workspace_id
    with context.sessions() as session:
        run = get_run(session, workspace_id, run_id)
        events = session.scalars(
            select(RunEvent).where(RunEvent.run_id == run_id).order_by(RunEvent.seq)
        ).all()
        proposals = session.scalars(
            select(Proposal)
            .where(Proposal.workspace_id == workspace_id, Proposal.run_id == run_id)
            .order_by(Proposal.created_at, Proposal.id)
        ).all()
        ids = [proposal.id for proposal in proposals]
        audit = session.execute(
            _entries()
            .where(
                AuditEvent.workspace_id == workspace_id,
                # Decisions come later and belong to the proposal, not to the run.
                or_(AuditEvent.run_id == run_id, AuditEvent.proposal_id.in_(ids)),
            )
            .order_by(AuditEvent.id)
        )
        changes = session.execute(
            select(Activity, QualityRecord.record_number)
            .join(QualityRecord, QualityRecord.id == Activity.record_id)
            .where(Activity.workspace_id == workspace_id, Activity.proposal_id.in_(ids))
            .order_by(Activity.occurred_at, Activity.id)
        )
        return RunAudit(
            run=RunView.model_validate(run),
            events=[RunEventView.model_validate(event) for event in events],
            proposals=[ProposalView.model_validate(proposal) for proposal in proposals],
            audit=_views(audit),
            changes=[
                RecordChange(record_number=number, kind=item.kind, author=item.author,
                             occurred_at=item.occurred_at, old_value=item.old_value,
                             new_value=item.new_value)
                for item, number in changes
            ],
        )


def _entries():
    return select(AuditEvent, QualityRecord.record_number).outerjoin(
        QualityRecord, QualityRecord.id == AuditEvent.record_id
    )


def _views(rows) -> list[AuditEntry]:
    return [
        AuditEntry(**AuditEventView.model_validate(event).model_dump(), record_number=number)
        for event, number in rows
    ]
