"""Quick look at one month of data (milestone M1 check).

Makes reports/m1_<month>_maps.png (static fields, IMD rain and temperature, stations) and, if the
model forecasts for that month are built, a table of raw-model errors against IMD
(reports/m1_<month>_raw_errors.csv). IMD grids line up exactly with our 0.25 deg grid
(rain 0.25 deg, temperature 0.5 deg = every second point), so no interpolation is needed.

Usage: python -m data.check_month --month 2025-07
"""
import argparse

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from common import io
from common.config import load_config


def raw_errors(fc, imd):
    """MAE and bias of every model and lead day vs IMD, for tmax, tmin and rain."""
    pairs = [("t2m_max", "tmax"), ("t2m_min", "tmin"), ("precip", "rain")]
    rows = []
    for fvar, ivar in pairs:
        truth = imd[ivar]
        days = np.intersect1d(fc.valid_date.values, truth.time.values)
        t = truth.sel(time=days).rename(time="valid_date")
        t = t.assign_coords(lat=t.lat.round(3), lon=t.lon.round(3))
        f = fc[fvar].assign_coords(lat=fc.lat.round(3), lon=fc.lon.round(3))
        # Compare only at the points both grids share (free mode uses 0.5 deg, IMD rain is 0.25 deg).
        lat, lon = np.intersect1d(f.lat, t.lat), np.intersect1d(f.lon, t.lon)
        t = t.sel(lat=lat, lon=lon)
        f = f.sel(valid_date=days, lat=lat, lon=lon)
        err = f - t
        for model in fc.model.values:
            for lead in fc.lead_day.values:
                e = err.sel(model=model, lead_day=lead)
                n = int(e.notnull().sum())
                rows.append({"variable": fvar, "model": model, "lead_day": int(lead), "n": n,
                             "mae": float(abs(e).mean()) if n else np.nan,
                             "bias": float(e.mean()) if n else np.nan})
    return pd.DataFrame(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--month", required=True)
    args = ap.parse_args(argv)
    cfg = load_config()
    store, reports = cfg["paths"]["store"], cfg["paths"]["reports"]

    static = io.load(store / "static_0p1.nc")
    imd = {v: io.load(store / "imd" / v / f"{args.month}.nc") for v in ["rain", "tmax", "tmin"]}
    stations = pd.read_csv(store / "stations.csv")

    fig, ax = plt.subplots(2, 3, figsize=(16, 10), constrained_layout=True)
    panels = [
        (static.elevation, "Elevation (m), 0.1 deg", "terrain"),
        (static.terrain_class, "Terrain class: 0 sea, 1 coast, 2 hills, 3 inland", "tab10"),
        (static.coast_distance_km.clip(-200, 300), "Distance to coast (km)", "RdBu_r"),
        (imd["rain"].rain.sum("time", min_count=1), f"IMD rain total {args.month} (mm)", "Blues"),
        (imd["tmax"].tmax.mean("time"), f"IMD mean Tmax {args.month} (degC)", "inferno"),
        (imd["tmin"].tmin.mean("time"), f"IMD mean Tmin {args.month} (degC)", "viridis"),
    ]
    for a, (da, title, cmap) in zip(ax.ravel(), panels):
        m = a.pcolormesh(da.lon, da.lat, da, cmap=cmap, shading="nearest")
        fig.colorbar(m, ax=a, shrink=0.8)
        a.set_title(title)
        a.set_aspect("equal")
    ax[0, 0].scatter(stations.lon, stations.lat, c="k", s=12, label="stations")
    ax[0, 0].legend(loc="lower left")
    out = reports / f"m1_{args.month}_maps.png"
    fig.savefig(out, dpi=110)
    print(f"Wrote {out}")

    fc_path = store / cfg["forecast_dir"] / f"{args.month}.nc"
    if not fc_path.exists():
        print("Model forecasts for this month are not built yet (needs the API key download).")
        return
    table = raw_errors(io.load(fc_path), imd)
    table.to_csv(reports / f"m1_{args.month}_raw_errors.csv", index=False)
    summary = table.pivot_table(index=["variable", "model"], columns="lead_day", values="mae").round(2)
    print("Raw model MAE vs IMD (rows: variable/model, columns: lead day)")
    print(summary.to_string())


if __name__ == "__main__":
    main()
