"""M1 data inventory.

1. For every model: the earliest date with real values in
   - the Previous Runs API (lead day 1 and lead day 7), and
   - the Historical Forecast API.
   Found by binary search on one point (Bhubaneswar), so it needs only ~15 tiny requests per check.
2. The common period that all models share.
3. Weather stations in the box (WMO/IMD stations from the NOAA ISD station list).

Writes reports/m1_inventory.md and reports/m1_inventory.json.
Usage: python -m data.inventory
"""
import io
import json

import pandas as pd
import requests

from common.config import load_config
from common.openmeteo import OpenMeteoClient, OpenMeteoError, have_key

PROBE_LAT, PROBE_LON = 20.25, 85.75        # Bhubaneswar
SEARCH_FROM = pd.Timestamp("2016-01-01")
ISD_STATIONS = "https://www.ncei.noaa.gov/pub/data/noaa/isd-history.csv"


def has_data(client, api, model, variable, day):
    d = day.strftime("%Y-%m-%d")
    params = {"latitude": PROBE_LAT, "longitude": PROBE_LON, "hourly": variable,
              "models": model, "start_date": d, "end_date": d, "timezone": "GMT"}
    try:
        values = client.get(api, params)["hourly"][variable]
    except (OpenMeteoError, KeyError):
        return False
    return any(v is not None for v in values)


def earliest_date(client, api, model, variable, last_day):
    """Binary search for the first day with data. Assumes data is continuous after that day."""
    if not has_data(client, api, model, variable, last_day):
        return None
    if has_data(client, api, model, variable, SEARCH_FROM):
        return SEARCH_FROM
    lo, hi = SEARCH_FROM, last_day          # lo has no data, hi has data
    while (hi - lo).days > 1:
        mid = lo + (hi - lo) / 2
        mid = mid.normalize()
        if has_data(client, api, model, variable, mid):
            hi = mid
        else:
            lo = mid
    return hi


def stations_in_box(cfg):
    r = cfg["region"]
    text = requests.get(ISD_STATIONS, timeout=120).text
    st = pd.read_csv(io.StringIO(text), dtype={"USAF": str, "WBAN": str})
    inside = (st["LAT"].between(r["lat_min"], r["lat_max"]) &
              st["LON"].between(r["lon_min"], r["lon_max"]) &
              (st["CTRY"] == "IN"))
    st = st[inside].copy()
    st["END"] = pd.to_datetime(st["END"].astype(str), format="%Y%m%d", errors="coerce")
    st = st[st["END"] >= pd.Timestamp("2024-01-01")]      # still reporting recently
    st["station_id"] = st["USAF"] + st["WBAN"]
    cols = ["station_id", "STATION NAME", "LAT", "LON", "ELEV(M)", "BEGIN", "END"]
    return st[cols].rename(columns={"STATION NAME": "name", "LAT": "lat", "LON": "lon",
                                    "ELEV(M)": "elevation_m", "BEGIN": "begin", "END": "end"})


def main():
    cfg = load_config()
    client = OpenMeteoClient(use_key=True, pause=0.3)
    mode = "customer endpoint with your key" if client.use_key else "free endpoint (no key set; tiny probes only)"
    print(f"Probing Open-Meteo using the {mode}.")
    last_day = pd.Timestamp.now("UTC").tz_localize(None).normalize() - pd.Timedelta(days=2)

    checks = [("previous_runs", "temperature_2m_previous_day1", "previous_runs_lead1"),
              ("previous_runs", "temperature_2m_previous_day7", "previous_runs_lead7"),
              ("historical_forecast", "temperature_2m", "historical_forecast")]
    rows = []
    for model in cfg["models"]:
        row = {"model": model}
        for api, var, label in checks:
            d = earliest_date(client, api, model, var, last_day)
            row[label] = d.strftime("%Y-%m-%d") if d is not None else "no data"
            print(f"  {model:32s} {label:22s} {row[label]}")
        rows.append(row)
    table = pd.DataFrame(rows)

    lead7 = pd.to_datetime(table["previous_runs_lead7"], errors="coerce")
    common_start = lead7.max()
    common = {"start": common_start.strftime("%Y-%m-%d") if pd.notna(common_start) else None,
              "end": last_day.strftime("%Y-%m-%d")}
    print(f"Common period (all models, all lead days): {common['start']} to {common['end']}")

    print("Fetching station list (NOAA ISD)...")
    stations = stations_in_box(cfg)
    stations.to_csv(cfg["paths"]["store"] / "stations.csv", index=False)
    print(f"  {len(stations)} active stations in the box")

    out = cfg["paths"]["reports"]
    (out / "m1_inventory.json").write_text(json.dumps(
        {"probe_point": [PROBE_LAT, PROBE_LON], "endpoint": mode, "models": rows,
         "common_period": common, "n_stations": len(stations)}, indent=2))
    md = ["# M1 data inventory", "",
          f"Probe point: {PROBE_LAT} N, {PROBE_LON} E (Bhubaneswar). Endpoint: {mode}.", "",
          "## Earliest date with real values", "", table.to_markdown(index=False), "",
          f"**Common period (all models, lead days 1-7): {common['start']} to {common['end']}**", "",
          "## Stations in the box (NOAA ISD list, still reporting in 2024 or later)", "",
          stations.to_markdown(index=False)]
    (out / "m1_inventory.md").write_text("\n".join(md), encoding="utf-8")
    print(f"Wrote {out / 'm1_inventory.md'}")


if __name__ == "__main__":
    main()
