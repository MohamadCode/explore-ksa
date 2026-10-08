"""
Cost estimation rules.

OpenStreetMap has no prices, so until Google Places / Booking data is connected
every cost is an ESTIMATE produced by the rules below. Every row stores
`price_source` so the UI can label it honestly ("تقديري").

All numbers are SAR and are the team's working assumptions, not market data.
Tune them here in one place. The same rules are used for every city.
"""
from __future__ import annotations

import re

# --- Restaurants -----------------------------------------------------------
# price_level 1..4  →  average spend per person for one meal (SAR)
MEAL_COST_BY_LEVEL = {1: 35, 2: 75, 3: 150, 4: 260}
CAFE_COST = 30  # coffee + something sweet, per person

# International chains are skipped: the product is about local experiences.
SKIP_BRANDS = [
    "mcdonald", "ماكدونالدز", "pizza hut", "بينزا هت", "بيتزا هت", "burger king", "kfc", "hardee",
    "domino", "subway", "dunkin", "دانكن", "tim hortons", "تيم هورتونز", "starbucks", "ستاربكس",
    "costa", "applebee", "friday", "ruby tuesday", "fuddruckers", "ihop", "outback",
    "cheesecake factory", "pizzaexpress", "pizza express", "coffee bean", "casper & gambini",
    "paul", "esquires", "esso", "juice world", "shisha",
]

LEVEL1_CUISINE = {"chicken", "burger", "shawarma", "fast_food", "breakfast", "kebab", "pakistani",
                  "indian", "filipino", "indonesian", "egyptian", "yemeni", "sandwich", "pizza", "salad",
                  "healthy", "malaysian", "juice"}
LEVEL3_CUISINE = {"sushi", "steak", "steak_house", "brazilian", "french", "japanese"}
LEVEL3_WORDS = ["beach club", "lounge", "shang palace", "steak house", "butcher", "la mer", "obo beach",
                "waterfront kitchen", "ukiyo", "il gabbiano", "الجبيانو", "san carlo", "le comptoir",
                "al nakheel", "النخيل", "the palm garden", "la plage", "marmalade", "spears", "brasa"]
LEVEL1_WORDS = ["البيك", "albaik", "al baik", "kudu", "كودو", "طازج", "tazaj", "مندي", "شاورما", "shawarma",
                "pakistani", "باكستاني", "كباب", "بخاري", "فول", "مطبق", "crepe", "كريب", "juice"]

SEAFOOD_WORDS = ["seafood", "fish", "سمك", "أسماك", "اسماك", "صيد", "shrimp", "شريمب", "crab", "كابوريا",
                 "baeshen", "ba’eshen", "nakheel", "النخيل", "السقالة", "saedi"]
LOCAL_WORDS = ["البيك", "albaik", "مندي", "حجاز", "بخاري", "regional", "arab", "طازج", "مطبق", "فول",
               "saudi", "yemeni", "العدني", "روشان", "السكرية", "مذاق زمان", "قمرية", "هانم", "abu zaid",
               "sultan shawarma", "سلطان شاورما", "kebab aleppo", "بافرط", "دار القهوة", "دارة القهوة"]
SEA_VIEW_WORDS = ["beach", "شاطئ", "la mer", "waterfront", "marina", "sail", "la plage", "obo", "palm beach",
                  "السقالة", "al nakheel"]

CUISINE_AR = {
    "seafood": "مأكولات بحرية", "fish": "مأكولات بحرية", "arab": "عربي", "regional": "محلي",
    "lebanese": "لبناني", "turkish": "تركي", "italian": "إيطالي", "pizza": "بيتزا", "japanese": "ياباني",
    "sushi": "سوشي", "chinese": "صيني", "korean": "كوري", "indian": "هندي", "pakistani": "باكستاني",
    "indonesian": "إندونيسي", "filipino": "فلبيني", "egyptian": "مصري", "brazilian": "برازيلي",
    "american": "أمريكي", "burger": "برجر", "steak": "ستيك", "steak_house": "ستيك", "barbecue": "مشويات",
    "grill": "مشويات", "kebab": "كباب", "chicken": "دجاج", "breakfast": "فطور", "middle_eastern": "شرق أوسطي",
    "international": "عالمي", "salad": "صحي", "healthy": "صحي", "coffee_shop": "قهوة مختصة",
    "persian": "فارسي", "malaysian": "ماليزي", "french": "فرنسي", "pastry": "حلويات ومخبوزات",
    "shawarma": "شاورما", "armenian": "أرمني", "thai": "تايلندي", "gulf": "خليجي", "najdi": "نجدي",
    "mandi": "مندي وكبسة",
}


def _has(text, words):
    t = (text or "").lower()
    return any(w.lower() in t for w in words)


def should_skip(name: str) -> bool:
    return _has(name, SKIP_BRANDS)


def restaurant_level(name: str, cuisine: str | None) -> int:
    cuisines = set(re.split(r"[;,]", (cuisine or "").lower())) - {""}
    blob = f"{name} {cuisine or ''}"
    if _has(blob, LEVEL3_WORDS) or cuisines & LEVEL3_CUISINE:
        return 3
    if _has(blob, LEVEL1_WORDS) or (cuisines and cuisines <= LEVEL1_CUISINE):
        return 1
    return 2


def restaurant_tags(name: str, cuisine: str | None, kind: str) -> list[str]:
    blob = f"{name} {cuisine or ''}"
    tags = ["cafe"] if kind == "cafe" else ["food"]
    if _has(blob, SEAFOOD_WORDS):
        tags.append("seafood")
    if _has(blob, LOCAL_WORDS):
        tags.append("local")
    if _has(blob, SEA_VIEW_WORDS):
        tags.append("sea_view")
    if "breakfast" in (cuisine or "") or _has(name, ["فطور", "فول", "breakfast"]):
        tags.append("breakfast")
    return tags


def cuisine_ar(cuisine: str | None, tags: list[str], kind: str) -> str:
    if kind == "cafe":
        return "مقهى"
    if "seafood" in tags:
        return "مأكولات بحرية"
    for c in re.split(r"[;,]", (cuisine or "").lower()):
        if c.strip() in CUISINE_AR:
            return CUISINE_AR[c.strip()]
    if "local" in tags:
        return "محلي"
    return "مطعم"


# --- Hotels ----------------------------------------------------------------
# tier → estimated nightly rate for one standard room (SAR)
HOTEL_RATE_BY_TIER = {"luxury": 1500, "upscale": 800, "midscale": 450, "economy": 260}
TIER_AR = {"luxury": "فاخر", "upscale": "راقٍ", "midscale": "متوسط", "economy": "اقتصادي"}

LUXURY = ["park hyatt", "shangri-la", "four seasons", "waldorf", "rosewood", "ritz", "edition", "qasr al sharq",
          "fairmont", "raffles", "oberoi", "kempinski", "sofitel", "al faisaliah"]
UPSCALE = ["hilton", "sheraton", "westin", "le meridien", "le méridien", "radisson blu", "crowne", "galleria",
           "curio", "seafront", "هياة هاووس", "hyatt house", "movenpick", "mövenpick", "intercontinental",
           "swissotel", "swissôtel", "pullman", "hyatt regency", "narcissus"]
MIDSCALE = ["holiday inn", "novotel", "ramada", "boudl", "mercure", "red sea palace", "three points",
            "joudyan", "annakheel", "golden tulip", "swiss", "savoye", "ruve", "hujra", "park inn", "frontel",
            "saja", "al eiman"]
ECONOMY = ["ibis", "شقق", "أجنحة", "للوحدات", "ضيافة", "braira", "kiswah"]
HOTEL_WORDS_AR = ["فندق", "أجنحة", "اجنحة", "شقق", "منتجع", "نزل", "وحدات", "سكن", "ضيافة", "هاوس", "أوتاز"]


def hotel_tier(name: str, stars: str | None) -> str:
    if _has(name, LUXURY):
        return "luxury"
    if _has(name, UPSCALE):
        return "upscale"
    if _has(name, MIDSCALE):
        return "midscale"
    if _has(name, ECONOMY):
        return "economy"
    try:
        s = float(stars or 0)
        if s >= 5:
            return "luxury"
        if s >= 4:
            return "upscale"
        if s >= 3:
            return "midscale"
    except ValueError:
        pass
    return "economy"


def looks_like_hotel(name: str) -> bool:
    """Filters OSM noise (e.g. a district name mis-tagged as a hotel)."""
    if not name:
        return False
    if any("가" <= ch <= "힯" for ch in name):  # stray non-Arabic/Latin scripts
        return False
    has_arabic = any("؀" <= ch <= "ۿ" for ch in name)
    if has_arabic and not _has(name, HOTEL_WORDS_AR):
        return False
    return True


# --- Transport --------------------------------------------------------------
# Ride-hailing estimate between two stops (used for every city; Riyadh's metro is not modelled yet).
def ride_cost(km: float) -> int:
    return int(round(max(15.0, 9.0 + 2.1 * km)))


def ride_minutes(km: float) -> int:
    speed = 30 if km < 10 else 50  # city streets vs. corniche / expressway runs; + ~6 min pickup
    return int(round(6 + km / speed * 60))
