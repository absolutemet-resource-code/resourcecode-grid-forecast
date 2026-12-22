"""Download daily station observations for the stations listed in data/store/stations.csv.

Source: NOAA Global Surface Summary of the Day (GSOD). It contains the IMD SYNOP stations that
India shares through the WMO network. Free, public domain (US Government data).
Note: GSOD days are UTC days, and max/min come from the reports sent, so they can differ a
little from IMD's own station max/min.

Output: data/store/stations/obs_<year>.parquet  (one row per station per day, metric units).
Raw yearly files are cached in data/cache/gsod/<year>/ and never downloaded twice.
Usage:  python -m data.download_stations --years 2024 2025 2026
"""
import argparse
import time

import numpy as np
import pandas as pd
import requests

from common.config import load_config

GSOD_URL = "https://www.ncei.noaa.gov/data/global-summary-of-the-day/access/{year}/{station}.csv"


def f_to_c(x):
    return (x - 32.0) * 5.0 / 9.0


def tidy(raw, station_id):
    """Convert one GSOD file to metric units and our column names. 9999.9 / 99.99 mean missing."""
    df = pd.DataFrame({"station_id": station_id, "date": pd.to_datetime(raw["DATE"])})
    miss = lambda s, bad: s.where(s < bad)
    df["tmax"] = f_to_c(miss(raw["MAX"], 9999))
    df["tmin"] = f_to_c(miss(raw["MIN"], 9999))
    df["tmean"] = f_to_c(miss(raw["TEMP"], 9999))
    df["dewpoint"] = f_to_c(miss(raw["DEWP"], 9999))
    df["slp_hpa"] = miss(raw["SLP"], 9999)
    df["wind_ms"] = miss(raw["WDSP"], 999) * 0.514444
    df["gust_ms"] = miss(raw["GUST"], 999) * 0.514444
    df["precip_mm"] = miss(raw["PRCP"], 99) * 25.4      # often incomplete in GSOD: use IMD grid for rain
    return df


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--years", nargs="+", type=int, required=True)
    args = ap.parse_args(argv)

    cfg = load_config()
    stations = pd.read_csv(cfg["paths"]["store"] / "stations.csv", dtype={"station_id": str})
    session = requests.Session()
    for year in args.years:
        raw_dir = cfg["paths"]["cache"] / "gsod" / str(year)
        raw_dir.mkdir(parents=True, exist_ok=True)
        frames = []
        for sid in stations["station_id"]:
            path = raw_dir / f"{sid}.csv"
            missing_marker = raw_dir / f"{sid}.none"
            if not path.exists() and not missing_marker.exists():
                r = None
                for attempt in range(4):          # the NOAA server sometimes drops connections
                    try:
                        r = session.get(GSOD_URL.format(year=year, station=sid), timeout=120)
                        break
                    except requests.RequestException:
                        time.sleep(10 * (attempt + 1))
                if r is None:
                    print(f"  {sid} {year}: server not reachable, will retry next run")
                    continue
                if r.status_code == 200:
                    path.write_bytes(r.content)
                elif r.status_code == 404 and year < pd.Timestamp.now().year:
                    # A finished year with no file will never get one: remember, so we don't ask again.
                    # (The current year's files can appear later, so they are always retried.)
                    missing_marker.touch()
                time.sleep(0.5)
            if path.exists():
                frames.append(tidy(pd.read_csv(path), sid))
        if not frames:
            print(f"{year}: no station files")
            continue
        obs = pd.concat(frames, ignore_index=True)
        out = cfg["paths"]["store"] / "stations" / f"obs_{year}.parquet"
        out.parent.mkdir(parents=True, exist_ok=True)
        obs.to_parquet(out, index=False)
        print(f"{year}: {obs['station_id'].nunique()} stations, {len(obs):,} station-days, "
              f"tmax present {obs['tmax'].notna().mean() * 100:.0f}%")


if __name__ == "__main__":
    main()
