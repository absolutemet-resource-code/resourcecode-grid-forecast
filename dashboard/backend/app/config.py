"""Settings, read from environment variables (see dashboard/.env.example). No secret is hard-coded."""
import os
import secrets
from functools import lru_cache
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
DASHBOARD = BACKEND.parent


def _env_bool(name, default):
    v = os.getenv(name)
    return default if v is None else v.strip().lower() in ("1", "true", "yes", "on")


class Settings:
    def __init__(self):
        # project that holds main.py, data/statement_1 and the existing forecast outputs
        self.project_root = Path(os.getenv("OGFS_PROJECT_ROOT", DASHBOARD.parent)).resolve()
        self.var = Path(os.getenv("OGFS_VAR_DIR", BACKEND / "var")).resolve()
        self.var.mkdir(parents=True, exist_ok=True)
        self.database_url = os.getenv("DATABASE_URL", f"sqlite:///{(self.var / 'app.db').as_posix()}")
        self.secret_key = os.getenv("OGFS_SECRET_KEY") or self._local_secret()
        self.cookie_secure = _env_bool("OGFS_COOKIE_SECURE", True)
        self.session_hours = int(os.getenv("OGFS_SESSION_HOURS", "12"))
        self.allowed_origins = [o for o in os.getenv("OGFS_ALLOWED_ORIGINS", "http://localhost:5173").split(",") if o]
        self.max_failed_logins = int(os.getenv("OGFS_MAX_FAILED_LOGINS", "5"))
        self.lockout_minutes = int(os.getenv("OGFS_LOCKOUT_MINUTES", "15"))
        self.public_url = os.getenv("OGFS_PUBLIC_URL", "http://localhost:5173")
        # optional e-mail (password reset links and alert e-mails)
        self.smtp_host = os.getenv("SMTP_HOST")
        self.smtp_port = int(os.getenv("SMTP_PORT", "587"))
        self.smtp_user = os.getenv("SMTP_USER")
        self.smtp_password = os.getenv("SMTP_PASSWORD")
        self.smtp_from = os.getenv("SMTP_FROM", self.smtp_user or "")
        self.max_upload_mb = int(os.getenv("OGFS_MAX_UPLOAD_MB", "50"))

    def _local_secret(self):
        """Development only: a random key kept in var/ (never in the code). Set OGFS_SECRET_KEY in production."""
        f = self.var / ".secret_key"
        if not f.exists():
            f.write_text(secrets.token_urlsafe(48))
        return f.read_text().strip()

    @property
    def smtp_enabled(self):
        return bool(self.smtp_host and self.smtp_from)

    # data store layout
    @property
    def series_dir(self):
        return self._dir("series")

    @property
    def forecast_dir(self):
        return self._dir("forecasts")

    @property
    def upload_dir(self):
        return self._dir("uploads")

    @property
    def jobs_dir(self):
        return self._dir("jobs")

    def _dir(self, name):
        p = self.var / name
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache
def get_settings():
    return Settings()
