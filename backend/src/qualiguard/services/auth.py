"""Password login, opaque server-side sessions and CSRF tokens."""

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import select, update

from qualiguard.clock import Clock
from qualiguard.db import SessionFactory
from qualiguard.errors import AuthenticationError
from qualiguard.models import LoginSession, User
from qualiguard.services.workspaces import create_workspace, find_workspace

password_hasher = PasswordHasher()
# Verified for unknown usernames, so response time does not reveal which exist.
_DUMMY_HASH = password_hasher.hash(secrets.token_urlsafe(16))


@dataclass(frozen=True)
class Identity:
    user_id: uuid.UUID
    username: str
    display_name: str
    workspace_id: uuid.UUID


@dataclass(frozen=True)
class LoginResult:
    identity: Identity
    session_token: str
    visitor_token: str


def hash_token(token: str) -> str:
    """Tokens are 256-bit random values, so a fast hash is enough at rest."""
    return hashlib.sha256(token.encode()).hexdigest()


def csrf_token_for(session_token: str) -> str:
    """Derived from the HttpOnly session token, so nothing extra is stored."""
    return hmac.new(session_token.encode(), b"qualiguard-csrf", hashlib.sha256).hexdigest()


def login(
    sessions: SessionFactory,
    *,
    username: str,
    password: str,
    visitor_token: str | None,
    previous_session_token: str | None,
    clock: Clock,
    session_hours: int,
    workspace_daily_limit: int,
) -> LoginResult:
    user = _verify_password(sessions, username, password)
    now = clock.now()
    session_token = secrets.token_urlsafe(32)
    with sessions.begin() as session:
        workspace = (
            find_workspace(session, user, hash_token(visitor_token)) if visitor_token else None
        )
        if workspace is None or visitor_token is None:
            # Never adopt an unknown cookie value: the server always mints the secret.
            visitor_token = secrets.token_urlsafe(32)
            workspace = create_workspace(
                session, user, hash_token(visitor_token), clock, workspace_daily_limit
            )
        if previous_session_token:
            session.execute(
                update(LoginSession)
                .where(
                    LoginSession.token_hash == hash_token(previous_session_token),
                    LoginSession.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
        session.add(
            LoginSession(
                token_hash=hash_token(session_token),
                user_id=user.id,
                workspace_id=workspace.id,
                expires_at=now + timedelta(hours=session_hours),
            )
        )
        identity = Identity(user.id, user.username, user.display_name, workspace.id)
    return LoginResult(identity, session_token, visitor_token)


def authenticate(sessions: SessionFactory, session_token: str | None, clock: Clock) -> Identity:
    if session_token:
        with sessions() as session:
            row = session.execute(
                select(User, LoginSession.workspace_id)
                .join(LoginSession, LoginSession.user_id == User.id)
                .where(
                    LoginSession.token_hash == hash_token(session_token),
                    LoginSession.revoked_at.is_(None),
                    LoginSession.expires_at > clock.now(),
                )
            ).one_or_none()
        if row is not None:
            user, workspace_id = row
            return Identity(user.id, user.username, user.display_name, workspace_id)
    raise AuthenticationError("Sign in to continue.")


def logout(sessions: SessionFactory, session_token: str, clock: Clock) -> None:
    with sessions.begin() as session:
        session.execute(
            update(LoginSession)
            .where(
                LoginSession.token_hash == hash_token(session_token),
                LoginSession.revoked_at.is_(None),
            )
            .values(revoked_at=clock.now())
        )


def _verify_password(sessions: SessionFactory, username: str, password: str) -> User:
    with sessions() as session:
        user = session.scalar(select(User).where(User.username == username))
    # Argon2 is deliberately slow, so it runs without holding a DB connection.
    try:
        password_hasher.verify(user.password_hash if user else _DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        user = None
    if user is None:
        raise AuthenticationError("Incorrect username or password.", code="invalid_credentials")
    return user
