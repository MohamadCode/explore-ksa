"""Read-only access to the places database. The dataset is small, so it is loaded once into memory.

`Store` holds every city; `store.for_city(slug)` returns a `CityView` with the same interface
(areas, attractions, hotels, restaurants, events, by_id, nearby…) limited to one city, so the
planner and recommender work on one city at a time without knowing others exist."""
import json
import math
import sqlite3
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "explore_ksa.db"
CITIES_JSON = ROOT / "data" / "seed" / "cities.json"

SLOT_AR = {"morning": "الصباح", "lunch": "الغداء", "afternoon": "العصر", "evening": "المساء", "dinner": "العشاء"}
SLOT_TIME = {"morning": "09:30", "lunch": "13:00", "afternoon": "16:30", "evening": "18:30", "dinner": "20:30"}
DEFAULT_CITY = "jeddah"


def haversine_km(a, b):
    lat1, lng1, lat2, lng2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


@lru_cache(maxsize=1)
def load_cities() -> dict:
    """City registry (seed file) keyed by slug, in display order."""
    return {c["slug"]: c for c in json.loads(CITIES_JSON.read_text("utf-8"))}


def _rows(db, sql):
    cur = db.execute(sql)
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


class _Lookup:
    def area_name(self, area_id):
        return self.areas[area_id]["name_ar"] if area_id in self.areas else self.fallback_name

    def display_name(self, item):
        return item.get("name_ar") or item.get("name")

    def nearby(self, item, kinds=("attraction", "restaurant", "cafe", "hotel"), limit=6, max_km=2.5):
        here = (item["lat"], item["lng"])
        pool = [x for x in self.attractions + self.restaurants + self.hotels
                if x["id"] != item["id"] and (x.get("kind") in kinds)]
        scored = [(haversine_km(here, (x["lat"], x["lng"])), x) for x in pool]
        return [(round(d, 2), x) for d, x in sorted(scored, key=lambda t: t[0]) if d <= max_km][:limit]


class CityView(_Lookup):
    def __init__(self, store, slug):
        self.slug = slug
        self.city = store.cities[slug]
        self.fallback_name = self.city["name_ar"]
        self.center = tuple(self.city["center"])
        self.default_interests = list(self.city["default_interests"])
        self.areas = {k: a for k, a in store.areas.items() if a["city"] == slug}
        self.attractions = [x for x in store.attractions if x["city"] == slug]
        self.hotels = [x for x in store.hotels if x["city"] == slug]
        self.restaurants = [x for x in store.restaurants if x["city"] == slug]
        self.events = [x for x in store.events if x["city"] == slug]
        self.by_id = store.by_id  # global: ids are unique across cities


class Store(_Lookup):
    def __init__(self, db_path=DB_PATH):
        if not Path(db_path).exists():
            raise FileNotFoundError(f"{db_path} not found — run `python -m collect.build_db` first.")
        db = sqlite3.connect(db_path)
        slug_of = {r["city_id"]: r["slug"] for r in _rows(db, "SELECT city_id, slug FROM city")}
        self.areas = {a["area_id"]: a for a in _rows(db, "SELECT * FROM area ORDER BY city_id, rowid")}
        self.attractions = _rows(db, "SELECT * FROM attraction")
        self.hotels = _rows(db, "SELECT * FROM hotel")
        self.restaurants = _rows(db, "SELECT * FROM restaurant")
        self.events = _rows(db, "SELECT * FROM event")
        db.close()
        cities = load_cities()
        self.cities = {s: cities[s] for s in cities if s in slug_of.values()}
        self.fallback_name = "السعودية"
        for a in self.areas.values():
            a["city"] = slug_of[a["city_id"]]
            a["words"] = json.loads(a["words"] or "[]")
        for a in self.attractions:
            a["slots"] = json.loads(a["slots"])
            a["tags"] = json.loads(a["tags"])
            a["kind"] = "attraction"
            a["id"] = a["attraction_id"]
            a["city"] = slug_of[a["city_id"]]
        for h in self.hotels:
            h["kind"] = "hotel"
            h["id"] = h["hotel_id"]
            h["city"] = slug_of[h["city_id"]]
        for r in self.restaurants:
            r["tags"] = json.loads(r["tags"])
            r["id"] = r["rest_id"]
            r["city"] = slug_of[r["city_id"]]
        for e in self.events:
            e["months"] = json.loads(e["months"])
            e["tags"] = json.loads(e["tags"])
            e["city"] = slug_of[e["city_id"]]
        self.by_id = {x["id"]: x for x in self.attractions + self.hotels + self.restaurants}
        self._views = {}

    def for_city(self, slug) -> CityView:
        slug = slug if slug in self.cities else DEFAULT_CITY
        if slug not in self._views:
            self._views[slug] = CityView(self, slug)
        return self._views[slug]


@lru_cache(maxsize=1)
def get_store() -> Store:
    return Store()
