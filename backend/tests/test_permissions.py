"""What PostgreSQL itself refuses, whatever the application code does."""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from conftest import NEW_DUE

AUDIT = (
    "INSERT INTO audit_events (workspace_id, event_type, actor_type, actor_user_id, "
    "correlation_id{extra}) VALUES (:w, :type, 'user', :u, gen_random_uuid(){value})"
)


def run(sessions, statement, **values):
    with sessions.begin() as session:
        session.execute(text(statement), values)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE quality_records SET due_date = due_date",
        "DELETE FROM quality_records",
        "UPDATE proposals SET status = 'applied'",
        "INSERT INTO proposals (status) VALUES ('applied')",
        "INSERT INTO operations (action) VALUES ('propose_update')",
        "INSERT INTO activities (body) VALUES ('forged')",
        "SELECT 1 FROM audit_events",
        "UPDATE audit_events SET data = '{}'",
        "DELETE FROM audit_events",
        "SELECT password_hash FROM users",
        "SELECT token_hash FROM sessions",
        "SELECT 1 FROM agent_runs",
        "SELECT 1 FROM run_events",
        "SELECT 1 FROM lab_runs",
        "CREATE TABLE sneaky (id int)",
    ],
)
def test_mcp_role_is_denied(mcp_sessions, statement):
    with pytest.raises(ProgrammingError, match="permission denied"):
        run(mcp_sessions, statement)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_events SET data = '{}'",
        "DELETE FROM audit_events",
        "TRUNCATE audit_events",
        "UPDATE proposals SET changes = '{}'",
        "UPDATE proposals SET before_snapshot = '{}'",
        "UPDATE proposals SET base_version = 99",
        "INSERT INTO proposals (reason) VALUES ('forged')",
        "DELETE FROM proposals",
        "UPDATE lab_runs SET passed = true",
        "DELETE FROM lab_runs",
        "UPDATE activities SET body = 'edited'",
        "UPDATE quality_records SET title = 'edited'",
        "UPDATE quality_records SET workspace_id = gen_random_uuid()",
        "UPDATE users SET password_hash = 'x'",
        "UPDATE run_events SET data = '{}'",
        "DELETE FROM run_events",
        "UPDATE agent_runs SET request_text = 'edited'",
        "CREATE TABLE sneaky (id int)",
    ],
)
def test_app_role_is_denied(app_sessions, statement):
    with pytest.raises(ProgrammingError, match="permission denied"):
        run(app_sessions, statement)


def test_mcp_cannot_forge_a_decision_event(bench):
    values = {"w": bench.actor.workspace_id, "u": bench.actor.user_id}
    with pytest.raises(IntegrityError, match="ck_audit_mcp_creation_only"):
        run(bench.mcp, AUDIT.format(extra="", value=""), type="PROPOSAL_APPLIED", **values)
    with pytest.raises(ProgrammingError, match="permission denied"):
        run(bench.mcp, AUDIT.format(extra=", db_role", value=", 'qg_app'"),
            type="PROPOSAL_APPLIED", **values)


def test_database_refuses_a_second_outcome_event(bench):
    from test_decisions import decide

    proposal_id = bench.propose("CA-1001", due_date=NEW_DUE)
    decide(bench, proposal_id)
    with pytest.raises(IntegrityError, match="uq_audit_one_outcome"):
        run(bench.app, AUDIT.format(extra=", proposal_id", value=", :p"),
            type="PROPOSAL_APPLIED", w=bench.actor.workspace_id, u=bench.actor.user_id,
            p=proposal_id)


def test_foreign_keys_block_cross_workspace_rows(make_workbench):
    alice, bob = make_workbench(), make_workbench()
    with pytest.raises(IntegrityError, match="violates foreign key"):
        run(
            alice.app,
            "INSERT INTO activities (workspace_id, record_id, occurred_at, author, kind, body) "
            "VALUES (:w, :r, now(), 'x', 'note', 'x')",
            w=alice.actor.workspace_id,
            r=bob.record("CA-1001").id,
        )


def test_runtime_roles_are_not_privileged(owner_engine):
    with owner_engine.connect() as connection:
        rows = connection.execute(text(
            "SELECT rolname, rolsuper, rolcreaterole, rolcreatedb, rolbypassrls "
            "FROM pg_roles WHERE rolname IN ('qg_app', 'qg_mcp', 'qg_owner') ORDER BY 1"
        )).all()
    assert [tuple(row) for row in rows] == [
        ("qg_app", False, False, False, False),
        ("qg_mcp", False, False, False, False),
        ("qg_owner", False, True, False, False),
    ]


def test_unknown_uuid_is_harmless(bench):
    from qualiguard.errors import NotFoundError
    from test_decisions import decide

    with pytest.raises(NotFoundError):
        decide(bench, uuid.uuid4())
