"""Arabic replies built only from the plan data (no free-form generation → no invented facts)."""
from agent.data import DEFAULT_CITY, load_cities
from agent.intent import Intent

CITIES = load_cities()


def sar(x) -> str:
    return f"{int(round(x)):,} ريال"


def count_ar(n: int, one: str, two: str, few: str, many: str) -> str:
    """Arabic number agreement: 1 → one, 2 → dual, 3–10 → plural, 11+ → singular accusative."""
    if n == 1:
        return one
    if n == 2:
        return two
    return f"{n} {few if n <= 10 else many}"


def city_name(slug) -> str:
    return CITIES.get(slug, CITIES[DEFAULT_CITY])["name_ar"]


def cities_list_ar() -> str:
    names = [c["name_ar"] for c in CITIES.values()]
    return "، ".join(names[:-1]) + " و" + names[-1]


def out_of_scope_reply(it: Intent) -> str:
    return (f"المنصة تغطي حاليًا: {cities_list_ar()}، ولا تشمل {it.other_city} بعد. "
            "اختر إحدى هذه المدن وأرتب لك يومك بالأماكن والمطاعم والتكلفة.")


def smalltalk_reply(it: Intent) -> str:
    return (f"أهلًا! قل لي وش تحب تسوي في {city_name(it.city)}، وكم يوم، وكم ميزانيتك تقريبًا، "
            "وأرتب لك خطة واضحة بالأماكن والمطاعم والتكلفة.")


def plan_reply(it: Intent, plan: dict, locks: dict) -> str:
    parts = []
    dur = count_ar(it.days, "يوم", "يومين", "أيام", "يومًا")
    first = plan["days"][0]["items"] if plan["days"] else []
    if first:
        route = "، ثم ".join(dict.fromkeys(i["area_ar"] for i in first))
        parts.append(f"رتبت لك خطة {dur} في {city_name(it.city)}: تبدأ في {route}.")
    if plan["hotel"]:
        h = plan["hotel"]
        nights = count_ar(h["nights"], "ليلة واحدة", "ليلتين", "ليالٍ", "ليلة")
        parts.append(f"الإقامة في {h['name']} ({h['tier_ar']}) لمدة {nights}.")
    if it.budget_sar:
        if plan["feasible"]:
            parts.append(f"التكلفة التقديرية {sar(plan['total'])} من ميزانيتك {sar(it.budget_sar)}، "
                         f"ويتبقى {sar(plan['remaining'])}.")
        elif locks.get("hotel_tier") and plan["hotel"]:
            parts.append(f"مع فندق {plan['hotel']['tier_ar']} أقل تكلفة ممكنة للرحلة {sar(plan['total'])}، "
                         f"أي أعلى من ميزانيتك بـ {sar(plan['gap'])}. ارفع الميزانية إلى {sar(plan['suggested_budget'])} "
                         "أو اختر مستوى فندق أقل.")
        else:
            parts.append(f"ميزانية {sar(it.budget_sar)} لا تكفي لهذه الخطة حتى بعد اختيار الأرخص؛ أقل تكلفة وصلت لها "
                         f"{sar(plan['total'])}. جرّب {sar(plan['suggested_budget'])} أو تقليل الأيام.")
    else:
        parts.append(f"التكلفة التقديرية {sar(plan['total'])}. حدد ميزانية وأضبط الخطة عليها.")
    if plan.get("cuts") and plan["feasible"]:
        parts.append("لتبقى ضمن الميزانية: " + "، ".join(plan["cuts"]) + ".")
    if plan["changes"]:
        what = "مستوى الفندق" if locks.get("hotel_tier") else "مستوى المطاعم" if locks.get("food_level") else "الخطة"
        n = count_ar(len(plan["changes"]), "عنصر واحد", "عنصران", "عناصر", "عنصرًا")
        tail = " وبقيت الخطة ضمن الميزانية" if plan["feasible"] and it.budget_sar else ""
        parts.append(f"بعد تعديل {what} تغيّر {n}{tail}.")
    if it.travelers > 1:
        parts.append(f"الأسعار محسوبة لـ {it.travelers} أشخاص.")
    return " ".join(parts)


def recommend_reply(it: Intent, places: list) -> str:
    if not places:
        return "ما لقيت أماكن تطابق طلبك بالضبط. جرّب تذكر نوع التجربة: تاريخ، بحر، فنون، تسوق أو أكل."
    who = "للعائلة " if it.group == "family" else ""
    names = "، ".join(p["name"] for p in places[:3])
    return (f"هذه أبرز الأماكن المناسبة {who}في {city_name(it.city)} حسب طلبك: {names}. "
            "لكل مكان اقترحت مطعمًا قريبًا منه، وتقدر تحوّلها لخطة يوم كامل بالتكلفة.")
