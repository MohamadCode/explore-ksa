"""
Step 3 of the data pipeline: build the SQLite database the AI agent reads.

Inputs
  data/seed/cities.json                   the six cities (names, map frame, parser keywords, UI copy)
  data/seed/<city>/areas.json             areas of each city
  data/seed/<city>/attractions.json       curated attractions with Arabic descriptions
  data/seed/<city>/events.json            annual events / seasons
  data/seed/<city>/places.json            curated restaurants, cafes, hotels (all cities except Jeddah)
  data/raw/osm_places.json                Jeddah places from collect.osm_collect (real OSM coordinates)
  data/seed/<city>/places_google.json     restaurants, cafes, hotels from Google Maps via SerpApi (Abha, Taif)
  data/raw/google_enrich.json             optional, from collect.google_places (ratings, prices, photos)
  data/raw/google_maps_enrich.json        Google Maps via SerpApi: rating, hours, photo, pin (collect.google_maps_serp)

Output
  data/explore_ksa.db

The schema follows the report's ER diagram (CITY, ATTRACTION, HOTEL, RESTAURANT,
USER, ITINERARY) and adds what the planner needs: coordinates, area, opening
info, price source, plus an ITINERARY_ITEM table so a saved itinerary keeps its stops.
Every place row carries city_id, so one database serves all cities.

Run:  python -m collect.build_db
"""
import json
import math
import sqlite3
from pathlib import Path

from collect import pricing

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "data" / "seed"
RAW = ROOT / "data" / "raw"
DB_PATH = ROOT / "data" / "explore_ksa.db"

SCHEMA = """
CREATE TABLE city (
  city_id INTEGER PRIMARY KEY, slug TEXT UNIQUE, name TEXT, name_ar TEXT, region TEXT, region_ar TEXT,
  description TEXT, image_url TEXT, lat REAL, lng REAL
);
CREATE TABLE area (
  area_id TEXT PRIMARY KEY, city_id INTEGER REFERENCES city(city_id),
  name_ar TEXT, name_en TEXT, lede_ar TEXT, lat REAL, lng REAL, sort INTEGER, words TEXT, plan_word TEXT
);
CREATE TABLE attraction (
  attraction_id TEXT PRIMARY KEY, city_id INTEGER REFERENCES city(city_id), area_id TEXT REFERENCES area(area_id),
  name TEXT, name_ar TEXT, type TEXT, type_ar TEXT, entry_fee REAL, fee_is_estimate INTEGER,
  duration_min INTEGER, slots TEXT, tags TEXT, desc_ar TEXT, why_ar TEXT, hours_ar TEXT,
  family INTEGER, indoor INTEGER, lat REAL, lng REAL, location_note TEXT,
  source TEXT, osm_id TEXT, google_place_id TEXT, rating REAL, rating_count INTEGER, photo_ref TEXT, maps_url TEXT,
  source_name TEXT, source_url TEXT
);
CREATE TABLE hotel (
  hotel_id TEXT PRIMARY KEY, city_id INTEGER REFERENCES city(city_id), area_id TEXT REFERENCES area(area_id),
  name TEXT, name_ar TEXT, stars INTEGER, tier TEXT, price_per_night REAL, price_source TEXT,
  lat REAL, lng REAL, address TEXT, website TEXT,
  source TEXT, osm_id TEXT, google_place_id TEXT, rating REAL, rating_count INTEGER, photo_ref TEXT, maps_url TEXT,
  location_note TEXT
);
CREATE TABLE restaurant (
  rest_id TEXT PRIMARY KEY, city_id INTEGER REFERENCES city(city_id), area_id TEXT REFERENCES area(area_id),
  name TEXT, name_ar TEXT, kind TEXT, cuisine TEXT, cuisine_ar TEXT, price_level INTEGER, avg_cost REAL,
  price_source TEXT, tags TEXT, hours TEXT, lat REAL, lng REAL, address TEXT,
  source TEXT, osm_id TEXT, google_place_id TEXT, rating REAL, rating_count INTEGER, photo_ref TEXT, maps_url TEXT,
  location_note TEXT
);
CREATE TABLE event (
  event_id TEXT PRIMARY KEY, city_id INTEGER REFERENCES city(city_id), area_id TEXT,
  name_ar TEXT, name_en TEXT, season_ar TEXT, months TEXT, venue_ar TEXT, tags TEXT, desc_ar TEXT, dates_confirmed INTEGER,
  date_start TEXT, date_end TEXT, dates_source_url TEXT, source_url TEXT, tickets_url TEXT, tickets_source TEXT
);
CREATE TABLE user (
  user_id INTEGER PRIMARY KEY, name TEXT, email TEXT UNIQUE, password_hash TEXT, created_at TEXT
);
CREATE TABLE itinerary (
  itinerary_id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES user(user_id), city_id INTEGER REFERENCES city(city_id),
  start_date TEXT, end_date TEXT, total_cost REAL, budget REAL, status TEXT, request_text TEXT, created_at TEXT
);
CREATE TABLE itinerary_item (
  item_id INTEGER PRIMARY KEY, itinerary_id INTEGER REFERENCES itinerary(itinerary_id),
  day INTEGER, slot TEXT, ref_type TEXT, ref_id TEXT, cost REAL, position INTEGER
);
CREATE INDEX idx_rest_area ON restaurant(area_id);
CREATE INDEX idx_hotel_area ON hotel(area_id);
CREATE INDEX idx_attr_area ON attraction(area_id);
CREATE INDEX idx_rest_city ON restaurant(city_id);
CREATE INDEX idx_hotel_city ON hotel(city_id);
CREATE INDEX idx_attr_city ON attraction(city_id);
"""

CURATED_NOTE = "موقع تقريبي"


def haversine_km(a, b):
    lat1, lng1, lat2, lng2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def nearest_area(lat, lng, areas, max_km=4.0):
    best = min(areas, key=lambda a: haversine_km((lat, lng), a["center"]))
    return best["id"] if haversine_km((lat, lng), best["center"]) <= max_km else None


def load_json(path, default):
    return json.loads(path.read_text("utf-8")) if path.exists() else default


# Plan B location checks (collect/osm_verify.py) and human decisions (data/seed/location_overrides.json).
VERIFY: dict = {}
OVERRIDES: dict = {}


def human(pid):
    """A person's decision for this place: {"remove": true} or {"latlng": [lat, lng]} (see data/seed/location_overrides.json)."""
    return OVERRIDES.get(pid) or {}


def verified(pid):
    """OpenStreetMap match that collect/osm_verify accepted automatically, else {}."""
    v = VERIFY.get(pid) or {}
    return v if v.get("apply") else {}


def insert_attraction(db, a, cid, areas, osm, google, stats):
    g = google.get(a["id"], {})
    o = osm.get(a["id"])
    h, v = human(a["id"]), verified(a["id"])
    if h.get("remove"):
        stats["skipped"] += 1
        return
    if h.get("latlng"):
        (lat, lng), src = h["latlng"], "checked by hand"
    elif g.get("lat"):
        lat, lng, src = g["lat"], g["lng"], "google"
    elif v:
        lat, lng, src = v["lat"], v["lng"], "osm (verified)"
    elif o:
        lat, lng, src = o["lat"], o["lng"], "osm"
    elif a.get("latlng"):
        (lat, lng), src = a["latlng"], a.get("latlng_source") or "curated"
    elif a.get("fallback_latlng"):
        (lat, lng), src = a["fallback_latlng"], "curated"
    else:
        print(f"  – skipped (no verified location yet): {a['name_ar']}")
        stats["skipped"] += 1
        return
    area_id = a.get("area") or nearest_area(lat, lng, areas)
    db.execute("INSERT INTO attraction VALUES (" + ",".join("?" * 29) + ")", (
        a["id"], cid, area_id, a["name_en"], a["name_ar"], a["tags"][0], a["type_ar"],
        a["fee_sar"], int(a["fee_is_estimate"]), a["duration_min"], json.dumps(a["slots"]),
        json.dumps(a["tags"]), a["desc_ar"], a["why_ar"], a["hours_ar"], int(a["family"]), int(a["indoor"]),
        lat, lng, h.get("note") if h.get("latlng") else a.get("location_note"), src, (o or {}).get("osm_id"),
        g.get("place_id"), g.get("rating"), g.get("rating_count"), g.get("photo_ref"), g.get("maps_url"),
        a.get("source_name"), a.get("source_url")))
    stats["attraction"] += 1


def insert_osm_places(db, places, cid, areas, google, stats):
    """Jeddah: hotels / restaurants / cafes collected from OpenStreetMap."""
    seen = set()
    for p in places:
        for k in ("name", "name_ar", "name_en"):  # strip invisible direction marks OSM sometimes carries
            if p.get(k):
                p[k] = p[k].replace("‎", "").replace("‏", "").strip()
        name = p["name"]
        key = (name.strip().lower(), round(p["lat"], 3), round(p["lng"], 3))
        if key in seen or pricing.should_skip(name):
            stats["skipped"] += 1
            continue
        seen.add(key)
        pid = p["osm_id"].replace("/", "-")
        if human(pid).get("remove"):
            stats["skipped"] += 1
            continue
        if human(pid).get("latlng"):
            p = {**p, "lat": human(pid)["latlng"][0], "lng": human(pid)["latlng"][1]}
        g = google.get(pid, {})
        area_id = p.get("area_hint") or nearest_area(p["lat"], p["lng"], areas)
        name_ar = p.get("name_ar") if p.get("name_ar") and p.get("name_ar") != name else None

        if p["kind"] == "hotel":
            if not pricing.looks_like_hotel(name):
                stats["skipped"] += 1
                continue
            tier = pricing.hotel_tier(name, p.get("stars"))
            price, src = pricing.HOTEL_RATE_BY_TIER[tier], "estimate: tier rule"
            if g.get("price_level"):
                tier = {1: "economy", 2: "midscale", 3: "upscale", 4: "luxury"}[g["price_level"]]
                price, src = pricing.HOTEL_RATE_BY_TIER[tier], "estimate: google price level"
            stars = int(float(p["stars"])) if (p.get("stars") or "").replace(".", "").isdigit() else None
            db.execute("INSERT INTO hotel VALUES (" + ",".join("?" * 21) + ")", (
                "h-" + pid, cid, area_id, name, name_ar, stars, tier, price, src,
                g.get("lat", p["lat"]), g.get("lng", p["lng"]), p.get("address"), p.get("website"),
                "osm+google" if g else "osm", p["osm_id"], g.get("place_id"), g.get("rating"),
                g.get("rating_count"), g.get("photo_ref"), g.get("maps_url"), None))
            stats["hotel"] += 1
        else:
            kind = "cafe" if p["kind"] == "cafe" or p.get("osm_type") == "cafe" else "restaurant"
            tags = pricing.restaurant_tags(name, p.get("cuisine"), kind)
            if kind == "cafe":
                level, cost, src = 1, pricing.CAFE_COST, "estimate: cafe rule"
            else:
                level = pricing.restaurant_level(name, p.get("cuisine"))
                cost, src = pricing.MEAL_COST_BY_LEVEL[level], "estimate: cuisine rule"
            if g.get("price_range"):
                cost, src = g["price_range"], "google price range"
            elif g.get("price_level") and kind == "restaurant":
                level = g["price_level"]
                cost, src = pricing.MEAL_COST_BY_LEVEL[level], "estimate: google price level"
            db.execute("INSERT INTO restaurant VALUES (" + ",".join("?" * 24) + ")", (
                "r-" + pid, cid, area_id, name, name_ar, kind, p.get("cuisine"),
                pricing.cuisine_ar(p.get("cuisine"), tags, kind), level, cost, src, json.dumps(tags),
                g.get("hours") or p.get("opening_hours"), g.get("lat", p["lat"]), g.get("lng", p["lng"]),
                p.get("address"), "osm+google" if g else "osm", p["osm_id"], g.get("place_id"),
                g.get("rating"), g.get("rating_count"), g.get("photo_ref"), g.get("maps_url"), None))
            stats["restaurant"] += 1


def insert_curated_places(db, places, city, areas, google, stats):
    """Riyadh, Makkah, Madinah, Dammam, Khobar: hand-curated places with approximate coordinates.
    Prices use the same estimate rules as Jeddah; Google Places (if connected) corrects them."""
    cid, slug = city["id"], city["slug"]
    n = {"hotel": 0, "restaurant": 0}
    for p in places:
        kind = p["kind"]
        group = "hotel" if kind == "hotel" else "restaurant"
        n[group] += 1
        pid = p.get("id") or f"{slug}-{n[group]:02d}"
        g = google.get(pid, {})
        h, v = human(pid), verified(pid)
        if h.get("remove"):
            stats["skipped"] += 1
            continue
        if h.get("latlng"):
            (lat, lng), source = h["latlng"], "curated+checked by hand"
        elif g.get("lat"):
            lat, lng, source = g["lat"], g["lng"], "curated+google"
        elif v:
            lat, lng, source = v["lat"], v["lng"], "curated+osm (verified)"
        else:
            (lat, lng), source = p["latlng"], p.get("latlng_source") or "curated"
        moved = source != "curated" and p.get("latlng") and haversine_km((lat, lng), p["latlng"]) > 1.0
        area_id = nearest_area(lat, lng, areas) if moved or not p.get("area") else p["area"]
        note = h.get("note") or p.get("note") or (None if source != "curated" else CURATED_NOTE)
        if not p.get("hours") and v.get("opening_hours"):
            p = {**p, "hours": v["opening_hours"]}
        if kind == "hotel":
            tier = p.get("tier") or pricing.hotel_tier(p["name"], str(p.get("stars") or ""))
            price, src = pricing.HOTEL_RATE_BY_TIER[tier], "estimate: tier rule"
            if g.get("price_level"):
                tier = {1: "economy", 2: "midscale", 3: "upscale", 4: "luxury"}[g["price_level"]]
                price, src = pricing.HOTEL_RATE_BY_TIER[tier], "estimate: google price level"
            db.execute("INSERT INTO hotel VALUES (" + ",".join("?" * 21) + ")", (
                "h-" + pid, cid, area_id, p["name"], p.get("name_ar"), p.get("stars"), tier, price, src,
                lat, lng, None, p.get("website"), source, None, g.get("place_id"), g.get("rating"),
                g.get("rating_count"), g.get("photo_ref"), g.get("maps_url"), note))
            stats["hotel"] += 1
        else:
            tags = pricing.restaurant_tags(p["name"], p.get("cuisine"), kind)
            tags += [t for t in p.get("tags", []) if t not in tags]
            if kind == "cafe":
                level, cost, src = 1, pricing.CAFE_COST, "estimate: cafe rule"
            else:
                level = p.get("level") or pricing.restaurant_level(p["name"], p.get("cuisine"))
                cost, src = pricing.MEAL_COST_BY_LEVEL[level], "estimate: cuisine rule"
            if g.get("price_range"):
                cost, src = g["price_range"], "google price range"
            elif g.get("price_level") and kind == "restaurant":
                level = g["price_level"]
                cost, src = pricing.MEAL_COST_BY_LEVEL[level], "estimate: google price level"
            db.execute("INSERT INTO restaurant VALUES (" + ",".join("?" * 24) + ")", (
                "r-" + pid, cid, area_id, p["name"], p.get("name_ar"), kind, p.get("cuisine"),
                pricing.cuisine_ar(p.get("cuisine"), tags, kind), level, cost, src, json.dumps(tags),
                g.get("hours") or p.get("hours"), lat, lng, None, source, None, g.get("place_id"),
                g.get("rating"), g.get("rating_count"), g.get("photo_ref"), g.get("maps_url"), note))
            stats["restaurant"] += 1


def main():
    cities = load_json(SEED / "cities.json", [])
    osm = load_json(RAW / "osm_places.json", {"attractions": {}, "places": []})
    google = load_json(RAW / "google_enrich.json", {})  # {our_id: {...}}  (official Places API, if ever connected)
    google.update(load_json(RAW / "google_maps_enrich.json", {}))  # Google Maps via SerpApi (collect.google_maps_serp)
    VERIFY.update(load_json(RAW / "osm_verify.json", {}))
    OVERRIDES.update({k: v for k, v in load_json(SEED / "location_overrides.json", {}).items() if not k.startswith("_")})

    if DB_PATH.exists():
        DB_PATH.unlink()
    db = sqlite3.connect(DB_PATH)
    db.executescript(SCHEMA)

    for city in cities:
        cid, slug = city["id"], city["slug"]
        folder = SEED / slug
        areas = load_json(folder / "areas.json", [])
        attractions = load_json(folder / "attractions.json", [])
        events = load_json(folder / "events.json", [])
        places = load_json(folder / "places.json", [])
        places += load_json(folder / "places_google.json", {}).get("places", [])  # Google Maps via SerpApi
        stats = {"attraction": 0, "hotel": 0, "restaurant": 0, "skipped": 0}

        db.execute("INSERT INTO city VALUES (?,?,?,?,?,?,?,?,?,?)", (
            cid, slug, city["name_en"], city["name_ar"], city["region_en"], city["region_ar"],
            city["description_en"], None, *city["center"]))
        for a in areas:
            db.execute("INSERT INTO area VALUES (?,?,?,?,?,?,?,?,?,?)", (
                a["id"], cid, a["name_ar"], a["name_en"], a["lede_ar"], *a["center"], a.get("order", 99),
                json.dumps(a.get("words", []), ensure_ascii=False), a.get("plan_word") or a["name_ar"]))

        for a in attractions:
            insert_attraction(db, a, cid, areas, osm["attractions"] if slug == "jeddah" else {}, google, stats)
        if slug == "jeddah":
            insert_osm_places(db, osm["places"], cid, areas, google, stats)
        insert_curated_places(db, places, city, areas, google, stats)

        for e in events:
            db.execute("INSERT INTO event VALUES (" + ",".join("?" * 17) + ")", (
                e["id"], cid, e["area"], e["name_ar"], e["name_en"], e["season_ar"], json.dumps(e["months"]),
                e["venue_ar"], json.dumps(e["tags"]), e["desc_ar"], int(e["dates_confirmed"]),
                e.get("date_start"), e.get("date_end"), e.get("dates_source_url"), e.get("source_url"),
                e.get("tickets_url"), e.get("tickets_source")))
        print(f"  {city['name_en']:<10} {stats}")

    db.commit()
    print(f"Built {DB_PATH.name}")
    for row in db.execute("SELECT c.slug, h.tier, COUNT(*) FROM hotel h JOIN city c USING(city_id) GROUP BY 1,2"):
        print("  hotels", row)
    db.close()


if __name__ == "__main__":
    main()
