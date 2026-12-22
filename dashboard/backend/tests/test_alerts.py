"""Alert de-duplication and the New > Acknowledged > Resolved flow, with made-up findings."""
import pandas as pd

from app.db import SessionLocal
from app.models import Alert, Location, Notification
from app.services import alerts as al
from conftest import csrf, login

FINDING = {"kind": "capacity", "severity": "warning", "source": "forecast", "expected_time": pd.Timestamp("2030-01-01 18:00"),
           "value": 85.0, "limit": 80.0, "unit": "%", "reason": "test finding"}


def _setup(monkeypatch, findings):
    monkeypatch.setattr(al.store, "data_range", lambda: (None, pd.Timestamp("2030-01-01")))
    monkeypatch.setattr(al.store, "usable", lambda code: True)
    monkeypatch.setattr(al.forecast_store, "combined", lambda: {})
    monkeypatch.setattr(al, "_check_location", lambda loc, th, fc, latest: list(findings()))


def test_dedupe_escalate_and_clear(client, monkeypatch):
    with SessionLocal() as db:
        db.add(Location(code="T-ONE", name="Test one", level="substation", capacity_mw=10))
        db.commit()
    state = {"f": [dict(FINDING)]}
    _setup(monkeypatch, lambda: state["f"])
    with SessionLocal() as db:
        assert al.evaluate(db)["created"] == 1
        assert al.evaluate(db)["created"] == 0              # same ongoing event: no duplicate
        assert db.query(Alert).filter_by(dedupe_key="T-ONE|capacity").count() == 1
        state["f"] = [dict(FINDING, severity="critical", value=97.0, limit=95.0)]
        al.evaluate(db)
        a = db.query(Alert).filter_by(dedupe_key="T-ONE|capacity").one()
        assert a.severity == "critical"
        assert db.query(Notification).filter(Notification.message.like("Escalated%")).count() == 1
        state["f"] = []
        assert al.evaluate(db)["cleared"] == 1
        db.refresh(a)
        assert a.condition_active is False and a.status == "new"   # still needs a person to resolve


def test_status_flow_records_user(client):
    with SessionLocal() as db:
        aid = db.query(Alert).filter_by(dedupe_key="T-ONE|capacity").one().id
    login(client, "admin")
    h = csrf(client)
    assert client.post(f"/api/alerts/{aid}/resolve", json={}, headers=h).status_code == 409
    r = client.post(f"/api/alerts/{aid}/acknowledge", json={"note": "checking"}, headers=h)
    assert r.status_code == 200
    assert client.post(f"/api/alerts/{aid}/acknowledge", json={}, headers=h).status_code == 409
    assert client.post(f"/api/alerts/{aid}/resolve", json={}, headers=h).status_code == 200
    with SessionLocal() as db:
        a = db.get(Alert, aid)
        assert a.status == "resolved" and a.ack_by == "admin@test.invalid" and a.resolved_at is not None


def test_threshold_order_validated(client):
    login(client, "admin")
    h = csrf(client)
    keys = {t["key"] for t in client.get("/api/thresholds").json()}
    assert {"capacity_warning_pct", "capacity_critical_pct"} <= keys
    assert client.put("/api/thresholds", json={"capacity_warning_pct": 99, "capacity_critical_pct": 90},
                      headers=h).status_code == 422
