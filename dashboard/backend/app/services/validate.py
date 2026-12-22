"""Dataset validation rules, shared by the base feeder data and by admin uploads.

Every row gets one reason code. Rows with a REJECT reason are never used. Rows with a CORRECT reason
are kept but their value is removed and estimated (and shown as estimated). Originals are never changed.
"""
import numpy as np
import pandas as pd

# Odisha bounding box (with a small margin) for coordinate checks
ODISHA_BOX = dict(lat=(17.7, 22.65), lon=(81.3, 87.6))

RULES = {
    "interval_minutes": 15,
    "feeder_max_mw": 30.0,          # an 11 kV feeder cannot carry more than this; above = impossible
    "spike_factor": 6.0,            # value > 6 x the feeder's usual 95th percentile (same month) = spike
    "spike_min_mw": 2.0,            # ... and above 2 MW (small feeders flicker a lot)
    "phase_v_range": (3000.0, 9000.0),   # 11 kV system: phase-to-neutral about 6,350 V
    "block_min_share": 0.5,         # a block with < 50% of the usual feeder load reporting = missing
    "train_min_share": 0.85,        # blocks below 85% are shown (marked estimated) but not used for training
    "status_valid_pct": 90.0,       # % complete needed for Valid
    "status_review_pct": 60.0,      # below this = Rejected
    "status_max_reject_pct": 2.0,   # more rejected rows than this = Needs review
}

REASONS = {
    "ok": "accepted",
    "unknown_location": "unknown meter / location name",
    "bad_timestamp": "timestamp missing or not on the 15-minute grid",
    "duplicate": "duplicate row (same location and time)",
    "missing_value": "load value missing",
    "not_numeric": "load is not a number",
    "negative": "negative load",
    "impossible": "impossible load (above the physical limit)",
    "spike": "sudden spike: removed and estimated",
    "bad_voltage": "voltage outside limits: voltage removed",
    "bad_coordinates": "coordinates outside Odisha",
}
REJECT = {"unknown_location", "bad_timestamp", "duplicate", "missing_value", "not_numeric", "negative",
          "impossible", "bad_coordinates"}
CORRECT = {"spike"}


def classify_feeder_rows(d: pd.DataFrame, known_meters: set) -> pd.Series:
    """d has METER_CODE, time (block start), mw. Returns a reason code per row (index aligned)."""
    reason = pd.Series("ok", index=d.index, dtype=object)
    t = d["time"]
    reason[t.isna() | (t.dt.second != 0) | (t.dt.minute % RULES["interval_minutes"] != 0)] = "bad_timestamp"
    reason[(reason == "ok") & ~d["METER_CODE"].isin(known_meters)] = "unknown_location"
    reason[(reason == "ok") & d.duplicated(["METER_CODE", "time"], keep="first")] = "duplicate"
    reason[(reason == "ok") & d["mw"].isna()] = "missing_value"
    reason[(reason == "ok") & (d["mw"] < 0)] = "negative"
    reason[(reason == "ok") & (d["mw"] > RULES["feeder_max_mw"])] = "impossible"
    ok = reason == "ok"
    if ok.any():
        month = t.dt.to_period("M")
        q95 = d.loc[ok, "mw"].groupby([d.loc[ok, "METER_CODE"], month[ok]]).quantile(0.95).rename("q95")
        key = pd.MultiIndex.from_arrays([d["METER_CODE"], month])
        q = pd.Series(q95.reindex(key).to_numpy(), index=d.index)
        spike = ok & (d["mw"] > RULES["spike_factor"] * q.clip(lower=0.05)) & (d["mw"] > RULES["spike_min_mw"])
        reason[spike] = "spike"
    return reason


def phase_voltage_ok(v: pd.Series) -> pd.Series:
    lo, hi = RULES["phase_v_range"]
    return v.between(lo, hi)


def location_status(pct_complete: float, rows_total: int, rows_rejected: int) -> str:
    rej_pct = 100 * rows_rejected / rows_total if rows_total else 100
    if rows_total == 0 or pct_complete < RULES["status_review_pct"]:
        return "rejected"
    if pct_complete < RULES["status_valid_pct"] or rej_pct > RULES["status_max_reject_pct"]:
        return "needs_review"
    return "valid"


# ---------------------------------------------------------------- uploads (generic table)
UPLOAD_REQUIRED = {"timestamp": "timestamp (IST)", "location": "location code or name", "load_mw": "load in MW"}
UPLOAD_OPTIONAL = {"voltage_kv": "line voltage in kV", "temperature_c": "temperature in °C",
                   "lat": "latitude", "lon": "longitude"}
ALIASES = {"time": "timestamp", "datetime": "timestamp", "date_time": "timestamp", "interval_start": "timestamp",
           "load": "load_mw", "mw": "load_mw", "load_mw": "load_mw", "demand_mw": "load_mw",
           "voltage": "voltage_kv", "kv": "voltage_kv", "temperature": "temperature_c", "temp": "temperature_c",
           "latitude": "lat", "longitude": "lon", "site": "location", "substation": "location", "feeder": "location"}


def normalise_columns(df: pd.DataFrame):
    cols = {}
    for c in df.columns:
        k = str(c).strip().lower().replace(" ", "_").replace("-", "_")
        cols[c] = ALIASES.get(k, k)
    return df.rename(columns=cols)


def validate_upload(df: pd.DataFrame, locations: dict, max_mw: float = 5000.0):
    """locations: lower-case code/name -> location code. Returns (clean, report dict, per-row reasons)."""
    errors = []
    df = normalise_columns(df)
    missing = [c for c in UPLOAD_REQUIRED if c not in df.columns]
    if missing:
        return None, {"fatal": True, "errors": [
            f"Missing required column(s): {', '.join(missing)}. Required: "
            + ", ".join(f"{k} ({v})" for k, v in UPLOAD_REQUIRED.items())]}, None
    out = pd.DataFrame(index=df.index)
    out["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce", dayfirst=False)
    if getattr(out["timestamp"].dt, "tz", None) is not None:
        out["timestamp"] = out["timestamp"].dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    raw_loc = df["location"].astype(str).str.strip()
    out["location_input"] = raw_loc
    out["location"] = raw_loc.str.lower().map(locations)
    num = pd.to_numeric(df["load_mw"], errors="coerce")
    out["load_mw"] = num
    for c in ("voltage_kv", "temperature_c", "lat", "lon"):
        out[c] = pd.to_numeric(df[c], errors="coerce") if c in df.columns else np.nan

    reason = pd.Series("ok", index=df.index, dtype=object)
    t = out["timestamp"]
    reason[t.isna() | (t.dt.second != 0) | (t.dt.minute % 15 != 0)] = "bad_timestamp"
    reason[(reason == "ok") & out["location"].isna()] = "unknown_location"
    reason[(reason == "ok") & df["load_mw"].isna()] = "missing_value"
    reason[(reason == "ok") & num.isna()] = "not_numeric"
    reason[(reason == "ok") & out.duplicated(["location", "timestamp"], keep="first")] = "duplicate"
    reason[(reason == "ok") & (num < 0)] = "negative"
    reason[(reason == "ok") & (num > max_mw)] = "impossible"
    has_xy = out["lat"].notna() | out["lon"].notna()
    bad_xy = has_xy & ~(out["lat"].between(*ODISHA_BOX["lat"]) & out["lon"].between(*ODISHA_BOX["lon"]))
    reason[(reason == "ok") & bad_xy] = "bad_coordinates"
    ok = reason == "ok"
    # spikes: more than 3x the location's median and a jump of > 3x from the previous value
    if ok.any():
        s = out[ok].sort_values(["location", "timestamp"])
        med = s.groupby("location")["load_mw"].transform("median")
        prev = s.groupby("location")["load_mw"].shift(1)
        spike = (s["load_mw"] > 3 * med.clip(lower=0.1)) & (s["load_mw"] > 3 * prev.clip(lower=0.1))
        reason[spike[spike].index] = "spike"
    vbad = out["voltage_kv"].notna() & ~out["voltage_kv"].between(5.0, 40.0)
    out.loc[vbad, "voltage_kv"] = np.nan

    # interval check per location: most common step must be 15 minutes
    good = out[reason.isin(["ok", "spike"])]
    for loc, g in good.groupby("location"):
        steps = g["timestamp"].sort_values().diff().dropna()
        if len(steps) and steps.mode().iloc[0] != pd.Timedelta(minutes=15):
            errors.append(f"{loc}: data interval is {steps.mode().iloc[0]}, but the dashboard uses 15-minute data. "
                          "Rows for this location were rejected.")
            reason[g.index] = "bad_timestamp"

    out["reason"] = reason
    out["estimated"] = reason == "spike"
    out.loc[out["estimated"], "load_mw"] = np.nan
    clean = out[reason.isin(["ok", "spike"])].copy()
    counts = reason.value_counts().to_dict()
    rep = {"fatal": False, "errors": errors, "rows_total": int(len(df)),
           "rows_rejected": int(reason.isin(REJECT).sum()), "rows_corrected": int((reason == "spike").sum()),
           "voltage_removed": int(vbad.sum()),
           "reasons": {REASONS[k]: int(v) for k, v in counts.items() if k != "ok"},
           "columns_found": list(df.columns)}
    return clean, rep, reason
