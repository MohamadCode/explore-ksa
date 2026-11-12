"""
Budget-aware itinerary planner (the AI Engine's "Budget Logic" in report Fig. 5.1).

Deterministic on purpose: the LLM understands the request, but prices, totals
and the "never exceed the budget" guarantee are computed here in code.
It works on one city at a time (a CityView from agent/data.py).

Pipeline
  A. pick attractions per day and slot (interest fit + time-of-day fit + staying close together)
  B. pick a hotel near the day's stops (if the trip needs one)
  C. choose restaurants near each stop at a price level the budget allows
  D. compute transport between consecutive stops (walk if short, otherwise ride-hailing)
  E. repair: while over budget, apply the cheapest-quality-loss downgrade
  F. upgrade: if well under budget (and style allows), spend it on better food / hotel
Dynamic rebalancing: when the user locks one category (e.g. a luxury hotel),
the other categories are re-fitted so the total still fits, and the diff is reported.
"""
from __future__ import annotations

import math
from copy import deepcopy

from agent.data import SLOT_AR, SLOT_TIME, haversine_km
from agent.intent import Intent
from collect.hotel_rates import get_provider
from collect.pricing import CAFE_COST, HOTEL_RATE_BY_TIER, MEAL_COST_BY_LEVEL, TIER_AR, ride_cost, ride_minutes

TIERS = ["economy", "midscale", "upscale", "luxury"]
STYLE_HOTEL = {"economy": "economy", "balanced": "midscale", "premium": "luxury"}
STYLE_MAX_TIER = {"economy": "midscale", "balanced": "upscale", "premium": "luxury"}
STYLE_FOOD = {"economy": (1, 2), "balanced": (2, 3), "premium": (3, 4)}  # (target level, max level)
WALK_KM = 1.2
# Lunch normally sits between the morning and afternoon stops. When that would mean driving out of an area
# and back into it (Rijal Almaa or Al Shafa: no restaurant in the data for 15-20 km), lunch moves after the
# second stop instead, if that saves at least this much straight-line distance.
LATE_LUNCH_SAVES_KM = 10.0
LATE_TIME = {"afternoon": "11:30", "lunch": "14:00"}
LATE_SLOT_AR = {"afternoon": "قبل الظهر"}
DEFAULT_INTERESTS = ["heritage", "sea"]  # Jeddah; each city has its own in data/seed/cities.json

INTEREST_TAG_WEIGHTS = {
    "heritage": {"heritage": 3, "culture": 1.5, "museum": 1},
    "sea": {"sea": 3, "night": 0.5},
    "beach": {"beach": 3.5, "sea": 1},
    "art": {"art": 3, "museum": 1.5, "culture": 1},
    "shopping": {"shopping": 3},
    "family": {"family": 1.5, "indoor": 0.5},
    "relax": {"relax": 2, "sea": 1},
    "night": {"night": 2},
    "religious": {"religious": 3, "heritage": 1},
    "nature": {"nature": 3, "relax": 1},
}


def tier_order(tier):
    """Requested tier first, then the nearest ones (cheaper before dearer) — for cities missing a tier."""
    i = TIERS.index(tier)
    return sorted(TIERS, key=lambda t: (abs(TIERS.index(t) - i), TIERS.index(t) > i))


class Planner:
    def __init__(self, store):
        self.s = store
        self.rates = get_provider()
        self.default_interests = getattr(store, "default_interests", DEFAULT_INTERESTS)
        self.center = getattr(store, "center", (21.5433, 39.1728))
        for a in store.attractions:
            a["lat_lng"] = (a["lat"], a["lng"])

    # ------------------------------------------------------------------ scoring
    def _attraction_score(self, a, slot, it: Intent, prev_loc, day_items, used_types, previous_id):
        if slot not in a["slots"]:
            return None
        interests = it.interests or self.default_interests
        score = 0.5 if "landmark" in a["tags"] else 0.0
        for i in interests:
            for tag, w in INTEREST_TAG_WEIGHTS.get(i, {}).items():
                if tag in a["tags"]:
                    score += w
        if "shopping" in a["tags"] and "shopping" not in interests:
            score -= 2.5
        if "relax" in interests and "shopping" in a["tags"]:
            score -= 1.5
        if it.group == "family" and not a["family"]:
            score -= 3
        if slot == "evening" and "night" in a["tags"]:
            score += 1
        if slot == "afternoon" and a["indoor"]:
            score += 0.4  # Saudi afternoons are hot
        if a["area_id"] in it.areas:
            score += 2
        if a.get("rating"):
            score += (a["rating"] - 4.0) * 2
        if a["type_ar"] in used_types:
            score -= 2.5
        if prev_loc:
            per_km = 0.12 if slot == "evening" else 0.35  # driving to the sea for sunset is worth it
            score -= per_km * haversine_km(prev_loc, (a["lat"], a["lng"]))
        if previous_id and a["id"] == previous_id:
            score += 1.5  # stability when re-planning
        return score

    def _restaurant_score(self, r, meal, it: Intent, anchor, target_level, previous_id):
        interests = it.interests or self.default_interests
        score = 0.0
        if "seafood" in interests and "seafood" in r["tags"]:
            score += 2.5
        elif "sea" in interests and "seafood" in r["tags"]:
            score += 1.0
        if (("local_food" in interests or "heritage" in interests or "religious" in interests)
                and "local" in r["tags"]):
            score += 1.5
        if meal == "dinner" and "sea_view" in r["tags"] and ({"sea", "relax"} & set(interests)):
            score += 1.5
        score -= 1.2 * abs(r["price_level"] - target_level)
        score -= 0.6 * haversine_km(anchor, (r["lat"], r["lng"]))
        if r.get("rating"):
            score += (r["rating"] - 4.0) * 2
        if previous_id and r["id"] == previous_id:
            score += 1.5
        return score

    # ------------------------------------------------------------------ phases
    def _pick_attractions(self, it: Intent, previous, exclude=frozenset(), compact=False):
        """compact=True: after the first stop of each day, stay within ~1.5 km of it (tight budgets)."""
        slots = ["morning", "evening"] if it.pace == "relaxed" else ["morning", "afternoon", "evening"]
        used, days, area_days = set(exclude), [], {}
        for d in range(1, it.days + 1):
            day, prev_loc, used_types = {}, None, set()
            for slot in slots:
                prev_id = (previous or {}).get(f"d{d}-{slot}")
                best, best_score = None, -1e9
                for a in self.s.attractions:
                    if a["id"] in used:
                        continue
                    if compact and day and haversine_km(next(iter(day.values()))["lat_lng"],
                                                        (a["lat"], a["lng"])) > 1.5:
                        continue
                    sc = self._attraction_score(a, slot, it, prev_loc, day, used_types, prev_id)
                    if sc is not None and slot == slots[0]:
                        sc -= 2.0 * area_days.get(a["area_id"], 0)  # start each day somewhere new
                    if sc is not None and sc > best_score:
                        best, best_score = a, sc
                if best:
                    used.add(best["id"])
                    used_types.add(best["type_ar"])
                    day[slot] = best
                    prev_loc = (best["lat"], best["lng"])
            for area in {a["area_id"] for a in day.values()}:
                area_days[area] = area_days.get(area, 0) + 1
            days.append(day)
        return days

    def _rooms(self, it):
        return math.ceil(it.travelers / 4) if it.group == "family" else math.ceil(it.travelers / 2)

    def _nights(self, it):
        if not it.needs_hotel:
            return 0
        return it.nights or max(1, it.days - 1)

    def _pick_hotel(self, tier, attraction_days, previous_id=None):
        pts = [(a["lat"], a["lng"]) for day in attraction_days for a in day.values()]
        center = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)) if pts else self.center
        for t in tier_order(tier):
            pool = [h for h in self.s.hotels if h["tier"] == t]
            if pool:
                return min(pool, key=lambda h: haversine_km(center, (h["lat"], h["lng"])) - (5 if h["id"] == previous_id else 0))
        return None

    def _pick_meal(self, meal, it, anchor, level, used, previous_id, near_km=None):
        everything = [r for r in self.s.restaurants if r["kind"] == "restaurant"]
        pool = [r for r in everything if r["id"] not in used] or everything  # small cities, long trips
        if near_km:
            pool = [r for r in pool if haversine_km(anchor, (r["lat"], r["lng"])) <= near_km] or pool
        best = max(pool, key=lambda r: self._restaurant_score(r, meal, it, anchor, level, previous_id))
        return best

    # ------------------------------------------------------------------ assembly
    def build(self, it: Intent, locks=None, previous=None):
        """locks: {"hotel_tier": str, "food_level": int}; previous: {"d1-morning": id, ..., "hotel": id}"""
        locks = dict(locks or {})
        previous = previous or {}
        if it.hotel_tier and not locks.get("hotel_tier"):
            locks["hotel_tier"] = it.hotel_tier  # "فندق فخم" in the message is a choice, not a suggestion
        exclude = set()
        plan = self._build_once(it, locks, previous, exclude)
        self._repair_soft(plan, it)
        # Still over budget? Drop the most expensive paid attraction and re-plan the whole route
        # (swapping one stop in place can leave meals anchored on the other side of the city).
        while it.budget_sar and plan["total"] > it.budget_sar:
            paid = [e["ref"] for day in plan["days"] for k, e in day.items()
                    if not k.startswith("_") and e["kind"] == "attraction" and (e["ref"]["entry_fee"] or 0) > 0]
            if not paid:
                break
            exclude.add(max(paid, key=lambda a: a["entry_fee"])["id"])
            plan = self._build_once(it, locks, previous, exclude)
            self._repair_soft(plan, it)
        if it.budget_sar and plan["total"] > it.budget_sar:
            plan = self._last_resort(plan, it, locks, previous, exclude)
        plan["feasible"] = not it.budget_sar or plan["total"] <= it.budget_sar
        self._upgrade(plan, it)
        return self._render(plan, it, previous)

    def _last_resort(self, reasonable, it, locks, previous, exclude):
        """Harder cuts, only kept if they actually make the plan fit; otherwise return the
        reasonable plan and let the UI show the gap instead of a degraded day."""
        candidates = [deepcopy(reasonable)]
        # one walkable neighbourhood per day → almost no transport cost
        c = self._build_once(it, locks, previous, exclude, compact=True)
        self._repair_soft(c, it)
        candidates.append(c)
        for c in candidates:
            for cut in (self._cut_dinner_to_cafe, self._cut_dinner, self._cut_afternoon):
                while c["total"] > it.budget_sar and cut(c):
                    self._price(c, it)
                if c["total"] <= it.budget_sar:
                    return c
        return reasonable

    def _build_once(self, it, locks, previous, exclude, compact=False):
        attr_days = self._pick_attractions(it, previous, exclude, compact)

        nights, rooms = self._nights(it), self._rooms(it)
        tier = locks.get("hotel_tier") or it.hotel_tier or STYLE_HOTEL[it.style]
        if nights and it.budget_sar and not locks.get("hotel_tier") and not it.hotel_tier:
            # keep the hotel under ~50% of the budget before we even start
            while TIERS.index(tier) > 0 and HOTEL_RATE_BY_TIER[tier] * nights * rooms > 0.5 * it.budget_sar:
                tier = TIERS[TIERS.index(tier) - 1]
        hotel = self._pick_hotel(tier, attr_days, previous.get("hotel")) if nights else None

        target, max_level = STYLE_FOOD[it.style]
        if it.good_food:
            target = max(target, 2)
        if locks.get("food_level"):
            target = max_level = locks["food_level"]

        # choose a starting price level from the money left after hotel + fees + a transport reserve
        meals_count = it.days * 2
        if it.budget_sar:
            hotel_cost = (self.rates.nightly_rate(hotel)[0] * nights * rooms) if hotel else 0
            fees = sum((a["entry_fee"] or 0) * it.travelers for d in attr_days for a in d.values())
            reserve_transport = it.days * 5 * 22 * math.ceil(it.travelers / 4)
            per_meal = (it.budget_sar - hotel_cost - fees - reserve_transport) / max(1, meals_count * it.travelers)
            affordable = max([lvl for lvl, c in MEAL_COST_BY_LEVEL.items() if c <= per_meal] or [1])
            if not locks.get("food_level"):
                target = min(target, affordable)

        plan = {"days": [], "hotel": hotel, "nights": nights, "rooms": rooms, "tier": tier,
                "food_target": target, "food_max": max_level, "locks": locks}
        used_food = set()
        for d, day in enumerate(attr_days, start=1):
            items = {}
            for slot in ("morning", "afternoon", "evening"):
                if slot in day:
                    items[slot] = {"kind": "attraction", "ref": day[slot]}
            if not day:  # ran out of attractions (long trips): a free day around the hotel / centre
                base = hotel or {"lat": self.center[0], "lng": self.center[1]}
                day = {"_anchor": {"lat": base["lat"], "lng": base["lng"]}}
            morning = day.get("morning") or next(iter(day.values()), None)
            after = day.get("afternoon") or day.get("evening") or morning
            evening = day.get("evening") or after
            day.pop("_anchor", None)
            if morning:
                anchor = ((morning["lat"] + after["lat"]) / 2, (morning["lng"] + after["lng"]) / 2)
                r = self._pick_meal("lunch", it, anchor, target, used_food, previous.get(f"d{d}-lunch"))
                late = False
                if "morning" in day and "afternoon" in day:
                    r, anchor, late = self._late_lunch(it, day, hotel, r, anchor, target, used_food,
                                                       previous.get(f"d{d}-lunch"))
                used_food.add(r["id"])
                items["lunch"] = {"kind": "restaurant", "ref": r, "level": target, "anchor": anchor, "late": late}
            if evening:
                anchor = (evening["lat"], evening["lng"])
                r = self._pick_meal("dinner", it, anchor, target, used_food, previous.get(f"d{d}-dinner"))
                used_food.add(r["id"])
                items["dinner"] = {"kind": "restaurant", "ref": r, "level": target, "anchor": anchor}
            plan["days"].append(items)

        plan["cuts"] = {}
        self._price(plan, it)
        return plan

    def _late_lunch(self, it, day, hotel, r, anchor, level, used, previous_id):
        """Two daytime stops with no restaurant near them: compare "stop, lunch, stop" with
        "stop, stop, lunch" and keep the shorter day. Returns (restaurant, anchor, late)."""
        loc = lambda x: (x["lat"], x["lng"])
        m, a = loc(day["morning"]), loc(day["afternoon"])
        nxt = day.get("evening") or hotel  # where the day goes after the two stops
        tail = [loc(nxt)] if nxt else []
        anchor2 = ((a[0] + tail[0][0]) / 2, (a[1] + tail[0][1]) / 2) if tail else a
        r2 = self._pick_meal("lunch", it, anchor2, level, used, previous_id)
        km = lambda pts: sum(haversine_km(p, q) for p, q in zip(pts, pts[1:]))
        if km([m, loc(r), a] + tail) - km([m, a, loc(r2)] + tail) > LATE_LUNCH_SAVES_KM:
            return r2, anchor2, True
        return r, anchor, False

    # ------------------------------------------------------------------ pricing
    ORDER = ("morning", "lunch", "afternoon", "evening", "dinner")
    ORDER_LATE = ("morning", "afternoon", "lunch", "evening", "dinner")

    def _order(self, items):
        """The day's sequence; lunch comes after the second stop when it was planned that way."""
        late = (items.get("lunch") or {}).get("late") and "afternoon" in items
        return self.ORDER_LATE if late else self.ORDER

    def _price(self, plan, it):
        n = it.travelers
        cars = math.ceil(n / 4)
        hotel = plan["hotel"]
        hotel_rate, hotel_src = self.rates.nightly_rate(hotel) if hotel else (0, None)
        totals = {"hotel": hotel_rate * plan["nights"] * plan["rooms"], "food": 0, "activities": 0, "transport": 0}
        for d, items in enumerate(plan["days"], start=1):
            seq = [items[s] for s in self._order(items) if s in items]
            prev = (hotel["lat"], hotel["lng"]) if hotel else None
            for entry in seq:
                ref = entry["ref"]
                if entry["kind"] == "attraction":
                    entry["cost"] = (ref["entry_fee"] or 0) * n
                    totals["activities"] += entry["cost"]
                else:
                    per = ref["avg_cost"] if entry["kind"] == "restaurant" else CAFE_COST
                    entry["cost"] = per * n
                    totals["food"] += entry["cost"]
                entry["leg"] = self._leg(prev, (ref["lat"], ref["lng"]), cars) if prev else None
                if entry["leg"]:
                    totals["transport"] += entry["leg"]["cost"]
                prev = (ref["lat"], ref["lng"])
            # back to the hotel at night
            items["_return"] = self._leg(prev, (hotel["lat"], hotel["lng"]), cars) if hotel and prev else None
            if items["_return"]:
                totals["transport"] += items["_return"]["cost"]
        plan["hotel_rate"], plan["hotel_src"] = hotel_rate, hotel_src
        plan["totals"] = {k: round(v) for k, v in totals.items()}
        plan["total"] = sum(plan["totals"].values())

    @staticmethod
    def _leg(a, b, cars):
        km = haversine_km(a, b) * 1.3  # straight line → rough road distance
        if km <= WALK_KM:
            return {"mode": "walk", "km": round(km, 1), "min": max(3, round(km / 4.5 * 60)), "cost": 0}
        return {"mode": "ride", "km": round(km, 1), "min": ride_minutes(km), "cost": ride_cost(km) * cars}

    # ------------------------------------------------------------------ budget repair / upgrade
    def _meal_entries(self, plan):
        return [(d, s, plan["days"][d][s]) for d in range(len(plan["days"]))
                for s in ("lunch", "dinner") if s in plan["days"][d] and plan["days"][d][s]["kind"] == "restaurant"]

    def _swap_meal(self, plan, it, d, slot, new_level, near_km=3.0):
        """Move one meal to another price level without dragging the route across the city.
        Returns False if no restaurant at that level is within reach."""
        entry = plan["days"][d][slot]
        used = {e["ref"]["id"] for _, _, e in self._meal_entries(plan) if e is not entry}
        pool = [r for r in self.s.restaurants if r["kind"] == "restaurant" and r["id"] not in used
                and r["price_level"] == new_level and haversine_km(entry["anchor"], (r["lat"], r["lng"])) <= near_km]
        if not pool:
            return False
        entry["ref"] = max(pool, key=lambda r: self._restaurant_score(r, slot, it, entry["anchor"], new_level, None))
        entry["level"] = new_level
        return True

    def _repair_soft(self, plan, it):
        """Cheaper meals first (closest same-area alternatives), then a cheaper hotel tier."""
        if not it.budget_sar:
            return
        locks = plan["locks"]
        for _ in range(40):
            if plan["total"] <= it.budget_sar:
                return
            moved = False
            if not locks.get("food_level"):
                meals = sorted(self._meal_entries(plan), key=lambda t: -t[2]["ref"]["avg_cost"])
                for d, s, e in meals:
                    for lvl in range(e["ref"]["price_level"] - 1, 0, -1):
                        if self._swap_meal(plan, it, d, s, lvl, near_km=4.0):
                            moved = True
                            break
                    if moved:
                        break
            if not moved and plan["hotel"] and not locks.get("hotel_tier") and TIERS.index(plan["tier"]) > 0:
                plan["tier"] = TIERS[TIERS.index(plan["tier"]) - 1]
                plan["hotel"] = self._pick_hotel(plan["tier"], self._attr_days(plan))
                moved = True
            if not moved:
                return
            self._price(plan, it)

    def _attr_days(self, plan):
        return [{k: v["ref"] for k, v in day.items() if not k.startswith("_") and v and v["kind"] == "attraction"}
                for day in plan["days"]]

    NOT_A_MEAL = ["ايسكريم", "آيس", "ice cream", "juice", "عصير", "icepresso", "آيسبريسو", "donut"]

    def _cut_dinner_to_cafe(self, plan):
        for i in range(len(plan["days"]) - 1, -1, -1):
            e = plan["days"][i].get("dinner")
            if e and e["kind"] == "restaurant":
                cafes = [c for c in self.s.restaurants if c["kind"] == "cafe"
                         and not any(w in (c["name"] or "").lower() for w in self.NOT_A_MEAL)]
                taken = {x["ref"]["id"] for day in plan["days"] for k, x in day.items()
                         if not k.startswith("_") and x and x["kind"] == "cafe"}
                cafes = [c for c in cafes if c["id"] not in taken] or cafes
                e["ref"] = min(cafes, key=lambda c: haversine_km(e["anchor"], (c["lat"], c["lng"])))
                e["kind"] = "cafe"
                plan["cuts"][f"d{i + 1}-dinner"] = f"عشاء خفيف في مقهى بدل المطعم (اليوم {i + 1})"
                return True
        return False

    def _cut_dinner(self, plan):
        for i in range(len(plan["days"]) - 1, -1, -1):
            if "dinner" in plan["days"][i]:
                del plan["days"][i]["dinner"]
                plan["cuts"][f"d{i + 1}-dinner"] = f"العشاء غير مشمول (اليوم {i + 1})"
                return True
        return False

    def _cut_afternoon(self, plan):
        for i in range(len(plan["days"]) - 1, -1, -1):
            if "afternoon" in plan["days"][i]:
                del plan["days"][i]["afternoon"]
                plan["cuts"][f"d{i + 1}-afternoon"] = f"بدون محطة العصر لتقليل المواصلات (اليوم {i + 1})"
                return True
        return False

    def _upgrade(self, plan, it):
        if not it.budget_sar or it.style == "economy" or not plan.get("feasible"):
            return
        locks = plan["locks"]
        for _ in range(12):
            if plan["total"] >= 0.85 * it.budget_sar:
                return
            snapshot = deepcopy({k: plan[k] for k in ("days", "hotel", "tier", "totals", "total")})
            changed = False
            max_tier = STYLE_MAX_TIER[it.style]
            if (plan["hotel"] and not locks.get("hotel_tier") and not it.hotel_tier
                    and TIERS.index(plan["tier"]) < TIERS.index(max_tier)):
                nxt = TIERS[TIERS.index(plan["tier"]) + 1]
                if HOTEL_RATE_BY_TIER[nxt] * plan["nights"] * plan["rooms"] <= 0.55 * it.budget_sar:
                    plan["tier"] = nxt
                    plan["hotel"] = self._pick_hotel(nxt, self._attr_days(plan))
                    changed = True
            if not changed and not locks.get("food_level"):
                meals = sorted(self._meal_entries(plan), key=lambda t: (t[2]["ref"]["price_level"], t[1] != "dinner"))
                for d, s, e in meals:
                    if e["ref"]["price_level"] < plan["food_max"] and not e.get("_maxed"):
                        if self._swap_meal(plan, it, d, s, e["ref"]["price_level"] + 1):
                            changed = True
                            break
                        e["_maxed"] = True  # nothing better nearby; don't retry this meal
            if not changed:
                return
            self._price(plan, it)
            if plan["total"] > 0.95 * it.budget_sar:  # went too far → undo and stop
                plan.update(snapshot)
                return

    # ------------------------------------------------------------------ output
    def _item_out(self, entry, slot, n, late=False):
        ref = entry["ref"]
        is_attr = entry["kind"] == "attraction"
        fee_unknown = is_attr and ref["entry_fee"] is None
        estimate = (is_attr and bool(ref["fee_is_estimate"])) or (not is_attr and "estimate" in (ref["price_source"] or ""))
        out = {
            "slot": slot, "slot_ar": (late and LATE_SLOT_AR.get(slot)) or SLOT_AR[slot],
            "time": (late and LATE_TIME.get(slot)) or SLOT_TIME[slot],
            "kind": entry["kind"], "id": ref["id"], "name": self.s.display_name(ref), "name_latin": ref.get("name"),
            "type_ar": ref.get("type_ar") or ref.get("cuisine_ar"),
            "area_id": ref.get("area_id"), "area_ar": self.s.area_name(ref.get("area_id")),
            "lat": ref["lat"], "lng": ref["lng"],
            "cost": round(entry["cost"]), "per_person": round(entry["cost"] / n) if n else 0,
            "cost_note": "السعر غير متوفر" if fee_unknown else ("تقديري" if estimate else ""),
            "duration_min": ref.get("duration_min") or (30 if entry["kind"] == "cafe" else 75),
            "desc_ar": ref.get("desc_ar") or f"{ref.get('cuisine_ar') or 'مطعم'} في {self.s.area_name(ref.get('area_id'))}",
            "why_ar": ref.get("why_ar"), "hours": ref.get("hours_ar") or ref.get("hours"),
            "tags": ref.get("tags", []), "leg": entry.get("leg"),
        }
        if late and slot == "afternoon":
            out["before_lunch"] = True  # the interface labels it "late morning"
        return out

    def _render(self, plan, it, previous):
        n = it.travelers
        days_out, flat = [], {}
        for d, items in enumerate(plan["days"], start=1):
            order = self._order(items)
            out = [self._item_out(items[s], s, n, order is self.ORDER_LATE) for s in order if s in items]
            for o in out:
                flat[f"d{d}-{o['slot']}"] = o["id"]
            day_total = sum(o["cost"] + ((o["leg"] or {}).get("cost") or 0) for o in out)
            ret = items.get("_return")
            days_out.append({"day": d, "items": out, "return_leg": ret,
                             "total": round(day_total + ((ret or {}).get("cost") or 0)),
                             "areas_ar": list(dict.fromkeys(o["area_ar"] for o in out))})
        hotel = plan["hotel"]
        if hotel:
            flat["hotel"] = hotel["id"]
        result = {
            "city": getattr(self.s, "slug", None),
            "days": days_out,
            "hotel": None if not hotel else {
                "id": hotel["id"], "name": self.s.display_name(hotel), "tier": hotel["tier"],
                "tier_ar": TIER_AR[hotel["tier"]], "area_ar": self.s.area_name(hotel["area_id"]),
                "lat": hotel["lat"], "lng": hotel["lng"], "nightly": round(plan["hotel_rate"]),
                "nights": plan["nights"], "rooms": plan["rooms"], "total": plan["totals"]["hotel"],
                "price_note": "تقديري" if "estimate" in (plan["hotel_src"] or "") else "",
            },
            "breakdown": plan["totals"], "total": plan["total"],
            "budget": it.budget_sar, "remaining": round(it.budget_sar - plan["total"]) if it.budget_sar else None,
            "feasible": plan.get("feasible", True), "travelers": n,
            "selection": flat,
            "min_needed": None if plan.get("feasible", True) else plan["total"],
            "gap": None if plan.get("feasible", True) else round(plan["total"] - it.budget_sar),
            "suggested_budget": None if plan.get("feasible", True) else int(math.ceil(plan["total"] / 50.0) * 50),
            "cuts": list(plan.get("cuts", {}).values()),
        }
        result["changes"] = diff(previous, flat, self.s) if previous else []
        return result


def diff(previous: dict, current: dict, store) -> list[dict]:
    """What changed between two plans, slot by slot — used to explain re-balancing."""
    out = []
    for key in sorted(set(previous) | set(current)):
        a, b = previous.get(key), current.get(key)
        if a == b:
            continue
        name = lambda i: store.display_name(store.by_id[i]) if i in store.by_id else None
        if key == "hotel":
            label = "الفندق"
        else:
            d, slot = key.split("-")
            label = f"{SLOT_AR.get(slot, slot)} · اليوم {d[1:]}"
        out.append({"key": key, "label_ar": label, "from": name(a), "to": name(b)})
    return out
