"""Expected failures. The API layer turns each one into the same JSON shape."""

from typing import Any


class AppError(Exception):
    http_status = 400
    code = "bad_request"

    def __init__(
        self, message: str, *, code: str | None = None, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.code
        self.details = details or {}


class AuthenticationError(AppError):
    http_status = 401
    code = "not_authenticated"


class ForbiddenError(AppError):
    http_status = 403
    code = "forbidden"


class NotFoundError(AppError):
    """Also used for another workspace's IDs, so existence is never revealed."""

    http_status = 404
    code = "not_found"


class ConflictError(AppError):
    http_status = 409
    code = "conflict"


class RuleViolation(AppError):
    http_status = 422
    code = "rule_violation"


class LimitReachedError(AppError):
    http_status = 429
    code = "limit_reached"


class UnavailableError(AppError):
    http_status = 503
    code = "temporarily_unavailable"
