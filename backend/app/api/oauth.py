from base64 import urlsafe_b64encode
from datetime import timedelta
from hashlib import sha256
from secrets import token_urlsafe
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import UUID, uuid4

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse
import httpx
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.api.auth import Db, session_for, sign_in
from app.api.common import ApiError, check_origin, missing
from app.core.logging import log
from app.db.models import OAuthAccount, OAuthFlow, Session, User, now


router = APIRouter(prefix="/api/v1/auth/oauth", tags=["Auth"])
PROVIDER = "github"
FLOW_COOKIE = "playspark_github_oauth"
FLOW_PATH = "/api/v1/auth/oauth/github"
PROFILE = "/profile/username"
FLOW_SECONDS = 600


def configured(settings):
    return bool(settings.github_oauth_client_id and settings.github_oauth_client_secret.get_secret_value())


def safe_destination(destination):
    if destination == "/?view=favorites":
        return destination
    if destination == "/create":
        return destination
    try:
        url = urlsplit(destination)
        if url.scheme or url.netloc or url.fragment:
            return "/"
        if url.path.startswith(("/games/", "/play/")) and not url.query:
            _, section, game_id = url.path.split("/", 2)
            return f"/{section}/{UUID(game_id)}"
        if url.path == "/create":
            entries = parse_qs(url.query)
            if set(entries) == {"jobId"} and len(entries["jobId"]) == 1:
                return "/create?jobId=" + str(UUID(entries["jobId"][0]))
    except ValueError:
        pass
    return "/"


def digest(value):
    return sha256(value.encode()).hexdigest()


def callback_url(settings):
    return settings.app_origin.rstrip("/") + FLOW_PATH + "/callback"


def start_flow(request, db, return_to, session_id=None):
    settings = request.app.state.settings
    if not configured(settings):
        raise missing()
    state, browser_token, verifier = (token_urlsafe(size) for size in (32, 32, 48))
    challenge = urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip("=")
    db.add(OAuthFlow(state_hash=digest(state), browser_hash=digest(browser_token), provider=PROVIDER,
                     return_to=return_to, session_id=session_id, code_verifier=verifier,
                     expires_at=now() + timedelta(seconds=FLOW_SECONDS)))
    db.commit()
    params = {
        "client_id": settings.github_oauth_client_id, "redirect_uri": callback_url(settings),
        "scope": "user:email", "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
    }
    return "https://github.com/login/oauth/authorize?" + urlencode(params), browser_token


def set_flow_cookie(request, response, token):
    response.set_cookie(FLOW_COOKIE, token, max_age=FLOW_SECONDS, path=FLOW_PATH,
                        httponly=True, samesite="lax",
                        secure=request.app.state.settings.app_origin.startswith("https://"))


@router.get("/providers")
def providers(request: Request):
    return {"providers": [PROVIDER] if configured(request.app.state.settings) else []}


@router.get("/github/start", status_code=302)
def start(request: Request, db: Db, returnTo: str = "/"):
    authorization_url, browser_token = start_flow(request, db, safe_destination(returnTo))
    response = RedirectResponse(authorization_url, status_code=302)
    set_flow_cookie(request, response, browser_token)
    return response


@router.post("/github/link/start", dependencies=[Depends(check_origin)])
def link(request: Request, response: Response, db: Db):
    session = session_for(request, db)
    if session is None:
        raise ApiError(401, "AUTH_REQUIRED", "请先登录")
    authorization_url, browser_token = start_flow(request, db, PROFILE, session.id)
    set_flow_cookie(request, response, browser_token)
    return {"authorizationUrl": authorization_url}


def github_identity(settings, code, verifier, include_email):
    with httpx.Client(timeout=10) as client:
        token = client.post(
            "https://github.com/login/oauth/access_token", headers={"Accept": "application/json"},
            data={"client_id": settings.github_oauth_client_id,
                  "client_secret": settings.github_oauth_client_secret.get_secret_value(),
                  "code": code, "redirect_uri": callback_url(settings), "code_verifier": verifier},
        ).raise_for_status().json().get("access_token")
        if not token:
            raise ValueError("GitHub did not return an access token")
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
        provider_id = client.get("https://api.github.com/user", headers=headers).raise_for_status().json().get("id")
        if type(provider_id) is not int or provider_id <= 0:
            raise ValueError("GitHub did not return a numeric account ID")
        if not include_email:
            return str(provider_id), None
        emails = client.get("https://api.github.com/user/emails", headers=headers).raise_for_status().json()
        for entry in emails:
            if entry.get("primary") is True and entry.get("verified") is True:
                try:
                    return str(provider_id), validate_email(entry["email"], check_deliverability=False).normalized.lower()
                except (EmailNotValidError, KeyError):
                    break
        return str(provider_id), None


def flow_response(request, destination, *, error=None):
    if error:
        destination += "?" + urlencode({"authError": error})
    log("api", "auth.oauth", requestId=request.state.request_id, provider=PROVIDER,
        result="failed" if error else "ok", errorCode=error)
    response = RedirectResponse(destination, status_code=303)
    response.delete_cookie(FLOW_COOKIE, path=FLOW_PATH, httponly=True, samesite="lax",
                           secure=request.app.state.settings.app_origin.startswith("https://"))
    return response


@router.get("/github/callback", status_code=303)
def callback(request: Request, db: Db, state: str = "", code: str = "", error: str = ""):
    settings = request.app.state.settings
    browser_token = request.cookies.get(FLOW_COOKIE)
    if not configured(settings) or not browser_token or not state:
        return flow_response(request, "/login", error="OAUTH_INVALID_STATE")
    flow = db.scalar(update(OAuthFlow).where(
        OAuthFlow.state_hash == digest(state), OAuthFlow.browser_hash == digest(browser_token),
        OAuthFlow.provider == PROVIDER, OAuthFlow.consumed_at.is_(None), OAuthFlow.expires_at > now(),
    ).values(consumed_at=now()).returning(OAuthFlow))
    if not flow:
        return flow_response(request, "/login", error="OAUTH_INVALID_STATE")
    db.commit()
    linking = flow.session_id is not None
    error_page = PROFILE if linking else "/login"
    session = session_for(request, db) if linking else None
    if linking and (session is None or session.id != flow.session_id):
        return flow_response(request, "/login", error="AUTH_REQUIRED")
    if error or not code:
        return flow_response(request, error_page, error="OAUTH_CANCELLED")
    try:
        identity, email = github_identity(settings, code, flow.code_verifier, not linking)
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        return flow_response(request, error_page, error="OAUTH_PROVIDER_ERROR")
    account = db.get(OAuthAccount, (PROVIDER, identity))
    if linking:
        session = db.scalar(
            select(Session).where(Session.id == flow.session_id, Session.revoked_at.is_(None),
                                  Session.expires_at > now()).with_for_update()
        )
        if session is None:
            return flow_response(request, "/login", error="AUTH_REQUIRED")
        if account and account.user_id != session.user_id:
            return flow_response(request, PROFILE, error="OAUTH_ALREADY_LINKED")
        if not account:
            db.add(OAuthAccount(provider=PROVIDER, provider_user_id=identity, user_id=session.user_id))
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                account = db.get(OAuthAccount, (PROVIDER, identity))
                if not account or account.user_id != session.user_id:
                    return flow_response(request, PROFILE, error="OAUTH_ALREADY_LINKED")
        return flow_response(request, PROFILE + "?oauthLinked=github")
    if not account:
        if not email:
            return flow_response(request, "/login", error="OAUTH_EMAIL_REQUIRED")
        if db.scalar(select(User.id).where(User.email_normalized == email)):
            return flow_response(request, "/login", error="OAUTH_LINK_REQUIRED")
    try:
        if account:
            user = db.get(User, account.user_id)
        else:
            user_id = uuid4()
            user = User(id=user_id, email_normalized=email, display_name=f"玩家 {user_id.hex[:6]}",
                        email_verified_at=now())
            db.add(user)
            db.flush()
            db.add(OAuthAccount(provider=PROVIDER, provider_user_id=identity, user_id=user_id))
        destination = flow.return_to
        if not user.username_normalized:
            destination = PROFILE + "?" + urlencode({"returnTo": destination})
        response = RedirectResponse(destination, status_code=303)
        sign_in(user, request, response, db)
    except IntegrityError:
        db.rollback()
        return flow_response(request, "/login", error="OAUTH_LINK_REQUIRED")
    result = flow_response(request, destination)
    result.headers.append("Set-Cookie", response.headers["Set-Cookie"])
    return result
