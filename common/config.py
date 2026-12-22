"""Load config.yaml and give every script the same paths and settings."""
import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def free_mode_active():
    """Free mode = no Open-Meteo key set (or FORCE_FREE_MODE=1)."""
    return os.environ.get("FORCE_FREE_MODE") == "1" or not os.environ.get("OPENMETEO_API_KEY", "").strip()


def load_config(path=ROOT / "config.yaml"):
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    # Turn relative paths into absolute ones and make sure the folders exist.
    for name, rel in cfg["paths"].items():
        p = ROOT / rel
        p.mkdir(parents=True, exist_ok=True)
        cfg["paths"][name] = p
    # Free mode: coarser input grid and fewer variables, so the free daily limit is enough.
    cfg["free"] = free_mode_active()
    cfg["forecast_dir"] = "forecasts"
    if cfg["free"]:
        cfg["region"]["input_step"] = cfg["free_mode"]["input_step"]
        cfg["hourly_variables"] = cfg["free_mode"]["hourly_variables"]
        # Keep free and paid model forecasts apart, because their grids differ.
        cfg["forecast_dir"] = "forecasts_free"
    return cfg


def grid_name(step):
    """0.25 -> '0p25', 0.5 -> '0p5' (used in file names)."""
    return f"{step:g}".replace(".", "p")
