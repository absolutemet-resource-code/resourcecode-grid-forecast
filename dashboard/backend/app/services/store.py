"""Read 15-minute series for any location (base data + validated uploads), with quality flags."""
import threading
from functools import lru_cache

import numpy as np
import pandas as pd

from ..config import get_settings
from ..db import SessionLocal
from ..models import Dataset, DataQuality
from .validate import RULES

_lock = threading.Lock()
EST_SHARE = RULES["train_min_share"]   # < 85% of the usual feeder load reporting = "estimated" (same rule as % complete)


def level_of(code: str) -> str:
    if code == "TPCODL":
        return "tpcodl"
    return {"D-": "district", "V-": "division", "S-": "substation"}.get(code[:2], "substation")


@lru_cache(maxsize=4)
def _level_frame(level: str) -> pd.DataFrame:
    f = get_settings().series_dir / f"{level}.parquet"
    if not f.exists():
        return pd.DataFrame(columns=["code", "time", "mw", "share", "n", "v_kv"])
    d = pd.read_parquet(f)
    d["code"] = d["code"].astype("category")
    return d


@lru_cache(maxsize=1)
def _uploads() -> pd.DataFrame:
    files = sorted((get_settings().upload_dir / "clean").glob("*.parquet"))
    if not files:
        return pd.DataFrame(columns=["location", "timestamp", "load_mw", "voltage_kv", "estimated", "dataset_id"])
    return pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)


@lru_cache(maxsize=4)
def _groups(level: str) -> dict:
    d = _level_frame(level)
    return {str(k): g.set_index("time")[["mw", "share", "n", "v_kv"]].astype(float)
            for k, g in d.groupby("code", observed=True)}


def clear_cache():
    with _lock:
        _groups.cache_clear()
        _level_frame.cache_clear()
        _uploads.cache_clear()
        quality_map.cache_clear()
        data_range.cache_clear()


def _raw(code: str) -> pd.DataFrame:
    g = _groups(level_of(code)).get(code)
    d = g.copy() if g is not None else pd.DataFrame(columns=["mw", "share", "n", "v_kv"], dtype=float,
                                                    index=pd.DatetimeIndex([], name="time"))
    d["source"] = "base"
    up = _uploads()
    u = up[up["location"] == code]
    if len(u):
        u = u.set_index("timestamp")
        add = pd.DataFrame({"mw": u["load_mw"].astype(float),
                            "share": np.where(u["estimated"], 0.0, 1.0),
                            "n": 1.0, "v_kv": u["voltage_kv"].astype(float),
                            "source": "upload #" + u["dataset_id"].astype(str)})
        add = add[~add.index.isin(d.index)]
        d = pd.concat([d, add]).sort_index()
    return d


def series(code: str, start=None, end=None) -> pd.DataFrame:
    """Full 15-minute grid between start and end (IST). Columns: mw, share, n, v_kv, source, est, missing."""
    d = _raw(code)
    t0, t1 = data_range()
    if t0 is None:
        return pd.DataFrame(columns=["mw", "share", "n", "v_kv", "source", "est", "missing"])
    if len(d):
        t0, t1 = min(t0, d.index.min()), max(t1, d.index.max())
    start = pd.Timestamp(start) if start is not None else t0
    end = pd.Timestamp(end) if end is not None else t1
    idx = pd.date_range(start.floor("15min"), end.floor("15min"), freq="15min")
    d = d.reindex(idx)
    d.index.name = "time"
    d["missing"] = d["mw"].isna()
    d["est"] = ~d["missing"] & (d["share"] < EST_SHARE)
    d["source"] = d["source"].fillna("none")
    return d


def latest_time(code: str):
    d = _raw(code)
    d = d[d["mw"].notna()]
    return d.index.max() if len(d) else None


def level_matrix(codes, start, end, agg="1h") -> pd.DataFrame:
    """time x code table of MW, resampled (mean) to agg. Missing stays NaN."""
    cols = {}
    for c in codes:
        s = series(c, start, end)["mw"]
        cols[c] = s.resample(agg).mean() if agg != "15min" else s
    return pd.DataFrame(cols)


@lru_cache(maxsize=1)
def data_range():
    d = _level_frame("tpcodl")
    if not len(d):
        return None, None
    v = d[d["mw"].notna()]["time"]
    return v.min(), v.max()


@lru_cache(maxsize=1)
def quality_map() -> dict:
    """location code -> quality dict of the base dataset (status, pct_complete, ...)."""
    with SessionLocal() as db:
        base = db.query(Dataset).filter(Dataset.kind == "base").first()
        if not base:
            return {}
        rows = db.query(DataQuality).filter(DataQuality.dataset_id == base.id).all()
        out = {r.location_code: dict(status=r.status, pct_complete=r.pct_complete, rows_rejected=r.rows_rejected,
                                     rows_corrected=r.rows_corrected) for r in rows}
        out["_meta"] = dict(source=base.source, updated=base.summary.get("built_at"),
                            start=str(base.start), end=str(base.end))
        return out


def quality_of(code: str) -> dict:
    q = quality_map()
    return q.get(code, {"status": "no_data", "pct_complete": 0.0})


def provenance(code: str | None = None) -> dict:
    """Source, last update and quality status, shown on every chart."""
    q = quality_map()
    meta = q.get("_meta", {})
    out = {"source": meta.get("source", "no data loaded"), "updated": meta.get("updated"),
           "train_min_share": RULES["train_min_share"]}
    if code:
        out["quality"] = quality_of(code)["status"]
        up = _uploads()
        if len(up) and (up["location"] == code).any():
            out["source"] += " + admin uploads"
    return out


def usable(code: str) -> bool:
    """Rejected data is never used for charts or training."""
    return quality_of(code)["status"] not in ("rejected", "no_data") or code in set(_uploads()["location"])
