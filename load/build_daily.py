"""Build the daily table for the state peak-demand model (track A, P0).

One row per TARGET day T (the day we forecast). The forecast is issued on the morning of T-1,
so every "known" input is from the SLDC report of T-1 or earlier:
  - evening peak of T-2 and before, morning peak of T-1
Weather and calendar for T are allowed (weather comes from a forecast at test time).

Inputs:  data/collected/tables/sldc_daily.csv, data/store/stations/obs_*.parquet,
         data/store/imd/rain/*.nc, data/calendar/odisha_holidays_2026_2027.csv
Output:  data/store/load/daily_table.parquet and reports/load/p0_data_quality.md
Usage:   python -m load.build_daily
"""
import math

import holidays
import numpy as np
import pandas as pd
import yaml

from common import io
from common.config import ROOT

HERE = ROOT / "load"
OUT = ROOT / "data" / "store" / "load"
REPORT = ROOT / "reports" / "load"


def load_cfg():
    with open(HERE / "config.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


# ------------------------------------------------------------------ load (target)
def sldc_peaks(cfg):
    """Daily evening and morning peak (MW) with the date they belong to, cleaned."""
    raw = pd.read_csv(ROOT / "data" / "collected" / "tables" / "sldc_daily.csv")
    raw["report_date"] = pd.to_datetime(raw["report_date"])
    # The report of day R gives the evening peak of R-1 and the morning peak of R.
    ev = raw[["report_date", "evening_peak_demand_mw"]].rename(columns={"evening_peak_demand_mw": "evening_peak"})
    ev["date"] = ev["report_date"] - pd.Timedelta(days=1)
    mo = raw[["report_date", "morning_peak_demand_mw"]].rename(columns={"morning_peak_demand_mw": "morning_peak",
                                                                       "report_date": "date"})
    df = pd.merge(ev[["date", "evening_peak"]], mo, on="date", how="outer").sort_values("date")
    df = df.drop_duplicates("date", keep="last").set_index("date").asfreq("D")

    notes = []
    lo, hi = cfg["valid_peak_mw"]
    for col in ["evening_peak", "morning_peak"]:
        s = pd.to_numeric(df[col], errors="coerce")
        out_of_range = (s < lo) | (s > hi)
        median15 = s.rolling(15, center=True, min_periods=5).median()
        spike = (s - median15).abs() / median15 > cfg["spike_ratio"]
        bad = out_of_range | spike
        notes.append(f"- {col}: {int(s.notna().sum())} days with a value, {int(s.isna().sum())} days missing, "
                     f"{int(out_of_range.sum())} out of range, {int((spike & ~out_of_range).sum())} spikes removed")
        for d in s[bad].index[:15]:
            notes.append(f"    - {d.date()}: {s[d]} MW removed (15-day median {median15[d]:.0f})")
        df[col] = s.where(~bad)
    return df, notes


# ------------------------------------------------------------------ weather
def heat_index_c(t_c, rh):
    """NOAA heat index (Rothfusz). Below ~27 C it simply returns the air temperature."""
    t = t_c * 9 / 5 + 32
    hi = (-42.379 + 2.04901523 * t + 10.14333127 * rh - 0.22475541 * t * rh - 6.83783e-3 * t ** 2
          - 5.481717e-2 * rh ** 2 + 1.22874e-3 * t ** 2 * rh + 8.5282e-4 * t * rh ** 2 - 1.99e-6 * t ** 2 * rh ** 2)
    hi_c = (hi - 32) * 5 / 9
    return np.where(t_c >= 27, hi_c, t_c)


def rh_from_dewpoint(t_c, td_c):
    """Relative humidity (%) from temperature and dew point (Magnus formula)."""
    a, b = 17.625, 243.04
    return 100 * np.exp(a * td_c / (b + td_c) - a * t_c / (b + t_c))


def station_weather(cfg):
    files = sorted((ROOT / "data" / "store" / "stations").glob("obs_*.parquet"))
    obs = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    obs["date"] = pd.to_datetime(obs["date"])
    ids = list(cfg["stations"].values())
    obs = obs[obs["station_id"].isin(ids)]
    # Average of the load-centre stations (equal weights), per day.
    w = obs.groupby("date")[["tmax", "tmin", "tmean", "dewpoint", "wind_ms"]].mean()
    w["n_stations"] = obs.groupby("date")["station_id"].nunique()
    w["rh_afternoon"] = rh_from_dewpoint(w["tmax"], w["dewpoint"]).clip(5, 100)
    w["heat_index_max"] = heat_index_c(w["tmax"], w["rh_afternoon"])
    w["night_heat_index"] = heat_index_c(w["tmin"], rh_from_dewpoint(w["tmin"], w["dewpoint"]).clip(5, 100))
    return w.asfreq("D")


def state_rain():
    """Mean IMD rain over land cells of the box (mm/day), per IMD rain day."""
    files = sorted((ROOT / "data" / "store" / "imd" / "rain").glob("*.nc"))
    if not files:
        return pd.Series(dtype=float, name="rain_mm")
    parts = [io.load(f)["rain"].mean(["lat", "lon"]).to_series() for f in files]
    s = pd.concat(parts).sort_index()
    s.index = pd.to_datetime(s.index)
    return s[~s.index.duplicated()].rename("rain_mm")


# ------------------------------------------------------------------ calendar and sun
def sun_times(dates, lat, lon, tz_hours=5.5):
    """Sunrise and sunset in minutes after local midnight (NOAA solar formulas)."""
    n = dates.day_of_year.to_numpy()
    g = 2 * math.pi / 365 * (n - 1)
    eq = 229.18 * (0.000075 + 0.001868 * np.cos(g) - 0.032077 * np.sin(g) - 0.014615 * np.cos(2 * g)
                   - 0.040849 * np.sin(2 * g))
    decl = (0.006918 - 0.399912 * np.cos(g) + 0.070257 * np.sin(g) - 0.006758 * np.cos(2 * g)
            + 0.000907 * np.sin(2 * g) - 0.002697 * np.cos(3 * g) + 0.00148 * np.sin(3 * g))
    la = math.radians(lat)
    ha = np.degrees(np.arccos(np.cos(math.radians(90.833)) / (math.cos(la) * np.cos(decl)) - math.tan(la) * np.tan(decl)))
    sunrise = 720 - 4 * (lon + ha) - eq + tz_hours * 60
    sunset = 720 - 4 * (lon - ha) - eq + tz_hours * 60
    return sunrise, sunset


def calendar(dates):
    years = range(dates.min().year, dates.max().year + 1)
    national = holidays.India(subdiv="OD", years=years)
    cal = pd.DataFrame(index=dates)
    cal["dow"] = dates.day_of_week
    cal["month"] = dates.month
    cal["doy_sin"] = np.sin(2 * np.pi * dates.day_of_year / 365.25)
    cal["doy_cos"] = np.cos(2 * np.pi * dates.day_of_year / 365.25)
    cal["is_sunday"] = (dates.day_of_week == 6).astype(int)
    cal["is_holiday"] = [int(d in national) for d in dates.date]
    # 2nd and 4th Saturday (state government offices shut).
    nth = (dates.day - 1) // 7 + 1
    cal["is_2nd_4th_saturday"] = ((dates.day_of_week == 5) & np.isin(nth, [2, 4])).astype(int)
    off = (cal["is_sunday"] | cal["is_holiday"] | cal["is_2nd_4th_saturday"]).astype(bool)
    # Bridge day: a working day squeezed between two days off.
    cal["is_bridge_day"] = ((~off) & off.shift(1, fill_value=False) & off.shift(-1, fill_value=False)).astype(int)
    # Distance to the big national festivals the holidays package knows for every year.
    for name, key in [("diwali", "Diwali"), ("dussehra", "Dussehra"), ("holi", "Holi")]:
        days = pd.to_datetime([d for d, n in national.items() if key in n])
        if len(days):
            diff = np.array([[(d - x).days for x in days] for d in dates])
            nearest = diff[np.arange(len(dates)), np.abs(diff).argmin(axis=1)]
            cal[f"days_from_{name}"] = np.clip(nearest, -10, 10)
    # Odisha calendar from the user's file (2026-2027 only, so NOT used by the P0 model; kept for later).
    path = ROOT / "data" / "calendar" / "odisha_holidays_2026_2027.csv"
    if path.exists():
        od = pd.read_csv(path, parse_dates=["date"])
        cal["odisha_holiday_type"] = cal.index.map(dict(zip(od["date"], od["type"]))).fillna("")
    return cal


# ------------------------------------------------------------------ assemble
def build(cfg):
    peaks, notes = sldc_peaks(cfg)
    weather = station_weather(cfg)
    rain = state_rain()
    dates = pd.date_range(peaks.index.min(), peaks.index.max(), freq="D")
    t = pd.DataFrame(index=dates)
    t.index.name = "date"
    t["target"] = peaks["evening_peak"]

    # Known on the morning of T-1 (no leakage): evening peaks up to T-2, morning peak of T-1.
    ev = peaks["evening_peak"].reindex(dates)
    for k in range(2, 9):
        t[f"evening_peak_lag{k}"] = ev.shift(k)
    t["evening_peak_same_weekday_last_week"] = ev.shift(7)
    t["evening_peak_mean_last7"] = ev.shift(2).rolling(7, min_periods=4).mean()
    t["evening_peak_mean_last28"] = ev.shift(2).rolling(28, min_periods=14).mean()
    t["morning_peak_lag1"] = peaks["morning_peak"].reindex(dates).shift(1)

    # Weather for the target day (observed in train/val; forecast in the final test).
    w = weather.reindex(dates)
    base = cfg["cooling_base_c"]
    t["tmax"], t["tmin"], t["tmean"], t["dewpoint"] = w["tmax"], w["tmin"], w["tmean"], w["dewpoint"]
    t["heat_index_max"], t["night_heat_index"] = w["heat_index_max"], w["night_heat_index"]
    t["cooling_degree"] = (w["tmean"] - base).clip(lower=0)
    t["tmax_mean_3d"] = w["tmax"].rolling(3, min_periods=2).mean()
    t["tmax_mean_7d"] = w["tmax"].rolling(7, min_periods=4).mean()
    t["wind_ms"] = w["wind_ms"]
    r = rain.reindex(dates)
    t["rain_mm"] = r
    for k in [3, 7, 15, 30]:
        t[f"rain_sum_{k}d"] = r.rolling(k, min_periods=1).sum()
    dry = (r.fillna(0) < 1.0).astype(int)
    t["dry_days_in_row"] = dry.groupby((dry == 0).cumsum()).cumsum()

    cal = calendar(dates)
    t = t.join(cal)
    sunrise, sunset = sun_times(dates, *cfg["sun_location"])
    t["sunset_min"], t["day_length_min"] = sunset, sunset - sunrise

    t["abnormal"] = ""
    for start, end, why in cfg["abnormal_periods"]:
        t.loc[start:end, "abnormal"] = why
    for name, (a, b) in cfg["splits"].items():
        t.loc[a:b, "split"] = name
    return t, notes


def main():
    cfg = load_cfg()
    table, notes = build(cfg)
    OUT.mkdir(parents=True, exist_ok=True)
    REPORT.mkdir(parents=True, exist_ok=True)
    table.to_parquet(OUT / "daily_table.parquet")
    have = table["target"].notna()
    lines = ["# P0 data quality: state evening peak (SLDC)", "",
             f"Days in table: {len(table)} ({table.index.min().date()} to {table.index.max().date()}), "
             f"with a target value: {int(have.sum())}", "", "## Cleaning", ""] + notes + [
             "", "## Coverage by split (days with target / with station weather / with IMD rain)", ""]
    for s in ["train", "val", "test"]:
        part = table[table["split"] == s]
        lines.append(f"- {s}: {int(part['target'].notna().sum())} / {int(part['tmax'].notna().sum())} / "
                     f"{int(part['rain_mm'].notna().sum())} of {len(part)} days")
    lines.append(f"- abnormal days marked: {int((table['abnormal'] != '').sum())}")
    (REPORT / "p0_data_quality.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
