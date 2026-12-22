"""Comparison sheet: 2-4 items (locations, periods, models, or actual vs forecast).

Heat maps share one colour scale; difference maps (A minus each other item) use a diverging scale
centred on zero. Periods must have equal length and the same 15-minute interval.
"""
import io

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Location, ModelResult, User
from ..security import current_user
from ..services import forecast_store, store
from ..util import clean, num, parse_time, ts
from .data import DOW, _hdr

router = APIRouter(prefix="/api/compare", tags=["compare"])
SOURCES = ("actual", "forecast", *forecast_store.MODELS)


class Item(BaseModel):
    location: str = Field(max_length=80)
    start: str
    end: str
    source: str = "actual"           # actual | forecast (chosen model) | one of forecast_store.MODELS
    label: str | None = Field(default=None, max_length=80)


class SheetIn(BaseModel):
    items: list[Item]
    view: str = "weekday"            # weekday | date
    horizon: str = "24h"


def _model_series(code, col, horizon, start, end):
    parts = []
    bt = forecast_store.backtest(code, horizon)
    fc = forecast_store.forecast(code, horizon)
    if bt is not None:
        c = "best" if col == "forecast" else col
        if c in bt.columns:
            parts.append(bt[c])
    if fc is not None:
        c = "yhat" if col == "forecast" else col
        if c in fc.columns:
            parts.append(fc[c])
    if not parts:
        return None
    s = pd.concat(parts)
    s = s[~s.index.duplicated()].sort_index()
    idx = pd.date_range(start, end, freq="15min")
    return s.reindex(idx)


def _item_data(db, it: Item, view: str, horizon: str):
    loc = db.get(Location, it.location)
    if not loc:
        raise HTTPException(404, f"Unknown location '{it.location}'.")
    if it.source not in SOURCES:
        raise HTTPException(422, f"Source must be one of {', '.join(SOURCES)}.")
    start, end = parse_time(it.start, "start"), parse_time(it.end, "end")
    if end <= start:
        raise HTTPException(422, f"{loc.name}: the end must be after the start.")
    end = end.floor("15min")
    if end == end.normalize():                      # a date-only end means "to the end of that day"
        end = end + pd.Timedelta(hours=23, minutes=45)
    q = store.quality_of(it.location)["status"]
    if not store.usable(it.location):
        raise HTTPException(409, f"{loc.name}: data was Rejected by validation and cannot be compared.")
    actual = store.series(it.location, start, end)["mw"]
    if it.source == "actual":
        s = actual
    else:
        s = _model_series(it.location, it.source, horizon, start, end)
        if s is None or s.notna().sum() == 0:
            raise HTTPException(422, f"{loc.name}: no {it.source} values in {start:%d %b %Y} - {end:%d %b %Y}. "
                                "Model values exist for the test months (Aug-Sep 2026) and the forecast window.")
    h = s.resample("1h").mean()
    from .data import matrix
    m = matrix(h, view)
    pk_t = s.idxmax() if s.notna().any() else None
    avg, peak, mn = s.mean(), s.max(), s.min()
    if it.source == "actual":
        best = db.query(ModelResult).filter(ModelResult.location_code == it.location, ModelResult.horizon == horizon,
                                            ModelResult.is_best.is_(True)).first()
        mape, mape_note = (best.mape, f"chosen model ({best.model}), test months") if best else (None, "no model")
    else:
        both = pd.concat([actual, s], axis=1, keys=["y", "p"]).dropna()
        both = both[both["y"] > 0]
        mape = float((100 * (both["p"] - both["y"]).abs() / both["y"]).mean()) if len(both) else None
        mape_note = "against actual load in this period" if len(both) else "no actual load in this period"
    label = it.label or f"{loc.name} · {it.source} · {start:%d %b %Y}"
    return dict(label=label, location=it.location, name=loc.name, source=it.source, start=start, end=end,
                period=f"{start:%d %b %Y %H:%M} – {end:%d %b %Y %H:%M}", n_blocks=len(s),
                coverage_pct=100 * s.notna().mean(), avg_mw=avg, peak_mw=peak, peak_time=pk_t, min_mw=mn,
                load_factor_pct=100 * avg / peak if peak else None,
                capacity_used_pct=100 * peak / loc.capacity_mw if loc.capacity_mw and peak == peak else None,
                capacity_mw=loc.capacity_mw, mape_pct=mape, mape_note=mape_note, quality=q, matrix=m)


def build_sheet(db, body: SheetIn):
    if not 2 <= len(body.items) <= 4:
        raise HTTPException(422, "Compare 2 to 4 items.")
    if body.view not in ("weekday", "date"):
        raise HTTPException(422, "View must be weekday or date.")
    items = [_item_data(db, it, body.view, body.horizon) for it in body.items]
    lengths = {i["n_blocks"] for i in items}
    if len(lengths) > 1:
        detail = ", ".join(f"{i['label']}: {i['n_blocks'] / 96:.1f} days" for i in items)
        raise HTTPException(422, f"Periods must have equal length to be compared ({detail}).")
    warnings = []
    cov = [i["coverage_pct"] for i in items]
    if max(cov) - min(cov) > 5:
        warnings.append("Data coverage differs between items (" + ", ".join(
            f"{i['label']}: {i['coverage_pct']:.0f}%" for i in items) + "). Missing blocks are left out of averages.")
    for i in items:
        if i["quality"] == "needs_review":
            warnings.append(f"{i['label']}: this location's data quality is 'Needs review'.")
    vals = np.array([np.array(i["matrix"]["values"], dtype=float) for i in items], dtype=object)
    flat = np.concatenate([np.array(v, dtype=float).ravel() for v in vals])
    scale = dict(min=float(np.nanmin(flat)) if np.isfinite(flat).any() else 0.0,
                 max=float(np.nanmax(flat)) if np.isfinite(flat).any() else 1.0)
    diffs = []
    a = np.array(items[0]["matrix"]["values"], dtype=float)
    for it in items[1:]:
        b = np.array(it["matrix"]["values"], dtype=float)
        w = min(a.shape[1], b.shape[1])
        d = a[:, :w] - b[:, :w]
        cols = items[0]["matrix"]["columns"][:w] if body.view == "weekday" else [f"Day {k + 1}" for k in range(w)]
        diffs.append(dict(label=f"{items[0]['label']}  minus  {it['label']}", columns=cols, hours=list(range(24)),
                          values=[[num(x, 2) for x in row] for row in d]))
    dmax = max([np.nanmax(np.abs(np.array(d["values"], dtype=float))) for d in diffs if
                np.isfinite(np.array(d["values"], dtype=float)).any()] or [1.0])
    base = items[0]["avg_mw"]
    table = []
    for k, i in enumerate(items):
        diff = None if k == 0 or base is None or i["avg_mw"] is None else i["avg_mw"] - base
        table.append(dict(item=i["label"], location=i["name"], source=i["source"], period=i["period"],
                          avg_mw=i["avg_mw"], peak_mw=i["peak_mw"], peak_time=i["peak_time"], min_mw=i["min_mw"],
                          load_factor_pct=i["load_factor_pct"], capacity_used_pct=i["capacity_used_pct"],
                          mape_pct=i["mape_pct"], mape_note=i["mape_note"], diff_mw=diff,
                          diff_pct=100 * diff / base if diff is not None and base else None,
                          coverage_pct=i["coverage_pct"], quality=i["quality"]))
    return clean(dict(view=body.view, horizon=body.horizon, scale=scale, diff_scale=dict(min=-dmax, max=dmax),
                      items=[{k: v for k, v in i.items()} for i in items], diffs=diffs, table=table,
                      warnings=warnings, provenance=_hdr()))


@router.post("/sheet")
def sheet(body: SheetIn, _: User = Depends(current_user), db: Session = Depends(get_db)):
    return build_sheet(db, body)


# ---------------------------------------------------------------- exports
COLS = [("item", "Item"), ("location", "Location"), ("period", "Period"), ("avg_mw", "Average load (MW)"),
        ("peak_mw", "Peak load (MW)"), ("peak_time", "Peak time (IST)"), ("min_mw", "Minimum load (MW)"),
        ("load_factor_pct", "Load factor %"), ("capacity_used_pct", "Capacity used %"),
        ("mape_pct", "Forecast MAPE %"), ("diff_mw", "Difference (MW)"), ("diff_pct", "Difference %")]
NUMERIC = {"avg_mw", "peak_mw", "min_mw", "load_factor_pct", "capacity_used_pct", "mape_pct", "diff_mw", "diff_pct"}


def _ramp(v, lo, hi, colors=((247, 251, 255), (107, 174, 214), (8, 69, 148))):
    if v is None or lo is None or hi is None or hi == lo:
        return (255, 255, 255)
    t = min(max((v - lo) / (hi - lo), 0), 1)
    a, b = (colors[0], colors[1]) if t < 0.5 else (colors[1], colors[2])
    u = t * 2 if t < 0.5 else (t - 0.5) * 2
    return tuple(int(a[i] + (b[i] - a[i]) * u) for i in range(3))


def _div(v, m):
    if v is None:
        return (240, 240, 240)
    t = min(max(v / m, -1), 1) if m else 0
    return tuple(int(255 + ((178, 24, 43) if t > 0 else (33, 102, 172))[i] * abs(t) - 255 * abs(t)) for i in range(3))


def _hex(c):
    return "#%02x%02x%02x" % c


def _text_on(c):
    return "#ffffff" if (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) < 140 else "#111111"


@router.post("/sheet/export")
def export(body: SheetIn, format: str = "xlsx", _: User = Depends(current_user), db: Session = Depends(get_db)):
    sh = build_sheet(db, body)
    if format == "xlsx":
        return _xlsx(sh)
    if format == "pdf":
        return _pdf(sh)
    raise HTTPException(422, "Format must be xlsx or pdf.")


def _xlsx(sh):
    import xlsxwriter
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    hdr = wb.add_format({"bold": True, "bg_color": "#1f2937", "font_color": "#ffffff", "border": 1, "text_wrap": True})
    wrap = wb.add_format({"text_wrap": True, "border": 1, "valign": "top"})
    numf = wb.add_format({"num_format": "#,##0.0", "border": 1})
    ws = wb.add_worksheet("Comparison")
    ws.write(0, 0, "Odisha Grid Forecasting System: comparison sheet", wb.add_format({"bold": True, "font_size": 14}))
    ws.write(1, 0, f"Source: {sh['provenance']['source']}. Times in IST. Heat-map colours: one shared scale.")
    for w in sh["warnings"]:
        ws.write(2 + sh["warnings"].index(w), 0, "Warning: " + w)
    r0 = 3 + len(sh["warnings"])
    for c, (_, label) in enumerate(COLS):
        ws.write(r0, c, label, hdr)
    ws.set_column(0, 2, 30)
    ws.set_column(3, len(COLS), 14)
    for r, row in enumerate(sh["table"], start=r0 + 1):
        for c, (k, _) in enumerate(COLS):
            v = row.get(k)
            ws.write(r, c, v, numf) if k in NUMERIC and v is not None else ws.write(r, c, v if v is not None else "—", wrap)
    for c, (k, _) in enumerate(COLS):
        if k in NUMERIC:
            rng = xlsxwriter.utility.xl_range(r0 + 1, c, r0 + len(sh["table"]), c)
            if k in ("diff_mw", "diff_pct"):
                ws.conditional_format(rng, {"type": "3_color_scale", "min_color": "#2166ac", "mid_type": "num",
                                            "mid_value": 0, "mid_color": "#f7f7f7", "max_color": "#b2182b"})
            else:
                ws.conditional_format(rng, {"type": "3_color_scale", "min_color": "#f7fbff", "mid_color": "#9ecae1",
                                            "max_color": "#4292c6"})
    lo, hi = sh["scale"]["min"], sh["scale"]["max"]

    def heat(ws, r, title, m, cols, scale, diverging=False):
        ws.write(r, 0, title, wb.add_format({"bold": True}))
        ws.write(r + 1, 0, "Hour (IST)", hdr)
        for j, c in enumerate(cols):
            ws.write(r + 1, j + 1, str(c), hdr)
        for i, row in enumerate(m):
            ws.write(r + 2 + i, 0, f"{i:02d}:00", hdr)
            for j, v in enumerate(row):
                ws.write(r + 2 + i, j + 1, v if v is not None else "")
        rng = xlsxwriter.utility.xl_range(r + 2, 1, r + 25, len(cols))
        if diverging:
            ws.conditional_format(rng, {"type": "3_color_scale", "min_type": "num", "min_value": scale[0],
                                        "min_color": "#2166ac", "mid_type": "num", "mid_value": 0, "mid_color": "#f7f7f7",
                                        "max_type": "num", "max_value": scale[1], "max_color": "#b2182b"})
        else:
            ws.conditional_format(rng, {"type": "3_color_scale", "min_type": "num", "min_value": scale[0],
                                        "min_color": "#f7fbff", "mid_type": "percentile", "mid_value": 50,
                                        "mid_color": "#6baed6", "max_type": "num", "max_value": scale[1],
                                        "max_color": "#08306b"})
        return r + 28
    hs = wb.add_worksheet("Heat maps")
    r = 0
    for it in sh["items"]:
        r = heat(hs, r, f"{it['label']} (MW)", it["matrix"]["values"], it["matrix"]["columns"], (lo, hi))
    for d in sh["diffs"]:
        r = heat(hs, r, f"{d['label']} (MW)", d["values"], d["columns"],
                 (sh["diff_scale"]["min"], sh["diff_scale"]["max"]), diverging=True)
    wb.close()
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": 'attachment; filename="comparison.xlsx"'})


def _pdf(sh):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=10 * mm, rightMargin=10 * mm,
                            topMargin=10 * mm, bottomMargin=10 * mm, title="Comparison sheet")
    st = getSampleStyleSheet()
    small = st["BodyText"].clone("small", fontSize=7, leading=8)
    el = [Paragraph("Odisha Grid Forecasting System: comparison sheet", st["Title"]),
          Paragraph(f"Source: {sh['provenance']['source']}. Times in IST. Forecast run: "
                    f"{sh['provenance'].get('forecast_run') or '—'}.", small)]
    for w in sh["warnings"]:
        el.append(Paragraph("<b>Warning:</b> " + w, small))
    el.append(Spacer(1, 4 * mm))
    data = [[Paragraph(f"<b>{l}</b>", small) for _, l in COLS]]
    rng = {k: ([r[k] for r in sh["table"] if r.get(k) is not None]) for k in NUMERIC}
    style = [("GRID", (0, 0), (-1, -1), 0.3, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")),
             ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("VALIGN", (0, 0), (-1, -1), "TOP")]
    for r, row in enumerate(sh["table"], start=1):
        line = []
        for c, (k, _) in enumerate(COLS):
            v = row.get(k)
            if k in NUMERIC and v is not None:
                vals = rng[k]
                col = _div(v, max(abs(x) for x in vals) or 1) if k.startswith("diff") else _ramp(v, min(vals), max(vals))
                style.append(("BACKGROUND", (c, r), (c, r), colors.HexColor(_hex(col))))
                style.append(("TEXTCOLOR", (c, r), (c, r), colors.HexColor(_text_on(col))))
                line.append(f"{v:,.1f}")
            else:
                line.append(Paragraph(str(v) if v is not None else "—", small))
        data.append(line)
    t = Table(data, repeatRows=1)
    t.setStyle(TableStyle(style + [("FONTSIZE", (0, 0), (-1, -1), 7)]))
    el += [t, PageBreak()]
    lo, hi = sh["scale"]["min"], sh["scale"]["max"]

    def heat(title, m, cols, colour):
        el.append(Paragraph(f"<b>{title}</b>", small))
        cols = [str(c)[5:] if len(str(c)) == 10 else str(c) for c in cols][:31]
        rows = [["h"] + cols]
        sty = [("FONTSIZE", (0, 0), (-1, -1), 5), ("GRID", (0, 0), (-1, -1), 0.1, colors.white),
               ("ALIGN", (0, 0), (-1, -1), "CENTER")]
        for i, row in enumerate(m):
            rows.append([f"{i:02d}"] + [f"{v:.0f}" if v is not None else "" for v in row[:31]])
            for j, v in enumerate(row[:31]):
                c = colour(v)
                sty += [("BACKGROUND", (j + 1, i + 1), (j + 1, i + 1), colors.HexColor(_hex(c))),
                        ("TEXTCOLOR", (j + 1, i + 1), (j + 1, i + 1), colors.HexColor(_text_on(c)))]
        tb = Table(rows, rowHeights=6)
        tb.setStyle(TableStyle(sty))
        el.extend([tb, Spacer(1, 3 * mm)])
    for it in sh["items"]:
        heat(f"{it['label']} (MW, shared scale {lo:,.0f}–{hi:,.0f})", it["matrix"]["values"], it["matrix"]["columns"],
             lambda v: _ramp(v, lo, hi, ((247, 251, 255), (107, 174, 214), (8, 48, 107))) if v is not None else (238, 238, 238))
    dm = sh["diff_scale"]["max"]
    for d in sh["diffs"]:
        heat(f"{d['label']} (MW, blue = lower, red = higher, centred on 0)", d["values"], d["columns"], lambda v: _div(v, dm))
    doc.build(el)
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/pdf",
                             headers={"Content-Disposition": 'attachment; filename="comparison.pdf"'})


__all__ = ["DOW", "ts"]
