"""Prove approvals and investigations survive restarts, on a separate Compose project.

Containers are destroyed and recreated; only the data volume is kept. Uses the
Python standard library, its own ports and its own volume, which it removes.

Usage: python scripts/verify_restart.py [--record]
--record saves the results for the Reliability Lab to show as earlier evidence.
"""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from http.cookiejar import CookieJar
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = "http://127.0.0.1:18000/api"
ENV = os.environ | {
    "API_PORT": "18000", "WEB_PORT": "15173",
    # Fixed values, so a developer's .env cannot change this check.
    "POSTGRES_ADMIN_PASSWORD": "local-only-admin", "OWNER_DB_PASSWORD": "local-only-owner",
    "APP_DB_PASSWORD": "local-only-app", "MCP_DB_PASSWORD": "local-only-mcp",
    "DEMO_USERNAME": "demo", "DEMO_PASSWORD": "local-only-demo",
    "MCP_SIGNING_KEY": "local-only-signing-key-0123456789abcdef",
    # Slow enough to kill the server while an investigation is running.
    "MODEL_PROVIDER": "fake", "FAKE_MODEL_DELAY_SECONDS": "2",
    "VISITOR_DAILY_RUNS": "5", "GLOBAL_DAILY_RUNS": "15",
}


def compose(*args: str) -> str:
    command = ["docker", "compose", "-p", "qualiguard-restart", *args]
    result = subprocess.run(command, cwd=ROOT, env=ENV, capture_output=True, text=True)
    if result.returncode:
        raise SystemExit(f"{' '.join(command)} failed:\n{result.stderr[-3000:]}")
    return result.stdout


class Browser:
    def __init__(self) -> None:
        self.http = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(CookieJar())
        )
        self.csrf = ""

    def call(self, path: str, body: dict | None = None, method: str | None = None):
        request = urllib.request.Request(
            API + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json", "X-CSRF-Token": self.csrf},
            method=method,
        )
        try:
            with self.http.open(request, timeout=20) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)


RESULTS: list[dict] = []


def check(label: str, passed: bool, measured: object) -> None:
    RESULTS.append({"label": label, "measured": str(measured), "passed": passed})
    print(f"{'PASS' if passed else 'FAIL'}  {label}: {measured}")
    if not passed:
        raise SystemExit(1)


def main() -> None:
    compose("up", "--build", "--detach", "--wait", "api", "mcp")
    before = compose("ps", "--quiet", "postgres", "api").split()

    browser = Browser()
    _, session = browser.call("/auth/login", {"username": "demo", "password": "local-only-demo"})
    browser.csrf = session["csrf_token"]
    _, created = browser.call("/dev/fixtures/extend", method="POST")
    path = f"/proposals/{created['proposal_ids'][0]}"
    original = browser.call(path)[1]["proposal"]

    compose("down")  # removes containers and network, keeps the volume
    compose("up", "--detach", "--wait", "api", "mcp")
    after = compose("ps", "--quiet", "postgres", "api").split()
    check("containers were replaced", not set(before) & set(after), f"{len(after)} new")

    status, detail = browser.call(path)
    check("same session still works", status == 200, f"HTTP {status}")
    check("pending proposal is unchanged", detail["proposal"] == original,
          detail["proposal"]["status"])

    # Ten simultaneous approvals through the real HTTP server.
    with ThreadPoolExecutor(10) as pool:
        futures = [pool.submit(browser.call, f"{path}/decision", {"decision": "approve"})
                   for _ in range(10)]
        answers = [future.result() for future in futures]
    first = sum(body.get("replayed") is False for _, body in answers)
    repeats = sum(body.get("replayed") is True for _, body in answers)
    check("ten HTTP approvals", (first, repeats) == (1, 9), f"{first} applied, {repeats} repeats")

    detail = browser.call(path)[1]
    applied = [e for e in detail["audit"] if e["event_type"] == "PROPOSAL_APPLIED"]
    check("record version", detail["current"]["version"] == 2,
          f"{original['base_version']} -> {detail['current']['version']}")
    check("applied audit events", len(applied) == 1, len(applied))
    crash_during_investigation(browser)


def wait_for(read, done, seconds: float):
    deadline = time.monotonic() + seconds
    while not done(value := read()):
        if time.monotonic() > deadline:
            raise SystemExit(f"FAIL  timed out waiting; last value: {value}")
        time.sleep(0.2)
    return value


def crash_during_investigation(browser: Browser) -> None:
    question = {"message": "Move the due dates of overdue corrective actions to January 15",
                "request_key": str(uuid.uuid4())}
    status, run = browser.call("/runs", question)
    check("investigation started", status == 202, run.get("status", run))
    path = f"/runs/{run['id']}"
    saved = wait_for(lambda: browser.call(path)[1]["proposals"], len, 30)

    compose("kill", "api")  # no chance to clean up
    compose("up", "--detach", "--wait", "api")

    events = wait_for(lambda: browser.call(f"{path}/events")[1], lambda v: v["finished"], 40)
    after = browser.call(path)[1]
    check("killed investigation is closed", after["run"]["status"] == "interrupted",
          after["run"]["status"])
    kept = {p["id"] for p in after["proposals"] if p["status"] == "pending"}
    check("saved proposals are kept", {p["id"] for p in saved} <= kept, f"{len(kept)} pending")
    numbers = [event["seq"] for event in events["events"]]
    check("events have no gaps", numbers == list(range(1, len(numbers) + 1)), len(numbers))
    _, again = browser.call("/runs", question)
    check("resending does not start a second run", again["id"] == run["id"],
          f"{len(browser.call('/runs')[1])} run")


if __name__ == "__main__":
    try:
        main()
        if "--record" in sys.argv:
            evidence = {"recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
                        "checks": RESULTS}
            target = ROOT / "frontend" / "src" / "restart-check.json"
            target.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    finally:
        compose("down", "--volumes")
