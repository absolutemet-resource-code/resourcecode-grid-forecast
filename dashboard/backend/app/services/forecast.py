"""Forecast models for every location: compare, pick the best, forecast the next 24 h and 7 days.

Models
  naive     seasonal naive: same 15-minute block one week earlier (the baseline)
  linear    ridge regression (numpy; scikit-learn's linear models are blocked on this PC)
  gbm       gradient boosting, tuned: XGBoost when it can be imported (Docker image), otherwise LightGBM
  ensemble  average of linear and gbm
  share     substations only: parent division forecast x the substation's usual share of it

Tuning (2026-12): rolling-origin folds May, Jun, Jul 2026 inside train+val, 8 locations, both horizons; the
Aug-Sep test months were not used. Kept: tuned gbm settings, festival/cooling/trend features, the ensemble.
Rejected: Huber loss, recency weights, a ratio-to-recent-level target, and a hybrid (ridge + boosting on its
errors: never chosen on validation in the full run, 12.8% / 13.8% validation MAPE vs 9.7% / 11.6% for gbm).

Outages: blocks below 30% of the location's centred 7-day median are supply interruptions (feeder trips,
load shedding), not demand. They are left out of training and of every score, and masked in the
past-load features. One such block (0.5 MW actual against 50 MW forecast) adds ~9,900% to MAPE.

Features: block of day, weekday, holidays and Odisha festivals (data/calendar + the project's 2025 list):
festival-night lighting days, the 3-day Raja rest, optional holidays; day-of-year (sine/cosine, which carries
the month); weather (TPCODL mean of Open-Meteo historical forecasts, the same as load/factors15.py) with
cooling/heating degree terms; past load: lags, rolling means, same-block mean and spread, trend.

No leakage: every load feature for horizon H is at least H old (24 h model: lags >= 96 blocks; 7-day
model: lags >= 672 blocks), so the same features exist at forecast time. Weather in the back-test is the
archived FORECAST, not the observation. Splits are by time:
  train  data start .. 2026-06-30   fit
  val    2026-07                    choose the model, calibrate the p10-p90 range
  test   2026-08 .. 2026-09         reported scores (model refit on train + val)
then the chosen model is refit on all data and forecasts from the last timestamp in the data.
"""
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from ..config import get_settings
from ..db import SessionLocal
from ..models import Location, ModelResult
from . import forecast_store, store
from .validate import RULES

SPLITS = {"train_end": "2026-06-30 23:45", "val": ("2026-07-01", "2026-07-31 23:45"),
          "test": ("2026-08-01", "2026-09-30 23:45")}
HORIZONS = forecast_store.HORIZONS
WEATHER = ["temp", "feels", "dew", "rh", "cloud", "solar", "wind", "rain_mmh", "cape", "temp_mean_3h",
           "temp_mean_24h", "temp_max_24h", "temp_min_24h", "temp_change_24h", "rain_24h", "solar_mean_3h",
           "cdd", "hdd", "temp_x_sun"]
CALENDAR = ["block", "hour", "dow", "weekend", "holiday", "holiday_eve", "holiday_after", "govt_sat",
            "doy_sin", "doy_cos", "sun_elev", "fest_night", "raja", "optional_hol"]
MODEL_LEVELS = ("tpcodl", "district", "division")
MODELS = forecast_store.MODELS
OUTAGE_FRACTION = 0.3          # below 30% of the centred 7-day median = supply interruption
WORKERS = 4                    # locations trained at the same time


def _project_imports():
    root = str(get_settings().project_root)
    if root not in sys.path:
        sys.path.insert(0, root)


# ---------------------------------------------------------------- engine
def gbm_engine():
    try:
        import xgboost as xgb
        return "XGBoost " + xgb.__version__, xgb
    except Exception:
        import lightgbm as lgb
        return "LightGBM " + lgb.__version__ + " (XGBoost blocked on this PC)", lgb


ENGINE_NAME, _GBM = gbm_engine()


# tuned on rolling folds inside train+val (see the module note); same total learning as 0.03 x 900 rounds
GBM_PARAMS = dict(objective="regression_l1", learning_rate=0.045, num_leaves=63, min_data_in_leaf=30,
                  feature_fraction=0.7, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, max_bin=127,
                  seed=1, verbose=-1, num_threads=4)
GBM_ROUNDS = 600


def fit_gbm(X, y, rounds=GBM_ROUNDS):
    if ENGINE_NAME.startswith("XGBoost"):
        m = _GBM.XGBRegressor(n_estimators=rounds, learning_rate=0.045, max_depth=7, subsample=0.8,
                              colsample_bytree=0.7, reg_lambda=1.0, min_child_weight=30, max_bin=128,
                              tree_method="hist", objective="reg:absoluteerror", n_jobs=4, random_state=1)
        m.fit(X, y)
        return m
    # native API: the sklearn wrapper needs scikit-learn, which this PC blocks
    return _GBM.train(GBM_PARAMS, _GBM.Dataset(X, y), num_boost_round=rounds)


class Ridge:
    """Ridge regression on standardised features, NaN -> training median."""
    def __init__(self, lam=1.0):
        self.lam = lam

    def _design(self, X):
        Z = X.copy()
        for c in ("hour", "dow"):
            n = 24 if c == "hour" else 7
            for k in range(1, n):
                Z[f"{c}_{k}"] = (X[c] == k).astype(float)
        Z = Z.drop(columns=["hour", "dow", "block"])
        return Z

    def fit(self, X, y):
        Z = self._design(X)
        self.cols = Z.columns
        self.med = Z.median()
        Z = Z.fillna(self.med)
        self.mu, self.sd = Z.mean(), Z.std().replace(0, 1)
        A = ((Z - self.mu) / self.sd).to_numpy()
        A = np.c_[np.ones(len(A)), A]
        reg = self.lam * np.eye(A.shape[1])
        reg[0, 0] = 0
        self.w = np.linalg.solve(A.T @ A + reg, A.T @ y.to_numpy())
        return self

    def predict(self, X):
        Z = self._design(X).reindex(columns=self.cols).fillna(self.med)
        A = np.c_[np.ones(len(Z)), ((Z - self.mu) / self.sd).to_numpy()]
        return A @ self.w


# ---------------------------------------------------------------- features
def weather_frame(t0, t1):
    """15-minute weather + calendar features from t0 to t1 (IST). Returns (frame, source note)."""
    _project_imports()
    from load import factors15 as fx
    s = get_settings()
    hist = pd.read_parquet(s.project_root / "data" / "store" / "load15" / "weather_hist_full.parquet")
    note = "Open-Meteo historical forecasts, TPCODL 7-point mean (load/factors15.py)"
    need_end = pd.Timestamp(t1)
    if hist.index.max() < need_end:
        fut = _future_weather(hist.index.max() + pd.Timedelta(hours=1), need_end)
        if fut is not None:
            hist = pd.concat([hist, fut[~fut.index.isin(hist.index)]]).sort_index()
        else:
            note += "; after the archive ends: weather of the same hour averaged over the last 14 days (no forecast available)"
    w = fx.to_15min(hist)
    idx = pd.date_range(pd.Timestamp(t0).floor("D") - pd.Timedelta(days=1), need_end, freq="15min")
    w = w.reindex(idx)
    if w["temp"].isna().any():                   # climatology fallback for blocks without weather
        last = w[w["temp"].notna()]
        last = last[last.index >= last.index.max() - pd.Timedelta(days=14)]
        clim = last.groupby(last.index.hour * 4 + last.index.minute // 15).mean()
        key = w.index.hour * 4 + w.index.minute // 15
        fill = clim.reindex(key).set_index(w.index)
        w = w.fillna(fill)
    X = fx.make_features(w)
    X["hour"] = X.index.hour
    X["temp_x_sun"] = X["temp"] * X["sun_elev"].clip(lower=0) / 60
    X = X.join(festival_flags(X.index))
    return X[[c for c in WEATHER + CALENDAR if c in X.columns]], note


def festival_flags(idx):
    """Festival effects from data/calendar (column likely_load_effect) plus the 2025 festivals in the data."""
    s = get_settings()
    cal = pd.read_csv(s.project_root / "data" / "calendar" / "odisha_holidays_2026_2027.csv", parse_dates=["date"])
    eff = cal["likely_load_effect"].fillna("").str.lower()
    night = set(cal.loc[eff.str.contains("lighting|night|evening"), "date"].dt.date)
    # Durga Puja (Navami, Dashami), Kumar Purnima and Diwali/Kali Puja 2025
    night |= {pd.Timestamp(x).date() for x in ("2025-10-01", "2025-10-02", "2025-10-07", "2025-10-20", "2025-10-21")}
    raja = set()
    for d in cal.loc[eff.str.contains("3-day rest"), "date"]:
        raja |= {(d + pd.Timedelta(days=k)).date() for k in (-1, 0, 1)}
    optional = set(cal.loc[cal["type"] == "optional", "date"].dt.date)
    d = pd.Index(idx.date)
    return pd.DataFrame({"fest_night": d.isin(night).astype(int), "raja": d.isin(raja).astype(int),
                         "optional_hol": d.isin(optional).astype(int)}, index=idx)


def _future_weather(start, end):
    """Archived forecasts for the window after the cached archive (7 points, a few free calls). Cached."""
    s = get_settings()
    f = s.var / "weather_future.parquet"
    if f.exists():
        h = pd.read_parquet(f)
        if h.index.min() <= start and h.index.max() >= end:
            return h
    try:
        _project_imports()
        from common.openmeteo import OpenMeteoClient
        from load import factors15 as fx
        js = OpenMeteoClient().get("historical_forecast", {
            "latitude": [p[0] for p in fx.POINTS], "longitude": [p[1] for p in fx.POINTS],
            "hourly": ",".join(fx.WX), "start_date": start.strftime("%Y-%m-%d"),
            "end_date": end.strftime("%Y-%m-%d"), "timezone": "Asia/Kolkata", "wind_speed_unit": "ms",
            "cell_selection": "nearest"})
        js = js if isinstance(js, list) else [js]
        h = pd.concat([pd.DataFrame(j["hourly"]) for j in js])
        h["time"] = pd.to_datetime(h["time"])
        h = h.groupby("time")[list(fx.WX)].mean().rename(columns=fx.WX)
        if h["temp"].notna().sum() == 0:
            return None
        h.to_parquet(f)
        return h
    except Exception as e:
        print(f"  future weather not available ({e}); using climatology")
        return None


def load_features(y: pd.Series, H: int) -> pd.DataFrame:
    """Past-load features that are at least H blocks old."""
    f = pd.DataFrame(index=y.index)
    f[f"lag_{H}"] = y.shift(H)
    f[f"lag_{H + 96}"] = y.shift(H + 96)
    f[f"lag_{max(H, 672)}w"] = y.shift(max(H, 672))
    f["roll_day_mean"] = y.shift(H).rolling(96, min_periods=48).mean()
    f["roll_week_mean"] = y.shift(H).rolling(672, min_periods=336).mean()
    k0 = max(1, H // 96)
    same = pd.concat([y.shift(96 * k) for k in range(k0, k0 + 7)], axis=1)
    f["same_block_mean_7"] = same.mean(axis=1)
    f["same_block_std_7"] = same.std(axis=1)
    f["lag_trend"] = f[f"lag_{H}"] - f[f"lag_{H + 96}"]
    f["lag_2w"] = y.shift(max(H, 672) + 672)
    f["roll_2d_mean"] = y.shift(H).rolling(192, min_periods=96).mean()
    f["level_ratio"] = f["same_block_mean_7"] / f["roll_week_mean"]
    return f


def outages(y: pd.Series) -> np.ndarray:
    """Supply interruptions: far below the location's usual level (centred 7-day median)."""
    med = y.rolling(96 * 7, min_periods=96, center=True).median()
    return (y < OUTAGE_FRACTION * med).to_numpy()


def naive(y: pd.Series) -> pd.Series:
    return y.shift(672)


def metrics(y, p):
    m = np.isfinite(y) & np.isfinite(p) & (y > 0)
    if m.sum() == 0:
        return dict(mae=None, rmse=None, mape=None, n=0)
    e = (p[m] - y[m])
    return dict(mae=float(np.mean(np.abs(e))), rmse=float(np.sqrt(np.mean(e ** 2))),
                mape=float(np.mean(np.abs(e) / y[m]) * 100), n=int(m.sum()))


def interval(y, p, hours, q=(0.1, 0.9)):
    """Multiplicative p10/p90 factors by hour of day from out-of-sample errors."""
    with np.errstate(divide="ignore", invalid="ignore"):
        r = pd.DataFrame({"r": np.asarray(y, float) / np.asarray(p, float), "h": np.asarray(hours)})
    r = r[np.isfinite(r["r"]) & (r["r"] > 0)]
    if len(r) < 48:                          # too few errors to learn from: a wide +-25% range
        return pd.DataFrame({q[0]: 0.75, q[1]: 1.25}, index=range(24))
    g = r.groupby("h")["r"].quantile(list(q)).unstack()
    g = g[g.index.map(lambda h: (r["h"] == h).sum() >= 12)]   # hours with too few samples use all hours
    allq = r["r"].quantile(list(q))
    return g.reindex(range(24)).fillna({q[0]: allq.iloc[0], q[1]: allq.iloc[1]})


def apply_interval(p, hours, f):
    lo = p * f.iloc[:, 0].reindex(hours).to_numpy()
    hi = p * f.iloc[:, 1].reindex(hours).to_numpy()
    return np.minimum(lo, p), np.maximum(hi, p)


# ---------------------------------------------------------------- per location
def run_location(code, W, H, origin):
    s = store.series(code, None, origin)
    y = s["mw"]
    out = outages(y)
    good = (~s["missing"]) & (s["share"] >= RULES["train_min_share"]) & ~out
    fut_idx = pd.date_range(origin + pd.Timedelta(minutes=15), periods=H, freq="15min")
    full_y = pd.concat([y, pd.Series(np.nan, index=fut_idx)])
    y_feat = full_y.mask(np.r_[out, np.zeros(H, bool)])          # outages never feed the load features
    X = W.reindex(full_y.index).join(load_features(y_feat, H))
    nv = naive(full_y)
    cols = list(X.columns)
    tr_end = pd.Timestamp(SPLITS["train_end"])
    v0, v1 = map(pd.Timestamp, SPLITS["val"])
    t0, t1 = map(pd.Timestamp, SPLITS["test"])
    idx = y.index
    good = good.to_numpy()
    has_lag = X.loc[idx, f"lag_{H}"].notna().to_numpy()
    in_tr = good & (idx <= tr_end) & has_lag
    in_va = good & (idx >= v0) & (idx <= v1)
    in_te = good & (idx >= t0) & (idx <= t1)
    if in_tr.sum() < 96 * 28 or in_va.sum() < 96 * 7 or in_te.sum() < 96 * 7:
        return None

    def fit_predict(mask, at):
        Xm, ym = X.loc[idx[mask], cols], y[mask]
        Xa = X.loc[at, cols]
        p = {"naive": nv.reindex(at).to_numpy()}
        p["linear"] = Ridge().fit(Xm, ym).predict(Xa)
        p["gbm"] = fit_gbm(Xm, ym).predict(Xa)
        p["ensemble"] = (p["linear"] + p["gbm"]) / 2
        return {k: np.clip(v, 0, None) if k != "naive" else v for k, v in p.items()}

    va_idx, te_idx = idx[in_va], idx[in_te]
    pv = fit_predict(in_tr, va_idx)
    yv = y[in_va].to_numpy()
    val = {m: metrics(yv, p) for m, p in pv.items()}
    best = min(val, key=lambda m: val[m]["mape"] if val[m]["mape"] is not None else 1e9)

    pt = fit_predict(in_tr | in_va, te_idx)
    yt = y[in_te].to_numpy()
    test = {m: metrics(yt, p) for m, p in pt.items()}
    f_iv = interval(yv, pv[best], va_idx.hour)
    lo, hi = apply_interval(pt[best], te_idx.hour, f_iv)
    cover = float(np.mean((yt >= lo) & (yt <= hi)) * 100)
    bt = pd.DataFrame({"time": te_idx, "y": yt, **{m: pt[m] for m in pt},
                       "best": pt[best], "p10": lo, "p90": hi, "est": s.loc[te_idx, "est"].to_numpy()})

    # final: refit the chosen model on all good data and forecast the next H blocks
    allm = good & has_lag
    pf = fit_predict(allm, fut_idx)
    f_all = interval(np.r_[yv, yt], np.r_[pv[best], pt[best]], np.r_[va_idx.hour, te_idx.hour])
    flo, fhi = apply_interval(pf[best], fut_idx.hour, f_all)
    fc = pd.DataFrame({"time": fut_idx, "yhat": pf[best], "p10": flo, "p90": fhi, **{m: pf[m] for m in pf},
                       "model": best})
    n_out = int(out[(idx >= v0)].sum())
    return dict(best=best, val=val, test=test, coverage=cover, backtest=bt, forecast=fc, outages=n_out,
                val_pred=pd.Series(pv[best], index=va_idx))


def run_substation(code, parent_res, parent_code, H, origin):
    """Substation = parent forecast x its usual share (same block, last 28 days); compared with naive."""
    s = store.series(code, None, origin)
    ps = store.series(parent_code, None, origin)
    y = s["mw"]
    out = outages(y)
    good = (~s["missing"]) & (s["share"] >= RULES["train_min_share"]) & ~out
    v0, v1 = map(pd.Timestamp, SPLITS["val"])
    t0, t1 = map(pd.Timestamp, SPLITS["test"])
    if good[(s.index >= t0) & (s.index <= t1)].sum() < 96 * 7:
        return None

    def share_profile(before):
        r = (y / ps["mw"])[(s.index < before) & (s.index >= before - pd.Timedelta(days=28)) & good]
        prof = r.groupby(r.index.hour * 4 + r.index.minute // 15).median()
        return prof.reindex(range(96)).fillna(r.median() if len(r) else np.nan)

    def blk(ix):
        return ix.hour * 4 + ix.minute // 15

    full_y = pd.concat([y, pd.Series(np.nan, index=parent_res["forecast"]["time"])])
    nv = naive(full_y)
    va = s.index[(s.index >= v0) & (s.index <= v1) & good]
    te = s.index[(s.index >= t0) & (s.index <= t1) & good]
    # the parent's own out-of-sample July forecast x profile: the same skill the share model has in use, so the
    # model choice and the p10-p90 range are honest (the parent's actual would flatter the share model)
    pv_share = parent_res["val_pred"].reindex(va).to_numpy() * share_profile(v0).reindex(blk(va)).to_numpy()
    yv = y.reindex(va).to_numpy()
    val = {"naive": metrics(yv, nv.reindex(va).to_numpy()), "share": metrics(yv, pv_share)}
    pbt = parent_res["backtest"].set_index("time")["best"]
    pt_share = pbt.reindex(te).to_numpy() * share_profile(t0).reindex(blk(te)).to_numpy()
    yt = y.reindex(te).to_numpy()
    pt = {"naive": nv.reindex(te).to_numpy(), "share": pt_share}
    test = {m: metrics(yt, p) for m, p in pt.items()}
    best = min(val, key=lambda m: val[m]["mape"] if val[m]["mape"] is not None else 1e9)
    if test[best]["mape"] is None:
        return None
    pv = {"naive": nv.reindex(va).to_numpy(), "share": pv_share}
    f_iv = interval(yv, pv[best], va.hour)
    lo, hi = apply_interval(pt[best], te.hour, f_iv)
    cover = float(np.nanmean((yt >= lo) & (yt <= hi)) * 100)
    bt = pd.DataFrame({"time": te, "y": yt, "naive": pt["naive"], "share": pt["share"], "best": pt[best],
                       "p10": lo, "p90": hi, "est": s.loc[te, "est"].to_numpy()})
    pf = parent_res["forecast"]
    fut = pd.DatetimeIndex(pf["time"])
    f_share = pf["yhat"].to_numpy() * share_profile(origin + pd.Timedelta(minutes=15)).reindex(blk(fut)).to_numpy()
    f_naive = nv.reindex(fut).to_numpy()
    yhat = f_share if best == "share" else f_naive
    flo, fhi = apply_interval(yhat, fut.hour, f_iv)
    fc = pd.DataFrame({"time": fut, "yhat": yhat, "p10": flo, "p90": fhi, "naive": f_naive, "share": f_share,
                       "model": best})
    return dict(best=best, val=val, test=test, coverage=cover, backtest=bt, forecast=fc,
                outages=int(out[s.index >= v0].sum()))


# ---------------------------------------------------------------- main
def run(progress=print):
    s = get_settings()
    t_start = time.time()
    _, origin = store.data_range()
    if origin is None:
        raise SystemExit("No data: run `python -m app.cli ingest` first.")
    with SessionLocal() as db:
        locs = db.query(Location).all()
    by_level = {lv: [l for l in locs if l.level == lv and store.usable(l.code)] for lv in
                ("tpcodl", "district", "division", "substation")}
    skipped = [l.code for l in locs if not store.usable(l.code)]
    W, wnote = weather_frame(store.series("TPCODL").index.min(), origin + pd.Timedelta(days=8))
    progress(f"Engine: {ENGINE_NAME}. Origin (last data): {origin}. Weather: {wnote}")
    results, fcs, bts = [], {h: [] for h in HORIZONS}, {h: [] for h in HORIZONS}
    for h, H in HORIZONS.items():
        res = {}
        todo = [l.code for lv in MODEL_LEVELS for l in by_level[lv]]
        with ThreadPoolExecutor(WORKERS) as ex:              # LightGBM / numpy release the GIL
            for code, r in zip(todo, ex.map(lambda c: run_location(c, W, H, origin), todo)):
                if r is None:
                    progress(f"  [{h}] {code}: not enough clean data, skipped")
                    continue
                res[code] = r
                progress(f"  [{h}] {code}: best {r['best']} (val MAPE {r['val'][r['best']]['mape']:.1f}%), "
                         f"test MAPE {r['test'][r['best']]['mape']:.1f}% vs naive {r['test']['naive']['mape']:.1f}%"
                         f"; {r['outages']} outage blocks left out")
        n_sub = 0
        for l in by_level["substation"]:
            if l.parent in res:
                r = run_substation(l.code, res[l.parent], l.parent, H, origin)
                if r is not None:
                    res[l.code] = r
                    n_sub += 1
        progress(f"  [{h}] substations forecast: {n_sub}")
        for code, r in res.items():
            fcs[h].append(r["forecast"].assign(code=code))
            bts[h].append(r["backtest"].assign(code=code))
            base_mape = r["test"]["naive"]["mape"]
            for m, sc in r["test"].items():
                results.append(dict(horizon=h, location_code=code, model=m, mae=sc["mae"], rmse=sc["rmse"],
                                    mape=sc["mape"], n_test=sc["n"], is_best=(m == r["best"]),
                                    coverage_p10_p90=r["coverage"] if m == r["best"] else None,
                                    beats_baseline=(m != "naive" and sc["mape"] is not None and base_mape is not None
                                                    and sc["mape"] < base_mape),
                                    note=(f"validation MAPE {r['val'][m]['mape']:.2f}%" if r["val"][m]["mape"] is not None else "")
                                    + (f"; {r['outages']} outage blocks left out" if r.get("outages") else "")))
    for h in HORIZONS:
        if fcs[h]:
            pd.concat(fcs[h]).to_parquet(s.forecast_dir / f"forecast_{h}.parquet", index=False)
            pd.concat(bts[h]).to_parquet(s.forecast_dir / f"backtest_{h}.parquet", index=False)
    with SessionLocal() as db:
        db.query(ModelResult).delete()
        for r in results:
            db.add(ModelResult(**r))
        db.commit()
    meta = dict(engine=ENGINE_NAME, run_at=pd.Timestamp.now(tz="Asia/Kolkata").strftime("%Y-%m-%d %H:%M IST"),
                origin=str(origin), splits=SPLITS, weather=wnote, skipped_rejected=skipped,
                features=dict(calendar=CALENDAR, weather=WEATHER,
                              load="lags, rolling means, same-block mean/spread and trend, at least one horizon old"),
                models={"naive": "same block one week earlier", "linear": "ridge regression",
                        "gbm": ENGINE_NAME.split(" (")[0] + " (tuned)", "ensemble": "average of linear and gradient boosting",
                        "share": "parent division forecast x usual share"},
                gbm_params={k: v for k, v in GBM_PARAMS.items() if k not in ("verbose", "num_threads", "seed")}
                | {"rounds": GBM_ROUNDS},
                outages=f"blocks below {OUTAGE_FRACTION:.0%} of the centred 7-day median are left out of training and scores",
                seconds=round(time.time() - t_start))
    (s.forecast_dir / "meta.json").write_text(json.dumps(meta, indent=1))
    forecast_store.clear_cache()
    progress(f"Forecasts written ({meta['seconds']} s).")
