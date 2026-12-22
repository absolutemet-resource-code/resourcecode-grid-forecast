"""Weekly digest of what IMD and SLDC published for Odisha in the last 7 days.

Writes reports/weekly/digest_<date>.md with:
- station weather of the week (hottest, coldest, wettest; from IMD MC Bhubaneswar observations)
- Odisha peak electricity demand each day (SLDC)
- IMD's two-week outlook for Odisha (latest extended-range text, issued Thursdays)
- the latest district 7-day forecast and any special bulletin (cyclone / heat wave / heavy rain)
- the farming advisory (IMD agromet), if IMD published it as text this week
- cyclones or depressions near Odisha in the last 30 days (IBTrACS)

Only facts found in the collected files are written. Missing parts say "not collected this week".
Usage: python -m collect.digest            (week ending today)
       python -m collect.digest --end 2026-12-24
"""
import argparse
import re
from datetime import date, datetime, timedelta

import pandas as pd

from collect.fetch import OUT, read_catalog
from common.config import ROOT

FOOTER = ("Made by OdishaWeatherman using scientific multi-model analysis. "
          "For official updates, follow IMD.")
CREDITS = "Data: IMD (India Meteorological Department), SLDC Odisha, NOAA IBTrACS."


def latest_text(catalog, source_id, start, end):
    """Text of the newest file a source published inside the week, or None."""
    rows = [r for r in catalog if r["source"] == source_id and r["file"]
            and start <= r["fetched_at"][:10] <= end]
    for r in sorted(rows, key=lambda r: r["fetched_at"], reverse=True):
        txt = (OUT / r["file"]).with_suffix(".txt")
        if txt.exists():
            return txt.read_text(encoding="utf-8"), r["fetched_at"]
    return None, None


def english_lines(text, max_lines):
    """Keep lines that are mostly plain English (the PDFs mix English, Hindi and Odia)."""
    keep = []
    for line in text.splitlines():
        line = " ".join(line.split())
        if len(line) < 4:
            continue
        ascii_share = sum(ch.isascii() for ch in line) / len(line)
        if ascii_share > 0.9:
            keep.append(line)
        if len(keep) >= max_lines:
            break
    return keep


def station_section(start, end):
    path = OUT / "tables" / "imd_station_obs.csv"
    if not path.exists():
        return ["Station observations: not collected this week."]
    df = pd.read_csv(path)
    df = df[(df["obs_date"] >= start) & (df["obs_date"] <= end)]
    if df.empty:
        return ["Station observations: not collected this week."]
    days = df["obs_date"].nunique()
    g = df.groupby("station").agg(tmax=("tmax_previous_day_c", "max"), tmin=("tmin_c", "min"),
                                  rain=("rain_24h_mm", "sum"), rain_days=("rain_24h_mm", lambda s: (s >= 2.5).sum()))
    out = [f"From {days} daily IMD observation sheet(s), {df['station'].nunique()} stations.", ""]
    hot = g["tmax"].idxmax()
    cold = g["tmin"].idxmin()
    out.append(f"- Highest max temperature: **{g.loc[hot, 'tmax']:.1f} °C** at {hot}")
    out.append(f"- Lowest min temperature: **{g.loc[cold, 'tmin']:.1f} °C** at {cold}")
    wet = g.sort_values("rain", ascending=False).head(5)
    if wet["rain"].max() > 0:
        out.append("- Most rain: " + ", ".join(f"{s} {r:.1f} mm" for s, r in wet["rain"].items() if r > 0))
    else:
        out.append("- No rain recorded at any station.")
    return out


def demand_section(start, end):
    path = OUT / "tables" / "sldc_daily.csv"
    if not path.exists():
        return ["Peak demand: not collected this week."]
    df = pd.read_csv(path)
    df = df[(df["report_date"] >= start) & (df["report_date"] <= end)].sort_values("report_date")
    if df.empty:
        return ["Peak demand: not collected this week."]
    out = ["| Report date | Evening peak (MW, previous day) | Morning peak (MW) | Hirakud level (ft) |",
           "|---|---|---|---|"]
    for _, r in df.iterrows():
        out.append(f"| {r['report_date']} | {r.get('evening_peak_demand_mw', '')} | "
                   f"{r.get('morning_peak_demand_mw', '')} | {r.get('level_hirakud_burla', '')} |")
    return out


def cyclone_section(end):
    path = OUT / "tables" / "cyclone_tracks.csv"
    if not path.exists():
        return ["Cyclone tracks: not collected yet."]
    df = pd.read_csv(path, low_memory=False)
    since = (date.fromisoformat(end) - timedelta(days=30)).isoformat()
    recent = df[df["ISO_TIME"].astype(str).str[:10] >= since]
    if recent.empty:
        return [f"No cyclone or depression came within 600 km of Odisha since {since} (IBTrACS)."]
    out = []
    for sid, s in recent.groupby("SID"):
        out.append(f"- {s['NAME'].iloc[0]} ({sid}): closest {s['dist_to_odisha_km'].min():.0f} km from central Odisha")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--end", default=date.today().isoformat())
    args = ap.parse_args(argv)
    end = args.end
    start = (date.fromisoformat(end) - timedelta(days=6)).isoformat()
    catalog = read_catalog()

    md = [f"# Odisha weather and power: week {start} to {end}", "",
          f"_Made automatically on {datetime.now():%Y-%m-%d %H:%M} from files published by IMD and SLDC._", ""]
    md += ["## Weather observed at IMD stations", ""] + station_section(start, end) + [""]
    md += ["## Odisha electricity peak demand (SLDC)", ""] + demand_section(start, end) + [""]

    for title, sid, n in [("IMD two-week outlook for Odisha", "imd_bbsr_extended", 40),
                          ("Special bulletin (cyclone / heat wave / heavy rain)", "imd_bbsr_special", 25),
                          ("District 7-day forecast (first lines)", "imd_bbsr_district", 25),
                          ("Farming (agromet) advisory for Odisha", "imd_agromet_odisha", 30),
                          ("All-India extended range forecast", "imd_extended_range", 20)]:
        text, when = latest_text(catalog, sid, start, end)
        md += [f"## {title}", ""]
        if text and english_lines(text, 1):
            md += [f"_Latest version collected {when}._", "", "```"] + english_lines(text, n) + ["```", ""]
        else:
            md += ["Not collected as text this week.", ""]

    md += ["## Cyclones near Odisha (last 30 days)", ""] + cyclone_section(end) + [""]
    md += ["---", CREDITS, "", FOOTER]
    out = ROOT / "reports" / "weekly" / f"digest_{end}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(md), encoding="utf-8")
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
