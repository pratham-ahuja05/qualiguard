"""Investigations over a real HTTP server: streaming, reconnecting, limits and throttling."""

import json
import socket
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from conftest import ORIGIN, PASSWORD, Browser, api_settings
from qualiguard.agent.fake import FakeModel
from qualiguard.api.app import create_app
from qualiguard.api.routes.auth import client_address
from qualiguard.clock import Clock, FrozenClock
from qualiguard.errors import AppError, LimitReachedError
from qualiguard.services.limits import throttle_login
from qualiguard.services.runs import start_run

EXAMPLE = "Find overdue corrective actions and move the due dates to January 15."


@pytest.fixture(scope="module")
def server():
    """Uvicorn on a real socket: Starlette's test client cannot drop a stream midway."""
    app = create_app(api_settings(), Clock("Asia/Kolkata"), FakeModel(delay_seconds=0.4))
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    running = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=running.run, daemon=True)
    thread.start()
    while not running.started:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    running.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def visitor(server):
    def make() -> httpx.Client:
        client = httpx.Client(base_url=server, headers={"Origin": ORIGIN}, timeout=20)
        body = client.post("/api/auth/login", json={"username": "demo", "password": PASSWORD})
        client.headers["X-CSRF-Token"] = body.json()["csrf_token"]
        return client

    return make


def ask(client, message=EXAMPLE, key=None):
    body = {"message": message, "request_key": str(key or uuid.uuid4())}
    return client.post("/api/runs", json=body)


def read_stream(client, run_id, *, last_id=None, stop_after=None):
    headers = {"Last-Event-ID": str(last_id)} if last_id is not None else {}
    events, ended = [], False
    with client.stream("GET", f"/api/runs/{run_id}/stream", headers=headers) as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "no-store"
        for line in response.iter_lines():
            if line.startswith("data: ") and line != "data: {}":
                events.append(json.loads(line[6:]))
                if stop_after and len(events) >= stop_after:
                    return events, False  # leaving the block drops the connection
            ended = ended or line == "event: end"
    return events, ended


def test_dropped_stream_resumes_without_restarting_the_run(visitor):
    client = visitor()
    run_id = ask(client).json()["id"]
    first, _ = read_stream(client, run_id, stop_after=3)
    rest, ended = read_stream(client, run_id, last_id=first[-1]["seq"])
    assert ended
    assert [e["seq"] for e in first + rest] == list(range(1, len(first + rest) + 1))
    assert [e["event_type"] for e in first + rest].count("run_started") == 1
    assert len(client.get("/api/runs").json()) == 1
    # A later replay, and the polling fallback, show the same history.
    assert read_stream(client, run_id)[0] == first + rest
    polled = client.get(f"/api/runs/{run_id}/events").json()
    assert polled["finished"] and polled["events"] == first + rest
    assert len(client.get(f"/api/runs/{run_id}").json()["proposals"]) == 7


def test_events_arrive_while_the_run_is_still_working(visitor):
    client = visitor()
    run_id = ask(client).json()["id"]
    read_stream(client, run_id, stop_after=2)
    assert client.get(f"/api/runs/{run_id}").json()["run"]["status"] == "running"
    read_stream(client, run_id)


def test_run_finishes_with_nobody_watching(visitor):
    client = visitor()
    run_id = ask(client, "Why is CA-1001 late?").json()["id"]
    deadline = time.monotonic() + 15
    while client.get(f"/api/runs/{run_id}").json()["run"]["status"] == "running":
        assert time.monotonic() < deadline
        time.sleep(0.1)
    assert client.get(f"/api/runs/{run_id}").json()["run"]["status"] == "completed"


def test_runs_are_private(visitor, server):
    alice, bob = visitor(), visitor()
    run_id = ask(alice, "Why is CA-1001 late?").json()["id"]
    for path in ("", "/events", "/stream"):
        assert bob.get(f"/api/runs/{run_id}{path}").status_code == 404
        assert httpx.get(f"{server}/api/runs/{run_id}{path}").status_code == 401
    del alice.headers["X-CSRF-Token"]
    assert ask(alice).status_code == 403


def test_resending_a_question_returns_the_same_run(visitor):
    client, key = visitor(), uuid.uuid4()
    with ThreadPoolExecutor(5) as pool:
        replies = list(pool.map(lambda _: ask(client, key=key), range(5)))
    assert {r.status_code for r in replies} == {202}
    assert len({r.json()["id"] for r in replies}) == 1
    assert client.get("/api/usage").json()["runs_used"] == 1
    changed = ask(client, "Something else", key)
    assert changed.json()["error"]["code"] == "request_key_reused"


def test_second_question_waits_for_the_first(visitor):
    client = visitor()
    ask(client)
    second = ask(client)
    assert (second.status_code, second.json()["error"]["code"]) == (409, "run_in_progress")


def unused_day() -> FrozenClock:
    """A day of its own, so shared daily counters start at zero."""
    offset = timedelta(days=uuid.uuid4().int % 30000)
    return FrozenClock("UTC", datetime(2040, 1, 1, tzinfo=UTC) + offset)


def try_start(bench, clock, **limits):
    try:
        return start_run(bench.app, bench.new_actor(), api_settings(**limits), clock,
                         message="Why is CA-1001 late?", request_key=uuid.uuid4(),
                         continues_run_id=None)
    except AppError as error:
        return error.code


def test_global_quota_holds_when_visitors_race(make_workbench):
    benches, clock = [make_workbench() for _ in range(8)], unused_day()
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda b: try_start(b, clock, global_daily_runs=3), benches))
    refused = [r for r in results if isinstance(r, str)]
    assert refused == ["demo_quota"] * 5
    # Refused visitors were not charged: with room again, each can still start.
    loser = benches[results.index("demo_quota")]
    assert not isinstance(try_start(loser, clock, visitor_daily_runs=1), str)


def test_visitor_quota_and_active_run_limit(make_workbench):
    bench, clock = make_workbench(), unused_day()
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(lambda _: try_start(bench, clock), range(6)))
    assert sorted(r for r in results if isinstance(r, str)) == ["run_in_progress"] * 5
    other = make_workbench()
    assert try_start(other, clock, visitor_daily_runs=0) == "visitor_quota"
    assert try_start(other, clock, max_active_runs=0) == "demo_busy"


def test_login_is_throttled_before_the_password_check(clock):
    clock.instant = unused_day().instant
    app = create_app(api_settings(login_limit_per_address=3), clock)
    client = TestClient(app)
    codes = [client.post("/api/auth/login", json={"username": "demo", "password": "bad"})
             for _ in range(4)]
    assert [r.status_code for r in codes] == [401, 401, 401, 429]
    assert Browser(app).login().json()["error"]["code"] == "login_throttled"
    clock.instant += timedelta(minutes=5)
    assert Browser(app).login().status_code == 200


def test_login_throttle_holds_under_concurrency(app_sessions):
    now = unused_day().instant

    def attempt(_):
        try:
            throttle_login(app_sessions, "198.51.100.7", now, 5, 1000)
            return True
        except LimitReachedError:
            return False

    with ThreadPoolExecutor(12) as pool:
        assert sum(pool.map(attempt, range(12))) == 5


def test_forwarded_addresses_are_trusted_only_from_our_proxies():
    from starlette.requests import Request

    scope = {"type": "http", "client": ("10.0.0.1", 1),
             "headers": [(b"x-forwarded-for", b"1.1.1.1, 2.2.2.2")]}
    assert client_address(Request(scope), 0) == "10.0.0.1"
    assert client_address(Request(scope), 1) == "2.2.2.2"  # 1.1.1.1 could be forged
    assert client_address(Request(scope), 5) == "10.0.0.1"
