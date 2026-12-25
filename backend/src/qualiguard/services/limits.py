"""Atomic counters. Each check-and-increment is one statement, so races cannot overshoot."""

import hashlib
from datetime import date, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from qualiguard.db import SessionFactory
from qualiguard.errors import LimitReachedError
from qualiguard.models import RateWindow, UsageCounter

GLOBAL = "global"
LOGIN_WINDOW = timedelta(minutes=5)


def consume_daily(session: Session, scope: str, metric: str, period: date, limit: int) -> bool:
    """Use one unit. No row comes back once the limit is reached."""
    if limit < 1:
        return False
    statement = (
        pg_insert(UsageCounter)
        .values(scope=scope, metric=metric, period=period, used=1)
        .on_conflict_do_update(
            index_elements=["scope", "metric", "period"],
            set_={"used": UsageCounter.used + 1},
            where=UsageCounter.used < limit,
        )
        .returning(UsageCounter.used)
    )
    return session.scalar(statement) is not None


def used_today(session: Session, scope: str, metric: str, period: date) -> int:
    return session.scalar(
        select(UsageCounter.used).where(
            UsageCounter.scope == scope,
            UsageCounter.metric == metric,
            UsageCounter.period == period,
        )
    ) or 0


def add_usage(session: Session, scope: str, metric: str, period: date, amount: int) -> None:
    """Record consumption that is only known afterwards, such as model tokens."""
    session.execute(
        pg_insert(UsageCounter)
        .values(scope=scope, metric=metric, period=period, used=amount)
        .on_conflict_do_update(
            index_elements=["scope", "metric", "period"],
            set_={"used": UsageCounter.used + amount},
        )
    )


def throttle_login(
    sessions: SessionFactory, address: str, now: datetime, per_address: int, overall: int
) -> None:
    """Count every attempt before the slow password check, per address and in total."""
    seconds = int(LOGIN_WINDOW.total_seconds())
    window = datetime.fromtimestamp(int(now.timestamp()) // seconds * seconds, now.tzinfo)
    # Stored hashed: the counter does not need a readable network address.
    address_scope = "address:" + hashlib.sha256(address.encode()).hexdigest()
    with sessions.begin() as session:
        session.execute(
            delete(RateWindow).where(RateWindow.window_start < window - timedelta(days=1))
        )
        # The address goes first, so one noisy client cannot use up the shared limit.
        allowed = _consume_window(session, address_scope, window, per_address) and (
            _consume_window(session, GLOBAL, window, overall)
        )
    if not allowed:
        raise LimitReachedError(
            "Too many sign-in attempts. Wait five minutes, then try again.",
            code="login_throttled",
        )


def _consume_window(session: Session, scope: str, window: datetime, limit: int) -> bool:
    return session.scalar(
        pg_insert(RateWindow)
        .values(scope=scope, metric="login", window_start=window, used=1)
        .on_conflict_do_update(
            index_elements=["scope", "metric", "window_start"],
            set_={"used": RateWindow.used + 1},
            where=RateWindow.used < limit,
        )
        .returning(RateWindow.used)
    ) is not None
