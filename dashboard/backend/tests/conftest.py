"""Tests use a throw-away folder and database with made-up rows. They never read the real data."""
import os
import secrets
import sys
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="ogfs-test-"))
os.environ.update({
    "OGFS_VAR_DIR": str(_TMP / "var"),
    "OGFS_PROJECT_ROOT": str(_TMP / "project"),        # empty: no real data is reachable
    "DATABASE_URL": f"sqlite:///{(_TMP / 'test.db').as_posix()}",
    "OGFS_SECRET_KEY": secrets.token_urlsafe(32),
    "OGFS_COOKIE_SECURE": "false",
    "OGFS_MAX_FAILED_LOGINS": "3",
})
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import User  # noqa: E402
from app.security import hash_password  # noqa: E402

PASSWORD = "test-pass-" + secrets.token_hex(4) + "9"


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        with SessionLocal() as db:
            for role in ("admin", "operator", "viewer"):
                db.add(User(email=f"{role}@test.invalid", name=role.title(), role=role,
                            password_hash=hash_password(PASSWORD)))
            db.commit()
        yield c


def login(client, role, password=PASSWORD):
    client.cookies.clear()
    r = client.post("/api/auth/login", json={"email": f"{role}@test.invalid", "password": password})
    return r


def csrf(client):
    return {"X-CSRF-Token": client.cookies.get("ogfs_csrf", "")}
