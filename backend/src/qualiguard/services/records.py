"""Workspace-scoped reads. Every query filters by workspace_id."""

import uuid
from collections.abc import Sequence
from datetime import date

from sqlalchemy import Date, cast, func, select
from sqlalchemy.orm import Session

from qualiguard.domain.rules import (
    TERMINAL_STATUSES,
    Assessment,
    RecordState,
    RequestedChange,
    assess_change,
)
from qualiguard.errors import NotFoundError, RuleViolation
from qualiguard.models import Activity, QualityRecord, TeamMember


def get_record(session: Session, workspace_id: uuid.UUID, record_id: uuid.UUID) -> QualityRecord:
    record = session.scalar(
        select(QualityRecord).where(
            QualityRecord.workspace_id == workspace_id, QualityRecord.id == record_id
        )
    )
    if record is None:
        raise NotFoundError("Record not found.")
    return record


def list_records(
    session: Session,
    workspace_id: uuid.UUID,
    *,
    business_date: date,
    overdue_only: bool = False,
    record_type: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    owner: str | None = None,
    search: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[Sequence[QualityRecord], int]:
    query = select(QualityRecord).where(QualityRecord.workspace_id == workspace_id)
    if overdue_only:
        query = query.where(
            QualityRecord.status.not_in(TERMINAL_STATUSES), QualityRecord.due_date < business_date
        )
    if record_type:
        query = query.where(QualityRecord.record_type == record_type)
    if status:
        query = query.where(QualityRecord.status == status)
    if priority:
        query = query.where(QualityRecord.priority == priority)
    if owner:
        query = query.where(QualityRecord.owner == owner)
    if search:
        query = query.where(
            QualityRecord.title.icontains(search, autoescape=True)
            | QualityRecord.record_number.icontains(search, autoescape=True)
        )
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    page = query.order_by(QualityRecord.due_date, QualityRecord.record_number)
    return session.scalars(page.limit(limit).offset(offset)).all(), total


def list_owners(session: Session, workspace_id: uuid.UUID) -> Sequence[str]:
    return session.scalars(
        select(TeamMember.name).where(TeamMember.workspace_id == workspace_id)
        .order_by(TeamMember.name)
    ).all()


def get_records_by_number(
    session: Session, workspace_id: uuid.UUID, numbers: Sequence[str]
) -> Sequence[QualityRecord]:
    return session.scalars(
        select(QualityRecord)
        .where(
            QualityRecord.workspace_id == workspace_id, QualityRecord.record_number.in_(numbers)
        )
        .order_by(QualityRecord.record_number)
    ).all()


def search_activities(
    session: Session,
    workspace_id: uuid.UUID,
    record_ids: Sequence[uuid.UUID],
    *,
    kinds: Sequence[str] = (),
    search: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[Sequence[Activity], int]:
    query = select(Activity).where(
        Activity.workspace_id == workspace_id, Activity.record_id.in_(record_ids)
    )
    if kinds:
        query = query.where(Activity.kind.in_(kinds))
    if search:
        query = query.where(Activity.body.icontains(search, autoescape=True))
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    page = query.order_by(Activity.record_id, Activity.occurred_at, Activity.id)
    return session.scalars(page.limit(limit).offset(offset)).all(), total


def list_activities(
    session: Session, workspace_id: uuid.UUID, record_id: uuid.UUID
) -> Sequence[Activity]:
    return session.scalars(
        select(Activity)
        .where(Activity.workspace_id == workspace_id, Activity.record_id == record_id)
        .order_by(Activity.occurred_at.desc(), Activity.id)
    ).all()


def count_extensions(session: Session, workspace_id: uuid.UUID, record_id: uuid.UUID) -> int:
    """How often the deadline moved later, computed from recorded history."""
    return session.scalar(
        select(func.count()).where(
            Activity.workspace_id == workspace_id,
            Activity.record_id == record_id,
            Activity.kind == "due_date_change",
            cast(Activity.new_value, Date) > cast(Activity.old_value, Date),
        )
    ) or 0


def assess_against_record(
    session: Session,
    record: QualityRecord,
    change: RequestedChange,
    evidence_ids: Sequence[uuid.UUID],
    business_date: date,
) -> Assessment:
    """Load what the rules need, then apply them."""
    kinds = session.scalars(
        select(Activity.kind).where(
            Activity.workspace_id == record.workspace_id,
            Activity.record_id == record.id,
            Activity.id.in_(evidence_ids),
        )
    ).all()
    if len(kinds) != len(set(evidence_ids)):
        raise RuleViolation(
            "Linked evidence does not belong to this record.", code="invalid_evidence"
        )
    team = session.scalars(
        select(TeamMember.name).where(TeamMember.workspace_id == record.workspace_id)
    ).all()
    return assess_change(
        RecordState(record.status, record.owner, record.due_date, record.priority),
        change,
        business_date=business_date,
        previous_extensions=count_extensions(session, record.workspace_id, record.id),
        team=team,
        evidence_kinds=kinds,
    )
