"""
Live hotel prices from many booking sites, through Google Hotels (via SerpApi).

Google Hotels already compares Booking.com, Agoda, Expedia, Trip.com, the hotel's own site and
others for a given date. SerpApi returns that comparison as JSON, so one request gives the prices
of every site Google shows for one hotel. No booking-site partnership is needed.

  key        SERPAPI_API_KEY (server only: Vercel env var / local .env, never in the browser or git)
  plan       free plan = 250 searches a month; cached and failed searches are not counted
  cost here  1 search per hotel + dates (2 if Google needs a second call for the full price list);
             answers are cached for 6 hours and a daily cap protects the monthly quota.

Without a key everything keeps working: the hotel panel shows the ready search links instead.
Docs: https://serpapi.com/google-hotels-api · https://serpapi.com/google-hotels-property-details
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from difflib import SequenceMatcher

ENDPOINT = "https://serpapi.com/search.json"
CACHE_SECONDS = 6 * 3600
_cache: dict = {}
_daily = {"day": None, "count": 0}
_lock = threading.Lock()


class PriceError(Exception):
    """reason is shown to the browser (no secrets in it)."""
    def __init__(self, reason: str, status: int = 400):
        super().__init__(reason)
        self.reason, self.status = reason, status


def available() -> bool:
    return bool(os.environ.get("SERPAPI_API_KEY"))


def daily_cap() -> int:
    try:
        return int(os.environ.get("LIVE_PRICES_DAILY_CAP", "60"))
    except ValueError:
        return 60


# ---------------------------------------------------------------- input checks
def check_stay(check_in: str, check_out: str, adults) -> tuple[str, str, int, int]:
    try:
        d_in, d_out = date.fromisoformat(check_in), date.fromisoformat(check_out)
        adults = int(adults)
    except (TypeError, ValueError):
        raise PriceError("bad_input")
    nights = (d_out - d_in).days
    today = date.today()
    if d_in < today or (d_in - today).days > 330 or not 1 <= nights <= 30 or not 1 <= adults <= 8:
        raise PriceError("bad_input")
    return d_in.isoformat(), d_out.isoformat(), adults, nights


# ---------------------------------------------------------------- matching
_AR = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ة": "ه", "ى": "ي"})
_DROP = {"hotel", "hotels", "the", "by", "and", "&", "فندق", "فنادق", "al", "el"}


def _norm(s: str) -> str:
    s = re.sub(r"[^\w\s]", " ", (s or "").lower().translate(_AR))
    return " ".join(w for w in s.split() if w not in _DROP)


def name_score(ours: list[str], theirs: str) -> float:
    t = _norm(theirs)
    best = 0.0
    for o in filter(None, map(_norm, ours)):
        ratio = SequenceMatcher(None, o, t).ratio()
        cover = 1.0 if set(o.split()) <= set(t.split()) else 0.0     # every word of our name is in theirs
        best = max(best, ratio, cover * 0.95)
    return round(best, 2)


def _km(a: tuple, b: tuple) -> float:
    import math
    (la1, lo1), (la2, lo2) = a, b
    p = math.pi / 180
    h = math.sin((la2 - la1) * p / 2) ** 2 + math.cos(la1 * p) * math.cos(la2 * p) * math.sin((lo2 - lo1) * p / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


NEAR_KM = 0.25      # a hotel this close to our pin is the same hotel even if Google spells it differently
SAME_AREA_KM = 0.8  # closer than this, a partly matching name is enough
TOO_FAR_KM = 3.0    # further than this it is another branch or another city, whatever the name says


def _fit(p: dict, names: list[str], here: tuple | None) -> tuple | None:
    """(rank, property) if p is our hotel, else None. Google often names a hotel differently from us
    (English vs Arabic, "Braira Al Wezarat" vs "فندق بريرا الوزارات"), so its map position counts too."""
    score = name_score(names, p.get("name", ""))
    gps = p.get("gps_coordinates") or {}
    km = None
    if here and gps.get("latitude") is not None and gps.get("longitude") is not None:
        km = _km(here, (gps["latitude"], gps["longitude"]))
    if km is not None and km > TOO_FAR_KM:
        return None
    if score >= 0.6 or (km is not None and (km <= NEAR_KM or (km <= SAME_AREA_KM and score >= 0.35))):
        return (round(score, 2) + (1 - min(km, 1.0) if km is not None else 0), p)
    return None


def pick_property(data: dict, names: list[str], here: tuple | None = None) -> dict | None:
    """Google answers either with the hotel itself, or with a list to choose from."""
    if data.get("name") and (data.get("prices") or data.get("featured_prices") or data.get("property_token")):
        return data if _fit(data, names, here) else None
    fits = [(f[0], -i, f[1]) for i, p in enumerate(data.get("properties") or [])
            if p.get("type", "hotel") == "hotel" and (f := _fit(p, names, here))]
    return max(fits, key=lambda f: (f[0], f[1]))[2] if fits else None


# ---------------------------------------------------------------- offers
def _num(x):
    return x if isinstance(x, (int, float)) and x > 0 else None


def offers_of(prop: dict, nights: int) -> list[dict]:
    """One row per booking site, cheapest first. Featured entries (with rooms/official flag) win over plain ones."""
    rows: dict = {}
    for kind in ("featured_prices", "prices"):
        for p in prop.get(kind) or []:
            site = (p.get("source") or "").strip()
            night = _num((p.get("rate_per_night") or {}).get("extracted_lowest"))
            if not site or not night or site.lower() in rows:
                continue
            total = _num((p.get("total_rate") or {}).get("extracted_lowest")) or round(night * nights)
            rows[site.lower()] = {
                "site": site, "per_night": round(night), "total": round(total),
                "before_taxes": _num((p.get("rate_per_night") or {}).get("extracted_before_taxes_fees")),
                "link": p.get("link") or prop.get("link"), "logo": p.get("logo"),
                "official": bool(p.get("official")), "free_cancellation": bool(p.get("free_cancellation")),
            }
    return sorted(rows.values(), key=lambda r: (r["per_night"], r["site"]))


# ---------------------------------------------------------------- SerpApi call
def _get(params: dict) -> dict:
    key = os.environ.get("SERPAPI_API_KEY")
    if not key:
        raise PriceError("no_key", 503)
    with _lock:
        today = date.today().isoformat()
        if _daily["day"] != today:
            _daily.update(day=today, count=0)
        if _daily["count"] >= daily_cap():
            raise PriceError("daily_cap", 429)
        _daily["count"] += 1
    url = ENDPOINT + "?" + urllib.parse.urlencode({**params, "api_key": key})
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "explore-ksa/1.0"}), timeout=12) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception:
        raise PriceError("upstream", 502)
    if data.get("error"):
        # "Google Hotels hasn't returned any results" is a normal miss; anything else is a provider problem
        if "result" in data["error"].lower():
            raise PriceError("not_found", 404)
        raise PriceError("upstream", 502)
    return data


def live_prices(hotel: dict, city_en: str, check_in: str, check_out: str, adults=2, lang="en", fetch=None) -> dict:
    """→ {"ok": True, "offers": [...], ...}. Raises PriceError. `fetch` is injectable for tests."""
    fetch = fetch or _get
    check_in, check_out, adults, nights = check_stay(check_in, check_out, adults)
    key = (hotel["id"], check_in, check_out, adults)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return {**hit[1], "cached": True}

    names = [hotel.get("name"), hotel.get("name_ar")]
    base = {"engine": "google_hotels", "check_in_date": check_in, "check_out_date": check_out, "adults": adults,
            "currency": "SAR", "gl": "sa", "hl": "ar" if lang == "ar" else "en"}
    data = fetch({**base, "q": f"{hotel.get('name') or hotel.get('name_ar')} {city_en}"})
    here = (hotel["lat"], hotel["lng"]) if hotel.get("lat") and hotel.get("lng") else None
    prop = pick_property(data, names, here)
    if not prop:
        raise PriceError("not_found", 404)
    offers = offers_of(prop, nights)
    if len(offers) < 2 and prop.get("property_token") and not (prop.get("featured_prices") or prop.get("prices", [])[1:]):
        prop = {**prop, **fetch({**base, "q": prop.get("name", ""), "property_token": prop["property_token"]})}
        offers = offers_of(prop, nights)
    if not offers:
        raise PriceError("no_prices", 404)
    out = {
        "ok": True, "hotel_id": hotel["id"], "matched_name": prop.get("name"), "currency": "SAR",
        "check_in": check_in, "check_out": check_out, "adults": adults, "nights": nights,
        "offers": offers, "cheapest": offers[0]["site"],
        "google_link": prop.get("link") or (data.get("search_metadata") or {}).get("google_hotels_url"),
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "provider": "Google Hotels via SerpApi",
    }
    _cache[key] = (time.time(), out)
    return {**out, "cached": False}
