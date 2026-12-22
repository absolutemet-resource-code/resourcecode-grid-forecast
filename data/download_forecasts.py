"""Download past model forecasts (lead days 1-7) for every input-grid point from the
Open-Meteo Previous Runs API.

- With OPENMETEO_API_KEY set: paid customer endpoint, 0.25 deg grid, all variables.
- Without a key (FREE MODE): free endpoint, 0.5 deg grid, 7 core variables, and it stops by
  itself near the free daily limit. Run it again the next day to continue (the schedule does).

Each request = one model, one month, up to 50 points, all variables x all lead days.
Each response is saved as its own parquet file. Files already on disk are skipped,
so you can stop at any time and run the same command again to resume.

Usage:
  python -m data.download_forecasts --start 2025-07 --end 2025-07
  python -m data.download_forecasts --start 2024-02 --end 2026-11 --yes
"""
import argparse
import sys

import numpy as np
import pandas as pd

from common.config import load_config
from common.grid import grid_points, input_grid
from common.openmeteo import OpenMeteoClient, OpenMeteoError, estimate_calls, have_key


def column_names(cfg, model=None):
    """e.g. temperature_2m_previous_day1 ... cape_previous_day7 (only lead days the model has)."""
    max_lead = cfg["model_availability"][model]["max_lead"] if model else max(cfg["lead_days"])
    return [f"{v}_previous_day{d}" for v in cfg["hourly_variables"] for d in cfg["lead_days"] if d <= max_lead]


def model_has_month(cfg, model, month):
    """False for months that end before the model's archive starts."""
    start = pd.Timestamp(cfg["model_availability"][model]["from"])
    return pd.Period(month, freq="M").end_time >= start


def month_list(start, end):
    return [p.strftime("%Y-%m") for p in pd.period_range(start, end, freq="M")]


def month_dates(month):
    """First and last date to request. One extra day each side, because a rain day ends at
    03 UTC the next morning and an IST temperature day starts at 18:30 UTC the evening before."""
    first = pd.Period(month, freq="M").start_time - pd.Timedelta(days=1)
    last = pd.Period(month, freq="M").end_time.normalize() + pd.Timedelta(days=1)
    today = pd.Timestamp.now("UTC").tz_localize(None).normalize()
    last = min(last, today - pd.Timedelta(days=1))
    return first.strftime("%Y-%m-%d"), last.strftime("%Y-%m-%d")


def _usage_file(cfg):
    return cfg["paths"]["cache"] / "free_api_usage.json"


def used_today(cfg):
    """Free-mode calls we have used today (UTC day, when Open-Meteo resets the limit)."""
    import json
    f = _usage_file(cfg)
    usage = json.loads(f.read_text()) if f.exists() else {}
    return usage.get(pd.Timestamp.now("UTC").strftime("%Y-%m-%d"), 0.0)


def add_used_today(cfg, calls):
    import json
    f = _usage_file(cfg)
    usage = json.loads(f.read_text()) if f.exists() else {}
    day = pd.Timestamp.now("UTC").strftime("%Y-%m-%d")
    usage[day] = usage.get(day, 0.0) + calls
    f.write_text(json.dumps(usage, indent=1))


def cache_file(cfg, model, month, batch):
    return cfg["paths"]["cache"] / cfg["forecast_dir"] / model / month / f"batch_{batch:03d}.parquet"


def response_to_frame(responses, point_ids, columns):
    """Turn Open-Meteo JSON (one dict per point) into one long table."""
    if isinstance(responses, dict):
        responses = [responses]
    frames = []
    for pid, r in zip(point_ids, responses):
        hourly = r["hourly"]
        df = pd.DataFrame({"time": pd.to_datetime(hourly["time"])})
        for c in columns:
            df[c] = np.asarray(hourly.get(c, [None] * len(df)), dtype="float64").astype("float32")
        df["point_id"] = np.int32(pid)
        df["model_lat"] = np.float32(r["latitude"])
        df["model_lon"] = np.float32(r["longitude"])
        df["model_elevation"] = np.float32(r.get("elevation", np.nan))
        frames.append(df)
    return pd.concat(frames, ignore_index=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", required=True, help="first month, YYYY-MM")
    ap.add_argument("--end", required=True, help="last month, YYYY-MM")
    ap.add_argument("--models", nargs="*", help="subset of models (default: all in config)")
    ap.add_argument("--yes", action="store_true", help="do not ask before a large download")
    ap.add_argument("--dry-run", action="store_true", help="only print what would be downloaded and the cost")
    args = ap.parse_args(argv)

    cfg = load_config()
    dl = cfg["download"]
    models = args.models or cfg["models"]
    points = grid_points(*input_grid(cfg))
    batch_size = dl["locations_per_request"]
    batches = [list(range(i, min(i + batch_size, len(points)))) for i in range(0, len(points), batch_size)]
    months = month_list(args.start, args.end)

    # Work out what is still missing and what it will cost.
    todo = []
    skipped = 0
    # Month by month (all models for a month first), so complete months build up day by day.
    for month in months:
        for model in models:
            if not model_has_month(cfg, model, month):
                skipped += 1
                continue
            for b, ids in enumerate(batches):
                if not cache_file(cfg, model, month, b).exists():
                    todo.append((model, month, b, ids))
    calls = 0.0
    for model, month, b, ids in todo:
        first, last = month_dates(month)
        n_days = (pd.Timestamp(last) - pd.Timestamp(first)).days + 1
        calls += estimate_calls(len(ids), len(column_names(cfg, model)), n_days)
    print(f"{len(todo)} requests still to download ({len(models)} models x {len(months)} months x "
          f"{len(batches)} batches; cached ones and {skipped} model-months before the archive starts skipped).")
    print(f"Estimated Open-Meteo usage: about {calls:,.0f} API calls (counted per location; safe estimate).")
    if not todo:
        print("Nothing to do: everything is cached.")
        return
    if cfg["free"]:
        budget = cfg["free_mode"]["daily_calls"]
        print(f"FREE MODE (no key): {cfg['region']['input_step']} deg grid, {len(cfg['hourly_variables'])} variables, "
              f"at most {budget:,} calls a day -> about {calls / budget:.0f} day(s) to finish. Non-commercial use only.")
    if args.dry_run:
        return
    if not cfg["free"] and calls > dl["confirm_above_calls"] and not args.yes:
        if input("This uses your paid API quota. Continue? [y/N] ").strip().lower() != "y":
            sys.exit("Stopped. Nothing was downloaded.")

    client = OpenMeteoClient(use_key=not cfg["free"], timeout=dl["timeout_seconds"],
                             max_retries=dl["max_retries"], pause=dl["pause_seconds"])
    failed = 0
    for i, (model, month, b, ids) in enumerate(todo, 1):
        first, last = month_dates(month)
        columns = column_names(cfg, model)
        if cfg["free"]:
            n_days = (pd.Timestamp(last) - pd.Timestamp(first)).days + 1
            cost = estimate_calls(len(ids), len(columns), n_days)
            if used_today(cfg) + cost > cfg["free_mode"]["daily_calls"]:
                print(f"Free daily budget reached ({used_today(cfg):,.0f} calls used today). "
                      f"{len(todo) - i + 1} requests left: run the same command tomorrow (the schedule does it).")
                break
        params = {
            "latitude": ",".join(f"{points[j, 0]:.4f}" for j in ids),
            "longitude": ",".join(f"{points[j, 1]:.4f}" for j in ids),
            "hourly": ",".join(columns),
            "models": model,
            "start_date": first,
            "end_date": last,
            "timezone": "GMT",
            "wind_speed_unit": "ms",
            "cell_selection": dl["cell_selection"],
        }
        print(f"[{i}/{len(todo)}] {model} {month} batch {b} ({len(ids)} points)")
        try:
            data = client.get("previous_runs", params)
        except OpenMeteoError as e:
            print(f"  FAILED: {e}  (will be retried next run)")
            failed += 1
            if "limit" in str(e).lower():
                print("  The API says the limit is reached: stopping for today.")
                break
            continue
        if cfg["free"]:
            add_used_today(cfg, cost)
        frame = response_to_frame(data, ids, columns)
        out = cache_file(cfg, model, month, b)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".tmp")
        frame.to_parquet(tmp, index=False)
        tmp.replace(out)   # rename only when the file is complete, so a crash never leaves half a file

    print(f"Done. {len(todo) - failed} saved, {failed} failed.")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
