import uuid
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Query

from qualiguard.api.deps import Context, CurrentUser
from qualiguard.api.schemas import ActivityView, RecordDetail, RecordPage, RecordView
from qualiguard.domain.rules import is_overdue
from qualiguard.models import QualityRecord
from qualiguard.services import records

router = APIRouter(prefix="/api/records", tags=["records"])

RecordType = Literal["corrective_action", "nonconformance", "supplier_issue", "audit_finding"]


def record_view(record: QualityRecord, business_date: date) -> RecordView:
    view = RecordView.model_validate(record)
    view.is_overdue = is_overdue(record.status, record.due_date, business_date)
    return view


@router.get("")
def list_records(
    identity: CurrentUser,
    context: Context,
    overdue: bool = False,
    record_type: RecordType | None = None,
    search: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RecordPage:
    today = context.clock.business_date()
    with context.sessions() as session:
        rows, total = records.list_records(
            session,
            identity.workspace_id,
            business_date=today,
            overdue_only=overdue,
            record_type=record_type,
            search=search,
            limit=limit,
            offset=offset,
        )
        return RecordPage(items=[record_view(row, today) for row in rows], total=total)


@router.get("/{record_id}")
def get_record(record_id: uuid.UUID, identity: CurrentUser, context: Context) -> RecordDetail:
    with context.sessions() as session:
        record = records.get_record(session, identity.workspace_id, record_id)
        activities = records.list_activities(session, identity.workspace_id, record_id)
        return RecordDetail(
            record=record_view(record, context.clock.business_date()),
            description=record.description,
            activities=[ActivityView.model_validate(item) for item in activities],
        )
