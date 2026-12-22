"""Sign in, sign out, password reset and change."""
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db, utcnow
from ..models import ResetToken, User
from ..security import (audit, client_ip, current_user, end_all_sessions, end_session, hash_password,
                        login_locked, password_problem, record_attempt, sha, start_session, verify_password)
from ..services.mailer import send_mail

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=256)


class ForgotIn(BaseModel):
    email: str = Field(max_length=254)


class ResetIn(BaseModel):
    token: str = Field(max_length=128)
    password: str = Field(max_length=256)


class ChangeIn(BaseModel):
    current: str = Field(max_length=256)
    new: str = Field(max_length=256)


def user_out(u: User):
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "email_alerts": u.email_alerts}


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    email, ip = body.email.strip().lower(), client_ip(request)
    if login_locked(db, email, ip):
        audit(db, "login_blocked", request, email=email)
        raise HTTPException(429, f"Too many failed sign-in attempts. Try again in {get_settings().lockout_minutes} minutes.")
    u = db.query(User).filter(User.email == email).first()
    ok = verify_password(body.password, u.password_hash if u else None) and u is not None and u.active
    record_attempt(db, email, ip, ok)
    if not ok:
        audit(db, "login_failed", request, email=email)
        raise HTTPException(401, "User ID or password is wrong.")
    start_session(db, response, request, u)
    audit(db, "login", request, u)
    return user_out(u)


@router.post("/logout")
def logout(request: Request, response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    end_session(db, request, response)
    audit(db, "logout", request, user)
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return user_out(user)


def make_reset_token(db: Session, user: User, minutes=30) -> str:
    token = secrets.token_urlsafe(32)
    db.add(ResetToken(id=sha(token), user_id=user.id, expires_at=utcnow() + timedelta(minutes=minutes)))
    db.commit()
    return token


@router.post("/password/forgot")
def forgot(body: ForgotIn, request: Request, db: Session = Depends(get_db)):
    s = get_settings()
    email = body.email.strip().lower()
    u = db.query(User).filter(User.email == email, User.active.is_(True)).first()
    if u and not login_locked(db, email, client_ip(request)):
        token = make_reset_token(db, u)
        link = f"{s.public_url}/reset-password?token={token}"
        send_mail(u.email, "Password reset", f"Open this link within 30 minutes to set a new password:\n\n{link}\n\n"
                  "If you did not ask for this, ignore this e-mail.")
        audit(db, "password_reset_requested", request, u, email_sent=s.smtp_enabled)
    # same answer whether or not the account exists
    msg = "If the account exists, a reset link has been sent to its e-mail."
    if not s.smtp_enabled:
        msg += " (E-mail is not set up on this server: ask an administrator for a reset link.)"
    return {"message": msg}


@router.post("/password/reset")
def reset(body: ResetIn, request: Request, db: Session = Depends(get_db)):
    t = db.get(ResetToken, sha(body.token))
    if not t or t.used or t.expires_at < utcnow():
        raise HTTPException(400, "This reset link is invalid or has expired. Ask for a new one.")
    if (p := password_problem(body.password)):
        raise HTTPException(422, p)
    u = db.get(User, t.user_id)
    u.password_hash, u.password_changed_at, t.used = hash_password(body.password), utcnow(), True
    db.commit()
    end_all_sessions(db, u.id)
    audit(db, "password_reset", request, u)
    return {"message": "Password changed. Sign in with the new password."}


@router.post("/password/change")
def change(body: ChangeIn, request: Request, response: Response, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    if not verify_password(body.current, user.password_hash):
        audit(db, "password_change_failed", request, user)
        raise HTTPException(400, "The current password is wrong.")
    if (p := password_problem(body.new)):
        raise HTTPException(422, p)
    user.password_hash, user.password_changed_at = hash_password(body.new), utcnow()
    db.commit()
    end_all_sessions(db, user.id)
    start_session(db, response, request, user)
    audit(db, "password_changed", request, user)
    return {"message": "Password changed."}
