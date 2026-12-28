from typing import Literal

from fastapi import APIRouter
from sqlalchemy import select

from qualiguard.api.deps import Context, CurrentUser, VerifiedActor
from qualiguard.api.schemas import LabOverview, LabRunView
from qualiguard.lab.experiments import METRIC
from qualiguard.models import LabRun
from qualiguard.services.limits import used_today

router = APIRouter(prefix="/api/lab", tags=["reliability lab"])

Experiment = Literal["ten_approvals", "stale_edit", "delayed_reply", "malicious_note"]


@router.get("")
def overview(identity: CurrentUser, context: Context) -> LabOverview:
    """This visitor's own measured results, newest first."""
    with context.sessions() as session:
        rows = session.scalars(
            select(LabRun).where(LabRun.workspace_id == identity.workspace_id)
            .order_by(LabRun.created_at.desc()).limit(20)
        )
        used = used_today(session, f"workspace:{identity.workspace_id}", METRIC,
                          context.clock.business_date())
        return LabOverview(runs=[LabRunView.model_validate(row) for row in rows], used=used,
                           limit=context.settings.lab_visitor_daily)


@router.post("/{experiment}")
async def run(experiment: Experiment, actor: VerifiedActor, context: Context) -> LabRunView:
    return LabRunView.model_validate(await context.lab.run(actor, experiment))
