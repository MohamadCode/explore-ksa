"""
Export the database to static/data.js so the interface can render places and maps
without extra API calls (and so the static preview works with no server).

Run after build_db:  python -m collect.export_static
"""
import json
from pathlib import Path

from agent.data import Store

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "static" / "data.js"
RAW = ROOT / "data" / "raw"
BOUNDARY = RAW / "jeddah_boundary.geojson"

ATTR_FIELDS = ["id", "city", "name_ar", "name", "type_ar", "area_id", "entry_fee", "fee_is_estimate", "duration_min",
               "slots", "tags", "desc_ar", "why_ar", "hours_ar", "family", "indoor", "lat", "lng", "location_note",
               "rating", "rating_count", "photo_ref", "maps_url", "source_name", "source_url"]
HOTEL_FIELDS = ["id", "city", "name", "name_ar", "tier", "stars", "price_per_night", "price_source", "area_id", "lat",
                "lng", "website", "rating", "rating_count", "maps_url", "photo_ref", "location_note", "source"]
REST_FIELDS = ["id", "city", "name", "name_ar", "kind", "cuisine", "cuisine_ar", "price_level", "avg_cost", "price_source", "tags",
               "hours", "area_id", "lat", "lng", "rating", "rating_count", "maps_url", "photo_ref", "location_note", "source"]
CITY_FIELDS = ["slug", "name_ar", "name_en", "region_ar", "center", "bbox", "coord_ar", "headline_ar", "lede_ar",
               "map_alt_ar", "map_cap_ar", "areas_note_ar", "sea_label_ar", "sea_side", "words", "hint_words", "default_interests",
               "examples", "curated", "plan_placeholder_ar", "data_note_ar",
               "coord_en", "headline_en", "lede_en", "map_cap_en", "areas_note_en", "examples_en", "curated_en",
               "plan_placeholder_en", "sea_label_en", "region_en", "transport", "official_stats", "webook_url"]
EVENT_FIELDS = ["dates_confirmed", "date_start", "date_end", "dates_source_url", "source_url", "tickets_url", "tickets_source"]


def pick(row, fields):
    out = {}
    for f in fields:
        v = row.get(f)
        if v not in (None, "", []):
            out[f] = v
    return out


def jeddah_sea():
    """The boundary ring runs around the whole governorate. Split it at its northern and southern
    extremes and keep the western half: that chain is the Red Sea shoreline (creek and piers included).
    Closing it far to the west gives a polygon of sea; everything else on the map is land."""
    if not BOUNDARY.exists():
        return []
    g = json.loads(BOUNDARY.read_text())
    polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
    ring = max((p[0] for p in polys), key=len)[:-1]
    n_i = max(range(len(ring)), key=lambda i: ring[i][1])
    s_i = min(range(len(ring)), key=lambda i: ring[i][1])
    a = [ring[(n_i + k) % len(ring)] for k in range((s_i - n_i) % len(ring) + 1)]
    b = [ring[(s_i + k) % len(ring)] for k in range((n_i - s_i) % len(ring) + 1)][::-1]
    chain = min((a, b), key=lambda c: sum(x for x, _ in c) / len(c))  # the western path = the shore
    west = 38.5
    poly = chain + [[west, chain[-1][1]], [west, chain[0][1]]]
    return [[[round(x, 4), round(y, 4)] for x, y in poly]]


def sea_for(slug):
    if slug == "jeddah":
        return jeddah_sea()
    f = RAW / f"sea_{slug}.json"  # Gulf cities: tools/make_sea.py
    return json.loads(f.read_text()) if f.exists() else []


def photos():
    """Free Wikimedia Commons photos with credit (collect/wiki_photos.py)."""
    f = RAW / "wiki_photos.json"
    if not f.exists():
        return {}
    return {k: {"photo_url": v["thumb"], "photo_credit": v["artist"], "photo_license": v["license"],
                "photo_license_url": v.get("license_url"), "photo_page": v["page"]}
            for k, v in json.loads(f.read_text("utf-8")).items()}


def google_photos():
    """Google Maps photos (via SerpApi, collect/google_maps_serp.py): shown from Google's own link with credit."""
    f = RAW / "google_maps_enrich.json"
    if not f.exists():
        return {}
    return {k: {"photo_url": v["photo_url"], "photo_src": "google", "photo_page": v.get("maps_url")}
            for k, v in json.loads(f.read_text("utf-8")).items() if v.get("photo_url")}


def english(slug):
    f = ROOT / "data" / "seed" / slug / "en.json"
    return json.loads(f.read_text("utf-8")) if f.exists() else {"areas": {}, "attractions": {}, "events": {}}


def main():
    s = Store()
    en = {slug: english(slug) for slug in s.cities}
    pics = photos()
    gpics = google_photos()
    cities = []
    for slug, c in s.cities.items():
        v = s.for_city(slug)
        cities.append({**pick(c, CITY_FIELDS), "sea": sea_for(slug),
                       "counts": {"attractions": len(v.attractions), "hotels": len(v.hotels),
                                  "restaurants": len(v.restaurants)}})
    # Booking.com / Expedia ids per hotel (collect/hotel_links.py): the buttons open the exact hotel.
    links = ROOT / "data" / "seed" / "hotel_links.json"
    booking_ids = {hid: {k: v[k] for k in ("booking_id", "booking_page", "expedia_id") if v.get(k)}
                   for hid, v in (json.loads(links.read_text(encoding="utf-8")) if links.exists() else {}).items()}
    data = {
        "cities": cities,
        "areas": [{"id": a["area_id"], "city": a["city"], "name_ar": a["name_ar"], "name_en": a["name_en"],
                   "lede_ar": a["lede_ar"], "lat": a["lat"], "lng": a["lng"], "order": a["sort"],
                   "words": a["words"], "plan_word": a["plan_word"],
                   "lede_en": en[a["city"]]["areas"].get(a["area_id"])} for a in s.areas.values()],
        "attractions": [{**pick(a, ATTR_FIELDS), **(pics.get(a["id"]) or gpics.get(a["id"], {})),
                         **{f"{k}_en": v for k, v in en[a["city"]]["attractions"].get(a["id"], {}).items()}}
                        for a in s.attractions],
        "hotels": [{**pick(h, HOTEL_FIELDS), **gpics.get(h["id"][2:], {}), **booking_ids.get(h["id"], {})} for h in s.hotels],
        "restaurants": [{**pick(r, REST_FIELDS), **gpics.get(r["id"][2:], {})} for r in s.restaurants],
        "events": [{"id": e["event_id"], "city": e["city"],
                    **{k: e[k] for k in ("name_ar", "name_en", "season_ar", "months", "venue_ar", "desc_ar", "area_id")},
                    **pick(e, EVENT_FIELDS),
                    **{f"{k}_en": v for k, v in en[e["city"]]["events"].get(e["event_id"], {}).items()}}
                   for e in s.events],
    }
    OUT.write_text("/* generated by collect/export_static.py — do not edit */\nwindow.EJ_DATA = "
                   + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n", "utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
