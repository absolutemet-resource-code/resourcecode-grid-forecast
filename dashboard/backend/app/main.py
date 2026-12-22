"""FastAPI app: Odisha Grid Forecasting System."""
import logging
from pathlib import Path

from fastapi import HTTPException, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import models  # noqa: F401
from .config import get_settings
from .db import Base, SessionLocal, engine
from .models import User
from .routers import admin, alerts, auth, compare, data, upload
from .services.alerts import ensure_thresholds

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("ogfs")
s = get_settings()
app = FastAPI(title="Odisha Grid Forecasting System", version="1.0", docs_url="/api/docs", redoc_url=None,
              openapi_url="/api/openapi.json")

app.add_middleware(CORSMiddleware, allow_origins=s.allowed_origins, allow_credentials=True,
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                   allow_headers=["Content-Type", "X-CSRF-Token"])


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault("Permissions-Policy", "geolocation=(), camera=(), microphone=()")
    if not request.url.path.startswith("/api/docs"):
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob: https://tile.openstreetmap.org; "
            # 'unsafe-eval' is needed only because echarts-gl (claygl) compiles expressions with Function()
            "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-eval'; connect-src 'self'; frame-ancestors 'none'")
    if request.url.path.startswith("/api/"):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("Unhandled error on %s", request.url.path)
    return JSONResponse({"detail": "Something went wrong on the server. The error was logged."}, status_code=500)


@app.on_event("startup")
def startup():
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        ensure_thresholds(db)
        if db.query(User).count() == 0:
            log.warning("No users yet. Create the first admin: python -m app.cli create-admin")
    if not s.cookie_secure:
        log.warning("OGFS_COOKIE_SECURE is off: only acceptable on localhost over plain HTTP.")


for r in (auth.router, admin.router, data.router, alerts.router, upload.router, compare.router):
    app.include_router(r)


@app.get("/api/health")
def health():
    return {"ok": True}


# built frontend (dashboard/frontend/dist), served from the same origin in production
DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "Not found")
        f = (DIST / path).resolve()
        if path and f.is_file() and DIST in f.parents:
            return FileResponse(f)
        return FileResponse(DIST / "index.html")
