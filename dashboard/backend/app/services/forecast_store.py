"""Read the forecasts and back-tests written by services/forecast.py."""
import json
from functools import lru_cache

import pandas as pd

from ..config import get_settings

HORIZONS = {"24h": 96, "7d": 672}           # 15-minute blocks
MODELS = ("naive", "linear", "gbm", "ensemble", "share")


def _f(name):
    return get_settings().forecast_dir / name


@lru_cache(maxsize=8)
def _read(name):
    f = _f(name)
    return pd.read_parquet(f) if f.exists() else None


def clear_cache():
    _read.cache_clear()
    meta.cache_clear()


@lru_cache(maxsize=1)
def meta() -> dict:
    f = _f("meta.json")
    return json.loads(f.read_text()) if f.exists() else {}


def forecast(code: str, horizon: str) -> pd.DataFrame | None:
    d = _read(f"forecast_{horizon}.parquet")
    if d is None:
        return None
    d = d[d["code"] == code]
    return d.set_index("time").drop(columns="code") if len(d) else None


def backtest(code: str, horizon: str) -> pd.DataFrame | None:
    d = _read(f"backtest_{horizon}.parquet")
    if d is None:
        return None
    d = d[d["code"] == code]
    return d.set_index("time").drop(columns="code") if len(d) else None


def all_forecasts(horizon: str) -> pd.DataFrame | None:
    return _read(f"forecast_{horizon}.parquet")


def combined() -> dict:
    """code -> forecast with the 24 h model for the first day and the 7-day model after it."""
    a, b = _read("forecast_24h.parquet"), _read("forecast_7d.parquet")
    out = {}
    for d, first in ((b, False), (a, True)):
        if d is None:
            continue
        for code, g in d.groupby("code"):
            g = g.set_index("time").drop(columns="code").assign(seg="24h" if first else "7d")
            if first and code in out:
                rest = out[code][out[code].index > g.index.max()]
                g = pd.concat([g, rest])
            out[code] = g.sort_index()
    return out
