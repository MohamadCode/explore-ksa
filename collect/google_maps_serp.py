"""
Google Maps places through SerpApi (fallback for the official Places API, which needs a Google Cloud
account we could not get in time: CNTXT and Hudhud did not answer our requests).

One Google Maps search returns about 20 places with name, pin, rating, review count, category,
opening hours (when Google has them) and a thumbnail. This script runs a few searches per city,
keeps every raw answer in a cache (a cached search costs nothing the second time) and compares the
results with our own places:

  matched     same name (score >= 0.6) and pin within 1.5 km of ours -> rating, hours, photo for that place
  new         a place we do not have yet, inside the city box, still open, rated >= 4.0 with >= 50 reviews
  closed      Google marks it "permanently closed" -> a place of ours to check

Nothing is written to data/seed here: the report (data/raw/google_maps_<city>.json) is read by a
person first. Data shown on the site from this source is credited "Google Maps via SerpApi".

  key    SERPAPI_API_KEY (server only: local .env or Vercel env var, never in git)
  cost   1 search per query and page; the free plan has 250 a month, shared with live hotel prices

Run:
    python -m collect.google_maps_serp --city abha --test        # 3 searches: restaurants, cafes, hotels
    python -m collect.google_maps_serp --city abha --pages 3     # full pass for one city
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

from agent.data import haversine_km
from collect.live_prices import name_score

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "data" / "seed"
RAW = ROOT / "data" / "raw"
CACHE = RAW / "google_maps_cache.json"
ENDPOINT = "https://serpapi.com/search.json"

KINDS = {  # our kind -> what we ask Google Maps for (English and Arabic names both come back)
    "restaurant": "restaurants",
    "cafe": "cafes",
    "hotel": "hotels",
    "attraction": "tourist attractions",
}
KINDS_AR = {"restaurant": "مطاعم", "cafe": "مقاهي", "hotel": "فنادق", "attraction": "معالم سياحية"}
TEST_KINDS = ("restaurant", "cafe", "hotel")
MATCH_KM = 1.5
NEW_MIN_RATING, NEW_MIN_REVIEWS = 4.0, 50


def load_env():
    """Read a local .env (gitignored) if there is one; real env vars win."""
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            if k.strip() and not k.startswith("#") and v.strip():
                os.environ.setdefault(k.strip(), v.strip())


# ---------------------------------------------------------------- SerpApi
def _cache():
    return json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}


def fetch(params: dict, cache: dict, used: list) -> dict:
    """Cached by the search parameters (the key is never stored)."""
    ck = json.dumps(params, sort_keys=True, ensure_ascii=False)
    if ck in cache:
        return cache[ck]
    key = os.environ.get("SERPAPI_API_KEY")
    if not key:
        raise SystemExit("SERPAPI_API_KEY is not set (local .env or environment).")
    url = ENDPOINT + "?" + urllib.parse.urlencode({**params, "api_key": key})
    req = urllib.request.Request(url, headers={"User-Agent": "explore-ksa/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read().decode("utf-8").replace(key, "<key>"))   # the key never reaches the cache
    used.append(params["q"])
    if data.get("error") and "hasn't returned any results" not in data["error"]:
        raise SystemExit(f"SerpApi error: {data['error']}")
    data.pop("search_parameters", None)          # echo of our request; nothing secret, just noise
    cache[ck] = data
    CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    time.sleep(1)
    return data


def search_params(city: dict, kind: str, page: int, lang: str = "en") -> dict:
    lat, lng = city["center"]
    q = f"{KINDS_AR[kind]} في {city['name_ar']}" if lang == "ar" else f"{KINDS[kind]} in {city['name_en']}"
    return {"engine": "google_maps", "type": "search", "q": q,
            "ll": f"@{lat},{lng},13z", "hl": lang, "gl": "sa", "start": page * 20}


# ---------------------------------------------------------------- results
def norm(r: dict, kind: str) -> dict:
    gps = r.get("gps_coordinates") or {}
    hours = r.get("operating_hours") or r.get("hours")
    closed = "permanently closed" in json.dumps([r.get("open_state"), r.get("hours")]).lower()
    return {
        "kind": kind, "name": r.get("title"), "place_id": r.get("place_id"), "data_id": r.get("data_id"),
        "latlng": [gps.get("latitude"), gps.get("longitude")] if gps else None,
        "rating": r.get("rating"), "reviews": r.get("reviews"), "price": r.get("price"),
        "type": r.get("type"), "address": r.get("address"), "hours": hours, "open_state": r.get("open_state"),
        "website": r.get("website"), "phone": r.get("phone"), "thumbnail": r.get("thumbnail"),
        "permanently_closed": closed,
    }


def inside(latlng, city) -> bool:
    (s, w), (n, e) = city["bbox"]
    return bool(latlng and latlng[0] and s <= latlng[0] <= n and w <= latlng[1] <= e)


def our_places(slug: str, kind: str) -> list[dict]:
    if kind == "attraction":
        f = SEED / slug / "attractions.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
    f = SEED / slug / "places.json"
    rows = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
    return [p for p in rows if p.get("kind") == kind]


NEAR_KM = 0.15
GENERIC = re.compile(r"\b(restaurant|restaurants|cafe|caf\u00e9|coffee|kitchen|hotel|abha|taif)\b|مطعم|مقهى|كافيه|كافي|قهوة|فندق", re.I)


def score(names: list, theirs: str) -> float:
    """name_score without words every place shares ("restaurant", "coffee", the city), so
    "Fog Coffee" and "8oz Coffee" are not taken for the same place."""
    strip = lambda s: GENERIC.sub(" ", s or "")
    return name_score([strip(n) for n in names if n], strip(theirs))


def compare(ours: list[dict], google: list[dict], city: dict, used: set) -> dict:
    """`google` is every result of the city (all kinds): Google may file a place of ours under another kind.
    `used` collects the place_ids that matched, so they are not offered again as new places."""
    matched, conflicts, near = [], [], []
    for p in ours:
        names = [p.get("name") or p.get("name_en"), p.get("name_ar")]
        best = None
        for g in google:
            if not g["latlng"] or not g["latlng"][0] or g["place_id"] in used:
                continue
            s = score(names, g["name"] or "")
            d = haversine_km(p["latlng"], g["latlng"]) if p.get("latlng") else None
            if s >= 0.6 and (d is None or d <= MATCH_KM) and (not best or s > best[0]):
                best = (s, g, d)
            elif s >= 0.8 and d is not None and d > MATCH_KM:
                conflicts.append({"ours": p["id"], "ours_name": names[1] or names[0], "google_name": g["name"],
                                  "km": round(d, 1), "ours_latlng": p["latlng"], "google_latlng": g["latlng"]})
            elif d is not None and d <= NEAR_KM:
                near.append({"ours": p["id"], "ours_name": names[1] or names[0], "google_name": g["name"],
                             "m": round(d * 1000), "score": s})
        if best:
            used.add(best[1]["place_id"])
            matched.append({"ours": p["id"], "ours_name": names[1] or names[0], "score": best[0],
                            "km": round(best[2], 2) if best[2] is not None else None, "google": best[1]})
    done = {m["ours"] for m in matched}
    return {"matched": matched, "closed": [m for m in matched if m["google"]["permanently_closed"]],
            "pin_conflicts": [c for c in conflicts if c["ours"] not in done],
            "near_check": [n for n in near if n["ours"] not in done],
            "unmatched_ours": [p["id"] for p in ours if p["id"] not in done]}


def new_places(google: list[dict], city: dict, used: set) -> list[dict]:
    new = [g for g in google if g["place_id"] not in used and inside(g["latlng"], city) and not g["permanently_closed"]
           and (g["rating"] or 0) >= NEW_MIN_RATING and (g["reviews"] or 0) >= NEW_MIN_REVIEWS]
    return sorted(new, key=lambda g: -(g["reviews"] or 0))


def coverage(rows: list[dict]) -> dict:
    n = len(rows) or 1
    return {f: round(100 * sum(1 for r in rows if r.get(f)) / n) for f in ("rating", "hours", "thumbnail", "website")}


def run(slug: str, kinds, pages: int, arabic_pages: int = 0) -> dict:
    load_env()
    city = next(c for c in json.loads((SEED / "cities.json").read_text(encoding="utf-8")) if c["slug"] == slug)
    cache, used, out = _cache(), [], {"city": slug, "kinds": {}}
    seen, by_kind = set(), {}
    for kind in kinds:
        by_kind[kind] = []
        for lang, n in (("en", pages), ("ar", arabic_pages)):
            for page in range(n):
                data = fetch(search_params(city, kind, page, lang), cache, used)
                for r in data.get("local_results") or []:
                    g = norm(r, kind)
                    if g["place_id"] and g["place_id"] not in seen:
                        seen.add(g["place_id"])
                        by_kind[kind].append(g)
                if len(data.get("local_results") or []) < 20:
                    break
    every = [g for rows in by_kind.values() for g in rows]
    matched_ids: set = set()
    for kind in kinds:
        ours = our_places(slug, kind)
        out["kinds"][kind] = {"ours": len(ours), "google": len(by_kind[kind]),
                              "coverage_pct": coverage(by_kind[kind]), **compare(ours, every, city, matched_ids)}
    for kind in kinds:
        out["kinds"][kind]["new"] = new_places(by_kind[kind], city, matched_ids)
    out["searches_used_now"] = len(used)
    path = RAW / f"google_maps_{slug}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def summary(out: dict) -> str:
    lines = [f"{out['city']}: {out['searches_used_now']} new searches used"]
    for kind, k in out["kinds"].items():
        lines.append(f"  {kind:<10} ours {k['ours']:>3} | google {k['google']:>3} | matched {len(k['matched']):>3}"
                     f" | new (>= {NEW_MIN_RATING}, >= {NEW_MIN_REVIEWS} reviews) {len(k['new']):>3}"
                     f" | closed {len(k['closed'])} | pin conflicts {len(k['pin_conflicts'])}"
                     f" | nearby to check {len(k['near_check'])} | fields % {k['coverage_pct']}")
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--city", required=True)
    ap.add_argument("--test", action="store_true", help="1 page of restaurants, cafes and hotels (3 searches)")
    ap.add_argument("--pages", type=int, default=1)
    ap.add_argument("--arabic-pages", type=int, default=0, help="extra pages of the same searches in Arabic")
    ap.add_argument("--kinds", nargs="*", default=list(KINDS))
    a = ap.parse_args()
    print(summary(run(a.city, TEST_KINDS if a.test else a.kinds, 1 if a.test else a.pages,
                      0 if a.test else a.arabic_pages)))
