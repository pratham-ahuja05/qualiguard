"""Plain ASGI middleware. It never buffers bodies, so event streams work."""

import json
import uuid

from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class HostGuardMiddleware(TrustedHostMiddleware):
    """Checks Host everywhere except health, which hosts may probe by an internal name."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"].startswith("/api/health/"):
            await self.app(scope, receive, send)
        else:
            await super().__call__(scope, receive, send)


class RequestGuardMiddleware:
    """Adds a correlation ID and no-store, and blocks unsafe cross-origin requests."""

    def __init__(self, app: ASGIApp, allowed_origins: list[str]) -> None:
        self.app = app
        self.allowed_origins = frozenset(allowed_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        correlation_id = uuid.uuid4()
        scope.setdefault("state", {})["correlation_id"] = correlation_id

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Correlation-ID"] = str(correlation_id)
                headers["Cache-Control"] = "no-store"
                headers["X-Content-Type-Options"] = "nosniff"
            await send(message)

        origin = Headers(scope=scope).get("origin")
        if (
            scope["method"] not in SAFE_METHODS
            and origin is not None
            and origin not in self.allowed_origins
        ):
            body = json.dumps(
                error_body("origin_not_allowed", "This origin is not allowed.", correlation_id)
            ).encode()
            headers = [(b"content-type", b"application/json")]
            await send_with_headers(
                {"type": "http.response.start", "status": 403, "headers": headers}
            )
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send_with_headers)


def error_body(
    code: str, message: str, correlation_id: uuid.UUID, details: dict | None = None
) -> dict:
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details or {},
            "correlation_id": str(correlation_id),
        }
    }
