"""Alert rules: capacity (forecast), sudden load change, missing data, voltage outside limits.

One open alert per (location, kind): while it is New or Acknowledged, a repeat of the same event
updates it instead of creating a duplicate. If the condition clears, the alert stays open (an operator
resolves it) but is marked "condition cleared".
"""
import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from ..db import utcnow
from ..models import Alert, Location, Notification, Threshold, User
from . import forecast_store, store
from .mailer import send_mail

DEFAULTS = {
    "capacity_warning_pct": (80.0, "Warning when forecast load is above this % of capacity", "%"),
    "capacity_critical_pct": (95.0, "Critical when forecast load is above this % of capacity", "%"),
    "lookahead_hours": (24.0, "How far ahead capacity and sudden-change alerts look", "h"),
    "sudden_change_pct": (15.0, "Warning when a 1-hour load change differs from the usual change at that time of day by more than this % of the usual level", "%"),
    "sudden_change_critical_pct": (30.0, "Critical unusual 1-hour change (same measure)", "%"),
    "missing_data_pct": (10.0, "Warning when more than this % of the last 24 h of data is missing", "%"),
    "missing_data_critical_pct": (50.0, "Critical missing data in the last 24 h", "%"),
    "voltage_low_kv": (10.01, "Warning below this line voltage (11 kV −9%, statutory band, IE Rules 1956 r.54)", "kV"),
    "voltage_high_kv": (11.66, "Warning above this line voltage (11 kV +6%, statutory band)", "kV"),
    "voltage_critical_low_kv": (9.63, "Critical below this line voltage (11 kV −12.5%, dashboard default: set to your practice)", "kV"),
    "voltage_critical_high_kv": (12.1, "Critical above this line voltage (11 kV +10%, dashboard default)", "kV"),
}
SUDDEN_LEVELS = {"tpcodl", "district", "division"}     # substations only when they have a capacity


def ensure_thresholds(db: Session):
    have = {t.key for t in db.query(Threshold).all()}
    for k, (v, label, unit) in DEFAULTS.items():
        if k not in have:
            db.add(Threshold(key=k, value=v, label=label, unit=unit))
    db.commit()


def thresholds(db: Session) -> dict:
    return {t.key: t.value for t in db.query(Threshold).all()} | \
        {k: v[0] for k, v in DEFAULTS.items() if not db.get(Threshold, k)}


def _ist(t):
    return pd.Timestamp(t).strftime("%d %b %Y %H:%M IST")


def _check_location(loc: Location, th: dict, fc: pd.DataFrame | None, latest_global):
    """Return a list of findings (dicts) for one location."""
    out = []
    # ---- forecast-based rules
    if fc is not None and len(fc):
        win = fc[fc.index < fc.index.min() + pd.Timedelta(hours=th["lookahead_hours"])]
        if loc.capacity_mw and loc.capacity_mw > 0 and len(win):
            pct = 100 * win["yhat"] / loc.capacity_mw
            for sev, key in (("critical", "capacity_critical_pct"), ("warning", "capacity_warning_pct")):
                over = pct[pct > th[key]]
                if len(over):
                    t = over.index[0]
                    peak_t = pct.idxmax()
                    out.append(dict(kind="capacity", severity=sev, source="forecast", expected_time=t,
                                    value=float(win.loc[peak_t, "yhat"]), limit=float(loc.capacity_mw * th[key] / 100),
                                    unit="MW", reason=f"Forecast load reaches {pct.max():.0f}% of the {loc.capacity_mw:,.0f} MW "
                                    f"capacity (limit {th[key]:.0f}%). First above the limit at {_ist(t)}; peak "
                                    f"{win.loc[peak_t, 'yhat']:,.1f} MW at {_ist(peak_t)}."))
                    break
        if (loc.level in SUDDEN_LEVELS or loc.capacity_mw) and latest_global is not None:
            f = _unusual_change(loc.code, win["yhat"], latest_global, th, "Forecast",
                                seg=win["seg"] if "seg" in win else None)
            if f:
                out.append(f)
    # ---- data-based rules (last 24 h before the newest timestamp in the data)
    if latest_global is not None:
        s = store.series(loc.code, latest_global - pd.Timedelta(hours=24) + pd.Timedelta(minutes=15), latest_global)
        miss = 100 * s["missing"].mean() if len(s) else 100.0
        for sev, key in (("critical", "missing_data_critical_pct"), ("warning", "missing_data_pct")):
            if miss > th[key]:
                last = store.latest_time(loc.code)
                out.append(dict(kind="missing_data", severity=sev, source="actual", expected_time=latest_global,
                                value=float(miss), limit=float(th[key]), unit="%",
                                reason=f"{miss:.0f}% of the 15-minute blocks in the last 24 h are missing "
                                f"(limit {th[key]:.0f}%). Last reading: {_ist(last) if last is not None else 'none'}."))
                break
        if loc.level in SUDDEN_LEVELS or loc.capacity_mw:
            f = _unusual_change(loc.code, s["mw"], latest_global, th, "Measured", source="actual")
            prev = next((o for o in out if o["kind"] == "sudden_change"), None)
            # one sudden-change finding per location: keep the more severe (forecast wins a tie)
            if f and (prev is None or (f["severity"] == "critical" and prev["severity"] == "warning")):
                out = [o for o in out if o["kind"] != "sudden_change"] + [f]
        v = s["v_kv"].dropna() if "v_kv" in s else pd.Series(dtype=float)
        if len(v):
            lo_t, hi_t = v.idxmin(), v.idxmax()
            checks = [("critical", v.min() < th["voltage_critical_low_kv"], v.min(), th["voltage_critical_low_kv"], lo_t, "below"),
                      ("critical", v.max() > th["voltage_critical_high_kv"], v.max(), th["voltage_critical_high_kv"], hi_t, "above"),
                      ("warning", v.min() < th["voltage_low_kv"], v.min(), th["voltage_low_kv"], lo_t, "below"),
                      ("warning", v.max() > th["voltage_high_kv"], v.max(), th["voltage_high_kv"], hi_t, "above")]
            for sev, hit, val, lim, t, word in checks:
                if hit:
                    out.append(dict(kind="voltage", severity=sev, source="actual", expected_time=t, value=float(val),
                                    limit=float(lim), unit="kV",
                                    reason=f"Average feeder line voltage {val:.2f} kV at {_ist(t)} is {word} the "
                                    f"{lim:.2f} kV limit."))
                    break
    return out


def _unusual_change(code, y, latest, th, what, source="forecast", seg=None):
    """1-hour change compared with the usual 1-hour change at the same block (last 28 days)."""
    y = y.dropna()
    if len(y) < 5:
        return None
    hist = store.series(code, latest - pd.Timedelta(days=28), latest)["mw"]
    dh = hist - hist.shift(4)
    blk = lambda ix: ix.hour * 4 + ix.minute // 15
    usual = dh.groupby(blk(dh.index)).median()
    level = float(hist.mean())
    if not level or not np.isfinite(level):
        return None
    ch = y - y.shift(4)
    if seg is not None:                    # never measure across the 24 h / 7-day model boundary
        s = seg.reindex(y.index)
        ch = ch[s == s.shift(4)]
    ch = ch.dropna()
    dev = (ch - usual.reindex(blk(ch.index)).to_numpy()).abs()
    pct = 100 * dev / level
    if not len(pct) or not np.isfinite(pct.max()):
        return None
    t = pct.idxmax()
    for sev, key in (("critical", "sudden_change_critical_pct"), ("warning", "sudden_change_pct")):
        if pct.max() > th[key]:
            u = usual.get(int(blk(pd.DatetimeIndex([t]))[0]), 0.0)
            return dict(kind="sudden_change", severity=sev, source=source, expected_time=t, value=float(ch[t]),
                        limit=float(level * th[key] / 100), unit="MW",
                        reason=f"{what} load changes by {ch[t]:+,.1f} MW in the hour to {_ist(t)}, while the usual change "
                        f"at that time is {u:+,.1f} MW (last 28 days). The difference is {pct.max():.0f}% of the usual "
                        f"{level:,.1f} MW level (limit {th[key]:.0f}%).")
    return None


def evaluate(db: Session) -> dict:
    th = thresholds(db)
    _, latest = store.data_range()
    fcs = forecast_store.combined()
    locs = db.query(Location).all()
    open_alerts = {a.dedupe_key: a for a in db.query(Alert).filter(Alert.status != "resolved").all()}
    seen, created, updated = set(), 0, 0
    new_alerts = []
    for loc in locs:
        if not store.usable(loc.code):
            continue
        fc = fcs.get(loc.code)
        for f in _check_location(loc, th, fc, latest):
            key = f"{loc.code}|{f['kind']}"
            seen.add(key)
            exp = pd.Timestamp(f["expected_time"]).to_pydatetime() if f.get("expected_time") is not None else None
            a = open_alerts.get(key)
            if a:
                escalated = a.severity == "warning" and f["severity"] == "critical"
                a.severity = f["severity"]
                a.value, a.limit, a.unit, a.reason, a.expected_time = f["value"], f["limit"], f["unit"], f["reason"], exp
                a.last_seen, a.condition_active = utcnow(), True
                if escalated:
                    db.add(Notification(alert_id=a.id, severity="critical",
                                        message=f"Escalated to CRITICAL: {loc.name}: {f['reason']}"))
                updated += 1
            else:
                a = Alert(dedupe_key=key, location_code=loc.code, location_name=loc.name, kind=f["kind"],
                          severity=f["severity"], source=f["source"], expected_time=exp, value=f["value"],
                          limit=f["limit"], unit=f["unit"], reason=f["reason"])
                db.add(a)
                db.flush()
                db.add(Notification(alert_id=a.id, severity=f["severity"],
                                    message=f"{f['severity'].upper()}: {loc.name}: {f['reason']}"))
                new_alerts.append(a)
                created += 1
    cleared = 0
    for key, a in open_alerts.items():
        if key not in seen and a.condition_active:
            a.condition_active = False
            a.note = (a.note + f"\nCondition cleared at {utcnow():%Y-%m-%d %H:%M} UTC.").strip()
            cleared += 1
    db.commit()
    if new_alerts:
        _email(db, new_alerts)
    return {"created": created, "updated": updated, "cleared": cleared}


def _email(db: Session, alerts):
    users = db.query(User).filter(User.active.is_(True), User.email_alerts.is_(True),
                                  User.role.in_(["admin", "operator"])).all()
    if not users:
        return
    lines = [f"[{a.severity.upper()}] {a.location_name} ({a.kind.replace('_', ' ')}): {a.reason}" for a in alerts]
    body = "New alerts from the Odisha Grid Forecasting System:\n\n" + "\n\n".join(lines)
    for u in users:
        send_mail(u.email, f"{len(alerts)} new grid alert(s)", body)


def counts(db: Session) -> dict:
    rows = db.query(Alert.severity, Alert.status).filter(Alert.status != "resolved").all()
    out = {"critical": 0, "warning": 0, "new": 0, "acknowledged": 0}
    for sev, st in rows:
        out[sev] = out.get(sev, 0) + 1
        out[st] = out.get(st, 0) + 1
    out["active"] = len(rows)
    return out


__all__ = ["evaluate", "ensure_thresholds", "thresholds", "counts", "np"]
