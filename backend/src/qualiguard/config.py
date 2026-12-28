"""Typed configuration. Production refuses to start with unsafe values."""

from typing import Literal, Self
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings

LOCAL_ONLY_PREFIX = "local-only-"
Environment = Literal["local", "test", "production"]


def _items(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def _raise_if_unsafe(problems: list[str]) -> None:
    if problems:
        raise ValueError("Unsafe production configuration: " + "; ".join(problems))


class ServiceSettings(BaseSettings):
    """Shared by both network services."""

    # Forgetting to set ENVIRONMENT must give the strict behaviour.
    environment: Environment = "production"
    database_url: SecretStr
    mcp_signing_key: SecretStr
    allowed_hosts: str
    business_timezone: str = "Asia/Kolkata"
    db_pool_size: int = 5

    @field_validator("business_timezone")
    @classmethod
    def timezone_exists(cls, value: str) -> str:
        ZoneInfo(value)
        return value

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def hosts(self) -> list[str]:
        return _items(self.allowed_hosts)

    def _shared_problems(self, role: str) -> list[str]:
        problems = []
        if "*" in self.allowed_hosts:
            problems.append("ALLOWED_HOSTS must not contain wildcards")
        key = self.mcp_signing_key.get_secret_value()
        if key.startswith(LOCAL_ONLY_PREFIX) or len(key) < 32:
            problems.append("MCP_SIGNING_KEY is a local default or shorter than 32 characters")
        url = urlsplit(self.database_url.get_secret_value())
        if (url.password or "").startswith(LOCAL_ONLY_PREFIX):
            problems.append("DATABASE_URL uses a local-only password")
        if url.username != role:
            problems.append(f"DATABASE_URL must use the {role} role")
        if parse_qs(url.query).get("sslmode", [""])[0] not in ("require", "verify-full"):
            problems.append("DATABASE_URL must set sslmode=require or verify-full")
        return problems


class McpSettings(ServiceSettings):
    @model_validator(mode="after")
    def refuse_insecure_production(self) -> Self:
        if self.is_production:
            _raise_if_unsafe(self._shared_problems("qg_mcp"))
        return self


class ApiSettings(ServiceSettings):
    fixture_database_url: SecretStr | None = None
    allowed_origins: str
    session_hours: int = 12
    visitor_days: int = 180
    workspace_daily_limit: int = 50

    # How many proxies in front of the API are ours. 0 ignores X-Forwarded-For.
    trusted_proxy_hops: int = Field(default=0, ge=0, le=5)
    login_limit_per_address: int = 20
    login_limit_overall: int = 200

    mcp_url: str
    mcp_ready_seconds: float = 90

    # Always explicit: there is no fallback from a live model to the fake one.
    model_provider: Literal["fake", "gemini"]
    gemini_api_key: SecretStr | None = None
    gemini_model: str | None = None
    fake_model_delay_seconds: float = 0

    run_max_turns: int = 8
    run_max_tool_calls: int = 25
    run_parallel_reads: int = 3
    run_tool_seconds: float = 10
    run_total_seconds: float = 120
    run_max_tokens: int = 150_000
    model_call_seconds: float = 45
    model_retry_waits: tuple[float, ...] = (2, 6)  # seconds before each retry
    model_max_output_tokens: int = 8192

    visitor_daily_runs: int = 5
    global_daily_runs: int = 15
    global_daily_model_calls: int = 120
    max_active_runs: int = 3

    # The Reliability Lab uses no AI, but each experiment writes a few rows.
    lab_visitor_daily: int = 10
    lab_global_daily: int = 60
    lab_ready_seconds: float = 75  # below the host's 120 s limit for one request
    lab_reply_seconds: float = 3

    @model_validator(mode="after")
    def check_model_provider(self) -> Self:
        if self.model_provider == "gemini" and not (self.gemini_api_key and self.gemini_model):
            raise ValueError("MODEL_PROVIDER=gemini needs GEMINI_API_KEY and GEMINI_MODEL")
        return self

    @model_validator(mode="after")
    def refuse_insecure_production(self) -> Self:
        if not self.is_production:
            return self
        problems = self._shared_problems("qg_app")
        if self.fixture_database_url is not None:
            problems.append("FIXTURE_DATABASE_URL must not be set")
        if any(not origin.startswith("https://") for origin in self.origins):
            problems.append("ALLOWED_ORIGINS must use https")
        if not self.mcp_url.startswith("https://"):
            problems.append("MCP_URL must use https")
        if self.model_provider == "fake":
            problems.append("MODEL_PROVIDER must be a live model")
        _raise_if_unsafe(problems)
        return self

    @property
    def origins(self) -> list[str]:
        return _items(self.allowed_origins)

    @property
    def model_label(self) -> str:
        if self.model_provider == "fake":
            return "Test model (not AI)"
        return self.gemini_model or ""

    @property
    def session_cookie(self) -> str:
        return self._cookie_name("qg_session")

    @property
    def visitor_cookie(self) -> str:
        return self._cookie_name("qg_visitor")

    def _cookie_name(self, name: str) -> str:
        # Browsers enforce Secure, Path=/ and no Domain on the __Host- prefix.
        return f"__Host-{name}" if self.is_production else name


class BootstrapSettings(BaseSettings):
    """Used only by the operator step that owns the schema."""

    environment: Environment = "production"
    owner_database_url: SecretStr
    app_db_password: SecretStr
    mcp_db_password: SecretStr
    demo_username: str
    demo_password: SecretStr

    @model_validator(mode="after")
    def refuse_insecure_production(self) -> Self:
        if self.environment != "production":
            return self
        for name in ("app_db_password", "mcp_db_password", "demo_password"):
            value = getattr(self, name).get_secret_value()
            if value.startswith(LOCAL_ONLY_PREFIX) or len(value) < 12:
                raise ValueError(f"{name.upper()} is a local default or shorter than 12 characters")
        return self
