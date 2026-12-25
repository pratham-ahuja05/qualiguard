"""The MCP service itself, across containers: protocol, authentication and scope."""

import asyncio
import json
import os
import uuid
from datetime import timedelta

import httpx2
import jwt
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from agent_harness import investigate
from conftest import SIGNING_KEY
from qualiguard.clock import Clock
from qualiguard.contracts import OPERATION_META_KEY, TOOL_NAMES
from qualiguard.domain.rules import TERMINAL_STATUSES
from qualiguard.run_token import RunScope, sign_scope
from qualiguard.seed.catalogue import RECORDS
from qualiguard.services.proposals import issue_operation

URL = os.environ.get("TEST_MCP_URL", "")


@pytest.fixture
def clock():
    return Clock("Asia/Kolkata")  # the MCP container uses real time


def scope_of(bench, *, can_propose=True, run_id=None) -> RunScope:
    return RunScope(run_id or uuid.uuid4(), bench.actor.workspace_id, bench.actor.user_id,
                    uuid.uuid4(), can_propose)


def session(scope, use, *, mode="auto"):
    """Open an authenticated MCP session and run `use(client)`."""

    async def main():
        token = sign_scope(scope, SIGNING_KEY, timedelta(minutes=1))
        async with (
            httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as http,
            Client(streamable_http_client(URL, http_client=http), mode=mode) as client,
        ):
            return await use(client)

    return asyncio.run(main())


def call(scope, name, arguments, meta=None):
    return session(scope, lambda client: client.call_tool(name, arguments, meta=meta))


def error_code(result) -> str:
    assert result.is_error, result
    text = result.content[0].text
    return json.loads(text[text.index("{"):])["code"]


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_initialisation_discovery_and_a_request(bench, mode):
    async def use(client):
        tools = (await client.list_tools()).tools
        return tools, await client.call_tool("search_records", {"overdue_only": True})

    tools, result = session(scope_of(bench), use, mode=mode)
    assert {tool.name for tool in tools} == TOOL_NAMES
    open_and_late = [r for r in RECORDS if r.due < 0 and r.status not in TERMINAL_STATUSES]
    assert result.structured_content["total"] == len(open_and_late) == 10
    for tool in tools:
        exposed = json.dumps(tool.input_schema)
        for trusted in ("workspace", "run_id", "operation", "user_id", "ctx"):
            assert trusted not in exposed, f"{tool.name} exposes {trusted}"
        assert tool.output_schema


def bad_tokens(scope):
    good = sign_scope(scope, SIGNING_KEY, timedelta(minutes=1))
    claims = jwt.decode(good, options={"verify_signature": False})
    return {
        "missing": None,
        "garbage": "not-a-token",
        "other key": sign_scope(scope, "x" * 40, timedelta(minutes=1)),
        "expired": sign_scope(scope, SIGNING_KEY, timedelta(seconds=-5)),
        "other audience": jwt.encode(claims | {"aud": "elsewhere"}, SIGNING_KEY, "HS256"),
        "unsigned": jwt.encode(claims, None, "none"),
    }


def test_every_unauthenticated_operation_is_refused(bench):
    for label, token in bad_tokens(scope_of(bench)).items():
        headers = {"Accept": "application/json, text/event-stream"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        for method in ("initialize", "tools/list", "tools/call"):
            body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": {}}
            response = httpx2.post(URL, json=body, headers=headers)
            assert response.status_code == 401, (label, method)


def test_health_is_open_and_reveals_nothing():
    response = httpx2.get(URL.replace("/mcp", "/health/ready"))
    assert (response.status_code, response.json()) == (200, {"status": "ready"})


def test_unexpected_host_is_refused(bench):
    token = sign_scope(scope_of(bench), SIGNING_KEY, timedelta(minutes=1))
    response = httpx2.post(URL, json={}, headers={"Authorization": f"Bearer {token}",
                                                  "Host": "evil.example"})
    assert response.status_code == 421


def test_reads_never_cross_workspaces(make_workbench):
    alice, bob = make_workbench(), make_workbench()
    history = call(scope_of(alice), "search_activity", {"record_numbers": ["CA-1001"]})
    ids = {e["activity_id"] for e in history.structured_content["entries"]}
    assert ids and ids <= {str(a.id) for a in alice.activities(alice.record("CA-1001").id)}
    assert not ids & {str(a.id) for a in bob.activities(bob.record("CA-1001").id)}


def test_pagination_covers_everything_once(bench):
    async def use(client):
        seen, offset = [], 0
        while offset is not None:
            page = (await client.call_tool(
                "search_records", {"limit": 20, "offset": offset})).structured_content
            seen += [r["record_number"] for r in page["records"]]
            offset = page["next_offset"]
        return seen, page["total"]

    seen, total = session(scope_of(bench), use)
    assert len(seen) == len(set(seen)) == total == 45


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("search_records", {"limit": 500}),
        ("search_records", {"record_type": "everything"}),
        ("get_record", {"record_numbers": []}),
        ("get_record", {"record_numbers": ["CA-1001"] * 11}),
        ("get_record", {"record_numbers": ["1; DROP TABLE users"]}),
        ("propose_update", {"record_number": "CA-1001", "observed_version": 1, "reason": "x",
                            "changes": {"title": "new"}}),
    ],
)
def test_out_of_bounds_arguments_are_rejected(bench, name, arguments):
    result = call(scope_of(bench), name, arguments)
    assert result.is_error and "validation error" in result.content[0].text


PROPOSAL = {"record_number": "CA-1001", "observed_version": 1, "reason": "Delay",
            "changes": {"owner": "Grace Kim"}}


def test_read_only_token_cannot_propose(bench):
    result = call(scope_of(bench, can_propose=False), "propose_update", PROPOSAL,
                  {OPERATION_META_KEY: str(bench.operation())})
    assert error_code(result) == "read_only_request"


def test_operation_key_must_belong_to_this_run(bench):
    run = investigate(bench, "Why is CA-1001 late?").run
    scope = scope_of(bench, run_id=run.id)
    assert error_code(call(scope, "propose_update", PROPOSAL)) == "operation_key_required"
    unknown = {OPERATION_META_KEY: str(uuid.uuid4())}
    assert error_code(call(scope, "propose_update", PROPOSAL, unknown)) == "unknown_operation"
    other_run = {OPERATION_META_KEY: str(issue_operation(bench.app, bench.actor))}
    assert error_code(call(scope, "propose_update", PROPOSAL, other_run)) == "unknown_operation"
