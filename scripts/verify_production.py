"""Rehearse the hosted setup on this machine, from a clean copy and with random secrets.

Copies only the files Git would see, builds the production images, and runs them over
HTTPS behind two proxies with ENVIRONMENT=production. Secrets are made up for each run
and never printed. The AI provider is unreachable on purpose, so no quota is used and the
failure path is tested. This is a local result: it says nothing about a hosted service.

Usage: python scripts/verify_production.py
"""

import json
import os
import secrets
import shutil
import socket
import ssl
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from http.cookiejar import CookieJar
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 18443
APP, API, MCP = (f"https://{name}.test:{PORT}" for name in ("app", "api", "mcp"))
SECRETS = {name: secrets.token_urlsafe(32) for name in (
    "ADMIN_PASSWORD", "OWNER_PASSWORD", "APP_PASSWORD", "MCP_PASSWORD", "DEMO_PASSWORD",
    "SIGNING_KEY", "GEMINI_DUMMY_KEY")}
EXPERIMENTS = ("ten_approvals", "stale_edit", "delayed_reply", "malicious_note")

CADDYFILE = """{
    admin off
    auto_https off
}
(cert) {
    tls /certs/cert.pem /certs/key.pem
}
https://app.test:18443 {
    import cert
    handle /api/* {
        reverse_proxy https://api.test:18443 {
            header_up Host api.test:18443
            transport http {
                tls_trust_pool file /certs/cert.pem
            }
        }
    }
    handle {
        header {
HEADERS
        }
        root * /srv
        try_files {path} /index.html
        file_server
    }
}
https://api.test:18443 {
    import cert
    reverse_proxy api:10000 {
        trusted_proxies private_ranges
    }
}
https://mcp.test:18443 {
    import cert
    reverse_proxy mcp:10000
}
"""

_resolve = socket.getaddrinfo


def _resolve_locally(host, *args, **kwargs):
    local = isinstance(host, str) and host.endswith(".test")
    return _resolve("127.0.0.1" if local else host, *args, **kwargs)


socket.getaddrinfo = _resolve_locally


def run(command: list[str], cwd: Path, *, must_pass: bool = True) -> str:
    result = subprocess.run(command, cwd=cwd, env=os.environ | SECRETS, capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
    output = result.stdout + result.stderr
    if must_pass and result.returncode:
        for value in SECRETS.values():
            output = output.replace(value, "[hidden]")
        raise SystemExit(f"{' '.join(command[:6])} failed:\n{output[-3000:]}")
    return output


class Visitor:
    def __init__(self, tls: ssl.SSLContext) -> None:
        self.cookies = CookieJar()
        self.http = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=tls),
            urllib.request.HTTPCookieProcessor(self.cookies))
        self.csrf = ""

    def open(self, url: str, body: object = None, method: str | None = None, **headers: str):
        request = urllib.request.Request(
            url, method=method, data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json", "X-CSRF-Token": self.csrf,
                     "Origin": APP, **{k.replace("_", "-"): v for k, v in headers.items()}})
        try:
            return self.http.open(request, timeout=100)
        except urllib.error.HTTPError as error:
            return error

    def call(self, path: str, body: object = None, method: str | None = None, **headers: str):
        with self.open(f"{APP}/api{path}", body, method, **headers) as response:
            content = response.read()
            is_json = "json" in response.headers.get("Content-Type", "")
            return response.status, json.loads(content) if content and is_json else content

    def login(self, password: str, **headers: str) -> int:
        status, body = self.call("/auth/login", {"username": "demo", "password": password},
                                 **headers)
        if status == 200:
            self.csrf = body["csrf_token"]
        return status


failures: list[str] = []


def check(label: str, passed: bool, measured: object) -> None:
    print(f"{'PASS' if passed else 'FAIL'}  {label}: {measured}", flush=True)
    if not passed:
        failures.append(label)


def copy_repository(target: Path) -> int:
    listed = subprocess.run(["git", "ls-files", "-z", "-co", "--exclude-standard"], cwd=ROOT,
                            capture_output=True, check=True).stdout.decode().split("\0")
    names = [name for name in listed if name and (ROOT / name).is_file()]
    for name in names:
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target / name)
    return len(names)


def wait_until_up(visitor: Visitor, seconds: float = 60) -> None:
    deadline = time.monotonic() + seconds
    while True:
        try:
            ready = [visitor.open(url).status for url in
                     (f"{API}/api/health/ready", f"{MCP}/health/ready", f"{APP}/")]
        except OSError as error:
            ready = [type(error).__name__]
        if ready == [200, 200, 200]:
            return
        if time.monotonic() > deadline:
            raise SystemExit(f"FAIL  services did not start: {ready}")
        time.sleep(0.5)


def check_boundaries(visitor: Visitor, tls: ssl.SSLContext) -> None:
    stranger = Visitor(tls)
    statuses = [stranger.call(path)[0] for path in ("/records", "/runs", "/audit", "/lab")]
    check("signed-out requests are refused", statuses == [401] * 4, statuses)
    listing = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    accept = "application/json, text/event-stream"
    statuses = [
        stranger.open(f"{MCP}/mcp", listing, Accept=accept).status,
        stranger.open(f"{MCP}/mcp", listing, Accept=accept, Authorization="Bearer wrong").status,
    ]
    check("MCP refuses calls without a valid token", statuses == [401, 401], statuses)

    names = {cookie.name: cookie for cookie in visitor.cookies}
    safe = all(c.secure and c.has_nonstandard_attr("HttpOnly") for c in names.values())
    check("cookies are Secure, HttpOnly and host-only",
          safe and set(names) == {"__Host-qg_session", "__Host-qg_visitor"}, sorted(names))
    status, _ = visitor.call("/lab/stale_edit", method="POST", X_CSRF_Token="wrong")
    check("wrong CSRF token is refused", status == 403, status)
    status, _ = visitor.call("/lab/stale_edit", method="POST", Origin="https://evil.test")
    check("other website is refused", status == 403, status)
    statuses = [visitor.open(f"{API}{path}", method=method).status for path, method in
                (("/docs", "GET"), ("/openapi.json", "GET"), ("/api/dev/fixtures/extend", "POST"))]
    check("no API docs or test fixtures", statuses == [404] * 3, statuses)
    with visitor.open(f"{APP}/api/records") as reply:
        check("API replies are never cached", reply.headers["Cache-Control"] == "no-store",
              reply.headers["Cache-Control"])


def check_stream(visitor: Visitor) -> str:
    question = {"message": "Why is CA-1001 late?", "request_key": str(uuid.uuid4())}
    status, run_view = visitor.call("/runs", question)
    check("investigation accepted", status == 202, status)
    started, arrivals = time.monotonic(), []
    with visitor.open(f"{APP}/api/runs/{run_view['id']}/stream", Accept="text/event-stream") as live:
        for line in live:
            if line.startswith(b"data:"):
                arrivals.append(time.monotonic() - started)
    spread = arrivals[-1] - arrivals[0] if arrivals else 0
    check("events arrive one by one through both proxies", len(arrivals) > 2 and spread > 2,
          f"{len(arrivals)} events over {spread:.1f} s")
    _, detail = visitor.call(f"/runs/{run_view['id']}")
    check("unreachable AI model is explained", detail["run"]["status"] == "failed"
          and "model" in json.dumps(detail["run"]).lower(), detail["run"]["status"])
    question["request_key"] = str(uuid.uuid4())
    status, _ = visitor.call("/runs", question)
    check("daily investigation limit", status == 429, status)
    return run_view["id"]


def check_lab(visitor: Visitor) -> None:
    for name in EXPERIMENTS:
        status, result = visitor.call(f"/lab/{name}", method="POST")
        passed = status == 200 and result["passed"]
        measured = (f"{len(result['result']['checks'])} checks, "
                    f"{result['result']['duration_ms'] / 1000:.1f} s") if passed else result
        check(f"Lab: {name}", passed, measured)


def check_secrets(copy: Path, compose: list[str]) -> None:
    logs = run([*compose, "logs", "--no-color"], copy)
    assets = run([*compose, "run", "--rm", "--no-deps", "static",
                  "sh", "-c", "find dist -type f -exec cat {} +"], copy)
    for place, text in (("logs", logs), ("browser files", assets)):
        found = [name for name, value in SECRETS.items() if value in text]
        check(f"no secret values in {place}", len(text) > 1000 and not found,
              found or f"{len(text):,} characters searched")


def main(copy: Path, compose: list[str]) -> None:
    print(f"Clean copy: {copy_repository(copy)} files, .env copied: {(copy / '.env').exists()}")
    vercel = json.loads((copy / "frontend/vercel.json").read_text(encoding="utf-8"))
    site = next(rule for rule in vercel["headers"] if rule["source"] == "/(.*)")["headers"]
    headers = "\n".join(f'            {h["key"]} "{h["value"]}"' for h in site)
    (copy / "Caddyfile.generated").write_text(CADDYFILE.replace("HEADERS", headers),
                                              encoding="utf-8", newline="\n")
    tools = subprocess.Popen(["docker", "build", "-q", "-t", "qualiguard-tools", "tools"],
                             cwd=copy, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    run([*compose, "up", "--build", "--detach"], copy)
    certificate = run([*compose, "exec", "-T", "edge", "cat", "/certs/cert.pem"], copy)
    tls = ssl.create_default_context(cadata=certificate)
    visitor = Visitor(tls)
    wait_until_up(visitor)
    check("starts over HTTPS with production settings", True, "API, MCP and website ready")

    check("sign in", visitor.login(SECRETS["DEMO_PASSWORD"]) == 200, "HTTP 200")
    check_boundaries(visitor, tls)
    run_id = check_stream(visitor)
    check_lab(visitor)
    if tools.wait():
        raise SystemExit("FAIL  the browser image did not build")
    artifacts = ROOT / "artifacts"
    artifacts.mkdir(exist_ok=True)
    run(["docker", "run", "--rm", "--network", "qualiguard-production_private",
         "-v", f"{artifacts}:/artifacts", "-e", f"BASE_URL={APP}", "-e", "DEMO_PASSWORD",
         "qualiguard-tools", "python", "production_browser.py"], copy)
    check("real browser: deep link, sign in, reload, security policy", True, "Chromium")

    before = [visitor.call(path)[1] for path in ("/audit", "/lab", f"/audit/runs/{run_id}")]
    check_secrets(copy, compose)
    run([*compose, "down"], copy)  # removes every container, keeps the volumes
    run([*compose, "up", "--detach"], copy)
    wait_until_up(visitor)
    after = [visitor.call(path)[1] for path in ("/audit", "/lab", f"/audit/runs/{run_id}")]
    check("session, audit and Lab results survive replacement", before == after,
          f"{len(after[0])} audit entries")

    guesser = Visitor(tls)  # a made-up address in the header must not reset the limit
    statuses = [guesser.login("wrong", X_Forwarded_For=f"203.0.113.{n}") for n in range(8)]
    check("password guessing is limited", statuses[0] == 401 and statuses[-1] == 429, statuses)
    status, _ = visitor.call("/auth/logout", method="POST")
    operator = [*compose, "run", "--rm", "--no-deps", "migrate"]
    down = run([*operator, "python", "-m", "qualiguard.ops.bootstrap", "downgrade", "0002"], copy)
    up = run(operator, copy)
    check("migration rolls back and reapplies", "back at revision 0002" in down
          and "migrated and ready" in up, "0003 to 0002 to 0003")
    check("sign out ends the session", (status, visitor.call("/records")[0]) == (204, 401), status)


if __name__ == "__main__":
    began = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="qualiguard-") as folder:
        clean = Path(folder)
        base = ["docker", "compose", "--env-file", os.devnull if os.name != "nt" else "empty.env",
                "-f", "docker-compose.production-check.yml"]
        (clean / "empty.env").touch()
        try:
            main(clean, base)
        finally:
            run([*base, "down", "--volumes"], clean, must_pass=False)
    print(f"{len(failures)} failed, {time.monotonic() - began:.0f} s")
    raise SystemExit(1 if failures else 0)
