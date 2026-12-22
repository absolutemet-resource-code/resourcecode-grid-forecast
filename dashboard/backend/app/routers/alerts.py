"""Alerts (New > Acknowledged > Resolved) and in-app notifications."""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db, utcnow
from ..models import Alert, Notification, NotificationRead, User
from ..security import audit, current_user, require
from ..services import alerts as alert_svc
from ..util import clean
from .data import _alert_out, _subtree

router = APIRouter(prefix="/api", tags=["alerts"])


class NoteIn(BaseModel):
    note: str = Field(default="", max_length=1000)


@router.get("/alerts")
def list_alerts(status: str | None = None, severity: str | None = None, location: str | None = None,
                kind: str | None = None, limit: int = 300, _: User = Depends(current_user), db: Session = Depends(get_db)):
    q = db.query(Alert)
    if status == "open":
        q = q.filter(Alert.status != "resolved")
    elif status:
        q = q.filter(Alert.status == status)
    if severity:
        q = q.filter(Alert.severity == severity)
    if kind:
        q = q.filter(Alert.kind == kind)
    if location:
        q = q.filter(Alert.location_code.in_(_subtree(db, location)))
    rows = q.order_by(Alert.status != "new", Alert.severity != "critical", Alert.expected_time).limit(min(limit, 2000)).all()
    return clean(dict(alerts=[_alert_out(a) for a in rows], counts=alert_svc.counts(db)))


def _get(db, aid):
    a = db.get(Alert, aid)
    if not a:
        raise HTTPException(404, "Alert not found.")
    return a


@router.post("/alerts/{aid}/acknowledge")
def acknowledge(aid: int, body: NoteIn, request: Request, user: User = Depends(require("operator")),
                db: Session = Depends(get_db)):
    a = _get(db, aid)
    if a.status != "new":
        raise HTTPException(409, f"Only a New alert can be acknowledged (this one is {a.status}).")
    a.status, a.ack_by, a.ack_at = "acknowledged", user.email, utcnow()
    if body.note:
        a.note = (a.note + f"\n[{user.email}] {body.note}").strip()
    db.commit()
    audit(db, "alert_acknowledged", request, user, target=str(aid), note=body.note)
    return clean(_alert_out(a))


@router.post("/alerts/{aid}/resolve")
def resolve(aid: int, body: NoteIn, request: Request, user: User = Depends(require("operator")),
            db: Session = Depends(get_db)):
    a = _get(db, aid)
    if a.status != "acknowledged":
        raise HTTPException(409, "Acknowledge the alert before resolving it.")
    a.status, a.resolved_by, a.resolved_at = "resolved", user.email, utcnow()
    if body.note:
        a.note = (a.note + f"\n[{user.email}] {body.note}").strip()
    db.commit()
    audit(db, "alert_resolved", request, user, target=str(aid), note=body.note)
    return clean(_alert_out(a))


@router.post("/alerts/evaluate")
def evaluate(request: Request, user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    r = alert_svc.evaluate(db)
    audit(db, "alerts_evaluated", request, user, **r)
    return r


@router.get("/notifications")
def notifications(limit: int = 50, user: User = Depends(current_user), db: Session = Depends(get_db)):
    read = {r.notification_id for r in db.query(NotificationRead).filter(NotificationRead.user_id == user.id).all()}
    rows = db.query(Notification).order_by(Notification.id.desc()).limit(min(limit, 200)).all()
    uq = db.query(Notification)
    if read:
        uq = uq.filter(~Notification.id.in_(read))
    unread = uq.count()
    return clean(dict(unread=unread, items=[dict(id=n.id, alert_id=n.alert_id, severity=n.severity, message=n.message,
                                                 created_at=n.created_at, read=n.id in read) for n in rows]))


class ReadIn(BaseModel):
    ids: list[int] | None = None
    all: bool = False


@router.post("/notifications/read")
def mark_read(body: ReadIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    have = {r.notification_id for r in db.query(NotificationRead).filter(NotificationRead.user_id == user.id).all()}
    ids = [n.id for n in db.query(Notification.id).all()] if body.all else (body.ids or [])
    for i in set(ids) - have:
        db.add(NotificationRead(notification_id=i, user_id=user.id))
    db.commit()
    return {"ok": True}
