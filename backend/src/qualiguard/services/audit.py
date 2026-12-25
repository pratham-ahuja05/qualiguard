"""Append-only audit writes. Always called inside the caller's transaction."""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import insert
from sqlalchemy.orm import Session

from qualiguard.models import AuditEvent


@dataclass(frozen=True)
class Actor:
    """Trusted identity and scope. Built by the server, never from request bodies."""

    user_id: uuid.UUID
    display_name: str
    workspace_id: uuid.UUID
    correlation_id: uuid.UUID
    actor_type: str = "user"
    run_id: uuid.UUID | None = None
    tool_call_id: str | None = None


def record_event(
    session: Session,
    actor: Actor,
    event_type: str,
    *,
    record_id: uuid.UUID | None = None,
    proposal_id: uuid.UUID | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    # inline() avoids RETURNING, which would need SELECT; qg_mcp has only INSERT here.
    statement = insert(AuditEvent).inline().values(
        workspace_id=actor.workspace_id,
        event_type=event_type,
        actor_type=actor.actor_type,
        actor_user_id=actor.user_id,
        run_id=actor.run_id,
        tool_call_id=actor.tool_call_id,
        record_id=record_id,
        proposal_id=proposal_id,
        correlation_id=actor.correlation_id,
        data=data or {},
    )
    session.connection().execute(statement)
