"""
Agent test suite — run:  python -m unittest -v
Covers the report's requirements: understands the request (UC-1), respects the budget,
re-balances when one category changes, picks the right city and rejects unsupported ones
(UC-1 alternate flow), never crashes when an external API fails (§4.3 safety), and answers
in < 3 s (§4.3 performance). The planner sweep runs for every city.
"""
import itertools
import json
import time
import unittest
from unittest import mock

from agent import core, llm
from agent.data import get_store, haversine_km, load_cities
from agent.intent import Intent, rule_parse
from agent.planner import Planner

CITIES = list(load_cities())


class TestRuleParser(unittest.TestCase):
    def test_brief_examples(self):
        it = rule_parse("أبغى يوم هادي على البحر مع مطعم كويس.")
        self.assertEqual((it.mode, it.days, it.pace), ("plan", 1, "relaxed"))
        self.assertIn("sea", it.interests)
        self.assertTrue(it.good_food)

        it = rule_parse("عندي ميزانية 500 ريال وأبغى أطلع يوم كامل.")
        self.assertEqual((it.mode, it.budget_sar, it.days), ("plan", 500, 1))

        it = rule_parse("وش الأماكن المناسبة للعائلة في جدة؟")
        self.assertEqual((it.mode, it.group), ("recommend", "family"))

        it = rule_parse("أبغى أماكن تاريخية ومطعم قريب منها.")
        self.assertEqual(it.mode, "recommend")
        self.assertIn("heritage", it.interests)

    def test_budget_forms(self):
        cases = {"ميزانيتي 500 ريال": 500, "٥٠٠ ريال بس": 500, "عندي ألفين ريال": 2000,
                 "معي خمسمية ريال": 500, "budget 2k": 2000, "ميزانيتي 1,500": 1500,
                 "رحلة بـ 3 آلاف": 3000, "يوم في جدة": None}
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(rule_parse(text).budget_sar, expected)

    def test_days_and_nights(self):
        cases = {"يوم كامل": 1, "يومين في جدة": 2, "3 أيام": 3, "ويكند": 2, "ليلتين": 3, "أسبوع": 7}
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(rule_parse(text).days, expected)

    def test_group(self):
        self.assertEqual(rule_parse("رحلة عائلية 3 أيام").travelers, 4)
        self.assertEqual(rule_parse("أنا وزوجتي نبي ويكند").group, "couple")
        self.assertEqual(rule_parse("5 أشخاص يوم واحد").travelers, 5)
        self.assertEqual(rule_parse("أبغى أطلع يوم").travelers, 1)

    def test_city_detection(self):
        cases = {"أبغى أروح الرياض يومين": "riyadh", "جاي من الرياض لجدة يومين": "jeddah",
                 "أبغى أروح الرياض من جدة": "riyadh", "عمرة 3 أيام بفندق قريب من الحرم": "makkah",
                 "يومين في المدينة المنورة": "madinah", "فندق في وسط الدمام": "dammam",
                 "وش الأماكن المناسبة للعائلة في الخبر؟": "khobar", "يوم في الدرعية": "riyadh",
                 "2 days in Riyadh budget 2000 SAR": "riyadh", "بالرياض يوم": "riyadh",
                 "أبغى أزور إثراء": "khobar", "يومين في أبها": "abha", "a day in Abha": "abha",
                 "أبغى أروح الطائف": "taif", "يوم في الطايف": "taif", "يوم في الهدا": "taif", "أبغى أزور رجال ألمع": "abha"}
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(rule_parse(text).city, expected)

    def test_city_from_interface_when_not_named(self):
        self.assertEqual(rule_parse("يوم عائلي بميزانية 1000 ريال", "madinah").city, "madinah")
        self.assertEqual(rule_parse("يوم عائلي بميزانية 1000 ريال").city, "jeddah")
        self.assertEqual(rule_parse("يوم في الرياض", "makkah").city, "riyadh")
        # travellers written as a dual or a number word (found while testing the planner page)
        self.assertEqual(rule_parse("يومين في الرياض لشخصين بميزانية 2500 ريال").travelers, 2)
        self.assertEqual(rule_parse("ثلاثة اشخاص في جدة").travelers, 3)
        self.assertEqual(rule_parse("two people one day in riyadh").travelers, 2)

    def test_landmark_names_are_not_cities(self):
        self.assertEqual(rule_parse("أبغى أزور باب مكة", "jeddah").city, "jeddah")      # Bab Makkah is in Jeddah
        self.assertEqual(rule_parse("فندق على طريق مكة", "jeddah").city, "jeddah")

    def test_scope(self):
        it = rule_parse("أبغى أروح العلا يومين")
        self.assertEqual((it.mode, it.other_city), ("out_of_scope", "العلا"))
        self.assertEqual(rule_parse("أبغى أروح الرياض يومين").mode, "plan")
        self.assertEqual(rule_parse("جاي من أبها للرياض").city, "riyadh")
        self.assertEqual(rule_parse("جاي من الطائف لجدة").city, "jeddah")
        self.assertEqual(rule_parse("أبغى أروح أبها يومين").mode, "plan")    # Abha and Taif are supported now

    def test_areas_belong_to_the_city(self):
        self.assertEqual(rule_parse("يوم في التحلية", "jeddah").areas, ["rawdah"])
        self.assertEqual(rule_parse("يوم في التحلية", "riyadh").areas, ["ruh-olaya"])

    def test_short_keywords_match_whole_words(self):
        self.assertNotIn("art", rule_parse("يومين بفندق فخم").interests)      # فن ⊄ فندق
        self.assertIn("art", rule_parse("أحب الفن والمعارض").interests)
        self.assertIn("sea", rule_parse("أبغى البحر").interests)
        self.assertNotIn("shopping", rule_parse("a small quiet day in jeddah").interests)
        self.assertNotIn("sea", rule_parse("jeddah season plan for 2 days").interests)
        self.assertIn("nature", rule_parse("أبغى يوم في الطبيعة والجبال").interests)
        self.assertIn("nature", rule_parse("mountains and fog in Abha").interests)

    def test_greeting_is_not_a_plan(self):
        self.assertEqual(rule_parse("السلام عليكم").mode, "smalltalk")
        self.assertEqual(core.handle("مرحبا")["mode"], "smalltalk")

    def test_hotel_level_in_text_is_respected(self):
        r = core.handle("يومين في جدة بفندق فخم بميزانية 2500 ريال")
        self.assertEqual(r["plan"]["hotel"]["tier"], "luxury")

    def test_english(self):
        it = rule_parse("2 days in Jeddah with my family, budget 3000 SAR, beach and seafood")
        self.assertEqual((it.days, it.budget_sar, it.group), (2, 3000, "family"))
        self.assertIn("seafood", it.interests)


class TestLLMLayer(unittest.TestCase):
    def test_tool_output_is_validated(self):
        it = llm.intent_from_tool({"mode": "hack", "budget_sar": -5, "days": 99, "travelers": 0,
                                   "group": "army", "interests": ["sea", "casino"], "style": "x",
                                   "hotel_tier": "palace", "areas": ["balad", "mars"], "city": "atlantis"})
        self.assertEqual((it.mode, it.budget_sar, it.days, it.travelers, it.group, it.style, it.city),
                         ("plan", None, 7, 1, "solo", "balanced", "jeddah"))
        self.assertEqual((it.interests, it.hotel_tier, it.areas), (["sea"], None, ["balad"]))

    def test_tool_areas_must_match_city(self):
        it = llm.intent_from_tool({"mode": "plan", "city": "riyadh", "areas": ["balad", "ruh-diriyah"]})
        self.assertEqual((it.city, it.areas), ("riyadh", ["ruh-diriyah"]))

    def test_falls_back_to_rules_when_api_fails(self):
        with mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test"}), \
             mock.patch.object(llm, "llm_parse", side_effect=TimeoutError()):
            r = core.handle("عندي ميزانية 500 ريال وأبغى أطلع يوم كامل")
        self.assertIn("llm error", r["intent"]["parser"])
        self.assertTrue(r["plan"]["feasible"])

    def test_uses_llm_when_available(self):
        fake = llm.intent_from_tool({"mode": "plan", "budget_sar": 800, "days": 2, "travelers": 2,
                                     "group": "couple", "interests": ["heritage"], "style": "balanced",
                                     "good_food": True, "pace": "normal", "needs_hotel": True, "city": "riyadh"})
        with mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test"}), \
             mock.patch.object(llm, "llm_parse", return_value=fake):
            r = core.handle("anything")
        self.assertEqual(r["intent"]["parser"], "llm")
        self.assertEqual((r["plan"]["travelers"], r["city"]), (2, "riyadh"))


def plan_for(budget, days, group, interests, style="balanced", city="jeddah"):
    travelers = {"solo": 1, "couple": 2, "family": 4, "friends": 3}[group]
    it = Intent(budget_sar=budget, days=days, travelers=travelers, group=group, interests=interests,
                style=style, needs_hotel=days > 1, city=city)
    return it, Planner(get_store().for_city(city)).build(it)


def in_city(city, lat, lng, pad=0.12):
    (la0, ln0), (la1, ln1) = load_cities()[city]["bbox"]
    return la0 - pad < lat < la1 + pad and ln0 - pad < lng < ln1 + pad


class TestPlannerInvariants(unittest.TestCase):
    """Brute-force the planner across budgets × durations × groups × interests."""
    BUDGETS = [40, 150, 400, 800, 1500, 3000, 6000, 12000]
    DAYS = [1, 2, 3]
    GROUPS = ["solo", "couple", "family"]
    INTERESTS = [[], ["heritage"], ["sea", "seafood"], ["family", "shopping"], ["art", "relax"]]
    STYLES = ["economy", "balanced", "premium"]

    def check(self, it, p, budget, days, ctx):
        # 1. the budget promise
        if p["feasible"]:
            self.assertLessEqual(p["total"], budget, ctx)
        else:
            self.assertGreater(p["gap"], 0, ctx)
            self.assertGreaterEqual(p["suggested_budget"], p["total"], ctx)
        # 2. the maths adds up
        self.assertEqual(p["total"], sum(p["breakdown"].values()), ctx)
        hotel_total = p["hotel"]["total"] if p["hotel"] else 0
        self.assertAlmostEqual(sum(d["total"] for d in p["days"]) + hotel_total, p["total"], delta=2, msg=ctx)
        # 3. no place twice, every stop is in the right city
        ids = [i["id"] for d in p["days"] for i in d["items"]]
        self.assertEqual(len(ids), len(set(ids)), ctx)
        for d in p["days"]:
            self.assertTrue(d["items"], ctx)
            for i in d["items"]:
                self.assertTrue(in_city(it.city, i["lat"], i["lng"], pad=0.3), ctx)
                if i["leg"]:
                    if i["leg"]["mode"] == "walk":
                        self.assertEqual(i["leg"]["cost"], 0)
                    else:
                        self.assertGreaterEqual(i["leg"]["cost"], 15)
        # 4. multi-day trips include a hotel for the right number of nights
        if days > 1:
            self.assertIsNotNone(p["hotel"], ctx)
            self.assertEqual(p["hotel"]["nights"], days - 1, ctx)

    def test_matrix_jeddah(self):
        n = 0
        for budget, days, group, interests in itertools.product(self.BUDGETS, self.DAYS, self.GROUPS, self.INTERESTS):
            for style in (self.STYLES if budget in (800, 3000) else ["balanced"]):
                it, p = plan_for(budget, days, group, interests, style)
                n += 1
                self.check(it, p, budget, days, f"jeddah {budget} SAR, {days}d, {group}, {interests}, {style}")
                for i in (x for d in p["days"] for x in d["items"]):
                    self.assertTrue(21.3 < i["lat"] < 21.9 and 39.0 < i["lng"] < 39.4)
        print(f"\n  planner matrix (Jeddah): {n} scenarios checked")

    def test_matrix_other_cities(self):
        n = 0
        interests = [[], ["heritage"], ["religious"], ["sea", "family"], ["art", "relax"], ["nature"]]
        for city in CITIES[1:]:
            for budget, days, group, ints in itertools.product([150, 800, 3000, 9000], self.DAYS, self.GROUPS, interests):
                it, p = plan_for(budget, days, group, ints, city=city)
                n += 1
                self.check(it, p, budget, days, f"{city} {budget} SAR, {days}d, {group}, {ints}")
                self.assertEqual(p["city"], city)
        print(f"\n  planner matrix (other cities): {n} scenarios checked")

    def test_long_trips_in_small_cities_do_not_crash(self):
        for city in CITIES:
            _, p = plan_for(20000, 7, "family", [], city=city)
            self.assertEqual(len(p["days"]), 7, city)

    def test_generous_budgets_are_always_feasible(self):
        for city, days, group in itertools.product(CITIES, self.DAYS, self.GROUPS):
            _, p = plan_for(15000, days, group, [], city=city)
            self.assertTrue(p["feasible"], (city, days, group))

    def test_missing_hotel_tier_falls_back(self):
        """Dammam has no luxury hotel in the data: a luxury request gets the closest tier instead of nothing."""
        r = core.handle("ويكند في الدمام بفندق فخم بميزانية 5000 ريال")
        self.assertIsNotNone(r["plan"]["hotel"])
        self.assertEqual(r["plan"]["hotel"]["tier"], "upscale")

    def test_meals_stay_near_the_route(self):
        """Lunch should be close to the morning stop; no cross-city detours for a price tier."""
        far = []
        for budget, days, group in itertools.product([400, 1500, 6000], [1, 3], ["solo", "family"]):
            _, p = plan_for(budget, days, group, [])
            for d in p["days"]:
                items = {i["slot"]: i for i in d["items"]}
                if "morning" in items and "lunch" in items:
                    km = haversine_km((items["morning"]["lat"], items["morning"]["lng"]),
                                      (items["lunch"]["lat"], items["lunch"]["lng"]))
                    if km > 6:
                        far.append((budget, days, group, d["day"], round(km, 1)))
        self.assertEqual(far, [], f"lunch far from morning stop: {far}")


class TestDayRoute(unittest.TestCase):
    """A day never leaves a place, drives far away and comes back to it."""
    FAR_KM, BACK_KM = 12, 6

    def returns(self, day):
        p = [(i["lat"], i["lng"]) for i in day["items"]]
        n = range(len(p))
        return any(haversine_km(p[i], p[j]) > self.FAR_KM and haversine_km(p[j], p[k]) > self.FAR_KM
                   and haversine_km(p[i], p[k]) < self.BACK_KM for i in n for j in n for k in n if i < j < k)

    def test_no_day_returns_to_a_far_place(self):
        for city in load_cities():
            for msg in ("يومين لعائلة بميزانية 3000 ريال", "رحلة 3 أيام بميزانية 2000 ريال",
                        "رحلة 4 أيام لشخصين بميزانية 9000 ريال", "يوم عائلي بميزانية 1200 ريال"):
                for day in core.handle(msg, city=city)["plan"]["days"]:
                    self.assertFalse(self.returns(day), (city, msg, [i["name"] for i in day["items"]]))

    def test_rijal_almaa_stops_stay_together_and_lunch_follows(self):
        day = core.handle("يومين في أبها لعائلة بميزانية 3000 ريال", city="abha")["plan"]["days"][0]
        self.assertEqual([i["slot"] for i in day["items"]], ["morning", "afternoon", "lunch", "evening", "dinner"])
        first, second, lunch = day["items"][:3]
        self.assertEqual(first["area_id"], "abh-rijal")
        self.assertEqual(second["area_id"], "abh-rijal")
        self.assertTrue(second["before_lunch"])
        self.assertEqual((second["time"], lunch["time"]), ("11:30", "14:00"))
        self.assertLess(sum((i["leg"] or {}).get("km", 0) for i in day["items"]), 80)  # was 123 km

    def test_ordinary_days_keep_lunch_between_the_stops(self):
        for city in ("jeddah", "riyadh", "makkah", "madinah"):
            for day in core.handle("يومين لعائلة بميزانية 3000 ريال", city=city)["plan"]["days"]:
                slots = [i["slot"] for i in day["items"]]
                self.assertEqual(slots, [x for x in ("morning", "lunch", "afternoon", "evening", "dinner") if x in slots])
                self.assertFalse(any(i.get("before_lunch") for i in day["items"]))


class TestRebalancing(unittest.TestCase):
    def setUp(self):
        self.first = core.handle("رحلة عائلية 3 أيام بميزانية 4000 ريال")
        self.prev = self.first["plan"]["selection"]
        self.intent = self.first["intent"]

    def test_same_request_is_stable(self):
        again = core.handle(intent=self.intent, previous=self.prev)
        self.assertEqual(again["plan"]["changes"], [])

    def test_locking_luxury_hotel_keeps_total_within_budget_or_explains_gap(self):
        r = core.handle(intent=self.intent, previous=self.prev, adjustments={"hotel_tier": "luxury"})
        p = r["plan"]
        self.assertEqual(p["hotel"]["tier"], "luxury")
        self.assertTrue(any(c["key"] == "hotel" for c in p["changes"]))
        if p["feasible"]:
            self.assertLessEqual(p["total"], 4000)
        else:
            self.assertIn("أعلى من ميزانيتك", r["reply_ar"])

    def test_lowering_budget_refits_plan(self):
        r = core.handle(intent=self.intent, previous=self.prev, adjustments={"budget_sar": 2500})
        self.assertTrue(r["plan"]["feasible"])
        self.assertLessEqual(r["plan"]["total"], 2500)
        self.assertTrue(r["plan"]["changes"])

    def test_raising_budget_never_breaks_feasibility(self):
        feasible_seen = False
        for b in range(200, 6001, 200):
            p = core.handle(intent=self.intent, adjustments={"budget_sar": b})["plan"]
            if feasible_seen:
                self.assertTrue(p["feasible"], f"feasible below {b} but not at {b}")
            feasible_seen = feasible_seen or p["feasible"]

    def test_replanning_keeps_the_city(self):
        first = core.handle("رحلة عائلية يومين بميزانية 3000 ريال", city="madinah")
        r = core.handle(intent=first["intent"], previous=first["plan"]["selection"], adjustments={"days": 3})
        self.assertEqual(r["city"], "madinah")


class TestResponses(unittest.TestCase):
    def test_out_of_scope_message(self):
        r = core.handle("أبغى خطة في العلا")
        self.assertEqual(r["mode"], "out_of_scope")
        self.assertIn("لا تشمل العلا", r["reply_ar"])
        self.assertIn("الرياض", r["reply_ar"])

    def test_reply_names_the_city(self):
        self.assertIn("في الرياض", core.handle("يوم في الرياض بميزانية 500 ريال")["reply_ar"])
        self.assertIn("في الخبر", core.handle("يوم عائلي بميزانية 900 ريال", city="khobar")["reply_ar"])

    def test_recommend_pairs_each_place_with_a_nearby_restaurant(self):
        r = core.handle("أبغى أماكن تاريخية ومطعم قريب منها")
        self.assertTrue(r["places"])
        for p in r["places"]:
            self.assertLess(p["nearby_restaurant"]["km"], 2.0, p["name"])

    def test_recommendations_stay_in_the_city(self):
        store = get_store()
        for city in CITIES:
            r = core.handle("وش الأماكن المناسبة للعائلة؟", city=city)
            self.assertTrue(r["places"], city)
            for p in r["places"]:
                self.assertEqual(store.by_id[p["id"]]["city"], city)
                self.assertEqual(store.by_id[p["nearby_restaurant"]["id"]]["city"], city)

    def test_family_recommendations_are_family_friendly(self):
        r = core.handle("وش الأماكن المناسبة للعائلة في جدة؟")
        self.assertTrue(all(p["family"] for p in r["places"]))

    def test_response_time_under_3s(self):
        for q in ["عندي ميزانية 500 ريال وأبغى أطلع يوم كامل", "رحلة عائلية 3 أيام بميزانية 4000 ريال",
                  "عمرة 3 أيام بفندق قريب من الحرم بميزانية 6000 ريال"]:
            t = time.time()
            core.handle(q)
            self.assertLess(time.time() - t, 3.0)


class TestData(unittest.TestCase):
    def test_every_city_has_the_basics(self):
        store = get_store()
        for city in CITIES:
            v = store.for_city(city)
            with self.subTest(city=city):
                self.assertGreaterEqual(len(v.areas), 3)
                self.assertGreaterEqual(len(v.attractions), 6)
                self.assertGreaterEqual(len([r for r in v.restaurants if r["kind"] == "restaurant"]), 6)
                self.assertTrue([r for r in v.restaurants if r["kind"] == "cafe"])
                self.assertGreaterEqual(len({h["tier"] for h in v.hotels}), 3)
                for x in v.attractions + v.restaurants + v.hotels:
                    self.assertTrue(in_city(city, x["lat"], x["lng"], pad=0.3), x["id"])
                    self.assertTrue(x["area_id"] is None or x["area_id"] in v.areas, x["id"])


class TestOfficialSources(unittest.TestCase):
    """Task T2/T4: official figures, source links and ticket links are present, checked and reach the website."""
    ROOT = __import__("pathlib").Path(__file__).resolve().parent.parent

    def load(self, rel):
        return __import__("json").loads((self.ROOT / rel).read_text("utf-8"))

    def test_every_city_has_ministry_of_tourism_figures(self):
        for slug, c in load_cities().items():
            st = c.get("official_stats") or {}
            with self.subTest(city=slug):
                self.assertGreater(st.get("hotel_adr_sar", 0), 0)
                self.assertGreater(st.get("apartment_adr_sar", 0), 0)
                self.assertTrue(st.get("source_url", "").startswith("https://cdn.mt.gov.sa/"))
                self.assertTrue(c.get("webook_url", "").startswith("https://webook.com/"))

    def test_attraction_source_links_were_opened(self):
        pages = self.load("data/raw/visitsaudi_pages.json")
        n = 0
        for slug in load_cities():
            for a in self.load(f"data/seed/{slug}/attractions.json"):
                if a.get("source_url"):
                    n += 1
                    for url in (a["source_url"], a["source_url"].replace("/en/", "/ar/")):
                        self.assertEqual((pages.get(url) or {}).get("status"), 200, url)
        self.assertGreater(n, 70)

    def test_events_have_valid_ticket_and_date_fields(self):
        for slug in load_cities():
            for e in self.load(f"data/seed/{slug}/events.json"):
                with self.subTest(event=e["id"]):
                    self.assertIn(e.get("tickets_source"), (None, "webook", "official"))
                    self.assertEqual(bool(e.get("tickets_url")), bool(e.get("tickets_source")))
                    for k in ("tickets_url", "source_url", "dates_source_url"):
                        self.assertTrue(e.get(k) is None or e[k].startswith("https://"), k)
                    if e.get("dates_confirmed"):
                        self.assertTrue(e.get("dates_source_url") and e.get("date_start"))
                    if e.get("date_start") and e.get("date_end"):
                        self.assertLessEqual(e["date_start"], e["date_end"])

    def test_location_decisions_have_reasons_and_stay_in_the_city(self):
        overrides = {k: v for k, v in self.load("data/seed/location_overrides.json").items() if not k.startswith("_")}
        self.assertGreater(len(overrides), 50)
        store = get_store()
        for pid, d in overrides.items():
            with self.subTest(place=pid):
                self.assertTrue(d.get("reason"))
                self.assertTrue(d.get("remove") or len(d.get("latlng", [])) == 2)
                if d.get("remove"):
                    self.assertNotIn(pid, store.by_id)
                    self.assertNotIn("r-" + pid, store.by_id)
                    self.assertNotIn("h-" + pid, store.by_id)

    def test_fields_reach_the_website(self):
        text = (self.ROOT / "static" / "data.js").read_text("utf-8")
        data = __import__("json").loads(text[text.index("{"):text.rstrip().rstrip(";").rindex("}") + 1])
        self.assertTrue(all(c.get("official_stats") for c in data["cities"]))
        self.assertTrue(any(a.get("source_url") for a in data["attractions"]))
        f1 = next(e for e in data["events"] if e["id"] == "evt-f1")
        self.assertEqual((f1["tickets_source"], f1["date_start"]), ("official", "2027-03-19"))
        self.assertEqual({c["slug"] for c in data["cities"]} >= {"abha", "taif"}, True)


class TestLivePrices(unittest.TestCase):
    """Live hotel prices (Google Hotels via SerpApi). Responses below follow SerpApi's documented shape;
    no network and no key are needed to run them."""
    HOTEL = {"id": "h-taif-h01", "name": "Warwick Taif Hotel", "name_ar": "فندق ورويك الطائف", "city": "taif"}

    def stay(self):
        from datetime import date, timedelta
        d = date.today() + timedelta(days=20)
        return d.isoformat(), (d + timedelta(days=2)).isoformat()

    def setUp(self):
        from collect import live_prices
        live_prices._cache.clear()
        self.lp = live_prices

    def test_list_then_details(self):
        calls = []

        def fake(params):
            calls.append(params)
            if "property_token" not in params:
                return {"properties": [
                    {"type": "hotel", "name": "Swiss International Taif", "property_token": "x", "prices": []},
                    {"type": "hotel", "name": "Warwick Taif", "property_token": "tok1", "link": "https://w.example",
                     "prices": [{"source": "Booking.com", "rate_per_night": {"extracted_lowest": 420}}]}]}
            return {"name": "Warwick Taif", "featured_prices": [
                {"source": "Warwick Hotels", "official": True, "link": "https://warwick.example",
                 "rate_per_night": {"extracted_lowest": 405, "extracted_before_taxes_fees": 350},
                 "total_rate": {"extracted_lowest": 810}}],
                "prices": [{"source": "Booking.com", "link": "https://b.example", "rate_per_night": {"extracted_lowest": 420}},
                           {"source": "Agoda", "link": "https://a.example", "rate_per_night": {"extracted_lowest": 398}},
                           {"source": "Expedia", "rate_per_night": {"extracted_lowest": 0}}]}
        cin, cout = self.stay()
        r = self.lp.live_prices(self.HOTEL, "Taif", cin, cout, 2, fetch=fake)
        self.assertEqual(calls[0]["q"], "Warwick Taif Hotel Taif")
        self.assertEqual((calls[0]["currency"], calls[0]["gl"]), ("SAR", "sa"))
        self.assertEqual(calls[1]["property_token"], "tok1")
        self.assertEqual([o["site"] for o in r["offers"]], ["Agoda", "Warwick Hotels", "Booking.com"])  # cheapest first, no zero price
        self.assertEqual((r["cheapest"], r["nights"], r["offers"][0]["total"]), ("Agoda", 2, 796))
        self.assertTrue(r["offers"][1]["official"])
        # the same stay again comes from the cache: no new search is spent
        self.assertTrue(self.lp.live_prices(self.HOTEL, "Taif", cin, cout, 2, fetch=lambda p: self.fail("not cached"))["cached"])

    def test_direct_property_answer_needs_one_search(self):
        calls = []

        def fake(params):
            calls.append(params)
            return {"name": "Warwick Taif Hotel", "property_token": "t",
                    "prices": [{"source": "Trip.com", "rate_per_night": {"extracted_lowest": 380}},
                               {"source": "Booking.com", "rate_per_night": {"extracted_lowest": 410}}]}
        cin, cout = self.stay()
        r = self.lp.live_prices(self.HOTEL, "Taif", cin, cout, 1, fetch=fake)
        self.assertEqual((len(calls), r["cheapest"]), (1, "Trip.com"))

    def test_wrong_hotel_is_not_shown(self):
        cin, cout = self.stay()
        with self.assertRaises(self.lp.PriceError) as e:
            self.lp.live_prices(self.HOTEL, "Taif", cin, cout, 2,
                                fetch=lambda p: {"properties": [{"type": "hotel", "name": "Hilton Garden Inn Riyadh"}]})
        self.assertEqual(e.exception.reason, "not_found")

    def test_hotel_named_differently_on_google_is_found_by_its_position(self):
        hotel = {"id": "h-riyadh-ge788875f", "name": "فندق بريرا الوزارات", "name_ar": "فندق بريرا الوزارات",
                 "city": "riyadh", "lat": 24.67411, "lng": 46.718036}
        answer = {"properties": [
            {"type": "hotel", "name": "Braira Olaya", "gps_coordinates": {"latitude": 24.6985, "longitude": 46.6853},
             "prices": [{"source": "Agoda", "rate_per_night": {"extracted_lowest": 300}}]},
            {"type": "hotel", "name": "Braira Al Wizarat Hotel", "gps_coordinates": {"latitude": 24.6743, "longitude": 46.7182},
             "prices": [{"source": "Booking.com", "rate_per_night": {"extracted_lowest": 520}},
                        {"source": "Agoda", "rate_per_night": {"extracted_lowest": 505}}]}]}
        cin, cout = self.stay()
        r = self.lp.live_prices(hotel, "Riyadh", cin, cout, 2, fetch=lambda p: answer)
        self.assertEqual((r["matched_name"], r["cheapest"]), ("Braira Al Wizarat Hotel", "Agoda"))

    def test_same_name_in_another_place_is_not_shown(self):
        hotel = {"id": "h-abha-h01", "name": "Braira Hotel", "name_ar": "فندق بريرا", "city": "abha",
                 "lat": 18.2258343, "lng": 42.4887325}
        cin, cout = self.stay()
        with self.assertRaises(self.lp.PriceError) as e:
            self.lp.live_prices(hotel, "Abha", cin, cout, 2, fetch=lambda p: {"properties": [
                {"type": "hotel", "name": "Braira Hotel", "gps_coordinates": {"latitude": 26.47, "longitude": 50.12},
                 "prices": [{"source": "Agoda", "rate_per_night": {"extracted_lowest": 300}}]}]})
        self.assertEqual(e.exception.reason, "not_found")

    def test_bad_dates_and_missing_key(self):
        with self.assertRaises(self.lp.PriceError):
            self.lp.check_stay("2020-01-01", "2020-01-03", 2)
        cin, cout = self.stay()
        with self.assertRaises(self.lp.PriceError):
            self.lp.check_stay(cout, cin, 2)
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertFalse(self.lp.available())
            with self.assertRaises(self.lp.PriceError) as e:
                self.lp.live_prices(self.HOTEL, "Taif", cin, cout, 2)
            self.assertEqual(e.exception.reason, "no_key")

    def test_endpoint_without_key_falls_back_cleanly(self):
        import app
        cin, cout = self.stay()
        with mock.patch.dict("os.environ", {}, clear=True):
            r = app.app.test_client().get(f"/api/hotel-prices/h-taif-h01?check_in={cin}&check_out={cout}&adults=2")
        self.assertEqual((r.status_code, r.get_json()["reason"]), (503, "no_key"))
        self.assertEqual(app.app.test_client().get("/api/hotel-prices/att-nasseef").status_code, 404)


class TestDataConnectors(unittest.TestCase):
    def test_google_normalize(self):
        from collect.google_places import normalize
        g = normalize({"id": "ChIJx", "displayName": {"text": "بيت نصيف"},
                       "location": {"latitude": 21.48, "longitude": 39.18}, "rating": 4.6,
                       "userRatingCount": 900, "priceLevel": "PRICE_LEVEL_MODERATE",
                       "priceRange": {"startPrice": {"units": "50"}, "endPrice": {"units": "100"}},
                       "photos": [{"name": "places/ChIJx/photos/abc"}], "googleMapsUri": "https://maps.google.com/?cid=1"})
        self.assertEqual((g["price_level"], g["price_range"], g["photo_ref"]), (2, 75, "places/ChIJx/photos/abc"))

    def test_booking_falls_back_to_estimate_without_credentials(self):
        from collect.hotel_rates import EstimateProvider, get_provider
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertIsInstance(get_provider(), EstimateProvider)


if __name__ == "__main__":
    unittest.main()


class TestGoogleMaps(unittest.TestCase):
    """Google Maps via SerpApi (collect/google_maps_serp.py): names, kinds, hours, matching. No network."""

    def setUp(self):
        from collect import google_maps_serp
        self.g = google_maps_serp

    def test_split_name(self):
        self.assertEqual(self.g.split_name("Olive Garden Abha-مطعم أوليف جاردن أبها"), ("Olive Garden Abha", "مطعم أوليف جاردن أبها"))
        self.assertEqual(self.g.split_name("بنباستك برجر bunbastic burger"), ("bunbastic burger", "بنباستك برجر"))
        self.assertEqual(self.g.split_name("Al-Hada Hotel"), ("Al-Hada Hotel", None))
        self.assertEqual(self.g.split_name("فندق دبليو سويتس - سما أبها"), (None, "فندق دبليو سويتس - سما أبها"))

    def test_kind_and_hours(self):
        self.assertEqual(self.g.kind_of({"type": "Coffee shop"}), "cafe")
        self.assertEqual(self.g.kind_of({"type": "شقق فندقية"}), "hotel")
        self.assertEqual(self.g.kind_of({"type": "Indian restaurant"}), "restaurant")
        self.assertIsNone(self.g.kind_of({"type": "Chalet"}))
        same = {d: "9 AM–1 AM" for d in self.g.DAYS}
        self.assertEqual(self.g.hours_text(same), "Daily 9 AM–1 AM")
        self.assertTrue(self.g.hours_text({**same, "friday": "1 PM–1 AM"}).endswith("Fri 1 PM–1 AM"))

    def test_generic_words_do_not_match(self):
        self.assertLess(self.g.score(["Fog Coffee", "قهوة الضباب"], "8oz Coffee"), 0.6)
        self.assertGreaterEqual(self.g.score(["Zurna", "زورنا"], "ZURNA - زورنا"), 0.6)

    def test_reviewed_data_is_inside_its_city(self):
        import json
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        cities = {c["slug"]: c for c in json.loads((root / "data/seed/cities.json").read_text("utf-8"))}
        for slug, c in cities.items():
            f = root / "data/seed" / slug / "places_google.json"
            if not f.exists():
                continue
            (s, w), (n, e) = c["bbox"]
            for p in json.loads(f.read_text("utf-8"))["places"]:
                self.assertTrue(s <= p["latlng"][0] <= n and w <= p["latlng"][1] <= e, p["id"])
                self.assertEqual(p["source_name"], "Google Maps")
                self.assertIn(p["kind"], ("restaurant", "cafe", "hotel"))


class TestClaudeInstructions(unittest.TestCase):
    """The parser's instructions must map the new cities' landmarks to their city (a live test sent
    "السودة ورجال ألمع" to out_of_scope before these were added)."""

    def test_new_city_landmarks_are_named(self):
        for word, city in (("السودة", "abha"), ("رجال ألمع", "abha"), ("الهدا", "taif"), ("الشفا", "taif")):
            line = next(l for l in llm.SYSTEM.splitlines() if word in l)
            self.assertIn(city, line)
        self.assertIn("NEVER out_of_scope", llm.SYSTEM)

    def test_key_whitespace_is_ignored(self):
        import os
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "  sk-ant-x\n"}):
            self.assertEqual(llm.api_key(), "sk-ant-x")


class TestReplyWriter(unittest.TestCase):
    """T6: Claude writes the reply from the plan; anything not in the plan sends it back to the template.
    Claude is simulated (fetch=...), so no key and no credit are needed."""

    def setUp(self):
        from agent import writer
        from agent.core import handle
        self.w = writer
        self.store = get_store()
        self.resp = handle("أبغى يومين في أبها أنا وزوجتي نحب الطبيعة ميزانيتنا 2500", city="abha")
        self.it = Intent(**{k: v for k, v in self.resp["intent"].items() if k in Intent.__dataclass_fields__})

    def run_with(self, text, lang="ar"):
        r = dict(self.resp)
        return self.w.write(self.it, r, self.store, lang, fetch=lambda body: text)

    def facts(self, lang="ar"):
        return self.w.plan_facts(self.it, self.resp["plan"], self.store, lang)

    def test_good_reply_gets_real_names(self):
        facts, names = self.facts()
        total = facts["total_sar"]
        r = self.run_with(f"تبدأ رحلتكما في [[P1]] ثم الغداء في [[P2]]. التكلفة {total:,} ريال من ميزانية 2,500 ريال.")
        self.assertEqual(r["reply_source"], "claude")
        self.assertIn(names["P1"], r["reply_ai"])
        self.assertNotIn("[[", r["reply_ai"])

    def test_invented_number_is_rejected(self):
        r = self.run_with("تبدأ رحلتكما في [[P1]]. التكلفة 1,234 ريال فقط.")
        self.assertNotIn("reply_ai", r)
        self.assertEqual(r["reply_check"], "rejected")

    def test_unknown_reference_is_rejected(self):
        self.assertNotIn("reply_ai", self.run_with("تبدأ في [[P1]] ثم [[P99]]."))

    def test_other_place_name_is_rejected(self):
        facts, names = self.facts()
        other = next(a["name_ar"] for a in self.store.attractions if a["city"] == "abha" and a["name_ar"] not in names.values()
                     and len(a["name_ar"]) >= 5)
        self.assertNotIn("reply_ai", self.run_with(f"تبدأ في [[P1]] ثم زوروا {other}."))

    def test_api_failure_keeps_the_template(self):
        def boom(body):
            raise TimeoutError
        r = self.w.write(self.it, dict(self.resp), self.store, "ar", fetch=boom)
        self.assertNotIn("reply_ai", r)
        self.assertTrue(r["reply_ar"])

    def test_english_uses_english_names(self):
        facts, names = self.facts("en")
        r = self.run_with(f"Your trip starts at [[P1]]. The total is {facts['total_sar']:,} SAR.", lang="en")
        self.assertEqual(r["reply_lang"], "en")
        self.assertTrue(all(ord(c) < 0x600 for c in names["P1"]), names["P1"])

    def test_no_key_means_no_call(self):
        import os
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            r = self.w.write(self.it, dict(self.resp), self.store, "ar")
        self.assertNotIn("reply_ai", r)


class TestReplyLanguage(unittest.TestCase):
    """An English page never gets an Arabic reply (and an Arabic page never gets an English one)."""

    def setUp(self):
        from agent import writer
        self.w = writer
        self.store = get_store()
        self.resp = core.handle("need to go Abha", city="abha", lang="en")
        self.it = rule_parse("need to go Abha", "abha")

    def test_english_facts_have_no_arabic(self):
        for city, msg in (("abha", "need to go Abha"), ("jeddah", "2 days in Jeddah for a family, 3000 SAR"),
                          ("riyadh", "which places suit families in Riyadh?")):
            r = core.handle(msg, city=city, lang="en")
            it = rule_parse(msg, city)
            facts = (self.w.plan_facts(it, r["plan"], self.store, "en") if r.get("plan")
                     else self.w.recommend_facts(it, r["places"], self.store, "en"))[0]
            text = json.dumps(facts, ensure_ascii=False)
            self.assertFalse(self.w.ARABIC.search(text), (city, msg, text[:300]))

    def test_the_language_is_asked_for_in_the_message(self):
        seen = []
        self.w.write(self.it, dict(self.resp), self.store, "en", fetch=lambda body: seen.append(body) or "Your day starts at [[P1]].")
        self.assertIn("English only", seen[0]["messages"][0]["content"])

    def test_arabic_reply_on_english_page_is_retried_then_dropped(self):
        calls = []
        def fetch(body):
            calls.append(body)
            return "مرحباً! تبدأ الجولة في [[P1]]."
        r = self.w.write(self.it, dict(self.resp), self.store, "en", fetch=fetch)
        self.assertEqual(len(calls), 2)                       # asked once more
        self.assertIn("wrong language", calls[1]["messages"][0]["content"])
        self.assertNotIn("reply_ai", r)                       # still Arabic: the English template is shown
        self.assertEqual(r["reply_check"], "rejected")

    def test_retry_in_english_is_used(self):
        answers = iter(["مرحباً! تبدأ الجولة في [[P1]].", "Your day starts at [[P1]]."])
        r = self.w.write(self.it, dict(self.resp), self.store, "en", fetch=lambda body: next(answers))
        self.assertEqual(r["reply_source"], "claude")
        self.assertTrue(r["reply_ai"].startswith("Your day starts at"))

    def test_english_reply_on_arabic_page_is_dropped(self):
        resp = core.handle("يوم في أبها", city="abha")
        it = rule_parse("يوم في أبها", "abha")
        r = self.w.write(it, dict(resp), self.store, "ar", fetch=lambda body: "Your day starts at [[P1]].")
        self.assertNotIn("reply_ai", r)


class TestHotelLinks(unittest.TestCase):
    """Booking.com / Expedia ids come from the exact hotel's own links, never from a name search."""

    def test_ids_from_booking_site_urls(self):
        from collect.hotel_links import ids_from
        self.assertEqual(ids_from("https://www.booking.com/searchresults.en.html?dest_id=5766371&highlighted_hotels=5766371"
                                  "&dest_type=hotel&checkin=2026-12-20"), {"booking_id": "5766371"})
        self.assertEqual(ids_from("https://www.expedia.com/Hotel-Search?selected=44377495&startDate=2026-12-20"), {"expedia_id": "44377495"})
        self.assertEqual(ids_from("https://www.hotels.com/Hotel-Search?selected=44377495"), {"expedia_id": "44377495"})
        self.assertEqual(ids_from("https://www.expedia.com/Jeddah-Hotels-Lahdat.h44377495.Hotel-Information"), {"expedia_id": "44377495"})
        # a city search names no hotel: no id
        self.assertEqual(ids_from("https://www.booking.com/searchresults.html?ss=Jeddah&dest_type=city&dest_id=-3092186"), {})
        self.assertEqual(ids_from("https://www.agoda.com/partners/partnersearch.aspx?site_id=1"), {})

    def test_collected_ids_reach_the_page_data(self):
        import json
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        links = json.loads((root / "data/seed/hotel_links.json").read_text(encoding="utf-8"))
        page = (root / "static/data.js").read_text(encoding="utf-8")
        import sqlite3
        hotel_ids = {r[0] for r in sqlite3.connect(root / "data/explore_ksa.db").execute("SELECT hotel_id FROM hotel")}
        for hid, v in links.items():
            self.assertIn(hid, hotel_ids)
            for k in ("booking_id", "expedia_id"):
                if v.get(k):
                    self.assertTrue(v[k].isdigit(), (hid, k))
                    self.assertIn(f'"{k}":"{v[k]}"', page.replace(" ", ""), (hid, k))
