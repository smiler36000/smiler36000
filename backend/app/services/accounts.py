"""Accounts: passwords, sign-in sessions, invite codes.

Python standard library only (no new dependencies):
  * passwords: scrypt (N=2^15, r=8, p=1, 16-byte salt), constant-time compare;
  * session tokens and invite codes: secrets.token_urlsafe, stored only as SHA-256;
  * failed sign-ins: at most 8 per username+address per 15 minutes.
"""

import base64
import hashlib
import hmac
import re
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.database import AuthSession, Invite, SessionLocal, User

SESSION_DAYS = 30
SEEN_EVERY = timedelta(minutes=5)          # how often last_seen_at is written
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,31}$")
MIN_PASSWORD = 10
MAX_PASSWORD = 200
_SCRYPT = dict(n=2 ** 15, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=32)


class AccountError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class CurrentUser:
    id: int
    username: str
    role: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


# ---------------------------------------------------------------- passwords

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return "scrypt$%d$%d$%d$%s$%s" % (_SCRYPT["n"], _SCRYPT["r"], _SCRYPT["p"],
                                      base64.b64encode(salt).decode(), base64.b64encode(dk).decode())


def verify_password(password: str, stored: Optional[str]) -> bool:
    if not stored or not stored.startswith("scrypt$"):
        # same work as a real check, so a missing account isn't faster to test
        hashlib.scrypt(password.encode(), salt=b"0" * 16, **_SCRYPT)
        return False
    _, n, r, p, salt, dk = stored.split("$")
    test = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                          maxmem=_SCRYPT["maxmem"], dklen=len(base64.b64decode(dk)))
    return hmac.compare_digest(test, base64.b64decode(dk))


def check_new_credentials(username: str, password: str) -> str:
    username = (username or "").strip().lower()
    if not USERNAME_RE.match(username):
        raise AccountError("Username: 3-32 characters, lowercase letters, digits, '.', '_' or '-'.")
    if not (MIN_PASSWORD <= len(password or "") <= MAX_PASSWORD):
        raise AccountError(f"Password: at least {MIN_PASSWORD} characters.")
    if password.lower() == username:
        raise AccountError("Password can't be the same as the username.")
    return username


# ---------------------------------------------------------------- throttling

_fail_lock = threading.Lock()
_fails: dict = {}
FAIL_LIMIT, FAIL_WINDOW = 8, 15 * 60


def _throttle_key(username: str, address: str) -> str:
    return f"{(username or '').lower()}|{address}"


def check_throttle(username: str, address: str) -> None:
    with _fail_lock:
        cutoff = time.monotonic() - FAIL_WINDOW
        hits = [t for t in _fails.get(_throttle_key(username, address), []) if t > cutoff]
        _fails[_throttle_key(username, address)] = hits
    if len(hits) >= FAIL_LIMIT:
        wait = int(hits[0] + FAIL_WINDOW - time.monotonic()) // 60 + 1
        raise AccountError(f"Too many failed sign-ins. Try again in about {wait} minute(s).", 429)


def _record_fail(username: str, address: str) -> None:
    with _fail_lock:
        _fails.setdefault(_throttle_key(username, address), []).append(time.monotonic())


def _clear_fails(username: str, address: str) -> None:
    with _fail_lock:
        _fails.pop(_throttle_key(username, address), None)


# ---------------------------------------------------------------- sessions

def _new_session(db: Session, user: User, user_agent: str = "") -> str:
    token = secrets.token_urlsafe(32)
    db.add(AuthSession(token_hash=sha256(token), user_id=user.id, expires_at=now() + timedelta(days=SESSION_DAYS),
                       last_seen_at=now(), user_agent=(user_agent or "")[:200]))
    user.last_login_at = now()
    db.commit()
    return token


def login(username: str, password: str, address: str, user_agent: str = "") -> tuple:
    username = (username or "").strip().lower()
    check_throttle(username, address)
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == username).first()
        ok = verify_password(password or "", user.password_hash if user else None)
        if not ok or user is None or user.disabled:
            _record_fail(username, address)
            raise AccountError("Wrong username or password.", 401)
        _clear_fails(username, address)
        return _new_session(db, user, user_agent), _current(user)


def _current(user: User) -> CurrentUser:
    return CurrentUser(id=user.id, username=user.username, role=user.role)


def user_for_token(token: Optional[str]) -> Optional[CurrentUser]:
    if not token or len(token) > 100:
        return None
    with SessionLocal() as db:
        s = db.query(AuthSession).filter(AuthSession.token_hash == sha256(token)).first()
        if s is None or _aware(s.expires_at) <= now():
            return None
        user = db.get(User, s.user_id)
        if user is None or user.disabled:
            return None
        seen = _aware(s.last_seen_at)
        if seen is None or now() - seen > SEEN_EVERY:
            s.last_seen_at = now()
            db.commit()
        return _current(user)


def logout(token: Optional[str]) -> None:
    if not token:
        return
    with SessionLocal() as db:
        db.query(AuthSession).filter(AuthSession.token_hash == sha256(token)).delete()
        db.commit()


def end_all_sessions(db: Session, user_id: int, keep_token: Optional[str] = None) -> int:
    q = db.query(AuthSession).filter(AuthSession.user_id == user_id)
    if keep_token:
        q = q.filter(AuthSession.token_hash != sha256(keep_token))
    n = q.delete()
    db.commit()
    return n


def change_password(user_id: int, old: str, new: str, keep_token: Optional[str]) -> None:
    with SessionLocal() as db:
        user = db.get(User, user_id)
        if user is None or not verify_password(old or "", user.password_hash):
            raise AccountError("Current password is wrong.", 403)
        check_new_credentials(user.username, new)
        user.password_hash = hash_password(new)
        db.commit()
        end_all_sessions(db, user.id, keep_token)   # sign out other browsers


def set_password(db: Session, user: User, password: str) -> None:
    check_new_credentials(user.username, password)
    user.password_hash = hash_password(password)
    db.commit()
    end_all_sessions(db, user.id)


# ---------------------------------------------------------------- invites and users

def create_invite(db: Session, created_by: Optional[int], note: str = "", days: int = 14) -> tuple:
    code = secrets.token_urlsafe(12)
    inv = Invite(code_hash=sha256(code), hint=code[:4], note=(note or "")[:200], created_by=created_by,
                 expires_at=now() + timedelta(days=days) if days else None)
    db.add(inv)
    db.commit()
    return code, inv


def invite_to_dict(inv: Invite, names: dict) -> dict:
    exp = _aware(inv.expires_at)
    state = ("used" if inv.used_by else "revoked" if inv.revoked else
             "expired" if exp and exp <= now() else "open")
    return {"id": inv.id, "hint": inv.hint + "…", "note": inv.note, "status": state,
            "created_at": inv.created_at.isoformat() if inv.created_at else None,
            "expires_at": exp.isoformat() if exp else None,
            "used_by": names.get(inv.used_by), "used_at": inv.used_at.isoformat() if inv.used_at else None}


def register(code: str, username: str, password: str, address: str, user_agent: str = "") -> tuple:
    check_throttle("invite", address)
    username = check_new_credentials(username, password)
    with SessionLocal() as db:
        inv = db.query(Invite).filter(Invite.code_hash == sha256((code or "").strip())).first()
        exp = _aware(inv.expires_at) if inv else None
        if inv is None or inv.used_by or inv.revoked or (exp and exp <= now()):
            _record_fail("invite", address)
            raise AccountError("This invite code isn't valid (it may be used, expired or revoked).", 403)
        if db.query(User.id).filter(User.username == username).first():
            raise AccountError("That username is taken.", 409)
        user = User(username=username, password_hash=hash_password(password), role="user")
        db.add(user)
        db.flush()
        inv.used_by, inv.used_at = user.id, now()
        db.commit()
        return _new_session(db, user, user_agent), _current(user)


def user_to_dict(u: User, sessions: int = 0) -> dict:
    return {"id": u.id, "username": u.username, "role": u.role, "disabled": u.disabled,
            "has_password": bool(u.password_hash), "active_sessions": sessions,
            "created_at": u.created_at.isoformat() if u.created_at else None,
            "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None}
