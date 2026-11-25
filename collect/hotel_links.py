"""
Booking.com and Expedia IDs for every hotel, so the "check on Booking.com / Expedia" buttons open
the exact hotel instead of a city search.

How: for each hotel we look up its own Google Maps page (by the Google place id already stored for
it, so there is no name guessing) through SerpApi. Google lists "book on ..." links for the hotel;
each one redirects to that hotel on the booking site. We follow the redirect once (no SerpApi cost)
and keep only the site's hotel id:

  Booking.com   searchresults...?dest_id=5766371&dest_type=hotel     -> booking_id 5766371
  Expedia       Hotel-Search?selected=44377495  (also Hotels.com, Orbitz, Travelocity: same
                Expedia Group id)                                     -> expedia_id 44377495

A hotel Google shows no link for keeps no id, and the site hides that button for it.

  cost       1 SerpApi search per hotel, once; already-collected hotels are skipped
  pace       --pace seconds between searches (default 20 = 180 an hour, under Starter's 200)
  output     data/seed/hotel_links.json   (ids + when and how they were found)
             data/raw/hotel_links_raw.json (Google's price links per hotel, for checking)

  python -m collect.hotel_links --from-cache     # hotels already in data/raw/google_maps_cache.json (free)
  python -m collect.hotel_links --limit 5        # a few searches to test
  python -m collect.hotel_links                  # all remaining hotels
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import time
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "explore_ksa.db"
OUT = ROOT / "data" / "seed" / "hotel_links.json"
RAW = ROOT / "data" / "raw" / "hotel_links_raw.json"
MAPS_CACHE = ROOT / "data" / "raw" / "google_maps_cache.json"
ENDPOINT = "https://serpapi.com/search.json"
EXPEDIA_GROUP = ("expedia.", "hotels.com", "orbitz.com", "travelocity.com", "cheaptickets.com", "wotif.", "ebookers.")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def where_to(link: str) -> str:
    """Where Google's link sends the visitor (one hop, nothing downloaded)."""
    req = urllib.request.Request(link, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with _opener.open(req, timeout=20) as r:
            return r.headers.get("Location") or ""
    except urllib.error.HTTPError as e:
        return e.headers.get("Location") or ""
    except Exception:
        return ""


def ids_from(url: str) -> dict:
    """Booking.com / Expedia hotel id from a booking-site URL, if it names one hotel."""
    u = urllib.parse.urlparse(url)
    q = urllib.parse.parse_qs(u.query)
    host = u.netloc.lower()
    if "booking.com" in host:
        if (q.get("dest_type") or [""])[0] == "hotel" and (q.get("dest_id") or [""])[0].isdigit():
            return {"booking_id": q["dest_id"][0]}
        if (q.get("highlighted_hotels") or [""])[0].isdigit():
            return {"booking_id": q["highlighted_hotels"][0]}
    if any(s in host for s in EXPEDIA_GROUP):
        sel = (q.get("selected") or [""])[0]
        if sel.isdigit():
            return {"expedia_id": sel}
        m = re.search(r"\.h(\d+)\.Hotel-Information", u.path)
        if m:
            return {"expedia_id": m.group(1)}
    return {}


def links_of(place: dict) -> list[dict]:
    pr = place.get("pricing") or {}
    return [{"source": o.get("source") or o.get("name") or "", "link": o["link"]}
            for o in (pr.get("all_options") or pr.get("options") or []) if o.get("link")]


def resolve(place: dict) -> tuple[dict, list[dict]]:
    """ids found + the resolved links (kept for checking)."""
    found, seen = {}, []
    opts = links_of(place)
    # only the sites we link to (fewer requests); all of them if Google names the sites differently
    ours = [o for o in opts if re.search(r"booking|expedia|hotels\.com|orbitz|travelocity|cheaptickets", o["source"], re.I)]
    for o in ours or opts:
        to = where_to(o["link"])
        got = ids_from(to)
        seen.append({"source": o["source"], "to": to[:300], **got})
        for k, v in got.items():
            # the site's own link wins over a sister site (Expedia over Hotels.com)
            own = (k == "booking_id" and "booking" in o["source"].lower()) or (k == "expedia_id" and "expedia" in o["source"].lower())
            if k not in found or own:
                found[k] = v
        time.sleep(0.3)
    return found, seen


def hotels() -> list[dict]:
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    return [dict(r) for r in db.execute(
        "SELECT h.hotel_id, h.name, h.name_ar, h.google_place_id, h.website, c.slug AS city "
        "FROM hotel h JOIN city c ON c.city_id = h.city_id ORDER BY c.slug, h.hotel_id")]


def load(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def save(out: dict, raw: dict):
    OUT.write_text(json.dumps(dict(sorted(out.items())), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    RAW.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")


def place_lookup(place_id: str) -> dict:
    key = os.environ.get("SERPAPI_API_KEY")
    if not key:
        raise SystemExit("SERPAPI_API_KEY is not set")
    url = ENDPOINT + "?" + urllib.parse.urlencode({"engine": "google_maps", "place_id": place_id, "hl": "en", "gl": "sa", "api_key": key})
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "explore-ksa/1.0"}), timeout=40) as r:
        data = json.loads(r.read().decode("utf-8").replace(key, "<key>"))
    if data.get("error"):
        raise RuntimeError(data["error"])
    return data.get("place_results") or {}


def record(h: dict, found: dict, via: str) -> dict:
    return {"name": h["name"] or h["name_ar"], "city": h["city"], **found, "via": via, "checked": date.today().isoformat()}


def from_cache(out: dict, raw: dict) -> int:
    """Hotels whose Google Maps page (with price links) is already saved: no searches."""
    cache = load(MAPS_CACHE)
    by_place = {}
    for res in cache.values():
        p = res.get("place_results") or {}
        if p.get("place_id") and links_of(p):
            by_place[p["place_id"]] = p
    n = 0
    for h in hotels():
        p = by_place.get(h["google_place_id"])
        if not p or h["hotel_id"] in out:
            continue
        found, seen = resolve(p)
        out[h["hotel_id"]] = record(h, found, "google maps price links (saved search)")
        raw[h["hotel_id"]] = {"title": p.get("title"), "links": seen}
        n += 1
        print(f"  {h['city']:<8} {out[h['hotel_id']]['name'][:40]:<40} {found}")
    return n


def booking_from_website(h: dict) -> dict:
    """A hotel whose own website field is its Booking.com page: the page name works as well as an id."""
    m = re.match(r"https?://(?:www\.)?booking\.com/hotel/sa/([a-z0-9-]+)", h.get("website") or "")
    return {"booking_page": m.group(1)} if m else {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-cache", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--pace", type=float, default=20.0)
    a = ap.parse_args()
    out, raw = load(OUT), load(RAW)
    if a.from_cache:
        n = from_cache(out, raw)
        save(out, raw)
        print(f"from saved searches: {n} hotels")
        return
    todo = [h for h in hotels() if h["hotel_id"] not in out and h["google_place_id"]]
    if a.limit:
        todo = todo[:a.limit]
    print(f"{len(todo)} hotels to look up ({len(todo)} searches), {a.pace:.0f}s apart")
    done = failed = 0
    for i, h in enumerate(todo):
        try:
            p = place_lookup(h["google_place_id"])
        except Exception as e:                    # out of searches, rate limit, network: stop and keep what we have
            print(f"STOPPED at {h['hotel_id']}: {str(e)[:200]}")
            failed += 1
            if "run out" in str(e).lower() or "limit" in str(e).lower() or failed >= 3:
                break
            continue
        found, seen = resolve(p)
        found = found or booking_from_website(h)
        out[h["hotel_id"]] = record(h, found, "google maps price links")
        raw[h["hotel_id"]] = {"title": p.get("title"), "links": seen}
        done += 1
        print(f"  {i + 1:>3}/{len(todo)} {h['city']:<8} {(h['name'] or h['name_ar'])[:38]:<38} -> {p.get('title', '?')[:38]:<38} {found}")
        save(out, raw)
        if i + 1 < len(todo):
            time.sleep(a.pace)
    save(out, raw)
    have = lambda k: sum(1 for v in out.values() if v.get(k))
    print(f"looked up {done} now; {len(out)} hotels done in all: Booking.com {have('booking_id')}, Expedia {have('expedia_id')}")


if __name__ == "__main__":
    main()
