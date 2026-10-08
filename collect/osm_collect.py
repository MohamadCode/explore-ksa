"""
Step 1 of the data pipeline: collect real places from OpenStreetMap (Jeddah).

- Geocodes the curated attractions in data/seed/jeddah/attractions.json
- Pulls restaurants, cafes and hotels inside each area's bounding box
- Pulls a short list of well-known hotels by name so every price tier exists

Uses the public Nominatim API (free, no key). Respect its usage policy:
max 1 request/second and a real User-Agent. Every response is cached in
data/raw/osm_cache.json, so re-running the script only fetches what's new.

The other cities (Riyadh, Makkah, Madinah, Dammam, Khobar) are curated by hand in
data/seed/<city>/places.json; collect.google_places can verify and enrich them.

Run:  python -m collect.osm_collect
Output: data/raw/osm_places.json
"""
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "data" / "seed" / "jeddah"
RAW = ROOT / "data" / "raw"
CACHE_FILE = RAW / "osm_cache.json"
OUT_FILE = RAW / "osm_places.json"

NOMINATIM = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "ExploreSaudi-SEU-senior-project/0.1 (student demo, Jeddah only)"
JEDDAH_VIEWBOX = [39.00, 21.85, 39.35, 21.35]  # lon_min, lat_max, lon_max, lat_min

# Hotels we want represented even if an area search misses them (spread across tiers).
KNOWN_HOTELS = [
    "The Ritz-Carlton Jeddah", "Park Hyatt Jeddah", "Rosewood Jeddah",
    "Shangri-La Jeddah", "Hilton Jeddah", "Radisson Blu Jeddah",
    "Novotel Jeddah", "ibis Jeddah", "Holiday Inn Jeddah", "Crowne Plaza Jeddah",
]
KNOWN_RESTAURANTS = ["البيك", "Al Nakheel Restaurant", "مطعم النخيل", "Baeshen Seafood"]

_cache = json.loads(CACHE_FILE.read_text("utf-8")) if CACHE_FILE.exists() else {}
_last_call = [0.0]


def nominatim(params: dict) -> list:
    params = {"format": "jsonv2", "extratags": 1, "namedetails": 1, **params}
    url = NOMINATIM + "?" + urllib.parse.urlencode(params)
    if url in _cache:
        return _cache[url]
    wait = 1.1 - (time.time() - _last_call[0])
    if wait > 0:
        time.sleep(wait)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                data = json.loads(r.read().decode("utf-8"))
            break
        except Exception as e:  # network hiccup: back off and retry
            print(f"  ! {e} (retry {attempt + 1})")
            time.sleep(3 * (attempt + 1))
    else:
        _last_call[0] = time.time()
        return []  # failed: do NOT cache, so the next run retries it
    _last_call[0] = time.time()
    _cache[url] = data
    CACHE_FILE.write_text(json.dumps(_cache, ensure_ascii=False), "utf-8")
    return data


def vb(box):
    return ",".join(str(x) for x in box)


def slim(hit: dict, kind: str, area_id=None) -> dict:
    names = hit.get("namedetails") or {}
    tags = hit.get("extratags") or {}
    return {
        "osm_id": f"{hit.get('osm_type')}/{hit.get('osm_id')}",
        "kind": kind,
        "name": hit.get("name") or names.get("name"),
        "name_ar": names.get("name:ar") or (hit.get("name") if _is_arabic(hit.get("name")) else None),
        "name_en": names.get("name:en") or (hit.get("name") if not _is_arabic(hit.get("name")) else None),
        "lat": float(hit["lat"]),
        "lng": float(hit["lon"]),
        "osm_class": hit.get("category"),
        "osm_type": hit.get("type"),
        "address": hit.get("display_name"),
        "cuisine": tags.get("cuisine"),
        "opening_hours": tags.get("opening_hours"),
        "stars": tags.get("stars"),
        "website": tags.get("website") or tags.get("contact:website"),
        "brand": tags.get("brand"),
        "area_hint": area_id,
    }


def _is_arabic(s):
    return bool(s) and any("؀" <= ch <= "ۿ" for ch in s)


def main():
    areas = json.loads((SEED / "areas.json").read_text("utf-8"))
    attractions = json.loads((SEED / "attractions.json").read_text("utf-8"))
    out = {"attractions": {}, "places": []}

    print("Geocoding curated attractions…")
    area_box = {a["id"]: a["viewbox"] for a in areas}
    for a in attractions:
        hit = None
        # If we know which area the place is in, only accept a match inside that area.
        # (City-wide search once matched a different mosque with the same name 5 km away.)
        box = area_box.get(a.get("area")) or JEDDAH_VIEWBOX
        for q in a["osm_query"]:
            res = nominatim({"q": q, "viewbox": vb(box), "bounded": 1, "limit": 1})
            if res:
                hit = res[0]
                break
        if hit:
            out["attractions"][a["id"]] = slim(hit, "attraction")
            print(f"  ✓ {a['name_ar']}: {hit['lat']}, {hit['lon']}")
        else:
            note = "using fallback coords" if a.get("fallback_latlng") else "SKIPPED until Google Places fills it"
            print(f"  ✗ {a['name_ar']}: not found in OSM ({note})")

    print("Collecting restaurants / cafes / hotels per area…")
    for area in areas:
        for q, kind in (("restaurant", "restaurant"), ("cafe", "cafe"), ("hotel", "hotel")):
            res = nominatim({"q": q, "viewbox": vb(area["viewbox"]), "bounded": 1, "limit": 40})
            keep = [h for h in res if h.get("type") in ("restaurant", "cafe", "fast_food", "hotel")]
            out["places"] += [slim(h, kind, area["id"]) for h in keep]
            print(f"  {area['name_ar']:<28} {kind:<10} {len(keep)}")

    print("Looking up well-known hotels and restaurants by name…")
    for name in KNOWN_HOTELS:
        res = nominatim({"q": name, "viewbox": vb(JEDDAH_VIEWBOX), "bounded": 1, "limit": 1})
        if res and res[0].get("type") in ("hotel", "resort", "apartment", "guest_house"):
            out["places"].append(slim(res[0], "hotel"))
            print(f"  ✓ {name}")
        else:
            print(f"  ✗ {name}")
    for name in KNOWN_RESTAURANTS:
        res = nominatim({"q": name, "viewbox": vb(JEDDAH_VIEWBOX), "bounded": 1, "limit": 3})
        for h in res:
            if h.get("type") in ("restaurant", "fast_food", "cafe"):
                out["places"].append(slim(h, "restaurant"))
        print(f"  {name}: {len(res)} hit(s)")

    # de-duplicate by OSM id
    seen, uniq = set(), []
    for p in out["places"]:
        if p["osm_id"] not in seen and p["name"]:
            seen.add(p["osm_id"])
            uniq.append(p)
    out["places"] = uniq
    OUT_FILE.write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    print(f"Saved {len(out['attractions'])} attractions and {len(uniq)} places → {OUT_FILE}")


if __name__ == "__main__":
    main()
