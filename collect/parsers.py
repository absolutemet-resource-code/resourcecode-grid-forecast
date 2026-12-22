"""Turn collected files into searchable text and tidy tables.

Tables are written to data/collected/tables/ and grow with every new file (duplicates removed):
- imd_station_obs.csv    daily station max/min temperature, RH and rain (IMD MC Bhubaneswar temprain.pdf)
- sldc_daily.csv         daily Odisha peak demand, generation, import, frequency, reservoir levels (SLDC)
- cyclone_tracks.csv     tracks of cyclones/depressions that came within 600 km of Odisha (IBTrACS)
Every PDF also gets a .txt copy next to it, so the whole archive can be searched.
"""
import math
import re
from pathlib import Path

import pandas as pd

from common.config import ROOT

TABLES = ROOT / "data" / "collected" / "tables"
ODISHA_CENTRE = (20.5, 84.5)


def parse(source, path):
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        text = pdf_text(path)
        path.with_suffix(".txt").write_text(text, encoding="utf-8")
    kind = source.get("parser", "text")
    if kind == "imd_temprain":
        n = imd_temprain(path.with_suffix(".txt").read_text(encoding="utf-8"), path.name)
        print(f"    station obs: {n} rows")
    elif kind == "sldc_grid_status":
        sldc_grid_status(path)
    elif kind == "ibtracs":
        n = ibtracs(path)
        print(f"    cyclone tracks: {n} storms near Odisha")


def pdf_text(path):
    from pypdf import PdfReader
    reader = PdfReader(str(path))
    return "\n\n".join((page.extract_text() or "") for page in reader.pages)


def append_table(name, new_rows, key):
    """Add rows to a CSV table, keeping only the newest row for each key."""
    TABLES.mkdir(parents=True, exist_ok=True)
    out = TABLES / name
    new = pd.DataFrame(new_rows)
    if out.exists():
        new = pd.concat([pd.read_csv(out, dtype=str), new.astype(str)], ignore_index=True)
    new = new.drop_duplicates(subset=key, keep="last").sort_values(key)
    new.to_csv(out, index=False)
    return len(new_rows)


# ---------------------------------------------------------------- IMD station table
def number(token):
    """'24.2' -> 24.2; '-' or 'NA' -> None; 'TR'/'TRACE' -> 0.0 (trace rain)."""
    t = token.strip().upper()
    if t in ("TR", "TRACE"):
        return 0.0
    try:
        return float(t)
    except ValueError:
        return None


def imd_temprain(text, file_name):
    m = re.search(r"Date\s*[–-]\s*(\d{2})\.(\d{2})\.(\d{4})", text)
    if not m:
        raise ValueError("no date found")
    obs_date = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    rows = []
    for line in text.splitlines():
        # e.g. "BALESHWAR /बालासोर/ବାଲେଶ୍ୱର 24.2 11.6 74 0.0"
        m = re.match(r"^\s*([A-Z][A-Z .]+?)\s*/.*\s(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s*$", line)
        if not m:
            continue
        name, tmax, tmin, rh, rain = m.groups()
        values = [number(v) for v in (tmax, tmin, rh, rain)]
        if all(v is None for v in values) and not all(v.strip() == "-" for v in (tmax, tmin, rh, rain)):
            continue                     # not a data line
        rows.append({"obs_date": obs_date, "station": name.strip().title(),
                     "tmax_previous_day_c": values[0], "tmin_c": values[1], "rh_0830_pct": values[2],
                     "rain_24h_mm": values[3], "trace_rain": rain.strip().upper() in ("TR", "TRACE"),
                     "source_file": file_name})
    if not rows:
        raise ValueError("no station rows found")
    return append_table("imd_station_obs.csv", rows, ["obs_date", "station"])


# ---------------------------------------------------------------- SLDC grid status
SLDC_LABELS = [  # (words in the label, column name)
    ("demand on dt", "peak_demand_mw"), ("frequency", "frequency_hz"), ("total hydro", "hydro_gen_mw"),
    ("total thermal", "thermal_gen_mw"), ("import from c", "import_central_mw"),
    ("net isgs", "isgs_drawal_mw"), ("isgs schedule", "isgs_schedule_mw"), ("under", "over_under_drawal_mw"),
]
RESERVOIRS = {"burla": "hirakud_burla", "balimela": "balimela", "rengali": "rengali",
              "u.kolab": "upper_kolab", "u.indravati": "upper_indravati", "machkund": "machkund"}


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def sldc_grid_status(path):
    """Read one daily Grid Status workbook. The layout has changed over the years, so we search
    for labels instead of using fixed cells, and leave a value empty if its label is not found."""
    m = re.search(r"(\d{4}-\d{2}-\d{2})", path.name)
    row = {"report_date": m.group(1) if m else "", "source_file": path.name}
    if path.suffix.lower() == ".xls":
        import xlrd
        book = xlrd.open_workbook(str(path))
        sheet = book.sheet_by_index(0)
        grid = [[sheet.cell_value(r, c) or None for c in range(sheet.ncols)] for r in range(sheet.nrows)]
    else:
        import openpyxl
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
        grid = [list(r) for r in wb.worksheets[0].iter_rows(values_only=True)]

    morning_col = None
    for r in grid:
        for c, v in enumerate(r):
            if isinstance(v, str) and "morning" in v.lower() and "peak" in v.lower():
                morning_col = c
    for r in grid:
        cells = list(enumerate(r))
        for c, v in cells:
            if not isinstance(v, str):
                continue
            low = " ".join(v.lower().split())
            # Peak-hour blocks: label, then the first number to its right.
            for words, col in SLDC_LABELS:
                if words in low:
                    value = next((x for cc, x in cells if cc > c and is_number(x)), None)
                    part = "morning" if morning_col is not None and c >= morning_col else "evening"
                    row.setdefault(f"{part}_{col}", value)
                    break
            if "instantaneous peak" in low:
                row.setdefault("instantaneous_peak_mw", next((x for cc, x in cells if cc > c and is_number(x)), None))
            # Reservoir levels: unit cell ("ft"/"mt") followed by the level.
            for key, name in RESERVOIRS.items():
                if key in low.replace(" ", ""):
                    for cc, x in cells:
                        if isinstance(x, str) and x.strip().lower() in ("ft", "mt", "m"):
                            level = next((y for c2, y in cells if c2 > cc and is_number(y)), None)
                            row.setdefault(f"level_{name}", level)
                            row.setdefault(f"level_{name}_unit", x.strip().lower())
    found = sum(1 for k in row if k.endswith("_mw"))
    print(f"    sldc {row['report_date']}: {found} power values, "
          f"evening peak {row.get('evening_peak_demand_mw')} MW")
    append_table("sldc_daily.csv", [row], ["report_date"])


# ---------------------------------------------------------------- cyclone tracks
def km_between(lat1, lon1, lat2, lon2):
    p = math.pi / 180
    a = (math.sin((lat2 - lat1) * p / 2) ** 2 +
         math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2)
    return 12742 * math.asin(math.sqrt(a))


def ibtracs(path, near_km=600, since_year=1990):
    cols = ["SID", "SEASON", "NAME", "ISO_TIME", "NATURE", "LAT", "LON", "WMO_WIND", "WMO_PRES",
            "NEWDELHI_GRADE", "NEWDELHI_WIND", "NEWDELHI_PRES", "DIST2LAND", "LANDFALL"]
    df = pd.read_csv(path, skiprows=[1], usecols=lambda c: c in cols, low_memory=False, keep_default_na=False)
    df["SEASON"] = pd.to_numeric(df["SEASON"], errors="coerce")
    df = df[df["SEASON"] >= since_year].copy()
    df["LAT"] = pd.to_numeric(df["LAT"], errors="coerce")
    df["LON"] = pd.to_numeric(df["LON"], errors="coerce")
    df["dist_to_odisha_km"] = [km_between(a, b, *ODISHA_CENTRE) for a, b in zip(df["LAT"], df["LON"])]
    near = df.groupby("SID")["dist_to_odisha_km"].transform("min") <= near_km
    df = df[near]
    TABLES.mkdir(parents=True, exist_ok=True)
    df.to_csv(TABLES / "cyclone_tracks.csv", index=False)
    return df["SID"].nunique()
