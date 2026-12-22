"""Collect files from the government / open sources listed in collect/sources.yaml.

- "fixed" sources (same URL, overwritten by the publisher): a copy is kept only when the content
  changed, so the archive grows by one file per real update.
- "listing" sources (a page listing dated files): every file not yet stored is downloaded,
  newest first, at most max_new_per_run per run (so a big back-fill is spread over several runs).
- Every download is written to data/collected/catalog.csv (time, source, url, sha256, size, file).
- After saving, the file is parsed (collect/parsers.py): PDFs get a .txt copy, some sources a table.

Run it as often as you like; it skips sources checked recently (every_hours in sources.yaml).
Usage:  python -m collect.fetch            (all sources that are due)
        python -m collect.fetch --only imd_bbsr_temprain sldc_grid_status --force
        python -m collect.fetch --only sldc_grid_status --force --backfill   (whole SLDC archive, ~2 hours)
"""
import argparse
import csv
import hashlib
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

import requests
import yaml

from collect import parsers
from common.config import ROOT

HERE = Path(__file__).resolve().parent
OUT = ROOT / "data" / "collected"
CATALOG = OUT / "catalog.csv"
CATALOG_COLUMNS = ["fetched_at", "source", "url", "sha256", "bytes", "file", "status"]


def load_sources():
    with open(HERE / "sources.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def read_catalog():
    if not CATALOG.exists():
        return []
    with open(CATALOG, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def add_to_catalog(row):
    new = not CATALOG.exists()
    CATALOG.parent.mkdir(parents=True, exist_ok=True)
    with open(CATALOG, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CATALOG_COLUMNS)
        if new:
            w.writeheader()
        w.writerow(row)


def last_check(catalog, source_id):
    times = [r["fetched_at"] for r in catalog if r["source"] == source_id]
    return datetime.fromisoformat(max(times)) if times else None


class Fetcher:
    def __init__(self, cfg):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = cfg["user_agent"]
        self.pause = cfg["pause_seconds"]
        self.timeout = cfg["timeout_seconds"]

    def get(self, url):
        """Download with 3 tries. Returns bytes or None."""
        for attempt in range(3):
            try:
                r = self.session.get(url, timeout=self.timeout)
                time.sleep(self.pause)
                if r.status_code == 200 and r.content:
                    return r.content
                if r.status_code == 404:
                    return None
            except requests.RequestException:
                pass
            time.sleep(10 * (attempt + 1))
        return None


def save_file(source, url, content, name, catalog):
    folder = OUT / "raw" / source["id"]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(content)
    row = {"fetched_at": datetime.now().isoformat(timespec="seconds"), "source": source["id"], "url": url,
           "sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content),
           "file": str(path.relative_to(OUT)), "status": "new"}
    add_to_catalog(row)
    catalog.append(row)
    try:
        parsers.parse(source, path)
    except Exception as e:        # a parser problem must never stop the collection
        print(f"    parser warning ({source.get('parser')}): {type(e).__name__}: {e}")
    return path


def run_fixed(fetcher, source, catalog):
    content = fetcher.get(source["url"])
    if content is None:
        print(f"  {source['id']}: not available now")
        return 0
    sha = hashlib.sha256(content).hexdigest()
    seen = {r["sha256"] for r in catalog if r["source"] == source["id"]}
    if sha in seen:
        add_to_catalog({"fetched_at": datetime.now().isoformat(timespec="seconds"), "source": source["id"],
                        "url": source["url"], "sha256": sha, "bytes": len(content), "file": "", "status": "unchanged"})
        print(f"  {source['id']}: unchanged")
        return 0
    ext = Path(source["url"]).suffix or ".bin"
    name = f"{datetime.now():%Y%m%d_%H%M}_{sha[:8]}{ext}"
    save_file(source, source["url"], content, name, catalog)
    print(f"  {source['id']}: NEW version saved ({len(content) / 1024:.0f} kB)")
    return 1


def run_listing(fetcher, source, catalog):
    page = fetcher.get(source["url"])
    if page is None:
        print(f"  {source['id']}: listing page not available now")
        return 0
    html = page.decode("utf-8", errors="ignore")
    links = {}
    for m in re.finditer(source["link_pattern"], html):
        date = m.group(1)
        date = date if "-" in date else f"{date[:4]}-{date[4:6]}-{date[6:8]}"   # 20261218 -> 2026-12-18
        if date >= source.get("since", "0000"):
            links[urljoin(source.get("base_url", source["url"]), m.group(0))] = date
    stored = {r["url"] for r in catalog if r["source"] == source["id"]}
    todo = sorted((u for u in links if u not in stored), key=lambda u: links[u], reverse=True)
    limit = source.get("max_new_per_run", 50)
    print(f"  {source['id']}: {len(links)} files listed, {len(todo)} not stored yet, fetching up to {limit}")
    got = 0
    for url in todo[:limit]:
        content = fetcher.get(url)
        if content is None:
            continue
        save_file(source, url, content, Path(url).name, catalog)
        got += 1
    # Remember that we checked, so every_hours works even when nothing was new.
    add_to_catalog({"fetched_at": datetime.now().isoformat(timespec="seconds"), "source": source["id"],
                    "url": source["url"], "sha256": "", "bytes": 0, "file": "", "status": "checked"})
    return got


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="*", help="source ids to run")
    ap.add_argument("--force", action="store_true", help="ignore every_hours")
    ap.add_argument("--backfill", action="store_true",
                    help="download the whole archive of listing sources now (slow, polite: one file every ~2 s)")
    args = ap.parse_args(argv)

    cfg = load_sources()
    catalog = read_catalog()
    fetcher = Fetcher(cfg)
    total = 0
    print(f"Collecting at {datetime.now():%Y-%m-%d %H:%M}")
    for source in cfg["sources"]:
        if args.only and source["id"] not in args.only:
            continue
        if not source.get("enabled", True):
            continue
        if args.backfill and source["type"] == "listing":
            source["max_new_per_run"] = 10 ** 6       # take the whole archive in this run
        last = last_check(catalog, source["id"])
        if not args.force and last and (datetime.now() - last).total_seconds() < source["every_hours"] * 3600:
            continue
        runner = run_fixed if source["type"] == "fixed" else run_listing
        total += runner(fetcher, source, catalog)
    print(f"Done: {total} new files.")


if __name__ == "__main__":
    main()
