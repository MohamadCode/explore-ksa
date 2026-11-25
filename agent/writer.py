"""
T6: Claude writes the reply to the traveller, from the plan the planner already built.

The planner (agent/planner.py) decides every place, time and price from the database. Claude only turns
that plan into a short, friendly reply in the traveller's language. Its answer is checked before it is
shown, and the fixed template reply (agent/respond.py, static/app.js) is used instead whenever:

  * there is no key, the call fails or is slow (timeout), or the answer is empty;
  * a place is mentioned that is not in this plan (Claude must write places as [[P1]], [[P2]] … and we
    put in the exact name ourselves, so a misspelt or invented place cannot appear);
  * a number appears that is not one of the plan's own numbers (costs, budget, days, people …);
  * the name of another place in the city appears in the text;
  * it is not in the interface language (an English page gets no Arabic letters, an Arabic page gets
    Arabic). The facts sent for an English page are English only, the language is asked for in the
    message itself, and a reply in the wrong language is asked for once more before the template is used.

Uses the same key and model as the parser (agent/llm.py): ANTHROPIC_API_KEY, EXPLORE_LLM_MODEL.
"""
from __future__ import annotations

import json
import os
import re
import urllib.request
from functools import lru_cache
from pathlib import Path

from agent import llm

TIMEOUT = 6.0
MAX_TOKENS = 220
REF = re.compile(r"\[\[(P\d{1,2})\]\]")
DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
NUMBER = re.compile(r"\d[\d,٬]*(?:\.\d+)?")
ARABIC = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")
SEED = Path(__file__).resolve().parent.parent / "data" / "seed"

SYSTEM = """You write the reply of "Explore Saudi", a trip planner for Saudi cities. The planner has ALREADY
chosen every place, time and price; you only explain its plan to the traveller, warmly and briefly.

Rules (a program checks your text and throws it away if you break one):
- Use ONLY the facts in the JSON. Do not add places, prices, times, distances, opening hours or advice
  that is not in it. Never mention a place that is not in the JSON.
- Write every place as its reference in double brackets, for example [[P3]]. Never write a place's name.
- Copy numbers exactly as they appear in the JSON. Do not compute new numbers. Currency: write "SAR" in
  English and "ريال" in Arabic.
- At most 3 short sentences (about 60 words), no lists, no headings, no emojis, no markdown.
- No praise or descriptions that are not in the JSON: no "famous", "luxurious", "stunning", "delicious",
  "wonderful", "best"… (in Arabic: no رائع/رائعة، شهير، فاخر، خلاب، لذيذ، أفضل، مميز). Describe a place only
  with its "type" or its "why" text, and do not promise how the trip will feel.
- Language: {lang}. Arabic = clear, friendly Modern Standard Arabic a Saudi reader finds natural.
- For a plan: say how the first day starts (one or two places), the hotel if there is one, and the total
  cost against the budget when a budget is given. If "feasible" is false, say plainly that the budget is
  not enough and give "suggested_budget_sar". You may use one "why" text to say why a stop fits.
- For "suggestions": name two or three of them and why they fit. They are NOT a schedule: no times, no
  order of visit. End by saying they can be turned into a full costed day.
"""


# ---------------------------------------------------------------- facts sent to Claude
@lru_cache(maxsize=None)
def _english(city: str) -> dict:
    """English type / why texts for attractions (data/seed/<city>/en.json, the same ones the page shows)."""
    f = SEED / city / "en.json"
    return json.loads(f.read_text(encoding="utf-8")).get("attractions", {}) if f.exists() else {}


def _texts(store, item: dict, lang: str) -> dict:
    """"type" and "why" for one stop, in the reply's language only (nothing Arabic for an English page)."""
    if lang != "en":
        return {"type": item.get("type_ar"), **({"why": item["why_ar"]} if item.get("why_ar") else {})}
    x = store.by_id.get(item["id"]) or {}
    en = _english(x.get("city") or "").get(x.get("attraction_id") or "", {})
    out = {"type": en.get("type") or item.get("kind")}
    if en.get("why"):
        out["why"] = en["why"]
    return out


def _name(store, pid: str, fallback: str, lang: str, latin: str | None = None) -> str:
    x = store.by_id.get(pid) or {}
    if lang == "en":  # the English name, then the Latin-letter one the page shows, then the stored one
        return x.get("name_en") or latin or x.get("name") or fallback
    return x.get("name_ar") or fallback


def _area(store, area_id, fallback: str, lang: str) -> str | None:
    a = store.areas.get(area_id) if area_id else None
    if lang == "en":
        return a.get("name_en") if a else None
    return fallback


def plan_facts(it, plan: dict, store, lang: str) -> tuple[dict, dict]:
    """→ (facts JSON for Claude, {ref: display name})."""
    refs, names = {}, {}

    def ref(pid, name):
        if pid not in refs:
            refs[pid] = f"P{len(refs) + 1}"
            names[refs[pid]] = name
        return refs[pid]

    days = []
    for d in plan["days"]:
        items = []
        for i in d["items"]:
            nm = _name(store, i["id"], i["name"], lang, i.get("name_latin"))
            row = {"place": ref(i["id"], nm), "kind": i["kind"], "time": i.get("time"),
                   "slot": "late_morning" if i.get("before_lunch") else i.get("slot"),
                   "area": _area(store, i.get("area_id"), i.get("area_ar"), lang),
                   "cost_sar": round(i.get("cost") or 0), **_texts(store, i, lang)}
            items.append(row)
        days.append({"day": d["day"], "stops": items})
    facts = {"city": store.cities[it.city]["name_en" if lang == "en" else "name_ar"], "days": it.days,
             "travelers": it.travelers, "group": it.group, "interests": it.interests, "plan": days,
             "total_sar": round(plan["total"]), "feasible": plan["feasible"]}
    if it.budget_sar:
        facts.update(budget_sar=round(it.budget_sar), remaining_sar=round(plan.get("remaining") or 0))
    if not plan["feasible"] and plan.get("suggested_budget"):
        facts["suggested_budget_sar"] = round(plan["suggested_budget"])
    if plan.get("hotel"):
        h = plan["hotel"]
        facts["hotel"] = {"place": ref(h["id"], _name(store, h["id"], h["name"], lang, h.get("name_latin"))), "level": h["tier"],
                          "nights": h["nights"], "cost_sar": round(h["total"])}
    return facts, names


def recommend_facts(it, places: list, store, lang: str) -> tuple[dict, dict]:
    names, out = {}, []
    for i, p in enumerate(places[:5], 1):
        r = f"P{2 * i - 1}"
        names[r] = _name(store, p["id"], p["name"], lang)
        row = {"place": r, "area": _area(store, p.get("area_id"), p.get("area_ar"), lang), **_texts(store, p, lang)}
        if p.get("nearby_restaurant"):
            n = p["nearby_restaurant"]
            rr = f"P{2 * i}"
            names[rr] = _name(store, n["id"], n["name"], lang)
            row["restaurant_nearby"] = {"place": rr, "km": n["km"]}
        out.append(row)
    return {"city": store.cities[it.city]["name_en" if lang == "en" else "name_ar"], "travelers": it.travelers,
            "group": it.group, "interests": it.interests, "suggestions": out,
            "note": "These are suggestions, not a full plan; the traveller can turn them into a costed day."}, names


# ---------------------------------------------------------------- the check
def _numbers(obj) -> set:
    found = set()
    if isinstance(obj, dict):
        for v in obj.values():
            found |= _numbers(v)
    elif isinstance(obj, list):
        for v in obj:
            found |= _numbers(v)
    elif isinstance(obj, bool):
        pass
    elif isinstance(obj, (int, float)):
        found |= {round(obj), round(obj, 1)}
    elif isinstance(obj, str):
        found |= {float(n.replace(",", "")) for n in NUMBER.findall(obj.translate(DIGITS))}
    return found


def right_language(text: str, lang: str) -> bool:
    """English page: no Arabic letters at all (place names are [[P1]] references, put in later).
    Arabic page: the sentences are Arabic."""
    body = REF.sub("", text or "")
    letters = [c for c in body if c.isalpha()]
    arabic = sum(1 for c in letters if ARABIC.match(c))
    if lang == "en":
        return arabic == 0
    return bool(letters) and arabic >= 0.6 * len(letters)


def check(text: str, facts: dict, names: dict, other_names: list[str], lang: str | None = None) -> str | None:
    """→ the reply with real names in it, or None if anything in it is not from the plan."""
    if not text or "[[" in REF.sub("", text) or len(text) > 1200:
        return None
    if lang and not right_language(text, lang):
        return None
    if any(r not in names for r in REF.findall(text)):
        return None
    allowed = _numbers(facts) | set(range(0, 11))
    for n in NUMBER.findall(REF.sub("", text).translate(DIGITS)):
        try:
            v = float(n.replace(",", "").replace("٬", ""))
        except ValueError:
            return None
        if v not in allowed and round(v) not in allowed:
            return None
    final = REF.sub(lambda m: names[m.group(1)], text).strip()
    mentioned = set(names.values())
    low = final.lower()
    for nm in other_names:
        if nm and len(nm) >= 5 and nm not in mentioned and nm.lower() in low and not any(nm in m for m in mentioned):
            return None
    return final


def _other_names(store, city: str) -> list[str]:
    rows = [x for x in store.by_id.values() if x.get("city") == city]
    return [n for x in rows for n in (x.get("name"), x.get("name_ar"), x.get("name_en")) if n]


# ---------------------------------------------------------------- Claude call
ASK = {"en": "Write the reply in English only. Do not use any Arabic words or letters.",
       "ar": "اكتب الرد باللغة العربية فقط."}


def _ask(facts: dict, lang: str, fetch=None, again: bool = False) -> str:
    lang = "en" if lang == "en" else "ar"
    note = ASK[lang] + (" Your last reply was in the wrong language." if again and lang == "en" else
                        " كان ردك السابق بلغة غير العربية." if again else "")
    body = {
        "model": os.environ.get("EXPLORE_LLM_MODEL", llm.DEFAULT_MODEL),
        "max_tokens": MAX_TOKENS,
        "system": SYSTEM.replace("{lang}", "English" if lang == "en" else "Arabic"),
        "messages": [{"role": "user", "content": "JSON:\n" + json.dumps(facts, ensure_ascii=False) + "\n\n" + note}],
    }
    if fetch:
        return fetch(body)
    req = urllib.request.Request(llm.API_URL, data=json.dumps(body).encode(), method="POST", headers={
        "x-api-key": llm.api_key(), "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        resp = json.loads(r.read().decode())
    return "".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text").strip()


def write(it, resp: dict, store, lang: str = "ar", fetch=None) -> dict:
    """Adds reply_ai / reply_source to resp when Claude's reply passes the check; never raises."""
    if not (llm.available() or fetch) or resp.get("mode") not in ("plan", "recommend"):
        return resp
    try:
        if resp["mode"] == "plan":
            facts, names = plan_facts(it, resp["plan"], store, lang)
        else:
            if not resp.get("places"):
                return resp
            facts, names = recommend_facts(it, resp["places"], store, lang)
        others = _other_names(store, it.city)
        raw = _ask(facts, lang, fetch)
        if raw and not right_language(raw, lang):  # wrong language: ask once more, then the template
            resp["reply_retry"] = "language"
            raw = _ask(facts, lang, fetch, again=True)
        text = check(raw, facts, names, others, lang)
    except Exception as e:  # API down, timeout, bad answer → the template reply stays
        resp["reply_check"] = f"error: {type(e).__name__}"
        return resp
    if text:
        resp.update(reply_ai=text, reply_source="claude", reply_lang=lang)
    else:
        resp["reply_check"] = "rejected"
    return resp
