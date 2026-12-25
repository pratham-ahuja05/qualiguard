from fastapi import APIRouter
from sqlalchemy import text

from qualiguard.api.deps import Context

router = APIRouter(prefix="/api/health", tags=["health"])


@router.get("/live")
def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
def ready(context: Context) -> dict[str, str]:
    with context.sessions() as session:
        session.execute(text("SELECT 1"))
    return {"status": "ready"}
