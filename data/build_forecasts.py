"""Turn the cached hourly model forecasts into daily fields on the 0.25 deg grid.

Output: data/store/forecasts/<YYYY-MM>.nc, one file per month of VALID dates, with
  dimensions (valid_date, lead_day, model, lat, lon), one data variable per weather variable,
  and coordinate init_date(valid_date, lead_day) = valid_date - lead_day.
We index by valid date (not init time) so that matching the truth and splitting by date is
simple and leak-free; init_date is always there when you need it.

Day definitions (same as IMD):
- rain day D      = rain from 03 UTC on D to 03 UTC on D+1 (08:30 IST to 08:30 IST)
- every other day = IST calendar day (18:30 UTC on D-1 to 18:30 UTC on D)
A day is kept only when all 24 hours are present.

Usage: python -m data.build_forecasts --start 2025-07 --end 2025-07
"""
import argparse

import numpy as np
import pandas as pd
import xarray as xr

from common import io
from common.config import load_config
from common.grid import input_grid

# Daily variables we make, and how.
DAILY_VARIABLES = {
    "t2m_max": "daily max 2 m temperature (degC)",
    "t2m_min": "daily min 2 m temperature (degC)",
    "t2m_mean": "daily mean 2 m temperature (degC)",
    "precip": "rain day total precipitation (mm)",
    "u10": "daily mean 10 m wind, eastward (m/s)",
    "v10": "daily mean 10 m wind, northward (m/s)",
    "wspd10": "daily mean 10 m wind speed (m/s)",
    "gust_max": "daily max 10 m wind gust (m/s)",
    "rh_mean": "daily mean 2 m relative humidity (%)",
    "td_mean": "daily mean 2 m dew point (degC)",
    "msl_mean": "daily mean sea-level pressure (hPa)",
    "cloud_mean": "daily mean total cloud cover (%)",
    "cape_max": "daily max CAPE (J/kg)",
}


def daily_for_lead(df, lead):
    """All daily variables for one lead day. df has hourly rows for many points."""
    def c(v):
        """Column for this lead day; all-NaN if that variable was not downloaded (free mode)."""
        name = f"{v}_previous_day{lead}"
        return df[name] if name in df else pd.Series(np.nan, index=df.index, dtype="float32")

    speed, direction = c("wind_speed_10m"), np.deg2rad(c("wind_direction_10m"))
    dew = c("dew_point_2m")
    if dew.isna().all():
        # Free mode: dew point from temperature and humidity (Magnus formula).
        t, rh = c("temperature_2m"), c("relative_humidity_2m").clip(1, 100)
        gamma = np.log(rh / 100) + 17.625 * t / (243.04 + t)
        dew = 243.04 * gamma / (17.625 - gamma)
    hourly = pd.DataFrame({
        "point_id": df["point_id"], "ist_day": df["ist_day"], "rain_day": df["rain_day"],
        "t": c("temperature_2m"), "p": c("precipitation"),
        "u": -speed * np.sin(direction), "v": -speed * np.cos(direction),   # wind blows FROM direction
        "s": speed, "g": c("wind_gusts_10m"), "rh": c("relative_humidity_2m"),
        "td": dew, "msl": c("pressure_msl"), "cc": c("cloud_cover"), "cape": c("cape"),
    })
    g = hourly.groupby(["point_id", "ist_day"])
    day = pd.DataFrame({
        "t2m_max": g["t"].max(), "t2m_min": g["t"].min(), "t2m_mean": g["t"].mean(),
        "u10": g["u"].mean(), "v10": g["v"].mean(), "wspd10": g["s"].mean(), "gust_max": g["g"].max(),
        "rh_mean": g["rh"].mean(), "td_mean": g["td"].mean(), "msl_mean": g["msl"].mean(),
        "cloud_mean": g["cc"].mean(), "cape_max": g["cape"].max(),
    })
    # Only trust a day when all 24 hours of temperature are there.
    day[g["t"].count() < 24] = np.nan
    day.index.names = ["point_id", "date"]

    gr = hourly.groupby(["point_id", "rain_day"])["p"]
    rain = gr.sum().where(gr.count() == 24).rename("precip")
    rain.index.names = ["point_id", "date"]
    return day.join(rain, how="outer")


def missing_batches(cfg, month):
    """How many download files for this month are still missing (all models that have the month)."""
    from data.download_forecasts import cache_file, model_has_month
    n_points = len(input_grid(cfg)[0]) * len(input_grid(cfg)[1])
    n_batches = -(-n_points // cfg["download"]["locations_per_request"])
    return sum(1 for m in cfg["models"] if model_has_month(cfg, m, month)
               for b in range(n_batches) if not cache_file(cfg, m, month, b).exists())


def build_month(cfg, month):
    lats, lons = input_grid(cfg)
    dates = pd.date_range(pd.Period(month, freq="M").start_time, pd.Period(month, freq="M").end_time.normalize())
    leads, models = cfg["lead_days"], cfg["models"]
    data = {v: np.full((len(dates), len(leads), len(models), len(lats), len(lons)), np.nan, "float32")
            for v in DAILY_VARIABLES}
    found_any = False
    for m_i, model in enumerate(models):
        files = sorted((cfg["paths"]["cache"] / cfg["forecast_dir"] / model / month).glob("batch_*.parquet"))
        if not files:
            print(f"  {model}: no cached data for {month}, left empty")
            continue
        found_any = True
        df = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
        # Hourly values are stamped at the END of their hour, in UTC.
        df["ist_day"] = (df["time"] + pd.Timedelta(hours=cfg["days"]["temp_day_offset_hours"]) -
                         pd.Timedelta(minutes=1)).dt.floor("D")
        df["rain_day"] = (df["time"] - pd.Timedelta(hours=cfg["days"]["rain_day_end_utc_hour"] + 1)).dt.floor("D")
        for l_i, lead in enumerate(leads):
            if f"temperature_2m_previous_day{lead}" not in df:
                continue
            day = daily_for_lead(df, lead).reset_index()
            day = day[day["date"].isin(dates)]
            t_i = dates.get_indexer(day["date"])
            y_i, x_i = np.divmod(day["point_id"].to_numpy(), len(lons))
            for v in DAILY_VARIABLES:
                data[v][t_i, l_i, m_i, y_i, x_i] = day[v].to_numpy()
    if not found_any:
        return None
    ds = xr.Dataset({v: (("valid_date", "lead_day", "model", "lat", "lon"), a) for v, a in data.items()},
                    coords={"valid_date": dates, "lead_day": leads, "model": models, "lat": lats, "lon": lons})
    init = dates.values[:, None] - pd.to_timedelta(leads, unit="D").values[None, :]
    ds = ds.assign_coords(init_date=(("valid_date", "lead_day"), init))
    for v, text in DAILY_VARIABLES.items():
        ds[v].attrs["description"] = text
    ds.attrs["note"] = ("Real past forecasts from the Open-Meteo Previous Runs API. lead_day N = forecast "
                        "made N*24 h before each valid hour. Weather data by Open-Meteo.com.")
    return ds


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--rebuild", action="store_true", help="rebuild months that already exist")
    args = ap.parse_args(argv)
    cfg = load_config()
    for month in pd.period_range(args.start, args.end, freq="M").strftime("%Y-%m"):
        out = cfg["paths"]["store"] / cfg["forecast_dir"] / f"{month}.nc"
        if out.exists() and not args.rebuild:
            continue
        missing = missing_batches(cfg, month)
        if missing:
            print(f"{month}: waiting for {missing} download batch(es); not built yet")
            continue
        print(f"{month}: building")
        ds = build_month(cfg, month)
        if ds is None:
            print(f"{month}: nothing downloaded yet")
            continue
        io.save(ds, out)
        filled = {m: f"{float(ds.t2m_max.sel(model=m).notnull().mean()) * 100:.0f}%" for m in cfg["models"]}
        print(f"{month}: saved. t2m_max filled per model: {filled}")


if __name__ == "__main__":
    main()
