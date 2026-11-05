"""
The AI agent entry point — mirrors the report's sequence diagram (Fig. 5.3):
  analyzeRequest(query) → query database → map coordinates → itinerary + cost breakdown.
"""
from __future__ import annotations

import time

from agent import llm, writer
from agent.data import DEFAULT_CITY, get_store, haversine_km
from agent.intent import CITY_SLUGS, Intent, describe, rule_parse
from agent.planner import INTEREST_TAG_WEIGHTS, Planner
from agent.respond import out_of_scope_reply, plan_reply, recommend_reply, smalltalk_reply


def understand(message: str, city: str = DEFAULT_CITY) -> Intent:
    if llm.available():
        try:
            return llm.llm_parse(message, city)
        except Exception as e:  # API down / timeout / bad output → never fail the user
            it = rule_parse(message, city)
            it.parser = f"rules (llm error: {type(e).__name__})"
            return it
    return rule_parse(message, city)


def apply_adjustments(it: Intent, adj: dict) -> tuple[Intent, dict]:
    """UI controls (budget slider, hotel level, food level, days…) override the parsed intent."""
    locks = {}
    if not adj:
        return it, locks
    if adj.get("budget_sar"):
        it.budget_sar = float(adj["budget_sar"])
    if adj.get("days"):
        it.days = max(1, min(int(adj["days"]), 7))
        it.needs_hotel = it.needs_hotel or it.days > 1
        it.nights = None
    if adj.get("travelers"):
        it.travelers = max(1, min(int(adj["travelers"]), 12))
    if adj.get("style") in ("economy", "balanced", "premium"):
        it.style = adj["style"]
    if adj.get("hotel_tier") in ("economy", "midscale", "upscale", "luxury"):
        locks["hotel_tier"] = adj["hotel_tier"]
        it.needs_hotel = True
    if adj.get("food_level") in (1, 2, 3, 4):
        locks["food_level"] = adj["food_level"]
    it.understood_ar = describe(it)
    return it, locks


def recommend(it: Intent, store, limit=6):
    interests = it.interests or store.default_interests
    scored = []
    for a in store.attractions:
        s = sum(w for i in interests for t, w in INTEREST_TAG_WEIGHTS.get(i, {}).items() if t in a["tags"])
        if "shopping" in a["tags"] and "shopping" not in interests:
            s -= 2.5
        if it.group == "family" and not a["family"]:
            s -= 5
        if a["area_id"] in it.areas:
            s += 2
        scored.append((s, a))
    top = [a for s, a in sorted(scored, key=lambda t: -t[0]) if s > 0][:limit]
    out = []
    for a in top:
        here = (a["lat"], a["lng"])
        rest = [r for r in store.restaurants if r["kind"] == "restaurant"]
        if it.style == "economy":
            rest = [r for r in rest if r["price_level"] <= 2] or rest
        near = min(rest, key=lambda r: haversine_km(here, (r["lat"], r["lng"])) - (0.4 if "local" in r["tags"] else 0))
        out.append({
            "id": a["id"], "name": a["name_ar"], "type_ar": a["type_ar"], "area_ar": store.area_name(a["area_id"]),
            "desc_ar": a["desc_ar"], "why_ar": a["why_ar"], "lat": a["lat"], "lng": a["lng"],
            "fee": a["entry_fee"], "family": bool(a["family"]),
            "nearby_restaurant": {"id": near["id"], "name": store.display_name(near), "cuisine_ar": near["cuisine_ar"],
                                  "km": round(haversine_km(here, (near["lat"], near["lng"])), 1),
                                  "avg_cost": near["avg_cost"], "lat": near["lat"], "lng": near["lng"]},
        })
    return out


def handle(message: str = "", adjustments: dict | None = None, previous: dict | None = None,
           intent: dict | None = None, city: str | None = None, lang: str = "ar") -> dict:
    """city = the city open in the interface; a city named in the message overrides it.
    lang = the interface language; Claude's reply (T6) is written in it."""
    t0 = time.time()
    store = get_store()
    default_city = city if city in CITY_SLUGS else DEFAULT_CITY
    if intent:  # re-plan from an intent the UI already has (budget slider etc.) — no second LLM call
        it = Intent(**{k: v for k, v in intent.items() if k in Intent.__dataclass_fields__})
        if it.city not in CITY_SLUGS:
            it.city = default_city
    else:
        it = understand(message, default_city)
    it, locks = apply_adjustments(it, adjustments or {})
    view = store.for_city(it.city)

    resp = {"intent": it.to_dict(), "mode": it.mode, "city": it.city}
    if it.mode == "out_of_scope":
        resp["reply_ar"] = out_of_scope_reply(it)
    elif it.mode == "smalltalk":
        resp["reply_ar"] = smalltalk_reply(it)
    elif it.mode == "recommend":
        places = recommend(it, view)
        resp["places"] = places
        resp["reply_ar"] = recommend_reply(it, places)
    else:
        plan = Planner(view).build(it, locks=locks, previous=previous)
        resp["plan"] = plan
        resp["reply_ar"] = plan_reply(it, plan, locks)
    if message and not intent:  # a new request (not a slider re-plan) → Claude writes the reply, checked
        writer.write(it, resp, store, "en" if lang == "en" else "ar")
    resp["elapsed_ms"] = round((time.time() - t0) * 1000)
    return resp
