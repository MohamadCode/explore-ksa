"""
Official source pages from Visit Saudi (the Saudi Tourism Authority's site, visitsaudi.com).

Visit Saudi publishes a sitemap of every attraction / event page. Each page carries the
official name, a short description and the map pin the Tourism Authority uses. This script
reads the pages we link to and keeps that evidence in data/raw/visitsaudi_pages.json, so

  * every `source_url` in data/seed/*/attractions.json points at a page that exists, and
  * new cities (Abha, Taif) start from officially listed places and official coordinates.

robots.txt allows these pages (only /cms/, /api/ and /bin/api/ are disallowed). One request
per second, results cached, failures are not cached.

Run:
    python -m collect.visitsaudi --sitemap               # refresh the URL list
    python -m collect.visitsaudi --section aseer taif    # fetch every attraction page of those sections
    python -m collect.visitsaudi --check                 # fetch every source_url used in the seed files
"""
import argparse
import html
import json
import re
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
SEED = ROOT / "data" / "seed"
CACHE = RAW / "visitsaudi_pages.json"
SITEMAP = RAW / "visitsaudi_sitemap.txt"
BASE = "https://www.visitsaudi.com"
UA = "ExploreSaudi-student-project/1.0 (senior project; contact via GitHub MohamadCode/explore-ksa)"


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en,ar"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status, r.read().decode("utf-8", "replace")


def text(s):
    s = re.sub(r"<[^>]+>", " ", html.unescape(s or ""))
    return re.sub(r"\s+", " ", s).strip()


def parse(page):
    """Name, subtitle, description and map pin from one attraction/event page."""
    out = {}
    m = re.search(r"<title>(.*?)</title>", page, re.S)
    out["title"] = text(m.group(1)).replace(" - Visit Saudi Official Website", "").split(" - ")[0] if m else None
    m = re.search(r'<meta name="description" content="([^"]*)"', page)
    out["meta"] = text(m.group(1)) if m else None
    for attr in re.finditer(r"data-[a-z-]+='(\{.*?\})'", page, re.S):
        try:
            d = json.loads(html.unescape(attr.group(1)))
        except ValueError:
            continue
        if d.get("title") and "subtitle" in d and "hero" not in out:
            out["hero"] = d["title"]
            out["subtitle"] = text(d.get("subtitle"))
        if d.get("aboutDescription") and "about" not in out:
            out["about"] = text(d["aboutDescription"])
        if d.get("latitude") and "lat" not in out:
            try:
                out["lat"], out["lng"] = round(float(d["latitude"]), 6), round(float(d["longitude"]), 6)
            except (TypeError, ValueError):
                pass
    if "lat" not in out:  # some pages keep the pin in a plain attribute
        m = re.search(r'latitude":\s*"([\d.]+)",\s*"longitude":\s*"([\d.]+)"', page)
        if m:
            out["lat"], out["lng"] = round(float(m.group(1)), 6), round(float(m.group(2)), 6)
    return out


def load():
    return json.loads(CACHE.read_text("utf-8")) if CACHE.exists() else {}


def fetch(urls, cache):
    for url in urls:
        if url in cache:
            continue
        try:
            status, page = get(url)
            cache[url] = {"status": status, **parse(page)}
            print(f"  {status} {url}")
        except Exception as e:  # not cached: try again next run
            print(f"  FAILED {url}: {e}")
        time.sleep(1)
        CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1, sort_keys=True), "utf-8")


def sitemap():
    _, xml = get(BASE + "/sitemap.xml")
    urls = re.findall(r"<loc>([^<]+)</loc>", xml)
    SITEMAP.write_text("\n".join(urls) + "\n", "utf-8")
    print(f"{len(urls)} URLs → {SITEMAP}")
    return urls


def seed_urls():
    urls = set()
    for f in SEED.glob("*/attractions.json"):
        urls |= {a["source_url"] for a in json.loads(f.read_text("utf-8")) if a.get("source_url")}
    for f in SEED.glob("*/events.json"):
        for e in json.loads(f.read_text("utf-8")):
            urls |= {u for u in (e.get("source_url"), e.get("dates_source_url")) if u and "visitsaudi.com" in u}
    return sorted(urls)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sitemap", action="store_true")
    ap.add_argument("--section", nargs="*", default=[])
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    listed = sitemap() if a.sitemap or not SITEMAP.exists() else SITEMAP.read_text().split()
    cache = load()
    for sec in a.section:
        for lang in ("en", "ar"):
            fetch([u for u in listed if f"/{lang}/{sec}/attractions/" in u], cache)
    if a.check:
        urls = seed_urls()
        missing = [u for u in urls if u not in listed]
        fetch(urls, cache)
        bad = [u for u in urls if (cache.get(u) or {}).get("status") != 200]
        print(f"{len(urls)} source links: {len(missing)} not in sitemap, {len(bad)} not loading")
        for u in missing + bad:
            print("  check:", u)


if __name__ == "__main__":
    main()
