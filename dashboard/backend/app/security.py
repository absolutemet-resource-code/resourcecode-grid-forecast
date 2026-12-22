"""Passwords (Argon2id), sessions in HttpOnly cookies, CSRF double-submit, roles, login limits, audit log."""
import hashlib
import hmac
import secrets
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db, utcnow
from .models import AuditLog, LoginAttempt, User, UserSession

SESSION_COOKIE = "ogfs_session"
CSRF_COOKIE = "ogfs_csrf"
CSRF_HEADER = "x-csrf-token"
ROLE_RANK = {"viewer": 0, "operator": 1, "admin": 2}

_ph = PasswordHasher()                      # Argon2id with the library's safe defaults
_DUMMY_HASH = _ph.hash(secrets.token_urlsafe(16))


def hash_password(pw: str) -> str:
    return _ph.hash(pw)


def verify_password(pw: str, hashed: str | None) -> bool:
    try:
        return _ph.verify(hashed or _DUMMY_HASH, pw) and hashed is not None
    except (VerifyMismatchError, InvalidHashError):
        return False


def password_problem(pw: str) -> str | None:
    if len(pw) < 10:
        return "Password must have at least 10 characters."
    if pw.isdigit() or pw.isalpha():
        return "Use letters and numbers (or symbols) in the password."
    return None


def sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


def audit(db: Session, action: str, request: Request | None = None, user: User | None = None,
          target: str = "", **detail):
    db.add(AuditLog(action=action, target=target, detail=detail, user_id=user.id if user else None,
                    user_email=user.email if user else detail.pop("email", ""),
                    ip=client_ip(request) if request else ""))
    db.commit()


# ---------------------------------------------------------------- login limits
def login_locked(db: Session, email: str, ip: str) -> bool:
    s = get_settings()
    since = utcnow() - timedelta(minutes=s.lockout_minutes)

    def fails(col, val):
        last_ok = db.scalar(select(func.max(LoginAttempt.at)).where(col == val, LoginAttempt.ok.is_(True)))
        q = select(func.count()).select_from(LoginAttempt).where(col == val, LoginAttempt.ok.is_(False),
                                                                 LoginAttempt.at >= since)
        if last_ok:
            q = q.where(LoginAttempt.at > last_ok)
        return db.scalar(q)
    # per account, and a looser limit per IP address (many accounts from one address)
    return fails(LoginAttempt.email, email) >= s.max_failed_logins or \
        fails(LoginAttempt.ip, ip) >= s.max_failed_logins * 4


def record_attempt(db: Session, email: str, ip: str, ok: bool):
    db.add(LoginAttempt(email=email, ip=ip, ok=ok))
    db.commit()


# ---------------------------------------------------------------- sessions
def start_session(db: Session, response: Response, request: Request, user: User):
    s = get_settings()
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
    db.execute(delete(UserSession).where(UserSession.expires_at < utcnow()))
    db.add(UserSession(id=sha(token), user_id=user.id, csrf=csrf, expires_at=utcnow() + timedelta(hours=s.session_hours),
                       ip=client_ip(request), user_agent=(request.headers.get("user-agent") or "")[:255]))
    user.last_login = utcnow()
    db.commit()
    age = s.session_hours * 3600
    response.set_cookie(SESSION_COOKIE, token, max_age=age, httponly=True, secure=s.cookie_secure,
                        samesite="strict", path="/")
    # readable by the page's script so it can echo it in the X-CSRF-Token header (double submit)
    response.set_cookie(CSRF_COOKIE, csrf, max_age=age, httponly=False, secure=s.cookie_secure,
                        samesite="strict", path="/")


def end_session(db: Session, request: Request, response: Response):
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        db.execute(delete(UserSession).where(UserSession.id == sha(token)))
        db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


def end_all_sessions(db: Session, user_id: int):
    db.execute(delete(UserSession).where(UserSession.user_id == user_id))
    db.commit()


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(401, "Not signed in.")
    sess = db.get(UserSession, sha(token))
    if not sess or sess.expires_at < utcnow():
        raise HTTPException(401, "Your session has ended. Please sign in again.")
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        sent = request.headers.get(CSRF_HEADER, "")
        if not sent or not hmac.compare_digest(sent, sess.csrf):
            raise HTTPException(403, "Security check failed (CSRF). Reload the page and try again.")
    user = db.get(User, sess.user_id)
    if not user or not user.active:
        raise HTTPException(401, "This account is disabled.")
    request.state.user = user
    return user


def require(role: str):
    """Dependency: the signed-in user must have at least this role (viewer < operator < admin)."""
    def dep(user: User = Depends(current_user)) -> User:
        if ROLE_RANK.get(user.role, -1) < ROLE_RANK[role]:
            raise HTTPException(403, f"This needs the {role} role.")
        return user
    return dep
