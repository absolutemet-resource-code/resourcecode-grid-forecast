"""15-minute electricity load forecast for the TPCODL area, built on the factor analysis.

Steps
  1. load.factors15 tests every candidate factor (weather, derived weather, calendar, load history,
     feeder electrical readings) against the 15-minute load and picks the forecast factors
     (data/store/load15/selection.json, report reports/load/load15_factors.md). It runs again only
     when selection.json is missing or with --refactor.
  2. Today's 15-minute weather for the same 7 TPCODL points comes from all 6 live models
     (Open-Meteo, free, about 50 calls), averaged. One past day is included so 24-hour factors are complete.
  3. LightGBM on the selected factors, trained on all usable blocks Oct 2025 - Sep 2026, forecasts
     every 15-minute block of the next 7 IST days. The p10-p90 range comes from the
     leave-one-month-out errors of the same season and hour of day.

Target: total feeder load (MW) = sum of feeder kWh x multiplying factor x 4 / 1000; feeders that did
not report are filled in by their usual share (same feeder, month, hour).

Outputs: data/store/load15/forecast_15min_<day>.csv, reports/load/load15_forecast.md / .png
Hackathon data: outputs stay on this PC; never publish them.
Usage: python -m load.load15 [--day YYYY-MM-DD] [--refactor]
"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import lightgbm as lgb
import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from common.config import ROOT, load_config

S1 = ROOT / "data" / "statement_1"
OUT = ROOT / "data" / "store" / "load15"
REP = ROOT / "reports" / "load"
SEASONS = {"winter": [11, 12, 1, 2], "summer": [3, 4, 5, 6], "monsoon": [7, 8, 9, 10]}


def build_total(circle=None, suf=""):
    out = OUT / f"total_15min{suf}.parquet"
    if out.exists():
        return pd.read_parquet(out)
    files = sorted((S1 / "train" / "feeder_load_survey").glob("*.parquet")) + \
        sorted((S1 / "val" / "feeder_load_survey").glob("*.parquet"))
    d = pd.concat([pd.read_parquet(f, columns=["METER_CODE", "INTERVAL_END_TIME", "Int-kWh-I"]) for f in files],
                  ignore_index=True).drop_duplicates(["METER_CODE", "INTERVAL_END_TIME"])
    master = pd.read_parquet(S1 / "reference" / "feeder_master.parquet")
    if circle:
        d = d[d["METER_CODE"].isin(set(master.loc[master["circle"] == circle, "METER_CODE"]))]
    mf = master.set_index("METER_CODE")["multiplying_factor"]
    d["mw"] = (d["Int-kWh-I"] * d["METER_CODE"].map(mf) * 4 / 1000).astype("float32")
    d["time"] = d.pop("INTERVAL_END_TIME") - pd.Timedelta(minutes=15)       # block START, IST
    d = d.drop(columns="Int-kWh-I")
    d["month"] = d["time"].dt.to_period("M")
    d["hour"] = d["time"].dt.hour.astype("int8")
    # usual load of each feeder in this month and hour = its weight when it is missing
    w = d.groupby(["METER_CODE", "month", "hour"], observed=True)["mw"].mean().rename("w")
    d = d.join(w, on=["METER_CODE", "month", "hour"])
    all_w = w.groupby(["month", "hour"]).sum().rename("w_all")
    tot = d.groupby("time").agg(mw_rep=("mw", "sum"), w_rep=("w", "sum"), n=("mw", "size"))
    tot["month"], tot["hour"] = tot.index.to_period("M"), tot.index.hour
    tot = tot.join(all_w, on=["month", "hour"])
    tot["share"] = tot["w_rep"] / tot["w_all"]
    tot["mw"] = tot["mw_rep"] / tot["share"]
    tot = tot[["mw", "mw_rep", "share", "n"]]
    tot.to_parquet(out)
    return tot


def live_weather(day):
    """6-model mean 15-minute weather at the 7 TPCODL points, IST, short factor names."""
    from load import factors15 as fx
    f = OUT / f"live_wx_{day}{fx.SUF}.parquet"
    if f.exists():
        return pd.read_parquet(f)
    from data.live_forecast import FORECAST_NAMES, client, to_frame
    POINTS, WX = fx.POINTS, fx.WX
    cfg = load_config()
    om, frames = client(), []
    for model in cfg["models"]:
        params = {"latitude": [p[0] for p in POINTS], "longitude": [p[1] for p in POINTS],
                  "minutely_15": list(WX), "models": FORECAST_NAMES.get(model, model), "forecast_days": 7,
                  "past_days": 1, "wind_speed_unit": "ms", "cell_selection": "nearest"}
        try:
            rs = om.weather_api("https://api.open-meteo.com/v1/forecast", params=params)
        except Exception as e:
            print(f"  {model}: FAILED ({e}); continuing with the others")
            continue
        d = pd.concat([to_frame(r, list(WX), "15min") for r in rs])
        d["model"] = model
        frames.append(d)
        print(f"  {model}: {d['time'].nunique()} blocks x {len(rs)} points")
    if not frames:
        sys.exit("No live weather could be downloaded (free daily limit?). Try again later.")
    d = pd.concat(frames)
    w = d.groupby("time")[list(WX)].mean().rename(columns=WX)          # mean over points and models
    w.index = w.index.tz_convert("Asia/Kolkata").tz_localize(None)
    w["rain_mmh"] *= 4                                                 # 15-minute sums -> mm per hour
    w.attrs["n_models"] = d["model"].nunique()
    w.to_parquet(f)
    return w


def mape(a, f):
    return float(np.mean(np.abs(f - a) / a) * 100)


def chart(fc, path, label="TPCODL"):
    fig, ax = plt.subplots(figsize=(10, 3.8))
    ax.fill_between(fc["time_ist"], fc["p10"], fc["p90"], color="#b6d5f8", linewidth=0, label="p10-p90")
    ax.plot(fc["time_ist"], fc["mw"], color="#257de0", linewidth=2, label="forecast")
    for d, g in fc.groupby("date"):
        i = g["mw"].idxmax()
        ax.annotate(f"{g.loc[i, 'mw']:.0f}", (g.loc[i, "time_ist"], g.loc[i, "mw"]), xytext=(0, 6),
                    textcoords="offset points", ha="center", fontsize=8, color="#191919")
    ax.set_title(f"{label} load forecast, every 15 minutes (MW, IST) - daily peaks labelled",
                 loc="left", fontsize=11, color="#191919")
    ax.set_ylabel("MW", color="#666666")
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    for sp in ("left", "bottom"):
        ax.spines[sp].set_color("#b4b4b4")
    ax.tick_params(colors="#666666")
    ax.grid(color="#e6e6e6")
    ax.set_axisbelow(True)
    ax.legend(frameon=False, loc="upper right", ncol=2)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--day", default=date.today().isoformat(), help="forecast issue day")
    ap.add_argument("--refactor", action="store_true", help="redo the factor analysis first")
    ap.add_argument("--area", default="tpcodl", help="tpcodl (all feeders) or a circle: cuttack")
    ap.add_argument("--days", type=int, default=7, help="how many IST days to forecast (max 7)")
    args = ap.parse_args(argv)
    load_config()
    OUT.mkdir(parents=True, exist_ok=True)
    from load import factors15
    factors15.set_area(args.area)
    suf, label = factors15.SUF, factors15.LABEL
    build_total(factors15.CIRCLE, suf)
    if args.refactor or not (OUT / f"selection{suf}.json").exists():
        factors15.main(["--area", args.area])
    sel = json.loads((OUT / f"selection{suf}.json").read_text(encoding="utf-8"))
    cols, lag = sel["features"], sel["temp_lag_h"]
    data = pd.read_parquet(OUT / f"dataset{suf}.parquet")
    model = lgb.train(factors15.PARAMS, lgb.Dataset(data[cols], data["y"]), num_boost_round=factors15.ROUNDS)

    w = live_weather(args.day)
    X = factors15.make_features(w, lag)
    X = X[X.index >= pd.Timestamp(args.day)]                          # issue day 00:00 IST onward
    X = X[X.index < X.index.normalize().max()] if (X.index.normalize() == X.index.normalize().max()).sum() < 96 else X
    X = X[X.index < pd.Timestamp(args.day) + pd.Timedelta(days=args.days)]
    fc = pd.DataFrame({"time_ist": X.index, "date": X.index.date, "block": X["block"].values + 1,
                       "mw": model.predict(X[cols])})

    # p10/p90 from out-of-sample (leave-one-month-out) errors in the same season and hour of day
    oof = pd.read_parquet(OUT / f"oof{suf}.parquet").dropna()
    season = next(k for k, v in SEASONS.items() if X.index[0].month in v)
    o = oof[oof.index.month.isin(SEASONS[season])]
    ratio = (o["y"] / o["pred"]).groupby(o.index.hour).quantile([0.1, 0.9]).unstack()
    hrs = X.index.hour
    fc["p10"] = fc["mw"] * np.minimum(ratio.loc[hrs, 0.1].values, 1)
    fc["p90"] = fc["mw"] * np.maximum(ratio.loc[hrs, 0.9].values, 1)
    show = [c for c in ["temp", "feels", "rh", "cloud", "solar", "rain_mmh", "wind"] if c in X]
    fc = pd.concat([fc.reset_index(drop=True), X[show].reset_index(drop=True)], axis=1)
    num = fc.select_dtypes("float").columns
    fc[num] = fc[num].round(1)
    out = OUT / f"forecast_15min{suf}_{args.day}.csv"
    fc.to_csv(out, index=False)
    chart(fc, REP / f"load15{suf}_forecast.png", label)

    g = fc.groupby("date")
    daily = pd.DataFrame({"low_mw": g["mw"].min(), "low_time": g.apply(lambda x: x.loc[x["mw"].idxmin(), "time_ist"].strftime("%H:%M")),
                          "mean_mw": g["mw"].mean(), "peak_mw": g["mw"].max(),
                          "peak_time": g.apply(lambda x: x.loc[x["mw"].idxmax(), "time_ist"].strftime("%H:%M")),
                          "peak_p10": g["p10"].max(), "peak_p90": g["p90"].max(),
                          "energy_mu": g["mw"].sum() / 4 / 1000, "blocks": g.size()}).round(2)
    cv = sel["cv"][sel["set"]]
    oo = o["y"].values, o["pred"].values
    L = [f"# {label} 15-minute load forecast, issued {args.day}", "",
         f"Model: LightGBM on the **{len(cols)} selected factors** (see load15{suf}_factors.md). "
         f"Weather: mean of {w.attrs.get('n_models', 6)} live models at {len(factors15.POINTS)} grid points.", "",
         f"Expected error (leave-one-month-out): {cv['mape']:.1f}% per 15-min block over the year, "
         f"{mape(*oo):.1f}% in {season} months; daily peak {cv['peak_mape']:.1f}%.", "",
         "| Date | Low MW | Low at | Mean MW | Peak MW | Peak at | Peak p10-p90 | Energy MU | Blocks |",
         "|---|---|---|---|---|---|---|---|---|"]
    for d, r in daily.iterrows():
        L.append(f"| {d} | {r.low_mw:.0f} | {r.low_time} | {r.mean_mw:.0f} | {r.peak_mw:.0f} | {r.peak_time} | "
                 f"{r.peak_p10:.0f}-{r.peak_p90:.0f} | {r.energy_mu:.2f} | {int(r.blocks)} |")
    L += ["", f"All 15-minute blocks: `data/store/load15/{out.name}`", "", f"![forecast](load15{suf}_forecast.png)", "",
          "No year-on-year growth is modelled (one year of feeder data). Hackathon data: keep private."]
    (REP / f"load15{suf}_forecast.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L[4:-5]))
    print(f"\nForecast: {len(fc)} blocks of 15 min -> {out}")
    return fc


if __name__ == "__main__":
    main()
