"""
Plan B photos (no Google key needed): free photos of attractions from Wikimedia Commons.

A photo is only taken when we know EXACTLY which place it shows: the attraction must have
a Wikidata ID, either from the OpenStreetMap object that collect.osm_verify matched to it
(OSM's "wikidata" tag) or written by hand in the seed file ("wikidata": "Q..."). The photo is
that Wikidata item's image (P18) on Wikimedia Commons.
Each photo keeps its author and licence, which the site shows under the photo
(Creative Commons licences require this credit).

Output: data/raw/wiki_photos.json  {attraction_id: {thumb, page, artist, license, license_url, article}}
Run:    python -m collect.wiki_photos          (cached in data/raw/wiki_cache.json; safe to re-run)
Note:   Wikimedia rate-limits busy shared servers. If requests keep failing with HTTP 429, run it
        from a normal home connection, or fetch the same two API calls in a browser.
"""
from __future__ import annotations

import html
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from collect.osm_verify import sim

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "data" / "seed"
RAW = ROOT / "data" / "raw"
OUT = RAW / "wiki_photos.json"
CACHE = RAW / "wiki_cache.json"
UA = "ExploreKSA-SEU-senior-project/1.0 (https://github.com/MohamadCode/explore-ksa; student project)"
RADIUS_M = 1500
# Checked by hand and left out: the Wikidata image doesn't show the place.
EXCLUDE = {
    "dmm-marjan": "OSM's wikidata tag points to Al Marjan Island in Ras Al Khaimah (UAE), not Dammam's Marjan Island",
    "ruh-national-museum": "Wikidata image is a manuscript, not the museum",
}
MIN_SIM = 0.7

_cache = json.loads(CACHE.read_text("utf-8")) if CACHE.exists() else {}


def get(url: str, params: dict) -> dict:
    full = url + "?" + urllib.parse.urlencode({**params, "format": "json"})
    if full in _cache:
        return _cache[full]
    req = urllib.request.Request(full, headers={"User-Agent": UA})
    for attempt in range(8):
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                data = json.loads(r.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as e:
            if e.code == 429:              # Wikimedia rate limit: back off and retry
                time.sleep(5 * (attempt + 1))
                continue
            print(f"  ! {e.code} {full[:90]}")
            return {}
        except Exception as e:
            print(f"  ! {e}")
            time.sleep(3)
    else:
        return {}                          # not cached, so a later run retries
    _cache[full] = data
    CACHE.write_text(json.dumps(_cache, ensure_ascii=False), "utf-8")
    time.sleep(0.3)
    return data


def nearby_articles(lang: str, lat: float, lng: float) -> list[dict]:
    d = get(f"https://{lang}.wikipedia.org/w/api.php", {
        "action": "query", "list": "geosearch", "gscoord": f"{lat}|{lng}", "gsradius": RADIUS_M, "gslimit": 40})
    return (d.get("query") or {}).get("geosearch", [])


def page_props(lang: str, title: str) -> dict:
    d = get(f"https://{lang}.wikipedia.org/w/api.php", {"action": "query", "titles": title, "prop": "pageprops"})
    pages = (d.get("query") or {}).get("pages", {})
    return next(iter(pages.values()), {}).get("pageprops", {}) if pages else {}


def wikidata_image(qid: str) -> str | None:
    d = get(f"https://www.wikidata.org/wiki/Special:EntityData/{qid}.json", {})
    claims = ((d.get("entities") or {}).get(qid) or {}).get("claims", {})
    for c in claims.get("P18", []):
        v = ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if v:
            return v
    return None


def commons_info(filename: str) -> dict | None:
    d = get("https://commons.wikimedia.org/w/api.php", {
        "action": "query", "titles": f"File:{filename}", "prop": "imageinfo",
        "iiprop": "url|extmetadata", "iiurlwidth": 960})
    pages = (d.get("query") or {}).get("pages", {})
    info = (next(iter(pages.values()), {}).get("imageinfo") or [None])[0] if pages else None
    if not info:
        return None
    meta = info.get("extmetadata") or {}
    val = lambda k: re.sub(r"<[^>]+>", "", html.unescape((meta.get(k) or {}).get("value", ""))).strip()
    lic = val("LicenseShortName")
    if not lic or "fair use" in lic.lower() or "non-free" in lic.lower():
        return None
    return {"thumb": info.get("thumburl") or info.get("url"), "page": info.get("descriptionurl"),
            "artist": val("Artist")[:120] or "Unknown author", "license": lic, "license_url": val("LicenseUrl") or None}


def pin_of(a: dict, verify: dict, osm_attr: dict):
    v = verify.get(a["id"]) or {}
    if v.get("apply") and "lat" in v:
        return v["lat"], v["lng"]
    o = osm_attr.get(a["id"])
    if o:
        return o["lat"], o["lng"]
    return tuple(a.get("latlng") or a.get("fallback_latlng") or ()) or None


def main():
    verify = json.loads((RAW / "osm_verify.json").read_text("utf-8")) if (RAW / "osm_verify.json").exists() else {}
    osm_attr = json.loads((RAW / "osm_places.json").read_text("utf-8")).get("attractions", {}) if (RAW / "osm_places.json").exists() else {}
    out = {}
    for city in json.loads((SEED / "cities.json").read_text("utf-8")):
        found = 0
        attractions = json.loads((SEED / city["slug"] / "attractions.json").read_text("utf-8"))
        for a in attractions:
            v = verify.get(a["id"]) or {}
            qid = a.get("wikidata") or (v.get("wikidata") if v.get("apply") else None)
            if not qid or a["id"] in EXCLUDE:
                continue
            fname = wikidata_image(qid)
            info = commons_info(fname) if fname else None
            if info:
                out[a["id"]] = {**info, "wikidata": qid}
                found += 1
        print(f"  {city['name_en']:<10} photos for {found} of {len(attractions)} attractions")
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    print(f"Saved {len(out)} photos → {OUT.relative_to(ROOT)}. Now run: python -m collect.export_static")


if __name__ == "__main__":
    main()
