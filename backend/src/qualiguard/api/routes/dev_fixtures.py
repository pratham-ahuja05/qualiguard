"""Local fixture proposals. This router is never mounted in production.

Fixtures take the path the MCP service will take: qg_app issues the operation
key, then qg_mcp creates the proposal.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta

from fastapi import APIRouter
from sqlalchemy import select

from qualiguard.api.deps import Context, CurrentUser, VerifiedActor
from qualiguard.api.schemas import FixtureResult, FixtureScenario
from qualiguard.domain.rules import RequestedChange
from qualiguard.errors import NotFoundError, UnavailableError
from qualiguard.models import Activity, QualityRecord
from qualiguard.services.proposals import ProposalRequest, create_proposal, issue_operation

router = APIRouter(prefix="/api/dev/fixtures", tags=["local fixtures"])


def next_january_15(today: date) -> date:
    this_year = date(today.year, 1, 15)
    return this_year if today <= this_year else date(today.year + 1, 1, 15)


def _extend(record: QualityRecord, today: date) -> RequestedChange:
    target = next_january_15(today)
    if record.due_date >= target:
        target = record.due_date + timedelta(days=14)
    return RequestedChange(due_date=target)


@dataclass(frozen=True)
class Scenario:
    label: str
    record_number: str
    reason: str
    changes: tuple[Callable[[QualityRecord, date], RequestedChange], ...]


SCENARIOS = {
    "extend": Scenario(
        "Move an overdue due date to January 15",
        "CA-1001",
        "The new sensor will take four weeks to arrive.",
        (_extend,),
    ),
    "critical": Scenario(
        "Extend a critical action a fourth time",
        "CA-1005",
        "The customer has not approved the new welding settings yet.",
        (_extend,),
    ),
    "close": Scenario(
        "Close an action with verified evidence",
        "CA-1009",
        "Thirty boxes in a row were checked, and all labels were right.",
        (lambda record, today: RequestedChange(status="closed"),),
    ),
    "competing": Scenario(
        "Two competing proposals for one record",
        "CA-1002",
        "The sensor bracket cannot be made while the workshop is closed.",
        (
            _extend,
            lambda record, today: RequestedChange(
                owner="Tom Haldane" if record.owner != "Tom Haldane" else "Marcus Oduya"
            ),
        ),
    ),
}


@router.get("")
def list_scenarios(identity: CurrentUser) -> list[FixtureScenario]:
    return [FixtureScenario(key=key, label=item.label) for key, item in SCENARIOS.items()]


@router.post("/{key}", status_code=201)
def create_fixture(key: str, actor: VerifiedActor, context: Context) -> FixtureResult:
    scenario = SCENARIOS.get(key)
    if scenario is None:
        raise NotFoundError("Unknown fixture.")
    if context.fixture_sessions is None:
        raise UnavailableError("Fixtures are not configured.")
    with context.sessions() as session:
        record = session.scalars(
            select(QualityRecord).where(
                QualityRecord.workspace_id == actor.workspace_id,
                QualityRecord.record_number == scenario.record_number,
            )
        ).one()
        # Link the newest relevant entry: closure evidence if closing, else a note.
        kind = "closure_evidence" if key == "close" else "note"
        evidence = session.scalars(
            select(Activity.id)
            .where(Activity.record_id == record.id, Activity.kind == kind)
            .order_by(Activity.occurred_at.desc())
            .limit(1)
        ).all()
    ids: list[uuid.UUID] = []
    for change in scenario.changes:
        request = ProposalRequest(
            record_id=record.id,
            observed_version=record.version,
            change=change(record, context.clock.business_date()),
            reason=scenario.reason,
            evidence_ids=evidence,
        )
        ids.append(
            create_proposal(
                context.fixture_sessions,
                actor,
                issue_operation(context.sessions, actor),
                request,
                origin="fixture",
                clock=context.clock,
            )
        )
    return FixtureResult(proposal_ids=ids)
