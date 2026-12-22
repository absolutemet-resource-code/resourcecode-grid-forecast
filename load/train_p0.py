"""P0: baselines and a LightGBM model for the Odisha evening peak, scored on the VALIDATION year.

Forecast issued on the morning of T-1 for day T (see build_daily.py for what is known then).

Baselines:
  B1 last known      : evening peak of T-2 (the newest value published by T-1 morning)
  B2 last week       : evening peak of T-7 (same weekday)
  B3 similar days    : mean of T-7, T-14, T-21, adjusted for the temperature difference
                       (the MW-per-degree slope is fitted on the training years only)
Model:
  LightGBM predicts the RATIO  target / (mean evening peak of the last 7 known days).
  A ratio keeps the model working when demand grows past anything seen in training
  (tree models cannot extrapolate a trend).

The test years (2025-2026) are NOT scored here. They are opened once, at the end (P0 step 4),
with weather forecasts instead of observed weather.

Output: reports/load/p0_validation.md, reports/load/p0_feature_importance.png,
        data/store/load/p0_model.txt
Usage:  python -m load.train_p0
        python -m load.train_p0 --smoke   (only checks the code runs; prints no scores)
"""
import argparse

import lightgbm as lgb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from load.build_daily import OUT, REPORT, load_cfg

FEATURES_A = ["tmax", "tmin", "tmean", "dewpoint", "heat_index_max", "night_heat_index", "cooling_degree",
              "tmax_mean_3d", "tmax_mean_7d", "wind_ms", "rain_mm", "rain_sum_3d", "rain_sum_7d",
              "rain_sum_15d", "rain_sum_30d", "dry_days_in_row"]                       # weather
FEATURES_B = ["dow", "month", "doy_sin", "doy_cos", "sunset_min", "day_length_min"]       # time and sun
FEATURES_C = ["is_sunday", "is_holiday", "is_2nd_4th_saturday", "is_bridge_day",
              "days_from_diwali", "days_from_dussehra", "days_from_holi"]                 # calendar
FEATURES_LAGS = ["evening_peak_lag2", "evening_peak_lag3", "evening_peak_lag8",
                 "evening_peak_same_weekday_last_week", "evening_peak_mean_last28", "morning_peak_lag1"]
SCALE = "evening_peak_mean_last7"


def mape(y, p):
    ok = np.isfinite(y) & np.isfinite(p)
    return float(np.mean(np.abs(p[ok] - y[ok]) / y[ok]) * 100), int(ok.sum())


def baselines(df, train):
    out = {"B1 last known (T-2)": df["evening_peak_lag2"],
           "B2 same weekday last week (T-7)": df["evening_peak_same_weekday_last_week"]}
    # B3: similar-day average plus a temperature adjustment fitted on training data only.
    past = pd.concat([df["target"].shift(k) for k in (7, 14, 21)], axis=1).mean(axis=1)
    past_t = pd.concat([df["tmax"].shift(k) for k in (7, 14, 21)], axis=1).mean(axis=1)
    dt, dy = (df["tmax"] - past_t), (df["target"] - past)
    m = train & dt.notna() & dy.notna()
    slope = float(np.polyfit(dt[m], dy[m], 1)[0]) if m.sum() > 30 else 0.0
    out["B3 similar days + temperature"] = past + slope * dt
    return out, slope


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--smoke", action="store_true")
    args = ap.parse_args(argv)
    cfg = load_cfg()
    df = pd.read_parquet(OUT / "daily_table.parquet")
    features = [f for f in FEATURES_A + FEATURES_B + FEATURES_C + FEATURES_LAGS if f in df]
    usable = df["target"].notna() & df[SCALE].notna() & (df["abnormal"] == "")

    if args.smoke:      # code check on whatever data exists; split by halves, no scores shown
        idx = df.index[usable]
        train = df.index.isin(idx[: len(idx) // 2])
        val = df.index.isin(idx[len(idx) // 2:])
    else:
        train = (df["split"] == "train").to_numpy() & usable.to_numpy()
        val = (df["split"] == "val").to_numpy() & usable.to_numpy()
        if train.sum() < 365:
            raise SystemExit(f"Only {train.sum()} training days so far: wait for the SLDC back-fill to finish "
                             "(run.bat backfill), then run load.build_daily again.")

    y_ratio = df["target"] / df[SCALE]
    p = cfg["lightgbm"]
    model = lgb.LGBMRegressor(objective="l1", n_estimators=p["n_estimators"], learning_rate=p["learning_rate"],
                              num_leaves=p["num_leaves"], min_child_samples=p["min_child_samples"],
                              subsample=p["subsample"], subsample_freq=p["subsample_freq"],
                              colsample_bytree=p["colsample_bytree"], reg_lambda=p["reg_lambda"],
                              random_state=p["seed"], verbose=-1)
    model.fit(df.loc[train, features], y_ratio[train],
              eval_X=(df.loc[val, features],), eval_y=(y_ratio[val],),
              callbacks=[lgb.early_stopping(p["early_stopping_rounds"], verbose=False)])
    pred = pd.Series(model.predict(df[features]) * df[SCALE].to_numpy(), index=df.index)

    if args.smoke:
        print(f"Smoke test OK: {int(train.sum())} train rows, {int(val.sum())} check rows, "
              f"{len(features)} features, best iteration {model.best_iteration_}. (No scores shown.)")
        return

    base, slope = baselines(df, pd.Series(train, index=df.index))
    y = df["target"].to_numpy()
    rows = []
    for name, series in list(base.items()) + [("LightGBM (groups A, B, C, lags)", pred)]:
        score, n = mape(y[val], series.to_numpy()[val])
        rows.append({"forecast": name, "validation MAPE %": round(score, 2), "days": n})
    table = pd.DataFrame(rows)
    best_base = table.iloc[:-1]["validation MAPE %"].min()
    lgbm = table.iloc[-1]["validation MAPE %"]
    table["vs best baseline"] = [f"{(best_base - v) / best_base * 100:+.1f}%" for v in table["validation MAPE %"]]

    # Hard days in the validation year.
    v = df[val].copy()
    v["err_pct"] = (pred[val] - v["target"]).abs() / v["target"] * 100
    groups = {"Sundays": v["is_sunday"] == 1, "holidays": v["is_holiday"] == 1,
              "2nd/4th Saturdays": v["is_2nd_4th_saturday"] == 1, "hot days (Tmax >= 38 C)": v["tmax"] >= 38,
              "rain days (>= 10 mm state mean)": v["rain_mm"] >= 10, "all other days": pd.Series(True, index=v.index)}
    hard = [f"| {g} | {int(m.sum())} | {v.loc[m, 'err_pct'].mean():.2f} |" for g, m in groups.items() if m.sum()]
    worst = v.sort_values("err_pct", ascending=False).head(10)

    imp = pd.Series(model.booster_.feature_importance("gain"), index=features).sort_values()
    fig, ax = plt.subplots(figsize=(7, 9), constrained_layout=True)
    imp.tail(25).plot.barh(ax=ax)
    ax.set_title("LightGBM feature importance (gain), P0")
    fig.savefig(REPORT / "p0_feature_importance.png", dpi=110)
    model.booster_.save_model(str(OUT / "p0_model.txt"))

    md = ["# P0 validation: Odisha evening peak demand, day-ahead", "",
          f"Train {cfg['splits']['train'][0]} to {cfg['splits']['train'][1]} ({int(train.sum())} days), "
          f"validation year {cfg['splits']['val'][0][:4]} ({int(val.sum())} days). Abnormal periods left out.",
          "Weather here is OBSERVED (station data), so these scores are slightly better than a real "
          "forecast will be. The final test uses weather forecasts.", "",
          table.to_markdown(index=False), "",
          f"Similar-day temperature slope (from training years): {slope:.1f} MW per degree C.", "",
          "## LightGBM error on hard days (validation year)", "", "| days | n | MAPE % |", "|---|---|---|"] + hard + [
          "", "## 10 worst validation days", "",
          worst[["target", "err_pct", "dow", "is_holiday", "tmax", "rain_mm"]].round(1).to_markdown(), "",
          "Data: SLDC Odisha, IMD (station observations via NOAA GSOD; gridded rain).", "",
          "Made by OdishaWeatherman using scientific multi-model analysis. For official updates, follow IMD."]
    (REPORT / "p0_validation.md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md[:12]))
    print(f"\nLightGBM {'BEATS' if lgbm < best_base else 'does NOT beat'} the best baseline on validation.")


if __name__ == "__main__":
    main()
