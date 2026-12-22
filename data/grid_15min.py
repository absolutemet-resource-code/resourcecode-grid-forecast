"""Gridded 15-minute weather forecast for Odisha: the average of all live models, in IST.

Reads today's data/store/live/<day>/<model>_15min.parquet (made by `main.py live`) and writes
    data/store/live/<day>/grid_15min_IST.csv      one row per grid point and 15-minute block
    data/store/live/<day>/grid_15min_IST.parquet  the same, smaller and faster to load

Columns: time_ist (start of the block), date, block (1..96 of the IST day), lat, lon,
the 6-model mean of each variable, temp_spread (max-min of the models' temperature) and n_models.

Models report their own nearest grid cell, so points are matched by the order they were
requested in (common.grid.grid_points), not by the coordinates each model returns.
Usage: python -m data.grid_15min [--day YYYY-MM-DD]
"""
import argparse
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from common.config import load_config
from common.grid import grid_points, input_grid

VARS = ["temperature_2m", "precipitation", "relative_humidity_2m", "wind_speed_10m",
        "wind_direction_10m", "cloud_cover", "pressure_msl"]


def load_models(day_dir, pts):
    frames = []
    for f in sorted(day_dir.glob("*_15min.parquet")):
        if "_box" in f.name:
            continue
        d = pd.read_parquet(f)
        n = d["time"].nunique()
        if len(d) != n * len(pts):
            print(f"{f.name}: unexpected shape, skipped")
            continue
        pid = np.arange(len(d)) // n                       # rows come in request order, one block per point
        d["lat"], d["lon"] = pts[pid, 0], pts[pid, 1]
        d["model"] = f.name.replace("_15min.parquet", "")
        frames.append(d)
    if not frames:
        sys.exit(f"No 15-minute forecasts in {day_dir}. Run: python main.py live")
    return pd.concat(frames, ignore_index=True)


def ensemble(d):
    vars_ = [v for v in VARS if v in d.columns]
    rad = np.deg2rad(d["wind_direction_10m"])              # directions are averaged as vectors
    d = d.assign(_u=np.sin(rad), _v=np.cos(rad))
    g = d.groupby(["time", "lat", "lon"])
    out = g[[v for v in vars_ if v != "wind_direction_10m"] + ["_u", "_v"]].mean()
    out["wind_direction_10m"] = (np.rad2deg(np.arctan2(out.pop("_u"), out.pop("_v"))) % 360)
    out["temp_spread"] = g["temperature_2m"].max() - g["temperature_2m"].min()
    out["n_models"] = g["temperature_2m"].count()
    out = out.reset_index()
    out["precipitation"] = out["precipitation"].clip(lower=0)
    t = out.pop("time").dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    out.insert(0, "time_ist", t)
    out.insert(1, "date", t.dt.date)
    out.insert(2, "block", t.dt.hour * 4 + t.dt.minute // 15 + 1)
    num = out.select_dtypes("float").columns
    out[num] = out[num].round(2)
    return out.sort_values(["time_ist", "lat", "lon"]).reset_index(drop=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--day", default=date.today().isoformat())
    args = ap.parse_args(argv)
    cfg = load_config()
    day_dir = cfg["paths"]["store"] / "live" / args.day
    pts = grid_points(*input_grid(cfg))
    out = ensemble(load_models(day_dir, pts))
    out.to_parquet(day_dir / "grid_15min_IST.parquet", index=False)
    out.to_csv(day_dir / "grid_15min_IST.csv", index=False)
    print(f"Grid forecast: {out[['lat', 'lon']].drop_duplicates().shape[0]} points x "
          f"{out['time_ist'].nunique()} blocks of 15 min ({out['time_ist'].min()} .. {out['time_ist'].max()} IST), "
          f"{int(out['n_models'].max())} models -> {day_dir / 'grid_15min_IST.csv'}")
    return out


if __name__ == "__main__":
    main()
