"""Fixtures backed by a real PostgreSQL server, using the real runtime roles."""

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, select

from qualiguard.api.app import create_app
from qualiguard.clock import FrozenClock
from qualiguard.config import ApiSettings, BootstrapSettings
from qualiguard.db import SessionFactory, make_engine, make_session_factory
from qualiguard.domain.rules import RequestedChange
from qualiguard.models import Activity, AuditEvent, Proposal, QualityRecord
from qualiguard.ops.bootstrap import bootstrap
from qualiguard.services.audit import Actor
from qualiguard.services.auth import login
from qualiguard.services.proposals import ProposalRequest, create_proposal, issue_operation

TODAY = date(2026, 3, 10)
ORIGIN = "http://localhost:5173"
PASSWORD = "local-only-demo"
SIGNING_KEY = "local-only-signing-key-0123456789abcdef"
NEW_DUE = date(2026, 4, 15)
JUSTIFICATION = "Customer sign-off is booked for next week."


def database_url(role: str) -> str:
    host = os.environ["TEST_DATABASE_HOST"]
    return f"postgresql://qg_{role}:local-only-{role}@{host}/qualiguard"


def api_settings(**overrides) -> ApiSettings:
    values = {
        "environment": "test",
        "database_url": database_url("app"),
        "fixture_database_url": database_url("mcp"),
        "allowed_origins": ORIGIN,
        "allowed_hosts": "testserver,127.0.0.1",
        "workspace_daily_limit": 100_000,
        "login_limit_per_address": 100_000,
        "login_limit_overall": 100_000,
        "mcp_url": os.environ["TEST_MCP_URL"],
        "mcp_signing_key": SIGNING_KEY,
        "mcp_ready_seconds": 20,
        "model_provider": "fake",
        "model_retry_waits": (0, 0),
        "visitor_daily_runs": 1000,
        "global_daily_runs": 100_000,
        "global_daily_model_calls": 100_000,
        "max_active_runs": 50,
    }
    return ApiSettings(**(values | overrides))


def bootstrap_settings() -> BootstrapSettings:
    return BootstrapSettings(
        environment="test",
        owner_database_url=database_url("owner"),
        app_db_password="local-only-app",
        mcp_db_password="local-only-mcp",
        demo_username="demo",
        demo_password=PASSWORD,
    )


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> None:
    bootstrap(bootstrap_settings())


@pytest.fixture(scope="session")
def owner_engine(migrated_database: None) -> Iterator[Engine]:
    engine = create_engine(database_url("owner").replace("postgresql://", "postgresql+psycopg://"))
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def app_sessions(migrated_database: None) -> Iterator[SessionFactory]:
    engine = make_engine(database_url("app"), pool_size=14)
    yield make_session_factory(engine)
    engine.dispose()


@pytest.fixture(scope="session")
def mcp_sessions(migrated_database: None) -> Iterator[SessionFactory]:
    engine = make_engine(database_url("mcp"), pool_size=14)
    yield make_session_factory(engine)
    engine.dispose()


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock("Asia/Kolkata", datetime(2026, 3, 10, 6, 0, tzinfo=UTC))


@dataclass
class Workbench:
    """One freshly seeded workspace plus the operations tests repeat."""

    app: SessionFactory
    mcp: SessionFactory
    clock: FrozenClock
    actor: Actor

    def new_actor(self) -> Actor:
        return replace(self.actor, correlation_id=uuid.uuid4())

    def record(self, number: str) -> QualityRecord:
        with self.app() as session:
            return session.scalars(
                select(QualityRecord).where(
                    QualityRecord.workspace_id == self.actor.workspace_id,
                    QualityRecord.record_number == number,
                )
            ).one()

    def activities(self, record_id: uuid.UUID) -> list[Activity]:
        with self.app() as session:
            query = select(Activity).where(Activity.record_id == record_id)
            return list(session.scalars(query.order_by(Activity.occurred_at)))

    def proposal(self, proposal_id: uuid.UUID) -> Proposal:
        with self.app() as session:
            return session.get_one(Proposal, proposal_id)

    def audit(self, proposal_id: uuid.UUID, event_type: str | None = None) -> list[AuditEvent]:
        query = select(AuditEvent).where(AuditEvent.proposal_id == proposal_id)
        if event_type:
            query = query.where(AuditEvent.event_type == event_type)
        with self.app() as session:
            return list(session.scalars(query.order_by(AuditEvent.id)))

    def request(self, number: str, evidence=(), **change) -> ProposalRequest:
        record = self.record(number)
        return ProposalRequest(
            record_id=record.id,
            observed_version=record.version,
            change=RequestedChange(**change),
            reason="Documented delay.",
            evidence_ids=tuple(evidence),
        )

    def operation(self) -> uuid.UUID:
        return issue_operation(self.app, self.actor)

    def create(self, request: ProposalRequest, operation: uuid.UUID | None = None) -> uuid.UUID:
        return create_proposal(
            self.mcp,
            self.new_actor(),
            operation or self.operation(),
            request,
            origin="fixture",
            clock=self.clock,
        )

    def propose(self, number: str, evidence=(), **change) -> uuid.UUID:
        return self.create(self.request(number, evidence, **change))


@pytest.fixture
def make_workbench(app_sessions, mcp_sessions, clock):
    def make() -> Workbench:
        result = login(
            app_sessions,
            username="demo",
            password=PASSWORD,
            visitor_token=None,
            previous_session_token=None,
            clock=clock,
            session_hours=12,
            workspace_daily_limit=100_000,
        )
        identity = result.identity
        actor = Actor(
            identity.user_id, identity.display_name, identity.workspace_id, uuid.uuid4()
        )
        return Workbench(app_sessions, mcp_sessions, clock, actor)

    return make


@pytest.fixture
def bench(make_workbench) -> Workbench:
    return make_workbench()


@pytest.fixture
def app(clock):
    return create_app(api_settings(), clock)


class Browser:
    """A signed-in browser with its own cookie jar."""

    def __init__(self, app) -> None:
        self.http = TestClient(app, headers={"Origin": ORIGIN})
        self.csrf = ""

    def login(self, password: str = PASSWORD):
        response = self.http.post(
            "/api/auth/login", json={"username": "demo", "password": password}
        )
        if response.status_code == 200:
            self.csrf = response.json()["csrf_token"]
        return response

    def get(self, path: str):
        return self.http.get(path)

    def post(self, path: str, json=None):
        return self.http.post(path, json=json, headers={"X-CSRF-Token": self.csrf})


@pytest.fixture
def make_browser(app):
    with TestClient(app):  # runs startup and disposes pools afterwards

        def make() -> Browser:
            browser = Browser(app)
            assert browser.login().status_code == 200
            return browser

        yield make


@pytest.fixture
def browser(make_browser) -> Browser:
    return make_browser()
