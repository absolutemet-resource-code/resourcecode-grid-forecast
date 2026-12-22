"""Admin upload of CSV / Excel load data: validate, preview, then commit.

The uploaded file is kept unchanged in var/uploads/original; cleaned rows go to var/uploads/clean.
Rows for timestamps that the base data already has are rejected (the base data is never overwritten).
"""
import io
import json
import secrets

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..models import DataQuality, Dataset, Location, User
from ..security import audit, require
from ..services import store
from ..services.validate import REASONS, UPLOAD_OPTIONAL, UPLOAD_REQUIRED, location_status, validate_upload
from ..util import clean

router = APIRouter(prefix="/api/upload", tags=["upload"])
ALLOWED = {".csv": "csv", ".xlsx": "excel", ".xls": "excel"}


def _dirs():
    base = get_settings().upload_dir
    for d in ("original", "pending", "clean"):
        (base / d).mkdir(parents=True, exist_ok=True)
    return base


@router.get("/schema")
def schema(_: User = Depends(require("admin"))):
    return {"required": UPLOAD_REQUIRED, "optional": UPLOAD_OPTIONAL, "interval": "15 minutes",
            "time_zone": "IST (no zone marker) or ISO time with a zone", "example": [
                {"timestamp": "2026-10-01 00:00", "location": "D-KHORDHA", "load_mw": 312.4, "voltage_kv": 10.8}]}


@router.post("/preview")
async def preview(request: Request, file: UploadFile = File(...), admin: User = Depends(require("admin")),
                  db: Session = Depends(get_db)):
    s = get_settings()
    name = file.filename or "upload"
    ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in ALLOWED:
        raise HTTPException(422, "Upload a .csv, .xlsx or .xls file.")
    raw = await file.read(s.max_upload_mb * 1024 * 1024 + 1)
    if len(raw) > s.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"The file is larger than {s.max_upload_mb} MB.")
    try:
        df = pd.read_csv(io.BytesIO(raw)) if ALLOWED[ext] == "csv" else pd.read_excel(io.BytesIO(raw))
    except Exception as e:
        raise HTTPException(422, f"The file could not be read: {e}")
    if df.empty:
        raise HTTPException(422, "The file has no rows.")
    locs = {}
    for l in db.query(Location).all():
        locs[l.code.lower()] = l.code
        locs.setdefault(l.name.lower(), l.code)
    clean_df, rep, reason = validate_upload(df, locs)
    if rep.get("fatal"):
        return clean({"ok": False, **rep})
    # rows that overlap the base data are rejected
    base_overlap = 0
    keep = []
    for code, g in clean_df.groupby("location"):
        base = store.series(code, g["timestamp"].min(), g["timestamp"].max())
        have = base.index[(base["source"] == "base") & base["mw"].notna()]
        ov = g["timestamp"].isin(have)
        base_overlap += int(ov.sum())
        reason.loc[g.index[ov]] = "overlap"
        keep.append(g[~ov])
    clean_df = pd.concat(keep) if keep else clean_df.iloc[0:0]
    if base_overlap:
        rep["reasons"]["overlaps existing data (base data is not overwritten)"] = base_overlap
        rep["rows_rejected"] += base_overlap
    # fill spike rows by time interpolation inside each location
    parts = []
    for code, g in clean_df.sort_values(["location", "timestamp"]).groupby("location"):
        g = g.set_index("timestamp")
        g["load_mw"] = g["load_mw"].interpolate("time", limit_direction="both")
        parts.append(g.reset_index())
    clean_df = pd.concat(parts) if parts else clean_df
    token = secrets.token_urlsafe(16)
    d = _dirs()
    (d / "original" / f"{token}{ext}").write_bytes(raw)
    clean_df.to_parquet(d / "pending" / f"{token}.parquet", index=False)
    (d / "pending" / f"{token}.json").write_text(json.dumps(clean({**rep, "file": name, "ext": ext})))
    sample = df.head(20).copy()
    sample.insert(0, "_check", [REASONS.get(r, "overlaps existing data") if r != "ok" else "OK" for r in reason.head(20)])
    per_loc = clean_df.groupby("location").agg(rows=("load_mw", "size"), start=("timestamp", "min"),
                                               end=("timestamp", "max")).reset_index().to_dict("records") if len(clean_df) else []
    audit(db, "upload_previewed", request, admin, target=name, rows=rep["rows_total"], rejected=rep["rows_rejected"])
    return clean({"ok": True, "token": token, "file": name, **rep, "rows_accepted": int(len(clean_df)),
                  "preview_columns": list(sample.columns), "preview": sample.astype(object).where(sample.notna(), None).values.tolist(),
                  "locations": per_loc})


class CommitIn(BaseModel):
    token: str = Field(max_length=64)
    name: str = Field(default="", max_length=200)


@router.post("/commit")
def commit(body: CommitIn, request: Request, admin: User = Depends(require("admin")), db: Session = Depends(get_db)):
    d = _dirs()
    if not body.token.replace("-", "").replace("_", "").isalnum():
        raise HTTPException(400, "Bad token.")
    pend, meta_f = d / "pending" / f"{body.token}.parquet", d / "pending" / f"{body.token}.json"
    if not pend.exists():
        raise HTTPException(404, "This preview has expired. Upload the file again.")
    rep = json.loads(meta_f.read_text())
    df = pd.read_parquet(pend)
    if df.empty:
        raise HTTPException(422, "No valid rows to save.")
    ds = Dataset(name=body.name or rep["file"], source=f"Admin upload: {rep['file']}", kind="upload",
                 uploaded_by=admin.email, original_path=str(d / "original" / f"{body.token}{rep['ext']}"),
                 rows_total=rep["rows_total"], rows_rejected=rep["rows_rejected"], rows_corrected=rep["rows_corrected"],
                 start=df["timestamp"].min().to_pydatetime(), end=df["timestamp"].max().to_pydatetime(),
                 summary={"reasons": rep["reasons"], "errors": rep["errors"]})
    db.add(ds)
    db.flush()
    out = d / "clean" / f"{ds.id}.parquet"
    df.assign(dataset_id=ds.id)[["location", "timestamp", "load_mw", "voltage_kv", "estimated", "dataset_id"]].to_parquet(out, index=False)
    ds.clean_path = str(out)
    statuses = []
    for code, g in df.groupby("location"):
        n_exp = int((g["timestamp"].max() - g["timestamp"].min()) / pd.Timedelta(minutes=15)) + 1
        pct = 100 * len(g) / n_exp
        st = location_status(pct, len(g), 0)
        statuses.append(st)
        db.add(DataQuality(dataset_id=ds.id, location_code=code, pct_complete=round(pct, 2), rows_total=int(len(g)),
                           rows_rejected=0, rows_corrected=int(g["estimated"].sum()),
                           start=g["timestamp"].min().to_pydatetime(), end=g["timestamp"].max().to_pydatetime(),
                           status=st, reasons={"estimated (spike replaced)": int(g["estimated"].sum())}))
    rej_pct = 100 * rep["rows_rejected"] / max(rep["rows_total"], 1)
    ds.status = "rejected" if "rejected" in statuses and len(set(statuses)) == 1 else \
        "needs_review" if "needs_review" in statuses or "rejected" in statuses or rej_pct > 2 else "valid"
    if ds.status == "rejected":
        out.unlink(missing_ok=True)           # rejected data is never used
        ds.clean_path = ""
    db.commit()
    pend.unlink(missing_ok=True)
    meta_f.unlink(missing_ok=True)
    store.clear_cache()
    audit(db, "upload_committed", request, admin, target=ds.name, dataset=ds.id, rows=int(len(df)), status=ds.status)
    return clean({"dataset_id": ds.id, "status": ds.status, "rows_saved": int(len(df)) if ds.status != "rejected" else 0,
                  "message": "Saved. Re-run 'train' on the Operations page to use it in forecasts."
                  if ds.status != "rejected" else "Rejected by validation: the data was not saved for use."})


__all__ = ["np"]
