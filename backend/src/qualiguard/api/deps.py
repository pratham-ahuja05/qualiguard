"""Request dependencies: who is calling, and in which workspace."""

import hmac
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, Request

from qualiguard.agent.runner import AgentRunner
from qualiguard.clock import Clock
from qualiguard.config import ApiSettings
from qualiguard.db import SessionFactory
from qualiguard.errors import AuthenticationError, ForbiddenError
from qualiguard.lab.experiments import Lab
from qualiguard.services.audit import Actor
from qualiguard.services.auth import Identity, authenticate, csrf_token_for


@dataclass(frozen=True)
class AppContext:
    settings: ApiSettings
    sessions: SessionFactory
    clock: Clock
    runner: AgentRunner
    lab: Lab
    fixture_sessions: SessionFactory | None = None


def get_context(request: Request) -> AppContext:
    return request.app.state.context


Context = Annotated[AppContext, Depends(get_context)]


def current_identity(request: Request, context: Context) -> Identity:
    token = request.cookies.get(context.settings.session_cookie)
    return authenticate(context.sessions, token, context.clock)


CurrentUser = Annotated[Identity, Depends(current_identity)]


def verified_actor(
    request: Request,
    context: Context,
    identity: CurrentUser,
    x_csrf_token: Annotated[str | None, Header()] = None,
) -> Actor:
    """Required by every authenticated mutation: a valid session and CSRF token."""
    token = request.cookies.get(context.settings.session_cookie)
    if token is None:
        raise AuthenticationError("Sign in to continue.")
    if not hmac.compare_digest((x_csrf_token or "").encode(), csrf_token_for(token).encode()):
        raise ForbiddenError("The security token is missing or invalid.", code="csrf_failed")
    return Actor(
        user_id=identity.user_id,
        display_name=identity.display_name,
        workspace_id=identity.workspace_id,
        correlation_id=request.state.correlation_id,
    )


VerifiedActor = Annotated[Actor, Depends(verified_actor)]
