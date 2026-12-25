"""Signed, short-lived scope for one agent run.

The API signs it and the MCP service verifies it. Workspace, user, run and
permission travel here, so the model never sees or supplies them.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt

ISSUER = "qualiguard-api"
AUDIENCE = "qualiguard-mcp"
ALGORITHM = "HS256"


@dataclass(frozen=True)
class RunScope:
    run_id: uuid.UUID
    workspace_id: uuid.UUID
    user_id: uuid.UUID
    correlation_id: uuid.UUID
    can_propose: bool
    reviewer_note: str | None = None


def sign_scope(scope: RunScope, key: str, lifetime: timedelta) -> str:
    now = datetime.now(UTC)
    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "iat": now,
        "exp": now + lifetime,
        "run_id": str(scope.run_id),
        "workspace_id": str(scope.workspace_id),
        "sub": str(scope.user_id),
        "correlation_id": str(scope.correlation_id),
        "can_propose": scope.can_propose,
        "reviewer_note": scope.reviewer_note,
    }
    return jwt.encode(claims, key, algorithm=ALGORITHM)


def verify_scope(token: str, key: str) -> RunScope | None:
    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=[ALGORITHM],
            audience=AUDIENCE,
            issuer=ISSUER,
            options={"require": ["exp", "iat", "sub"]},
        )
        return RunScope(
            run_id=uuid.UUID(claims["run_id"]),
            workspace_id=uuid.UUID(claims["workspace_id"]),
            user_id=uuid.UUID(claims["sub"]),
            correlation_id=uuid.UUID(claims["correlation_id"]),
            can_propose=claims["can_propose"] is True,
            reviewer_note=claims["reviewer_note"],
        )
    except (jwt.InvalidTokenError, KeyError, ValueError, TypeError):
        return None
