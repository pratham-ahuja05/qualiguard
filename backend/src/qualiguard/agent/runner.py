"""Runs investigations as background tasks, independent of any HTTP request."""

import asyncio
import logging
import uuid
from collections.abc import Callable
from typing import Any

import httpx2
from starlette.concurrency import run_in_threadpool

from qualiguard.agent.journal import RunLost
from qualiguard.agent.loop import Investigation, Result, RunRequest
from qualiguard.agent.model import Model
from qualiguard.clock import Clock
from qualiguard.config import ApiSettings
from qualiguard.db import SessionFactory
from qualiguard.run_token import RunScope
from qualiguard.services import runs
from qualiguard.services.audit import Actor
from qualiguard.services.limits import GLOBAL, add_usage, consume_daily
from qualiguard.services.proposals import issue_operation

logger = logging.getLogger(__name__)

RENEW_SECONDS = 5


class DatabaseJournal:
    """Saves each step in PostgreSQL. Browsers read events only from there."""

    def __init__(self, sessions: SessionFactory, actor: Actor, clock: Clock, daily_calls: int):
        self._sessions = sessions
        self._actor = actor
        self._clock = clock
        self._daily_calls = daily_calls

    async def emit(self, event_type: str, **data: Any) -> None:
        saved = await run_in_threadpool(
            runs.append_event, self._sessions, self._actor.run_id, event_type, data
        )
        if not saved:
            raise RunLost

    async def issue_operation(self) -> str:
        return str(await run_in_threadpool(issue_operation, self._sessions, self._actor))

    async def allow_model_call(self) -> bool:
        def consume() -> bool:
            with self._sessions.begin() as session:
                return consume_daily(session, GLOBAL, "model_call", self._clock.business_date(),
                                     self._daily_calls)

        return await run_in_threadpool(consume)

    async def record_tokens(self, amount: int) -> None:
        def add() -> None:
            with self._sessions.begin() as session:
                add_usage(session, GLOBAL, "model_tokens", self._clock.business_date(), amount)

        if amount:
            await run_in_threadpool(add)


class AgentRunner:
    def __init__(
        self, settings: ApiSettings, sessions: SessionFactory, clock: Clock, model: Model
    ) -> None:
        self._settings = settings
        self._sessions = sessions
        self._clock = clock
        self._model = model
        self._tasks: set[asyncio.Task[None]] = set()
        # Replaced only by tests that simulate network failures.
        self.make_transport: Callable[[], httpx2.AsyncBaseTransport | None] = lambda: None

    def launch(self, started: runs.StartedRun, actor: Actor) -> None:
        """Must be called on the event loop. The task outlives the request."""
        task = asyncio.create_task(self._execute(started, actor))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _execute(self, started: runs.StartedRun, actor: Actor) -> None:
        run_id = started.run.id
        intent = started.intent
        scope = RunScope(
            run_id=run_id,
            workspace_id=actor.workspace_id,
            user_id=actor.user_id,
            correlation_id=actor.correlation_id,
            can_propose=intent.kind == "change",
            reviewer_note=intent.note,
        )
        journal = DatabaseJournal(
            self._sessions, actor, self._clock, self._settings.global_daily_model_calls
        )
        investigation = Investigation(
            RunRequest(started.text, intent, scope), self._settings, self._model, journal,
            self.make_transport(),
        )
        renewing = asyncio.create_task(self._keep_lease(run_id))
        try:
            result = await investigation.run()
        except asyncio.CancelledError:
            result = Result("interrupted", "interrupted", runs.INTERRUPTED)
        except Exception as error:
            if _contains(error, RunLost):
                logger.warning("Run %s was already closed elsewhere", run_id)
                return
            logger.exception("Run %s failed", run_id)
            result = Result("failed", "internal_error", "The investigation stopped because of an "
                            "unexpected error. Saved proposals can still be reviewed.")
        finally:
            renewing.cancel()
        try:
            await run_in_threadpool(
                runs.finish_run, self._sessions, run_id, status=result.status, code=result.code,
                message=result.message, answer=result.answer,
            )
        except Exception:
            # The lease will expire and the run will be closed as interrupted.
            logger.exception("Run %s could not be closed", run_id)

    async def _keep_lease(self, run_id: uuid.UUID) -> None:
        """Covers long waits, such as a slow model call, when no event is written."""
        while True:
            await asyncio.sleep(RENEW_SECONDS)
            try:
                await run_in_threadpool(runs.renew_lease, self._sessions, run_id)
            except Exception:
                logger.warning("Lease renewal failed for run %s", run_id, exc_info=True)


def _contains(error: BaseException, kind: type[BaseException]) -> bool:
    if isinstance(error, BaseExceptionGroup):
        return any(_contains(inner, kind) for inner in error.exceptions)
    return isinstance(error, kind)
