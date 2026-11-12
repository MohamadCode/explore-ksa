/*
 * Offline engine — a line-by-line JavaScript port of agent/intent.py, agent/planner.py,
 * agent/respond.py and agent/core.py, used ONLY when the page runs without the Flask
 * server (the shareable static preview). The Python code is the source of truth:
 * after changing it, update this file and run `python tests/parity.py`.
 * The rule-based parser is ported; the Claude (LLM) parser runs server-side only.
 */
(function (root) {
  "use strict";
  const D = () => root.EJ_DATA;

  // ------------------------------------------------------------ helpers
  const pyRound = (x) => { const f = Math.floor(x); const diff = x - f; if (Math.abs(diff - 0.5) < 1e-9) return f % 2 === 0 ? f : f + 1; return Math.round(x); };
  const round1 = (x) => Math.round(x * 10) / 10;
  const rad = (d) => d * Math.PI / 180;
  function haversineKm(a, b) {
    const [lat1, lng1, lat2, lng2] = [rad(a[0]), rad(a[1]), rad(b[0]), rad(b[1])];
    const h = Math.sin((lat2 - lat1) / 2) ** 2 + Math.cos(lat1) * Math.cos(lat2) * Math.sin((lng2 - lng1) / 2) ** 2;
    return 6371 * 2 * Math.asin(Math.sqrt(h));
  }
  const argmax = (arr, f) => { let best = null, bs = -Infinity; for (const x of arr) { const s = f(x); if (best === null || s > bs) { best = x; bs = s; } } return best; };
  const argmin = (arr, f) => { let best = null, bs = Infinity; for (const x of arr) { const s = f(x); if (best === null || s < bs) { best = x; bs = s; } } return best; };
  const clone = (x) => JSON.parse(JSON.stringify(x));

  const SLOT_AR = { morning: "الصباح", lunch: "الغداء", afternoon: "العصر", evening: "المساء", dinner: "العشاء" };
  const SLOT_TIME = { morning: "09:30", lunch: "13:00", afternoon: "16:30", evening: "18:30", dinner: "20:30" };
  const DEFAULT_CITY = "jeddah";

  // ------------------------------------------------------------ pricing (collect/pricing.py)
  const MEAL_COST_BY_LEVEL = { 1: 35, 2: 75, 3: 150, 4: 260 };
  const CAFE_COST = 30;
  const HOTEL_RATE_BY_TIER = { luxury: 1500, upscale: 800, midscale: 450, economy: 260 };
  const TIER_AR = { luxury: "فاخر", upscale: "راقٍ", midscale: "متوسط", economy: "اقتصادي" };
  const rideCost = (km) => pyRound(Math.max(15.0, 9.0 + 2.1 * km));
  const rideMinutes = (km) => pyRound(6 + km / (km < 10 ? 30 : 50) * 60);

  // ------------------------------------------------------------ store (agent/data.py)
  let S = null;
  function store() {
    if (S) return S;
    const d = D();
    const cities = {}; d.cities.forEach((c) => { cities[c.slug] = c; });
    const areas = {}; d.areas.forEach((a) => { areas[a.id] = a; });
    const fix = (x, extra) => Object.assign({ area_id: null, rating: null, name_ar: null }, x, extra);
    const attractions = d.attractions.map((a) => fix(a, { kind: "attraction", entry_fee: a.entry_fee === undefined ? null : a.entry_fee, fee_is_estimate: a.fee_is_estimate || 0, family: a.family || 0, indoor: a.indoor || 0, tags: a.tags || [], slots: a.slots || [] }));
    const hotels = d.hotels.map((h) => fix(h, { kind: "hotel" }));
    const restaurants = d.restaurants.map((r) => fix(r, { tags: r.tags || [] }));
    const byId = {}; [...attractions, ...hotels, ...restaurants].forEach((x) => { byId[x.id] = x; });
    const views = {};
    S = {
      cities, areas, attractions, hotels, restaurants, byId,
      forCity(slug) {
        if (!cities[slug]) slug = DEFAULT_CITY;
        if (views[slug]) return views[slug];
        const c = cities[slug];
        const va = {}; Object.values(areas).forEach((a) => { if (a.city === slug) va[a.id] = a; });
        views[slug] = {
          slug, city: c, center: c.center, default_interests: c.default_interests.slice(),
          areas: va, byId,
          attractions: attractions.filter((x) => x.city === slug),
          hotels: hotels.filter((x) => x.city === slug),
          restaurants: restaurants.filter((x) => x.city === slug),
          areaName: (id) => (va[id] ? va[id].name_ar : c.name_ar),
          displayName: (x) => x.name_ar || x.name,
        };
        return views[slug];
      },
    };
    return S;
  }
  const CITIES = () => store().cities;
  const CITY_SLUGS = () => D().cities.map((c) => c.slug);

  // ------------------------------------------------------------ intent (agent/intent.py)
  const AR_DIGITS = "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", EN_DIGITS = "01234567890123456789";
  function normalize(text) {
    let t = ""; for (const ch of text) { const i = AR_DIGITS.indexOf(ch); t += i >= 0 ? EN_DIGITS[i] : ch; }
    t = t.replace(/[ً-ْـ]/g, "").replace(/[إأآٱ]/g, "ا");
    t = t.replace(/ة/g, "ه").replace(/ى/g, "ي").replace(/ؤ/g, "و").replace(/ئ/g, "ي");
    t = t.replace(/،/g, ",").replace(/٬/g, "").replace(/٫/g, ".");
    return ` ${t.toLowerCase()} `;
  }
  const _n = (w) => normalize(w).trim();
  const W = "[\\p{L}\\p{N}\\p{M}_]";
  const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const PREFIX = "(?:وبال|وال|بال|فال|لل|ال|و|ب|ل|ف)?";
  function match(t, word) {
    const w = _n(word);
    if (/[a-z]/.test(w)) return new RegExp(`(?<![a-z])${esc(w)}(?![a-z])`, "u").test(t);
    if ([...w].length <= 3) return new RegExp(`(?<!${W})${PREFIX}${esc(w)}(?!${W})`, "u").test(t);
    return t.includes(w);
  }
  const any = (t, words) => words.some((w) => match(t, w));

  // cities
  const OTHER_CITIES = { "العلا": "العلا", "تبوك": "تبوك", "ينبع": "ينبع", "حايل": "حائل", "حائل": "حائل", "جازان": "جازان", "جيزان": "جازان", "نجران": "نجران", "الباحه": "الباحة", "الاحساء": "الأحساء", "القصيم": "القصيم", "بريده": "بريدة", "دبي": "دبي", "القاهره": "القاهرة", "dubai": "دبي", "alula": "العلا", "tabuk": "تبوك", "yanbu": "ينبع", "cairo": "القاهرة" };
  const NOT_DEST_BEFORE = new Set(["من", "باب", "طريق", "from"]);
  function cityPattern(word) {
    const w = _n(word);
    if (/[a-z]/.test(w)) return `(?<![a-z])${esc(w)}(?![a-z])`;
    if (w.startsWith("ال")) return `(?<!${W})(?:و|ف)?(?:وبال|بال|لل|ال)${esc(w.slice(2))}(?!${W})`;
    return `(?<!${W})(?:وب|ول|و|ب|ل|ف)?${esc(w)}(?!${W})`;
  }
  function mentions(t, words) {
    const out = [];
    for (const w of words) {
      for (const m of t.matchAll(new RegExp(cityPattern(w), "gu"))) {
        const before = t.slice(0, m.index).split(/\s+/).filter(Boolean);
        if (before.length && NOT_DEST_BEFORE.has(before[before.length - 1])) continue;
        out.push(m.index);
      }
    }
    return out;
  }
  const minPair = (pairs) => pairs.slice().sort((a, b) => (a[0] - b[0]) || (a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0))[0];
  function detectCity(t) {
    for (const key of ["words", "hint_words"]) {
      const found = [];
      for (const slug of CITY_SLUGS()) for (const pos of mentions(t, CITIES()[slug][key] || [])) found.push([pos, slug]);
      if (found.length) return [minPair(found)[1], null];
    }
    const other = [];
    for (const [w, name] of Object.entries(OTHER_CITIES)) for (const pos of mentions(t, [w])) other.push([pos, name]);
    return [null, other.length ? minPair(other)[1] : null];
  }
  const cityAreas = (slug) => D().areas.filter((a) => a.city === slug).map((a) => [a.id, a.words || []]);

  const WORD_NUMBERS = { "الفين": 2000, "الفان": 2000, "ثلاث الاف": 3000, "ثلاثه الاف": 3000, "اربع الاف": 4000, "اربعه الاف": 4000, "خمس الاف": 5000, "خمسه الاف": 5000, "عشر الاف": 10000, "عشره الاف": 10000, "الف": 1000, "خمسميه": 500, "خمسمئه": 500, "خمسمايه": 500, "اربعميه": 400, "اربعمئه": 400, "ثلاثميه": 300, "ثلاثمئه": 300, "ميتين": 200, "مئتين": 200, "ميتين ريال": 200, "ميه": 100, "مئه": 100, "سبعميه": 700, "سبعمئه": 700, "ستميه": 600, "ستمئه": 600, "ثمانميه": 800, "تسعميه": 900 };
  const DAY_WORDS = { "يومين": 2, "ثلاث ايام": 3, "ثلاثه ايام": 3, "اربع ايام": 4, "اربعه ايام": 4, "خمس ايام": 5, "خمسه ايام": 5, "اسبوع": 7, "ويكند": 2, "نهايه الاسبوع": 2, "two days": 2, "three days": 3, "weekend": 2, "a week": 7 };
  const NIGHT_WORDS = { "ليلتين": 2, "ليله وحده": 1, "ليله": 1, "ثلاث ليالي": 3, "ثلاث ليال": 3, "اربع ليالي": 4 };
  const INTEREST_WORDS = {
    heritage: ["تاريخ", "تراث", "البلد", "قديم", "اثار", "حجازي", "history", "historic", "heritage", "old town"],
    sea: ["بحر", "البحر", "كورنيش", "بحري", "غروب", "sea", "corniche", "sunset", "waterfront"],
    beach: ["شاطي", "سباحه", "بحر ونسبح", "غوص", "beach", "swim", "snorkel"],
    art: ["فن", "فنون", "معرض", "معارض", "متحف", "متاحف", "art", "museum", "gallery"],
    shopping: ["تسوق", "مول", "مولات", "شوبينق", "shopping", "mall"],
    family: ["عايله", "عائله", "عائلي", "عايلي", "اطفال", "الاطفال", "العيال", "عيالي", "بزران", "اهلي", "family", "kids"],
    relax: ["هادي", "هدوء", "رايق", "استرخاء", "روقان", "calm", "quiet", "relax"],
    night: ["سهره", "بالليل", "مسائي", "night", "evening"],
    seafood: ["سمك", "اسماك", "مأكولات بحريه", "ماكولات بحريه", "سي فود", "seafood", "fish"],
    local_food: ["اكل شعبي", "شعبي", "اكل محلي", "حجازي", "سعودي", "مطبق", "فول", "نجدي", "local food"],
    coffee: ["قهوه", "كوفي", "كافيه", "مقهي", "coffee", "cafe"],
    religious: ["ديني", "دينيه", "روحاني", "روحانيه", "مساجد", "مزارات", "عمره", "السيره النبويه", "religious", "mosques", "umrah", "ziyarah"],
    nature: ["طبيعه", "الطبيعه", "جبال", "الجبال", "ضباب", "الضباب", "مطلات", "اطلاله", "خضره", "الورد", "مزارع", "nature", "mountain", "mountains", "hiking", "fog", "views"],
  };
  const byLenDesc = (obj) => Object.entries(obj).sort((a, b) => b[0].length - a[0].length);
  const num = (s) => parseFloat(s.replace(/,/g, ""));

  function parseBudget(t) {
    let m = t.match(new RegExp(`(\\d[\\d,\\.]*)\\s*(k|الف|الاف)(?!${W})`, "u"));
    if (m) return num(m[1]) * 1000;
    for (const pat of [/(\d[\d,]*(?:\.\d+)?)\s*(?:ريال|ر\.?س|sar|riyal|rs)/u, /(?:ميزانيه|ميزانيتي|ميزانيتنا|budget|بحدود|حدود|تقريبا)\D{0,12}(\d[\d,]*(?:\.\d+)?)/u]) {
      m = t.match(pat); if (m) return num(m[1]);
    }
    for (const [w, v] of byLenDesc(WORD_NUMBERS)) {
      if (new RegExp(`(?<!${W})${esc(_n(w))}(?!${W})`, "u").test(t) && any(t, ["ريال", "ميزانيه", "ميزانيتي", "budget", "بحدود"])) return v;
    }
    return null;
  }
  function parseDays(t) {
    const m = t.match(/(\d+)\s*-?\s*(?:ايام|يوم|days?)/u);
    if (m && +m[1] > 0 && +m[1] < 15) return +m[1];
    for (const [w, v] of byLenDesc(DAY_WORDS)) if (match(t, w)) return v;
    return null;
  }
  function parseNights(t) {
    const m = t.match(/(\d+)\s*(?:ليالي|ليال|ليله|nights?)/u);
    if (m) return +m[1];
    for (const [w, v] of byLenDesc(NIGHT_WORDS)) if (match(t, w)) return v;
    return null;
  }
  const NUM_WORDS = { "اثنين": 2, "ثلاث": 3, "ثلاثه": 3, "اربع": 4, "اربعه": 4, "خمس": 5, "خمسه": 5, "ست": 6, "سته": 6,
    "سبع": 7, "سبعه": 7, "ثمان": 8, "ثمانيه": 8, two: 2, three: 3, four: 4, five: 5, six: 6 };
  const PEOPLE = "(?:اشخاص|شخص|افراد|نفر|people|persons|pax|adults)";
  function parseTravelers(t) {
    const m = t.match(new RegExp("(\\d+)\\s*" + PEOPLE, "u"));
    const w = t.match(new RegExp("(?<!\\S)(" + Object.keys(NUM_WORDS).join("|") + ")\\s+" + PEOPLE, "u"));
    const dual = /(?<!\S)(?:ل|ب)?(?:شخصين|نفرين|فردين)(?!\S)|(?<!\S)(?:two of us|2 of us)(?!\S)/u.test(t);
    const n = m ? +m[1] : w ? NUM_WORDS[w[1]] : dual ? 2 : null;
    if (n) return [n, any(t, INTEREST_WORDS.family) ? "family" : n > 2 ? "friends" : n === 2 ? "couple" : "solo"];
    if (any(t, INTEREST_WORDS.family)) return [4, "family"];
    if (any(t, ["زوجتي", "زوجي", "انا وزوجتي", "شهر عسل", "مع خطيبتي", "my wife", "my husband", "couple", "honeymoon"])) return [2, "couple"];
    if (any(t, ["ربعي", "اصحابي", "اصدقايي", "اخوياي", "الشباب", "friends"])) return [3, "friends"];
    return [1, "solo"];
  }
  const newIntent = () => ({ mode: "plan", budget_sar: null, days: 1, nights: null, travelers: 1, group: "solo", interests: [], style: "balanced", good_food: false, pace: "normal", needs_hotel: false, hotel_tier: null, areas: [], other_city: null, month: null, parser: "rules (offline)", understood_ar: [], city: DEFAULT_CITY });

  function ruleParse(text, defaultCity) {
    const t = normalize(text);
    const it = newIntent();
    it.city = CITIES()[defaultCity] ? defaultCity : DEFAULT_CITY;
    const [city, other] = detectCity(t);
    if (city) it.city = city;
    else if (other) { it.mode = "out_of_scope"; it.other_city = other; it.understood_ar = describe(it); return it; }
    it.budget_sar = parseBudget(t);
    let days = parseDays(t); const nights = parseNights(t);
    if (nights && !days) days = nights + 1;
    it.days = Math.max(1, Math.min(days || 1, 7));
    it.nights = nights;
    [it.travelers, it.group] = parseTravelers(t);
    it.interests = Object.keys(INTEREST_WORDS).filter((k) => any(t, INTEREST_WORDS[k]));
    if (it.group === "family" && !it.interests.includes("family")) it.interests.push("family");
    it.areas = cityAreas(it.city).filter(([, words]) => any(t, words)).map(([a]) => a);
    if (it.areas.includes("balad") && !it.interests.includes("heritage")) it.interests.push("heritage");
    if (any(t, ["رخيص", "اقتصادي", "ارخص", "توفير", "على قد", "محدوده", "cheap", "budget-friendly", "low budget"])) it.style = "economy";
    else if (any(t, ["فخم", "فاخر", "لكجري", "لاكشري", "راقي", "vip", "luxury", "fancy"])) it.style = "premium";
    it.good_food = any(t, ["مطعم كويس", "مطعم حلو", "مطعم ممتاز", "مطعم زين", "مطعم مميز", "اكل حلو", "افضل مطعم", "good restaurant", "nice restaurant", "great food"]);
    if (any(t, ["هادي", "هدوء", "رايق", "بدون زحمه", "relaxed", "slow"])) it.pace = "relaxed";
    it.needs_hotel = it.days > 1 || !!nights || any(t, ["فندق", "سكن", "اقامه", "انام", "hotel", "stay"]);
    if (any(t, ["فندق فخم", "فندق فاخر", "luxury hotel", "5 نجوم", "خمس نجوم"])) it.hotel_tier = "luxury";
    else if (any(t, ["فندق رخيص", "فندق اقتصادي", "cheap hotel", "budget hotel"])) it.hotel_tier = "economy";
    const asking = any(t, [" وش ", " ايش ", " شنو ", "ما هي", "ماهي", "اقترح", "انصحني", "وين ", "what are", "suggest", "recommend", "اماكن", "مطاعم"]);
    const planning = it.budget_sar || days || nights || any(t, ["خطه", "جدول", "برنامج", "رحله", "يوم", "اطلع", "plan", "itinerary", "trip", "عمره"]);
    if (asking && !planning) it.mode = "recommend";
    const signal = planning || asking || it.interests.length || it.areas.length || it.group !== "solo" || it.style !== "balanced" || it.good_food || it.needs_hotel || city;
    if (!signal) it.mode = "smalltalk";
    it.understood_ar = describe(it);
    return it;
  }

  function describe(it) {
    const out = [];
    if (it.mode === "out_of_scope") return [`مدينة أخرى: ${it.other_city}`];
    out.push((CITIES()[it.city] || CITIES()[DEFAULT_CITY]).name_ar);
    if (it.budget_sar) out.push(`الميزانية ${Math.trunc(it.budget_sar).toLocaleString("en-US")} ريال`);
    if (it.mode === "plan") out.push({ 1: "يوم واحد", 2: "يومان" }[it.days] || `${it.days} أيام`);
    out.push({ solo: "شخص واحد", couple: "شخصان", family: `عائلة (${it.travelers})`, friends: `أصدقاء (${it.travelers})` }[it.group]);
    const names = { heritage: "تاريخ وتراث", sea: "البحر", beach: "شواطئ", art: "فنون", shopping: "تسوق", family: "مناسب للعائلة", relax: "هدوء", night: "سهرة", seafood: "مأكولات بحرية", local_food: "أكل محلي", coffee: "قهوة", religious: "زيارة دينية", nature: "طبيعة وجبال" };
    it.interests.forEach((i) => { if (names[i] && !(i === "family" && it.group === "family")) out.push(names[i]); });
    if (it.good_food) out.push("مطعم مميز");
    out.push({ economy: "أسلوب اقتصادي", balanced: "أسلوب متوازن", premium: "أسلوب فاخر" }[it.style]);
    if (it.needs_hotel) out.push("يشمل الفندق");
    return out;
  }

  // ------------------------------------------------------------ planner (agent/planner.py)
  const TIERS = ["economy", "midscale", "upscale", "luxury"];
  const STYLE_HOTEL = { economy: "economy", balanced: "midscale", premium: "luxury" };
  const STYLE_MAX_TIER = { economy: "midscale", balanced: "upscale", premium: "luxury" };
  const STYLE_FOOD = { economy: [1, 2], balanced: [2, 3], premium: [3, 4] };
  const WALK_KM = 1.2;
  const INTEREST_TAG_WEIGHTS = { heritage: { heritage: 3, culture: 1.5, museum: 1 }, sea: { sea: 3, night: 0.5 }, beach: { beach: 3.5, sea: 1 }, art: { art: 3, museum: 1.5, culture: 1 }, shopping: { shopping: 3 }, family: { family: 1.5, indoor: 0.5 }, relax: { relax: 2, sea: 1 }, night: { night: 2 }, religious: { religious: 3, heritage: 1 }, nature: { nature: 3, relax: 1 } };
  const ORDER = ["morning", "lunch", "afternoon", "evening", "dinner"];
  /* Lunch moves after the second stop when eating between the two would mean driving out of an area and
     back into it (Rijal Almaa, Al Shafa), if that saves at least this much straight-line distance. */
  const ORDER_LATE = ["morning", "afternoon", "lunch", "evening", "dinner"];
  const LATE_LUNCH_SAVES_KM = 10.0;
  const LATE_TIME = { afternoon: "11:30", lunch: "14:00" };
  const LATE_SLOT_AR = { afternoon: "قبل الظهر" };
  const NOT_A_MEAL = ["ايسكريم", "آيس", "ice cream", "juice", "عصير", "icepresso", "آيسبريسو", "donut"];
  const ll = (x) => [x.lat, x.lng];
  function tierOrder(tier) {
    const i = TIERS.indexOf(tier);
    return TIERS.slice().sort((a, b) => {
      const ka = [Math.abs(TIERS.indexOf(a) - i), TIERS.indexOf(a) > i ? 1 : 0], kb = [Math.abs(TIERS.indexOf(b) - i), TIERS.indexOf(b) > i ? 1 : 0];
      return (ka[0] - kb[0]) || (ka[1] - kb[1]);
    });
  }

  class Planner {
    constructor(s) { this.s = s; this.defaultInterests = s.default_interests; this.center = s.center; }
    interests(it) { return it.interests.length ? it.interests : this.defaultInterests; }
    attractionScore(a, slot, it, prevLoc, usedTypes, previousId) {
      if (!a.slots.includes(slot)) return null;
      const interests = this.interests(it);
      let score = a.tags.includes("landmark") ? 0.5 : 0.0;
      for (const i of interests) for (const [tag, w] of Object.entries(INTEREST_TAG_WEIGHTS[i] || {})) if (a.tags.includes(tag)) score += w;
      if (a.tags.includes("shopping") && !interests.includes("shopping")) score -= 2.5;
      if (interests.includes("relax") && a.tags.includes("shopping")) score -= 1.5;
      if (it.group === "family" && !a.family) score -= 3;
      if (slot === "evening" && a.tags.includes("night")) score += 1;
      if (slot === "afternoon" && a.indoor) score += 0.4;
      if (it.areas.includes(a.area_id)) score += 2;
      if (a.rating) score += (a.rating - 4.0) * 2;
      if (usedTypes.has(a.type_ar)) score -= 2.5;
      if (prevLoc) score -= (slot === "evening" ? 0.12 : 0.35) * haversineKm(prevLoc, ll(a));
      if (previousId && a.id === previousId) score += 1.5;
      return score;
    }
    restaurantScore(r, meal, it, anchor, target, previousId) {
      const interests = this.interests(it);
      let score = 0.0;
      if (interests.includes("seafood") && r.tags.includes("seafood")) score += 2.5;
      else if (interests.includes("sea") && r.tags.includes("seafood")) score += 1.0;
      if ((interests.includes("local_food") || interests.includes("heritage") || interests.includes("religious")) && r.tags.includes("local")) score += 1.5;
      if (meal === "dinner" && r.tags.includes("sea_view") && (interests.includes("sea") || interests.includes("relax"))) score += 1.5;
      score -= 1.2 * Math.abs(r.price_level - target);
      score -= 0.6 * haversineKm(anchor, ll(r));
      if (r.rating) score += (r.rating - 4.0) * 2;
      if (previousId && r.id === previousId) score += 1.5;
      return score;
    }
    pickAttractions(it, previous, exclude, compact) {
      const slots = it.pace === "relaxed" ? ["morning", "evening"] : ["morning", "afternoon", "evening"];
      const used = new Set(exclude), days = [], areaDays = {};
      for (let d = 1; d <= it.days; d++) {
        const day = {}; let prevLoc = null; const usedTypes = new Set();
        for (const slot of slots) {
          const prevId = previous[`d${d}-${slot}`];
          let best = null, bestScore = -1e9;
          for (const a of this.s.attractions) {
            if (used.has(a.id)) continue;
            const first = Object.values(day)[0];
            if (compact && first && haversineKm(ll(first), ll(a)) > 1.5) continue;
            let sc = this.attractionScore(a, slot, it, prevLoc, usedTypes, prevId);
            if (sc !== null && slot === slots[0]) sc -= 2.0 * (areaDays[a.area_id] || 0);
            if (sc !== null && sc > bestScore) { best = a; bestScore = sc; }
          }
          if (best) { used.add(best.id); usedTypes.add(best.type_ar); day[slot] = best; prevLoc = ll(best); }
        }
        new Set(Object.values(day).map((a) => a.area_id)).forEach((area) => { areaDays[area] = (areaDays[area] || 0) + 1; });
        days.push(day);
      }
      return days;
    }
    rooms(it) { return it.group === "family" ? Math.ceil(it.travelers / 4) : Math.ceil(it.travelers / 2); }
    nights(it) { return !it.needs_hotel ? 0 : (it.nights || Math.max(1, it.days - 1)); }
    pickHotel(tier, attrDays, previousId) {
      const pts = attrDays.flatMap((day) => Object.values(day).map(ll));
      const center = pts.length ? [pts.reduce((s, p) => s + p[0], 0) / pts.length, pts.reduce((s, p) => s + p[1], 0) / pts.length] : this.center;
      for (const t of tierOrder(tier)) {
        const pool = this.s.hotels.filter((h) => h.tier === t);
        if (pool.length) return argmin(pool, (h) => haversineKm(center, ll(h)) - (h.id === previousId ? 5 : 0));
      }
      return null;
    }
    pickMeal(meal, it, anchor, level, used, previousId) {
      const everything = this.s.restaurants.filter((r) => r.kind === "restaurant");
      let pool = everything.filter((r) => !used.has(r.id));
      if (!pool.length) pool = everything;
      return argmax(pool, (r) => this.restaurantScore(r, meal, it, anchor, level, previousId));
    }
    build(it, locks, previous) {
      locks = Object.assign({}, locks || {}); previous = previous || {};
      if (it.hotel_tier && !locks.hotel_tier) locks.hotel_tier = it.hotel_tier;
      const exclude = new Set();
      let plan = this.buildOnce(it, locks, previous, exclude, false);
      this.repairSoft(plan, it);
      while (it.budget_sar && plan.total > it.budget_sar) {
        const paid = [];
        plan.days.forEach((day) => Object.entries(day).forEach(([k, e]) => { if (!k.startsWith("_") && e.kind === "attraction" && (e.ref.entry_fee || 0) > 0) paid.push(e.ref); }));
        if (!paid.length) break;
        exclude.add(argmax(paid, (a) => a.entry_fee).id);
        plan = this.buildOnce(it, locks, previous, exclude, false);
        this.repairSoft(plan, it);
      }
      if (it.budget_sar && plan.total > it.budget_sar) plan = this.lastResort(plan, it, locks, previous, exclude);
      plan.feasible = !it.budget_sar || plan.total <= it.budget_sar;
      this.upgrade(plan, it);
      return this.render(plan, it, previous);
    }
    lastResort(reasonable, it, locks, previous, exclude) {
      const candidates = [this.clonePlan(reasonable)];
      const c = this.buildOnce(it, locks, previous, exclude, true);
      this.repairSoft(c, it);
      candidates.push(c);
      for (const cand of candidates) {
        for (const cut of ["cutDinnerToCafe", "cutDinner", "cutAfternoon"]) {
          while (cand.total > it.budget_sar && this[cut](cand)) this.price(cand, it);
          if (cand.total <= it.budget_sar) return cand;
        }
      }
      return reasonable;
    }
    clonePlan(plan) {  // deep copy that keeps references to the shared store objects
      const days = plan.days.map((day) => { const o = {}; for (const [k, e] of Object.entries(day)) o[k] = e && e.ref ? Object.assign({}, e, { anchor: e.anchor ? [...e.anchor] : e.anchor }) : (e ? clone(e) : e); return o; });
      return Object.assign({}, plan, { days, totals: Object.assign({}, plan.totals), cuts: Object.assign({}, plan.cuts) });
    }
    buildOnce(it, locks, previous, exclude, compact) {
      const attrDays = this.pickAttractions(it, previous, exclude, compact);
      const nights = this.nights(it), rooms = this.rooms(it);
      let tier = locks.hotel_tier || it.hotel_tier || STYLE_HOTEL[it.style];
      if (nights && it.budget_sar && !locks.hotel_tier && !it.hotel_tier) {
        while (TIERS.indexOf(tier) > 0 && HOTEL_RATE_BY_TIER[tier] * nights * rooms > 0.5 * it.budget_sar) tier = TIERS[TIERS.indexOf(tier) - 1];
      }
      const hotel = nights ? this.pickHotel(tier, attrDays, previous.hotel) : null;
      let [target, maxLevel] = STYLE_FOOD[it.style];
      if (it.good_food) target = Math.max(target, 2);
      if (locks.food_level) { target = maxLevel = locks.food_level; }
      const mealsCount = it.days * 2;
      if (it.budget_sar) {
        const hotelCost = hotel ? hotel.price_per_night * nights * rooms : 0;
        let fees = 0; attrDays.forEach((d) => Object.values(d).forEach((a) => { fees += (a.entry_fee || 0) * it.travelers; }));
        const reserve = it.days * 5 * 22 * Math.ceil(it.travelers / 4);
        const perMeal = (it.budget_sar - hotelCost - fees - reserve) / Math.max(1, mealsCount * it.travelers);
        const ok = Object.entries(MEAL_COST_BY_LEVEL).filter(([, c]) => c <= perMeal).map(([l]) => +l);
        const affordable = Math.max(...(ok.length ? ok : [1]));
        if (!locks.food_level) target = Math.min(target, affordable);
      }
      const plan = { days: [], hotel, nights, rooms, tier, food_target: target, food_max: maxLevel, locks };
      const usedFood = new Set();
      attrDays.forEach((day0, idx) => {
        const d = idx + 1; const items = {};
        let day = day0;
        for (const slot of ["morning", "afternoon", "evening"]) if (day[slot]) items[slot] = { kind: "attraction", ref: day[slot] };
        if (!Object.keys(day).length) { const base = hotel || { lat: this.center[0], lng: this.center[1] }; day = { _anchor: { lat: base.lat, lng: base.lng } }; }
        const morning = day.morning || Object.values(day)[0] || null;
        const after = day.afternoon || day.evening || morning;
        const evening = day.evening || after;
        if (morning) {
          let anchor = [(morning.lat + after.lat) / 2, (morning.lng + after.lng) / 2];
          let r = this.pickMeal("lunch", it, anchor, target, usedFood, previous[`d${d}-lunch`]);
          let late = false;
          if (day.morning && day.afternoon) [r, anchor, late] = this.lateLunch(it, day, hotel, r, anchor, target, usedFood, previous[`d${d}-lunch`]);
          usedFood.add(r.id); items.lunch = { kind: "restaurant", ref: r, level: target, anchor, late };
        }
        if (evening) {
          const anchor = [evening.lat, evening.lng];
          const r = this.pickMeal("dinner", it, anchor, target, usedFood, previous[`d${d}-dinner`]);
          usedFood.add(r.id); items.dinner = { kind: "restaurant", ref: r, level: target, anchor };
        }
        plan.days.push(items);
      });
      plan.cuts = {};
      this.price(plan, it);
      return plan;
    }
    /* Two daytime stops with no restaurant near them: compare "stop, lunch, stop" with "stop, stop, lunch"
       and keep the shorter day (same rule as agent/planner.py). Returns [restaurant, anchor, late]. */
    lateLunch(it, day, hotel, r, anchor, level, used, previousId) {
      const m = ll(day.morning), a = ll(day.afternoon);
      const nxt = day.evening || hotel;
      const tail = nxt ? [ll(nxt)] : [];
      const anchor2 = tail.length ? [(a[0] + tail[0][0]) / 2, (a[1] + tail[0][1]) / 2] : a;
      const r2 = this.pickMeal("lunch", it, anchor2, level, used, previousId);
      const km = (pts) => pts.slice(1).reduce((sum, q, i) => sum + haversineKm(pts[i], q), 0);
      if (km([m, ll(r), a, ...tail]) - km([m, a, ll(r2), ...tail]) > LATE_LUNCH_SAVES_KM) return [r2, anchor2, true];
      return [r, anchor, false];
    }
    order(items) { return items.lunch && items.lunch.late && items.afternoon ? ORDER_LATE : ORDER; }
    price(plan, it) {
      const n = it.travelers, cars = Math.ceil(n / 4), hotel = plan.hotel;
      const hotelRate = hotel ? hotel.price_per_night : 0, hotelSrc = hotel ? (hotel.price_source || "estimate") : null;
      const totals = { hotel: hotelRate * plan.nights * plan.rooms, food: 0, activities: 0, transport: 0 };
      for (const items of plan.days) {
        let prev = hotel ? ll(hotel) : null;
        for (const s of this.order(items)) {
          const entry = items[s]; if (!entry) continue;
          const ref = entry.ref;
          if (entry.kind === "attraction") { entry.cost = (ref.entry_fee || 0) * n; totals.activities += entry.cost; }
          else { entry.cost = (entry.kind === "restaurant" ? ref.avg_cost : CAFE_COST) * n; totals.food += entry.cost; }
          entry.leg = prev ? Planner.leg(prev, ll(ref), cars) : null;
          if (entry.leg) totals.transport += entry.leg.cost;
          prev = ll(ref);
        }
        items._return = hotel && prev ? Planner.leg(prev, ll(hotel), cars) : null;
        if (items._return) totals.transport += items._return.cost;
      }
      plan.hotel_rate = hotelRate; plan.hotel_src = hotelSrc;
      plan.totals = {}; for (const k of Object.keys(totals)) plan.totals[k] = pyRound(totals[k]);
      plan.total = Object.values(plan.totals).reduce((a, b) => a + b, 0);
    }
    static leg(a, b, cars) {
      const km = haversineKm(a, b) * 1.3;
      if (km <= WALK_KM) return { mode: "walk", km: round1(km), min: Math.max(3, pyRound(km / 4.5 * 60)), cost: 0 };
      return { mode: "ride", km: round1(km), min: rideMinutes(km), cost: rideCost(km) * cars };
    }
    mealEntries(plan) {
      const out = [];
      plan.days.forEach((day, d) => ["lunch", "dinner"].forEach((s) => { if (day[s] && day[s].kind === "restaurant") out.push([d, s, day[s]]); }));
      return out;
    }
    swapMeal(plan, it, d, slot, newLevel, nearKm = 3.0) {
      const entry = plan.days[d][slot];
      const used = new Set(this.mealEntries(plan).filter(([, , e]) => e !== entry).map(([, , e]) => e.ref.id));
      const pool = this.s.restaurants.filter((r) => r.kind === "restaurant" && !used.has(r.id) && r.price_level === newLevel && haversineKm(entry.anchor, ll(r)) <= nearKm);
      if (!pool.length) return false;
      entry.ref = argmax(pool, (r) => this.restaurantScore(r, slot, it, entry.anchor, newLevel, null));
      entry.level = newLevel;
      return true;
    }
    attrDays(plan) {
      return plan.days.map((day) => { const o = {}; for (const [k, v] of Object.entries(day)) if (!k.startsWith("_") && v && v.kind === "attraction") o[k] = v.ref; return o; });
    }
    repairSoft(plan, it) {
      if (!it.budget_sar) return;
      const locks = plan.locks;
      for (let i = 0; i < 40; i++) {
        if (plan.total <= it.budget_sar) return;
        let moved = false;
        if (!locks.food_level) {
          const meals = this.mealEntries(plan).sort((a, b) => b[2].ref.avg_cost - a[2].ref.avg_cost);
          for (const [d, s, e] of meals) {
            for (let lvl = e.ref.price_level - 1; lvl > 0; lvl--) if (this.swapMeal(plan, it, d, s, lvl, 4.0)) { moved = true; break; }
            if (moved) break;
          }
        }
        if (!moved && plan.hotel && !locks.hotel_tier && TIERS.indexOf(plan.tier) > 0) {
          plan.tier = TIERS[TIERS.indexOf(plan.tier) - 1];
          plan.hotel = this.pickHotel(plan.tier, this.attrDays(plan));
          moved = true;
        }
        if (!moved) return;
        this.price(plan, it);
      }
    }
    cutDinnerToCafe(plan) {
      for (let i = plan.days.length - 1; i >= 0; i--) {
        const e = plan.days[i].dinner;
        if (e && e.kind === "restaurant") {
          let cafes = this.s.restaurants.filter((c) => c.kind === "cafe" && !NOT_A_MEAL.some((w) => (c.name || "").toLowerCase().includes(w)));
          const taken = new Set(); plan.days.forEach((day) => Object.entries(day).forEach(([k, x]) => { if (!k.startsWith("_") && x && x.kind === "cafe") taken.add(x.ref.id); }));
          const free = cafes.filter((c) => !taken.has(c.id)); if (free.length) cafes = free;
          e.ref = argmin(cafes, (c) => haversineKm(e.anchor, ll(c))); e.kind = "cafe";
          plan.cuts[`d${i + 1}-dinner`] = `عشاء خفيف في مقهى بدل المطعم (اليوم ${i + 1})`;
          return true;
        }
      }
      return false;
    }
    cutDinner(plan) {
      for (let i = plan.days.length - 1; i >= 0; i--) if (plan.days[i].dinner) { delete plan.days[i].dinner; plan.cuts[`d${i + 1}-dinner`] = `العشاء غير مشمول (اليوم ${i + 1})`; return true; }
      return false;
    }
    cutAfternoon(plan) {
      for (let i = plan.days.length - 1; i >= 0; i--) if (plan.days[i].afternoon) { delete plan.days[i].afternoon; plan.cuts[`d${i + 1}-afternoon`] = `بدون محطة العصر لتقليل المواصلات (اليوم ${i + 1})`; return true; }
      return false;
    }
    upgrade(plan, it) {
      if (!it.budget_sar || it.style === "economy" || !plan.feasible) return;
      const locks = plan.locks;
      for (let i = 0; i < 12; i++) {
        if (plan.total >= 0.85 * it.budget_sar) return;
        const snap = this.clonePlan(plan);
        let changed = false;
        const maxTier = STYLE_MAX_TIER[it.style];
        if (plan.hotel && !locks.hotel_tier && !it.hotel_tier && TIERS.indexOf(plan.tier) < TIERS.indexOf(maxTier)) {
          const nxt = TIERS[TIERS.indexOf(plan.tier) + 1];
          if (HOTEL_RATE_BY_TIER[nxt] * plan.nights * plan.rooms <= 0.55 * it.budget_sar) { plan.tier = nxt; plan.hotel = this.pickHotel(nxt, this.attrDays(plan)); changed = true; }
        }
        if (!changed && !locks.food_level) {
          const meals = this.mealEntries(plan).sort((a, b) => (a[2].ref.price_level - b[2].ref.price_level) || ((a[1] !== "dinner") - (b[1] !== "dinner")));
          for (const [d, s, e] of meals) {
            if (e.ref.price_level < plan.food_max && !e._maxed) {
              if (this.swapMeal(plan, it, d, s, e.ref.price_level + 1)) { changed = true; break; }
              e._maxed = true;
            }
          }
        }
        if (!changed) return;
        this.price(plan, it);
        if (plan.total > 0.95 * it.budget_sar) { Object.assign(plan, { days: snap.days, hotel: snap.hotel, tier: snap.tier, totals: snap.totals, total: snap.total }); return; }
      }
    }
    itemOut(entry, slot, n, late) {
      const ref = entry.ref, isAttr = entry.kind === "attraction";
      const feeUnknown = isAttr && ref.entry_fee === null;
      const estimate = (isAttr && !!ref.fee_is_estimate) || (!isAttr && (ref.price_source || "").includes("estimate"));
      const out = {
        slot, slot_ar: (late && LATE_SLOT_AR[slot]) || SLOT_AR[slot], time: (late && LATE_TIME[slot]) || SLOT_TIME[slot], kind: entry.kind, id: ref.id,
        name: this.s.displayName(ref), name_latin: ref.name, type_ar: ref.type_ar || ref.cuisine_ar,
        area_id: ref.area_id, area_ar: this.s.areaName(ref.area_id), lat: ref.lat, lng: ref.lng,
        cost: pyRound(entry.cost), per_person: n ? pyRound(entry.cost / n) : 0,
        cost_note: feeUnknown ? "السعر غير متوفر" : (estimate ? "تقديري" : ""),
        duration_min: ref.duration_min || (entry.kind === "cafe" ? 30 : 75),
        desc_ar: ref.desc_ar || `${ref.cuisine_ar || "مطعم"} في ${this.s.areaName(ref.area_id)}`,
        why_ar: ref.why_ar || null, hours: ref.hours_ar || ref.hours || null, tags: ref.tags || [], leg: entry.leg || null,
      };
      if (late && slot === "afternoon") out.before_lunch = true;  // the interface labels it "late morning"
      return out;
    }
    render(plan, it, previous) {
      const n = it.travelers, daysOut = [], flat = {};
      plan.days.forEach((items, idx) => {
        const d = idx + 1;
        const order = this.order(items);
        const out = order.filter((s) => items[s]).map((s) => this.itemOut(items[s], s, n, order === ORDER_LATE));
        out.forEach((o) => { flat[`d${d}-${o.slot}`] = o.id; });
        const dayTotal = out.reduce((sum, o) => sum + o.cost + ((o.leg || {}).cost || 0), 0);
        const ret = items._return || null;
        daysOut.push({ day: d, items: out, return_leg: ret, total: pyRound(dayTotal + ((ret || {}).cost || 0)), areas_ar: [...new Set(out.map((o) => o.area_ar))] });
      });
      const hotel = plan.hotel;
      if (hotel) flat.hotel = hotel.id;
      const feasible = plan.feasible !== undefined ? plan.feasible : true;
      const result = {
        city: this.s.slug,
        days: daysOut,
        hotel: !hotel ? null : { id: hotel.id, name: this.s.displayName(hotel), tier: hotel.tier, tier_ar: TIER_AR[hotel.tier], area_ar: this.s.areaName(hotel.area_id), lat: hotel.lat, lng: hotel.lng, nightly: pyRound(plan.hotel_rate), nights: plan.nights, rooms: plan.rooms, total: plan.totals.hotel, price_note: (plan.hotel_src || "").includes("estimate") ? "تقديري" : "" },
        breakdown: plan.totals, total: plan.total, budget: it.budget_sar,
        remaining: it.budget_sar ? pyRound(it.budget_sar - plan.total) : null,
        feasible, travelers: n, selection: flat,
        min_needed: feasible ? null : plan.total,
        gap: feasible ? null : pyRound(plan.total - it.budget_sar),
        suggested_budget: feasible ? null : Math.ceil(plan.total / 50) * 50,
        cuts: Object.values(plan.cuts || {}),
      };
      result.changes = previous && Object.keys(previous).length ? diff(previous, flat, this.s) : [];
      return result;
    }
  }

  function diff(previous, current, s) {
    const out = [];
    const keys = [...new Set([...Object.keys(previous), ...Object.keys(current)])].sort();
    const name = (i) => (i && s.byId[i] ? s.displayName(s.byId[i]) : null);
    for (const key of keys) {
      const a = previous[key], b = current[key];
      if (a === b) continue;
      let label;
      if (key === "hotel") label = "الفندق";
      else { const [d, slot] = key.split("-"); label = `${SLOT_AR[slot] || slot} · اليوم ${d.slice(1)}`; }
      out.push({ key, label_ar: label, from: name(a), to: name(b) });
    }
    return out;
  }

  // ------------------------------------------------------------ replies (agent/respond.py)
  const sar = (x) => `${pyRound(x).toLocaleString("en-US")} ريال`;
  const countAr = (n, one, two, few, many) => (n === 1 ? one : n === 2 ? two : `${n} ${n <= 10 ? few : many}`);
  const cityName = (slug) => (CITIES()[slug] || CITIES()[DEFAULT_CITY]).name_ar;
  function citiesListAr() { const names = D().cities.map((c) => c.name_ar); return names.slice(0, -1).join("، ") + " و" + names[names.length - 1]; }
  function planReply(it, plan, locks) {
    const parts = [];
    const dur = countAr(it.days, "يوم", "يومين", "أيام", "يومًا");
    const first = plan.days.length ? plan.days[0].items : [];
    if (first.length) parts.push(`رتبت لك خطة ${dur} في ${cityName(it.city)}: تبدأ في ${[...new Set(first.map((i) => i.area_ar))].join("، ثم ")}.`);
    if (plan.hotel) parts.push(`الإقامة في ${plan.hotel.name} (${plan.hotel.tier_ar}) لمدة ${countAr(plan.hotel.nights, "ليلة واحدة", "ليلتين", "ليالٍ", "ليلة")}.`);
    if (it.budget_sar) {
      if (plan.feasible) parts.push(`التكلفة التقديرية ${sar(plan.total)} من ميزانيتك ${sar(it.budget_sar)}، ويتبقى ${sar(plan.remaining)}.`);
      else if (locks.hotel_tier && plan.hotel) parts.push(`مع فندق ${plan.hotel.tier_ar} أقل تكلفة ممكنة للرحلة ${sar(plan.total)}، أي أعلى من ميزانيتك بـ ${sar(plan.gap)}. ارفع الميزانية إلى ${sar(plan.suggested_budget)} أو اختر مستوى فندق أقل.`);
      else parts.push(`ميزانية ${sar(it.budget_sar)} لا تكفي لهذه الخطة حتى بعد اختيار الأرخص؛ أقل تكلفة وصلت لها ${sar(plan.total)}. جرّب ${sar(plan.suggested_budget)} أو تقليل الأيام.`);
    } else parts.push(`التكلفة التقديرية ${sar(plan.total)}. حدد ميزانية وأضبط الخطة عليها.`);
    if (plan.cuts.length && plan.feasible) parts.push("لتبقى ضمن الميزانية: " + plan.cuts.join("، ") + ".");
    if (plan.changes.length) {
      const what = locks.hotel_tier ? "مستوى الفندق" : locks.food_level ? "مستوى المطاعم" : "الخطة";
      const n = countAr(plan.changes.length, "عنصر واحد", "عنصران", "عناصر", "عنصرًا");
      parts.push(`بعد تعديل ${what} تغيّر ${n}${plan.feasible && it.budget_sar ? " وبقيت الخطة ضمن الميزانية" : ""}.`);
    }
    if (it.travelers > 1) parts.push(`الأسعار محسوبة لـ ${it.travelers} أشخاص.`);
    return parts.join(" ");
  }
  function recommendReply(it, places) {
    if (!places.length) return "ما لقيت أماكن تطابق طلبك بالضبط. جرّب تذكر نوع التجربة: تاريخ، بحر، فنون، تسوق أو أكل.";
    const who = it.group === "family" ? "للعائلة " : "";
    return `هذه أبرز الأماكن المناسبة ${who}في ${cityName(it.city)} حسب طلبك: ${places.slice(0, 3).map((p) => p.name).join("، ")}. لكل مكان اقترحت مطعمًا قريبًا منه، وتقدر تحوّلها لخطة يوم كامل بالتكلفة.`;
  }
  const outOfScopeReply = (it) => `المنصة تغطي حاليًا: ${citiesListAr()}، ولا تشمل ${it.other_city} بعد. اختر إحدى هذه المدن وأرتب لك يومك بالأماكن والمطاعم والتكلفة.`;
  const smalltalkReply = (it) => `أهلًا! قل لي وش تحب تسوي في ${cityName(it.city)}، وكم يوم، وكم ميزانيتك تقريبًا، وأرتب لك خطة واضحة بالأماكن والمطاعم والتكلفة.`;

  // ------------------------------------------------------------ core (agent/core.py)
  function applyAdjustments(it, adj) {
    const locks = {};
    if (!adj || !Object.keys(adj).length) return [it, locks];
    if (adj.budget_sar) it.budget_sar = +adj.budget_sar;
    if (adj.days) { it.days = Math.max(1, Math.min(+adj.days, 7)); it.needs_hotel = it.needs_hotel || it.days > 1; it.nights = null; }
    if (adj.travelers) it.travelers = Math.max(1, Math.min(+adj.travelers, 12));
    if (["economy", "balanced", "premium"].includes(adj.style)) it.style = adj.style;
    if (TIERS.includes(adj.hotel_tier)) { locks.hotel_tier = adj.hotel_tier; it.needs_hotel = true; }
    if ([1, 2, 3, 4].includes(adj.food_level)) locks.food_level = adj.food_level;
    it.understood_ar = describe(it);
    return [it, locks];
  }
  function recommend(it, s, limit = 6) {
    const interests = it.interests.length ? it.interests : s.default_interests;
    const scored = s.attractions.map((a) => {
      let sc = 0; for (const i of interests) for (const [t, w] of Object.entries(INTEREST_TAG_WEIGHTS[i] || {})) if (a.tags.includes(t)) sc += w;
      if (a.tags.includes("shopping") && !interests.includes("shopping")) sc -= 2.5;
      if (it.group === "family" && !a.family) sc -= 5;
      if (it.areas.includes(a.area_id)) sc += 2;
      return [sc, a];
    });
    const top = scored.slice().sort((x, y) => y[0] - x[0]).filter(([sc]) => sc > 0).slice(0, limit).map(([, a]) => a);
    return top.map((a) => {
      let rest = s.restaurants.filter((r) => r.kind === "restaurant");
      if (it.style === "economy") { const cheap = rest.filter((r) => r.price_level <= 2); if (cheap.length) rest = cheap; }
      const near = argmin(rest, (r) => haversineKm(ll(a), ll(r)) - (r.tags.includes("local") ? 0.4 : 0));
      return { id: a.id, name: a.name_ar, type_ar: a.type_ar, area_ar: s.areaName(a.area_id), desc_ar: a.desc_ar, why_ar: a.why_ar, lat: a.lat, lng: a.lng, fee: a.entry_fee, family: !!a.family,
        nearby_restaurant: { id: near.id, name: s.displayName(near), cuisine_ar: near.cuisine_ar, km: round1(haversineKm(ll(a), ll(near))), avg_cost: near.avg_cost, lat: near.lat, lng: near.lng } };
    });
  }
  function handle(message, adjustments, previous, intent, city) {
    const t0 = Date.now(), st = store();
    const defaultCity = st.cities[city] ? city : DEFAULT_CITY;
    let it;
    if (intent) { it = Object.assign(newIntent(), clone(intent)); if (!st.cities[it.city]) it.city = defaultCity; }
    else it = ruleParse(message || "", defaultCity);
    let locks; [it, locks] = applyAdjustments(it, adjustments || {});
    const view = st.forCity(it.city);
    const resp = { intent: it, mode: it.mode, city: it.city };
    if (it.mode === "out_of_scope") resp.reply_ar = outOfScopeReply(it);
    else if (it.mode === "smalltalk") resp.reply_ar = smalltalkReply(it);
    else if (it.mode === "recommend") { resp.places = recommend(it, view); resp.reply_ar = recommendReply(it, resp.places); }
    else { resp.plan = new Planner(view).build(it, locks, previous); resp.reply_ar = planReply(it, resp.plan, locks); }
    resp.elapsed_ms = Date.now() - t0;
    return resp;
  }

  root.EJEngine = { handle, ruleParse, haversineKm, store };
})(typeof window !== "undefined" ? window : globalThis);
