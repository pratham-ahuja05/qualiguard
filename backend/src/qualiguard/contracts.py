"""Typed tool results. The MCP service produces them and the agent validates them."""

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

TOOL_NAMES = frozenset({"search_records", "get_record", "search_activity", "propose_update"})
OPERATION_META_KEY = "qualiguard/operation_id"
CALL_META_KEY = "qualiguard/call_id"

RecordType = Literal["corrective_action", "nonconformance", "supplier_issue", "audit_finding"]
Status = Literal["open", "in_progress", "pending_verification", "closed", "cancelled"]
Priority = Literal["low", "medium", "high", "critical"]
ActivityKind = Literal[
    "created", "note", "status_change", "due_date_change", "owner_change", "closure_evidence"
]
RecordNumber = Annotated[str, Field(pattern=r"^[A-Z]{2}-\d{4}$", examples=["CA-1001"])]


class RecordSummary(BaseModel):
    record_number: str
    title: str
    record_type: RecordType
    status: Status
    priority: Priority
    owner: str
    due_date: date
    is_overdue: bool
    version: int


class RecordDetails(RecordSummary):
    description: str
    previous_extensions: int


class SearchRecordsResult(BaseModel):
    business_date: date
    records: list[RecordSummary]
    total: int
    next_offset: int | None = Field(description="Pass as offset for more. Null means complete.")


class GetRecordResult(BaseModel):
    records: list[RecordDetails]
    not_found: list[str]


class ActivityEntry(BaseModel):
    activity_id: uuid.UUID
    record_number: str
    occurred_at: datetime
    author: str
    kind: ActivityKind
    text: str
    old_value: str | None
    new_value: str | None


class SearchActivityResult(BaseModel):
    entries: list[ActivityEntry]
    total: int
    next_offset: int | None = Field(description="Pass as offset for more. Null means complete.")
    not_found: list[str]


class ProposedChanges(BaseModel):
    """Only the fields to change."""

    model_config = ConfigDict(extra="forbid")
    due_date: date | None = None
    owner: str | None = Field(default=None, max_length=100)
    status: Status | None = None


class ProposeUpdateResult(BaseModel):
    proposal_id: uuid.UUID
    record_number: str
    status: Literal["pending"] = "pending"
    message: str = "Saved for human review. The record has NOT been changed."
