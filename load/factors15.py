"""Factor and correlation analysis for the 15-minute TPCODL load, and the choice of forecast factors.

Every candidate factor is tested against the 15-minute load (MW), then the forecast model is
built from the factors that really carry information:

  Factor families
    weather      12 Open-Meteo variables (temperature, humidity, dew point, feels-like, wet bulb, vapour
                 pressure deficit, rain, cloud, solar radiation, wind, pressure, CAPE), 7 points over the
                 TPCODL circles, averaged
    derived      smoothed / lagged / threshold weather (24 h mean, 24 h max/min, cooling and heating
                 degrees, 24 h rain, temperature change, best temperature lag)
    calendar     block of day, weekday, holidays (+ eve / day after), govt Saturdays, season, sun angle
    load history load 1 day and 7 days earlier (same block)          -> NOT usable for future weeks
    electrical   voltage, current, power factor, reactive share, THD, meter temperature, export (rooftop
                 solar), modem signal: measured at the same moment as the load -> consequences, not drivers

  Tests
    1. Pearson and Spearman correlation with load
    2. Partial correlation: load and factor both with their usual month x day-type x block profile
       removed, so the daily cycle does not create false correlations
    3. Partial correlation by season (winter Nov-Feb, summer Mar-Jun, monsoon Jul-Oct)
    4. Mutual information (catches non-linear links)
    5. Temperature lag scan 0-24 h (how long buildings take to react)
    6. Collinearity between factors (Spearman |rho| >= 0.95 groups, VIF)
    7. LightGBM + SHAP contribution (MW) per factor
    8. Selection: one factor per collinear group, drop factors under 0.5% of total SHAP, then
       leave-one-month-out cross-validation of calendar-only / +temperature / all / selected sets.

Outputs: data/store/load15/dataset.parquet, selection.json, oof.parquet;
         reports/load/load15_factors.md and reports/load/load15_*.png
Hackathon data: keep outputs on this PC.
Usage: python -m load.factors15
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import lightgbm as lgb
import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap

from common.config import ROOT, load_config
from common.openmeteo import OpenMeteoClient

S1 = ROOT / "data" / "statement_1"
OUT = ROOT / "data" / "store" / "load15"
REP = ROOT / "reports" / "load"
POINTS = [(20.0, 85.5), (20.0, 86.0), (20.5, 85.5), (20.5, 86.0), (20.5, 86.5), (21.0, 85.5), (21.0, 86.0)]
# Areas: whole TPCODL, or one circle (feeder_master "circle") with the grid points over it.
AREAS = {
    "tpcodl":  {"circle": None, "label": "TPCODL", "points": POINTS},
    "cuttack": {"circle": "CUTTACK", "label": "Cuttack circle", "points": [(20.5, 86.0), (20.5, 85.5)]},
}
AREA, CIRCLE, LABEL, SUF = "tpcodl", None, "TPCODL", ""


def set_area(name):
    """Point every file name, weather point and feeder filter at one area."""
    global AREA, CIRCLE, LABEL, SUF, POINTS
    a = AREAS[name]
    AREA, CIRCLE, LABEL, POINTS = name, a["circle"], a["label"], a["points"]
    SUF = "" if name == "tpcodl" else f"_{name}"


def circle_meters():
    m = pd.read_parquet(S1 / "reference" / "feeder_master.parquet")
    return None if CIRCLE is None else set(m.loc[m["circle"] == CIRCLE, "METER_CODE"])
WX = {"temperature_2m": "temp", "relative_humidity_2m": "rh", "dew_point_2m": "dew",
      "apparent_temperature": "feels", "wet_bulb_temperature_2m": "wetbulb", "vapour_pressure_deficit": "vpd",
      "precipitation": "rain_mmh", "cloud_cover": "cloud", "shortwave_radiation": "solar",
      "wind_speed_10m": "wind", "pressure_msl": "pressure", "cape": "cape"}
CALENDAR = ["block", "dow", "weekend", "holiday", "holiday_eve", "holiday_after", "govt_sat",
            "doy_sin", "doy_cos", "sun_elev"]
LAGS = ["load_lag_1d", "load_lag_7d"]
ELECTRICAL = ["voltage", "current", "power_factor", "reactive_share", "thd_v", "thd_i", "meter_temp",
              "export_mw", "signal"]
MIN_SHARE = 0.85
HOLIDAYS_2025 = ["2025-10-01", "2025-10-02", "2025-10-07", "2025-10-20", "2025-10-21", "2025-11-05",
                 "2025-12-25"]
PARAMS = dict(objective="regression_l1", learning_rate=0.05, num_leaves=63, min_data_in_leaf=50,
              feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, verbose=-1, seed=1)
ROUNDS = 700
# chart colours (dataviz default palette, light surface)
BLUE, ORANGE, AQUA, GREY, TEXT, TEXT2, GRID = "#257de0", "#f47230", "#00b894", "#b4b4b4", "#191919", "#666666", "#e6e6e6"
DIVERGING = LinearSegmentedColormap.from_list("bgr", ["#1757ac", "#84b9f3", "#efefef", "#f39a9a", "#c42b2c"])


# ---------------------------------------------------------------- data
def target():
    f = OUT / f"total_15min{SUF}.parquet"
    if not f.exists():
        from load.load15 import build_total
        build_total(CIRCLE, SUF)
    t = pd.read_parquet(f)
    return t[t.index <= "2026-09-30 23:45"]


def weather_history(start, end):
    f = OUT / f"weather_hist_full{SUF}.parquet"
    if f.exists():
        h = pd.read_parquet(f)
        if h.index.min() <= pd.Timestamp(start) and h.index.max() >= pd.Timestamp(end):
            return h
    js = OpenMeteoClient().get("historical_forecast", {
        "latitude": [p[0] for p in POINTS], "longitude": [p[1] for p in POINTS], "hourly": ",".join(WX),
        "start_date": start, "end_date": end, "timezone": "Asia/Kolkata", "wind_speed_unit": "ms",
        "cell_selection": "nearest"})
    js = js if isinstance(js, list) else [js]
    h = pd.concat([pd.DataFrame(j["hourly"]) for j in js])
    h["time"] = pd.to_datetime(h["time"])
    h = h.groupby("time")[list(WX)].mean().rename(columns=WX)
    h.to_parquet(f)
    print(f"Training weather: {len(js)} points x {len(WX)} variables, {h.index.min()} .. {h.index.max()} (hourly)")
    return h


def to_15min(h):
    idx = pd.date_range(h.index.min(), h.index.max() + pd.Timedelta(minutes=45), freq="15min")
    return h.reindex(idx).interpolate("time", limit_direction="both")


def electrical():
    """Feeder electrical readings summed / averaged per 15-minute block (scaled by multiplying factor)."""
    f = OUT / f"electrical_15min{SUF}.parquet"
    if f.exists():
        return pd.read_parquet(f)
    mf = pd.read_parquet(S1 / "reference" / "feeder_master.parquet").set_index("METER_CODE")["multiplying_factor"]
    cols = ["METER_CODE", "INTERVAL_END_TIME", "Int-kWh-I", "Int-kWh-E", "Int-kVAh-I", "Int-kVArh-Q1",
            "Int-kVArh-Q4", "VR", "VY", "VB", "IR", "IY", "IB", "THD-VR", "THD-VY", "THD-VB", "THD-IR",
            "THD-IY", "THD-IB", "TermTemp", "CSQ"]
    parts, meters = [], circle_meters()
    files = sorted((S1 / "train" / "feeder_load_survey").glob("*.parquet")) + \
        sorted((S1 / "val" / "feeder_load_survey").glob("*.parquet"))
    for fp in files:
        d = pd.read_parquet(fp, columns=cols).drop_duplicates(["METER_CODE", "INTERVAL_END_TIME"])
        if meters is not None:
            d = d[d["METER_CODE"].isin(meters)]
        m = d["METER_CODE"].map(mf)
        g = pd.DataFrame({
            "time": d["INTERVAL_END_TIME"] - pd.Timedelta(minutes=15),
            "kwh": d["Int-kWh-I"] * m, "kvah": d["Int-kVAh-I"] * m,
            "kvarh": (d["Int-kVArh-Q1"] + d["Int-kVArh-Q4"]) * m, "exp": d["Int-kWh-E"] * m,
            "v": d[["VR", "VY", "VB"]].mean(axis=1), "i": d[["IR", "IY", "IB"]].mean(axis=1),
            "thdv": d[["THD-VR", "THD-VY", "THD-VB"]].mean(axis=1),
            "thdi": d[["THD-IR", "THD-IY", "THD-IB"]].mean(axis=1), "tt": d["TermTemp"], "csq": d["CSQ"]})
        a = g.groupby("time").agg(kwh=("kwh", "sum"), kvah=("kvah", "sum"), kvarh=("kvarh", "sum"),
                                  exp=("exp", "sum"), voltage=("v", "median"), current=("i", "mean"),
                                  thd_v=("thdv", "median"), thd_i=("thdi", "median"),
                                  meter_temp=("tt", "median"), signal=("csq", "mean"))
        parts.append(a)
        print(f"  electrical {fp.stem}: {len(a):,} blocks")
    e = pd.concat(parts)
    e = e.groupby(level=0).sum(min_count=1) if e.index.duplicated().any() else e
    e["power_factor"] = e["kwh"] / e["kvah"]
    e["reactive_share"] = e["kvarh"] / e["kvah"]
    e["export_mw"] = e["exp"] * 4 / 1000
    e = e[ELECTRICAL]
    e.to_parquet(f)
    return e


# ---------------------------------------------------------------- features (used for history AND forecast)
def holidays():
    cal = pd.read_csv(ROOT / "data" / "calendar" / "odisha_holidays_2026_2027.csv", parse_dates=["date"])
    pub = set(cal.loc[cal["type"] == "public", "date"].dt.date) | {pd.Timestamp(x).date() for x in HOLIDAYS_2025}
    sat = set(cal.loc[cal["type"] == "govt_saturday", "date"].dt.date)
    return pub, sat


def sun_elevation(t, lat=20.4, lon=85.8):
    utc = t - pd.Timedelta(hours=5, minutes=30)
    doy, hr = utc.day_of_year.values, utc.hour.values + utc.minute.values / 60
    g = 2 * np.pi / 365 * (doy - 1 + (hr - 12) / 24)
    decl = 0.006918 - 0.399912 * np.cos(g) + 0.070257 * np.sin(g) - 0.006758 * np.cos(2 * g) \
        + 0.000907 * np.sin(2 * g) - 0.002697 * np.cos(3 * g) + 0.00148 * np.sin(3 * g)
    eqt = 229.18 * (0.000075 + 0.001868 * np.cos(g) - 0.032077 * np.sin(g) - 0.014615 * np.cos(2 * g)
                    - 0.040849 * np.sin(2 * g))
    ha = np.deg2rad((hr * 60 + eqt + 4 * lon) / 4 - 180)
    la = np.deg2rad(lat)
    return np.rad2deg(np.arcsin(np.sin(la) * np.sin(decl) + np.cos(la) * np.cos(decl) * np.cos(ha)))


def make_features(w, temp_lag_h=0):
    """w: 15-minute weather (short names) indexed by IST block start -> weather + derived + calendar."""
    X = w.copy()
    t = X.index
    pub, sat = holidays()
    d = pd.Index(t.date)
    X["block"] = t.hour * 4 + t.minute // 15
    X["dow"] = t.day_of_week
    X["weekend"] = (X["dow"] == 6).astype(int)
    X["holiday"] = d.isin(pub).astype(int)
    X["holiday_eve"] = pd.Index((t + pd.Timedelta(days=1)).date).isin(pub).astype(int)
    X["holiday_after"] = pd.Index((t - pd.Timedelta(days=1)).date).isin(pub).astype(int)
    X["govt_sat"] = d.isin(sat).astype(int)
    X["doy_sin"] = np.sin(2 * np.pi * t.day_of_year / 365.25)
    X["doy_cos"] = np.cos(2 * np.pi * t.day_of_year / 365.25)
    X["sun_elev"] = sun_elevation(t)
    X["temp_mean_3h"] = X["temp"].rolling(12, min_periods=1).mean()
    X["temp_mean_24h"] = X["temp"].rolling(96, min_periods=1).mean()
    X["temp_max_24h"] = X["temp"].rolling(96, min_periods=1).max()
    X["temp_min_24h"] = X["temp"].rolling(96, min_periods=1).min()
    X["temp_change_24h"] = X["temp"] - X["temp"].shift(96)
    X["cdd"] = (X["feels"] - 24).clip(lower=0)
    X["hdd"] = (18 - X["temp"]).clip(lower=0)
    X["rain_24h"] = X["rain_mmh"].rolling(96, min_periods=1).mean()
    X["solar_mean_3h"] = X["solar"].rolling(12, min_periods=1).mean()
    if temp_lag_h:
        X["temp_lag_best"] = X["temp"].shift(temp_lag_h * 4)
    return X


def profile_residual(df, cols):
    """Remove the usual month x day-type x block profile (the daily cycle) from each column."""
    key = [df.index.month, (df.index.day_of_week == 6) | (df["holiday"] == 1), df["block"]]
    return df[cols] - df.groupby(key)[cols].transform("mean")


# ---------------------------------------------------------------- analysis helpers
def vif(df):
    Z = ((df - df.mean()) / df.std()).dropna().values
    out = {}
    for j, c in enumerate(df.columns):
        others = np.delete(Z, j, axis=1)
        A = np.column_stack([others, np.ones(len(Z))])
        coef, *_ = np.linalg.lstsq(A, Z[:, j], rcond=None)
        r2 = 1 - np.var(Z[:, j] - A @ coef) / np.var(Z[:, j])
        out[c] = 1 / max(1e-6, 1 - r2)
    return pd.Series(out)


def mutual_info(x, y, bins=20):
    """Mutual information (nats) from quantile bins; numpy only (scikit-learn's DLLs are blocked here)."""
    ok = x.notna() & y.notna()
    if ok.sum() < 100 or x[ok].nunique() < 2:
        return np.nan
    bx = pd.qcut(x[ok].rank(method="first"), min(bins, x[ok].nunique()), labels=False)
    by = pd.qcut(y[ok].rank(method="first"), bins, labels=False)
    pxy = pd.crosstab(bx, by).values / ok.sum()
    px, py = pxy.sum(1, keepdims=True), pxy.sum(0, keepdims=True)
    nz = pxy > 0
    return float((pxy[nz] * np.log(pxy[nz] / (px @ py)[nz])).sum())


def collinear_groups(df, thr=0.95):
    rho = df.corr(method="spearman").abs()
    groups, seen = [], set()
    for c in rho.columns:
        if c in seen:
            continue
        g = [x for x in rho.columns if x not in seen and rho.loc[c, x] >= thr]
        seen |= set(g)
        groups.append(g)
    return groups


def train(X, y, rounds=ROUNDS):
    return lgb.train(PARAMS, lgb.Dataset(X, y), num_boost_round=rounds)


def lomo_cv(data, cols, months):
    """Leave-one-month-out: every month is forecast by a model that never saw it."""
    pred = pd.Series(np.nan, index=data.index)
    for m in months:
        te = data.index.to_period("M") == m
        pred[te] = train(data.loc[~te, cols], data.loc[~te, "y"]).predict(data.loc[te, cols])
    return pred


def mape(a, f):
    ok = ~np.isnan(f)
    return float(np.mean(np.abs(f[ok] - a[ok]) / a[ok]) * 100)


def style(ax, title, xlabel, ylabel):
    ax.set_title(title, loc="left", fontsize=11, color=TEXT, pad=10)
    ax.set_xlabel(xlabel, color=TEXT2)
    ax.set_ylabel(ylabel, color=TEXT2)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GREY)
    ax.tick_params(colors=TEXT2)
    ax.grid(color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


# ---------------------------------------------------------------- main
def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--area", choices=list(AREAS), default=AREA)
    set_area(ap.parse_args(argv).area)
    load_config()
    OUT.mkdir(parents=True, exist_ok=True)
    REP.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.size": 9, "font.family": "DejaVu Sans"})

    tot = target()
    y_full = tot["mw"].where(tot["share"] >= MIN_SHARE)
    y_full = y_full.reindex(pd.date_range(y_full.index.min(), y_full.index.max(), freq="15min"))
    wx = to_15min(weather_history((y_full.index.min() - pd.Timedelta(days=3)).strftime("%Y-%m-%d"),
                                  y_full.index.max().strftime("%Y-%m-%d")))
    ele = electrical()

    # 5. temperature lag scan (needs the profile-free load first)
    base = make_features(wx).join(y_full.rename("y"), how="inner")
    lag_r = {}
    for h in range(0, 25):
        tmp = base[["y", "holiday", "block"]].copy()
        tmp["t"] = base["temp"].shift(h * 4)
        tmp = tmp.dropna()
        r = profile_residual(tmp, ["y", "t"])
        lag_r[h] = r["y"].corr(r["t"])
    lag_r = pd.Series(lag_r)
    best_lag = int(lag_r.idxmax())

    X = make_features(wx, best_lag)
    X["load_lag_1d"] = y_full.shift(96)
    X["load_lag_7d"] = y_full.shift(672)
    data = X.join(y_full.rename("y"), how="inner").join(ele, how="left").dropna(subset=["y"])
    data.to_parquet(OUT / f"dataset{SUF}.parquet")
    weather_cols = list(WX.values())
    derived = ["temp_mean_3h", "temp_mean_24h", "temp_max_24h", "temp_min_24h", "temp_change_24h", "cdd", "hdd",
               "rain_24h", "solar_mean_3h"] + (["temp_lag_best"] if best_lag else [])
    family = {**{c: "weather" for c in weather_cols}, **{c: "derived" for c in derived},
              **{c: "calendar" for c in CALENDAR}, **{c: "load history" for c in LAGS},
              **{c: "electrical" for c in ELECTRICAL}}
    allf = list(family)
    print(f"Dataset: {len(data):,} blocks x {len(allf)} candidate factors; best temperature lag {best_lag} h")

    # 1-4. correlations
    stats = pd.DataFrame(index=allf)
    stats["family"] = pd.Series(family)
    stats["pearson"] = data[allf].corrwith(data["y"])
    stats["spearman"] = data[allf].corrwith(data["y"], method="spearman")
    non_cal = [c for c in allf if family[c] != "calendar"]
    res = profile_residual(data, ["y"] + non_cal)
    stats["partial"] = res[non_cal].corrwith(res["y"])
    seasons = {"winter": [11, 12, 1, 2], "summer": [3, 4, 5, 6], "monsoon": [7, 8, 9, 10]}
    for s, months in seasons.items():
        rs = res[res.index.month.isin(months)]
        stats[f"partial_{s}"] = rs[non_cal].corrwith(rs["y"])
    stats["mutual_info"] = pd.Series({c: mutual_info(data[c], data["y"]) for c in allf})

    # 6. collinearity among forecastable weather/derived factors
    forecastable = weather_cols + derived + CALENDAR
    wd = weather_cols + derived
    groups = collinear_groups(data[wd])
    vifs = vif(data[wd].dropna())
    stats.loc[wd, "vif"] = vifs

    # 7. LightGBM + SHAP on all forecastable factors
    m_all = train(data[forecastable], data["y"])
    contrib = m_all.predict(data[forecastable], pred_contrib=True)[:, :-1]
    shap = pd.Series(np.abs(contrib).mean(axis=0), index=forecastable)
    stats.loc[forecastable, "shap_mw"] = shap
    # (also with lags, to show what recent data would add)
    with_lags = forecastable + LAGS
    m_lag = train(data[with_lags], data["y"])
    shap_l = pd.Series(np.abs(m_lag.predict(data[with_lags], pred_contrib=True)[:, :-1]).mean(axis=0), index=with_lags)
    stats.loc[LAGS, "shap_mw"] = shap_l[LAGS]

    # 8. selection
    keep, reason = [], {}
    for g in groups:
        best = max(g, key=lambda c: shap[c])
        for c in g:
            if c != best:
                reason[c] = f"dropped: same information as {best} (|rho| >= 0.95)"
        keep.append(best)
    keep += CALENDAR
    total = shap[keep].sum()
    for c in list(keep):
        if shap[c] / total < 0.005 and c != "block":
            keep.remove(c)
            reason[c] = f"dropped: tiny contribution ({shap[c]:.1f} MW, < 0.5%)"
    for c in keep:
        reason[c] = "KEPT"
    for c in LAGS:
        reason[c] = "not usable: load after 30 Sep 2026 is unknown"
    for c in ELECTRICAL:
        reason[c] = "not usable: measured with the load (a result, not a driver)"
    stats["decision"] = pd.Series(reason)

    months = sorted(set(data.index.to_period("M")))
    sets = {"calendar only": CALENDAR, "calendar + temperature": CALENDAR + ["temp", "temp_mean_24h"],
            "all forecastable factors": forecastable, "selected factors": keep}
    cv, oof = {}, {}
    for name, cols in sets.items():
        p = lomo_cv(data, cols, months)
        oof[name] = p
        a, f = data["y"].values, p.values
        dmax = pd.DataFrame({"a": data["y"], "f": p}).resample("D").max().dropna()
        win = data.index.month.isin(seasons["winter"])
        cv[name] = {"mape": mape(a, f), "mae": float(np.nanmean(np.abs(f - a))),
                    "peak_mape": mape(dmax["a"].values, dmax["f"].values), "winter_mape": mape(a[win], f[win])}
        print(f"  CV {name:26s} MAPE {cv[name]['mape']:.2f}%  winter {cv[name]['winter_mape']:.2f}%")
    p = lomo_cv(data, with_lags, months)
    cv["selected + load lags (reference)"] = {"mape": mape(data["y"].values, p.values),
                                             "mae": float(np.nanmean(np.abs(p.values - data["y"].values))),
                                             "peak_mape": np.nan, "winter_mape": np.nan}
    best_set = min(sets, key=lambda k: cv[k]["mape"])
    if cv["selected factors"]["mape"] <= cv[best_set]["mape"] + 0.1:
        best_set = "selected factors"                         # simpler model when it is as good
    final = sets[best_set]
    pd.DataFrame({"y": data["y"], "pred": oof[best_set]}).to_parquet(OUT / f"oof{SUF}.parquet")
    (OUT / f"selection{SUF}.json").write_text(json.dumps(
        {"features": final, "set": best_set, "temp_lag_h": best_lag, "cv": cv,
         "weather_vars": [k for k, v in WX.items() if v in set(final) | {"temp", "feels", "rain_mmh", "solar"}]},
        indent=1), encoding="utf-8")

    charts(stats, shap, keep, lag_r, best_lag, data, forecastable)
    report(stats, groups, vifs, cv, best_set, final, best_lag, lag_r, data)
    print(f"Chosen: {best_set} ({len(final)} factors) -> {REP / f'load15{SUF}_factors.md'}")
    return final


def charts(stats, shap, keep, lag_r, best_lag, data, forecastable):
    # factor importance
    s = shap.sort_values()
    fig, ax = plt.subplots(figsize=(7, 0.22 * len(s) + 1))
    ax.barh(s.index, s.values, color=[BLUE if c in keep else GREY for c in s.index], height=0.7)
    style(ax, f"What drives 15-min {LABEL} load: mean contribution per factor (SHAP)", "MW", "")
    ax.grid(axis="y", visible=False)
    from matplotlib.patches import Patch
    ax.legend(handles=[Patch(color=BLUE, label="kept in forecast"), Patch(color=GREY, label="dropped")],
              frameon=False, loc="lower right")
    fig.tight_layout()
    fig.savefig(REP / f"load15{SUF}_importance.png", dpi=150)
    plt.close(fig)

    # partial correlation heatmap by season
    rows = stats[stats["family"].isin(["weather", "derived", "load history", "electrical"])]
    cols = ["partial", "partial_winter", "partial_summer", "partial_monsoon"]
    M = rows[cols].astype(float)
    fig, ax = plt.subplots(figsize=(7.2, 0.28 * len(M) + 1.2))
    im = ax.imshow(M.values, cmap=DIVERGING, vmin=-1, vmax=1, aspect="auto")
    ax.set_xticks(range(4), ["all year", "winter", "summer", "monsoon"])
    ax.set_yticks(range(len(M)), [f"{i}  ({rows.loc[i, 'family']})" for i in M.index])
    for (i, j), v in np.ndenumerate(M.values):
        if not np.isnan(v):
            ax.text(j, i, f"{v:+.2f}", ha="center", va="center", fontsize=7,
                    color="white" if abs(v) > 0.6 else TEXT)
    ax.set_title("Partial correlation with load (daily cycle removed)", loc="left", fontsize=11, color=TEXT, pad=10)
    ax.tick_params(colors=TEXT2, length=0)
    for sp in ax.spines.values():
        sp.set_visible(False)
    fig.colorbar(im, ax=ax, shrink=0.6).outline.set_visible(False)
    fig.tight_layout()
    fig.savefig(REP / f"load15{SUF}_correlation.png", dpi=150)
    plt.close(fig)

    # load vs temperature at three times of day
    fig, ax = plt.subplots(figsize=(7, 4))
    for blk, lab, col in [(12, "03:00", BLUE), (56, "14:00", ORANGE), (76, "19:00", AQUA)]:
        d = data[(data["block"] == blk) & (data["weekend"] == 0) & (data["holiday"] == 0)]
        b = d.groupby(d["temp"].round(0))["y"].agg(["mean", "size"])
        b = b[b["size"] >= 5]
        ax.plot(b.index, b["mean"], color=col, linewidth=2, marker="o", markersize=4)
        ax.annotate(lab, (b.index[-1], b["mean"].iloc[-1]), xytext=(6, 0), textcoords="offset points",
                    color=TEXT, va="center")
    style(ax, "Load climbs steeply above ~20 °C at every time of day (working days)", "temperature (°C)", "load (MW)")
    fig.tight_layout()
    fig.savefig(REP / f"load15{SUF}_load_vs_temp.png", dpi=150)
    plt.close(fig)

    # temperature lag scan
    fig, ax = plt.subplots(figsize=(7, 3.2))
    ax.plot(lag_r.index, lag_r.values, color=BLUE, linewidth=2, marker="o", markersize=4)
    ax.annotate(f"best: {best_lag} h", (best_lag, lag_r[best_lag]), xytext=(8, -14), textcoords="offset points",
                color=TEXT)
    style(ax, "How long load takes to react to temperature", "temperature lag (hours)", "partial correlation")
    fig.tight_layout()
    fig.savefig(REP / f"load15{SUF}_temp_lag.png", dpi=150)
    plt.close(fig)


def report(stats, groups, vifs, cv, best_set, final, best_lag, lag_r, data):
    f2 = lambda v: "" if pd.isna(v) else f"{v:+.2f}"
    st = stats.copy()
    st["rank"] = st["shap_mw"].rank(ascending=False)
    st = st.sort_values(["shap_mw"], ascending=False)
    L = [f"# 15-minute {LABEL} load: factor and correlation analysis", "",
         f"Data: {len(data):,} fifteen-minute blocks, {data.index.min():%d %b %Y} - {data.index.max():%d %b %Y} "
         f"(blocks where at least {MIN_SHARE:.0%} of feeder load reported). Load = sum of feeder kWh x multiplying "
         f"factor. Weather = Open-Meteo historical forecasts at {len(POINTS)} grid points over the area: {POINTS}.", "",
         "## Result", "",
         f"The forecast uses **{best_set}**: {len(final)} factors.", "",
         "Kept: " + ", ".join(f"`{c}`" for c in final), "",
         "| Factor set | CV MAPE (15-min) | CV MAE (MW) | Daily peak MAPE | Winter MAPE |", "|---|---|---|---|---|"]
    for k, v in cv.items():
        pk = "-" if pd.isna(v["peak_mape"]) else f"{v['peak_mape']:.2f}%"
        wi = "-" if pd.isna(v["winter_mape"]) else f"{v['winter_mape']:.2f}%"
        L.append(f"| {k} | {v['mape']:.2f}% | {v['mae']:.0f} | {pk} | {wi} |")
    L += ["", "CV = leave-one-month-out: each month is forecast by a model trained on the other months. "
          "The load-lag line is a reference only: lags need load data newer than 30 Sep 2026.", "",
          "## All factors", "",
          "r = correlation with load. Partial r = correlation after removing the usual month x day-type x block "
          "profile from both, so it shows the factor's own effect beyond the daily cycle. SHAP = average MW the "
          "factor moves the forecast.", "",
          "| Factor | Family | Pearson r | Spearman r | Partial r | Winter | Summer | Monsoon | Mutual info | VIF | SHAP MW | Decision |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for c, r in st.iterrows():
        L.append(f"| `{c}` | {r['family']} | {f2(r['pearson'])} | {f2(r['spearman'])} | {f2(r['partial'])} | "
                 f"{f2(r['partial_winter'])} | {f2(r['partial_summer'])} | {f2(r['partial_monsoon'])} | "
                 f"{'' if pd.isna(r['mutual_info']) else f'{r.mutual_info:.2f}'} | "
                 f"{'' if pd.isna(r['vif']) else f'{r.vif:.0f}'} | "
                 f"{'' if pd.isna(r['shap_mw']) else f'{r.shap_mw:.1f}'} | {r['decision']} |")
    L += ["", "## Collinear groups (Spearman |rho| >= 0.95: one factor kept per group)", ""]
    L += [f"- {', '.join(f'`{c}`' for c in g)}" for g in groups if len(g) > 1] or ["- none"]
    L += ["", f"## Temperature lag", "", f"Partial correlation peaks at a lag of **{best_lag} h** "
          f"(r = {lag_r[best_lag]:+.2f}, against {lag_r[0]:+.2f} with no lag).", "",
          "## Charts", "", f"![importance](load15{SUF}_importance.png)", "", f"![correlation](load15{SUF}_correlation.png)", "",
          f"![load vs temperature](load15{SUF}_load_vs_temp.png)", "", f"![lag](load15{SUF}_temp_lag.png)", "",
          "Hackathon data: keep this report private."]
    (REP / f"load15{SUF}_factors.md").write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
