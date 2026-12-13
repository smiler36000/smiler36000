"""Sign-in, sign-up with an invite code, sign-out, password change, and
admin pages for users and invites. Also the middleware that decides who is
making each /api request.

Desktop mode (CLIPPILOT_AUTH=off): every request is the built-in admin
account "owner"; nothing to sign in to; only this computer may connect.
Server mode (CLIPPILOT_AUTH=on): a session cookie (or "Authorization: Bearer"
header) is required for every /api route except the public ones below.
"""

import ipaddress
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app import config
from app.services.url_policy import set_request_admin
from app.settings_store import set_settings_owner
from app.database import AuthSession, Invite, SessionLocal, User, owner_user_id
from app.services import accounts
from app.services.accounts import AccountError, CurrentUser

logger = logging.getLogger(__name__)
router = APIRouter()

COOKIE = "cp_session"
PUBLIC_PATHS = {"/api/health", "/api/auth/status", "/api/auth/login", "/api/auth/register", "/api/auth/logout",
                # Google's redirect: reachable without a cookie only to show a friendly
                # "sign in first" page; the handler requires the user who started it
                "/api/youtube/oauth/callback"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
_owner: Optional[CurrentUser] = None


def _desktop_user() -> CurrentUser:
    global _owner
    if _owner is None:
        _owner = CurrentUser(id=owner_user_id(), username="owner", role="admin")
    return _owner


def _is_loopback(host: Optional[str]) -> bool:
    if host in (None, "testclient", "localhost"):
        return host is not None
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _token(request: Request) -> tuple:
    """(token, from_cookie)"""
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip(), False
    return request.cookies.get(COOKIE), True


def _origin_ok(request: Request) -> bool:
    """Cookie-authenticated changes must come from this site or an allowed
    origin (blocks cross-site form posts, together with SameSite)."""
    origin = request.headers.get("origin")
    if not origin:
        return True          # same-origin GET-style navigations and non-browser clients
    origin = origin.rstrip("/")
    own = f"{request.url.scheme}://{request.headers.get('host', '')}"
    return origin == own or origin in config.ALLOWED_ORIGINS or (
        not config.AUTH_ENABLED and origin in ("http://localhost:5173", "http://127.0.0.1:5173"))


def _deny(status: int, detail: str) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status)


async def auth_middleware(request: Request, call_next):
    path = request.url.path
    if not path.startswith("/api/") or request.method == "OPTIONS":
        return await call_next(request)
    if not config.AUTH_ENABLED:
        client = request.client.host if request.client else None
        if not _is_loopback(client):
            return _deny(403, "ClipPilot is running in desktop mode and only accepts this computer. "
                              "Set CLIPPILOT_AUTH=on to serve other machines.")
        request.state.user = await run_in_threadpool(_desktop_user)
        set_settings_owner(request.state.user.id)
        set_request_admin(True)
        return await call_next(request)

    token, from_cookie = _token(request)
    user = await run_in_threadpool(accounts.user_for_token, token) if token else None
    request.state.user = user
    set_settings_owner(user.id if user is not None else None)   # personal settings (server mode)
    set_request_admin(bool(user is not None and user.is_admin))
    if user is None and path not in PUBLIC_PATHS:
        return _deny(401, "Please sign in.")
    if user is not None and from_cookie and request.method not in SAFE_METHODS and not _origin_ok(request):
        return _deny(403, "Request from another site was blocked.")
    return await call_next(request)


def current_user(request: Request) -> CurrentUser:
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(status_code=401, detail="Please sign in.")
    return user


def require_admin(user: CurrentUser = Depends(current_user)) -> CurrentUser:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Only an administrator can do this.")
    return user


def _address(request: Request) -> str:
    return request.client.host if request.client else "?"


def _set_cookie(request: Request, response: JSONResponse, token: str) -> None:
    secure = (config.COOKIE_SECURE == "true" or
              (config.COOKIE_SECURE == "auto" and request.url.scheme == "https"))
    samesite = config.COOKIE_SAMESITE if config.COOKIE_SAMESITE in ("lax", "strict", "none") else "lax"
    response.set_cookie(COOKIE, token, max_age=accounts.SESSION_DAYS * 86400, httponly=True,
                        secure=secure or samesite == "none", samesite=samesite, path="/")


def _user_json(u: Optional[CurrentUser]) -> Optional[dict]:
    return {"id": u.id, "username": u.username, "role": u.role} if u else None


def _fail(e: AccountError):
    raise HTTPException(status_code=e.status, detail=str(e))


# ---------------------------------------------------------------- public

@router.get("/status")
def status(request: Request):
    return {"auth_enabled": config.AUTH_ENABLED, "user": _user_json(getattr(request.state, "user", None)),
            "min_password": accounts.MIN_PASSWORD}


class Login(BaseModel):
    username: str
    password: str


@router.post("/login")
def login(body: Login, request: Request):
    if not config.AUTH_ENABLED:
        raise HTTPException(status_code=400, detail="Sign-in is off in desktop mode.")
    try:
        token, user = accounts.login(body.username, body.password, _address(request),
                                     request.headers.get("user-agent", ""))
    except AccountError as e:
        _fail(e)
    logger.info(f"sign-in: {user.username} from {_address(request)}")
    resp = JSONResponse({"user": _user_json(user), "token": token})
    _set_cookie(request, resp, token)
    return resp


class Register(BaseModel):
    invite_code: str
    username: str
    password: str


@router.post("/register")
def register(body: Register, request: Request):
    if not config.AUTH_ENABLED:
        raise HTTPException(status_code=400, detail="Accounts are off in desktop mode.")
    try:
        token, user = accounts.register(body.invite_code, body.username, body.password, _address(request),
                                        request.headers.get("user-agent", ""))
    except AccountError as e:
        _fail(e)
    logger.info(f"new account: {user.username} from {_address(request)}")
    resp = JSONResponse({"user": _user_json(user), "token": token})
    _set_cookie(request, resp, token)
    return resp


@router.post("/logout")
def logout(request: Request):
    token, _ = _token(request)
    accounts.logout(token)
    resp = JSONResponse({"signed_out": True})
    resp.delete_cookie(COOKIE, path="/")
    return resp


# ---------------------------------------------------------------- signed in

@router.get("/me")
def me(user: CurrentUser = Depends(current_user)):
    return _user_json(user)


@router.get("/usage")
def usage(user: CurrentUser = Depends(current_user)):
    """Your storage, today's analysis minutes, your jobs in the queue (with
    place in line and an estimate) and this server's limits."""
    from app.services import quotas
    return quotas.usage(user.id)


class PasswordChange(BaseModel):
    current_password: str
    new_password: str


@router.post("/password")
def change_password(body: PasswordChange, request: Request, user: CurrentUser = Depends(current_user)):
    if not config.AUTH_ENABLED:
        raise HTTPException(status_code=400, detail="Passwords are set with the admin command in desktop mode.")
    try:
        accounts.change_password(user.id, body.current_password, body.new_password, _token(request)[0])
    except AccountError as e:
        _fail(e)
    return {"changed": True, "other_sessions_signed_out": True}


# ---------------------------------------------------------------- admin

@router.get("/users")
def list_users(_admin: CurrentUser = Depends(require_admin)):
    with SessionLocal() as db:
        out = []
        for u in db.query(User).order_by(User.id):
            n = db.query(AuthSession).filter(AuthSession.user_id == u.id).count()
            out.append(accounts.user_to_dict(u, n))
        return out


class UserPatch(BaseModel):
    disabled: Optional[bool] = None


@router.patch("/users/{user_id}")
def update_user(user_id: int, body: UserPatch, admin: CurrentUser = Depends(require_admin)):
    with SessionLocal() as db:
        u = db.get(User, user_id)
        if u is None:
            raise HTTPException(status_code=404, detail="User not found")
        if body.disabled is not None:
            if u.id == admin.id and body.disabled:
                raise HTTPException(status_code=400, detail="You can't disable your own account.")
            u.disabled = body.disabled
            db.commit()
            if body.disabled:
                accounts.end_all_sessions(db, u.id)
        return accounts.user_to_dict(u)


@router.get("/invites")
def list_invites(_admin: CurrentUser = Depends(require_admin)):
    with SessionLocal() as db:
        names = {u.id: u.username for u in db.query(User)}
        return [accounts.invite_to_dict(i, names) for i in db.query(Invite).order_by(Invite.id.desc())]


class InviteCreate(BaseModel):
    note: str = ""
    days: int = 14


@router.post("/invites")
def create_invite(body: InviteCreate, admin: CurrentUser = Depends(require_admin)):
    if not 0 <= body.days <= 365:
        raise HTTPException(status_code=422, detail="days: 0 (never expires) to 365")
    with SessionLocal() as db:
        code, inv = accounts.create_invite(db, admin.id, body.note, body.days)
        names = {u.id: u.username for u in db.query(User)}
        return {"code": code, "invite": accounts.invite_to_dict(inv, names)}


@router.delete("/invites/{invite_id}")
def revoke_invite(invite_id: int, _admin: CurrentUser = Depends(require_admin)):
    with SessionLocal() as db:
        inv = db.get(Invite, invite_id)
        if inv is None:
            raise HTTPException(status_code=404, detail="Invite not found")
        if inv.used_by:
            raise HTTPException(status_code=409, detail="This invite was already used.")
        inv.revoked = True
        db.commit()
        return {"revoked": True}
