"""Run investigations against the real MCP container, with scripted models and faults."""

import asyncio
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

import httpx2
from sqlalchemy import select

from conftest import Workbench, api_settings
from qualiguard.agent.fake import FakeModel
from qualiguard.agent.model import Conversation, ModelReply, ToolCall
from qualiguard.agent.runner import AgentRunner
from qualiguard.models import AgentRun, Operation, Proposal, RunEvent
from qualiguard.services.runs import start_run


@dataclass
class Investigated:
    run: AgentRun
    events: list[RunEvent]
    proposals: list[Proposal]
    operations: int

    def of(self, event_type: str) -> list[dict[str, Any]]:
        return [event.data for event in self.events if event.event_type == event_type]

    @property
    def notices(self) -> str:
        return " ".join(self.run.answer["notices"])

    def finding(self, number: str) -> dict[str, Any]:
        return next(f for f in self.run.answer["findings"] if f["record_number"] == number)


def investigate(
    bench: Workbench, message: str, *, model=None, transport=None, continues=None, **overrides
) -> Investigated:
    settings = api_settings(**overrides)

    async def execute() -> uuid.UUID:
        actor = bench.new_actor()
        started = start_run(
            bench.app, actor, settings, bench.clock, message=message, request_key=uuid.uuid4(),
            continues_run_id=continues,
        )
        if started.run.status == "running":
            runner = AgentRunner(settings, bench.app, bench.clock, model or FakeModel())
            runner.make_transport = lambda: transport
            await runner._execute(started, replace(actor, run_id=started.run.id))
        return started.run.id

    return load(bench, asyncio.run(execute()))


def load(bench: Workbench, run_id: uuid.UUID) -> Investigated:
    with bench.app() as session:
        return Investigated(
            run=session.get_one(AgentRun, run_id),
            events=list(session.scalars(
                select(RunEvent).where(RunEvent.run_id == run_id).order_by(RunEvent.seq))),
            proposals=list(session.scalars(
                select(Proposal).where(Proposal.run_id == run_id).order_by(Proposal.created_at))),
            operations=len(session.scalars(
                select(Operation).where(Operation.run_id == run_id)).all()),
        )


Step = ModelReply | Exception | Callable[[Conversation], ModelReply]


class ScriptedModel:
    """Plays back replies, so tests can make the model misbehave on purpose."""

    def __init__(self, *steps: Step) -> None:
        self._steps = list(steps)
        self.conversations: list[Conversation] = []

    async def generate(self, conversation: Conversation) -> ModelReply:
        self.conversations.append(conversation)
        step = self._steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step if isinstance(step, ModelReply) else step(conversation)


def calls(*items: tuple[str, dict[str, Any]]) -> ModelReply:
    return ModelReply(calls=tuple(
        ToolCall(f"scripted-{i}", name, args) for i, (name, args) in enumerate(items)
    ))


def answer(summary="Done.", findings=(), **extra) -> ModelReply:
    return ModelReply(text=json.dumps({"summary": summary, "findings": list(findings), **extra}))


def read(*numbers: str) -> ModelReply:
    return calls(("get_record", {"record_numbers": list(numbers)}),
                 ("search_activity", {"record_numbers": list(numbers)}))


def last_results(conversation: Conversation) -> dict[str, dict[str, Any]]:
    turn = next(t for t in reversed(conversation.turns) if isinstance(t, list))
    return {outcome.call.name: outcome.content for outcome in turn}


class FaultyTransport(httpx2.AsyncBaseTransport):
    """Fails chosen tool calls on the wire. "lose" forwards the call, then drops the reply."""

    def __init__(self, tool: str, faults: list[str]) -> None:
        self._real = httpx2.AsyncHTTPTransport()
        self._tool = tool
        self._faults = faults

    async def handle_async_request(self, request):
        body = json.loads(await request.aread() or b"{}")
        targeted = (
            isinstance(body, dict)
            and body.get("method") == "tools/call"
            and body["params"]["name"] == self._tool
        )
        fault = self._faults.pop(0) if targeted and self._faults else None
        if fault == "refuse":
            raise httpx2.ConnectError("simulated", request=request)
        if fault == "hang":
            await asyncio.sleep(30)
        response = await self._real.handle_async_request(request)
        if fault == "lose":
            await response.aread()
            raise httpx2.ReadError("simulated", request=request)
        return response

    async def aclose(self) -> None:
        await self._real.aclose()
