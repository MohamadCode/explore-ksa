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
OFFLINE = False   # --offline: use cached searches only, never spend one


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
    if OFFLINE:
        return {}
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


def _pins() -> tuple[dict, dict]:
    ov = json.loads((SEED / "location_overrides.json").read_text(encoding="utf-8"))
    ver = RAW / "osm_verify.json"
    return ov, (json.loads(ver.read_text(encoding="utf-8")) if ver.exists() else {})


def our_places(slug: str, kind: str) -> list[dict]:
    """Our places with the pin the site really uses (a person's decision, then an accepted OSM check, then
    the seed). Places a person removed are kept but marked, so Google can be evidence to bring them back."""
    if kind == "attraction":
        f = SEED / slug / "attractions.json"
        rows = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
    else:
        f = SEED / slug / "places.json"
        rows = [p for p in (json.loads(f.read_text(encoding="utf-8")) if f.exists() else []) if p.get("kind") == kind]
        if slug == "jeddah":   # Jeddah's places come from OpenStreetMap (collect.osm_collect), keyed like build_db does
            osm = json.loads((RAW / "osm_places.json").read_text(encoding="utf-8")).get("places", [])
            rows += [{**p, "id": p["osm_id"].replace("/", "-"), "latlng": [p["lat"], p["lng"]]}
                     for p in osm if p.get("kind") == kind]
    ov, ver = _pins()
    out = []
    for p in rows:
        h, v = ov.get(p["id"]) or {}, ver.get(p["id"]) or {}
        if h.get("latlng"):
            p = {**p, "latlng": h["latlng"]}
        elif v.get("apply"):
            p = {**p, "latlng": [v["lat"], v["lng"]]}
        elif not p.get("latlng") and p.get("fallback_latlng"):
            p = {**p, "latlng": p["fallback_latlng"]}
        if not p.get("latlng"):
            continue
        out.append({**p, "removed": bool(h.get("remove"))})
    return out


NEAR_KM = 0.15
STRONG = 0.85
GENERIC = re.compile(r"\b(restaurant|restaurants|cafe|caf\u00e9|coffee|kitchen|hotel|street|road|branch|"
                     r"abha|taif|riyadh|makkah|mecca|madinah|medina|dammam|khobar|al khobar|jeddah)\b|"
                     r"مطعم|مقهى|كافيه|كافي|قهوة|فندق|شارع|طريق|فرع|أبها|الطائف|الرياض|مكة|المدينة|الدمام|الخبر|جدة", re.I)


def score(names: list, theirs: str) -> float:
    """name_score without words every place shares ("restaurant", "coffee", the city), so
    "Fog Coffee" and "8oz Coffee" are not taken for the same place."""
    strip = lambda s: GENERIC.sub(" ", s or "")
    return name_score([strip(n) for n in names if n], strip(theirs))


def review() -> dict:
    f = SEED / "google_maps_review.json"
    r = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    return {k: r.get(k, {}) for k in ("reject", "same", "skip", "names", "reject_fill")}


def compare(ours: list[dict], google: list[dict], city: dict, used: set) -> dict:
    """`google` is every result of the city (all kinds): Google may file a place of ours under another kind.
    `used` collects the place_ids that matched, so they are not offered again as new places.
    A person's decisions in data/seed/google_maps_review.json win over the automatic match."""
    rv = review()
    matched, conflicts, near = [], [], []
    for p in ours:
        names = [p.get("name") or p.get("name_en"), p.get("name_ar")]
        best = None
        forced = rv["same"].get(p["id"])
        if forced:
            g = next((g for g in google if g["place_id"] == forced["place_id"]), None)
            if g:
                used.add(g["place_id"])
                matched.append({"ours": p["id"], "ours_name": names[1] or names[0], "score": None, "by": "person",
                                "km": round(haversine_km(p["latlng"], g["latlng"]), 2), "google": g})
            continue
        for g in google:
            if p["id"] in rv["reject"]:
                break
            if not g["latlng"] or not g["latlng"][0] or g["place_id"] in used:
                continue
            s = score(names, g["name"] or "")
            d = haversine_km(p["latlng"], g["latlng"]) if p.get("latlng") else None
            ok = s >= STRONG or (s >= 0.6 and d is not None and d <= NEAR_KM)   # a loose name needs a close pin
            if ok and not p["removed"] and (d is None or d <= MATCH_KM) and (not best or s > best[0]):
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
    skip = review()["skip"]
    new = [g for g in google if g["place_id"] not in used and g["place_id"] not in skip and inside(g["latlng"], city) and not g["permanently_closed"]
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



# ---------------------------------------------------------------- export to the site
ENRICH = RAW / "google_maps_enrich.json"          # our id -> rating, hours, photo, Google pin
CAP = {"restaurant": 30, "cafe": 25, "hotel": 20}   # new places per city, most-reviewed first
DAYS = ["saturday", "sunday", "monday", "tuesday", "wednesday", "thursday", "friday"]
AR = re.compile(r"[؀-ۿ]")
LATIN = re.compile(r"[A-Za-z]")
SPLIT = re.compile(r"\s+[-–—|]\s+|\s*\|\s*|\s*\(|\)|(?<=[A-Za-z])-(?=[؀-ۿ])|(?<=[؀-ۿ])-(?=[A-Za-z])")
HOTEL_T = ["hotel", "serviced apartment", "extended stay", "resort", "inn", "lodge", "فندق", "شقة مخدومة", "شقق فندقية", "منتجع", "نزل"]
CAFE_T = ["coffee", "cafe", "café", "espresso", "pastry", "bakery", "tea house", "dessert", "كافيه", "مقهى", "قهوة", "حلويات", "مخبز"]
FOOD_T = ["restaurant", "grill", "diner", "steak", "pizza", "burger", "shawarma", "مطعم", "مشويات"]
CUISINE_EN = {"hamburger": "burger", "fast food": "fast_food", "meat dish": "grill", "fine dining": "international",
              "family": None, "continental": "international", "asian": "international", "arab": "arab",
              "middle eastern": "middle_eastern", "barbecue": "barbecue", "seafood": "seafood"}
CUISINE_AR_T = {"إيطالية": "italian", "هندية": "indian", "تركية": "turkish", "لبنانية": "lebanese", "مشوية": "grill",
                "اللحوم": "grill", "عربي": "arab", "للإفطار": "breakfast", "بحرية": "seafood", "أسماك": "seafood"}


# Brands the shared tier rule (collect/pricing.py, also used for Jeddah) does not know. Checked first for Google
# hotels only, so Jeddah's existing rows stay as they are. The tier only picks the *estimated* nightly rate.
GOOGLE_TIERS = [
    ("luxury", ["conrad", "address ", "jw marriott", "st. regis", "waldorf", "ritz"]),
    ("upscale", ["marriott", "grand hyatt", "hyatt", "doubletree", "voco", "intercontinental", "m hotel",
                 "millennium", "millenium", "dar al tawhid", "al safwah", "dana rayhaan", "rotana corniche"]),
    ("midscale", ["courtyard", "aloft", "four points", "hilton garden inn", "residence inn", "ascott", "somerset",
                  "centro", "naviti", "wyndham", "warwick", "makarem", "emaar", "elaf", "dar rayhaan"]),
    ("economy", ["oyo", "apartment", "شقق", "clarion", "adagio"]),
]
URDU = re.compile(r"[\u0679\u0688\u0691\u06BA\u06BE\u06C1\u06D2]")     # letters Arabic does not use


def google_tier(name: str) -> str:
    from collect import pricing
    n = f" {name.lower()} "
    for tier, words in GOOGLE_TIERS:
        if any(w in n for w in words):
            return tier
    return pricing.hotel_tier(name, None)


def name_key(n: str) -> str:
    return re.sub(r"\W+", "", GENERIC.sub(" ", (n or "").lower()))


def split_name(title: str) -> tuple[str | None, str | None]:
    """'Olive Garden Abha-مطعم أوليف جاردن أبها' -> ('Olive Garden Abha', 'مطعم أوليف جاردن أبها');
    'بنباستك برجر bunbastic burger' -> ('bunbastic burger', 'بنباستك برجر'). Branch names are kept."""
    clean = re.sub(r"[\u200e\u200f\ufe0f\u2600-\u27bf\U0001F000-\U0001FAFF\u0980-\u09FF®™]", "", title or "")
    lat_parts, ar_parts = [], []
    for x in SPLIT.split(clean):
        x = (x or "").strip(" ,")
        if not x:
            continue
        words = x.split()
        ar = " ".join(w for w in words if AR.search(w))
        la = " ".join(w for w in words if not AR.search(w) and (LATIN.search(w) or w in ("&", "'", "-") or w.isdigit()))
        if AR.search(x) and LATIN.search(x) and ar and la:      # two scripts in one part: split them
            ar_parts.append(ar)
            lat_parts.append(la)
        elif AR.search(x):
            ar_parts.append(x)
        elif LATIN.search(x) or x[:1].isdigit():
            lat_parts.append(x)
    latin = lat_parts[0].strip(" -,.|") if lat_parts else None
    arabic = " - ".join(ar_parts) if ar_parts else None
    if arabic and URDU.search(arabic):
        arabic = None
    return latin or None, arabic


def hours_text(oh) -> str | None:
    if not isinstance(oh, dict) or not oh:
        return None
    vals = [oh.get(d) for d in DAYS]
    if all(v and v == vals[0] for v in vals):
        return f"Daily {vals[0]}"
    return " · ".join(f"{d[:3].title()} {oh[d]}" for d in DAYS if oh.get(d))


def kind_of(g: dict) -> str | None:
    t = " ".join([g.get("type") or "", *(g.get("types") or [])]).lower()
    if any(w in t for w in HOTEL_T):
        return "hotel"
    if any(w in t for w in CAFE_T):
        return "cafe"
    if any(w in t for w in FOOD_T):
        return "restaurant"
    return None


NAME_CUISINE = ["indian", "lebanese", "italian", "turkish", "pakistani", "burger", "pizza", "sushi", "chinese", "seafood",
                "هندي", "لبناني", "إيطالي", "تركي", "باكستاني", "برجر", "بيتزا", "سوشي", "صيني", "حجازي"]
NAME_CUISINE_AR = {"هندي": "indian", "لبناني": "lebanese", "إيطالي": "italian", "تركي": "turkish", "باكستاني": "pakistani",
                   "برجر": "burger", "بيتزا": "pizza", "سوشي": "sushi", "صيني": "chinese", "حجازي": "regional"}


def cuisine_of(g: dict, name: str = "") -> str | None:
    n = (name or "").lower()
    for w in NAME_CUISINE:                       # the name says it best ("Kinara Indian Restaurant")
        if w in n:
            return NAME_CUISINE_AR.get(w, w)
    t = (g.get("type") or "").lower()
    if AR.search(t):
        return next((v for k, v in CUISINE_AR_T.items() if k in t), None)
    t = t.replace(" restaurant", "").strip()
    if t in ("restaurant", ""):
        return None
    return CUISINE_EN.get(t, t.replace(" ", "_"))


def titles(cache: dict) -> dict:
    """place_id -> {"en": title, "ar": title}, from the English and the Arabic searches."""
    out: dict = {}
    for ck, data in cache.items():
        lang = json.loads(ck).get("hl", "en")
        for r in data.get("local_results") or []:
            if r.get("place_id"):
                out.setdefault(r["place_id"], {}).setdefault(lang, r.get("title"))
    return out


def google_fields(g: dict) -> dict:
    return {k: v for k, v in {
        "place_id": g["place_id"], "rating": g["rating"], "rating_count": g["reviews"],
        "hours": hours_text(g["hours"]), "photo_url": g["thumbnail"],
        "maps_url": f"https://www.google.com/maps/place/?q=place_id:{g['place_id']}",
    }.items() if v not in (None, "")}


def export(slug: str) -> dict:
    """Matched places -> data/raw/google_maps_enrich.json; new places -> data/seed/<city>/places_google.json."""
    import hashlib
    from collect import pricing
    city = next(c for c in json.loads((SEED / "cities.json").read_text(encoding="utf-8")) if c["slug"] == slug)
    rep = json.loads((RAW / f"google_maps_{slug}.json").read_text(encoding="utf-8"))
    names, rv = titles(_cache()), review()
    enrich = json.loads(ENRICH.read_text(encoding="utf-8")) if ENRICH.exists() else {}
    enrich = {k: v for k, v in enrich.items() if v.get("city") != slug or v.get("from") == "fill"}
    for k in rep["kinds"].values():
        for m in k["matched"]:
            g = m["google"]
            enrich[m["ours"]] = {"city": slug, "lat": g["latlng"][0], "lng": g["latlng"][1], **google_fields(g)}
    town = (city["name_en"].lower(), city["name_ar"], city["name_ar"].replace("أ", "ا"))
    taken = {name_key(n) for k in ("restaurant", "cafe", "hotel") for p in our_places(slug, k)
             for n in (p.get("name"), p.get("name_ar")) if n}
    taken.discard("")
    picked, seen = {"restaurant": [], "cafe": [], "hotel": []}, set()
    for searched in ("restaurant", "cafe", "hotel"):
        for g in (rep["kinds"].get(searched) or {}).get("new", []):
            kind = kind_of(g)
            addr = (g.get("address") or "").lower()
            if not kind or g["place_id"] in seen or len(picked[kind]) >= CAP[kind]:
                continue
            if not any(w in addr for w in town) and haversine_km(city["center"], g["latlng"]) > 15:
                continue
            t = names.get(g["place_id"], {})
            en_l, en_a = split_name(t.get("en") or g["name"])
            ar_l, ar_a = split_name(t.get("ar") or "")
            latin, arabic = en_l or ar_l, ar_a or en_a
            fix = rv["names"].get(g["place_id"], {})
            latin, arabic = fix.get("name", latin), fix.get("name_ar", arabic)
            keys = {name_key(n) for n in (latin, arabic) if n} - {""}
            if not keys or max(len(k) for k in keys) < 2 or keys & taken:   # no real name, or a name we already list
                continue
            taken |= keys
            if pricing.should_skip(f"{latin or ''} {arabic or ''}"):
                continue
            seen.add(g["place_id"])
            pid = f"{slug}-g" + hashlib.md5(g["place_id"].encode()).hexdigest()[:8]
            row = {"id": pid, "kind": kind, "name": latin or arabic, "name_ar": arabic,
                   "latlng": [round(g["latlng"][0], 6), round(g["latlng"][1], 6)], "latlng_source": "google maps",
                   "source_name": "Google Maps"}
            if kind == "restaurant":
                row["cuisine"] = cuisine_of(g, f"{latin or ''} {arabic or ''}")
                if "fine dining" in (g.get("type") or "").lower():
                    row["level"] = 3
            if kind == "hotel":
                row["tier"] = google_tier(f"{latin or ''} {arabic or ''}")
            picked[kind].append(row)
            enrich[pid] = {"city": slug, **google_fields(g)}
    rows = [r for k in ("restaurant", "cafe", "hotel") for r in picked[k]]
    (SEED / slug / "places_google.json").write_text(json.dumps(
        {"_source": "Google Maps via SerpApi, chosen by collect.google_maps_serp --export (rating >= 4.0, >= 50 reviews, "
                    "still open, inside the city; person's decisions in data/seed/google_maps_review.json)",
         "places": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    ENRICH.write_text(json.dumps(dict(sorted(enrich.items())), ensure_ascii=False, indent=1), encoding="utf-8")
    return {k: len(v) for k, v in picked.items()} | {"enriched": sum(1 for v in enrich.values() if v.get("city") == slug)}


# ---------------------------------------------------------------- fill photos for places still without one
FILL = RAW / "google_maps_fill.json"
CHAINS = ["البيك", "albaik", "al baik", "كودو", "kudu", "الرومانسية", "romansiah", "بارنز", "barn", "مايسترو",
          "maestro", "هاف مليون", "half million", "د. كيف", "dr.cafe", "dr. cafe", "شاورمر", "shawarmer",
          "برو 92", "brew92", "brew 92", "الطازج", "tazaj", "كامل ستيب", "camel step"]
FILL_KM = {"attraction": 3.0, "hotel": 1.0, "restaurant": 0.3, "cafe": 0.3}


def site_rows() -> list[dict]:
    """Every place as the site shows it (static/data.js), with our seed id and kind."""
    t = (ROOT / "static" / "data.js").read_text(encoding="utf-8")
    d = json.loads(t[t.index("=") + 1:].rstrip().rstrip(";"))
    out = [{**a, "kind": "attraction", "sid": a["id"]} for a in d["attractions"]]
    out += [{**h, "kind": "hotel", "sid": h["id"][2:]} for h in d["hotels"]]
    out += [{**r, "sid": r["id"][2:]} for r in d["restaurants"]]
    return out


def is_chain(x: dict) -> bool:
    blob = f"{x.get('name') or ''} {x.get('name_ar') or ''}".lower()
    return any(w in blob for w in CHAINS)


def fill_targets(what: str) -> list[dict]:
    rows = [x for x in site_rows() if not x.get("photo_url") and not is_chain(x)]
    if what == "attractions":
        return [x for x in rows if x["kind"] == "attraction"]
    if what == "hotels":
        return [x for x in rows if x["kind"] == "hotel"]
    raise SystemExit(f"unknown --fill {what}")


def fill_area(slug: str, pages: int = 2) -> dict:
    """Jeddah's OpenStreetMap restaurants and cafés: search restaurants and cafés around each area's centre and
    match the results to our places nearby (same name, within 300 m). Cheaper than one search per place."""
    load_env()
    areas = json.loads((SEED / slug / "areas.json").read_text(encoding="utf-8"))
    targets = [x for x in site_rows() if x["city"] == slug and x["kind"] in ("restaurant", "cafe")
               and not x.get("photo_url") and not is_chain(x)]
    cache, used, found = _cache(), [], []
    for a in areas:
        for what in ("restaurants", "cafes"):
            for page in range(pages):
                data = fetch({"engine": "google_maps", "type": "search", "q": f"{what} near {a['name_en']}, Jeddah",
                              "ll": f"@{a['center'][0]},{a['center'][1]},15z", "hl": "en", "gl": "sa",
                              "start": page * 20}, cache, used)
                found += [norm(r, "restaurant") for r in data.get("local_results") or []]
                if len(data.get("local_results") or []) < 20:
                    break
    done = json.loads(FILL.read_text(encoding="utf-8")) if FILL.exists() else {}
    hits = 0
    for x in targets:
        best = None
        for g in found:
            if not g["latlng"] or not g["latlng"][0] or not g.get("thumbnail"):
                continue
            km = haversine_km([x["lat"], x["lng"]], g["latlng"])
            s = score([x.get("name"), x.get("name_ar")], g["name"] or "")
            if s >= 0.6 and km <= FILL_KM["restaurant"] and (not best or s > best[0]):
                best = (s, km, g)
        if best:
            hits += 1
            done[x["sid"]] = {"city": slug, "kind": x["kind"], "ours_name": x.get("name_ar") or x.get("name"),
                              "query": "area search", "score": best[0], "km": round(best[1], 2), "google": best[2]}
    FILL.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"searches_used_now": len(used), "results": len({g["place_id"] for g in found}), "targets": len(targets),
            "with_photo_now": hits}


def fill(what: str) -> dict:
    """One Google Maps search per place, by its own name near its own pin. Only photo, rating and hours are
    taken: the pin stays ours, because a single-name search is weaker evidence than the city-wide match."""
    load_env()
    cities = {c["slug"]: c for c in json.loads((SEED / "cities.json").read_text(encoding="utf-8"))}
    cache, used = _cache(), []
    done = json.loads(FILL.read_text(encoding="utf-8")) if FILL.exists() else {}
    for x in fill_targets(what):
        city = cities[x["city"]]
        q = f"{x.get('name') or x.get('name_ar')} {city['name_en']}"
        data = fetch({"engine": "google_maps", "type": "search", "q": q, "ll": f"@{x['lat']},{x['lng']},15z",
                      "hl": "en", "gl": "sa"}, cache, used)
        raw = ([data["place_results"]] if data.get("place_results") else []) + (data.get("local_results") or [])
        best = None
        for r in raw[:10]:
            g = norm(r, x["kind"])
            if not g["latlng"] or not g["latlng"][0] or not g.get("thumbnail"):
                continue
            s = score([x.get("name"), x.get("name_ar")], g["name"] or "")
            km = haversine_km([x["lat"], x["lng"]], g["latlng"])
            if s >= 0.6 and km <= FILL_KM.get(x["kind"], 1.0) and (not best or s > best[0]):
                best = (s, km, g)
        done[x["sid"]] = {"city": x["city"], "kind": x["kind"], "ours_name": x.get("name_ar") or x.get("name"), "query": q,
                          **({"score": best[0], "km": round(best[1], 2), "google": best[2]} if best else {"found": False})}
    FILL.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
    hit = sum(1 for v in done.values() if v.get("google") and v["kind"] in (("attraction",) if what == "attractions" else ("hotel",)))
    return {"searches_used_now": len(used), "with_photo_now": hit, "targets": len(fill_targets(what))}


def merge_fill() -> int:
    """Accepted fill results -> google_maps_enrich.json (photo, rating, hours; never the pin)."""
    if not FILL.exists():
        return 0
    rv = review()
    enrich = json.loads(ENRICH.read_text(encoding="utf-8")) if ENRICH.exists() else {}
    n = 0
    for sid, v in json.loads(FILL.read_text(encoding="utf-8")).items():
        if not v.get("google") or sid in rv["reject_fill"] or v["google"]["place_id"] in rv["skip"]:
            continue
        if sid in enrich and enrich[sid].get("from") != "fill":
            continue
        enrich[sid] = {"city": v["city"], "from": "fill", **google_fields(v["google"])}
        n += 1
    ENRICH.write_text(json.dumps(dict(sorted(enrich.items())), ensure_ascii=False, indent=1), encoding="utf-8")
    return n

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--city")
    ap.add_argument("--fill", choices=["attractions", "hotels", "jeddah-food"], help="search for places still without a photo")
    ap.add_argument("--merge-fill", action="store_true", help="add accepted fill results to the site data (no searches)")
    ap.add_argument("--test", action="store_true", help="1 page of restaurants, cafes and hotels (3 searches)")
    ap.add_argument("--pages", type=int, default=1)
    ap.add_argument("--arabic-pages", type=int, default=0, help="extra pages of the same searches in Arabic")
    ap.add_argument("--kinds", nargs="*", default=list(KINDS))
    ap.add_argument("--offline", action="store_true", help="rebuild the report from cached searches only")
    ap.add_argument("--export", action="store_true", help="write the reviewed places for the site (no searches)")
    a = ap.parse_args()
    OFFLINE = a.offline
    if a.fill:
        raise SystemExit(print(a.fill, fill_area("jeddah") if a.fill == "jeddah-food" else fill(a.fill)))
    if a.merge_fill:
        raise SystemExit(print("merged", merge_fill()))
    if a.export:
        raise SystemExit(print(a.city, export(a.city)))
    print(summary(run(a.city, TEST_KINDS if a.test else a.kinds, 1 if a.test else a.pages,
                      0 if a.test else a.arabic_pages)))
