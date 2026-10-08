"""
Step 2 (optional) of the data pipeline: enrich places with Google Maps data.

For every attraction / hotel / restaurant in the database (all six cities), this looks the
place up with the Places API (New) Text Search, biased to its known coordinates, and
saves rating, review count, price level / price range, opening hours, a photo
reference, the Google Maps link — and the exact coordinates — to data/raw/google_enrich.json.
This is how the hand-curated (approximate) locations of the new cities get verified.
Then re-run collect.build_db to merge it in.

Needs:  GOOGLE_MAPS_API_KEY in the environment (Places API (New) enabled).
Run:    python -m collect.google_places                 # enrich everything
        python -m collect.google_places --limit 20      # try a few first (billing!)
        python -m collect.google_places --city riyadh   # one city only

Cost note: rating / priceLevel / openingHours are Enterprise-SKU fields in
Google's pricing. Start with --limit and check your quota before a full run.
Docs: https://developers.google.com/maps/documentation/places/web-service/text-search
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "explore_ksa.db"
SEED = ROOT / "data" / "seed"
OUT = ROOT / "data" / "raw" / "google_enrich.json"

ENDPOINT = "https://places.googleapis.com/v1/places:searchText"
FIELD_MASK = ",".join([
    "places.id", "places.displayName", "places.location", "places.rating", "places.userRatingCount",
    "places.priceLevel", "places.priceRange", "places.regularOpeningHours.weekdayDescriptions",
    "places.photos", "places.googleMapsUri",
])
PRICE_LEVEL = {"PRICE_LEVEL_INEXPENSIVE": 1, "PRICE_LEVEL_MODERATE": 2,
               "PRICE_LEVEL_EXPENSIVE": 3, "PRICE_LEVEL_VERY_EXPENSIVE": 4}


def search(api_key: str, text: str, lat: float, lng: float, radius_m: float = 400) -> dict | None:
    body = {
        "textQuery": text,
        "languageCode": "ar",
        "regionCode": "SA",
        "pageSize": 1,
        "locationBias": {"circle": {"center": {"latitude": lat, "longitude": lng}, "radius": radius_m}},
    }
    req = urllib.request.Request(ENDPOINT, data=json.dumps(body).encode(), method="POST", headers={
        "Content-Type": "application/json", "X-Goog-Api-Key": api_key, "X-Goog-FieldMask": FIELD_MASK})
    with urllib.request.urlopen(req, timeout=15) as r:
        places = json.loads(r.read().decode()).get("places", [])
    return places[0] if places else None


def normalize(p: dict) -> dict:
    out = {
        "place_id": p.get("id"),
        "name_google": (p.get("displayName") or {}).get("text"),
        "lat": p["location"]["latitude"], "lng": p["location"]["longitude"],
        "rating": p.get("rating"), "rating_count": p.get("userRatingCount"),
        "price_level": PRICE_LEVEL.get(p.get("priceLevel")),
        "hours": " | ".join((p.get("regularOpeningHours") or {}).get("weekdayDescriptions", [])) or None,
        "photo_ref": (p.get("photos") or [{}])[0].get("name"),
        "maps_url": p.get("googleMapsUri"),
    }
    pr = p.get("priceRange")
    if pr and pr.get("startPrice"):
        lo = float(pr["startPrice"].get("units", 0))
        hi = float((pr.get("endPrice") or pr["startPrice"]).get("units", lo))
        out["price_range"] = round((lo + hi) / 2)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="max places to query (0 = all)")
    ap.add_argument("--city", default="", help="only this city slug (e.g. riyadh)")
    args = ap.parse_args()
    key = os.environ.get("GOOGLE_MAPS_API_KEY")
    if not key:
        raise SystemExit("Set GOOGLE_MAPS_API_KEY first (see .env.example).")

    done = json.loads(OUT.read_text("utf-8")) if OUT.exists() else {}
    db = sqlite3.connect(DB_PATH)
    cities = json.loads((SEED / "cities.json").read_text("utf-8"))
    targets = []
    for c in cities:
        if args.city and c["slug"] != args.city:
            continue
        cid, en, ar = c["id"], c["name_en"], c["name_ar"]
        center = c["center"]
        # curated attractions — including ones OpenStreetMap could not locate
        for a in json.loads((SEED / c["slug"] / "attractions.json").read_text("utf-8")):
            row = db.execute("SELECT lat,lng,source FROM attraction WHERE attraction_id=?", (a["id"],)).fetchone()
            lat, lng = (row[0], row[1]) if row else center
            radius = 400 if row and row[2] == "osm" else (1500 if row else 20000)
            targets.append((a["id"], f"{a['name_ar']} {ar}", lat, lng, radius))
        for hid, name, lat, lng, src in db.execute(
                "SELECT hotel_id,name,lat,lng,source FROM hotel WHERE city_id=?", (cid,)):
            targets.append((hid[2:], f"{name} {en}", lat, lng, 300 if src.startswith("osm") else 1500))
        for rid, name, lat, lng, src in db.execute(
                "SELECT rest_id,name,lat,lng,source FROM restaurant WHERE city_id=?", (cid,)):
            targets.append((rid[2:], f"{name} {en}", lat, lng, 300 if src.startswith("osm") else 1500))

    n = 0
    for our_id, text, lat, lng, radius in targets:
        if our_id in done:
            continue
        if args.limit and n >= args.limit:
            break
        try:
            hit = search(key, text, lat, lng, radius)
            if hit:
                done[our_id] = normalize(hit)
                print(f"✓ {text} → {done[our_id]['name_google']} ({done[our_id]['rating']})")
            else:
                print(f"✗ {text}")
        except Exception as e:  # keep going; the NFR says an API outage must not break the system
            print(f"! {text}: {e}")
        n += 1
        OUT.write_text(json.dumps(done, ensure_ascii=False, indent=1), "utf-8")
        time.sleep(0.1)
    print(f"Saved {len(done)} enriched places → {OUT}. Now run: python -m collect.build_db")


def photo_url(photo_ref: str, api_key: str, max_width: int = 900) -> str:
    """URL for a Place Photo (server-side only — never expose the key to the browser)."""
    return f"https://places.googleapis.com/v1/{photo_ref}/media?maxWidthPx={max_width}&key={api_key}"


if __name__ == "__main__":
    main()
