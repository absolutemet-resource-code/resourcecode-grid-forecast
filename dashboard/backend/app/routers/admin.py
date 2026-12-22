"""Admin: users, audit log, thresholds, location capacity / coordinates, pipeline jobs."""
import subprocess
import sys
import threading
import traceback
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import SessionLocal, get_db, utcnow
from ..models import ROLES, AuditLog, Location, Threshold, User
from ..security import audit, current_user, end_all_sessions, hash_password, password_problem, require
from ..services import alerts as alert_svc
from ..services import forecast_store, store
from ..services.validate import ODISHA_BOX
from ..util import clean
from .auth import make_reset_token, user_out

router = APIRouter(prefix="/api", tags=["admin"])


# ---------------------------------------------------------------- users
class UserIn(BaseModel):
    email: str = Field(max_length=254)
    name: str = Field(max_length=120)
    role: str
    password: str = Field(max_length=256)


class UserPatch(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    role: str | None = None
    active: bool | None = None
    email_alerts: bool | None = None


@router.get("/users")
def list_users(_: User = Depends(require("admin")), db: Session = Depends(get_db)):
    return [user_out(u) | {"active": u.active, "last_login": clean(u.last_login), "created_at": clean(u.created_at)}
            for u in db.query(User).order_by(User.id).all()]


@router.post("/users")
def create_user(body: UserIn, request: Request, admin: User = Depends(require("admin")), db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    if "@" not in email:
        raise HTTPException(422, "Enter a valid e-mail address.")
    if body.role not in ROLES:
        raise HTTPException(422, f"Role must be one of {', '.join(ROLES)}.")
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(409, "A user with this e-mail already exists.")
    if (p := password_problem(body.password)):
        raise HTTPException(422, p)
    u = User(email=email, name=body.name.strip(), role=body.role, password_hash=hash_password(body.password))
    db.add(u)
    db.commit()
    audit(db, "user_created", request, admin, target=email, role=body.role)
    return user_out(u)


@router.patch("/users/{uid}")
def patch_user(uid: int, body: UserPatch, request: Request, admin: User = Depends(require("admin")),
               db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404, "User not found.")
    if u.id == admin.id and (body.role not in (None, "admin") or body.active is False):
        raise HTTPException(400, "You cannot remove your own admin role or disable your own account.")
    changes = body.model_dump(exclude_none=True)
    if "role" in changes and changes["role"] not in ROLES:
        raise HTTPException(422, f"Role must be one of {', '.join(ROLES)}.")
    for k, v in changes.items():
        setattr(u, k, v)
    db.commit()
    if changes.get("active") is False or "role" in changes:
        end_all_sessions(db, u.id)
    audit(db, "user_changed", request, admin, target=u.email, **changes)
    return user_out(u) | {"active": u.active}


@router.post("/users/{uid}/reset-link")
def reset_link(uid: int, request: Request, admin: User = Depends(require("admin")), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404, "User not found.")
    token = make_reset_token(db, u, minutes=60)
    audit(db, "reset_link_created", request, admin, target=u.email)
    return {"link": f"{get_settings().public_url}/reset-password?token={token}",
            "message": "Give this link to the user privately. It works once, for 60 minutes."}


@router.get("/audit")
def audit_log(limit: int = 200, action: str | None = None, _: User = Depends(require("admin")),
              db: Session = Depends(get_db)):
    q = db.query(AuditLog).order_by(AuditLog.id.desc())
    if action:
        q = q.filter(AuditLog.action == action)
    return [clean(dict(id=a.id, at=a.at, user=a.user_email, action=a.action, target=a.target, detail=a.detail, ip=a.ip))
            for a in q.limit(min(limit, 1000)).all()]


# ---------------------------------------------------------------- thresholds
@router.get("/thresholds")
def get_thresholds(_: User = Depends(current_user), db: Session = Depends(get_db)):
    return [clean(dict(key=t.key, value=t.value, label=t.label, unit=t.unit, updated_by=t.updated_by,
                       updated_at=t.updated_at)) for t in db.query(Threshold).order_by(Threshold.key).all()]


@router.put("/thresholds")
def put_thresholds(body: dict[str, float], request: Request, admin: User = Depends(require("admin")),
                   db: Session = Depends(get_db)):
    cur = alert_svc.thresholds(db) | body
    pairs = [("capacity_warning_pct", "capacity_critical_pct"), ("sudden_change_pct", "sudden_change_critical_pct"),
             ("missing_data_pct", "missing_data_critical_pct")]
    for lo, hi in pairs:
        if cur[lo] >= cur[hi]:
            raise HTTPException(422, f"'{lo}' must be lower than '{hi}'.")
    if not (cur["voltage_critical_low_kv"] < cur["voltage_low_kv"] < cur["voltage_high_kv"] < cur["voltage_critical_high_kv"]):
        raise HTTPException(422, "Voltage limits must be in order: critical low < low < high < critical high.")
    for k, v in body.items():
        t = db.get(Threshold, k)
        if not t:
            raise HTTPException(404, f"Unknown threshold '{k}'.")
        if v < 0:
            raise HTTPException(422, f"'{k}' cannot be negative.")
        old = t.value
        t.value, t.updated_by, t.updated_at = float(v), admin.email, utcnow()
        audit(db, "threshold_changed", request, admin, target=k, old=old, new=v)
    db.commit()
    return get_thresholds(admin, db)


# ---------------------------------------------------------------- locations
class LocPatch(BaseModel):
    capacity_mw: float | None = Field(default=None, ge=0, le=100000)
    lat: float | None = None
    lon: float | None = None
    clear_capacity: bool = False


@router.patch("/locations/{code}")
def patch_location(code: str, body: LocPatch, request: Request, admin: User = Depends(require("admin")),
                   db: Session = Depends(get_db)):
    loc = db.get(Location, code)
    if not loc:
        raise HTTPException(404, "Location not found.")
    ch = {}
    if body.clear_capacity:
        ch["capacity_mw"] = None
    elif body.capacity_mw is not None:
        ch["capacity_mw"] = body.capacity_mw
    if body.lat is not None or body.lon is not None:
        if body.lat is None or body.lon is None:
            raise HTTPException(422, "Give both latitude and longitude.")
        if not (ODISHA_BOX["lat"][0] <= body.lat <= ODISHA_BOX["lat"][1] and ODISHA_BOX["lon"][0] <= body.lon <= ODISHA_BOX["lon"][1]):
            raise HTTPException(422, "These coordinates are outside Odisha.")
        ch.update(lat=body.lat, lon=body.lon, coord_source="admin")
    for k, v in ch.items():
        setattr(loc, k, v)
    db.commit()
    audit(db, "location_changed", request, admin, target=code, **ch)
    return {"ok": True, "changes": ch}


# ---------------------------------------------------------------- jobs (pipeline steps)
JOBS: dict[str, dict] = {}
_job_lock = threading.Lock()
STEPS = {
    "ingest": "Validate the feeder data and rebuild the location series",
    "train": "Train and compare the forecast models, then evaluate alerts",
    "alerts": "Evaluate the alert rules now",
    "load15": "Run the project's live weather-driven forecast (main.py load15, needs internet)",
}


def _run_job(jid, step, user_email):
    s = get_settings()
    log = s.jobs_dir / f"{jid}.log"
    job = JOBS[jid]
    f = open(log, "w", encoding="utf-8")

    def say(*a):
        f.write(" ".join(str(x) for x in a) + "\n")
        f.flush()
    try:
        if step == "ingest":
            from ..services import ingest
            ingest.run(progress=say)
        elif step == "train":
            from ..services import forecast
            forecast.run(progress=say)
            with SessionLocal() as db:
                say("Alerts:", alert_svc.evaluate(db))
        elif step == "alerts":
            with SessionLocal() as db:
                say("Alerts:", alert_svc.evaluate(db))
        elif step == "load15":
            r = subprocess.run([sys.executable, "main.py", "load15"], cwd=s.project_root, capture_output=True,
                               text=True, timeout=3600)
            say(r.stdout[-20000:])
            say(r.stderr[-5000:])
            if r.returncode != 0:
                raise RuntimeError(f"main.py load15 exited with {r.returncode}")
        job["status"] = "done"
    except Exception:
        say("\nFAILED:\n" + traceback.format_exc())
        job["status"] = "failed"
    finally:
        f.close()
        job["finished_at"] = utcnow()
        store.clear_cache()
        forecast_store.clear_cache()
        with SessionLocal() as db:
            audit(db, f"job_{job['status']}", None, None, target=step, email=user_email, job=jid)


@router.get("/admin/steps")
def steps(_: User = Depends(require("admin"))):
    return [{"step": k, "label": v} for k, v in STEPS.items()]


@router.post("/admin/run/{step}")
def run_step(step: str, request: Request, admin: User = Depends(require("admin")), db: Session = Depends(get_db)):
    if step not in STEPS:
        raise HTTPException(404, "Unknown step.")
    with _job_lock:
        if any(j["status"] == "running" for j in JOBS.values()):
            raise HTTPException(409, "Another job is still running. Wait for it to finish.")
        jid = uuid.uuid4().hex[:12]
        JOBS[jid] = {"id": jid, "step": step, "status": "running", "started_at": utcnow(), "finished_at": None,
                     "by": admin.email}
    audit(db, "job_started", request, admin, target=step, job=jid)
    threading.Thread(target=_run_job, args=(jid, step, admin.email), daemon=True).start()
    return clean(JOBS[jid])


@router.get("/admin/jobs")
def jobs(_: User = Depends(require("admin"))):
    return clean(sorted(JOBS.values(), key=lambda j: j["started_at"], reverse=True))


@router.get("/admin/jobs/{jid}")
def job(jid: str, _: User = Depends(require("admin"))):
    j = JOBS.get(jid)
    if not j:
        raise HTTPException(404, "Job not found.")
    log = get_settings().jobs_dir / f"{jid}.log"
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()[-200:] if log.exists() else []
    return clean(j | {"log": lines})
