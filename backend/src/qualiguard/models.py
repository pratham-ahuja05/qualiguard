"""ORM mappings. Constraints and grants live in the migration, the source of truth."""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, FetchedValue, ForeignKey, Identity, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    type_annotation_map = {  # noqa: RUF012
        str: Text,
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
        list[str]: JSONB,
    }


def generated() -> Any:
    """A column whose value PostgreSQL supplies through its DEFAULT."""
    return mapped_column(server_default=FetchedValue())


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=FetchedValue())
    username: Mapped[str]
    display_name: Mapped[str]
    password_hash: Mapped[str]
    created_at: Mapped[datetime] = generated()


class Workspace(Base):
    __tablename__ = "workspaces"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=FetchedValue())
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    visitor_token_hash: Mapped[str]
    seed_date: Mapped[date]
    created_at: Mapped[datetime] = generated()


class LoginSession(Base):
    __tablename__ = "sessions"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=FetchedValue())
    token_hash: Mapped[str]
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id"))
    created_at: Mapped[datetime] = generated()
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]


class TeamMember(Base):
    __tablename__ = "team_members"
    workspace_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(primary_key=True)
    job_title: Mapped[str]


class QualityRecord(Base):
    __tablename__ = "quality_records"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=FetchedValue())
    workspace_id: Mapped[uuid.UUID]
    record_number: Mapped[str]
    record_type: Mapped[str]
    title: Mapped[str]
    description: Mapped[str]
    status: Mapped[str]
    priority: Mapped[str]
    owner: Mapped[str]
    due_date: Mapped[date]
    version: Mapped[int] = generated()
    opened_at: Mapped[datetime]
    closed_at: Mapped[datetime | None]
    updated_at: Mapped[datetime] = generated()


class Activity(Base):
    __tablename__ = "activities"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=FetchedValue())
    workspace_id: Mapped[uuid.UUID]
    record_id: Mapped[uuid.UUID]
    occurred_at: Mapped[datetime]
    author: Mapped[str]
    kind: Mapped[str]
    body: Mapped[str]
    old_value: Mapped[str | None]
    new_value: Mapped[str | None]
    proposal_id: Mapped[uuid.UUID | None]


class AgentRun(Base):
    __tablename__ = "agent_runs"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=FetchedValue())
    workspace_id: Mapped[uuid.UUID]
    requested_by: Mapped[uuid.UUID]
    request_text: Mapped[str]
    request_key: Mapped[uuid.UUID]
    continues_run_id: Mapped[uuid.UUID | None]
    intent: Mapped[dict[str, Any]]
    model_label: Mapped[str]
    status: Mapped[str] = generated()
    next_seq: Mapped[int] = generated()
    lease_expires_at: Mapped[datetime] = generated()
    answer: Mapped[dict[str, Any] | None]
    outcome_code: Mapped[str | None]
    outcome_message: Mapped[str | None]
    created_at: Mapped[datetime] = generated()
    finished_at: Mapped[datetime | None]


class RunEvent(Base):
    __tablename__ = "run_events"
    run_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    seq: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    event_type: Mapped[str]
    data: Mapped[dict[str, Any]] = generated()
    created_at: Mapped[datetime] = generated()


class Operation(Base):
    __tablename__ = "operations"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=FetchedValue())
    workspace_id: Mapped[uuid.UUID]
    action: Mapped[str]
    run_id: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = generated()


class Proposal(Base):
    __tablename__ = "proposals"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=FetchedValue())
    workspace_id: Mapped[uuid.UUID]
    record_id: Mapped[uuid.UUID]
    origin: Mapped[str]
    operation_id: Mapped[uuid.UUID]
    request_fingerprint: Mapped[str]
    base_version: Mapped[int]
    before_snapshot: Mapped[dict[str, Any]]
    changes: Mapped[dict[str, Any]]
    reason: Mapped[str]
    warnings: Mapped[list[str]]
    requires_justification: Mapped[bool]
    created_by: Mapped[uuid.UUID]
    run_id: Mapped[uuid.UUID | None]
    tool_call_id: Mapped[str | None]
    correlation_id: Mapped[uuid.UUID]
    created_at: Mapped[datetime] = generated()
    status: Mapped[str] = generated()
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]
    decision_justification: Mapped[str | None]
    resulting_version: Mapped[int | None]
    conflicting_version: Mapped[int | None]


class ProposalEvidence(Base):
    __tablename__ = "proposal_evidence"
    workspace_id: Mapped[uuid.UUID]
    proposal_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    record_id: Mapped[uuid.UUID]
    activity_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    occurred_at: Mapped[datetime] = generated()
    db_role: Mapped[str] = generated()
    workspace_id: Mapped[uuid.UUID]
    event_type: Mapped[str]
    actor_type: Mapped[str]
    actor_user_id: Mapped[uuid.UUID]
    run_id: Mapped[uuid.UUID | None]
    tool_call_id: Mapped[str | None]
    record_id: Mapped[uuid.UUID | None]
    proposal_id: Mapped[uuid.UUID | None]
    correlation_id: Mapped[uuid.UUID]
    data: Mapped[dict[str, Any]] = generated()


class LabRun(Base):
    __tablename__ = "lab_runs"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=FetchedValue())
    workspace_id: Mapped[uuid.UUID]
    lab_workspace_id: Mapped[uuid.UUID]
    experiment: Mapped[str]
    passed: Mapped[bool]
    result: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = generated()


class UsageCounter(Base):
    __tablename__ = "usage_counters"
    scope: Mapped[str] = mapped_column(primary_key=True)
    metric: Mapped[str] = mapped_column(primary_key=True)
    period: Mapped[date] = mapped_column(primary_key=True)
    used: Mapped[int]


class RateWindow(Base):
    __tablename__ = "rate_windows"
    scope: Mapped[str] = mapped_column(primary_key=True)
    metric: Mapped[str] = mapped_column(primary_key=True)
    window_start: Mapped[datetime] = mapped_column(primary_key=True)
    used: Mapped[int]
