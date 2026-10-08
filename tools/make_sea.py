"""
Build the sea polygons drawn on the maps of the Gulf-coast cities (Dammam, Khobar).

Jeddah's sea comes from the OpenStreetMap boundary of the governorate (see collect/export_static.py).
For the Eastern Province there is no such boundary in this repo, so the shoreline comes from
Natural Earth 1:10m land (public domain), clipped to each city's map frame. Natural Earth is
coarse at city scale and leaves out small islands (Tarut, Marjan), so every place in the city
gets a small land patch around it — no marker ever sits in the water.

Run (needs shapely + internet once):  python tools/make_sea.py
Output: data/raw/sea_<city>.json   (list of rings [[lng, lat], ...]; drawn with even-odd fill)
"""
import json
import sqlite3
import sys
import urllib.request
from pathlib import Path

from shapely.geometry import Point, Polygon, box, shape
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parent.parent
NE_URL = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_land.geojson"
CACHE = ROOT / "data" / "raw" / "ne_10m_land_gulf.geojson"
GULF = box(49.6, 25.8, 50.8, 26.9)   # clip Natural Earth once to the Eastern Province coast
CITIES = {"dammam": 5, "khobar": 6}
PAD = 0.25                            # degrees around the city frame
POI_PATCH = 0.0025                    # ~250 m land patch around every place (invisible when already on land)
# Islands Natural Earth leaves out, as rough outlines [(lat, lng), ...] — approximate, for orientation only
ISLANDS = {"dammam": [
    [(26.615, 50.040), (26.611, 50.064), (26.599, 50.084), (26.581, 50.094), (26.561, 50.090), (26.546, 50.081),
     (26.539, 50.066), (26.544, 50.047), (26.559, 50.032), (26.579, 50.026), (26.600, 50.029)],      # Tarut island
    [(26.4535, 50.0925), (26.4540, 50.0990), (26.4505, 50.1010), (26.4472, 50.0985), (26.4478, 50.0930)],  # Marjan
]}


def land():
    if not CACHE.exists():
        print("downloading Natural Earth 10m land…")
        g = json.loads(urllib.request.urlopen(NE_URL, timeout=120).read())
        parts = [shape(f["geometry"]).intersection(GULF) for f in g["features"]]
        geom = unary_union([p for p in parts if not p.is_empty])
        CACHE.write_text(json.dumps({"type": "Feature", "properties": {"source": "Natural Earth 1:10m land"},
                                     "geometry": geom.__geo_interface__}))
    return shape(json.loads(CACHE.read_text())["geometry"])


def rings(geom):
    out = []
    for poly in getattr(geom, "geoms", [geom]):
        if poly.is_empty:
            continue
        out.append([[round(x, 4), round(y, 4)] for x, y in poly.exterior.coords])
        out += [[[round(x, 4), round(y, 4)] for x, y in r.coords] for r in poly.interiors]
    return out


def main():
    seeds = json.loads((ROOT / "data" / "seed" / "cities.json").read_text("utf-8"))
    db = sqlite3.connect(ROOT / "data" / "explore_ksa.db")
    L = land()
    for slug, cid in CITIES.items():
        c = next(x for x in seeds if x["slug"] == slug)
        (la0, ln0), (la1, ln1) = c["bbox"]
        frame = box(ln0 - PAD, la0 - PAD, ln1 + PAD, la1 + PAD)
        pts = [r for t in ("attraction", "hotel", "restaurant")
               for r in db.execute(f"SELECT lat, lng FROM {t} WHERE city_id=?", (cid,))]
        patches = unary_union([Point(lng, lat).buffer(POI_PATCH, 32) for lat, lng in pts] +
                              [Polygon([(lng, lat) for lat, lng in ring]).buffer(0.001, 16) for ring in ISLANDS.get(slug, [])])
        sea = frame.difference(unary_union([L.intersection(frame), patches])).simplify(0.0003)
        out = ROOT / "data" / "raw" / f"sea_{slug}.json"
        out.write_text(json.dumps(rings(sea)))
        print(f"{slug}: {len(rings(sea))} rings, {sum(map(len, rings(sea)))} points → {out.name}")


if __name__ == "__main__":
    sys.exit(main())
