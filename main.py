"""Odisha weather + load forecast: ONE entry point for the whole application.

    python main.py                 menu
    python main.py status          what is downloaded / built so far
    python main.py daily           the full daily run (all steps below, in order)

Single steps:
    python main.py collect         new IMD / SLDC / cyclone files
    python main.py live            today's 7-day forecast in 15-min steps (Open-Meteo, free)
    python main.py grid            6-model average for every grid point and 15-min block (IST CSV)
    python main.py history         next chunk of past forecasts (stops at the free daily limit)
    python main.py imd             IMD rain / temperature truth
    python main.py stations        station observations (NOAA GSOD)
    python main.py static          elevation, land/sea, distance to coast
    python main.py build           turn downloaded forecasts into daily fields
    python main.py check 2025-07   maps + raw-model errors for one month
    python main.py inventory       model start dates and station list
    python main.py backfill        whole SLDC archive since 2018 (slow)
    python main.py load            load forecast P0 (daily peak table, baselines, LightGBM)
    python main.py load15          15-min TPCODL load forecast from the analysed factors (--area cuttack, --days 5, --refactor)
    python main.py digest          this week's Odisha summary

Without OPENMETEO_API_KEY everything uses the FREE Open-Meteo service (non-commercial use only).
Each step is safe to repeat: finished work is skipped.
"""
import sys
import traceback
from datetime import date

import pandas as pd

from common.config import ROOT, load_config

HISTORY = ("2024-02", "2026-11")        # period of past forecasts (see config.yaml splits)


def last_full_month():
    return (pd.Timestamp.today().to_period("M") - 1).strftime("%Y-%m")


# ---------------------------------------------------------------- steps
def step_collect():
    from collect import fetch
    fetch.main([])


def step_live():
    from data import live_forecast
    live_forecast.main([])


def step_grid():
    from data import grid_15min
    grid_15min.main([])


def step_history():
    from data import download_forecasts
    download_forecasts.main(["--start", HISTORY[0], "--end", HISTORY[1], "--yes"])


def step_imd():
    from data import download_imd
    download_imd.main(["--start", HISTORY[0], "--end", last_full_month()])


def step_stations():
    from data import download_stations
    download_stations.main(["--years"] + [str(y) for y in range(2018, date.today().year + 1)])


def step_static():
    from data import static_fields
    static_fields.main()


def step_build():
    from data import build_forecasts
    build_forecasts.main(["--start", HISTORY[0], "--end", HISTORY[1]])


def step_check(month=None):
    from data import check_month
    check_month.main(["--month", month or "2025-07"])


def step_inventory():
    from data import inventory
    inventory.main()


def step_backfill():
    from collect import fetch
    fetch.main(["--only", "sldc_grid_status", "sldc_power_status", "--force", "--backfill"])


def step_load():
    from load import build_daily, train_p0
    build_daily.main()
    train_p0.main([])


def step_load15(*args):
    from load import load15
    load15.main(list(args))


def step_digest():
    from collect import digest
    digest.main([])


def step_status():
    cfg = load_config()
    store, cache = cfg["paths"]["store"], cfg["paths"]["cache"]
    mode = "FREE (no key, 0.5 deg grid)" if cfg["free"] else "PAID key (0.25 deg grid)"
    print(f"Open-Meteo mode: {mode}")
    fc_cache = cache / cfg["forecast_dir"]
    n_batches = len(list(fc_cache.rglob("batch_*.parquet"))) if fc_cache.exists() else 0
    built = sorted(p.stem for p in (store / cfg["forecast_dir"]).glob("*.nc"))
    print(f"Past forecasts: {n_batches} download files, {len(built)} months built"
          + (f" ({built[0]} .. {built[-1]})" if built else ""))
    usage = cache / "free_api_usage.json"
    if cfg["free"] and usage.exists():
        import json
        today = pd.Timestamp.now("UTC").strftime("%Y-%m-%d")
        print(f"Free calls used today (history): {json.loads(usage.read_text()).get(today, 0):,.0f} "
              f"of {cfg['free_mode']['daily_calls']:,}")
    live = sorted(d for d in (store / "live").glob("*") if any(d.iterdir())) if (store / "live").exists() else []
    print(f"Live forecasts: {len(live)} day(s)" + (f", latest {live[-1].name}" if live else ""))
    for var in ["rain", "tmax", "tmin"]:
        files = sorted((store / "imd" / var).glob("*.nc"))
        print(f"IMD {var}: {len(files)} months" + (f" ({files[0].stem} .. {files[-1].stem})" if files else ""))
    tables = ROOT / "data" / "collected" / "tables"
    for name, col in [("sldc_daily.csv", "report_date"), ("imd_station_obs.csv", "obs_date"),
                      ("cyclone_tracks.csv", "SID")]:
        f = tables / name
        if f.exists():
            df = pd.read_csv(f, usecols=[col], dtype=str)
            extra = f"{df[col].min()} .. {df[col].max()}" if col != "SID" else f"{df[col].nunique()} storms"
            print(f"{name}: {len(df):,} rows ({extra})")
    for p in ["reports/load/p0_validation.md", "reports/m1_inventory.md"]:
        print(f"{p}: {'ready' if (ROOT / p).exists() else 'not yet'}")


STEPS = {
    "status": step_status, "collect": step_collect, "live": step_live, "grid": step_grid, "history": step_history,
    "imd": step_imd, "stations": step_stations, "static": step_static, "build": step_build,
    "check": step_check, "inventory": step_inventory, "backfill": step_backfill,
    "load": step_load, "load15": step_load15, "digest": step_digest,
}

# The daily run, in order. A failing step is reported and the run goes on.
DAILY = ["collect", "live", "grid", "history", "imd", "build", "load", "load15", "status"]


def run(name, *args):
    print(f"\n========== {name} ==========")
    try:
        STEPS[name](*args)
        return True
    except SystemExit as e:              # scripts use sys.exit for "nothing to do yet" messages
        if e.code not in (None, 0):
            print(f"[{name}] stopped: {e.code}")
        return e.code in (None, 0)
    except Exception:
        print(f"[{name}] FAILED:")
        traceback.print_exc()
        return False


def daily():
    results = {name: run(name) for name in DAILY}
    if date.today().weekday() == 3:      # Thursday: IMD's 2-week outlook is out
        results["digest"] = run("digest")
    print("\nDaily run finished: " + ", ".join(f"{k} {'ok' if v else 'FAILED'}" for k, v in results.items()))


def menu():
    names = ["daily"] + list(STEPS)
    while True:
        print("\nOdisha forecast - main menu")
        for i, n in enumerate(names, 1):
            print(f"  {i:2d}. {n}")
        print("   0. exit")
        choice = input("Choose: ").strip()
        if choice in ("0", "q", ""):
            return
        if choice.isdigit() and 1 <= int(choice) <= len(names):
            name = names[int(choice) - 1]
            if name == "daily":
                daily()
            elif name == "check":
                run("check", input("Month (YYYY-MM): ").strip())
            else:
                run(name)


def main(argv):
    if not argv:
        menu()
    elif argv[0] in ("-h", "--help", "help"):
        print(__doc__)
    elif argv[0] == "daily":
        daily()
    elif argv[0] in STEPS:
        ok = run(argv[0], *argv[1:])
        sys.exit(0 if ok else 1)
    else:
        print(f"Unknown step '{argv[0]}'.\n{__doc__}")
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1:])
