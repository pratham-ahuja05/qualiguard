"""FastAPI application factory."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from qualiguard.agent.fake import FakeModel
from qualiguard.agent.gemini import GeminiModel
from qualiguard.agent.model import Model
from qualiguard.agent.runner import AgentRunner
from qualiguard.api.deps import AppContext
from qualiguard.api.middleware import HostGuardMiddleware, RequestGuardMiddleware, error_body
from qualiguard.api.routes import audit, auth, health, lab, proposals, records, runs
from qualiguard.clock import Clock
from qualiguard.config import ApiSettings
from qualiguard.db import make_engine, make_session_factory
from qualiguard.errors import AppError
from qualiguard.lab.experiments import Lab

logger = logging.getLogger("qualiguard")


def make_model(settings: ApiSettings) -> Model:
    if settings.model_provider == "fake":
        return FakeModel(settings.fake_model_delay_seconds)
    assert settings.gemini_api_key and settings.gemini_model  # checked by ApiSettings
    return GeminiModel(
        settings.gemini_api_key.get_secret_value(),
        settings.gemini_model,
        timeout_seconds=settings.model_call_seconds,
        max_output_tokens=settings.model_max_output_tokens,
    )


def create_app(
    settings: ApiSettings | None = None, clock: Clock | None = None, model: Model | None = None
) -> FastAPI:
    logging.basicConfig(level=logging.INFO)
    settings = settings or ApiSettings()
    engine = make_engine(settings.database_url.get_secret_value(), settings.db_pool_size)
    fixture_engine = None
    if not settings.is_production and settings.fixture_database_url is not None:
        fixture_engine = make_engine(settings.fixture_database_url.get_secret_value(), 2)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        await runner.stop()
        engine.dispose()
        if fixture_engine is not None:
            fixture_engine.dispose()

    sessions = make_session_factory(engine)
    clock = clock or Clock(settings.business_timezone)
    runner = AgentRunner(settings, sessions, clock, model or make_model(settings))
    docs = {} if not settings.is_production else {"docs_url": None, "openapi_url": None}
    app = FastAPI(title="QualiGuard", redoc_url=None, lifespan=lifespan, **docs)
    app.state.context = AppContext(
        settings=settings,
        sessions=sessions,
        clock=clock,
        runner=runner,
        lab=Lab(settings, sessions, clock),
        fixture_sessions=make_session_factory(fixture_engine) if fixture_engine else None,
    )

    for module in (health, auth, records, proposals, runs, audit, lab):
        app.include_router(module.router)
    if fixture_engine is not None:
        from qualiguard.api.routes import dev_fixtures

        app.include_router(dev_fixtures.router)

    app.add_middleware(HostGuardMiddleware, allowed_hosts=settings.hosts)
    app.add_middleware(RequestGuardMiddleware, allowed_origins=settings.origins)
    _add_error_handlers(app)
    return app


def _add_error_handlers(app: FastAPI) -> None:
    def respond(request: Request, status: int, code: str, message: str, details=None):
        body = error_body(code, message, request.state.correlation_id, details)
        return JSONResponse(body, status_code=status)

    @app.exception_handler(AppError)
    async def app_error(request: Request, error: AppError) -> JSONResponse:
        return respond(request, error.http_status, error.code, error.message, error.details)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
        # Submitted values are left out: they could contain a password.
        fields = [{"field": ".".join(map(str, e["loc"])), "problem": e["msg"]}
                  for e in error.errors()]
        return respond(
            request, 422, "invalid_request", "The request is not valid.", {"fields": fields}
        )

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> JSONResponse:
        return respond(request, error.status_code, "http_error", str(error.detail))

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, error: SQLAlchemyError) -> JSONResponse:
        logger.error("Database error %s", request.state.correlation_id, exc_info=error)
        return respond(
            request, 503, "database_unavailable", "The database is unavailable. Try again shortly."
        )
