"""Request and response shapes. Requests reject unknown fields."""

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class View(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LoginRequest(StrictRequest):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)


class DecisionRequest(StrictRequest):
    """Deliberately has no field values: a reviewer decides on what was stored."""

    decision: Literal["approve", "reject"]
    justification: str | None = Field(default=None, max_length=1000)


class SessionView(BaseModel):
    username: str
    display_name: str
    csrf_token: str
    business_date: date
    fixtures_enabled: bool


class RecordView(View):
    id: uuid.UUID
    record_number: str
    record_type: str
    title: str
    status: str
    priority: str
    owner: str
    due_date: date
    version: int
    is_overdue: bool = False


class RecordPage(BaseModel):
    items: list[RecordView]
    total: int


class ActivityView(View):
    id: uuid.UUID
    occurred_at: datetime
    author: str
    kind: str
    body: str
    old_value: str | None
    new_value: str | None


class RecordDetail(BaseModel):
    record: RecordView
    description: str
    activities: list[ActivityView]


class ProposalView(View):
    id: uuid.UUID
    record_id: uuid.UUID
    origin: str
    base_version: int
    before_snapshot: dict[str, Any]
    changes: dict[str, Any]
    reason: str
    warnings: list[str]
    requires_justification: bool
    status: str
    created_at: datetime
    decided_at: datetime | None
    run_id: uuid.UUID | None
    decision_justification: str | None
    resulting_version: int | None
    conflicting_version: int | None


class AuditEventView(View):
    id: int
    occurred_at: datetime
    event_type: str
    db_role: str
    correlation_id: uuid.UUID
    data: dict[str, Any]


class ProposalDetail(BaseModel):
    proposal: ProposalView
    current: RecordView
    evidence: list[ActivityView]
    audit: list[AuditEventView]


class DecisionView(BaseModel):
    outcome: Literal["applied", "rejected"]
    replayed: bool


class FixtureScenario(BaseModel):
    key: str
    label: str


class FixtureResult(BaseModel):
    proposal_ids: list[uuid.UUID]


class RunRequestBody(StrictRequest):
    message: str = Field(min_length=1, max_length=2000)
    # Made by the browser once per question, so a resend returns the same run.
    request_key: uuid.UUID
    continues_run_id: uuid.UUID | None = None


class RunView(View):
    id: uuid.UUID
    request_text: str
    continues_run_id: uuid.UUID | None
    status: str
    model_label: str
    answer: dict[str, Any] | None
    outcome_code: str | None
    outcome_message: str | None
    created_at: datetime
    finished_at: datetime | None


class RunDetail(BaseModel):
    run: RunView
    proposals: list[ProposalView]


class RunEventView(View):
    seq: int
    event_type: str
    data: dict[str, Any]
    created_at: datetime


class RunEvents(BaseModel):
    events: list[RunEventView]
    finished: bool


class UsageView(BaseModel):
    model_label: str
    model_is_live: bool
    runs_used: int
    runs_limit: int
    demo_available: bool
