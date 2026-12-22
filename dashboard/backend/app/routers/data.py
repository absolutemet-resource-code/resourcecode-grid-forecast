"""Read-only data for the dashboard (any signed-in role)."""
import io
import json
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..models import Alert, Dataset, DataQuality, Location, ModelResult, User
from ..security import current_user
from ..services import alerts as alert_svc
from ..services import forecast_store, store
from ..util import clean, num, parse_time, ts

router = APIRouter(prefix="/api", tags=["data"])
LEVEL_ORDER = ["tpcodl", "district", "division", "substation"]
HORIZONS = forecast_store.HORIZONS


def _loc(db, code) -> Location:
    loc = db.get(Location, code)
    if not loc:
        raise HTTPException(404, f"Unknown location '{code}'.")
    return loc


def _subtree(db, code) -> list[str]:
    allp = {l.code: l.parent for l in db.query(Location.code, Location.parent).all()}
    out, frontier = {code}, {code}
    while frontier:
        frontier = {c for c, p in allp.items() if p in frontier} - out
        out |= frontier
    return list(out)


def _hdr(code=None):
    p = store.provenance(code)
    m = forecast_store.meta()
    p["forecast_run"] = m.get("run_at")
    p["engine"] = m.get("engine")
    return p


def _guard(code):
    q = store.quality_of(code)["status"]
    if q == "rejected" and not store.usable(code):
        raise HTTPException(409, "This location's data was Rejected by validation and is not shown. See Data quality.")
    if q == "no_data":
        raise HTTPException(404, "No data for this location.")


# ---------------------------------------------------------------- meta / locations / geo
@router.get("/meta")
def meta(_: User = Depends(current_user), db: Session = Depends(get_db)):
    t0, t1 = store.data_range()
    m = forecast_store.meta()
    return clean(dict(data_start=t0, latest=t1, provenance=_hdr(), forecast=m, horizons=list(HORIZONS),
                      levels=LEVEL_ORDER, thresholds=alert_svc.thresholds(db), timezone="IST (UTC+05:30)"))


@router.get("/locations")
def locations(_: User = Depends(current_user), db: Session = Depends(get_db)):
    q = store.quality_map()
    out = []
    for l in db.query(Location).all():
        out.append(dict(code=l.code, name=l.name, level=l.level, parent=l.parent, district=l.district, circle=l.circle,
                        lat=l.lat, lon=l.lon, coord_source=l.coord_source, capacity_mw=l.capacity_mw,
                        n_feeders=l.n_feeders, mapping_note=l.mapping_note,
                        quality=q.get(l.code, {}).get("status", "no_data"),
                        pct_complete=q.get(l.code, {}).get("pct_complete")))
    out.sort(key=lambda r: (LEVEL_ORDER.index(r["level"]), r["name"]))
    return clean(out)


@router.get("/locations/{code}")
def location_detail(code: str, _: User = Depends(current_user), db: Session = Depends(get_db)):
    l = _loc(db, code)
    kids = db.query(Location).filter(Location.parent == code).order_by(Location.name).all()
    alerts = db.query(Alert).filter(Alert.location_code == code).order_by(Alert.id.desc()).limit(20).all()
    return clean(dict(code=l.code, name=l.name, level=l.level, parent=l.parent, district=l.district,
                      circle=l.circle, capacity_mw=l.capacity_mw, lat=l.lat, lon=l.lon, n_feeders=l.n_feeders,
                      mapping_note=l.mapping_note, quality=store.quality_of(code),
                      children=[dict(code=k.code, name=k.name, level=k.level) for k in kids],
                      alerts=[_alert_out(a) for a in alerts], provenance=_hdr(code)))


def _alert_out(a: Alert):
    return dict(id=a.id, location_code=a.location_code, location_name=a.location_name, kind=a.kind,
                severity=a.severity, status=a.status, source=a.source, expected_time=a.expected_time, value=a.value,
                limit=a.limit, unit=a.unit, reason=a.reason, first_seen=a.first_seen, last_seen=a.last_seen,
                condition_active=a.condition_active, ack_by=a.ack_by, ack_at=a.ack_at, resolved_by=a.resolved_by,
                resolved_at=a.resolved_at, note=a.note)


@router.get("/geo/districts")
def districts_geo(_: User = Depends(current_user)):
    f = Path(__file__).resolve().parent.parent / "resources" / "odisha_districts.geojson"
    return json.loads(f.read_text())


# ---------------------------------------------------------------- KPIs
def _best_result(db, code, horizon):
    return db.query(ModelResult).filter(ModelResult.location_code == code, ModelResult.horizon == horizon,
                                        ModelResult.is_best.is_(True)).first()


@router.get("/kpis")
def kpis(location: str = "TPCODL", horizon: str = "24h", _: User = Depends(current_user),
         db: Session = Depends(get_db)):
    l = _loc(db, location)
    _, latest = store.data_range()
    s = store.series(location, latest - pd.Timedelta(days=1), latest) if latest is not None else None
    cur = s["mw"].iloc[-1] if s is not None and len(s) else None
    last_t = store.latest_time(location)
    fc = forecast_store.forecast(location, horizon)
    peak = peak_t = None
    if fc is not None and len(fc):
        peak_t = fc["yhat"].idxmax()
        peak = fc.loc[peak_t, "yhat"]
    cap = l.capacity_mw
    best = _best_result(db, location, horizon)
    base = db.query(ModelResult).filter(ModelResult.location_code == location, ModelResult.horizon == horizon,
                                        ModelResult.model == "naive").first()
    sub = _subtree(db, location)
    act = db.query(Alert).filter(Alert.status != "resolved", Alert.location_code.in_(sub)).all()
    th = alert_svc.thresholds(db)
    cap_pct = 100 * peak / cap if cap and peak is not None else None
    status = "no_data" if cur is None or np.isnan(cur) else "normal"
    if any(a.severity == "critical" for a in act):
        status = "critical"
    elif any(a.severity == "warning" for a in act) and status != "no_data":
        status = "warning"
    return clean(dict(
        location=dict(code=l.code, name=l.name, level=l.level),
        latest=latest, current_mw=cur, current_estimated=bool(s["est"].iloc[-1]) if s is not None and len(s) else False,
        last_reading=last_t, forecast_peak_mw=peak, forecast_peak_time=peak_t, horizon=horizon,
        capacity_mw=cap, capacity_used_pct=cap_pct, current_capacity_pct=100 * cur / cap if cap and cur else None,
        capacity_status=None if cap_pct is None else ("critical" if cap_pct > th["capacity_critical_pct"] else
                                                      "warning" if cap_pct > th["capacity_warning_pct"] else "normal"),
        alerts=dict(active=len(act), critical=sum(a.severity == "critical" for a in act),
                    warning=sum(a.severity == "warning" for a in act), new=sum(a.status == "new" for a in act)),
        accuracy=dict(model=best.model if best else None, mape=best.mape if best else None,
                      mae=best.mae if best else None, accuracy_pct=100 - best.mape if best and best.mape else None,
                      baseline_mape=base.mape if base else None,
                      beats_baseline=bool(best and best.beats_baseline)),
        status=status, quality=store.quality_of(location), provenance=_hdr(location)))


# ---------------------------------------------------------------- series
def _agg(s: pd.DataFrame, agg: str):
    if agg == "15min":
        return s
    r = s.resample(agg)
    out = pd.DataFrame({"mw": r["mw"].mean(), "mw_max": r["mw"].max(), "v_kv": r["v_kv"].mean(),
                        "est": r["est"].max(), "missing": r["missing"].mean() > 0.5})
    out["n_missing"] = r["missing"].sum()
    return out


@router.get("/series")
def series(location: str, start: str | None = None, end: str | None = None, agg: str = Query("1h", pattern="^(15min|1h|1D)$"),
           format: str = "json", _: User = Depends(current_user), db: Session = Depends(get_db)):
    _loc(db, location)
    _guard(location)
    t0, t1 = store.data_range()
    end_t = parse_time(end, "end") or t1
    start_t = parse_time(start, "start") or end_t - pd.Timedelta(days=7)
    if (end_t - start_t) > pd.Timedelta(days=400):
        raise HTTPException(422, "Choose a period of at most 400 days.")
    s = _agg(store.series(location, start_t, end_t), agg)
    if format == "csv":
        buf = io.StringIO()
        out = s.copy()
        out.index = out.index.strftime("%Y-%m-%d %H:%M")
        out.index.name = "time_ist"
        out.round(3).to_csv(buf)
        buf.seek(0)
        return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                                 headers={"Content-Disposition": f'attachment; filename="{location}_{agg}.csv"'})
    return clean(dict(location=location, agg=agg, start=start_t, end=end_t, provenance=_hdr(location),
                      points=[dict(t=ts(t), mw=num(r.mw, 3), est=bool(r.est), missing=bool(r.missing),
                                   v_kv=num(r.v_kv, 3)) for t, r in s.iterrows()]))


# ---------------------------------------------------------------- forecast
@router.get("/forecast")
def forecast(location: str, horizon: str = "24h", history_days: int = 3, _: User = Depends(current_user),
             db: Session = Depends(get_db)):
    if horizon not in HORIZONS:
        raise HTTPException(422, "Horizon must be 24h or 7d.")
    _loc(db, location)
    _guard(location)
    fc = forecast_store.forecast(location, horizon)
    bt = forecast_store.backtest(location, horizon)
    _, latest = store.data_range()
    hist = store.series(location, latest - pd.Timedelta(days=history_days) + pd.Timedelta(minutes=15), latest)
    res = db.query(ModelResult).filter(ModelResult.location_code == location, ModelResult.horizon == horizon).all()
    scores = [dict(model=r.model, mae=r.mae, rmse=r.rmse, mape=r.mape, n_test=r.n_test, is_best=r.is_best,
                   beats_baseline=r.beats_baseline, coverage=r.coverage_p10_p90, note=r.note) for r in res]
    best = next((r for r in scores if r["is_best"]), None)
    naive = next((r for r in scores if r["model"] == "naive"), None)
    any_beats = any(r["beats_baseline"] for r in scores)
    out = dict(location=location, horizon=horizon, provenance=_hdr(location), scores=scores, best=best,
               baseline_beaten=bool(best and best["beats_baseline"]), any_model_beats_baseline=any_beats,
               baseline=naive, history=[dict(t=ts(t), mw=num(r.mw, 3), est=bool(r.est)) for t, r in hist.iterrows()],
               forecast=[], backtest=[])
    if fc is not None:
        mcols = [c for c in forecast_store.MODELS if c in fc.columns]
        out["forecast"] = [dict(t=ts(t), yhat=num(r["yhat"], 3), p10=num(r["p10"], 3), p90=num(r["p90"], 3),
                                **{m: num(r[m], 3) for m in mcols}) for t, r in fc.iterrows()]
        out["model"] = str(fc["model"].iloc[0])
    if bt is not None:
        mcols = [c for c in forecast_store.MODELS if c in bt.columns]
        out["backtest"] = [dict(t=ts(t), y=num(r["y"], 3), best=num(r["best"], 3), p10=num(r["p10"], 3),
                                p90=num(r["p90"], 3), est=bool(r["est"]), **{m: num(r[m], 3) for m in mcols})
                           for t, r in bt.iterrows()]
    return clean(out)


@router.get("/forecast.csv")
def forecast_csv(location: str, horizon: str = "24h", _: User = Depends(current_user)):
    fc = forecast_store.forecast(location, horizon)
    if fc is None:
        raise HTTPException(404, "No forecast for this location.")
    out = fc.copy()
    out.index = out.index.strftime("%Y-%m-%d %H:%M")
    out.index.name = "time_ist"
    return StreamingResponse(iter([out.round(3).to_csv()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="forecast_{location}_{horizon}.csv"'})


# ---------------------------------------------------------------- map
def _status_by_location(db):
    st = {}
    for a in db.query(Alert).filter(Alert.status != "resolved").all():
        cur = st.get(a.location_code)
        if a.severity == "critical" or cur is None:
            st[a.location_code] = a.severity
    return st


@router.get("/map")
def map_data(level: str = "district", horizon: str = "24h", parent: str | None = None,
             _: User = Depends(current_user), db: Session = Depends(get_db)):
    if level not in LEVEL_ORDER:
        raise HTTPException(422, "Unknown level.")
    q = db.query(Location).filter(Location.level == level)
    if parent:
        q = q.filter(Location.code.in_(_subtree(db, parent)))
    locs = q.all()
    _, latest = store.data_range()
    fcs = forecast_store.all_forecasts(horizon)
    alert_st = _status_by_location(db)
    th = alert_svc.thresholds(db)
    times, rows = None, []
    for l in locs:
        qual = store.quality_of(l.code)["status"]
        r = dict(code=l.code, name=l.name, level=l.level, parent=l.parent, district=l.district, lat=l.lat, lon=l.lon,
                 coord_source=l.coord_source, capacity_mw=l.capacity_mw, quality=qual)
        if qual in ("rejected", "no_data") and not store.usable(l.code):
            r.update(status="no_data", current_mw=None, forecast_peak_mw=None, frames=None)
            rows.append(r)
            continue
        s = store.series(l.code, latest - pd.Timedelta(hours=1), latest)
        cur = s["mw"].dropna()
        r["current_mw"] = float(cur.iloc[-1]) if len(cur) else None
        r["current_estimated"] = bool(s["est"].iloc[-1]) if len(s) else False
        f = fcs[fcs["code"] == l.code] if fcs is not None else None
        if f is not None and len(f):
            hourly = f.set_index("time")["yhat"].resample("1h").mean()
            times = times if times is not None else hourly.index
            r["frames"] = [num(v, 2) for v in hourly.reindex(times).to_numpy()]
            pk = f.loc[f["yhat"].idxmax()]
            r["forecast_peak_mw"], r["forecast_peak_time"] = float(pk["yhat"]), ts(pk["time"])
        else:
            r["frames"], r["forecast_peak_mw"] = None, None
        if r["current_mw"] is None and r["forecast_peak_mw"] is None:
            r["status"] = "no_data"
        else:
            r["status"] = alert_st.get(l.code, "normal")
        if l.capacity_mw and r.get("forecast_peak_mw") is not None:
            r["capacity_used_pct"] = 100 * r["forecast_peak_mw"] / l.capacity_mw
        rows.append(r)
    return clean(dict(level=level, horizon=horizon, latest=latest, times=[ts(t) for t in times] if times is not None else [],
                      thresholds=dict(warning=th["capacity_warning_pct"], critical=th["capacity_critical_pct"]),
                      locations=rows, provenance=_hdr()))


# ---------------------------------------------------------------- heatmap / comparison bar / 3D
@router.get("/heatmap")
def heatmap(location: str, start: str | None = None, end: str | None = None, mode: str = "weekday",
            _: User = Depends(current_user), db: Session = Depends(get_db)):
    _loc(db, location)
    _guard(location)
    t0, t1 = store.data_range()
    end_t = parse_time(end, "end") or t1
    start_t = parse_time(start, "start") or end_t - pd.Timedelta(days=28)
    h = store.series(location, start_t, end_t)["mw"].resample("1h").mean()
    return clean(dict(location=location, mode=mode, provenance=_hdr(location), **matrix(h, mode)))


DOW = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def matrix(h: pd.Series, mode: str):
    """hour x weekday (mean) or hour x date matrix from an hourly series."""
    df = pd.DataFrame({"mw": h, "hour": h.index.hour})
    if mode == "weekday":
        df["col"] = h.index.dayofweek
        m = df.pivot_table(index="hour", columns="col", values="mw", aggfunc="mean").reindex(index=range(24), columns=range(7))
        cols = DOW
    else:
        df["col"] = h.index.strftime("%Y-%m-%d")
        m = df.pivot_table(index="hour", columns="col", values="mw", aggfunc="mean", dropna=False).reindex(index=range(24))
        cols = list(m.columns)
    return dict(hours=list(range(24)), columns=cols, values=[[num(v, 2) for v in row] for row in m.to_numpy()])


@router.get("/compare/locations")
def compare_locations(level: str = "district", start: str | None = None, end: str | None = None,
                      horizon: str = "24h", _: User = Depends(current_user), db: Session = Depends(get_db)):
    t0, t1 = store.data_range()
    end_t = parse_time(end, "end") or t1
    start_t = parse_time(start, "start") or end_t - pd.Timedelta(days=7)
    rows = []
    for l in db.query(Location).filter(Location.level == level).order_by(Location.name).all():
        if not store.usable(l.code):
            rows.append(dict(code=l.code, name=l.name, status="no_data"))
            continue
        s = store.series(l.code, start_t, end_t)["mw"]
        f = forecast_store.forecast(l.code, horizon)
        rows.append(dict(code=l.code, name=l.name, status="ok", avg_mw=s.mean(), peak_mw=s.max(),
                         forecast_peak_mw=f["yhat"].max() if f is not None else None, capacity_mw=l.capacity_mw,
                         coverage_pct=100 * s.notna().mean(), quality=store.quality_of(l.code)["status"]))
    return clean(dict(level=level, start=start_t, end=end_t, rows=rows, provenance=_hdr()))


@router.get("/3d/surface")
def surface(location: str, start: str | None = None, end: str | None = None, mode: str = "date",
            _: User = Depends(current_user), db: Session = Depends(get_db)):
    """hour x date (or weekday) grid of hourly MW, aggregated here so the 3D view stays smooth."""
    _loc(db, location)
    _guard(location)
    t0, t1 = store.data_range()
    end_t = parse_time(end, "end") or t1
    start_t = parse_time(start, "start") or end_t - pd.Timedelta(days=28)
    if (end_t - start_t) > pd.Timedelta(days=120) and mode == "date":
        raise HTTPException(422, "For the date view choose at most 120 days (use the weekday view for longer periods).")
    h = store.series(location, start_t, end_t)["mw"].resample("1h").mean()
    return clean(dict(location=location, mode=mode, provenance=_hdr(location), **matrix(h, mode)))


@router.get("/3d/locations")
def locations_by_hour(level: str = "district", day: str | None = None, source: str = "actual", horizon: str = "24h",
                      _: User = Depends(current_user), db: Session = Depends(get_db)):
    """hour x location MW for one day (actual) or the first forecast day."""
    locs = [l for l in db.query(Location).filter(Location.level == level).order_by(Location.name).all()
            if store.usable(l.code)]
    if level == "substation":
        locs = locs[:40]
    _, latest = store.data_range()
    vals, names, day_used = [], [], None
    for l in locs:
        if source == "forecast":
            f = forecast_store.forecast(l.code, horizon)
            if f is None:
                continue
            h = f["yhat"].resample("1h").mean().iloc[:24]
            day_used = ts(h.index[0])
        else:
            d0 = parse_time(day, "day") or latest.floor("D")
            h = store.series(l.code, d0, d0 + pd.Timedelta(hours=23, minutes=45))["mw"].resample("1h").mean()
            day_used = ts(d0)
        names.append(l.name)
        vals.append([num(v, 2) for v in h.to_numpy()[:24]])
    return clean(dict(level=level, source=source, day=day_used, hours=list(range(24)), locations=names,
                      values=vals, provenance=_hdr()))


@router.get("/models")
def models(horizon: str = "24h", level: str | None = None, _: User = Depends(current_user), db: Session = Depends(get_db)):
    q = db.query(ModelResult, Location).join(Location, Location.code == ModelResult.location_code).filter(
        ModelResult.horizon == horizon)
    if level:
        q = q.filter(Location.level == level)
    rows = [dict(location=l.code, name=l.name, level=l.level, model=r.model, mae=r.mae, rmse=r.rmse, mape=r.mape,
                 n_test=r.n_test, is_best=r.is_best, beats_baseline=r.beats_baseline, coverage=r.coverage_p10_p90,
                 note=r.note) for r, l in q.all()]
    by_loc = {}
    for r in rows:
        by_loc.setdefault(r["location"], []).append(r)
    not_beaten = [loc for loc, rs in by_loc.items() if not any(x["beats_baseline"] for x in rs)]
    best_not_beating = [loc for loc, rs in by_loc.items()
                        if any(x["is_best"] and not x["beats_baseline"] and x["model"] != "naive" for x in rs)]
    return clean(dict(horizon=horizon, rows=rows, meta=forecast_store.meta(), no_model_beats_baseline=not_beaten,
                      chosen_model_worse_than_baseline=best_not_beating, provenance=_hdr()))


# ---------------------------------------------------------------- data quality
@router.get("/datasets")
def datasets(_: User = Depends(current_user), db: Session = Depends(get_db)):
    return [clean(dict(id=d.id, name=d.name, source=d.source, kind=d.kind, uploaded_by=d.uploaded_by,
                       created_at=d.created_at, rows_total=d.rows_total, rows_rejected=d.rows_rejected,
                       rows_corrected=d.rows_corrected, start=d.start, end=d.end, status=d.status, summary=d.summary))
            for d in db.query(Dataset).order_by(Dataset.id).all()]


@router.get("/quality")
def quality(dataset_id: int | None = None, level: str | None = None, _: User = Depends(current_user),
            db: Session = Depends(get_db)):
    ds = db.get(Dataset, dataset_id) if dataset_id else db.query(Dataset).filter(Dataset.kind == "base").first()
    if not ds:
        return {"dataset": None, "rows": []}
    q = db.query(DataQuality, Location).outerjoin(Location, Location.code == DataQuality.location_code).filter(
        DataQuality.dataset_id == ds.id)
    if level:
        q = q.filter(Location.level == level)
    rows = [dict(location=dq.location_code, name=l.name if l else dq.location_code, level=l.level if l else "",
                 pct_complete=dq.pct_complete, rows_total=dq.rows_total, rows_rejected=dq.rows_rejected,
                 rows_corrected=dq.rows_corrected, start=dq.start, end=dq.end, status=dq.status, reasons=dq.reasons)
            for dq, l in q.all()]
    rows.sort(key=lambda r: (LEVEL_ORDER.index(r["level"]) if r["level"] in LEVEL_ORDER else 9, r["pct_complete"]))
    counts = {k: sum(r["status"] == k for r in rows) for k in ("valid", "needs_review", "rejected")}
    return clean(dict(dataset=dict(id=ds.id, name=ds.name, source=ds.source, kind=ds.kind, status=ds.status,
                                   rows_total=ds.rows_total, rows_rejected=ds.rows_rejected,
                                   rows_corrected=ds.rows_corrected, start=ds.start, end=ds.end,
                                   summary=ds.summary, created_at=ds.created_at, uploaded_by=ds.uploaded_by),
                      counts=counts, rows=rows))


# ---------------------------------------------------------------- existing live model (load/load15.py)
@router.get("/live")
def live(area: str = "tpcodl", _: User = Depends(current_user)):
    """The project's weather-driven 15-minute forecast for today (main.py load15)."""
    if area not in ("tpcodl", "cuttack"):
        raise HTTPException(422, "Area must be tpcodl or cuttack.")
    d = get_settings().project_root / "data" / "store" / "load15"
    pat = "forecast_15min_cuttack_*.csv" if area == "cuttack" else "forecast_15min_2*.csv"
    files = sorted(d.glob(pat))
    sel = d / ("selection_cuttack.json" if area == "cuttack" else "selection.json")
    info = json.loads(sel.read_text()) if sel.exists() else {}
    if not files:
        return {"available": False, "reason": "No live forecast yet. An admin can run 'load15' on the Operations page."}
    f = files[-1]
    fc = pd.read_csv(f, parse_dates=["time_ist"])
    daily = fc.groupby("date").agg(peak=("mw", "max"), low=("mw", "min"), mean=("mw", "mean"),
                                   energy_mu=("mw", lambda x: x.sum() * 0.25 / 1000))
    peak_at = fc.loc[fc.groupby("date")["mw"].idxmax(), ["date", "time_ist"]].set_index("date")["time_ist"]
    cv = info.get("cv", {}).get(info.get("set", ""), {})
    return clean(dict(
        available=True, area=area, label="TPCODL (all feeders)" if area == "tpcodl" else "Cuttack circle",
        location_code="TPCODL" if area == "tpcodl" else None, issued=f.stem.split("_")[-1], file=f.name,
        model=f"LightGBM on {len(info.get('features', []))} selected factors (load/load15.py)",
        cv=dict(method="leave-one-month-out", mape=cv.get("mape"), mae=cv.get("mae"), peak_mape=cv.get("peak_mape"),
                winter_mape=cv.get("winter_mape")),
        features=info.get("features", []),
        points=[dict(t=ts(r.time_ist), mw=num(r.mw), p10=num(r.p10), p90=num(r.p90), temp=num(r.temp),
                     feels=num(r.feels), rain=num(r.rain_mmh)) for r in fc.itertuples()],
        daily=[dict(date=k, peak=v.peak, low=v.low, mean=v["mean"], energy_mu=v.energy_mu, peak_at=ts(peak_at.get(k)))
               for k, v in daily.iterrows()],
        note="Weather-driven forecast for today from the project's own model (no recent load data is used, "
             "because feeder data ends on 30 Sep 2026). Hackathon data: keep private."))
