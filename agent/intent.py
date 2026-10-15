"""
Understanding the traveller's request  →  a structured Intent.

Two parsers produce the same Intent:
  * LLMParser  (agent/llm.py)  – Claude reads the message and fills a JSON schema via tool use.
  * RuleParser (this file)     – keyword/regex parser for Saudi-dialect Arabic + basic English.
The agent tries the LLM first and silently falls back to the rules, so the demo
works offline and never breaks if the API is down (report §4.3 safety requirement).

City: the platform covers eight cities (data/seed/cities.json). The city the user names wins;
otherwise the city currently open in the interface is used. Unsupported cities → out_of_scope.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from agent.data import DEFAULT_CITY, load_cities

SEED = Path(__file__).resolve().parent.parent / "data" / "seed"

INTERESTS = ["heritage", "sea", "art", "shopping", "family", "relax", "night",
             "seafood", "local_food", "coffee", "beach", "religious", "nature"]
STYLES = ["economy", "balanced", "premium"]
HOTEL_TIERS = ["economy", "midscale", "upscale", "luxury"]

CITIES = load_cities()
CITY_SLUGS = list(CITIES)
# area words per city, in seed order: {"jeddah": [("balad", [...words]), ...], ...}
CITY_AREAS = {s: [(a["id"], a.get("words", [])) for a in json.loads((SEED / s / "areas.json").read_text("utf-8"))]
              for s in CITY_SLUGS}
AREAS = [a for s in CITY_SLUGS for a, _ in CITY_AREAS[s]]


@dataclass
class Intent:
    mode: str = "plan"                 # plan | recommend | out_of_scope | smalltalk
    budget_sar: float | None = None    # total budget for the whole group and whole trip
    days: int = 1
    nights: int | None = None
    travelers: int = 1
    group: str = "solo"                # solo | couple | family | friends
    interests: list = field(default_factory=list)
    style: str = "balanced"            # economy | balanced | premium
    good_food: bool = False            # "مطعم كويس" → aim for a better restaurant
    pace: str = "normal"               # relaxed | normal
    needs_hotel: bool = False
    hotel_tier: str | None = None
    areas: list = field(default_factory=list)
    other_city: str | None = None
    month: int | None = None
    parser: str = "rules"
    understood_ar: list = field(default_factory=list)
    city: str = DEFAULT_CITY           # one of data/seed/cities.json slugs

    def to_dict(self):
        return asdict(self)


# ---------------------------------------------------------------- normalisation
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_DIACRITICS = re.compile(r"[ً-ْـ]")


def normalize(text: str) -> str:
    t = text.translate(_AR_DIGITS)
    t = _DIACRITICS.sub("", t)
    t = re.sub("[إأآٱ]", "ا", t)
    t = t.replace("ة", "ه").replace("ى", "ي").replace("ؤ", "و").replace("ئ", "ي")
    t = t.replace("،", ",").replace("٬", "").replace("٫", ".")
    return f" {t.lower()} "


_PREFIX = "(?:وبال|وال|بال|فال|لل|ال|و|ب|ل|ف)?"


def _match(t: str, word: str) -> bool:
    """Short Arabic keywords (≤3 letters) and all Latin keywords must match a whole word,
    otherwise "فن" (art) would match inside "فندق" (hotel) and "sea" inside "season".
    Arabic words may carry a clitic prefix (ال، ب، و، ل): "بحر" matches "البحر"."""
    w = _n(word)
    if re.search(r"[a-z]", w):
        return re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", t) is not None
    if len(w) <= 3:
        return re.search(rf"(?<!\w){_PREFIX}{re.escape(w)}(?!\w)", t) is not None
    return w in t


def _any(t, words):
    return any(_match(t, w) for w in words)


def _n(w: str) -> str:
    """Keywords go through the same normalisation as the message (ئ→ي, ة→ه, أ→ا …)."""
    return normalize(w).strip()


# ---------------------------------------------------------------- cities
OTHER_CITIES = {"العلا": "العلا", "تبوك": "تبوك",
                "ينبع": "ينبع", "حايل": "حائل", "حائل": "حائل", "جازان": "جازان", "جيزان": "جازان",
                "نجران": "نجران", "الباحه": "الباحة", "الاحساء": "الأحساء", "القصيم": "القصيم", "بريده": "بريدة",
                "دبي": "دبي", "القاهره": "القاهرة", "dubai": "دبي", "alula": "العلا",
                "tabuk": "تبوك", "yanbu": "ينبع", "cairo": "القاهرة"}
# a city name right after these words is not the destination: "من الرياض" (from), "باب مكة", "طريق مكة"
_NOT_DEST_BEFORE = {"من", "باب", "طريق", "from"}


def _city_pattern(word: str) -> str:
    w = _n(word)
    if re.search(r"[a-z]", w):
        return rf"(?<![a-z]){re.escape(w)}(?![a-z])"
    if w.startswith("ال"):
        return rf"(?<!\w)(?:و|ف)?(?:وبال|بال|لل|ال){re.escape(w[2:])}(?!\w)"
    return rf"(?<!\w)(?:وب|ول|و|ب|ل|ف)?{re.escape(w)}(?!\w)"


def _mentions(t: str, words) -> list[int]:
    """Start positions of destination mentions (skipping "from X", "Bab Makkah" …)."""
    out = []
    for w in words:
        for m in re.finditer(_city_pattern(w), t):
            before = t[:m.start()].split()
            if before and before[-1] in _NOT_DEST_BEFORE:
                continue
            out.append(m.start())
    return out


def detect_city(t: str):
    """→ (slug or None, unsupported_city_name or None). Explicit names beat hint words; earliest wins."""
    for key in ("words", "hint_words"):
        found = [(pos, slug) for slug in CITY_SLUGS for pos in _mentions(t, CITIES[slug][key])]
        if found:
            return min(found)[1], None
    other = [(pos, name) for w, name in OTHER_CITIES.items() for pos in _mentions(t, [w])]
    return None, (min(other)[1] if other else None)


# ---------------------------------------------------------------- vocabulary
WORD_NUMBERS = {
    "الفين": 2000, "الفان": 2000, "ثلاث الاف": 3000, "ثلاثه الاف": 3000, "اربع الاف": 4000, "اربعه الاف": 4000,
    "خمس الاف": 5000, "خمسه الاف": 5000, "عشر الاف": 10000, "عشره الاف": 10000,
    "الف": 1000, "خمسميه": 500, "خمسمئه": 500, "خمسمايه": 500, "اربعميه": 400, "اربعمئه": 400,
    "ثلاثميه": 300, "ثلاثمئه": 300, "ميتين": 200, "مئتين": 200, "ميتين ريال": 200, "ميه": 100, "مئه": 100,
    "سبعميه": 700, "سبعمئه": 700, "ستميه": 600, "ستمئه": 600, "ثمانميه": 800, "تسعميه": 900,
}
DAY_WORDS = {"يومين": 2, "ثلاث ايام": 3, "ثلاثه ايام": 3, "اربع ايام": 4, "اربعه ايام": 4,
             "خمس ايام": 5, "خمسه ايام": 5, "اسبوع": 7, "ويكند": 2, "نهايه الاسبوع": 2,
             "two days": 2, "three days": 3, "weekend": 2, "a week": 7}
NIGHT_WORDS = {"ليلتين": 2, "ليله وحده": 1, "ليله": 1, "ثلاث ليالي": 3, "ثلاث ليال": 3, "اربع ليالي": 4}
INTEREST_WORDS = {
    "heritage": ["تاريخ", "تراث", "البلد", "قديم", "اثار", "حجازي", "history", "historic", "heritage", "old town"],
    "sea": ["بحر", "البحر", "كورنيش", "بحري", "غروب", "sea", "corniche", "sunset", "waterfront"],
    "beach": ["شاطي", "سباحه", "بحر ونسبح", "غوص", "beach", "swim", "snorkel"],
    "art": ["فن", "فنون", "معرض", "معارض", "متحف", "متاحف", "art", "museum", "gallery"],
    "shopping": ["تسوق", "مول", "مولات", "شوبينق", "shopping", "mall"],
    "family": ["عايله", "عائله", "عائلي", "عايلي", "اطفال", "الاطفال", "العيال", "عيالي", "بزران", "اهلي", "family", "kids"],
    "relax": ["هادي", "هدوء", "رايق", "استرخاء", "روقان", "calm", "quiet", "relax"],
    "night": ["سهره", "بالليل", "مسائي", "night", "evening"],
    "seafood": ["سمك", "اسماك", "مأكولات بحريه", "ماكولات بحريه", "سي فود", "seafood", "fish"],
    "local_food": ["اكل شعبي", "شعبي", "اكل محلي", "حجازي", "سعودي", "مطبق", "فول", "نجدي", "local food"],
    "coffee": ["قهوه", "كوفي", "كافيه", "مقهي", "coffee", "cafe"],
    "religious": ["ديني", "دينيه", "روحاني", "روحانيه", "مساجد", "مزارات", "عمره", "السيره النبويه",
                  "religious", "mosques", "umrah", "ziyarah"],
    "nature": ["طبيعه", "الطبيعه", "جبال", "الجبال", "ضباب", "الضباب", "مطلات", "اطلاله", "خضره", "الورد", "مزارع", "nature", "mountain", "mountains", "hiking", "fog", "views"],
}


def _budget(t: str):
    m = re.search(r"(\d[\d,\.]*)\s*(k|الف|الاف)\b", t)
    if m:
        return float(m.group(1).replace(",", "")) * 1000
    # a number next to a currency / budget word
    for pat in (r"(\d[\d,]*(?:\.\d+)?)\s*(?:ريال|ر\.?س|sar|riyal|rs)",
                r"(?:ميزانيه|ميزانيتي|ميزانيتنا|budget|بحدود|حدود|تقريبا)\D{0,12}(\d[\d,]*(?:\.\d+)?)"):
        m = re.search(pat, t)
        if m:
            return float(m.group(1).replace(",", ""))
    for w, v in sorted(WORD_NUMBERS.items(), key=lambda kv: -len(kv[0])):
        if re.search(rf"(?<![\w]){_n(w)}(?![\w])", t) and _any(t, ["ريال", "ميزانيه", "ميزانيتي", "budget", "بحدود"]):
            return float(v)
    return None


def _days(t: str):
    m = re.search(r"(\d+)\s*-?\s*(?:ايام|يوم|days?)", t)
    if m and 0 < int(m.group(1)) < 15:
        return int(m.group(1))
    for w, v in sorted(DAY_WORDS.items(), key=lambda kv: -len(kv[0])):
        if _match(t, w):
            return v
    return None


def _nights(t: str):
    m = re.search(r"(\d+)\s*(?:ليالي|ليال|ليله|nights?)", t)
    if m:
        return int(m.group(1))
    for w, v in sorted(NIGHT_WORDS.items(), key=lambda kv: -len(kv[0])):
        if _match(t, w):
            return v
    return None


_NUM_WORDS = {"اثنين": 2, "ثلاث": 3, "ثلاثه": 3, "اربع": 4, "اربعه": 4, "خمس": 5, "خمسه": 5, "ست": 6, "سته": 6,
              "سبع": 7, "سبعه": 7, "ثمان": 8, "ثمانيه": 8, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_PEOPLE = r"(?:اشخاص|شخص|افراد|نفر|people|persons|pax|adults)"


def _travelers(t: str):
    m = re.search(r"(\d+)\s*" + _PEOPLE, t)
    w = re.search(r"(?<!\S)(" + "|".join(_NUM_WORDS) + r")\s+" + _PEOPLE, t)
    dual = re.search(r"(?<!\S)(?:ل|ب)?(?:شخصين|نفرين|فردين)(?!\S)|(?<!\S)(?:two of us|2 of us)(?!\S)", t)
    n = int(m.group(1)) if m else _NUM_WORDS[w.group(1)] if w else 2 if dual else None
    if n:
        return n, ("family" if _any(t, INTEREST_WORDS["family"]) else "friends" if n > 2 else "couple" if n == 2 else "solo")
    if _any(t, INTEREST_WORDS["family"]):
        return 4, "family"
    if _any(t, ["زوجتي", "زوجي", "انا وزوجتي", "شهر عسل", "مع خطيبتي", "my wife", "my husband", "couple", "honeymoon"]):
        return 2, "couple"
    if _any(t, ["ربعي", "اصحابي", "اصدقايي", "اخوياي", "الشباب", "friends"]):
        return 3, "friends"
    return 1, "solo"


def rule_parse(text: str, default_city: str = DEFAULT_CITY) -> Intent:
    t = normalize(text)
    it = Intent(parser="rules", city=default_city if default_city in CITIES else DEFAULT_CITY)

    city, other = detect_city(t)
    if city:
        it.city = city
    elif other:
        it.mode, it.other_city = "out_of_scope", other
        it.understood_ar = describe(it)
        return it

    it.budget_sar = _budget(t)
    days, nights = _days(t), _nights(t)
    if nights and not days:
        days = nights + 1
    it.days = max(1, min(days or 1, 7))
    it.nights = nights
    it.travelers, it.group = _travelers(t)
    it.interests = [k for k, words in INTEREST_WORDS.items() if _any(t, words)]
    if it.group == "family" and "family" not in it.interests:
        it.interests.append("family")
    it.areas = [a for a, words in CITY_AREAS[it.city] if _any(t, words)]
    if "balad" in it.areas and "heritage" not in it.interests:
        it.interests.append("heritage")

    if _any(t, ["رخيص", "اقتصادي", "ارخص", "توفير", "على قد", "محدوده", "cheap", "budget-friendly", "low budget"]):
        it.style = "economy"
    elif _any(t, ["فخم", "فاخر", "لكجري", "لاكشري", "راقي", "vip", "luxury", "fancy"]):
        it.style = "premium"
    it.good_food = _any(t, ["مطعم كويس", "مطعم حلو", "مطعم ممتاز", "مطعم زين", "مطعم مميز", "اكل حلو",
                            "افضل مطعم", "good restaurant", "nice restaurant", "great food"])
    if _any(t, ["هادي", "هدوء", "رايق", "بدون زحمه", "relaxed", "slow"]):
        it.pace = "relaxed"

    it.needs_hotel = it.days > 1 or bool(nights) or _any(t, ["فندق", "سكن", "اقامه", "انام", "hotel", "stay"])
    if _any(t, ["فندق فخم", "فندق فاخر", "luxury hotel", "5 نجوم", "خمس نجوم"]):
        it.hotel_tier = "luxury"
    elif _any(t, ["فندق رخيص", "فندق اقتصادي", "cheap hotel", "budget hotel"]):
        it.hotel_tier = "economy"

    # questions without trip details → recommendations, not a full itinerary
    asking = _any(t, [" وش ", " ايش ", " شنو ", "ما هي", "ماهي", "اقترح", "انصحني", "وين ", "what are", "suggest",
                      "recommend", "اماكن", "مطاعم"])
    planning = it.budget_sar or days or nights or _any(t, ["خطه", "جدول", "برنامج", "رحله", "يوم", "اطلع", "plan",
                                                          "itinerary", "trip", "عمره"])
    if asking and not planning:
        it.mode = "recommend"
    signal = (planning or asking or it.interests or it.areas or it.group != "solo" or it.style != "balanced"
              or it.good_food or it.needs_hotel or city)
    if not signal:
        it.mode = "smalltalk"
    it.understood_ar = describe(it)
    return it


def describe(it: Intent) -> list[str]:
    """Short Arabic chips shown in the UI so the user sees what the agent understood."""
    out = []
    if it.mode == "out_of_scope":
        return [f"مدينة أخرى: {it.other_city}"]
    out.append(CITIES.get(it.city, CITIES[DEFAULT_CITY])["name_ar"])
    if it.budget_sar:
        out.append(f"الميزانية {int(it.budget_sar):,} ريال")
    if it.mode == "plan":
        out.append({1: "يوم واحد", 2: "يومان"}.get(it.days, f"{it.days} أيام"))
    out.append({"solo": "شخص واحد", "couple": "شخصان", "family": f"عائلة ({it.travelers})",
                "friends": f"أصدقاء ({it.travelers})"}[it.group])
    names = {"heritage": "تاريخ وتراث", "sea": "البحر", "beach": "شواطئ", "art": "فنون", "shopping": "تسوق",
             "family": "مناسب للعائلة", "relax": "هدوء", "night": "سهرة", "seafood": "مأكولات بحرية",
             "local_food": "أكل محلي", "coffee": "قهوة", "religious": "زيارة دينية",
             "nature": "طبيعة وجبال"}
    out += [names[i] for i in it.interests if i in names and not (i == "family" and it.group == "family")]
    if it.good_food:
        out.append("مطعم مميز")
    out.append({"economy": "أسلوب اقتصادي", "balanced": "أسلوب متوازن", "premium": "أسلوب فاخر"}[it.style])
    if it.needs_hotel:
        out.append("يشمل الفندق")
    return out
