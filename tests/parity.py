"""
Parity check: the static preview's JavaScript engine must give the same answers as the Python agent.
Run:  python tests/parity.py      (needs Node.js)
"""
import itertools
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent import core  # noqa: E402

MESSAGES = [
    "أبغى يوم هادي على البحر مع مطعم كويس.", "عندي ميزانية 500 ريال وأبغى أطلع يوم كامل.",
    "وش الأماكن المناسبة للعائلة في جدة؟", "أبغى أماكن تاريخية ومطعم قريب منها.",
    "رحلة عائلية 3 أيام بميزانية 4000 ريال", "أبغى أروح الرياض", "مرحبا",
    "يومين في جدة بفندق فخم بميزانية 2500 ريال", "عندي 40 ريال بس ابغى اطلع يوم",
    "ابغى يوم اقتصادي في البلد وأكل شعبي", "أنا وزوجتي ويكند رايق وسمك بميزانية ألفين ريال",
    "5 أشخاص يوم في أبحر وشاطئ", "أسبوع في جدة لعائلة بميزانية 15000 ريال",
    "2 days in Jeddah with my family, budget 3000 SAR, beach and seafood", "أحب الفن والمعارض يوم كامل",
    "ميزانيتي خمسمية ريال ليلة وحدة", "12 شخص يوم واحد بميزانية 3000 ريال",
    # other cities
    "أبغى يوم تاريخي في الرياض القديمة ومطعم نجدي.", "مساء رايق في الدرعية بميزانية 500 ريال",
    "عمرة 3 أيام بفندق قريب من الحرم بميزانية 6000 ريال", "وش الأماكن المناسبة للعائلة في المدينة المنورة؟",
    "يوم زيارة لقباء والمساجد التاريخية بميزانية 250 ريال", "يوم هادي على البحر في الدمام بميزانية 300 ريال",
    "أحب الفن والمتاحف يوم كامل في الخبر بميزانية 300 ريال", "جاي من الرياض لجدة يومين", "أبغى خطة في العلا",
    "ويكند في الدمام لعائلة بفندق فخم بميزانية 2500 ريال", "2 days in Riyadh, budget 2000 SAR",
    "يومين في أبها وأبغى أزور رجال ألمع بميزانية 2500 ريال", "أبغى يوم في الطبيعة والجبال في الطائف بميزانية 400 ريال",
    "يوم تراثي في المفتاحة ومطعم شعبي", "يوم في الهدا ومزارع الورد لعائلة بميزانية 900 ريال", "جاي من أبها للطائف",
]
CITY_CONTEXT = ["jeddah", "riyadh", "makkah", "madinah", "dammam", "khobar", "abha", "taif"]
KEYS = ["mode", "reply_ar", "city"]
PLAN_KEYS = ["selection", "total", "breakdown", "feasible", "gap", "suggested_budget", "cuts", "changes", "remaining"]
INTENT_KEYS = ["mode", "budget_sar", "days", "nights", "travelers", "group", "interests", "style", "good_food",
               "pace", "needs_hotel", "hotel_tier", "areas", "other_city", "understood_ar", "city"]


def scenarios():
    out = [{"message": m} for m in MESSAGES]
    # the same request typed while each city is open in the interface
    for c in CITY_CONTEXT:
        out += [{"message": m, "city": c} for m in ("يوم عائلي بميزانية 1200 ريال", "وش الأماكن المناسبة للعائلة؟",
                                                     "رحلة 3 أيام بميزانية 2000 ريال")]
    for c in ("jeddah", "riyadh", "makkah"):
        base = core.handle("رحلة عائلية 3 أيام بميزانية 4000 ريال", city=c)
        it, prev = base["intent"], base["plan"]["selection"]
        for adj in [{"hotel_tier": t} for t in ("economy", "midscale", "upscale", "luxury")] + \
                   [{"budget_sar": b} for b in (300, 900, 1800, 2500, 6000, 20000)] + \
                   [{"food_level": 1}, {"food_level": 3}, {"days": 1}, {"days": 5}, {"style": "premium"}, {"travelers": 7}]:
            out.append({"message": "", "intent": it, "previous": prev, "adjustments": adj, "city": c})
    for b, d, g in itertools.product([120, 700, 2200, 9000], [1, 2, 4], ["solo", "family"]):
        msg = f"{'رحلة عائلية' if g == 'family' else 'رحلة'} {d} أيام بميزانية {b} ريال"
        out.append({"message": msg})
        out.append({"message": msg, "city": CITY_CONTEXT[(b + d) % 6]})
    return out


def main():
    sc = scenarios()
    py = [core.handle(s["message"], adjustments=s.get("adjustments"), previous=s.get("previous"),
                      intent=s.get("intent"), city=s.get("city")) for s in sc]
    js = json.loads(subprocess.run(["node", str(Path(__file__).with_name("parity_runner.js"))],
                                   input=json.dumps(sc, ensure_ascii=False), capture_output=True, text=True,
                                   check=True).stdout)
    bad = 0
    for s, p, j in zip(sc, py, js):
        diffs = [k for k in KEYS if p.get(k) != j.get(k)]
        diffs += [f"intent.{k}" for k in INTENT_KEYS if p["intent"].get(k) != j["intent"].get(k)]
        if "plan" in p:
            diffs += [f"plan.{k}" for k in PLAN_KEYS if p["plan"].get(k) != j["plan"].get(k)]
            # the order of each day and its times (lunch can come after the second stop)
            route = lambda plan: [[(i["slot"], i["time"], i["slot_ar"], i["id"]) for i in d["items"]] for d in plan["days"]]
            diffs += ["plan.selection"] if route(p["plan"]) != [[tuple(x) for x in d] for d in route(j["plan"])] else []
        if "places" in p:
            diffs += ["places"] if [x["id"] for x in p["places"]] != [x["id"] for x in j["places"]] else []
        if diffs:
            bad += 1
            print("✗", s.get("city"), s.get("message") or s.get("adjustments"), diffs)
            for k in diffs[:3]:
                a, b = (p, j) if "." not in k else (p[k.split(".")[0]], j[k.split(".")[0]])
                kk = k.split(".")[-1]
                print("   py:", json.dumps(a.get(kk), ensure_ascii=False)[:300])
                print("   js:", json.dumps(b.get(kk), ensure_ascii=False)[:300])
    print(f"parity: {len(sc) - bad}/{len(sc)} scenarios identical")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
