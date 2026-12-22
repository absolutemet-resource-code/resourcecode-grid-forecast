"""JSON helpers: NaN -> null, timestamps -> 'YYYY-MM-DDTHH:MM' (IST, no zone marker)."""
import math
from datetime import date, datetime

import numpy as np
import pandas as pd
from fastapi import HTTPException


def ts(t):
    if t is None or (isinstance(t, float) and math.isnan(t)) or t is pd.NaT:
        return None
    try:
        if pd.isna(t):
            return None
    except (TypeError, ValueError):
        pass
    return pd.Timestamp(t).strftime("%Y-%m-%dT%H:%M")


def num(v, nd=2):
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if not math.isfinite(f) else round(f, nd)


def clean(o):
    """Recursively make an object JSON-safe."""
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (pd.Timestamp, datetime)):
        return ts(o)
    if isinstance(o, date):
        return o.isoformat()
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (float, np.floating)):
        return num(o, 3)
    return o


def parse_time(v, name="time"):
    if v in (None, ""):
        return None
    try:
        return pd.Timestamp(v)
    except Exception:
        raise HTTPException(422, f"{name}: '{v}' is not a valid date/time (use YYYY-MM-DD or YYYY-MM-DDTHH:MM).")


def ist_label(t):
    return None if t is None else pd.Timestamp(t).strftime("%d %b %Y %H:%M IST")
