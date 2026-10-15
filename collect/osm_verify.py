"""
Plan B location check (no Google key needed): verify every hand-placed place against OpenStreetMap.

For each curated attraction (all cities) and each curated restaurant / cafe / hotel
(data/seed/<city>/places.json), search OpenStreetMap (Nominatim) inside the city,
compare names and distance, and decide:

  OK         OSM agrees with our pin (under 300 m)
  FIXED      strong name match, our pin was off  -> OSM's location is used automatically
             (full-name match within 8 km for attractions / 2 km for hotels and restaurants;
              a match on only part of the name must be within 500 m)
  BRANCH     chain restaurant: our pin was invented -> the nearest real branch is used
  REVIEW     a possible match, not certain enough -> a person decides (data/seed/location_overrides.json)
  NOT_FOUND  OpenStreetMap has no matching place -> a person checks by hand

It also keeps useful OSM tags (opening_hours, wikidata, website) for the matched place.

Outputs
  data/raw/osm_verify.json     machine-readable result, used by collect.build_db
  data/raw/location_report.csv one row per place with map links, for the human review (task T1)

Run:  python -m collect.osm_verify            # all cities (about 10 minutes the first time; cached after)
      python -m collect.osm_verify --city riyadh
Map data © OpenStreetMap contributors (ODbL).
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
from difflib import SequenceMatcher
from pathlib import Path

from collect.osm_collect import nominatim

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "data" / "seed"
RAW = ROOT / "data" / "raw"
OUT = RAW / "osm_verify.json"
REPORT = RAW / "location_report.csv"

OK_M = 300            # within this distance our pin is fine
FIX_ATTR_KM = 8.0     # strong-name matches up to this far are moved automatically (attractions)
FIX_PLACE_KM = 2.0    # ... and for restaurants / hotels
FIX_CHAIN_KM = 3.0    # a chain's nearest real branch must be in the same part of town
PARTIAL_KM = 0.5      # matches on only part of the name must be this close
STRONG, POSSIBLE = 0.80, 0.55
CHAINS = {"al baik", "kudu", "al romansiah", "barn's", "al tazaj", "herfy", "maestro pizza", "shawarmer", "dunkin", "starbucks"}


def hav_km(a, b):
    r = math.radians
    dlat, dlng = r(b[0] - a[0]), r(b[1] - a[1])
    h = math.sin(dlat / 2) ** 2 + math.cos(r(a[0])) * math.cos(r(b[0])) * math.sin(dlng / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


_AR = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ة": "ه", "ى": "ي", "ؤ": "و", "ئ": "ي", "ـ": ""})
_STOP = {"the", "al", "el", "hotel", "restaurant", "cafe", "coffee", "jeddah", "riyadh", "makkah", "mecca", "madinah",
         "medina", "dammam", "khobar", "saudi", "arabia", "by", "at", "and", "فندق", "مطعم", "مقهى", "كافيه", "جده",
         "الرياض", "مكه", "المكرمه", "المدينه", "المنوره", "الدمام", "الخبر"}


def norm(s: str) -> str:
    s = (s or "").lower().translate(_AR)
    s = re.sub(r"[ً-ْ]", "", s)                 # Arabic diacritics
    s = re.sub(r"[^\w\s]", " ", s)
    words = [w[2:] if w.startswith("ال") and len(w) > 4 else w for w in s.split()]
    return " ".join(w for w in words if w not in _STOP)


GENERIC = {norm(w) for w in """fortress fort palace castle park garden hotel hotels suites resort terrace street road district tower towers
centre center mall square souq souk market beach corniche restaurant cafe coffee museum gallery village city at of in
& - qasr kingdom
قصر قلعة حديقة منتزه فندق فنادق شارع طريق حي برج مركز سوق ساحة كورنيش مطعم مقهى كافيه متحف قرية ممشى""".split()} - {""}


def distinct(s: str) -> str:
    """Name without generic words, normalised (for comparing)."""
    return " ".join(w for w in norm(s).split() if w not in GENERIC)


def query_variants(name: str) -> list[str]:
    """Search strings: the full name, then only its distinctive words (original spelling, which Nominatim needs)."""
    if not name:
        return []
    words = [w for w in re.split(r"\s+", name.replace("&", " ")) if w]
    keep = [w for w in words if norm(w) and norm(w) not in GENERIC]
    out = [name]
    if keep and len(keep) < len(words):
        out.append(" ".join(keep))
    if len(keep) > 2:
        out.append(" ".join(keep[:2]))
    return out


def sim2(ours: list[str], theirs: list[str]) -> tuple[float, float]:
    """(full-name similarity, distinctive-words similarity), each 0..1."""
    def best(f):
        b = 0.0
        for a in ours:
            for t in theirs:
                x, y = f(a or ""), f(t or "")
                if not x or not y:
                    continue
                ratio = SequenceMatcher(None, x, y).ratio()
                tx, ty = set(x.split()), set(y.split())
                cover = 1.0 if tx and tx <= ty else 0.0     # all of OUR words appear in theirs
                b = max(b, ratio, cover)
        return round(b, 2)
    return best(norm), best(distinct)


def sim(ours: list[str], theirs: list[str]) -> float:
    return max(sim2(ours, theirs))


FOOD = {("amenity", t) for t in ("restaurant", "cafe", "fast_food", "food_court", "ice_cream")} | {("shop", t) for t in ("coffee", "bakery", "pastry", "confectionery")}
STAY = {("tourism", t) for t in ("hotel", "apartment", "guest_house", "motel", "hostel")} | {("building", t) for t in ("hotel", "yes", "commercial")}
NOT_SIGHT = {("amenity", t) for t in ("restaurant", "cafe", "fast_food", "parking", "parking_entrance", "fuel", "bank", "atm", "pharmacy", "clinic", "toilets")}


def fits(kind: str, hit: dict, our_name: str) -> bool:
    """Is the OSM object the same KIND of thing as ours?"""
    cat = (hit.get("category") or hit.get("class") or "", hit.get("type") or "")
    if kind in ("restaurant", "cafe"):
        return cat in FOOD
    if kind == "hotel":
        return cat in STAY
    if cat in NOT_SIGHT or (cat[0] == "shop" and cat[1] != "mall"):
        return False
    if cat[0] == "highway":   # a street is only right if our attraction IS a street / walk / corniche
        return bool(re.search(r"street|road|walk|corniche|شارع|طريق|ممشى|كورنيش", our_name or "", re.I))
    return True


def names_of(hit: dict) -> list[str]:
    nd = hit.get("namedetails") or {}
    return [hit.get("name") or "", nd.get("name", ""), nd.get("name:en", ""), nd.get("name:ar", ""), hit.get("display_name", "").split(",")[0]]


def viewbox(city: dict, pad: float = 0.25) -> str:
    (la1, lo1), (la2, lo2) = city["bbox"]
    return f"{min(lo1, lo2) - pad},{max(la1, la2) + pad},{max(lo1, lo2) + pad},{min(la1, la2) - pad}"


def box_around(pin, km: float) -> str:
    d_lat = km / 111.0
    d_lng = km / (111.0 * math.cos(math.radians(pin[0])))
    return f"{pin[1] - d_lng},{pin[0] + d_lat},{pin[1] + d_lng},{pin[0] - d_lat}"


def search(queries: list[str], boxes: list[tuple[str, int]], our_names: list[str], stop_at: float | None) -> list[dict]:
    """Queries in each box (nearest box first). Stops early once a strong name match is found."""
    seen, out = set(), []
    for box, limit in boxes:
        for q in queries:
            for h in nominatim({"q": q, "viewbox": box, "bounded": 1, "limit": limit}):
                key = (h.get("osm_type"), h.get("osm_id"))
                if key not in seen:
                    seen.add(key)
                    out.append(h)
            if stop_at is not None and any(sim(our_names, names_of(h)) >= stop_at for h in out):
                return out
    return out


def our_pin(item: dict, osm_attr: dict):
    o = osm_attr.get(item.get("id"))
    return (o["lat"], o["lng"]) if o else (item.get("latlng") or item.get("fallback_latlng"))


def check(item: dict, city: dict, kind: str, taken: set, osm_attr: dict) -> dict:
    ours = our_pin(item, osm_attr)
    our_names = [item.get("name_en") or item.get("name"), item.get("name_ar"), *(item.get("osm_query") or [])]
    is_chain = kind != "attraction" and norm(item.get("name", "")) in {norm(c) for c in CHAINS}
    base = [*(item.get("osm_query") or []), our_names[0], item.get("name_ar")]
    queries = list(dict.fromkeys(v for q in base for v in query_variants(q) if v))
    boxes = []
    if ours:   # look near our own pin first: finds the right branch / building if the pin is roughly right
        boxes.append((box_around(ours, 4 if kind == "attraction" else 2.5), 15 if is_chain else 6))
    if not is_chain:
        boxes.append((viewbox(city), 8))
    hits = search(queries, boxes, our_names, None if is_chain else STRONG)
    cands = []
    for h in hits:
        pos = (float(h["lat"]), float(h["lon"]))
        full, dist_s = sim2(our_names, names_of(h))
        d = hav_km(ours, pos) if ours else None
        cands.append((max(full, dist_s), d, pos, h, full, fits(kind, h, our_names[0])))
    good = [c for c in cands if c[0] >= POSSIBLE]
    if not good:
        return {"status": "NOT_FOUND", "candidates": len(hits)}
    if is_chain:   # nearest real branch that another entry hasn't already claimed
        good = [c for c in good if c[0] >= STRONG and c[5] and (c[3]["osm_type"], c[3]["osm_id"]) not in taken]
        good.sort(key=lambda c: c[1] if c[1] is not None else 1e9)
    else:          # right kind of place first, then best name, then nearest
        good.sort(key=lambda c: (not c[5], -c[0], c[1] if c[1] is not None else 1e9))
    if not good:
        return {"status": "NOT_FOUND", "candidates": len(hits)}
    s, d, pos, h, full, fit = good[0]
    tags = h.get("extratags") or {}
    res = {
        "osm": f"{h['osm_type']}/{h['osm_id']}", "osm_name": names_of(h)[0] or names_of(h)[4],
        "lat": round(pos[0], 6), "lng": round(pos[1], 6), "similarity": s,
        "distance_m": round(d * 1000) if d is not None else None,
        "osm_class": f"{h.get('category') or h.get('class')}:{h.get('type')}",
        "opening_hours": tags.get("opening_hours"), "wikidata": tags.get("wikidata"),
        "wikipedia": tags.get("wikipedia"), "website": tags.get("website") or tags.get("contact:website"),
    }
    limit_km = FIX_ATTR_KM if kind == "attraction" else (FIX_CHAIN_KM if is_chain else FIX_PLACE_KM)
    res["fits"] = fit
    if not fit or d is None:          # wrong kind of place, or no pin of ours to compare: a person decides
        res["status"] = "REVIEW"
    elif d * 1000 < OK_M:
        res["status"] = "OK"
    elif (full >= STRONG and d <= limit_km) or (s >= STRONG and d <= PARTIAL_KM):
        res["status"] = "BRANCH" if is_chain else "FIXED"
    else:
        res["status"] = "REVIEW"
    res["apply"] = res["status"] in ("OK", "FIXED", "BRANCH")
    if res["apply"]:
        taken.add((h["osm_type"], h["osm_id"]))
    return res


def decision(o) -> str:
    """The person's decision recorded in data/seed/location_overrides.json (task T1), for the report."""
    if not o:
        return ""
    return ("REMOVED: " if o.get("remove") else "PIN SET: ") + o.get("reason", "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--city", default="")
    args = ap.parse_args()
    cities = json.loads((SEED / "cities.json").read_text("utf-8"))
    out = json.loads(OUT.read_text("utf-8")) if OUT.exists() else {}
    osm_file = RAW / "osm_places.json"
    osm_attr = json.loads(osm_file.read_text("utf-8")).get("attractions", {}) if osm_file.exists() else {}
    overrides = {k: v for k, v in json.loads((SEED / "location_overrides.json").read_text("utf-8")).items()
                 if not k.startswith("_")} if (SEED / "location_overrides.json").exists() else {}
    rows = []
    for city in cities:
        slug = city["slug"]
        if args.city and slug != args.city:
            continue
        folder = SEED / slug
        items = [("attraction", a["id"], a) for a in json.loads((folder / "attractions.json").read_text("utf-8"))]
        places_file = folder / "places.json"
        if places_file.exists():
            items += [(p["kind"], p["id"], p) for p in json.loads(places_file.read_text("utf-8"))]
        taken: set = set()
        counts: dict = {}
        for kind, pid, item in items:
            r = check(item, city, kind, taken, osm_attr if slug == "jeddah" else {})
            out[pid] = {"city": slug, "kind": kind, **r}
            counts[r["status"]] = counts.get(r["status"], 0) + 1
            ours = our_pin(item, osm_attr if slug == "jeddah" else {})
            rows.append({
                "city": slug, "id": pid, "kind": kind, "name_en": item.get("name_en") or item.get("name"),
                "name_ar": item.get("name_ar"), "status": r["status"], "osm_name": r.get("osm_name", ""),
                "similarity": r.get("similarity", ""), "distance_m": r.get("distance_m", ""),
                "our_lat": ours[0] if ours else "", "our_lng": ours[1] if ours else "",
                "osm_lat": r.get("lat", ""), "osm_lng": r.get("lng", ""),
                "our_pin": f"https://www.google.com/maps?q={ours[0]},{ours[1]}" if ours else "",
                "osm_pin": f"https://www.google.com/maps?q={r['lat']},{r['lng']}" if "lat" in r else "",
                "osm_link": f"https://www.openstreetmap.org/{r['osm']}" if "osm" in r else "",
                "pin_source": item.get("latlng_source") or ("osm" if slug == "jeddah" and pid in osm_attr else "curated"),
                "decision": decision(overrides.get(pid)),
            })
            OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
        print(f"  {city['name_en']:<10} {counts}")
    order = {"NOT_FOUND": 0, "REVIEW": 1, "FIXED": 2, "BRANCH": 3, "OK": 4}
    rows.sort(key=lambda r: (order[r["status"]], r["city"], -(r["distance_m"] or 0) if r["distance_m"] != "" else 0))
    if rows:
        with REPORT.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    print(f"Saved {OUT.relative_to(ROOT)} and {REPORT.relative_to(ROOT)}. Now run: python -m collect.build_db")


if __name__ == "__main__":
    main()
