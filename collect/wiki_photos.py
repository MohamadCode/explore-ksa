"""
Plan B photos (no Google key needed): free photos of attractions from Wikimedia Commons.

A photo is only taken when we know EXACTLY which place it shows: the attraction must have
a Wikidata ID, either from the OpenStreetMap object that collect.osm_verify matched to it
(OSM's "wikidata" tag) or written by hand in the seed file ("wikidata": "Q..."). The photo is
that Wikidata item's image (P18) on Wikimedia Commons.
Each photo keeps its author and licence, which the site shows under the photo
(Creative Commons licences require this credit).

A second step covers places with no Wikidata ID (attractions and hotels): a Wikipedia article
(English or Arabic) whose own pin is close to ours and whose title matches the place's name. The
photo is then that article's Wikidata image. Every such match is printed and listed in
data/raw/wiki_matches.json so a person can check it; REJECT holds the ones that turned out wrong.

Output: data/raw/wiki_photos.json  {place_id: {thumb, page, artist, license, license_url, wikidata}}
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
NEAR_M = {"attraction": 1000, "hotel": 400, "restaurant": 200}   # how close the article's pin must be to ours
AREA_M = 10000                                # Wikipedia's largest geosearch radius
NAME_SIM = 0.8                                # how closely the article title must match our name
# Name-and-pin matches checked by hand and left out: {place_id: reason}
REJECT: dict[str, str] = {}

_cache = json.loads(CACHE.read_text("utf-8")) if CACHE.exists() else {}


def get(url: str, params: dict) -> dict:
    full = url + "?" + urllib.parse.urlencode({**params, "format": "json"})
    if full in _cache:
        return _cache[full]
    req = urllib.request.Request(full, headers={"User-Agent": UA})
    for attempt in range(12):
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                data = json.loads(r.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as e:
            if e.code == 429:              # Wikimedia rate limit: wait as long as it asks, then retry
                wait = e.headers.get("Retry-After")
                time.sleep(int(wait) + 1 if wait and wait.isdigit() else 5 * (attempt + 1))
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


def nearby_match(names: list[str], lat: float, lng: float, radius: int) -> dict | None:
    """The Wikipedia article near (lat, lng) whose title best matches one of our names, if close enough."""
    best = None
    for lang in ("en", "ar"):
        for g in nearby_articles(lang, lat, lng):
            if g.get("dist", 1e9) > radius:
                continue
            score = sim([n for n in names if n], [g["title"]])
            if score >= NAME_SIM and (not best or (score, -g["dist"]) > (best["score"], -best["dist"])):
                best = {"lang": lang, "title": g["title"], "dist": round(g["dist"]), "score": round(score, 2)}
    if not best:
        return None
    best["wikidata"] = page_props(best["lang"], best["title"]).get("wikibase_item")
    return best if best["wikidata"] else None


def _km(a, b) -> float:
    from math import asin, cos, radians, sin, sqrt
    (la1, lo1), (la2, lo2) = a, b
    h = sin(radians(la2 - la1) / 2) ** 2 + cos(radians(la1)) * cos(radians(la2)) * sin(radians(lo2 - lo1) / 2) ** 2
    return 12742 * asin(sqrt(h))


def articles_around(pins: list[tuple]) -> dict[str, list[dict]]:
    """Every Wikipedia article (en and ar) near a set of pins, fetched in 10 km circles: a handful of
    calls per city instead of one per place."""
    centres, left = [], list(pins)
    while left:                                   # greedy: each circle covers every pin within 9 km of it
        c = max(left, key=lambda p: sum(_km(p, q) <= 9 for q in left))
        centres.append(c)
        left = [q for q in left if _km(c, q) > 9]
    out = {}
    for lang in ("en", "ar"):
        seen = {}
        for lat, lng in centres:
            d = get(f"https://{lang}.wikipedia.org/w/api.php", {
                "action": "query", "list": "geosearch", "gscoord": f"{lat}|{lng}", "gsradius": AREA_M, "gslimit": 500})
            for g in (d.get("query") or {}).get("geosearch", []):
                seen[g["pageid"]] = g
        out[lang] = list(seen.values())
    return out


def local_match(names: list[str], lat: float, lng: float, radius: int, around: dict) -> dict | None:
    best = None
    for lang, arts in around.items():
        for g in arts:
            dist = _km((lat, lng), (g["lat"], g["lon"])) * 1000
            if dist > radius:
                continue
            score = sim([n for n in names if n], [g["title"]])
            if score >= NAME_SIM and (not best or (score, -dist) > (best["score"], -best["dist"])):
                best = {"lang": lang, "title": g["title"], "dist": round(dist), "score": round(score, 2)}
    if not best:
        return None
    best["wikidata"] = page_props(best["lang"], best["title"]).get("wikibase_item")
    return best if best["wikidata"] else None


def photo_by_name(pid: str, names: list[str], lat, lng, kind: str, matches: dict, around: dict | None = None) -> dict | None:
    if pid in REJECT or pid in EXCLUDE or lat is None or lng is None:
        return None
    m = local_match(names, lat, lng, NEAR_M[kind], around) if around else nearby_match(names, lat, lng, NEAR_M[kind])
    if not m:
        return None
    fname = wikidata_image(m["wikidata"])
    info = commons_info(fname) if fname else None
    if not info:
        return None
    matches[pid] = {"names": names, **m, "file": fname}
    print(f"    {pid:<34} {names[0] or names[-1]!s:<38} ~ {m['lang']}:{m['title']} ({m['dist']} m, {m['score']})")
    return {**info, "wikidata": m["wikidata"]}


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
    out, matches = {}, {}
    for city in json.loads((SEED / "cities.json").read_text("utf-8")):
        found = 0
        attractions = json.loads((SEED / city["slug"] / "attractions.json").read_text("utf-8"))
        for a in attractions:
            v = verify.get(a["id"]) or {}
            qid = a.get("wikidata") or (v.get("wikidata") if v.get("apply") else None)
            info = None
            if qid and a["id"] not in EXCLUDE:
                fname = wikidata_image(qid)
                info = commons_info(fname) if fname else None
                if info:
                    info = {**info, "wikidata": qid}
            if not info:
                pin = pin_of(a, verify, osm_attr) or (None, None)
                info = photo_by_name(a["id"], [a.get("name_en"), a.get("name_ar")], *pin, "attraction", matches)
            if info:
                out[a["id"]] = info
                found += 1
        print(f"  {city['name_en']:<10} photos for {found} of {len(attractions)} attractions")
    from agent.data import get_store
    store = get_store()
    for kind, places in (("hotel", store.hotels), ("restaurant", store.restaurants)):
        found = 0
        for slug in store.cities:
            here = [x for x in places if x.get("city") == slug and x.get("lat") is not None]
            around = articles_around([(x["lat"], x["lng"]) for x in here])
            for x in here:
                info = photo_by_name(x["id"], [x.get("name"), x.get("name_ar")], x["lat"], x["lng"], kind, matches, around)
                if info:
                    out[x["id"]] = info
                    found += 1
        print(f"  {kind.title() + 's':<10} photos for {found} of {len(places)}")
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    (RAW / "wiki_matches.json").write_text(json.dumps(matches, ensure_ascii=False, indent=1), "utf-8")
    print(f"Saved {len(out)} photos → {OUT.relative_to(ROOT)}. Now run: python -m collect.export_static")


if __name__ == "__main__":
    main()
