"""The MCP service: Streamable HTTP, authenticated on every call, stateless."""

import logging

from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse

from qualiguard.clock import Clock
from qualiguard.config import McpSettings
from qualiguard.db import make_engine, make_session_factory
from qualiguard.mcp_service.tools import register_tools
from qualiguard.run_token import verify_scope

logger = logging.getLogger(__name__)


class RunTokenVerifier:
    def __init__(self, key: str) -> None:
        self._key = key

    async def verify_token(self, token: str) -> AccessToken | None:
        scope = verify_scope(token, self._key)
        if scope is None:
            return None
        return AccessToken(
            token=token, client_id="qualiguard-api", scopes=[], claims={"scope": scope}
        )


def create_app(settings: McpSettings | None = None) -> Starlette:
    logging.basicConfig(level=logging.INFO)
    settings = settings or McpSettings()
    engine = make_engine(settings.database_url.get_secret_value(), settings.db_pool_size)
    sessions = make_session_factory(engine)
    server = MCPServer(
        "qualiguard",
        version="1.0.0",
        token_verifier=RunTokenVerifier(settings.mcp_signing_key.get_secret_value()),
        # No OAuth server exists: our verifier checks issuer, audience and expiry itself.
        auth=AuthSettings(issuer_url="https://qualiguard.invalid", resource_server_url=None),
        log_level="WARNING",
    )
    register_tools(server, sessions, Clock(settings.business_timezone))

    @server.custom_route("/health/live", methods=["GET"])
    async def live(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok"})

    @server.custom_route("/health/ready", methods=["GET"])
    async def ready(_: Request) -> JSONResponse:
        def ping() -> None:
            with sessions() as session:
                session.execute(text("SELECT 1"))

        try:
            await run_in_threadpool(ping)
        except SQLAlchemyError:
            logger.warning("Readiness check failed", exc_info=True)
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return JSONResponse({"status": "ready"})

    return server.streamable_http_app(
        stateless_http=True,  # any instance can answer; nothing is lost when it sleeps
        json_response=True,
        max_request_body_size=64 * 1024,
        transport_security=TransportSecuritySettings(allowed_hosts=settings.hosts),
    )
