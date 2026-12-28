import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Annotated

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from qualiguard.api.deps import Context, CurrentUser, VerifiedActor, current_identity
from qualiguard.api.schemas import (
    ProposalView,
    RunDetail,
    RunEvents,
    RunEventView,
    RunRequestBody,
    RunView,
    UsageView,
)
from qualiguard.errors import AppError
from qualiguard.models import AgentRun, Proposal
from qualiguard.services import runs
from qualiguard.services.limits import GLOBAL, used_today

router = APIRouter(prefix="/api", tags=["investigations"])

POLL_SECONDS = 0.3
HEARTBEAT_SECONDS = 10
MAX_STREAM_SECONDS = 100  # Vercel ends a proxied request at 120 s; the browser resumes


@router.post("/runs", status_code=202)
async def start(body: RunRequestBody, actor: VerifiedActor, context: Context) -> RunView:
    started = await run_in_threadpool(
        runs.start_run,
        context.sessions,
        actor,
        context.settings,
        context.clock,
        message=body.message.strip(),
        request_key=body.request_key,
        continues_run_id=body.continues_run_id,
    )
    if started.is_new and started.run.status == "running":
        context.runner.launch(started, replace(actor, run_id=started.run.id))
    return RunView.model_validate(started.run)


@router.get("/runs")
def list_runs(
    identity: CurrentUser, context: Context, limit: Annotated[int, Query(ge=1, le=50)] = 20
) -> list[RunView]:
    """Newest last, ready to show as a conversation."""
    with context.sessions() as session:
        rows = session.scalars(
            select(AgentRun)
            .where(AgentRun.workspace_id == identity.workspace_id)
            .order_by(AgentRun.created_at.desc())
            .limit(limit)
        ).all()
        return [RunView.model_validate(row) for row in reversed(rows)]


@router.get("/runs/{run_id}")
def get_run(run_id: uuid.UUID, identity: CurrentUser, context: Context) -> RunDetail:
    with context.sessions() as session:
        run = runs.get_run(session, identity.workspace_id, run_id)
        proposals = session.scalars(
            select(Proposal)
            .where(Proposal.workspace_id == identity.workspace_id, Proposal.run_id == run_id)
            .order_by(Proposal.created_at, Proposal.id)
        )
        return RunDetail(
            run=RunView.model_validate(run),
            proposals=[ProposalView.model_validate(row) for row in proposals],
        )


@router.get("/runs/{run_id}/events")
def list_events(
    run_id: uuid.UUID,
    identity: CurrentUser,
    context: Context,
    after: Annotated[int, Query(ge=0)] = 0,
) -> RunEvents:
    """Polling fallback for networks or proxies that break streaming."""
    events, finished = runs.events_after(context.sessions, identity.workspace_id, run_id, after)
    return RunEvents(
        events=[RunEventView.model_validate(event) for event in events], finished=finished
    )


@router.get("/runs/{run_id}/stream")
async def stream(
    run_id: uuid.UUID,
    request: Request,
    identity: CurrentUser,
    context: Context,
    last_event_id: Annotated[str | None, Header()] = None,
) -> StreamingResponse:
    """Replay saved events after Last-Event-ID, then follow new ones. Never starts work."""
    after = int(last_event_id) if last_event_id and last_event_id.isdecimal() else 0
    # Checked before the response starts, so a wrong ID is a normal 404.
    await run_in_threadpool(
        runs.events_after, context.sessions, identity.workspace_id, run_id, after
    )

    async def follow() -> AsyncIterator[str]:
        position = after
        opened = last_sent = time.monotonic()
        while time.monotonic() - opened < MAX_STREAM_SECONDS:
            events, finished = await run_in_threadpool(
                runs.events_after, context.sessions, identity.workspace_id, run_id, position
            )
            for event in events:
                position = event.seq
                view = RunEventView.model_validate(event).model_dump(mode="json")
                yield f"id: {event.seq}\nevent: step\ndata: {json.dumps(view)}\n\n"
                last_sent = time.monotonic()
            if finished:
                yield "event: end\ndata: {}\n\n"
                return
            if time.monotonic() - last_sent >= HEARTBEAT_SECONDS:
                try:  # a signed-out browser must not keep listening
                    await run_in_threadpool(current_identity, request, context)
                except AppError:
                    return
                yield ": heartbeat\n\n"
                last_sent = time.monotonic()
            await asyncio.sleep(POLL_SECONDS)

    return StreamingResponse(
        follow(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
    )


@router.get("/usage")
def usage(identity: CurrentUser, context: Context) -> UsageView:
    settings, today = context.settings, context.clock.business_date()
    with context.sessions() as session:
        mine = used_today(session, f"workspace:{identity.workspace_id}", runs.RUNS_METRIC, today)
        everyone = used_today(session, GLOBAL, runs.RUNS_METRIC, today)
        calls = used_today(session, GLOBAL, "model_call", today)
    return UsageView(
        model_label=settings.model_label,
        model_is_live=settings.model_provider != "fake",
        runs_used=mine,
        runs_limit=settings.visitor_daily_runs,
        demo_available=everyone < settings.global_daily_runs
        and calls < settings.global_daily_model_calls,
    )
