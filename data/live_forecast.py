"""Today's forecast for the Odisha box from the FREE Open-Meteo API (no key, no plan needed).

Built from the user's own Open-Meteo code (openmeteo_requests client, cache, retry).

Two ways to ask:
- default ("grid"): the same input-grid points and variables the model is trained on
  (free mode: 0.5 deg = 168 points, 7 variables) -> about 170 calls per model, ~1,000 a day for 6 models.
- --box: exactly the user's request (bounding_box at each model's full resolution, 31 variables).
  Rich, but costs about 2,000-12,000 calls PER MODEL, so only one or two models fit in the
  free 10,000-call day.

Free-tier rules: non-commercial use only, about 10,000 calls a day.
Time step: 15 minutes by default (96 blocks a day, the grid's scheduling block), --step 1h for hourly.
Over India Open-Meteo builds the 15-minute values by interpolating each model's hourly output,
so they are smooth in time, not extra model detail.

Output: data/store/live/<YYYY-MM-DD>/<model>[_box]_15min.parquet (one row per point and time step;
        hourly files have no _15min suffix)
Usage:  python -m data.live_forecast
        python -m data.live_forecast --step 1h
        python -m data.live_forecast --box --models ecmwf_ifs025
"""
import argparse
import sys
from pathlib import Path

# Lets the file run directly (VS Code Run button / python data/live_forecast.py), not only with -m.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from datetime import date

import numpy as np
import openmeteo_requests
import pandas as pd
import requests_cache
from retry_requests import retry

from common.config import load_config
from common.grid import grid_points, input_grid

URL = "https://api.open-meteo.com/v1/forecast"
BOX_VARIABLES = ["temperature_2m", "relative_humidity_2m", "rain", "dew_point_2m", "apparent_temperature",
                 "precipitation_probability", "wet_bulb_temperature_2m", "precipitation", "showers", "snowfall",
                 "wind_gusts_10m", "wind_direction_10m", "wind_speed_80m", "wind_speed_10m", "wind_direction_80m",
                 "cloud_cover_low", "cloud_cover_high", "cloud_cover_mid", "shortwave_radiation", "visibility",
                 "cloud_cover", "surface_pressure", "pressure_msl", "boundary_layer_height", "cape", "lifted_index",
                 "convective_inhibition", "freezing_level_height", "vapour_pressure_deficit",
                 "et0_fao_evapotranspiration", "uv_index"]
# The forecast API spells two of our models differently.
FORECAST_NAMES = {"gfs_global": "ncep_gfs_global", "icon_global": "dwd_icon_global"}


def client():
    # Same setup as the user's code: 1-hour cache and retries. Free API, so no key is ever cached.
    # Few retries: when the daily limit is reached, retrying only wastes time.
    cache = requests_cache.CachedSession(".cache", expire_after=3600)
    return openmeteo_requests.Client(session=retry(cache, retries=2, backoff_factor=0.5))


def to_frame(response, variables, step="15min"):
    block = response.Minutely15() if step == "15min" else response.Hourly()
    times = pd.date_range(start=pd.to_datetime(block.Time(), unit="s", utc=True),
                          end=pd.to_datetime(block.TimeEnd(), unit="s", utc=True),
                          freq=pd.Timedelta(seconds=block.Interval()), inclusive="left")
    df = pd.DataFrame({"time": times})
    for i, name in enumerate(variables):          # order must match the request
        df[name] = block.Variables(i).ValuesAsNumpy().astype("float32")
    df["lat"] = np.float32(response.Latitude())
    df["lon"] = np.float32(response.Longitude())
    df["elevation"] = np.float32(response.Elevation())
    return df


def main(argv=None):
    cfg = load_config()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", nargs="*", default=cfg["models"])
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--step", choices=["15min", "1h"], default="15min", help="time step (default 15min)")
    ap.add_argument("--box", action="store_true", help="the user's original bounding-box request (expensive)")
    args = ap.parse_args(argv)
    out_dir = cfg["paths"]["store"] / "live" / date.today().isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)
    om = client()

    if args.box:
        r = cfg["region"]
        variables = BOX_VARIABLES
        where = {"bounding_box": f"{r['lat_min']},{r['lon_min']},{r['lat_max']},{r['lon_max']}"}
    else:
        variables = cfg["hourly_variables"]
        pts = grid_points(*input_grid(cfg))
        where = {"latitude": pts[:, 0].tolist(), "longitude": pts[:, 1].tolist(), "cell_selection": "nearest"}

    for model in args.models:
        suffix = ("_box" if args.box else "") + ("_15min" if args.step == "15min" else "")
        out = out_dir / f"{model}{suffix}.parquet"
        if out.exists():
            print(f"{model}: already downloaded today")
            continue
        params = {("minutely_15" if args.step == "15min" else "hourly"): variables, "models": FORECAST_NAMES.get(model, model),
                  "forecast_days": args.days, "wind_speed_unit": "ms", **where}
        try:
            responses = om.weather_api(URL, params=params)
        except Exception as e:                      # e.g. free daily limit reached
            print(f"{model}: FAILED ({e}). Try again later or with fewer models.")
            break
        df = pd.concat([to_frame(resp, variables, args.step) for resp in responses], ignore_index=True)
        df.to_parquet(out, index=False)
        n_points = df[["lat", "lon"]].drop_duplicates().shape[0]
        print(f"{model}: {n_points} points x {df['time'].nunique()} steps of {args.step} saved "
              f"(about {n_points * max(1, len(variables) / 10):,.0f} free calls)")


if __name__ == "__main__":
    main()
