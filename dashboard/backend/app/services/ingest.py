"""Build the location hierarchy and the 15-minute load series from the TPCODL feeder load survey.

Hierarchy: TPCODL -> district -> division -> substation (feeder_master). The data has no coordinates
and no district column: districts come from the division name (an approximate mapping that an admin
can correct). Load (MW) = feeder kWh x multiplying factor x 4 / 1000, the same formula as load/load15.py.
Feeders that did not report in a block are filled in by their usual share (same feeder, month, hour),
so a block with share < 1 is ESTIMATED and is marked so in every chart.

The original files in data/statement_1 are only read, never changed. Output: var/series/<level>.parquet.
"""
import json
import math
import re

import numpy as np
import pandas as pd
from sqlalchemy import delete

from ..config import get_settings
from ..db import SessionLocal
from ..models import DataQuality, Dataset, Location
from .validate import CORRECT, REASONS, REJECT, RULES, classify_feeder_rows, location_status

LEVELS = ["tpcodl", "district", "division", "substation"]
# Division abbreviation -> district. APPROXIMATE (inferred from TPCODL division names); admin can correct.
DIVISION_DISTRICT = {
    "BCDD-01": "Khordha", "BCDD-02": "Khordha", "BED": "Khordha", "NED": "Puri",
    "KHD": "Khordha", "NYD": "Nayagarh", "PED": "Puri", "BAED": "Khordha",
    "CDD-1": "Cuttack", "CDD-2": "Cuttack", "SED": "Cuttack", "CED": "Cuttack", "AED": "Cuttack",
    "DED": "Dhenkanal", "ANED": "Angul", "TED": "Angul",
    "KED-01": "Kendrapara", "KED-02": "Kendrapara", "JED": "Jagatsinghpur", "PDP": "Jagatsinghpur",
}
COLS = ["METER_CODE", "INTERVAL_END_TIME", "Int-kWh-I", "VR", "VY", "VB"]
SOURCE = "TPCODL 11 kV feeder load survey (Odisha Energy Innovation Hackathon 2027, statement 1)"


def slug(s):
    return re.sub(r"[^A-Z0-9]+", "-", str(s).upper()).strip("-")


def district_code(name):
    return "D-" + name.upper()


def hierarchy(master: pd.DataFrame) -> pd.DataFrame:
    m = master.copy()
    m["district"] = m["division"].map(DIVISION_DISTRICT).fillna("Unmapped")
    m["sub_code"] = "S-" + m["division"].map(slug) + "-" + m["substation"].map(slug)
    m["div_code"] = "V-" + m["division"].map(slug)
    m["dist_code"] = m["district"].map(district_code)
    return m


def centroids():
    from pathlib import Path
    g = json.loads((Path(__file__).resolve().parent.parent / "resources" / "odisha_districts.geojson").read_text())
    out = {}
    for f in g["features"]:
        geom = f["geometry"]
        polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
        best, best_a = None, 0
        for p in polys:
            ring = np.array(p[0])
            x, y = ring[:, 0], ring[:, 1]
            a = 0.5 * np.sum(x[:-1] * y[1:] - x[1:] * y[:-1])
            if abs(a) > best_a:
                cx = np.sum((x[:-1] + x[1:]) * (x[:-1] * y[1:] - x[1:] * y[:-1])) / (6 * a)
                cy = np.sum((y[:-1] + y[1:]) * (x[:-1] * y[1:] - x[1:] * y[:-1])) / (6 * a)
                best, best_a = (float(cy), float(cx)), abs(a)
        out[f["properties"]["district"]] = best
    return out


def location_rows(m: pd.DataFrame):
    cen = centroids()
    note = "district inferred from the division name (approximate): admin can correct"
    rows = [dict(code="TPCODL", name="TPCODL (all feeders)", level="tpcodl", parent=None, district=None,
                 circle=None, n_feeders=len(m), lat=20.35, lon=85.6, coord_source="area centre")]
    for d, g in m.groupby("district"):
        c = cen.get(d)
        rows.append(dict(code=district_code(d), name=d, level="district", parent="TPCODL", district=d, circle=None,
                         n_feeders=len(g), lat=c[0] if c else None, lon=c[1] if c else None,
                         coord_source="district centroid" if c else "none", mapping_note=note))
    for (div, d, circ), g in m.groupby(["division", "district", "circle"]):
        rows.append(dict(code="V-" + slug(div), name=f"{div} division", level="division", parent=district_code(d),
                         district=d, circle=circ, n_feeders=len(g), mapping_note=note))
    for (code, sub, div, d, circ), g in m.groupby(["sub_code", "substation", "division", "district", "circle"]):
        rows.append(dict(code=code, name=sub.title(), level="substation", parent="V-" + slug(div), district=d,
                         circle=circ, n_feeders=len(g), mapping_note=note))
    return rows


def expected_weights(wf: pd.DataFrame, sub_of: pd.Series, later: set | None = None) -> pd.DataFrame:
    """Expected load per substation, month and hour = sum of the usual load of every feeder that should report.

    A feeder in a reporting GAP keeps its last weight, so the gap lowers the share (the block becomes estimated or
    missing) instead of silently lowering the total. A gap is an absence the feeder comes back from: later in the
    data, or in `later` (feeders known to exist after the data ends, e.g. the Oct 2026 test list, which holds meter
    codes only). A feeder that never returns was closed or replaced and is not counted (no double counting).
    Sep 2026: ~400 feeders stop after 1 Sep and are back in the Oct 2026 list.
    """
    wf = wf.groupby(["METER_CODE", "month", "hour"], observed=True)["w"].sum()
    months = pd.period_range(wf.index.get_level_values("month").min(), wf.index.get_level_values("month").max(), freq="M")
    g = wf.unstack("month").reindex(columns=months)
    filled = g.T.ffill(limit_area="inside").T                      # gaps the feeder comes back from
    if later:
        back = g.index.get_level_values("METER_CODE").isin(list(later))
        filled[back] = filled[back].T.ffill().T                     # trailing gap, feeder exists afterwards
    g = filled.stack(future_stack=True).dropna().rename("w").reset_index()
    g.columns = ["METER_CODE", "hour", "month", "w"]
    g["sub"] = g["METER_CODE"].map(sub_of)
    return g.groupby(["sub", "month", "hour"], observed=True)["w"].sum().rename("w_all").reset_index()


def later_meters(s1) -> set:
    """Meter codes listed after the data ends (hackathon test inputs: codes and times only, no values)."""
    out = set()
    for f in sorted((s1 / "test" / "feeder_load_survey").glob("*.parquet")):
        out |= set(pd.read_parquet(f, columns=["METER_CODE"])["METER_CODE"].unique())
    return out


def run(progress=print):
    s = get_settings()
    s1 = s.project_root / "data" / "statement_1"
    master = hierarchy(pd.read_parquet(s1 / "reference" / "feeder_master.parquet"))
    master = master.drop_duplicates("METER_CODE")
    known = set(master["METER_CODE"])
    mf = master.set_index("METER_CODE")["multiplying_factor"]
    sub_of = master.set_index("METER_CODE")["sub_code"]
    files = sorted((s1 / "train" / "feeder_load_survey").glob("*.parquet")) + \
        sorted((s1 / "val" / "feeder_load_survey").glob("*.parquet"))
    if not files:
        raise SystemExit(f"No feeder files found under {s1}")

    sub_parts, wall_parts, counts = [], [], []
    for f in files:
        d = pd.read_parquet(f, columns=COLS)
        d["time"] = pd.to_datetime(d.pop("INTERVAL_END_TIME")) - pd.Timedelta(minutes=15)
        d["mw"] = (d.pop("Int-kWh-I") * d["METER_CODE"].map(mf) * 4 / 1000).astype("float32")
        d["reason"] = classify_feeder_rows(d, known).values
        d["sub"] = d["METER_CODE"].map(sub_of).fillna("__unknown__")
        counts.append(d.groupby(["sub", "reason"]).size())
        lo, hi = RULES["phase_v_range"]
        v = d[["VR", "VY", "VB"]]
        v = v.where((v >= lo) & (v <= hi))
        d["v_kv"] = (v.mean(axis=1) * math.sqrt(3) / 1000).astype("float32")
        d["bad_v"] = v.isna().all(axis=1) & d[["VR", "VY", "VB"]].notna().any(axis=1)
        counts.append(d[d["bad_v"]].groupby("sub").size().rename("x").to_frame()
                      .assign(reason="bad_voltage").set_index("reason", append=True)["x"])
        ok = d[d["reason"] == "ok"].copy()
        ok["month"] = ok["time"].dt.to_period("M")
        ok["hour"] = ok["time"].dt.hour.astype("int8")
        w = ok.groupby(["METER_CODE", "month", "hour"], observed=True)["mw"].mean().rename("w")
        ok = ok.join(w, on=["METER_CODE", "month", "hour"])
        sub_parts.append(ok.groupby(["sub", "time"]).agg(mw_rep=("mw", "sum"), w_rep=("w", "sum"),
                                                         n=("mw", "size"), v_kv=("v_kv", "mean")))
        wall_parts.append(w.reset_index())
        progress(f"  {f.parent.parent.name}/{f.stem}: {len(d):,} rows, {int((d['reason'] != 'ok').sum()):,} flagged")
        del d, ok

    sub = pd.concat(sub_parts).reset_index()
    wall = expected_weights(pd.concat(wall_parts), sub_of, later_meters(s1))
    cnt = pd.concat(counts).groupby(level=[0, 1]).sum()
    t0, t1 = sub["time"].min(), sub["time"].max()
    n_blocks = int((t1 - t0) / pd.Timedelta(minutes=15)) + 1

    locs = location_rows(master)
    keymap = {
        "substation": dict(zip(master["sub_code"], master["sub_code"])),
        "division": dict(zip(master["sub_code"], master["div_code"])),
        "district": dict(zip(master["sub_code"], master["dist_code"])),
        "tpcodl": {c: "TPCODL" for c in master["sub_code"]},
    }
    block_stats = {}
    for level in LEVELS:
        km = keymap[level]
        a = sub.assign(code=sub["sub"].map(km)).groupby(["code", "time"]).agg(
            mw_rep=("mw_rep", "sum"), w_rep=("w_rep", "sum"), n=("n", "sum"), v_kv=("v_kv", "mean")).reset_index()
        wl = wall.assign(code=wall["sub"].map(km)).groupby(["code", "month", "hour"])["w_all"].sum()
        a["month"], a["hour"] = a["time"].dt.to_period("M"), a["time"].dt.hour.astype("int8")
        a = a.join(wl, on=["code", "month", "hour"])
        a["share"] = (a["w_rep"] / a["w_all"]).clip(upper=1.0)
        a["mw"] = a["mw_rep"] / a["share"]
        a.loc[a["share"] < RULES["block_min_share"], "mw"] = np.nan
        out = a[["code", "time", "mw", "share", "n", "v_kv"]].astype(
            {"mw": "float32", "share": "float32", "n": "int32", "v_kv": "float32"}).sort_values(["code", "time"])
        out.to_parquet(s.series_dir / f"{level}.parquet", index=False, row_group_size=40_000)
        sh = out.groupby("code")["share"]
        for code, g in sh:
            block_stats[code] = dict(full=int((g >= RULES["train_min_share"]).sum()),
                                     est=int(((g >= RULES["block_min_share"]) & (g < RULES["train_min_share"])).sum()),
                                     low=int((g < RULES["block_min_share"]).sum()))
        progress(f"  {level}: {out['code'].nunique()} locations, {len(out):,} rows")

    # ---- quality report per location
    cnt_sub = cnt.unstack(fill_value=0)
    loc_df = pd.DataFrame(locs)
    quality = []
    feeders_of = master.groupby("sub_code").size()
    for level in LEVELS:
        km = keymap[level]
        c = cnt_sub.drop(index="__unknown__", errors="ignore")
        c = c.groupby(c.index.map(km)).sum()
        nf = feeders_of.groupby(feeders_of.index.map(km)).sum()
        span = sub.assign(code=sub["sub"].map(km)).groupby("code")["time"].agg(["min", "max"])
        for code in loc_df.loc[loc_df["level"] == level, "code"]:
            r = c.loc[code] if code in c.index else pd.Series(dtype=float)
            total = int(sum(r.get(k, 0) for k in r.index if k != "bad_voltage"))
            rejected = int(sum(r.get(k, 0) for k in REJECT if k in r.index))
            corrected = int(r.get("spike", 0)) if "spike" in r.index else 0
            received = int(r.get("ok", 0)) + corrected
            expected = int(nf.get(code, 0)) * n_blocks
            feeder_pct = 100.0 * min(received / expected, 1.0) if expected else 0.0
            bs = block_stats.get(code, dict(full=0, est=0, low=0))
            # % complete = blocks with at least 85% of the usual feeder load reporting
            pct = 100.0 * bs["full"] / n_blocks
            reasons = {REASONS[k]: int(r[k]) for k in r.index if k != "ok" and r[k] > 0}
            reasons["feeder readings received %"] = round(feeder_pct, 1)
            reasons["blocks estimated (50-85% of feeders reporting)"] = bs["est"]
            reasons["blocks missing (< 50% reporting or none)"] = n_blocks - bs["full"] - bs["est"]
            corrected += bs["est"]
            quality.append(dict(location_code=code, pct_complete=round(pct, 2), rows_total=total,
                                rows_rejected=rejected, rows_corrected=corrected,
                                start=span.loc[code, "min"] if code in span.index else None,
                                end=span.loc[code, "max"] if code in span.index else None,
                                status=location_status(pct, total, rejected), reasons=reasons))

    unknown = cnt.loc["__unknown__"].to_dict() if "__unknown__" in cnt.index.get_level_values(0) else {}
    tot_rows = int(cnt.drop(index="bad_voltage", level=1, errors="ignore").sum())
    tot_rej = int(cnt[cnt.index.get_level_values(1).isin(REJECT)].sum())
    tot_cor = int(cnt[cnt.index.get_level_values(1).isin(CORRECT)].sum())
    save(locs, quality, dict(rows_total=tot_rows, rows_rejected=tot_rej, rows_corrected=tot_cor,
                             start=t0, end=t1, unknown_meter_rows=int(sum(unknown.values())), files=len(files)))
    from . import store
    store.clear_cache()
    progress(f"Done: {len(locs)} locations, data {t0} .. {t1} (IST block start)")


def save(locs, quality, summ):
    s = get_settings()
    with SessionLocal() as db:
        old = {l.code: l for l in db.query(Location).all()}
        for r in locs:
            loc = old.get(r["code"])
            if loc is None:
                db.add(Location(**r))
            else:                              # keep what an admin entered (capacity, coordinates)
                for k, v in r.items():
                    if k in ("capacity_mw",):
                        continue
                    if k in ("lat", "lon", "coord_source") and loc.coord_source == "admin":
                        continue
                    setattr(loc, k, v)
        base = db.query(Dataset).filter(Dataset.kind == "base").first()
        if base is None:
            base = Dataset(kind="base", name="TPCODL feeder load survey", source=SOURCE)
            db.add(base)
        base.original_path = str(s.project_root / "data" / "statement_1")
        base.clean_path = str(s.series_dir)
        base.rows_total, base.rows_rejected, base.rows_corrected = summ["rows_total"], summ["rows_rejected"], summ["rows_corrected"]
        base.start, base.end = summ["start"].to_pydatetime(), summ["end"].to_pydatetime()
        statuses = [q["status"] for q in quality]
        base.status = "valid" if statuses.count("rejected") == 0 and statuses.count("needs_review") == 0 else "needs_review"
        base.summary = {"unknown_meter_rows": summ["unknown_meter_rows"], "files": summ["files"],
                        "rules": {k: list(v) if isinstance(v, tuple) else v for k, v in RULES.items()},
                        "built_at": pd.Timestamp.now(tz="Asia/Kolkata").strftime("%Y-%m-%d %H:%M IST")}
        db.flush()
        db.execute(delete(DataQuality).where(DataQuality.dataset_id == base.id))
        for q in quality:
            q = dict(q)
            for k in ("start", "end"):
                q[k] = q[k].to_pydatetime() if q[k] is not None and not pd.isna(q[k]) else None
            db.add(DataQuality(dataset_id=base.id, **q))
        db.commit()
