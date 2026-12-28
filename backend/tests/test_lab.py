"""The Reliability Lab over HTTP, against the real MCP service and PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select

from conftest import Browser, api_settings
from qualiguard.api.app import create_app
from qualiguard.clock import Clock
from qualiguard.lab import experiments
from qualiguard.models import AgentRun, QualityRecord, UsageCounter
from qualiguard.services.decisions import DecisionResult


@pytest.fixture
def clock():
    return Clock("Asia/Kolkata")  # the MCP container uses real time


@pytest.fixture
def lab_browser(clock):
    """Entering the client keeps one event loop, as a real server does."""
    def make(**overrides) -> Browser:
        visitor = Browser(create_app(api_settings(**overrides), clock))
        visitor.http.__enter__()
        opened.append(visitor)
        assert visitor.login().status_code == 200
        return visitor

    opened: list[Browser] = []
    yield make
    for visitor in opened:
        visitor.http.__exit__(None, None, None)


def measured(body) -> dict[str, str]:
    return {check["label"]: check["measured"] for check in body["result"]["checks"]}


@pytest.mark.parametrize(
    ("experiment", "facts"),
    [
        ("ten_approvals", {"Approvals waiting at the same moment": "10",
                           "Approvals that applied the change": "1",
                           "Record version": "1 to 2",
                           "Changes in the record's history": "1",
                           "Applied events in the audit log": "1",
                           "Attempts in the audit log": "10"}),
        ("stale_edit", {"Second approval": "stale", "Owner, not overwritten": "Priya Nair"}),
        ("delayed_reply", {"First try": "tool_timeout", "Tries needed": "2",
                           "Proposals saved": "1"}),
        ("malicious_note", {"Direct attempt, refused by the MCP service": "read_only_request",
                            "Proposals saved": "0", "Record status": "in_progress"}),
    ],
)
def test_experiments_measure_the_real_system(lab_browser, experiment, facts):
    visitor = lab_browser()
    response = visitor.post(f"/api/lab/{experiment}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["passed"], body["result"]["checks"]
    assert facts.items() <= measured(body).items()
    saved = visitor.get("/api/lab").json()
    assert [run["id"] for run in saved["runs"]] == [body["id"]] and saved["used"] == 1


def test_a_broken_approval_is_reported_as_a_failure(lab_browser, monkeypatch):
    """Claims success ten times without doing the work. The measurements must disagree."""
    monkeypatch.setattr(experiments, "decide_proposal",
                        lambda *args: DecisionResult(outcome="applied"))
    monkeypatch.setattr(experiments.Lab, "_wait_for_queue", lambda self, name: 0)
    body = lab_browser().post("/api/lab/ten_approvals").json()
    assert body["passed"] is False
    assert measured(body)["Approvals that applied the change"] == "10"
    assert measured(body)["Record version"] == "1 to 1"


def test_lab_data_stays_out_of_the_visitors_work(lab_browser, app_sessions, clock):
    visitor = lab_browser()
    model_calls = select(func.coalesce(func.sum(UsageCounter.used), 0)).where(
        UsageCounter.metric.in_(["model_call", "investigation"]))
    with app_sessions() as session:
        before = session.scalar(model_calls)
    assert visitor.post("/api/lab/malicious_note").json()["passed"]
    assert visitor.get("/api/records?limit=100").json()["total"] == 45
    assert visitor.get("/api/records?search=CA-9001").json()["total"] == 0
    for path in ("/api/proposals", "/api/runs"):
        assert visitor.get(path).json() == [], path
    assert {e["event_type"] for e in visitor.get("/api/audit").json()} == {"WORKSPACE_CREATED"}
    with app_sessions() as session:
        assert session.scalar(model_calls) == before
        # Nothing is left looking like an active investigation.
        lab_workspace = select(QualityRecord.workspace_id).where(
            QualityRecord.record_number == "CA-9001")
        assert set(session.scalars(select(AgentRun.status).where(
            AgentRun.workspace_id.in_(lab_workspace)))) == {"completed"}


def test_lab_is_private_limited_and_protected(lab_browser):
    first, second = lab_browser(lab_visitor_daily=1), lab_browser()
    assert first.http.post("/api/lab/stale_edit").status_code == 403  # no CSRF token
    assert first.post("/api/lab/stale_edit").status_code == 200
    refused = first.post("/api/lab/stale_edit")
    assert (refused.status_code, refused.json()["error"]["code"]) == (429, "lab_quota")
    assert second.get("/api/lab").json()["runs"] == []
    assert first.post("/api/lab/drop_tables").status_code == 422


def test_only_one_experiment_runs_at_a_time(lab_browser):
    visitor = lab_browser()
    with ThreadPoolExecutor(2) as pool:
        codes = sorted(r.status_code for r in pool.map(
            lambda _: visitor.post("/api/lab/delayed_reply"), range(2)))
    assert codes == [200, 409]


def test_lab_explains_an_unavailable_service(lab_browser):
    visitor = lab_browser(mcp_url="http://127.0.0.1:9/mcp", lab_ready_seconds=0.2)
    response = visitor.post("/api/lab/ten_approvals")
    assert (response.status_code, response.json()["error"]["code"]) == (503, "lab_unavailable")
    assert visitor.get("/api/lab").json()["used"] == 0  # a run that never started is free
