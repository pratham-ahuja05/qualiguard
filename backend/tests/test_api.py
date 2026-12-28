"""HTTP behaviour: authentication, CSRF, isolation and error mapping."""

import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from conftest import PASSWORD, Browser, api_settings, database_url
from qualiguard.api.app import create_app
from qualiguard.config import ApiSettings, BootstrapSettings


def fixture_proposal(browser, key="extend") -> str:
    response = browser.post(f"/api/dev/fixtures/{key}")
    assert response.status_code == 201, response.text
    return response.json()["proposal_ids"][0]


def test_everything_except_health_and_login_needs_a_session(app):
    client = TestClient(app)
    some_id = uuid.uuid4()
    for path in ("/api/records", f"/api/records/{some_id}", "/api/proposals",
                 f"/api/proposals/{some_id}", "/api/auth/session", "/api/dev/fixtures"):
        assert client.get(path).status_code == 401, path
    for path in ("/api/auth/logout", f"/api/proposals/{some_id}/decision",
                 "/api/dev/fixtures/extend"):
        body = {"decision": "approve"} if path.endswith("decision") else None
        assert client.post(path, json=body).status_code == 401, path
    assert client.get("/api/health/ready").json() == {"status": "ready"}


def test_login_cookies_and_headers(app):
    response = Browser(app).login()
    cookies = response.headers.get_list("set-cookie")
    assert len(cookies) == 2
    for cookie in cookies:
        assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/" in cookie
        assert "Domain" not in cookie
    assert response.headers["cache-control"] == "no-store"
    assert PASSWORD not in response.text


def test_wrong_password_and_unknown_user_look_identical(app):
    client = TestClient(app)
    bodies = []
    for username, password in (("demo", "wrong"), ("nobody", PASSWORD)):
        response = client.post(
            "/api/auth/login", json={"username": username, "password": password}
        )
        assert response.status_code == 401
        error = response.json()["error"]
        bodies.append((error["code"], error["message"]))
    assert bodies[0] == bodies[1]


def test_mutations_need_csrf_token_and_allowed_origin(browser):
    proposal_id = fixture_proposal(browser)
    path = f"/api/proposals/{proposal_id}/decision"
    body = {"decision": "approve"}
    missing = browser.http.post(path, json=body)
    assert (missing.status_code, missing.json()["error"]["code"]) == (403, "csrf_failed")
    evil = browser.http.post(
        path, json=body, headers={"X-CSRF-Token": browser.csrf, "Origin": "https://evil.example"}
    )
    assert (evil.status_code, evil.json()["error"]["code"]) == (403, "origin_not_allowed")
    assert browser.get(f"/api/proposals/{proposal_id}").json()["proposal"]["status"] == "pending"


def test_logout_revokes_the_session_but_keeps_the_workspace(browser):
    before = browser.get("/api/records").json()["items"][0]["id"]
    stolen = dict(browser.http.cookies)
    assert browser.post("/api/auth/logout").status_code == 204

    replay = TestClient(browser.http.app, cookies=stolen)
    assert replay.get("/api/records").status_code == 401
    browser.login()
    assert browser.get("/api/records").json()["items"][0]["id"] == before


def test_session_expires(browser, clock):
    clock.instant += timedelta(hours=12, seconds=1)
    assert browser.get("/api/records").status_code == 401


def test_unknown_visitor_cookie_is_replaced_not_adopted(app):
    browser = Browser(app)
    browser.http.cookies.set("qg_visitor", "attacker-chosen")
    response = browser.login()
    assert response.status_code == 200
    assert response.cookies["qg_visitor"] != "attacker-chosen"


def test_visitors_cannot_reach_each_other_by_direct_id(make_browser):
    alice, bob = make_browser(), make_browser()
    proposal_id = fixture_proposal(alice)
    record_id = alice.get(f"/api/proposals/{proposal_id}").json()["proposal"]["record_id"]

    assert bob.get(f"/api/records/{record_id}").status_code == 404
    assert bob.get(f"/api/proposals/{proposal_id}").status_code == 404
    assert bob.get("/api/proposals").json() == []
    response = bob.post(f"/api/proposals/{proposal_id}/decision", {"decision": "approve"})
    assert response.status_code == 404
    assert alice.get(f"/api/proposals/{proposal_id}").json()["proposal"]["status"] == "pending"


def test_replacement_values_are_refused_at_approval(browser):
    proposal_id = fixture_proposal(browser)
    response = browser.post(
        f"/api/proposals/{proposal_id}/decision",
        {"decision": "approve", "due_date": "2030-01-01"},
    )
    assert (response.status_code, response.json()["error"]["code"]) == (422, "invalid_request")


def test_full_review_flow_over_http(browser):
    proposal_id = fixture_proposal(browser)
    path = f"/api/proposals/{proposal_id}/decision"
    assert browser.post(path, {"decision": "approve"}).json() == {
        "outcome": "applied", "replayed": False,
    }
    assert browser.post(path, {"decision": "approve"}).json()["replayed"] is True
    opposite = browser.post(path, {"decision": "reject"})
    assert (opposite.status_code, opposite.json()["error"]["code"]) == (409, "already_decided")
    detail = browser.get(f"/api/proposals/{proposal_id}").json()
    assert detail["current"]["version"] == 2
    assert detail["evidence"][0]["body"].startswith("The third tool needs a new sensor")


def test_stale_and_blocked_map_to_clear_errors(browser):
    first, second = browser.post("/api/dev/fixtures/competing").json()["proposal_ids"]
    browser.post(f"/api/proposals/{first}/decision", {"decision": "approve"})
    stale = browser.post(f"/api/proposals/{second}/decision", {"decision": "approve"})
    assert (stale.status_code, stale.json()["error"]["code"]) == (409, "proposal_stale")

    critical = fixture_proposal(browser, "critical")
    blocked = browser.post(f"/api/proposals/{critical}/decision", {"decision": "approve"})
    assert blocked.status_code == 422
    assert blocked.json()["error"]["code"] == "justification_required"


@pytest.mark.parametrize("key", ["extend", "critical", "close", "competing"])
def test_every_fixture_can_be_created(browser, key):
    fixture_proposal(browser, key)


def production_settings(**overrides) -> dict:
    values = {
        "environment": "production",
        "database_url": "postgresql://qg_app:strong-secret-value@db.example/q?sslmode=require",
        "fixture_database_url": None,
        "allowed_origins": "https://demo.example",
        "allowed_hosts": "testserver",
        "mcp_url": "https://mcp.example/mcp",
        "mcp_signing_key": "k" * 40,
        "model_provider": "gemini",
        "gemini_api_key": "not-a-real-key",
        "gemini_model": "example-model",
    }
    return values | overrides


def test_production_has_no_fixtures_or_docs():
    settings = ApiSettings(**production_settings())
    app = create_app(settings)
    client = TestClient(app)
    for path in ("/api/dev/fixtures", "/docs", "/openapi.json"):
        assert client.get(path).status_code == 404
    assert settings.session_cookie == "__Host-qg_session"


@pytest.mark.parametrize(
    "override",
    [
        {"database_url": "postgresql://qg_app:local-only-app@db/q?sslmode=require"},
        {"database_url": "postgresql://qg_app:strong-secret-value@db/q"},
        {"database_url": "postgresql://qg_owner:strong-secret-value@db/q?sslmode=require"},
        {"fixture_database_url": "postgresql://qg_mcp:strong-secret-value@db/q"},
        {"allowed_origins": "http://demo.example"},
        {"allowed_hosts": "*"},
        {"mcp_url": "http://mcp.example/mcp"},
        {"mcp_signing_key": "local-only-signing-key-0123456789abcdef"},
        {"mcp_signing_key": "short"},
        {"model_provider": "fake"},
    ],
)
def test_production_refuses_insecure_api_settings(override):
    with pytest.raises(ValueError, match="Unsafe production configuration"):
        ApiSettings(**production_settings(**override))


def test_production_refuses_default_demo_password():
    with pytest.raises(ValueError, match="DEMO_PASSWORD"):
        BootstrapSettings(
            environment="production",
            owner_database_url="postgresql://o:x@db/q",
            app_db_password="strong-secret-value",
            mcp_db_password="strong-secret-value",
            demo_username="demo",
            demo_password="local-only-demo",
        )


def test_database_outage_is_a_clean_503(clock):
    settings = api_settings(
        database_url=database_url("app").replace("5432", "5999"), fixture_database_url=None
    )
    response = TestClient(create_app(settings, clock)).get("/api/health/ready")
    assert (response.status_code, response.json()["error"]["code"]) == (503, "database_unavailable")
    assert "local-only" not in response.text


def test_only_hashes_of_tokens_are_stored(browser, app_sessions):
    token = browser.http.cookies["qg_session"]
    with app_sessions() as session:
        stored = session.execute(
            text("SELECT count(*) FROM sessions WHERE token_hash = :t"), {"t": token}
        ).scalar()
    assert stored == 0


def test_unknown_hosts_are_refused_except_for_health_checks(app):
    client = TestClient(app, headers={"Host": "10.0.0.7:10000"})
    assert client.get("/api/health/live").status_code == 200
    assert client.get("/api/auth/session").status_code == 400
