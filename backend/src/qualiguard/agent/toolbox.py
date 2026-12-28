"""The agent's only route to quality data: an authenticated MCP client.

It owns timeouts, retries and typed validation. A proposal retry always reuses
its operation key, so a lost response can never create a second proposal.
"""

import asyncio
import json
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx2
from mcp import Client, MCPError
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import ConnectionClosedError, RequestTimeoutError
from pydantic import BaseModel, ValidationError

from qualiguard.agent.model import ToolSpec
from qualiguard.contracts import (
    CALL_META_KEY,
    OPERATION_META_KEY,
    TOOL_NAMES,
    GetRecordResult,
    ProposeUpdateResult,
    SearchActivityResult,
    SearchRecordsResult,
)

RESULT_TYPES: dict[str, type[BaseModel]] = {
    "search_records": SearchRecordsResult,
    "get_record": GetRecordResult,
    "search_activity": SearchActivityResult,
    "propose_update": ProposeUpdateResult,
}
ATTEMPTS = 2
TRANSIENT_CODES = frozenset({"tool_timeout", "tool_unreachable", "temporarily_unavailable"})
MESSAGES = {
    "tool_timeout": "The record service did not answer in time.",
    "tool_unreachable": "The record service could not be reached.",
}


class ToolFailure(Exception):
    def __init__(self, code: str, message: str, *, uncertain: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.uncertain = uncertain  # the change may or may not have been saved


class ToolsUnavailable(Exception):
    """The MCP service could not be used at all."""


@dataclass(frozen=True)
class ToolReply:
    result: BaseModel
    attempts: int


class Toolbox:
    def __init__(
        self, client: Client, *, attempt_seconds: float, remaining: Callable[[], float]
    ) -> None:
        self._client = client
        self._attempt_seconds = attempt_seconds
        self._remaining = remaining

    async def discover(self) -> list[ToolSpec]:
        try:
            listed = (await self._client.list_tools()).tools
        except MCPError as error:
            raise ToolsUnavailable("The record service did not list its tools.") from error
        if {tool.name for tool in listed} != TOOL_NAMES:
            raise ToolsUnavailable("The record service does not offer the expected tools.")
        return [ToolSpec(tool.name, tool.description or "", tool.input_schema) for tool in listed]

    async def call(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        call_id: str,
        operation_id: str | None = None,
        on_retry: Callable[[ToolFailure], Awaitable[None]],
    ) -> ToolReply:
        """Try once, and once more after a transient failure, within the run's time."""
        meta = {CALL_META_KEY: call_id}
        if operation_id:
            meta[OPERATION_META_KEY] = operation_id
        maybe_saved = False
        for attempt in range(1, ATTEMPTS + 1):
            try:
                return ToolReply(await self._attempt(name, arguments, meta), attempt)
            except ToolFailure as failure:
                transient = failure.code in TRANSIENT_CODES
                if transient and operation_id and failure.code != "temporarily_unavailable":
                    maybe_saved = True
                if transient and attempt < ATTEMPTS and self._remaining() > 0:
                    await on_retry(failure)
                    continue
                # A definite refusal on the retry means the first try saved nothing:
                # a saved proposal would have been returned for the same key.
                uncertain = maybe_saved and transient
                raise ToolFailure(failure.code, failure.message, uncertain=uncertain) from failure
        raise AssertionError("unreachable")

    async def _attempt(
        self, name: str, arguments: dict[str, Any], meta: dict[str, str]
    ) -> BaseModel:
        seconds = min(self._attempt_seconds, self._remaining())
        if seconds <= 0:
            raise ToolFailure("tool_timeout", MESSAGES["tool_timeout"])
        try:
            async with asyncio.timeout(seconds):
                result = await self._client.call_tool(name, arguments, meta=meta)
        except (RequestTimeoutError, TimeoutError) as error:
            raise ToolFailure("tool_timeout", MESSAGES["tool_timeout"]) from error
        except ConnectionClosedError as error:
            raise ToolFailure("tool_unreachable", MESSAGES["tool_unreachable"]) from error
        except MCPError as error:
            # The SDK reports an HTTP 5xx, such as a gateway error, this way.
            raise ToolFailure("tool_unreachable", MESSAGES["tool_unreachable"]) from error
        except (ValidationError, RuntimeError) as error:
            raise _invalid_result(operation=OPERATION_META_KEY in meta) from error
        if result.is_error:
            raise _parse_error("".join(getattr(part, "text", "") for part in result.content))
        try:
            return RESULT_TYPES[name].model_validate(result.structured_content)
        except ValidationError as error:
            raise _invalid_result(operation=OPERATION_META_KEY in meta) from error


def _invalid_result(*, operation: bool) -> ToolFailure:
    return ToolFailure("invalid_tool_result", "The record service sent an unreadable answer.",
                       uncertain=operation)


def _parse_error(text: str) -> ToolFailure:
    """Our tools send JSON after the SDK's prefix. Anything else is an argument or crash error."""
    start = text.find("{")
    if start >= 0:
        try:
            body = json.loads(text[start:])
            return ToolFailure(str(body["code"]), str(body["message"]))
        except (ValueError, KeyError, TypeError):
            pass
    if "validation error" in text:
        detail = re.sub(r"\s*For further information visit \S+", "", text)
        return ToolFailure("invalid_arguments", detail[:600])
    return ToolFailure("tool_failed", "The record service failed to run this step.")


@asynccontextmanager
async def open_toolbox(
    url: str,
    token: str,
    *,
    attempt_seconds: float,
    remaining: Callable[[], float],
    transport: httpx2.AsyncBaseTransport | None = None,
) -> AsyncIterator[Toolbox]:
    async with httpx2.AsyncClient(
        headers={"Authorization": f"Bearer {token}"}, timeout=attempt_seconds, transport=transport
    ) as http:
        streams = streamable_http_client(
            url, http_client=http, keep_open_on_network_error=True
        )
        client = Client(streams, read_timeout_seconds=attempt_seconds)
        try:
            await client.__aenter__()
        except (ExceptionGroup, MCPError, httpx2.HTTPError) as error:
            # The SDK wraps connection failures in exception groups.
            raise ToolsUnavailable("The record service refused the connection.") from error
        try:
            yield Toolbox(client, attempt_seconds=attempt_seconds, remaining=remaining)
        finally:
            await client.__aexit__(None, None, None)


async def wait_until_ready(
    mcp_url: str, limit_seconds: float, on_waiting: Callable[[], Awaitable[None]]
) -> None:
    """Hosted free services sleep. Wait for ours before any model or tool time is spent."""
    url = mcp_url.rsplit("/", 1)[0] + "/health/ready"
    deadline = time.monotonic() + limit_seconds
    announced = False
    async with httpx2.AsyncClient(timeout=10) as http:
        while True:
            try:
                reply = await http.get(url)
                # A host may answer 200 with its own "starting up" page, so check the body.
                if reply.status_code == 200 and reply.json() == {"status": "ready"}:
                    return
            except (httpx2.HTTPError, ValueError):
                pass
            if time.monotonic() >= deadline:
                raise ToolsUnavailable("The record service did not start in time.")
            if not announced:
                announced = True
                await on_waiting()
            await asyncio.sleep(min(2, max(0.05, limit_seconds / 10)))
