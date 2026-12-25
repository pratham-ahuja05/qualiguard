"""One isolated, seeded workspace per browser."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from qualiguard.clock import Clock
from qualiguard.errors import LimitReachedError
from qualiguard.models import User, Workspace
from qualiguard.seed.loader import seed_workspace
from qualiguard.services.audit import Actor, record_event
from qualiguard.services.limits import consume_daily


def find_workspace(session: Session, user: User, visitor_token_hash: str) -> Workspace | None:
    return session.scalar(
        select(Workspace).where(
            Workspace.visitor_token_hash == visitor_token_hash, Workspace.user_id == user.id
        )
    )


def create_workspace(
    session: Session, user: User, visitor_token_hash: str, clock: Clock, daily_limit: int
) -> Workspace:
    """Create and seed a workspace, within the global daily limit."""
    seed_date = clock.business_date()
    if not consume_daily(session, "global", "workspace_created", seed_date, daily_limit):
        raise LimitReachedError(
            "The demo has reached today's limit for new workspaces. Please try again tomorrow."
        )
    workspace = Workspace(
        user_id=user.id, visitor_token_hash=visitor_token_hash, seed_date=seed_date
    )
    session.add(workspace)
    session.flush()
    count = seed_workspace(session, workspace.id, seed_date, clock.timezone)
    actor = Actor(user.id, user.display_name, workspace.id, correlation_id=uuid.uuid4())
    record_event(session, actor, "WORKSPACE_CREATED", data={"records": count})
    return workspace
