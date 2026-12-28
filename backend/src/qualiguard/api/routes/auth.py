import logging

from fastapi import APIRouter, Request, Response

from qualiguard.api.deps import AppContext, Context, CurrentUser, VerifiedActor
from qualiguard.api.schemas import LoginRequest, SessionView
from qualiguard.services import auth
from qualiguard.services.auth import Identity
from qualiguard.services.limits import throttle_login

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login")
def login(
    body: LoginRequest, request: Request, response: Response, context: Context
) -> SessionView:
    settings = context.settings
    _log_proxy_hops(request)
    throttle_login(
        context.sessions,
        client_address(request, settings.trusted_proxy_hops),
        context.clock.now(),
        settings.login_limit_per_address,
        settings.login_limit_overall,
    )
    result = auth.login(
        context.sessions,
        username=body.username,
        password=body.password,
        visitor_token=request.cookies.get(settings.visitor_cookie),
        previous_session_token=request.cookies.get(settings.session_cookie),
        clock=context.clock,
        session_hours=settings.session_hours,
        workspace_daily_limit=settings.workspace_daily_limit,
    )
    _set_cookie(response, context, settings.session_cookie, result.session_token,
                max_age=settings.session_hours * 3600)
    _set_cookie(response, context, settings.visitor_cookie, result.visitor_token,
                max_age=settings.visitor_days * 86400)
    return _view(result.identity, result.session_token, context)


def _log_proxy_hops(request: Request) -> None:
    """Shows an operator what TRUSTED_PROXY_HOPS should be, without logging any address."""
    count = len(request.headers.get("x-forwarded-for", "").split(",")) \
        if "x-forwarded-for" in request.headers else 0
    logger.info("Login request passed through %d forwarded address entries", count)


def client_address(request: Request, proxy_hops: int) -> str:
    """Trust only the X-Forwarded-For entries our own proxies added, counted from the right."""
    if proxy_hops:
        chain = [part.strip() for part in request.headers.get("x-forwarded-for", "").split(",")]
        if len(chain) >= proxy_hops and chain[-proxy_hops]:
            return chain[-proxy_hops]
    return request.client.host if request.client else "unknown"


@router.get("/session")
def session(request: Request, identity: CurrentUser, context: Context) -> SessionView:
    return _view(identity, request.cookies[context.settings.session_cookie], context)


@router.post("/logout", status_code=204)
def logout(
    request: Request, response: Response, actor: VerifiedActor, context: Context
) -> None:
    """Ends the session but keeps the visitor cookie, so work can be resumed."""
    name = context.settings.session_cookie
    auth.logout(context.sessions, request.cookies[name], context.clock)
    response.delete_cookie(
        name, path="/", httponly=True, samesite="strict", secure=context.settings.is_production
    )


def _set_cookie(
    response: Response, context: AppContext, name: str, value: str, *, max_age: int
) -> None:
    # No Domain attribute, so the cookie is sent only to the exact host that set it.
    response.set_cookie(
        name,
        value,
        max_age=max_age,
        path="/",
        httponly=True,
        samesite="strict",
        secure=context.settings.is_production,
    )


def _view(identity: Identity, session_token: str, context: AppContext) -> SessionView:
    return SessionView(
        username=identity.username,
        display_name=identity.display_name,
        csrf_token=auth.csrf_token_for(session_token),
        business_date=context.clock.business_date(),
        fixtures_enabled=context.fixture_sessions is not None,
    )
