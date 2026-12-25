"""Persistence for agent runs: starting, ordered events, leases and recovery.

A running row holds a lease. Every event write renews it in the same statement
that takes the next sequence number, and only while the run is still running.
A worker whose run was marked interrupted therefore cannot write anything more.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import func, insert, select, text, update
from sqlalchemy.orm import Session

from qualiguard.clock import Clock
from qualiguard.config import ApiSettings
from qualiguard.db import SessionFactory
from qualiguard.domain.intent import Intent, parse_intent
from qualiguard.errors import ConflictError, LimitReachedError, NotFoundError
from qualiguard.models import AgentRun, RunEvent, TeamMember
from qualiguard.services.audit import Actor
from qualiguard.services.limits import GLOBAL, consume_daily

LEASE = timedelta(seconds=20)
START_LOCK_ID = 7_301_002
MAX_CLARIFICATIONS = 3
RUNS_METRIC = "investigation"
INTERRUPTED = (
    "The investigation stopped before it finished because the server restarted or lost its "
    "connection. Saved proposals are still in the approval inbox. You can ask again."
)


@dataclass(frozen=True)
class StartedRun:
    run: AgentRun
    intent: Intent
    text: str
    is_new: bool


def start_run(
    sessions: SessionFactory,
    actor: Actor,
    settings: ApiSettings,
    clock: Clock,
    *,
    message: str,
    request_key: uuid.UUID,
    continues_run_id: uuid.UUID | None,
) -> StartedRun:
    """Create a run once per request key, within every usage limit, in one transaction."""
    with sessions.begin() as session:
        # Serialises starts, so the active-run limit is exact. Held for a few milliseconds.
        session.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": START_LOCK_ID})
        _interrupt_abandoned(session)
        existing = session.scalar(
            select(AgentRun).where(
                AgentRun.workspace_id == actor.workspace_id, AgentRun.request_key == request_key
            )
        )
        if existing is not None:
            if existing.request_text != message:
                raise ConflictError("This request was already used for a different question.",
                                    code="request_key_reused")
            return StartedRun(existing, Intent("read"), message, is_new=False)

        earlier = _clarification_chain(session, actor.workspace_id, continues_run_id)
        texts = [run.request_text for run in earlier] + [message]
        team = session.scalars(
            select(TeamMember.name).where(TeamMember.workspace_id == actor.workspace_id)
        ).all()
        intent = parse_intent(
            texts[0], today=clock.business_date(), team=team, clarifications=texts[1:]
        )
        needs_model = intent.kind != "clarify"
        if needs_model:
            _check_limits(session, actor, settings, clock)
        run = AgentRun(
            workspace_id=actor.workspace_id,
            requested_by=actor.user_id,
            request_text=message,
            request_key=request_key,
            continues_run_id=continues_run_id,
            intent=intent.to_json(),
            model_label=settings.model_label,
        )
        if not needs_model:
            run.status = "needs_clarification"
            run.outcome_code = "unclear_request"
            run.outcome_message = intent.question
            run.finished_at = clock.now()
        session.add(run)
        session.flush()
        events: list[tuple[str, dict[str, Any]]] = [
            ("run_started", {"mode": intent.kind, "field": intent.field, "value": intent.value,
                             "note": intent.note, "model": settings.model_label})
        ]
        if needs_model:
            _renew(session, run.id)
        else:
            events.append(("run_finished", {"status": run.status, "code": run.outcome_code,
                                            "message": intent.question}))
        for seq, (event_type, data) in enumerate(events, start=1):
            session.add(RunEvent(run_id=run.id, seq=seq, event_type=event_type, data=data))
        session.execute(
            update(AgentRun).where(AgentRun.id == run.id).values(next_seq=len(events) + 1)
        )
        session.refresh(run)
        return StartedRun(run, intent, "\n".join(texts), is_new=True)


def append_event(
    sessions: SessionFactory, run_id: uuid.UUID, event_type: str, data: dict[str, Any]
) -> bool:
    """Save the next event and renew the lease. False means this run is no longer ours."""
    with sessions.begin() as session:
        seq = _renew(session, run_id, take_seq=True)
        if seq is None:
            return False
        session.execute(
            insert(RunEvent).values(run_id=run_id, seq=seq, event_type=event_type, data=data)
        )
        return True


def renew_lease(sessions: SessionFactory, run_id: uuid.UUID) -> bool:
    with sessions.begin() as session:
        return _renew(session, run_id) is not None


def finish_run(
    sessions: SessionFactory,
    run_id: uuid.UUID,
    *,
    status: str,
    code: str,
    message: str,
    answer: dict[str, Any] | None = None,
) -> bool:
    with sessions.begin() as session:
        return _finish(session, run_id, status, code, message, answer)


def interrupt_abandoned(sessions: SessionFactory) -> None:
    """Close runs whose worker stopped renewing. Their proposals are left untouched."""
    with sessions.begin() as session:
        _interrupt_abandoned(session)


def get_run(session: Session, workspace_id: uuid.UUID, run_id: uuid.UUID) -> AgentRun:
    run = session.scalar(
        select(AgentRun).where(AgentRun.workspace_id == workspace_id, AgentRun.id == run_id)
    )
    if run is None:
        raise NotFoundError("Investigation not found.")
    return run


def events_after(
    sessions: SessionFactory, workspace_id: uuid.UUID, run_id: uuid.UUID, after: int
) -> tuple[Sequence[RunEvent], bool]:
    """Events past `after`, and whether the run has ended."""
    with sessions() as session:
        run = get_run(session, workspace_id, run_id)
        abandoned = run.status == "running" and run.lease_expires_at < session.scalar(
            select(func.now())
        )
    if abandoned:
        interrupt_abandoned(sessions)
    with sessions() as session:
        # Status first: once a run has ended, no later event can exist.
        finished = get_run(session, workspace_id, run_id).status != "running"
        events = session.scalars(
            select(RunEvent)
            .where(RunEvent.run_id == run_id, RunEvent.seq > after)
            .order_by(RunEvent.seq)
        ).all()
    return events, finished


def _clarification_chain(
    session: Session, workspace_id: uuid.UUID, run_id: uuid.UUID | None
) -> list[AgentRun]:
    """The question being clarified, oldest first."""
    chain: list[AgentRun] = []
    while run_id is not None:
        run = get_run(session, workspace_id, run_id)
        if run.status != "needs_clarification" or len(chain) >= MAX_CLARIFICATIONS:
            raise ConflictError("This question can no longer be continued. Please ask it again in "
                                "full.", code="cannot_continue")
        chain.insert(0, run)
        run_id = run.continues_run_id
    return chain


def _check_limits(session: Session, actor: Actor, settings: ApiSettings, clock: Clock) -> None:
    active = session.scalars(
        select(AgentRun.workspace_id).where(AgentRun.status == "running")
    ).all()
    if actor.workspace_id in active:
        raise ConflictError("An investigation is already running. Wait for it to finish.",
                            code="run_in_progress")
    if len(active) >= settings.max_active_runs:
        raise LimitReachedError("The demo is busy. Try again in a minute.", code="demo_busy")
    today = clock.business_date()
    # Raising rolls back both counters, so a refused start costs nothing.
    if not consume_daily(session, f"workspace:{actor.workspace_id}", RUNS_METRIC, today,
                         settings.visitor_daily_runs):
        raise LimitReachedError("You have used today's investigations. Records and approvals "
                                "still work.", code="visitor_quota")
    if not consume_daily(session, GLOBAL, RUNS_METRIC, today, settings.global_daily_runs):
        raise LimitReachedError("The demo has used today's investigations. Records and approvals "
                                "still work.", code="demo_quota")


def _renew(session: Session, run_id: uuid.UUID, *, take_seq: bool = False) -> int | None:
    return session.scalar(
        update(AgentRun)
        .where(AgentRun.id == run_id, AgentRun.status == "running")
        .values(
            lease_expires_at=func.clock_timestamp() + LEASE,
            next_seq=AgentRun.next_seq + (1 if take_seq else 0),
        )
        .returning(AgentRun.next_seq - (1 if take_seq else 0))
        .execution_options(synchronize_session=False)
    )


def _interrupt_abandoned(session: Session) -> None:
    expired = session.scalars(
        select(AgentRun.id).where(
            AgentRun.status == "running", AgentRun.lease_expires_at < func.clock_timestamp()
        )
    ).all()
    for run_id in expired:
        _finish(session, run_id, "interrupted", "interrupted", INTERRUPTED, None)


def _finish(
    session: Session,
    run_id: uuid.UUID,
    status: str,
    code: str,
    message: str,
    answer: dict[str, Any] | None,
) -> bool:
    seq = session.scalar(
        update(AgentRun)
        .where(AgentRun.id == run_id, AgentRun.status == "running")
        .values(
            status=status,
            outcome_code=code,
            outcome_message=message,
            answer=answer,
            finished_at=func.clock_timestamp(),
            next_seq=AgentRun.next_seq + 1,
        )
        .returning(AgentRun.next_seq - 1)
        .execution_options(synchronize_session=False)
    )
    if seq is None:
        return False
    session.execute(
        insert(RunEvent).values(
            run_id=run_id,
            seq=seq,
            event_type="run_finished",
            data={"status": status, "code": code, "message": message},
        )
    )
    return True
