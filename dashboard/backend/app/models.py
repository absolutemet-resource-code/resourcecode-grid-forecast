"""Database tables. Time series stay in Parquet files (var/series); the database holds users,
sessions, audit log, locations, thresholds, alerts, notifications, datasets, quality and model results."""
from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, utcnow

ROLES = ("admin", "operator", "viewer")


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(16), default="viewer")
    password_hash: Mapped[str] = mapped_column(String(255))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    email_alerts: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at = mapped_column(DateTime, default=utcnow)
    last_login = mapped_column(DateTime, nullable=True)
    password_changed_at = mapped_column(DateTime, default=utcnow)


class UserSession(Base):
    __tablename__ = "sessions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)        # sha256 of the cookie token
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    csrf: Mapped[str] = mapped_column(String(64))
    created_at = mapped_column(DateTime, default=utcnow)
    expires_at = mapped_column(DateTime)
    ip: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(String(255), default="")


class LoginAttempt(Base):
    __tablename__ = "login_attempts"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), index=True)
    ip: Mapped[str] = mapped_column(String(64), index=True)
    ok: Mapped[bool] = mapped_column(Boolean)
    at = mapped_column(DateTime, default=utcnow, index=True)


class ResetToken(Base):
    __tablename__ = "reset_tokens"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)        # sha256 of the token
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    expires_at = mapped_column(DateTime)
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    at = mapped_column(DateTime, default=utcnow, index=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    user_email: Mapped[str] = mapped_column(String(254), default="")
    action: Mapped[str] = mapped_column(String(64), index=True)
    target: Mapped[str] = mapped_column(String(255), default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    ip: Mapped[str] = mapped_column(String(64), default="")


class Location(Base):
    __tablename__ = "locations"
    code: Mapped[str] = mapped_column(String(80), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    level: Mapped[str] = mapped_column(String(16), index=True)          # tpcodl | district | division | substation
    parent: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    district: Mapped[str | None] = mapped_column(String(60), nullable=True)
    circle: Mapped[str | None] = mapped_column(String(40), nullable=True)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    coord_source: Mapped[str] = mapped_column(String(40), default="none")  # none | district centroid | admin
    capacity_mw: Mapped[float | None] = mapped_column(Float, nullable=True)
    n_feeders: Mapped[int] = mapped_column(Integer, default=0)
    mapping_note: Mapped[str] = mapped_column(String(255), default="")


class Threshold(Base):
    __tablename__ = "thresholds"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[float] = mapped_column(Float)
    label: Mapped[str] = mapped_column(String(160))
    unit: Mapped[str] = mapped_column(String(16), default="")
    updated_by: Mapped[str] = mapped_column(String(254), default="system")
    updated_at = mapped_column(DateTime, default=utcnow)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(primary_key=True)
    dedupe_key: Mapped[str] = mapped_column(String(160), index=True)
    location_code: Mapped[str] = mapped_column(String(80), index=True)
    location_name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(32))                       # capacity | sudden_change | missing_data | voltage
    severity: Mapped[str] = mapped_column(String(16))                   # warning | critical
    status: Mapped[str] = mapped_column(String(16), default="new", index=True)  # new | acknowledged | resolved
    source: Mapped[str] = mapped_column(String(16), default="forecast")  # forecast | actual
    expected_time = mapped_column(DateTime, nullable=True)              # IST, naive
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    limit: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str] = mapped_column(String(16), default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    first_seen = mapped_column(DateTime, default=utcnow)
    last_seen = mapped_column(DateTime, default=utcnow)
    condition_active: Mapped[bool] = mapped_column(Boolean, default=True)
    ack_by: Mapped[str | None] = mapped_column(String(254), nullable=True)
    ack_at = mapped_column(DateTime, nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(254), nullable=True)
    resolved_at = mapped_column(DateTime, nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    alert_id: Mapped[int | None] = mapped_column(ForeignKey("alerts.id", ondelete="CASCADE"), nullable=True)
    severity: Mapped[str] = mapped_column(String(16), default="info")
    message: Mapped[str] = mapped_column(Text)
    created_at = mapped_column(DateTime, default=utcnow, index=True)


class NotificationRead(Base):
    __tablename__ = "notification_reads"
    __table_args__ = (UniqueConstraint("notification_id", "user_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    notification_id: Mapped[int] = mapped_column(ForeignKey("notifications.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))


class Dataset(Base):
    __tablename__ = "datasets"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(16))                       # base | upload
    uploaded_by: Mapped[str] = mapped_column(String(254), default="system")
    created_at = mapped_column(DateTime, default=utcnow)
    original_path: Mapped[str] = mapped_column(String(500), default="")
    clean_path: Mapped[str] = mapped_column(String(500), default="")
    rows_total: Mapped[int] = mapped_column(Integer, default=0)
    rows_rejected: Mapped[int] = mapped_column(Integer, default=0)
    rows_corrected: Mapped[int] = mapped_column(Integer, default=0)
    start = mapped_column(DateTime, nullable=True)
    end = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="valid")    # valid | needs_review | rejected
    summary: Mapped[dict] = mapped_column(JSON, default=dict)


class DataQuality(Base):
    __tablename__ = "data_quality"
    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    location_code: Mapped[str] = mapped_column(String(80), index=True)
    pct_complete: Mapped[float] = mapped_column(Float)
    rows_total: Mapped[int] = mapped_column(Integer)
    rows_rejected: Mapped[int] = mapped_column(Integer)
    rows_corrected: Mapped[int] = mapped_column(Integer)
    start = mapped_column(DateTime, nullable=True)
    end = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(16))
    reasons: Mapped[dict] = mapped_column(JSON, default=dict)


class ModelResult(Base):
    __tablename__ = "model_results"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_at = mapped_column(DateTime, default=utcnow)
    horizon: Mapped[str] = mapped_column(String(8), index=True)         # 24h | 7d
    location_code: Mapped[str] = mapped_column(String(80), index=True)
    model: Mapped[str] = mapped_column(String(32))
    mae: Mapped[float | None] = mapped_column(Float, nullable=True)
    rmse: Mapped[float | None] = mapped_column(Float, nullable=True)
    mape: Mapped[float | None] = mapped_column(Float, nullable=True)
    coverage_p10_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    n_test: Mapped[int] = mapped_column(Integer, default=0)
    is_best: Mapped[bool] = mapped_column(Boolean, default=False)
    beats_baseline: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str] = mapped_column(String(255), default="")
