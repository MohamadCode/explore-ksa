"""
LLM intent extraction with Claude (Anthropic Messages API, tool use).

The model's ONLY job is to read the traveller's message and fill a structured
Intent. It never invents places or prices — the planner does that from the
database. This keeps answers grounded and the budget maths exact.

Set ANTHROPIC_API_KEY to enable. Optional: EXPLORE_LLM_MODEL (defaults to a
fast Haiku model, to stay near the report's "< 3 s response" requirement).
Uses only the standard library, so no extra dependency is needed.
"""
import json
import os
import urllib.request

from agent.intent import AREAS, CITIES, CITY_SLUGS, HOTEL_TIERS, INTERESTS, STYLES, Intent, describe
from agent.data import DEFAULT_CITY

API_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_MODEL = "claude-haiku-4-5-20251001"

_CITY_LIST = ", ".join(f"{s} ({CITIES[s]['name_en']} / {CITIES[s]['name_ar']})" for s in CITY_SLUGS)

SYSTEM = f"""You are the request-understanding step of "Explore Kingdom of Saudi Arabia", a trip planner.
Read the traveller's message (usually Saudi-dialect Arabic) and call set_trip_intent exactly once.
Rules:
- The product covers these cities only: {_CITY_LIST}.
- city: the destination city slug if the message names one of them or a landmark clearly inside one
  (e.g. Diriyah → riyadh, Umrah / Masjid al-Haram → makkah, Quba / the Prophet's Mosque → madinah, Ithra / Dhahran → khobar,
  Al Soudah (السودة) / Rijal Almaa (رجال ألمع) / Al-Muftaha / Habala / Khamis Mushait / Aseer (عسير) → abha,
  Al Hada (الهدا) / Al Shafa (الشفا) / the rose farms (مزارع الورد) / Okaz / Ar-Ruddaf → taif).
  A village, mountain, district or landmark near a covered city belongs to that city: it is NEVER out_of_scope.
  "From Riyadh to Jeddah" → jeddah. Omit city if no destination is named.
- If the user wants a city that is NOT in the list, mode=out_of_scope and set other_city (in Arabic).
- mode=recommend when they ask which places/restaurants suit them without asking for a trip plan; mode=plan when they want a day/trip/itinerary or give a budget or duration; mode=smalltalk for greetings/off-topic.
- budget_sar is the TOTAL budget in Saudi riyals for the whole group and whole trip (e.g. "ألفين" = 2000, "خمسمية" = 500). Omit it if not given.
- days: "يوم كامل" = 1, "يومين" = 2, weekend = 2. If only nights are given, days = nights + 1.
- travelers: count people. Family without a number = 4. "أنا وزوجتي" = 2. Alone/unspecified = 1.
- style: economy if they stress cheap/saving, premium if luxury/fancy, else balanced.
- good_food: true if they ask for a good/nice/special restaurant.
- pace: relaxed if they want calm/quiet/no rush.
- needs_hotel: true for multi-day trips or when they mention a hotel/stay.
- interests: use "religious" for visits to mosques, holy sites, Umrah or Seerah sites.
- Only use the enum values given. Do not guess things that were not said."""

TOOL = {
    "name": "set_trip_intent",
    "description": "Structured understanding of the traveller's request.",
    "input_schema": {
        "type": "object",
        "properties": {
            "mode": {"type": "string", "enum": ["plan", "recommend", "out_of_scope", "smalltalk"]},
            "city": {"type": "string", "enum": CITY_SLUGS, "description": "omit if no destination is named"},
            "budget_sar": {"type": "number", "description": "omit if not given"},
            "days": {"type": "integer", "minimum": 1, "maximum": 7},
            "nights": {"type": "integer", "description": "omit if not given"},
            "travelers": {"type": "integer", "minimum": 1, "maximum": 12},
            "group": {"type": "string", "enum": ["solo", "couple", "family", "friends"]},
            "interests": {"type": "array", "items": {"type": "string", "enum": INTERESTS}},
            "style": {"type": "string", "enum": STYLES},
            "good_food": {"type": "boolean"},
            "pace": {"type": "string", "enum": ["relaxed", "normal"]},
            "needs_hotel": {"type": "boolean"},
            "hotel_tier": {"type": "string", "enum": HOTEL_TIERS, "description": "omit unless a hotel level is requested"},
            "areas": {"type": "array", "items": {"type": "string", "enum": AREAS},
                      "description": "area ids inside the chosen city, only if the user names that area"},
            "other_city": {"type": "string", "description": "only for out_of_scope"},
        },
        "required": ["mode", "days", "travelers", "group", "interests", "style", "good_food", "pace", "needs_hotel"],
    },
}


def api_key() -> str:
    """The key as pasted into Vercel/.env, without the stray spaces, line breaks or quotes copy-paste adds
    (a trailing newline made every call fail with 'Invalid header value')."""
    return (os.environ.get("ANTHROPIC_API_KEY") or "").strip().strip('"').strip("'").strip()


def available() -> bool:
    return bool(api_key())


def llm_parse(text: str, default_city: str = DEFAULT_CITY, timeout: float = 6.0) -> Intent:
    body = {
        "model": os.environ.get("EXPLORE_LLM_MODEL", DEFAULT_MODEL),
        "max_tokens": 400,
        "system": SYSTEM + f"\nThe user is currently browsing: {default_city}.",
        "tools": [TOOL],
        "tool_choice": {"type": "tool", "name": "set_trip_intent"},
        "messages": [{"role": "user", "content": text}],
    }
    req = urllib.request.Request(API_URL, data=json.dumps(body).encode(), method="POST", headers={
        "x-api-key": api_key(),
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        resp = json.loads(r.read().decode())
    block = next(b for b in resp["content"] if b.get("type") == "tool_use")
    return intent_from_tool(block["input"], default_city)


def intent_from_tool(d: dict, default_city: str = DEFAULT_CITY) -> Intent:
    """Validate/clamp the model's output — never trust it blindly."""
    it = Intent(parser="llm")
    it.mode = d.get("mode") if d.get("mode") in ("plan", "recommend", "out_of_scope", "smalltalk") else "plan"
    it.city = d.get("city") if d.get("city") in CITY_SLUGS else (default_city if default_city in CITY_SLUGS else DEFAULT_CITY)
    b = d.get("budget_sar")
    it.budget_sar = float(b) if isinstance(b, (int, float)) and 0 < b < 1_000_000 else None
    it.days = max(1, min(int(d.get("days") or 1), 7))
    it.nights = d.get("nights") if isinstance(d.get("nights"), int) else None
    it.travelers = max(1, min(int(d.get("travelers") or 1), 12))
    it.group = d.get("group") if d.get("group") in ("solo", "couple", "family", "friends") else "solo"
    it.interests = [i for i in d.get("interests") or [] if i in INTERESTS]
    it.style = d.get("style") if d.get("style") in STYLES else "balanced"
    it.good_food = bool(d.get("good_food"))
    it.pace = "relaxed" if d.get("pace") == "relaxed" else "normal"
    it.needs_hotel = bool(d.get("needs_hotel")) or it.days > 1
    it.hotel_tier = d.get("hotel_tier") if d.get("hotel_tier") in HOTEL_TIERS else None
    city_areas = {a for a in AREAS if a in _areas_of(it.city)}
    it.areas = [a for a in d.get("areas") or [] if a in city_areas]
    it.other_city = d.get("other_city") if it.mode == "out_of_scope" else None
    if it.group == "family" and "family" not in it.interests:
        it.interests.append("family")
    it.understood_ar = describe(it)
    return it


def _areas_of(city):
    from agent.intent import CITY_AREAS
    return {a for a, _ in CITY_AREAS[city]}
