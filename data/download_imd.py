"""Download IMD gridded truth data and cut it to the Odisha box.

What we use (all free from IMD Pune, read with the open-source imdlib package):
- rain : 0.25 deg daily. Final quality-checked yearly file when IMD has published it,
         otherwise IMD's real-time 0.25 deg analysis (same grid). The source is saved per day.
- tmax, tmin : IMD real-time 0.5 deg daily analysis for ALL years, so that train/val/test use
         the same product. (IMD's final yearly temperature files are only 1.0 deg.)

Output: data/store/imd/<var>/<YYYY-MM>.nc  (one file per month; existing files are skipped).
Usage:  python -m data.download_imd --start 2025-07 --end 2025-07
"""
import argparse

import imdlib
import pandas as pd

from common import io
from common.config import load_config

VARIABLES = ["rain", "tmax", "tmin"]


def clean(da, var):
    """IMD marks missing values with -999 (rain) or 99.9 (temperature). Turn them into NaN."""
    if var == "rain":
        return da.where(da >= 0)
    return da.where((da > -40) & (da < 60))


def crop(ds, cfg):
    r = cfg["region"]
    ds = ds.sortby("lat").sortby("lon")
    return ds.sel(lat=slice(r["lat_min"], r["lat_max"]), lon=slice(r["lon_min"], r["lon_max"]))


def to_dataarray(imd_obj, var):
    ds = imd_obj.get_xarray()
    name = list(ds.data_vars)[0]
    return clean(ds[name].astype("float32"), var).rename(var)


def final_rain_year(year, raw_dir, cache):
    """Final IMD yearly rain, or None if IMD has not published that year yet."""
    if year not in cache:
        try:
            cache[year] = to_dataarray(imdlib.get_data("rain", year, year, fn_format="yearwise",
                                                       file_dir=str(raw_dir)), "rain")
        except imdlib.DataNotAvailableError:
            cache[year] = None
    return cache[year]


def month_of_data(var, month, cfg, raw_dir, rain_years):
    first = pd.Period(month, freq="M").start_time
    last = min(pd.Period(month, freq="M").end_time.normalize(),
               pd.Timestamp.now().normalize() - pd.Timedelta(days=2))
    days = pd.date_range(first, last, freq="D")

    if var == "rain":
        final = final_rain_year(first.year, raw_dir, rain_years)
        if final is not None:
            da = crop(final.to_dataset(), cfg)["rain"].sel(time=days)
            source = "imd_final_0.25"
        else:
            da = crop(to_dataarray(imdlib.get_real_data("rain", str(days[0].date()), str(days[-1].date()),
                                                       file_dir=str(raw_dir)), "rain").to_dataset(), cfg)["rain"]
            source = "imd_realtime_0.25"
    else:
        da = crop(to_dataarray(imdlib.get_real_data(var, str(days[0].date()), str(days[-1].date()),
                                                   file_dir=str(raw_dir)), var).to_dataset(), cfg)[var]
        source = "imd_realtime_0.5"

    ds = da.to_dataset()
    ds.attrs["source"] = source            # one source per month file (rain switches by year)
    ds[var].attrs.update(units="mm/day" if var == "rain" else "degC", source=source)
    return ds


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", required=True, help="first month, YYYY-MM")
    ap.add_argument("--end", required=True, help="last month, YYYY-MM")
    ap.add_argument("--vars", nargs="*", default=VARIABLES)
    args = ap.parse_args(argv)

    cfg = load_config()
    raw_dir = cfg["paths"]["cache"] / "imd_raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    rain_years = {}
    for var in args.vars:
        for month in pd.period_range(args.start, args.end, freq="M").strftime("%Y-%m"):
            out = cfg["paths"]["store"] / "imd" / var / f"{month}.nc"
            if out.exists():
                print(f"{var} {month}: cached")
                continue
            ds = month_of_data(var, month, cfg, raw_dir, rain_years)
            io.save(ds, out)
            v = ds[var]
            print(f"{var} {month}: {dict(v.sizes)} from {ds.attrs['source']}, box mean {float(v.mean()):.2f}, "
                  f"empty cells {float(v.isnull().mean()) * 100:.0f}% (sea/outside India has no IMD data)")


if __name__ == "__main__":
    main()
