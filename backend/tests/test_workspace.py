"""Seed data, business dates, workspace limits and the schema itself."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text

from conftest import PASSWORD, TODAY, bootstrap_settings
from qualiguard.clock import FrozenClock
from qualiguard.domain.rules import ALLOWED_TRANSITIONS, is_overdue
from qualiguard.errors import LimitReachedError
from qualiguard.models import Base
from qualiguard.ops.bootstrap import bootstrap
from qualiguard.seed.catalogue import RECORDS
from qualiguard.services.auth import login
from qualiguard.services.records import count_extensions, list_records


def overdue_numbers(bench, today=TODAY) -> set[str]:
    with bench.app() as session:
        rows, _ = list_records(
            session, bench.actor.workspace_id, business_date=today, overdue_only=True,
            record_type="corrective_action",
        )
        return {row.record_number for row in rows}


def test_overdue_corrective_actions_are_exactly_the_scenarios(bench):
    with bench.app() as session:
        _, total = list_records(session, bench.actor.workspace_id, business_date=TODAY)
    assert total == 45
    assert overdue_numbers(bench) == {
        "CA-1001", "CA-1002", "CA-1003", "CA-1004", "CA-1005", "CA-1006", "CA-1010"
    }


def test_due_today_is_not_overdue_and_terminal_never_is():
    assert not is_overdue("open", TODAY, TODAY)
    assert is_overdue("open", TODAY - timedelta(days=1), TODAY)
    assert not is_overdue("closed", date(2020, 1, 1), TODAY)
    assert not is_overdue("cancelled", date(2020, 1, 1), TODAY)


def test_business_date_follows_the_configured_timezone():
    late_evening_utc = datetime(2026, 3, 9, 19, 0, tzinfo=UTC)
    assert FrozenClock("Asia/Kolkata", late_evening_utc).business_date() == date(2026, 3, 10)
    assert FrozenClock("UTC", late_evening_utc).business_date() == date(2026, 3, 9)


def test_seed_histories_are_coherent(bench):
    with bench.app() as session:
        critical = bench.record("CA-1005")
        assert count_extensions(session, critical.workspace_id, critical.id) == 3
    for seed in RECORDS:
        path = [(old, new) for _, old, new in seed.transitions]
        assert all(new in ALLOWED_TRANSITIONS[old] for old, new in path), seed.number
        assert (path[-1][1] if path else "open") == seed.status, seed.number
        days = [day for day, *_ in seed.transitions] + [event.day for event in seed.events]
        assert all(seed.opened <= day < 0 for day in days), seed.number
        assert seed.status != "closed" or seed.closure_evidence, seed.number


def sign_in(sessions, clock, limit, visitor=None):
    return login(
        sessions, username="demo", password=PASSWORD, visitor_token=visitor,
        previous_session_token=None, clock=clock, session_hours=12, workspace_daily_limit=limit,
    )


def test_returning_visitor_keeps_dates_and_repeated_bootstrap_is_harmless(app_sessions, clock):
    first = sign_in(app_sessions, clock, 100_000)
    clock.instant += timedelta(days=5)
    bootstrap(bootstrap_settings())
    again = sign_in(app_sessions, clock, 100_000, first.visitor_token)
    assert again.identity.workspace_id == first.identity.workspace_id
    with app_sessions() as session:
        seeded = session.execute(
            text("SELECT seed_date FROM workspaces WHERE id = :id"),
            {"id": first.identity.workspace_id},
        ).scalar()
        _, total = list_records(session, first.identity.workspace_id, business_date=TODAY)
    assert (seeded, total) == (TODAY, 45)


def test_daily_workspace_limit_holds_under_concurrency(app_sessions):
    # A day no other test uses, so the global counter starts at zero.
    day = datetime(2031, 1, 1, tzinfo=UTC) + timedelta(days=uuid.uuid4().int % 3000)
    clock = FrozenClock("UTC", day)

    def attempt(_):
        try:
            return sign_in(app_sessions, clock, 3)
        except LimitReachedError:
            return None

    with ThreadPoolExecutor(8) as pool:
        results = [r for r in pool.map(attempt, range(8)) if r]
    assert len(results) == 3
    # Existing visitors are never locked out by the limit.
    assert sign_in(app_sessions, clock, 3, results[0].visitor_token)


def test_models_match_the_migrated_schema(owner_engine):
    with owner_engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    # Keys and indexes are declared only in the migration, so compare columns and tables.
    column_changes = [
        d for d in differences
        if isinstance(d, list) or d[0] in ("add_table", "add_column", "remove_column")
    ]
    assert column_changes == []


def test_migration_can_be_reversed_and_reapplied(owner_engine):
    with owner_engine.connect() as connection:
        config = Config("alembic.ini")
        config.attributes["connection"] = connection
        command.downgrade(config, "base")
        assert set(inspect(connection).get_table_names()) == {"alembic_version"}
        command.upgrade(config, "head")
        assert "proposals" in inspect(connection).get_table_names()
        connection.rollback()  # leave the shared test database untouched


@pytest.mark.parametrize("field", ["number", "title"])
def test_seed_values_are_unique(field):
    assert len({getattr(seed, field) for seed in RECORDS}) == len(RECORDS)
