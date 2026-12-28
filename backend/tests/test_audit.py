"""Rebuilding what happened from saved rows only."""

import time
import uuid
from datetime import timedelta

import pytest

from conftest import Browser, api_settings
from qualiguard.api.app import create_app
from qualiguard.clock import Clock


@pytest.fixture
def clock():
    return Clock("Asia/Kolkata")  # the MCP container uses real time


@pytest.fixture
def signed_in(clock):
    visitor = Browser(create_app(api_settings(), clock))
    with visitor.http:
        visitor.login()
        yield visitor


def investigate(visitor, message) -> str:
    run = visitor.post("/api/runs", json={"message": message, "request_key": str(uuid.uuid4())})
    run_id = run.json()["id"]
    for _ in range(200):
        if visitor.get(f"/api/runs/{run_id}").json()["run"]["status"] != "running":
            return run_id
        time.sleep(0.05)
    raise AssertionError("The run did not finish.")


def test_a_run_is_rebuilt_with_its_later_decisions_and_changes(signed_in, clock):
    due = (clock.business_date() + timedelta(days=60)).isoformat()
    run_id = investigate(signed_in, f"Move CA-1001 and CA-1003 to {due}")
    saved = {p["before_snapshot"]["record_number"]: p["id"]
             for p in signed_in.get("/api/proposals").json()}
    signed_in.post(f"/api/proposals/{saved['CA-1001']}/decision", json={"decision": "approve"})
    signed_in.post(f"/api/proposals/{saved['CA-1003']}/decision", json={"decision": "reject"})

    calls_before = signed_in.get("/api/usage").json()
    rebuilt = signed_in.get(f"/api/audit/runs/{run_id}").json()
    assert signed_in.get("/api/usage").json() == calls_before  # reading history costs nothing

    assert [e["seq"] for e in rebuilt["events"]] == list(range(1, len(rebuilt["events"]) + 1))
    story = [(e["event_type"], e["record_number"], e["db_role"]) for e in rebuilt["audit"]]
    assert ("PROPOSAL_CREATED", "CA-1001", "qg_mcp") in story
    assert ("PROPOSAL_APPLIED", "CA-1001", "qg_app") in story
    assert ("PROPOSAL_REJECTED", "CA-1003", "qg_app") in story
    [change] = rebuilt["changes"]
    assert (change["record_number"], change["kind"]) == ("CA-1001", "due_date_change")
    assert change["new_value"] == due
    # Each saved proposal can be traced to the exact tool call that made it.
    created = [e for e in rebuilt["audit"] if e["event_type"] == "PROPOSAL_CREATED"]
    assert all(e["tool_call_id"].startswith(run_id) for e in created)


def test_audit_list_pages_backwards(signed_in):
    for key in ("extend", "critical", "competing"):
        signed_in.post(f"/api/dev/fixtures/{key}")
    everything = signed_in.get("/api/audit").json()
    assert [e["event_type"] for e in everything].count("PROPOSAL_CREATED") == 4
    first = signed_in.get("/api/audit?limit=2").json()
    second = signed_in.get(f"/api/audit?limit=100&before={first[-1]['id']}").json()
    assert first + second == everything


def test_audit_is_private(signed_in, clock):
    run_id = investigate(signed_in, "Why is CA-1001 late?")
    other = Browser(create_app(api_settings(), clock))
    assert other.get("/api/audit").status_code == 401
    other.login()
    assert other.get(f"/api/audit/runs/{run_id}").status_code == 404
    assert {e["event_type"] for e in other.get("/api/audit").json()} == {"WORKSPACE_CREATED"}


def test_record_filters_combine(signed_in):
    page = signed_in.get("/api/records?limit=100&status=in_progress&priority=critical").json()
    assert page["total"] > 0 and len(page["owners"]) == 8
    assert all((r["status"], r["priority"]) == ("in_progress", "critical") for r in page["items"])
    mine = signed_in.get("/api/records?limit=100&owner=Owen Fletcher").json()
    assert {r["owner"] for r in mine["items"]} == {"Owen Fletcher"}
    assert signed_in.get("/api/records?status=deleted").status_code == 422
