/* Explore Kingdom of Saudi Arabia — interface. Talks to the Flask API (/api/agent); if no server is
   reachable (static preview), it runs the same agent in the browser via engine.js.
   One city is open at a time and the URL hash carries it with the page: #riyadh/places, #makkah/plan …
   Arabic/English: interface strings come from i18n.js; data carries its own _ar/_en fields.
   Each city has its own colour theme (styles.css, [data-city]) and landmark line drawing (skylines.js). */
(function () {
  "use strict";
  const DATA = window.EJ_DATA, I18N = window.EJI18N;
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const bidi = (s) => `<bdi>${esc(s)}</bdi>`;
  const enc = encodeURIComponent;
  const hav = (a, b) => window.EJEngine.haversineKm(a, b);
  // Visit Saudi pages exist in both languages: /en/... and /ar/...
  const localized = (u) => (/^https:\/\/www\.visitsaudi\.com\/en\//.test(u) && !EN() ? u.replace("/en/", "/ar/") : u);
  const hostOf = (u) => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch (e) { return u; } };
  const ext = (href, label, cls = "ext") => `<a class="${cls}" href="${esc(href)}" target="_blank" rel="noopener">${esc(label)}</a>`;

  const CITIES = Object.fromEntries(DATA.cities.map((c) => [c.slug, c]));
  const CITY_ORDER = DATA.cities.map((c) => c.slug);
  const AREAS = Object.fromEntries(DATA.areas.map((a) => [a.id, a]));
  const ALL = [
    ...DATA.attractions.map((x) => ({ ...x, kind: "attraction" })),
    ...DATA.restaurants.map((x) => ({ ...x })),
    ...DATA.hotels.map((x) => ({ ...x, kind: "hotel" })),
  ];
  const BY_ID = Object.fromEntries(ALL.map((x) => [x.id, x]));
  const LIST_VIEWS = { places: "attraction", food: "food", stay: "hotel" };
  const VIEWS = ["ksa", "home", "places", "food", "stay", "transport", "plan"];

  // ------------------------------------------------------------------ preferences
  const pref = {
    get(k) { try { return localStorage.getItem(k); } catch { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch { /* private mode */ } },
  };
  const savedLang = pref.get("ksa-lang");
  const state = {
    lang: savedLang === "en" ? "en" : "ar",
    city: CITIES[pref.get("ksa-city")] ? pref.get("ksa-city") : CITY_ORDER[0],
    view: "home", filter: { places: "", food: "", stay: "" }, area: "", q: "", shown: 20, selected: null, pending: null,
    tr: { from: "", to: "", mode: "transit" },
    plan: { intent: null, selection: null, prevSel: null, adj: {}, resp: null, day: 0, message: "" },
  };

  // ------------------------------------------------------------------ language helpers
  const T = () => I18N.D[state.lang];
  const EN = () => state.lang === "en";
  const pick = (obj, path) => path.split(".").reduce((o, k) => (o == null ? o : o[k]), obj);
  const sar = (v) => T().sar(v);
  const C = () => CITIES[state.city];
  const cityName = (c = C()) => (EN() ? c.name_en : c.name_ar);
  const cf = (c, key) => (EN() && c[`${key}_en`] != null ? c[`${key}_en`] : c[`${key}_ar`] ?? c[key]);
  const nm = (x) => (EN() ? x.name_en || x.name || x.name_ar : x.name_ar || x.name);
  const areaName = (id) => (AREAS[id] ? (EN() ? AREAS[id].name_en : AREAS[id].name_ar) : cityName());
  const num = (v) => Number(v).toLocaleString(EN() ? "en" : "ar-SA-u-nu-latn");
  const km = (v) => (EN() ? v.toFixed(1) : v.toLocaleString("ar-SA-u-nu-latn", { maximumFractionDigits: 1 }));
  const CUISINE_EN = { "فلبيني": "Filipino", "إندونيسي": "Indonesian", "مطعم": "Restaurant", "مأكولات بحرية": "Seafood", "محلي": "Local", "مقهى": "Café",
    "تركي": "Turkish", "برازيلي": "Brazilian", "كوري": "Korean", "ياباني": "Japanese", "مشويات": "Grills", "هندي": "Indian", "أمريكي": "American",
    "كباب": "Kebab", "عالمي": "International", "عربي": "Arabic", "صيني": "Chinese", "بيتزا": "Pizza", "برجر": "Burgers", "مصري": "Egyptian",
    "إيطالي": "Italian", "سوشي": "Sushi", "لبناني": "Lebanese", "فطور": "Breakfast", "صحي": "Healthy", "شرق أوسطي": "Middle Eastern", "دجاج": "Chicken",
    "نجدي": "Najdi", "شاورما": "Shawarma", "أرمني": "Armenian", "مندي وكبسة": "Mandi & kabsa", "خليجي": "Gulf", "تايلندي": "Thai" };
  const cuisine = (ar) => (EN() ? CUISINE_EN[ar] || ar : ar);
  const typeOf = (x) => {
    if (x.kind === "attraction") return EN() ? x.type_en || x.type_ar : x.type_ar;
    if (x.kind === "hotel") return T().hotelOf(T().tiers[x.tier]);
    return cuisine(x.cuisine_ar) || T().kindLabel[x.kind];
  };
  const descOf = (x) => (EN() ? x.desc_en : x.desc_ar) || "";
  const whyOf = (x) => (EN() ? x.why_en : x.why_ar) || "";
  const hoursOf = (x) => (EN() ? x.hours_en : x.hours_ar) || "";

  // ------------------------------------------------------------------ links out (Google Maps, Booking.com)
  /* Directions always use the place's coordinates. Every pin is now checked (OpenStreetMap, Visit Saudi,
     Google Maps; docs/data_verification.md), and a name Google cannot find ("Deep Fries, Taif") used to
     break the whole route: Google Maps opened with no route and stayed on the visitor's own city. */
  const gq = (x) => (Number.isFinite(x.lat) && Number.isFinite(x.lng) ? `${+x.lat.toFixed(6)},${+x.lng.toFixed(6)}` : `${x.name || x.name_ar}, ${CITIES[x.city].name_en}`);
  const areaQ = (a) => `${a.name_en}, ${CITIES[a.city].name_en}, Saudi Arabia`;
  const hl = () => (EN() ? "en" : "ar");
  const gSearch = (x) => `https://www.google.com/maps/search/?api=1&query=${enc(`${x.name || x.name_ar}, ${CITIES[x.city].name_en}`)}&hl=${hl()}`;
  const gDir = (dest, origin, mode = "transit") => `https://www.google.com/maps/dir/?api=1${origin ? `&origin=${enc(origin)}` : ""}&destination=${enc(dest)}&travelmode=${mode}&hl=${hl()}`;
  const gRoute = (stops, mode = "driving") => {
    const q = stops.map(gq);
    const mid = q.slice(1, -1);
    return `https://www.google.com/maps/dir/?api=1&origin=${enc(q[0])}&destination=${enc(q[q.length - 1])}${mid.length ? `&waypoints=${enc(mid.join("|"))}` : ""}&travelmode=${mode}&hl=${hl()}`;
  };
  // Booking-site links that open the exact hotel. `st` (optional) = { in, out, adults, rooms } from the price panel.
  // The ids come from Google's own "book on ..." links for each hotel (collect/hotel_links.py,
  // data/seed/hotel_links.json); the formats are the ones those links redirect to. A hotel with no id
  // on a site gets no button for that site (null), never a city-wide search.
  const bookingUrl = (h, adults = 2, rooms = 1, st = null) => {
    const q = `${st ? `checkin=${st.in}&checkout=${st.out}&` : ""}group_adults=${st ? st.adults : adults}&no_rooms=${st ? st.rooms : rooms}&lang=${EN() ? "en-gb" : "ar"}`;
    if (h.booking_id) return `https://www.booking.com/searchresults.html?dest_id=${h.booking_id}&dest_type=hotel&highlighted_hotels=${h.booking_id}&${q}`;
    if (h.booking_page) return `https://www.booking.com/hotel/sa/${h.booking_page}.html?${q}`;
    return null;
  };
  const gHotelsUrl = (h, st = null) => `https://www.google.com/travel/search?q=${enc(`${h.name || h.name_ar} ${CITIES[h.city].name_en}`)}${st ? `&checkin=${st.in}&checkout=${st.out}&adults=${st.adults}` : ""}&hl=${hl()}`;
  const expediaUrl = (h, st) => {
    if (!h.expedia_id) return null;
    // rm1=a2&rm2=a2…: adults per room, spread as evenly as Expedia allows
    const rooms = Array.from({ length: st.rooms }, (_, i) => `rm${i + 1}=a${Math.max(1, Math.floor(st.adults / st.rooms) + (i < st.adults % st.rooms ? 1 : 0))}`).join("&");
    return `https://www.expedia.com/h${h.expedia_id}.Hotel-Information?chkin=${st.in}&chkout=${st.out}&${rooms}`;
  };
  const isoDay = (d) => d.toLocaleDateString("en-CA");
  const addDays = (iso, n) => { const d = new Date(`${iso}T12:00:00`); d.setDate(d.getDate() + n); return isoDay(d); };
  const stay = { in: addDays(isoDay(new Date()), 1), out: addDays(isoDay(new Date()), 2), adults: 2, rooms: 1 };
  const nightsOf = (st) => Math.max(1, Math.round((new Date(`${st.out}T12:00:00`) - new Date(`${st.in}T12:00:00`)) / 864e5));
  const transitLayer = (c) => `https://www.google.com/maps/@${c.center[0]},${c.center[1]},12z/data=!5m1!1e2?hl=${hl()}`;

  const mapBase = () => ({ city: C(), gmapsLabel: T().gmapsBtn, hotelGlyph: T().hotelGlyph, seaLabel: cf(C(), "sea_label"), northLabel: T().north, kmLabel: T().km, mLabel: T().m });
  const mapAreas = (list) => list.map((a) => ({ ...a, name: areaName(a.id) }));

  // ------------------------------------------------------------------ data per city
  const inCity = (x) => x.city === state.city;
  const cityAreas = () => DATA.areas.filter(inCity).sort((a, b) => a.order - b.order);
  const cityAttractions = () => DATA.attractions.filter(inCity).map((x) => BY_ID[x.id]);
  const cityRestaurants = () => DATA.restaurants.filter(inCity);
  const cityHotels = () => DATA.hotels.filter(inCity).map((x) => BY_ID[x.id]);

  // ------------------------------------------------------------------ agent transport
  let serverOK = window.EJ_MODE !== "static";
  let health = null;
  async function agent(payload) {
    payload = { city: state.city, lang: EN() ? "en" : "ar", ...payload };
    if (serverOK) {
      try {
        const r = await fetch("/api/agent", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
        const j = await r.json();
        if (!r.ok) throw Object.assign(new Error(j.error || "server"), { friendly: j.error });
        return j;
      } catch (e) {
        if (e.friendly) throw e;
        serverOK = false; setModeNote();
      }
    }
    return window.EJEngine.handle(payload.message || "", payload.adjustments, payload.previous, payload.intent, payload.city);
  }
  async function setModeNote() {
    const n = $("#mode-note");
    if (!serverOK) { n.textContent = T().modeNoServer; return; }
    try {
      if (!health) health = await (await fetch("/api/health")).json();
      n.textContent = T().modeServer(health.llm === "claude", health.hotel_prices === "booking" || !!health.live_hotel_prices);
    } catch { serverOK = false; setModeNote(); }
  }

  // ------------------------------------------------------------------ language
  function applyLang() {
    const L = T(), html = document.documentElement;
    html.lang = state.lang; html.dir = EN() ? "ltr" : "rtl";
    $$("[data-i18n]").forEach((el) => { const v = pick(L, el.dataset.i18n); if (v != null) el.textContent = typeof v === "function" ? v(cityName()) : v; });
    $$("[data-i18n-ph]").forEach((el) => { el.placeholder = pick(L, el.dataset.i18nPh); });
    $$("[data-i18n-aria]").forEach((el) => { el.setAttribute("aria-label", pick(L, el.dataset.i18nAria)); });
    $("#foot").innerHTML = L.foot;
    paintCredits();
  }
  // ------------------------------------------------------------------ light / dark
  // The device setting decides until the visitor presses the button; then the choice is remembered.
  const darkQuery = window.matchMedia ? matchMedia("(prefers-color-scheme: dark)") : null;
  const themeNow = () => document.documentElement.dataset.theme || (darkQuery && darkQuery.matches ? "dark" : "light");
  function paintThemeBtn() {
    const b = $("#theme-btn"), dark = themeNow() === "dark", label = dark ? T().themeToLight : T().themeToDark;
    if (!b) return;
    document.documentElement.dataset.mode = dark ? "dark" : "light";
    b.classList.toggle("is-dark", dark);
    b.setAttribute("aria-label", label); b.title = label;
    const meta = document.querySelector('meta[name="color-scheme"]');
    if (meta) meta.content = dark ? "dark" : "light";
  }
  function setTheme(t) {
    document.documentElement.dataset.theme = t; pref.set("ksa-theme", t);
    paintThemeBtn(); EJMap.redrawAll();
  }

  function setLang(lang) {
    state.lang = lang; pref.set("ksa-lang", lang);
    applyLang(); paintThemeBtn(); renderCityChrome(); renderHome(); setModeNote();
    if (state.plan.resp) show(state.plan.resp, false, { relabel: true });
    renderView();
  }

  // ------------------------------------------------------------------ router
  function parseHash() {
    const parts = (location.hash || "#ksa").slice(1).split("/").filter(Boolean);
    let city = state.city, view = "home";
    parts.forEach((p) => { if (CITIES[p]) city = p; else if (VIEWS.includes(p)) view = p; else if (p === "explore") view = "places"; });
    return { city, view };
  }
  const hashFor = (view, city = state.city) => (view === "ksa" ? "#ksa" : `#${city}/${view}`);
  function go(view) { const h = hashFor(view); if (location.hash === h) route(); else location.hash = h; }
  function route() {
    const { city, view } = parseHash();
    const changedView = view !== state.view;
    if (city !== state.city) applyCity(city);
    if (changedView && LIST_VIEWS[view] && !state.keepSelection) { state.selected = null; state.area = ""; state.q = ""; state.shown = 20; }
    state.keepSelection = false;
    state.view = view;
    renderView();
    window.scrollTo({ top: 0 });
  }
  function renderView() {
    const v = state.view, sec = LIST_VIEWS[v] ? "explore" : v;
    document.body.dataset.view = v;
    $$(".view").forEach((s) => { s.hidden = s.dataset.view !== sec; });
    $$(".nav a, .tabbar a").forEach((a) => { if (a.dataset.view === v) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
    // A city is only marked as selected while you are inside it, never on the Kingdom page.
    $$("#cities button[data-city]").forEach((b) => b.setAttribute("aria-selected", String(v !== "ksa" && b.dataset.city === state.city)));
    document.documentElement.dataset.city = v === "ksa" ? "ksa" : state.city;
    document.title = v === "ksa" ? T().title : v === "home" ? `${cityName()} · ${T().title}` : `${cityName()} · ${T().nav[v]} · ${T().title}`;
    if (v === "ksa") renderKsa();
    if (LIST_VIEWS[v]) renderExplore();
    if (v === "transport") renderTransport();
    if (v === "plan") { renderPlanMap(); if (state.pending) { const m = state.pending; state.pending = null; $("#plan-input").value = m; runPlan(m); } }
    if (v === "home") drawHomeMap();
  }
  function goPlan(message) { state.pending = message; go("plan"); }

  /* Switch the whole interface to another city (keeps the current page). */
  function applyCity(slug, { keepPlan = false } = {}) {
    state.city = slug; pref.set("ksa-city", slug);
    state.area = ""; state.q = ""; state.selected = null; state.shown = 20; state.tr.from = ""; state.tr.to = "";
    state.filter = { places: "", food: "", stay: "" };
    if (!keepPlan) {
      Object.assign(state.plan, { intent: null, selection: null, prevSel: null, adj: {}, resp: null, day: 0, message: "" });
      $("#plan-empty").hidden = false; $("#plan-out").hidden = true; $("#controls").hidden = true;
      $("#understood").hidden = true; $("#ledger-col").hidden = true; $("#plan-input").value = "";
    }
    renderCityChrome();
    renderHome();
  }

  // ------------------------------------------------------------------ city chrome (theme, tabs, titles, links)
  /* A real photo leads the hero only where a licensed landscape one exists (Wikimedia Commons, with its credit);
     everywhere else the illustrated scene stands in. */
  /* One curated Wikimedia Commons photo per city (static/city-photos.js: file, author and licence come from Commons).
     It leads the hero, fills the page banners and the city cards; the illustrated scene underneath stands in if it fails to load. */
  const CP = window.EJ_CITY_PHOTOS || {};
  const cpImg = (slug, cls, pos) => (CP[slug] ? `<img class="${cls}" src="${esc(CP[slug].src)}" alt="" loading="lazy" decoding="async" style="object-position:${esc(pos || CP[slug].pos || "50% 50%")}" onerror="this.remove()">` : "");
  const cpCredit = (slug) => {
    const x = CP[slug]; if (!x) return "";
    return `${esc(T().photoBy(x.author))} · ${x.license_url ? `<a href="${esc(x.license_url)}" target="_blank" rel="noopener">${esc(x.license)}</a>` : esc(x.license)} · <a href="${esc(x.page)}" target="_blank" rel="noopener">Wikimedia Commons</a>`;
  };
  function paintHeroPhoto(slug) {
    const img = $("#hero-img"), cr = $("#hero-credit"), x = CP[slug];
    img.hidden = true; cr.hidden = true; img.onload = img.onerror = null;
    if (!x) { img.removeAttribute("src"); return; }
    img.style.objectPosition = x.pos || "50% 50%";
    img.onload = () => { if (state.city === slug) { img.hidden = false; cr.hidden = false; } };
    img.onerror = () => { img.hidden = true; cr.hidden = true; };
    img.src = x.src;
    cr.innerHTML = cpCredit(slug);
  }
  function paintCredits() {
    const el = $("#foot-credits"); if (!el) return;
    const list = Object.keys(CP).map((s) => `<li><a href="${esc(CP[s].page)}" target="_blank" rel="noopener">${esc(s === "ksa" ? (EN() ? "Kingdom" : "المملكة") : cityName(CITIES[s]))}</a>: ${esc(CP[s].author)}, ${esc(CP[s].license)}</li>`).join("");
    el.innerHTML = list ? `<strong>${EN() ? "City photos (Wikimedia Commons)" : "صور المدن (ويكيميديا كومنز)"}</strong><ul>${list}</ul>` : "";
  }
  // Wide screens: the city tabs live in the top bar and the section links in the row below; phones keep the
  // cities in the row below the top bar (sections are in the bottom tab bar there).
  const WIDE = window.matchMedia("(min-width: 961px)");
  function placeCities() {
    const list = $("#cities"), slot = WIDE.matches ? $("#cities-top") : $(".cities-bar");
    if (list && slot && list.parentElement !== slot) slot.appendChild(list);
  }
  placeCities();
  (WIDE.addEventListener ? WIDE.addEventListener("change", placeCities) : WIDE.addListener(placeCities));
  function renderCityChrome() {
    const c = C(), L = T();
    document.documentElement.dataset.city = c.slug;
    $("#cities").innerHTML = CITY_ORDER.map((s) => {
      const x = CITIES[s];
      return `<button type="button" role="tab" data-city="${s}" aria-selected="${state.view !== "ksa" && s === state.city}"><span class="cn">${esc(EN() ? x.name_en : x.name_ar)}</span><span class="cr">${esc(EN() ? x.name_ar : x.name_en)}</span></button>`;
    }).join("");
    $$(".nav a, .tabbar a, a.brand").forEach((a) => { a.href = hashFor(a.dataset.view); });
    $$("[data-go]").forEach((a) => { a.href = hashFor(a.dataset.go); });
    $$("[data-i18n]").forEach((el) => { const v = pick(L, el.dataset.i18n); if (typeof v === "function") el.textContent = v(cityName()); });
    const art = EJScene.hero(c.slug);
    const banner = art + cpImg(c.slug, "scene-photo");
    $("#scene").innerHTML = art; $("#ex-skyline").innerHTML = banner; $("#tr-skyline").innerHTML = banner;
    $$("#hero, .page-head").forEach((el) => { el.dataset.sky = c.slug; });
    paintHeroPhoto(c.slug);
    const hero = $("#hero"); hero.classList.remove("enter"); void hero.offsetWidth; hero.classList.add("enter");
    $("#hero-cities").innerHTML = CITY_ORDER.map((s) => {
      const x = CITIES[s];
      return `<button type="button" data-city="${s}" aria-pressed="${s === state.city}"><span class="hc-art" data-sky="${s}" aria-hidden="true">${EJScene.tile(s + "-strip", s)}${cpImg(s, "tile-photo")}</span><span class="hc-name">${esc(EN() ? x.name_en : x.name_ar)}</span></button>`;
    }).join("");
    $("#h-region").textContent = cf(c, "region") || "";
    $("#h-city").textContent = cityName();
    $("#h-headline").textContent = cf(c, "headline");
    $("#h-lede").textContent = cf(c, "lede");
    $("#home-label").textContent = L.homeAsk(cityName());
    $("#home-map").setAttribute("aria-label", cf(c, "map_cap"));
    $("#home-map-cap").textContent = cf(c, "map_cap");
    $("#areas-note").textContent = cf(c, "areas_note");
    $("#h-sec").textContent = L.secH(cityName());
    $("#plan-input").placeholder = cf(c, "plan_placeholder");
    $("#plan-empty-title").textContent = L.emptyH(cityName());
    $("#plan-empty-text").textContent = L.emptyP(cityName());
    $("#plan-how").innerHTML = L.how.map(([h, t]) => `<li><strong>${esc(h)}</strong><span>${esc(t)}</span></li>`).join("");
    const starts = EN() ? C().curated_en || C().curated : C().curated;
    $("#plan-starts-h").textContent = L.startsH;
    $("#plan-starts").innerHTML = (starts || []).map((cd) => `<button type="button" class="start" data-try="${esc(cd.msg)}"><strong>${esc(cd.title)}</strong><span>“${esc(cd.msg)}”</span></button>`).join("");
    $("#area-filter").innerHTML = `<option value="">${esc(L.allAreas)}</option>` + cityAreas().map((a) => `<option value="${a.id}">${esc(areaName(a.id))}</option>`).join("");
    const tries = triesHTML(EN() ? c.examples_en || c.examples : c.examples);
    $("#home-tries").innerHTML = tries; $("#plan-tries").innerHTML = tries;
  }

  // ------------------------------------------------------------------ home
  function triesHTML(list) { return list.map((t) => `<li><button type="button" class="linkish" data-try="${esc(t)}">${esc(t)}</button></li>`).join(""); }
  function drawHomeMap() {
    EJMap.render($("#home-map"), {
      ...mapBase(), areas: mapAreas(cityAreas()), areaSize: 16,
      points: cityAttractions().map((a) => ({ id: a.id, lat: a.lat, lng: a.lng, r: 4, cls: "pt-attr", label: nm(a) })),
      onSelect: (id) => openPlace(id), onArea: (id) => { state.area = id; state.selected = null; state.keepSelection = true; go("places"); },
    });
  }
  // ------------------------------------------------------------------ country home
  function renderKsa() {
    const L = T(), K = L.ksa;
    $("#ksa-scene").innerHTML = EJScene.hero("ksa") + cpImg("ksa", "scene-photo");
    $("#ksa-h").textContent = K.h; $("#ksa-lede").textContent = K.lede;
    $("#ksa-label").textContent = K.label; $("#ksa-input").placeholder = K.ph;
    $("#ksa-tries").innerHTML = CITY_ORDER.slice(0, 4).map((s) => {
      const ex = (EN() ? CITIES[s].examples_en || CITIES[s].examples : CITIES[s].examples) || [];
      return ex[0] ? `<li><button type="button" class="linkish" data-try="${esc(ex[0])}">${esc(ex[0])}</button></li>` : "";
    }).join("");
    $("#ksa-cities-h").textContent = K.citiesH;
    $("#ksa-cities").innerHTML = CITY_ORDER.map((s) => {
      const x = CITIES[s];
      return `<li class="pano-city" data-theme-city="${s}"><a href="${hashFor("home", s)}">
        <span class="pano-art" data-sky="${s}" aria-hidden="true">${EJScene.tile(s, s)}${cpImg(s, "tile-photo")}</span>
        <span class="pano-name">${esc(EN() ? x.name_en : x.name_ar)}</span><span class="pano-en">${esc(EN() ? x.name_ar : x.name_en)}</span>
        <span class="pano-line">${esc(cf(x, "headline"))}</span>
        <span class="pano-meta">${L.cnt.attraction(x.counts.attractions)} · ${L.cnt.food(x.counts.restaurants)} · ${L.cnt.hotel(x.counts.hotels)}</span></a></li>`;
    }).join("");
    $("#ksa-how-h").textContent = K.howH;
    $("#ksa-how").innerHTML = L.how.map(([h, t]) => `<li><strong>${esc(h)}</strong><span>${esc(t)}</span></li>`).join("");
    // Only list a source once its data is really on the site.
    const src = [K.src.osm, K.src.commons];
    if (CITY_ORDER.some((s) => CITIES[s].official_stats)) src.push(K.src.mot);
    if (DATA.attractions.some((a) => a.source_url)) src.push(K.src.official);
    if (DATA.restaurants.some((r) => r.photo_src === "google")) src.push(K.src.google);
    src.push(K.src.est);
    $("#ksa-src-h").textContent = K.srcH;
    $("#ksa-src").innerHTML = src.map((t) => `<li>${esc(t)}</li>`).join("");
  }
  // Commons licences require the author, the licence and a link back with every photo.
  // Photos chosen by the team for areas that have no place photo of their own (static/img/areas/<area id>.jpg).
  const AREA_PHOTOS = Object.fromEntries(["rawdah", "mak-aziziyah", "khb-center", "tif-shafa"].map((id) => [id, `/static/img/areas/${id}.jpg`]));
  const photoCredit = (x) => x.photo_src === "google" ? `<a href="${esc(x.photo_page || "https://maps.google.com")}" target="_blank" rel="noopener">${esc(T().photoGoogle)}</a>` : `${esc(T().photoBy(x.photo_credit))} · ${x.photo_license_url ? `<a href="${esc(x.photo_license_url)}" target="_blank" rel="noopener">${esc(x.photo_license)}</a>` : esc(x.photo_license)} · <a href="${esc(x.photo_page)}" target="_blank" rel="noopener">Wikimedia Commons</a>`;
  // The city guide grid shows one photo split across all its tiles, like one picture cut into a grid:
  // each tile gets the same image, sized to cover the whole grid and shifted by the tile's own position.
  let mosaicSlug = null;
  function paintSecMosaic(slug) {
    mosaicSlug = slug;
    const box = $("#sections"), x = CP[slug];
    if (!box) return;
    const tiles = box.querySelectorAll(".sec-art, .sec-body");
    if (!x || !x.w || !x.h) { tiles.forEach((t) => { t.style.backgroundImage = ""; }); return; }
    const b = box.getBoundingClientRect();
    if (!b.width || !b.height) return;
    const k = Math.max(b.width / x.w, b.height / x.h), bw = x.w * k, bh = x.h * k;
    const [px, py] = (x.pos || "50% 50%").split(" ").map((v) => parseFloat(v) / 100);
    const ox = (b.width - bw) * px, oy = (b.height - bh) * py;
    const url = `url("${x.src.replace(/"/g, "%22")}")`, shade = "linear-gradient(rgba(12, 12, 12, .58), rgba(12, 12, 12, .58))";
    tiles.forEach((t) => {
      const r = t.getBoundingClientRect(), pos = `${(ox - (r.left - b.left)).toFixed(1)}px ${(oy - (r.top - b.top)).toFixed(1)}px`, size = `${bw.toFixed(1)}px ${bh.toFixed(1)}px`;
      const body = t.classList.contains("sec-body");
      t.style.backgroundImage = body ? `${shade}, ${url}` : url;
      t.style.backgroundSize = body ? `auto, ${size}` : size;
      t.style.backgroundPosition = body ? `0 0, ${pos}` : pos;
      t.style.backgroundRepeat = "no-repeat";
    });
  }
  if (window.ResizeObserver) new ResizeObserver(() => { if (mosaicSlug) paintSecMosaic(mosaicSlug); }).observe(document.documentElement);
  let homeToken = 0;
  function renderHome() {
    const c = C(), L = T(), areas = cityAreas(), attrs = cityAttractions(), rests = cityRestaurants(), hotels = cityHotels();

    const secs = [
      ["places", L.cnt.attraction(attrs.length)], ["food", L.cnt.food(rests.length)],
      ["stay", L.cnt.hotel(hotels.length)], ["transport", L.transportCount((c.transport || []).length)],
    ];
    $("#sections").innerHTML = secs.map(([v, n]) => `<li class="sec sec-${v}" data-sky="${c.slug}"><a href="${hashFor(v)}"><span class="sec-art" aria-hidden="true"></span><span class="sec-art sec-art2" aria-hidden="true"></span><span class="sec-ico" aria-hidden="true">${ICONS[v]}</span>
      <span class="sec-body"><span class="sec-t">${esc(L.nav[v])}</span><span class="sec-d">${esc(L.secDesc[v])}</span><span class="sec-n">${esc(n)}</span></span></a></li>`).join("");
    paintSecMosaic(c.slug);

    $("#areas-list").innerHTML = areas.map((a, i) => {
      const own = attrs.filter((x) => x.area_id === a.id);
      const areaImg = AREA_PHOTOS[a.id];  // a photo chosen for the area itself wins over a place's photo
      const pic = areaImg ? null : own.find((x) => x.photo_url);
      const food = rests.filter((x) => x.area_id === a.id).length;
      const hc = hotels.filter((x) => x.area_id === a.id).length;
      const lead = i === 0;
      const picks = own.slice(0, 3).map((x) => `<button type="button" class="linkish" data-place="${x.id}">${esc(nm(x))}</button>`).join(EN() ? ", " : "، ");
      const meta = [own.length ? L.cnt.attraction(own.length) : "", food ? L.cnt.food(food) : "", hc ? L.cnt.hotel(hc) : ""].filter(Boolean).join(" · ");
      const leadList = lead ? `<ul class="lead-list">${own.map((x) => `<li><button type="button" class="linkish" data-place="${x.id}">${esc(nm(x))}</button><span>${esc(whyOf(x) || descOf(x))}</span></li>`).join("")}</ul>` : "";
      return `<li class="area${lead ? " lead" : ""}${pic || areaImg ? " has-photo" : ""}" data-sky="${c.slug}">
        ${pic || areaImg ? "" : `<div class="area-art" aria-hidden="true">${EJScene.tile(a.id, c.slug)}</div>`}
        ${areaImg ? `<figure class="area-photo"><button type="button" data-area="${a.id}" aria-label="${esc(areaName(a.id))}"><img src="${areaImg}" alt="" loading="lazy"></button></figure>` : ""}
        ${pic ? `<figure class="area-photo"><button type="button" data-place="${pic.id}" aria-label="${esc(nm(pic))}"><img src="${esc(pic.photo_url)}" alt="" loading="lazy"></button>
          <figcaption><span>${bidi(nm(pic))}</span><small>${photoCredit(pic)}</small></figcaption></figure>` : ""}
        <div class="area-top"><h3 class="area-name"><a href="${hashFor("places")}" data-area="${a.id}">${esc(areaName(a.id))}</a></h3></div>
        <p class="area-lede">${esc(EN() ? a.lede_en || a.lede_ar : a.lede_ar)}</p>
        <p class="area-meta">${meta}</p>
        ${lead ? leadList : picks ? `<p class="area-picks">${esc(L.startWith)} ${picks}</p>` : ""}
      </li>`;
    }).join("");

    const cats = [
      { t: L.seafood, f: (r) => r.kind === "restaurant" && r.tags.includes("seafood") },
      { t: L.localFood, f: (r) => r.kind === "restaurant" && r.tags.includes("local") },
      { t: L.otherFood, f: (r) => r.kind === "restaurant" && !r.tags.includes("local") && !r.tags.includes("seafood") },
      { t: L.coffee, f: (r) => r.kind === "cafe" && !/starbucks|costa|tim|dunkin/i.test(r.name) },
    ];
    const order = areas.map((a) => a.id);
    const taken = new Set();
    const blocks = cats.map((cat) => {
      const pool = rests.filter((r) => cat.f(r) && !taken.has(r.id)); const picks = []; const seen = new Set();
      for (const id of order) { const r = pool.find((x) => x.area_id === id && !seen.has(x.name)); if (r) { picks.push(r); seen.add(r.name); } }
      for (const r of pool) { if (picks.length >= 5) break; if (!seen.has(r.name)) { picks.push(r); seen.add(r.name); } }
      picks.slice(0, 5).forEach((r) => taken.add(r.id));
      return { t: cat.t, picks: picks.slice(0, 5) };
    }).filter((b) => b.picks.length).slice(0, 3);
    $("#food").innerHTML = blocks.map((b) => `<div><h3>${esc(b.t)}</h3><ul>${b.picks.map((r) => `<li><button type="button" class="linkish nm" data-place="${r.id}">${bidi(nm(r))}</button><span class="mt">${esc(areaName(r.area_id))} · ${esc(L.perPerson(sar(r.avg_cost)))}</span></li>`).join("")}</ul></div>`).join("");
    $("#food-note").textContent = L.foodNote(rests.length);

    const E = L.ev;
    $("#events").innerHTML = DATA.events.filter(inCity).map((e) => {
      const when = `${esc(EN() ? e.season_en || e.season_ar : e.season_ar)} · ${esc(EN() ? e.venue_en || e.venue_ar : e.venue_ar)}`;
      const badge = e.dates_confirmed && e.dates_source_url ? ` <a class="ev-ok" href="${esc(e.dates_source_url)}" target="_blank" rel="noopener">${esc(E.confirmed)}</a>` : "";
      const acts = [e.tickets_url ? ext(e.tickets_url, E.tickets[e.tickets_source] || E.tickets.official, "btn btn-primary btn-sm") : "",
        e.source_url && e.source_url !== e.tickets_url ? ext(localized(e.source_url), E.info, "btn btn-quiet btn-sm") : ""].join("");
      return `<li><span class="ev-name">${esc(EN() ? e.name_en || e.name_ar : e.name_ar)}</span><span class="ev-when">${when}${badge}</span><p class="ev-desc">${esc(EN() ? e.desc_en || e.desc_ar : e.desc_ar)}</p>${acts ? `<div class="ev-acts">${acts}</div>` : ""}</li>`;
    }).join("");
    const wb = CITIES[state.city].webook_url;
    $("#events-more").innerHTML = wb ? ext(wb, E.webook, "ext") : "";

    $("#city-cards").innerHTML = CITY_ORDER.map((s) => {
      const x = CITIES[s];
      return `<li class="city-card${s === state.city ? " current" : ""}" data-theme-city="${s}"><button type="button" data-city="${s}">
        <span class="cc-art" data-sky="${s}" aria-hidden="true">${EJScene.tile(s, s)}${cpImg(s, "tile-photo")}</span>
        <span class="cc-top"><span class="cc-name">${esc(EN() ? x.name_en : x.name_ar)}</span><span class="cc-en">${esc(EN() ? x.name_ar : x.name_en)}</span></span>
        <span class="cc-line">${esc(cf(x, "headline"))}</span>
        <span class="cc-meta">${L.cnt.attraction(x.counts.attractions)} · ${L.cnt.food(x.counts.restaurants)} · ${L.cnt.hotel(x.counts.hotels)}</span>
      </button></li>`;
    }).join("");

    const curated = EN() ? c.curated_en || c.curated : c.curated;
    $("#curated").innerHTML = curated.map((cd, i) => `<article class="day-card" id="cur-${i}"><h3>${esc(cd.title)}</h3><p class="req">“${esc(cd.msg)}”</p><ol class="mini-route"><li class="muted">…</li></ol><p class="sum"></p><button class="btn btn-quiet" type="button" data-try="${esc(cd.msg)}">${esc(L.openPlan)}</button></article>`).join("");
    const token = ++homeToken, city = state.city;
    curated.forEach(async (cd, i) => {
      try {
        const r = await agent({ message: cd.msg, city }); const p = r.plan; if (!p || token !== homeToken) return;
        const card = $(`#cur-${i}`);
        $(".mini-route", card).innerHTML = p.days[0].items.map((it) => `<li><span class="t">${it.time}</span><span>${bidi(itemName(it))}</span></li>`).join("");
        $(".sum", card).textContent = L.curatedSum(sar(p.total), p.travelers, dayAreas(p.days[0]).join(EN() ? " → " : " ← "));
      } catch { /* the card still offers the button */ }
    });
    if (state.view === "home") drawHomeMap();
  }
  const ICONS = {
    places: '<svg viewBox="0 0 24 24"><path d="M12 21s-7-6.2-7-11.5A7 7 0 0 1 19 9.5C19 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/></svg>',
    food: '<svg viewBox="0 0 24 24"><path d="M7 3v8M5 3v5a2 2 0 0 0 4 0V3M7 11v10M16 3c-2 1-3 4-3 7h3v11"/></svg>',
    stay: '<svg viewBox="0 0 24 24"><path d="M3 19V7M3 14h18v5M21 14v-2a3 3 0 0 0-3-3h-7v5M7 12.5a1.5 1.5 0 1 0 0-.01"/></svg>',
    transport: '<svg viewBox="0 0 24 24"><rect x="5" y="3" width="14" height="14" rx="3"/><path d="M5 10h14M8 21l2-4M16 21l-2-4"/><circle cx="9" cy="13.5" r=".8"/><circle cx="15" cy="13.5" r=".8"/></svg>',
  };

  // ------------------------------------------------------------------ places / food / stay
  const CATS = {
    heritage: (x) => x.tags.some((t) => ["heritage", "landmark"].includes(t)) && !x.tags.includes("religious"),
    religious: (x) => x.tags.includes("religious"),
    sea: (x) => x.tags.some((t) => ["sea", "beach"].includes(t)),
    family: (x) => !!x.family,
    museum: (x) => x.tags.some((t) => ["museum", "art", "culture"].includes(t)),
    shopping: (x) => x.tags.includes("shopping"),
    night: (x) => x.tags.includes("night"),
    nature: (x) => x.tags.includes("nature"),
  };
  function filterDefs() {
    const L = T(), v = state.view;
    if (v === "places") {
      const pool = cityAttractions();
      return [["", L.cats.all], ...Object.keys(CATS).filter((k) => pool.some(CATS[k])).map((k) => [k, L.cats[k]])];
    }
    if (v === "food") return [["", L.all], ["restaurant", L.kinds.restaurant], ["cafe", L.kinds.cafe]];
    const tiers = new Set(cityHotels().map((h) => h.tier));
    return ["", "economy", "midscale", "upscale", "luxury"].filter((k) => !k || tiers.has(k)).map((k) => [k, L.tiers[k]]);
  }
  function items() {
    const v = state.view, f = state.filter[v], q = state.q.trim().toLowerCase();
    let list;
    if (v === "places") list = cityAttractions().filter((x) => !f || CATS[f](x));
    else if (v === "food") list = cityRestaurants().filter((x) => !f || x.kind === f).sort((a, b) => (b.rating_count || 0) - (a.rating_count || 0));  // most-reviewed first (stable, so unrated keep their order)
    else list = cityHotels().filter((x) => !f || x.tier === f).sort((a, b) => a.price_per_night - b.price_per_night);
    return list.filter((x) => (!state.area || x.area_id === state.area) &&
      (!q || [x.name, x.name_ar, x.type_ar, x.type_en, x.cuisine_ar, CUISINE_EN[x.cuisine_ar], x.tier && T().tiers[x.tier]].some((s) => s && String(s).toLowerCase().includes(q))));
  }
  function costLine(x) {
    const L = T();
    if (x.kind === "attraction") return x.entry_fee == null ? L.noPrice : x.entry_fee === 0 ? L.free : `${sar(x.entry_fee)}${x.fee_is_estimate ? ` · ${L.estimate}` : ""}`;
    if (x.kind === "hotel") return L.perNight(sar(x.price_per_night));
    return L.perPerson(sar(x.avg_cost));
  }
  function rowLinks(x) {
    const L = T();
    if (x.kind === "hotel") return `<div class="r-acts">${bookingUrl(x) ? ext(bookingUrl(x), L.booking) : ""}${ext(gHotelsUrl(x), L.gHotels)}</div>`;
    return `<div class="r-acts">${ext(gSearch(x), L.gmaps)}${ext(gDir(gq(x)), L.directions)}</div>`;
  }
  function renderExplore() {
    const L = T(), v = state.view, kind = LIST_VIEWS[v];
    $("#ex-title").textContent = L.pages[v].h(cityName());
    $("#ex-note").textContent = L.pages[v].note;
    $("#filter-seg").innerHTML = filterDefs().map(([k, lab]) => `<button type="button" role="tab" data-filter="${k}" aria-selected="${state.filter[v] === k}">${esc(lab)}</button>`).join("");
    $("#area-filter").value = state.area; $("#q").value = state.q;
    $("#explore-map").setAttribute("aria-label", L.pages[v].h(cityName()));
    if (state.selected && BY_ID[state.selected]) return renderDetail(BY_ID[state.selected]);
    const list = items();
    $("#detail").hidden = true; $("#rows").hidden = false;
    const f = state.filter[v];
    const unit = kind === "attraction" ? L.cnt.place : kind === "hotel" ? L.cnt.hotel : f === "cafe" ? L.cnt.cafe : f === "restaurant" ? L.cnt.restaurant : L.cnt.food;
    $("#count").textContent = list.length ? `${unit(list.length)}${L.in(state.area ? areaName(state.area) : cityName())}` : L.noResults;
    $("#rows").innerHTML = list.slice(0, state.shown).map((x) => {
      const desc = descOf(x);
      const thumb = x.photo_url ? `<img class="r-thumb" src="${esc(x.photo_url)}" alt="" loading="lazy" data-ph="${esc(x.kind)}" data-ph-class="r-thumb">` : ph(x.kind, "r-thumb");
      return `<li class="row with-thumb"><button type="button" data-place="${x.id}">${thumb}<span class="r-body">
        <span class="r-top"><span class="r-name">${bidi(nm(x))}</span><span class="r-cost">${esc(costLine(x))}</span></span>
        <span class="r-meta">${esc(typeOf(x))} · ${esc(areaName(x.area_id))}${x.stars ? ` · ${"★".repeat(x.stars)}` : ""}${x.rating ? ` · ★ ${x.rating}` : ""}</span>
        ${desc ? `<span class="r-desc">${esc(desc)}</span>` : ""}</span></button>${rowLinks(x)}</li>`;
    }).join("");
    $("#more").hidden = list.length <= state.shown;
    const cls = kind === "attraction" ? "pt-attr" : kind === "hotel" ? "pt-hotel" : "pt";
    EJMap.render($("#explore-map"), {
      ...mapBase(), fit: list.length ? list.map((x) => [x.lat, x.lng]) : null, areas: state.area ? [] : mapAreas(cityAreas()), areaSize: 13,
      points: list.map((x) => ({ id: x.id, lat: x.lat, lng: x.lng, r: kind === "attraction" ? 6 : 4.5, cls, label: nm(x) })),
      onSelect: (id) => openPlace(id),
    });
  }
  const viewOfKind = (k) => (k === "attraction" ? "places" : k === "hotel" ? "stay" : "food");
  // A place with no photo (or whose photo stops loading) shows a tile with an icon of its kind instead.
  const CUP = '<svg viewBox="0 0 24 24"><path d="M4 9h13v4a6 6 0 0 1-6 6h-1a6 6 0 0 1-6-6V9zM17 10.5h1.5a2.5 2.5 0 0 1 0 5H16M8.5 3.5v2.5M12.5 3.5v2.5"/></svg>';
  const phIcon = (kind) => (kind === "cafe" ? CUP : ICONS[viewOfKind(kind)]);
  const ph = (kind, cls) => `<span class="ph ${cls}" aria-hidden="true">${phIcon(kind)}</span>`;
  document.addEventListener("error", (e) => {
    const img = e.target;
    if (!(img instanceof HTMLImageElement) || !img.dataset.ph) return;
    const fig = img.closest(".photo-fig");
    const tmp = document.createElement("div");
    tmp.innerHTML = ph(img.dataset.ph, img.dataset.phClass || "");
    (fig || img).replaceWith(tmp.firstChild);
  }, true);
  function openPlace(id) {
    const x = BY_ID[id]; if (!x) return;
    if (x.city !== state.city) applyCity(x.city);
    state.selected = id;
    const v = viewOfKind(x.kind);
    if (state.view !== v) { state.keepSelection = true; go(v); } else renderExplore();
    window.scrollTo({ top: 0 });
  }
  function nearbyOf(x) {
    return ALL.filter((y) => y.id !== x.id && y.city === x.city).map((y) => ({ y, km: hav([x.lat, x.lng], [y.lat, y.lng]) })).filter((o) => o.km <= 2).sort((a, b) => a.km - b.km);
  }
  // ------------------------------------------------------------------ hotel price comparison (links)
  // Every hotel gets a "compare prices" panel: dates + guests + rooms → ready search links on each site.
  // Our own figure is clearly labelled as an estimate; the city average comes from the Ministry of Tourism when present.
  function compareSites(x) {
    const L = T().cmp;
    return [
      ["google", L.google, L.googleNote, gHotelsUrl(x, stay)],
      ["booking", "Booking.com", "", bookingUrl(x, 2, 1, stay)],
      ["expedia", "Expedia", "", expediaUrl(x, stay)],
    ].filter((r) => r[3]);
  }
  function compareRows(x) {
    const L = T().cmp;
    return compareSites(x).map(([k, name, note, href]) => `<li><span class="cmp-site"><strong>${esc(name)}</strong>${note ? `<small>${esc(note)}</small>` : ""}</span>
      <a class="cmp-go" data-site="${k}" href="${esc(href)}" target="_blank" rel="noopener">${esc(k === "google" ? L.compareAll : L.check)}</a></li>`).join("");
  }
  function comparePanel(x) {
    const L = T().cmp, os = (C() || {}).official_stats;
    const opt = (n, v) => Array.from({ length: n }, (_, i) => `<option value="${i + 1}"${i + 1 === v ? " selected" : ""}>${T().num(i + 1)}</option>`).join("");
    const today = isoDay(new Date());
    const est = x.price_per_night ? `<p class="cmp-est"><span>${esc(L.ours)}</span><strong>${esc(T().perNight(sar(x.price_per_night)))}</strong><small>${esc(L.oursNote)}</small></p>` : "";
    const avg = os && os.hotel_adr_sar ? `<p class="cmp-est"><span>${esc(L.cityAvg(cityName()))}</span><strong>${esc(T().perNight(sar(os.hotel_adr_sar)))}</strong><small>${os.source_url ? `<a href="${esc(os.source_url)}" target="_blank" rel="noopener">${esc(L.mot(os.period || ""))}</a>` : esc(L.mot(os.period || ""))}</small></p>` : "";
    return `<section class="compare" aria-labelledby="cmp-h">
      <h3 class="h4" id="cmp-h">${esc(L.title)}</h3>
      <div class="cmp-fields">
        <label>${esc(L.checkin)}<input type="date" id="cmp-in" value="${stay.in}" min="${today}"></label>
        <label>${esc(L.checkout)}<input type="date" id="cmp-out" value="${stay.out}" min="${addDays(stay.in, 1)}"></label>
        <label>${esc(L.guests)}<select id="cmp-ad">${opt(8, stay.adults)}</select></label>
        <label>${esc(L.rooms)}<select id="cmp-rm">${opt(4, stay.rooms)}</select></label>
      </div>
      <p class="cmp-nights" id="cmp-nights">${esc(L.nights(nightsOf(stay)))}</p>
      ${est || avg ? `<div class="cmp-ests">${est}${avg}</div>` : ""}
      <div class="cmp-live" id="cmp-live" hidden></div>
      <ul class="cmp-list" id="cmp-list">${compareRows(x)}</ul>
      <p class="cmp-note">${esc(L.note)}</p>
    </section>`;
  }
  function wireCompare(x) {
    const fin = $("#cmp-in"), fout = $("#cmp-out"), fad = $("#cmp-ad"), frm = $("#cmp-rm");
    if (!fin) return;
    const sync = () => {
      if (fin.value) stay.in = fin.value;
      if (!fout.value || fout.value <= stay.in) fout.value = addDays(stay.in, 1);
      stay.out = fout.value; fout.min = addDays(stay.in, 1);
      stay.adults = +fad.value; stay.rooms = +frm.value;
      $("#cmp-nights").textContent = T().cmp.nights(nightsOf(stay));
      const hrefs = Object.fromEntries(compareSites(x).map(([k, , , h]) => [k, h]));
      $$("#cmp-list .cmp-go").forEach((a) => { a.href = hrefs[a.dataset.site]; });
      liveIdle(x);
    };
    [fin, fout, fad, frm].forEach((el) => el.addEventListener("change", sync));
    liveIdle(x);
  }
  // Live prices: the server asks Google Hotels (via SerpApi) for every booking site's price for these dates.
  // Shown only when the server has a key (health.live_hotel_prices); otherwise the links above stay the way to compare.
  async function liveOK() {
    if (!serverOK) return false;
    try { if (!health) health = await (await fetch("/api/health")).json(); } catch { return false; }
    return !!health.live_hotel_prices;
  }
  async function liveIdle(x) {
    const box = $("#cmp-live");
    if (!box || !(await liveOK())) return;
    const L = T().cmp.live;
    box.hidden = false;
    box.innerHTML = `<button type="button" class="btn btn-primary btn-sm" id="cmp-live-go">${esc(L.go)}</button><small>${esc(L.hint)}</small>`;
    $("#cmp-live-go").addEventListener("click", () => liveFetch(x));
  }
  async function liveFetch(x) {
    const box = $("#cmp-live"), L = T().cmp.live;
    box.innerHTML = `<p class="cmp-live-wait">${esc(L.wait)}</p>`;
    const q = new URLSearchParams({ check_in: stay.in, check_out: stay.out, adults: stay.adults, lang: EN() ? "en" : "ar" });
    let r;
    try { r = await (await fetch(`/api/hotel-prices/${encodeURIComponent(x.id)}?${q}`)).json(); } catch { r = { ok: false, reason: "upstream" }; }
    if (!$("#cmp-live")) return;                           // the user left the page meanwhile
    if (!r.ok) {
      box.innerHTML = `<p class="cmp-live-miss">${esc(L.miss[r.reason] || L.miss.upstream)}</p><button type="button" class="linkish" id="cmp-live-go">${esc(L.retry)}</button>`;
      $("#cmp-live-go").addEventListener("click", () => liveFetch(x));
      return;
    }
    setTimeout(() => { const b = $("#cmp-live-all"); if (b) b.addEventListener("click", () => { $$(".cmp-live-list li[hidden]").forEach((li) => { li.hidden = false; }); b.remove(); }); });
    const low = r.offers[0], vsEst = x.price_per_night ? low.per_night - x.price_per_night : null;
    const time = new Date(r.fetched_at).toLocaleTimeString(EN() ? "en-GB" : "ar-SA", { hour: "2-digit", minute: "2-digit" });
    box.innerHTML = `<p class="cmp-live-best"><span>${esc(L.best)}</span><strong>${esc(L.night(sar(low.per_night)))}</strong>
        <small>${esc(L.on(low.site))}${vsEst !== null ? ` · ${esc(L.vsEst(vsEst, sar(Math.abs(vsEst))))}` : ""}</small></p>
      <ul class="cmp-live-list">${r.offers.map((o, i) => `<li${i === 0 ? ' class="low"' : ""}${i >= 6 ? " hidden" : ""}>
        <span class="cmp-site">${o.logo ? `<img src="${esc(o.logo)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : ""}<strong>${esc(o.site)}</strong>
          ${o.official ? `<em>${esc(L.official)}</em>` : ""}${o.free_cancellation ? `<em>${esc(L.freeCancel)}</em>` : ""}</span>
        <span class="cmp-price"><strong>${esc(sar(o.per_night))}</strong><small>${esc(L.total(sar(o.total), r.nights))}</small></span>
        ${o.link ? `<a class="cmp-go" href="${esc(o.link)}" target="_blank" rel="noopener">${esc(L.book)}</a>` : "<span></span>"}</li>`).join("")}</ul>
      ${r.offers.length > 6 ? `<button type="button" class="linkish" id="cmp-live-all">${esc(L.all(r.offers.length))}</button>` : ""}
      <p class="cmp-note">${esc(L.foot(time, stay.rooms > 1))}${r.google_link ? ` · <a href="${esc(r.google_link)}" target="_blank" rel="noopener">Google Hotels ↗</a>` : ""}</p>`;
  }
  function renderDetail(x) {
    const L = T(), F = L.facts;
    $("#rows").hidden = true; $("#more").hidden = true; $("#count").textContent = "";
    const near = nearbyOf(x);
    const dist = (k) => (k < 1 ? `${Math.round(k * 1000 / 50) * 50} ${L.m}` : `${km(k)} ${L.km}`);
    const group = (kinds, title) => {
      const g = near.filter((o) => kinds.includes(o.y.kind)).slice(0, 4);
      return g.length ? `<div class="near"><h3>${esc(title)}</h3><ul>${g.map((o) => `<li><button type="button" class="linkish" data-place="${o.y.id}">${bidi(nm(o.y))}</button><span class="km">${dist(o.km)}</span></li>`).join("")}</ul></div>` : "";
    };
    const facts = [];
    facts.push([F.cost, esc(costLine(x) + (x.kind !== "attraction" && (x.price_source || "").includes("estimate") ? ` · ${L.estimate}` : ""))]);
    if (x.rating) facts.push([F.rating, `${esc(F.ratingV(x.rating, num(x.rating_count || 0)))}${x.maps_url ? ` · ${ext(x.maps_url, "Google Maps")}` : ""}`]);
    if (x.duration_min) facts.push([F.duration, F.durationV(x.duration_min)]);
    if (hoursOf(x)) facts.push([F.hours, esc(hoursOf(x))]);
    if (x.hours) facts.push([F.opening, `<bdi dir="ltr">${esc(x.hours)}</bdi>`]);
    if (x.kind === "attraction") facts.push([F.family, x.family ? F.familyY : F.familyN], [F.place, x.indoor ? F.indoor : F.outdoor]);
    if (x.stars) facts.push([F.stars, F.starsV(x.stars)]);
    if (x.location_note) facts.push([F.location, esc(L.approx)]);
    if (x.source_url) facts.push([F.source, ext(localized(x.source_url), x.source_name || hostOf(x.source_url))]);
    const credit = x.photo_url ? `<figcaption>${photoCredit(x)}</figcaption>` : "";
    const photo = x.photo_ref && serverOK ? `<img class="photo" alt="" src="/api/photo/${encodeURI(x.photo_ref)}">`
      : x.photo_url ? `<figure class="photo-fig"><img class="photo" alt="${esc(nm(x))}" src="${esc(x.photo_url)}" loading="lazy" data-ph="${esc(x.kind)}" data-ph-class="photo-ph">${credit}</figure>` : ph(x.kind, "photo-ph");
    const area = AREAS[x.area_id];
    const latin = EN() ? x.name_ar : x.name;
    const desc = descOf(x) || `${typeOf(x)}${L.in(areaName(x.area_id))}.`;
    const why = whyOf(x);
    const planMsg = area ? (EN() ? `A day plan in ${area.name_en}` : `خطة يوم في ${area.plan_word}`) : "";
    const d = $("#detail");
    d.hidden = false;
    d.innerHTML = `<button type="button" class="linkish back" id="back">${esc(L.back)}</button>${photo}
      <div><p class="d-meta">${esc(typeOf(x))} · ${esc(areaName(x.area_id))}</p><h2>${bidi(nm(x))}</h2>${latin && latin !== nm(x) ? `<p class="d-meta">${bidi(latin)}</p>` : ""}</div>
      <p class="d-desc">${esc(desc)}</p>
      ${why ? `<p class="d-why">${esc(why)}</p>` : ""}
      <dl class="facts">${facts.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${v}</dd>`).join("")}</dl>
      ${x.kind === "hotel" ? comparePanel(x) : ""}
      <div class="d-actions">
        ${x.kind === "hotel" ? "" : area ? `<button class="btn btn-primary" type="button" data-try="${esc(planMsg)}">${esc(L.planHere(areaName(area.id)))}</button>` : ""}
        ${ext(gSearch(x), L.gmaps, "btn btn-quiet")}${ext(gDir(gq(x)), L.directions, "btn btn-quiet")}
      </div>
      ${group(["attraction"], L.near.attraction)}${group(["restaurant"], L.near.restaurant)}${group(["cafe"], L.near.cafe)}${group(["hotel"], L.near.hotel)}`;
    const pts = near.slice(0, 20).map((o) => ({ id: o.y.id, lat: o.y.lat, lng: o.y.lng, r: 4.5, cls: { attraction: "pt-attr", hotel: "pt-hotel" }[o.y.kind] || "pt", label: nm(o.y) }));
    EJMap.render($("#explore-map"), { ...mapBase(), fit: [[x.lat, x.lng], ...near.slice(0, 8).map((o) => [o.y.lat, o.y.lng])], minSpanKm: 1.2, points: [...pts, { id: x.id, lat: x.lat, lng: x.lng, r: 8, cls: "pt-attr", label: nm(x) }], selected: x.id, onSelect: (id) => openPlace(id) });
    $("#back").addEventListener("click", () => { state.selected = null; renderExplore(); });
    if (x.kind === "hotel") wireCompare(x);
  }

  // ------------------------------------------------------------------ transport
  function placeOptions() {
    const L = T();
    const opt = (v, label) => `<option value="${esc(v)}">${esc(label)}</option>`;
    return `<optgroup label="${esc(L.trx.areas)}">${cityAreas().map((a) => opt(`a:${a.id}`, areaName(a.id))).join("")}</optgroup>
      <optgroup label="${esc(L.trx.sights)}">${cityAttractions().map((x) => opt(`p:${x.id}`, nm(x))).join("")}</optgroup>
      <optgroup label="${esc(L.trx.hotels)}">${cityHotels().slice().sort((a, b) => nm(a).localeCompare(nm(b))).map((x) => opt(`p:${x.id}`, nm(x))).join("")}</optgroup>`;
  }
  const resolve = (v) => { if (!v) return null; const [k, id] = v.split(/:(.+)/); if (k === "a") { const a = AREAS[id]; return a && { lat: a.lat, lng: a.lng, q: areaQ(a), label: areaName(id) }; } const x = BY_ID[id]; return x && { lat: x.lat, lng: x.lng, q: gq(x), label: nm(x) }; };
  function renderTransport() {
    const L = T(), c = C(), tr = state.tr;
    $("#tr-title").textContent = L.pages.transport.h(cityName());
    $("#tr-from").innerHTML = `<option value="">${esc(L.trx.myLoc)}</option>` + placeOptions();
    $("#tr-to").innerHTML = placeOptions();
    if (!tr.to) { const first = cityAttractions()[0]; tr.to = first ? `p:${first.id}` : ""; }
    $("#tr-from").value = tr.from; $("#tr-to").value = tr.to;
    $("#tr-layer").href = transitLayer(c);
    $("#tr-cards").innerHTML = (c.transport || []).map((o) => `<li class="tr-card"><h3>${esc(EN() ? o.title_en : o.title_ar)}</h3><p>${esc(EN() ? o.body_en : o.body_ar)}</p>
      ${o.links && o.links.length ? `<p class="tr-links">${o.links.map((l) => ext(l.url, EN() ? l.label_en : l.label_ar, "chip-link")).join("")}</p>` : ""}</li>`).join("");
    updateRoute();
  }
  function updateRoute() {
    const tr = state.tr, from = resolve(tr.from), to = resolve(tr.to);
    $$("#tr-mode button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.mode === tr.mode)));
    $("#tr-go").href = to ? gDir(to.q, from && from.q, tr.mode) : "#";
    const stops = [from, to].filter(Boolean).map((s, i, arr) => ({ ...s, n: i + 1, label: s.label, walk: tr.mode === "walking" && i > 0, hotel: false }));
    const route = stops.length === 2 ? stops : [];
    EJMap.render($("#tr-map"), { ...mapBase(), tour: "route", areas: mapAreas(cityAreas()), areaSize: 12, minSpanKm: 2, fit: stops.length ? stops.map((s) => [s.lat, s.lng]) : null,
      route, points: stops.length === 1 ? [{ id: "x", lat: stops[0].lat, lng: stops[0].lng, r: 8, cls: "pt-attr", label: stops[0].label }] : [] });
  }

  // ------------------------------------------------------------------ planner: English rendering of the agent's answer
  const SLOT_EN = { morning: "Morning", lunch: "Lunch", afternoon: "Afternoon", evening: "Evening", dinner: "Dinner" };
  const itemRef = (it) => BY_ID[it.id] || {};
  const itemName = (it) => (EN() ? nm(itemRef(it)) || it.name : it.name);
  const dayAreas = (d) => (EN() ? [...new Set(d.items.map((it) => areaName(it.area_id)))] : d.areas_ar);
  const enList = (xs) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);
  function cutsEn(cuts) {
    return cuts.map((c) => {
      const d = (c.match(/\d+/) || [""])[0];
      if (c.includes("مقهى")) return `a light café dinner instead of a restaurant (day ${d})`;
      if (c.includes("العشاء")) return `dinner not included (day ${d})`;
      if (c.includes("العصر")) return `no afternoon stop, to save on transport (day ${d})`;
      return c;
    });
  }
  function chipsEn(it) {
    if (it.mode === "out_of_scope") return [`Another city: ${it.other_city}`];
    const out = [CITIES[it.city] ? CITIES[it.city].name_en : cityName()];
    if (it.budget_sar) out.push(`Budget ${sar(it.budget_sar)}`);
    if (it.mode === "plan") out.push(it.days === 1 ? "1 day" : `${it.days} days`);
    out.push({ solo: "1 person", couple: "2 people", family: `Family (${it.travelers})`, friends: `Friends (${it.travelers})` }[it.group]);
    const names = { heritage: "History & heritage", sea: "The sea", beach: "Beaches", art: "Art", shopping: "Shopping", family: "Family-friendly", relax: "Calm",
      night: "Evenings out", seafood: "Seafood", local_food: "Local food", coffee: "Coffee", religious: "Religious visit", nature: "Nature & mountains" };
    (it.interests || []).forEach((i) => { if (names[i] && !(i === "family" && it.group === "family")) out.push(names[i]); });
    if (it.good_food) out.push("A good restaurant");
    out.push({ economy: "Budget style", balanced: "Balanced style", premium: "Premium style" }[it.style]);
    if (it.needs_hotel) out.push("Includes a hotel");
    return out;
  }
  function replyEn(r) {
    const it = r.intent, city = CITIES[it.city] ? CITIES[it.city].name_en : cityName();
    const all = CITY_ORDER.map((s) => CITIES[s].name_en);
    if (r.mode === "out_of_scope") return `The platform currently covers ${enList(all)}, and doesn't include ${it.other_city} yet. Pick one of these cities and I'll plan your day with places, restaurants and costs.`;
    if (r.mode === "smalltalk") return `Hello! Tell me what you'd like to do in ${city}, for how many days and roughly your budget, and I'll put together a clear plan with places, restaurants and costs.`;
    if (r.mode === "recommend") {
      const ps = r.places || [];
      if (!ps.length) return "I couldn't find places that match exactly. Try naming a kind of experience: history, the sea, art, shopping or food.";
      return `These are the best matches ${it.group === "family" ? "for families " : ""}in ${city}: ${ps.slice(0, 3).map((p) => nm(BY_ID[p.id] || p)).join(", ")}. Each comes with a restaurant nearby, and you can turn them into a full costed day.`;
    }
    const p = r.plan, parts = [], locks = state.plan.adj || {};
    const first = p.days.length ? p.days[0].items : [];
    if (first.length) parts.push(`Here is a ${it.days === 1 ? "1-day" : `${it.days}-day`} plan for ${city}, starting in ${[...new Set(first.map((x) => areaName(x.area_id)))].join(", then ")}.`);
    if (p.hotel) parts.push(`You'll stay at ${nm(BY_ID[p.hotel.id] || p.hotel)} (${T().tiers[p.hotel.tier]}) for ${p.hotel.nights === 1 ? "1 night" : `${p.hotel.nights} nights`}.`);
    if (it.budget_sar) {
      if (p.feasible) parts.push(`Estimated cost ${sar(p.total)} of your ${sar(it.budget_sar)} budget, leaving ${sar(p.remaining)}.`);
      else if (locks.hotel_tier && p.hotel) parts.push(`With a ${T().tiers[p.hotel.tier].toLowerCase()} hotel the cheapest trip is ${sar(p.total)}, ${sar(p.gap)} over your budget. Raise it to ${sar(p.suggested_budget)} or choose a lower hotel level.`);
      else parts.push(`A ${sar(it.budget_sar)} budget isn't enough for this plan even with the cheapest choices; the lowest I reached is ${sar(p.total)}. Try ${sar(p.suggested_budget)} or fewer days.`);
    } else parts.push(`Estimated cost ${sar(p.total)}. Set a budget and I'll fit the plan to it.`);
    if (p.cuts.length && p.feasible) parts.push(`To stay within budget: ${cutsEn(p.cuts).join(", ")}.`);
    if (p.changes.length) {
      const what = locks.hotel_tier ? "the hotel level" : locks.food_level ? "the restaurant level" : "the plan";
      parts.push(`After changing ${what}, ${p.changes.length === 1 ? "1 item" : `${p.changes.length} items`} changed${p.feasible && it.budget_sar ? " and the plan stays within budget" : ""}.`);
    }
    if (it.travelers > 1) parts.push(`Prices are for ${it.travelers} people.`);
    return parts.join(" ");
  }
  const replyText = (r) => (EN() ? replyEn(r) : r.reply_ar);
  const chipsOf = (it) => (EN() ? chipsEn(it) : it.understood_ar || []);

  // ------------------------------------------------------------------ planner
  function setBusy(on) { const r = $("#reply"); $("#plan-empty").hidden = true; $("#plan-out").hidden = false; if (on) { r.textContent = T().busy; r.classList.add("busy"); } else r.classList.remove("busy"); }
  async function runPlan(message) {
    const P = state.plan;
    P.message = message; P.adj = {}; P.selection = null; P.prevSel = null; P.day = 0;
    setBusy(true);
    try { show(await agent({ message }), false); } catch (e) { showError(e); }
  }
  async function replan(change) {
    const P = state.plan; if (!P.intent) return;
    Object.assign(P.adj, change);
    Object.keys(P.adj).forEach((k) => { if (P.adj[k] === "" || P.adj[k] == null) delete P.adj[k]; });
    if ("hotel_tier" in change && !change.hotel_tier) P.intent.hotel_tier = null;
    setBusy(true);
    P.prevSel = P.selection;
    try { show(await agent({ intent: P.intent, previous: P.selection, adjustments: P.adj }), true); } catch (e) { showError(e); }
  }
  function showError(e) { $("#reply").textContent = e.friendly || T().err; setBusy(false); }

  function show(r, isReplan, { relabel = false } = {}) {
    const L = T();
    // the request named another city (e.g. "يومين في الرياض" while Jeddah is open) → follow it
    if (!relabel && r.city && r.city !== state.city && r.mode !== "out_of_scope") {
      applyCity(r.city, { keepPlan: true });
      history.replaceState(null, "", hashFor("plan"));
      renderView();
    }
    const P = state.plan; P.resp = r; P.intent = r.intent; P.isReplan = relabel ? P.isReplan : isReplan;
    setBusy(false);
    // T6: when the server sends a reply Claude wrote from this plan (checked against the plan's data), show it.
    const ai = r.reply_source === "claude" && r.reply_lang === (EN() ? "en" : "ar") && r.reply_ai;
    $("#reply").textContent = ai || replyText(r);
    $("#reply-src").hidden = !ai; $("#reply-src").textContent = ai ? T().aiNote : "";
    const chips = chipsOf(r.intent);
    $("#understood").hidden = !chips.length;
    $("#chips").innerHTML = chips.map((c) => `<li>${esc(c)}</li>`).join("");
    const pz = r.intent.parser || "";
    $("#parser").textContent = pz === "llm" ? L.parser.llm : pz.includes("llm error") ? L.parser.fallback : L.parser.rules;
    const p = r.plan;
    $("#controls").hidden = !p;
    $("#ledger-col").hidden = !(p || r.places);
    $("#changes").hidden = true;
    $("#itinerary").innerHTML = ""; $("#places-out").innerHTML = "";
    if (p) {
      if (P.isReplan && p.changes.length) {
        const before = P.prevSel || {};
        const nameOfId = (id, fallback) => (id && BY_ID[id] ? nm(BY_ID[id]) : fallback);
        const label = (k) => { if (k === "hotel") return EN() ? "Hotel" : "الفندق"; const [d, s] = k.split("-"); return EN() ? `${SLOT_EN[s] || s} · day ${d.slice(1)}` : null; };
        $("#changes").hidden = false;
        $("#changes").innerHTML = `<h3>${esc(L.changed)}</h3><ul>${p.changes.map((c) => {
          const from = nameOfId(before[c.key], c.from), to = nameOfId(p.selection[c.key], c.to);
          return `<li><span class="lbl">${esc(label(c.key) || c.label_ar)}:</span> ${from ? `<del>${bidi(from)}</del> ${EN() ? "→" : "←"} ` : ""}${to ? bidi(to) : esc(L.removed)}</li>`;
        }).join("")}</ul>`;
      }
      P.selection = p.selection;
      if (P.day >= p.days.length) P.day = 0;
      syncControls(r);
      renderItinerary(); renderLedger();
    } else if (r.places) {
      renderPlaces(r.places);
    }
    renderPlanMap();
  }
  function syncControls(r) {
    const P = state.plan, p = r.plan, it = r.intent;
    const b = Math.round(it.budget_sar || p.total || 500);
    $("#budget").value = b; $("#budget-range").value = Math.min(20000, b);
    $("#days").textContent = it.days; $("#travelers").textContent = it.travelers;
    const tier = P.adj.hotel_tier || it.hotel_tier || "";
    $$("#hotel-seg button").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.tier === tier)));
    $$("#food-seg button").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.food === String(P.adj.food_level || ""))));
  }
  function legHTML(leg, to) {
    if (!leg) return "";
    const L = T();
    return leg.mode === "walk"
      ? `<li class="leg walk">${esc(L.walk(leg.min, km(leg.km), to))}</li>`
      : `<li class="leg">${esc(L.ride(leg.min, km(leg.km), sar(leg.cost), to))}</li>`;
  }
  function dayStops(p, d) {
    const stops = [];
    if (p.hotel) stops.push({ ...(BY_ID[p.hotel.id] || p.hotel), city: BY_ID[p.hotel.id] ? BY_ID[p.hotel.id].city : state.city });
    d.items.forEach((it) => stops.push(BY_ID[it.id] || { ...it, city: state.city }));
    if (p.hotel && d.return_leg) stops.push(stops[0]);
    return stops;
  }
  function renderItinerary() {
    const L = T(), P = state.plan, p = P.resp.plan;
    const two = (n) => String(n).padStart(2, "0");
    const sep = EN() ? ", " : "، ";
    const tab = (d, i) => `<button role="tab" type="button" data-day="${i}" aria-selected="${i === P.day}"><span class="dn">${esc(L.dayN(two(d.day)))}</span><span class="dt">${sar(d.total)} · ${esc(dayAreas(d).join(sep))}</span></button>`;
    const tabs = `<div class="day-tabs" role="tablist">${p.days.map(tab).join("")}</div>`;
    const d = p.days[P.day];
    let hotel = "";
    if (p.hotel) {
      const h = p.hotel, hx = BY_ID[h.id];
      const nights = EN() ? L.cnt.nights(h.nights) : `${h.nights} ${h.nights === 1 ? "ليلة" : h.nights === 2 ? "ليلتان" : "ليالٍ"}`;
      hotel = `<div class="hotel-line"><span>${L.stay(bidi(hx ? nm(hx) : h.name), esc(L.tiers[h.tier]), esc(hx ? areaName(hx.area_id) : h.area_ar))}</span>
        <span>${sar(h.nightly)} × ${esc(nights)}${h.rooms > 1 ? esc(L.rooms(h.rooms)) : ""} = ${sar(h.total)}${h.price_note ? ` · ${esc(L.estimate)}` : ""}</span>
        ${hx ? `<span class="hotel-acts">${ext(bookingUrl(hx, p.travelers, h.rooms) || gHotelsUrl(hx), L.bookHotel)}</span>` : ""}</div>`;
    }
    let n = 0;
    const lis = d.items.map((it) => {
      n += 1;
      const x = itemRef(it);
      const note = it.cost_note === "السعر غير متوفر" ? L.noPrice : it.cost_note === "تقديري" ? L.estimate : it.cost_note;
      const cost = it.cost ? `${sar(it.cost)}<small>${esc(note || "")}${p.travelers > 1 && it.per_person ? esc(L.ppl(sar(it.per_person))) : ""}</small>` : (it.cost_note === "السعر غير متوفر" ? `—<small>${esc(L.noPrice)}</small>` : esc(L.free));
      const type = x.id ? typeOf(x) : it.type_ar;
      const blurb = it.kind === "attraction" ? (EN() ? x.why_en || x.desc_en : it.why_ar || it.desc_ar) : "";
      return legHTML(it.leg) + `<li class="stop-item">
        <div class="when"><span class="time">${it.time}</span><span class="slot">${esc(EN() ? (it.before_lunch ? "Late morning" : SLOT_EN[it.slot]) : it.slot_ar)}</span></div>
        <div class="what"><button type="button" class="stop-photo" data-place="${it.id}" aria-label="${esc(itemName(it))}">${x.photo_url ? `<img src="${esc(x.photo_url)}" alt="" loading="lazy" data-ph="${esc(it.kind)}" data-ph-class="stop-ph">` : ph(it.kind, "stop-ph")}</button><button type="button" class="nm linkish-plain" data-place="${it.id}"><span class="n">${n}</span>${bidi(itemName(it))}</button>
          <span class="meta">${esc(type || "")} · ${esc(areaName(it.area_id))} · ${esc(L.minutes(it.duration_min))}</span>
          ${blurb ? `<p class="desc">${esc(blurb)}</p>` : ""}</div>
        <div class="cost">${cost}</div></li>`;
    }).join("") + (d.return_leg ? legHTML(d.return_leg, L.toHotel) : "");
    const cuts = p.cuts.length ? `<p class="cuts">${esc(L.cutsP((EN() ? cutsEn(p.cuts) : p.cuts).join(sep)))}</p>` : "";
    const stops = dayStops(p, d);
    const gm = stops.length > 1 ? `<p class="day-gmaps">${ext(gRoute(stops), L.dayInGmaps, "btn btn-quiet")}</p>` : "";
    $("#itinerary").innerHTML = tabs + hotel + `<ol class="timeline">${lis}</ol>` + cuts + gm;
  }
  function renderLedger() {
    const L = T(), G = L.ledger, p = state.plan.resp.plan, b = p.breakdown;
    const base = Math.max(p.budget || 0, p.total) || 1;
    const segs = [["b-hotel", G.hotel, b.hotel, "var(--sea)"], ["b-food", G.food, b.food, "var(--seg-food)"], ["b-act", G.act, b.activities, "var(--seg-act)"], ["b-move", G.move, b.transport, "var(--seg-move)"]];
    const status = !p.budget ? `<span class="status">${esc(G.none)}</span>` : p.feasible ? `<span class="status ok">${esc(G.ok)}</span>` : `<span class="status bad">${esc(G.bad(sar(p.gap)))}</span>`;
    $("#ledger").setAttribute("aria-label", G.est);
    $("#ledger").innerHTML = `<div class="big"><strong>${sar(p.total)}</strong>${status}</div>
      <p class="of">${esc(p.budget ? G.of(sar(p.budget)) : G.est)}${p.travelers > 1 ? esc(G.forN(p.travelers)) : ""}</p>
      <div class="bar" role="img">${segs.map(([c, , v]) => v ? `<span class="${c}" style="width:${(v / base * 100).toFixed(2)}%"></span>` : "").join("")}</div>
      <ul class="lines">${segs.map(([, l, v, col]) => `<li><span class="sw" style="background:${col}"></span><span>${esc(l)}</span><span class="v">${sar(v)}</span></li>`).join("")}
        ${p.budget ? `<li class="rest"><span></span><span>${esc(p.feasible ? G.left : G.min)}</span><span class="v">${p.feasible ? sar(p.remaining) : sar(p.suggested_budget)}</span></li>` : ""}</ul>
      <p class="note-est">${esc(G.note)}</p>`;
  }
  function renderPlaces(places) {
    const L = T();
    $("#places-out").innerHTML = `<ol class="places-rec">${places.map((x, i) => {
      const a = BY_ID[x.id] || {}, nr = x.nearby_restaurant, rx = BY_ID[nr.id] || {};
      return `<li><span class="pr-name">${i + 1}. <button type="button" class="linkish-plain" data-place="${x.id}">${bidi(EN() ? nm(a) : x.name)}</button></span><span class="r-meta">${esc(EN() ? a.type_en || x.type_ar : x.type_ar)} · ${esc(areaName(a.area_id))}</span><span class="r-desc">${esc(EN() ? a.desc_en || x.desc_ar : x.desc_ar)}</span>
      <span class="pr-near">${esc(L.nearRest)} <button type="button" class="linkish" data-place="${nr.id}">${bidi(EN() ? nm(rx) : nr.name)}</button> · ${esc(cuisine(nr.cuisine_ar))} · ${esc(L.away(km(nr.km)))} · ${esc(L.perPerson(sar(nr.avg_cost)))}</span></li>`;
    }).join("")}</ol>
      <p><button class="btn btn-primary" type="button" id="to-plan">${esc(L.toPlan)}</button></p>`;
    $("#ledger").innerHTML = `<p class="of">${esc(L.placesOnMap(places.length))}</p>`;
    $("#to-plan").addEventListener("click", () => { const m = `${state.plan.message} ${EN() ? "day plan" : "خطة يوم"}`; $("#plan-input").value = m; runPlan(m); });
  }
  function renderPlanMap() {
    const L = T(), r = state.plan.resp; if (!r || $("#ledger-col").hidden) return;
    const box = $("#plan-map");
    box.setAttribute("aria-label", L.recCap);
    if (r.plan) {
      const p = r.plan, d = p.days[state.plan.day];
      const hn = p.hotel && (BY_ID[p.hotel.id] ? nm(BY_ID[p.hotel.id]) : p.hotel.name);
      const stops = []; if (p.hotel) stops.push({ lat: p.hotel.lat, lng: p.hotel.lng, hotel: true, label: hn });
      d.items.forEach((it, i) => stops.push({ lat: it.lat, lng: it.lng, n: i + 1, label: `${it.time} · ${itemName(it)}`, walk: it.leg && it.leg.mode === "walk" }));
      if (p.hotel && d.return_leg) stops.push({ lat: p.hotel.lat, lng: p.hotel.lng, hotel: true, skipMarker: true, walk: d.return_leg.mode === "walk" });
      EJMap.render(box, { ...mapBase(), gmaps: false, fit: stops.map((s) => [s.lat, s.lng]), minSpanKm: 1.5, route: stops, tour: "day", areas: mapAreas(cityAreas()), areaSize: 12 });
      const dist = d.items.reduce((s, it) => s + (it.leg ? it.leg.km : 0), 0) + (d.return_leg ? d.return_leg.km : 0);
      $("#plan-map-cap").textContent = L.routeCap(String(d.day).padStart(2, "0"), km(dist));
    } else if (r.places) {
      const pts = []; r.places.forEach((x) => { pts.push({ id: x.id, lat: x.lat, lng: x.lng, r: 7, cls: "pt-attr", label: nm(BY_ID[x.id] || x) }); pts.push({ id: x.nearby_restaurant.id, lat: x.nearby_restaurant.lat, lng: x.nearby_restaurant.lng, r: 4, cls: "pt", label: nm(BY_ID[x.nearby_restaurant.id] || x.nearby_restaurant) }); });
      EJMap.render(box, { ...mapBase(), gmaps: false, fit: pts.map((q) => [q.lat, q.lng]), points: pts, areas: mapAreas(cityAreas()), areaSize: 12, onSelect: (id) => openPlace(id) });
      $("#plan-map-cap").textContent = L.recCap;
    }
  }

  // ------------------------------------------------------------------ events
  let budgetTimer = 0;
  function bind() {
    window.addEventListener("hashchange", route);
    $("#lang-btn").addEventListener("click", () => setLang(EN() ? "ar" : "en"));
    $("#theme-btn").addEventListener("click", () => setTheme(themeNow() === "dark" ? "light" : "dark"));
    paintThemeBtn();
    if (darkQuery) darkQuery.addEventListener?.("change", paintThemeBtn);
    document.addEventListener("click", (e) => {
      const t = e.target.closest("button[data-city],[data-try],[data-place],[data-area],[data-day],[data-step],[data-tier],[data-food],[data-filter],#tr-mode [data-mode]");
      if (!t) return;
      if (t.dataset.city) { e.preventDefault(); if (state.view === "ksa") { location.hash = hashFor("home", t.dataset.city); return; } if (t.dataset.city !== state.city) { location.hash = hashFor(t.closest("#city-cards") ? "home" : state.view, t.dataset.city); } else if (state.view !== "home") { location.hash = hashFor("home"); } return; }
      if (t.dataset.try) { goPlan(t.dataset.try); return; }
      if (t.dataset.place) { openPlace(t.dataset.place); return; }
      if (t.dataset.area) { e.preventDefault(); state.area = t.dataset.area; state.selected = null; if (state.view === "places") renderExplore(); else { state.keepSelection = true; go("places"); } return; }
      if (t.dataset.day) { state.plan.day = +t.dataset.day; renderItinerary(); renderPlanMap(); return; }
      if (t.dataset.step) { const [k, dlt] = t.dataset.step.split(":"); const cur = +$(`#${k}`).textContent; const nv = Math.max(1, Math.min(k === "days" ? 7 : 12, cur + +dlt)); if (nv !== cur) replan({ [k]: nv }); return; }
      if ("tier" in t.dataset && t.closest("#hotel-seg")) { replan({ hotel_tier: t.dataset.tier }); return; }
      if ("food" in t.dataset && t.closest("#food-seg")) { replan({ food_level: t.dataset.food ? +t.dataset.food : "" }); return; }
      if ("filter" in t.dataset && t.closest("#filter-seg")) { state.filter[state.view] = t.dataset.filter; state.shown = 20; state.selected = null; renderExplore(); return; }
      if (t.dataset.mode && t.closest("#tr-mode")) { state.tr.mode = t.dataset.mode; updateRoute(); }
    });
    $("#home-composer").addEventListener("submit", (e) => { e.preventDefault(); const m = $("#home-input").value.trim(); if (m) goPlan(m); });
    $("#ksa-composer").addEventListener("submit", (e) => { e.preventDefault(); const m = $("#ksa-input").value.trim(); if (m) goPlan(m); });
    $("#plan-composer").addEventListener("submit", (e) => { e.preventDefault(); const m = $("#plan-input").value.trim(); if (m) runPlan(m); });
    [$("#home-input"), $("#plan-input")].forEach((ta) => ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ta.form.requestSubmit(); } }));
    $("#area-filter").addEventListener("change", (e) => { state.area = e.target.value; state.shown = 20; state.selected = null; renderExplore(); });
    $("#q").addEventListener("input", (e) => { state.q = e.target.value; state.shown = 20; state.selected = null; renderExplore(); });
    $("#more").addEventListener("click", () => { state.shown += 20; renderExplore(); });
    $("#tr-from").addEventListener("change", (e) => { state.tr.from = e.target.value; updateRoute(); });
    $("#tr-to").addEventListener("change", (e) => { state.tr.to = e.target.value; updateRoute(); });
    $("#route-form").addEventListener("submit", (e) => e.preventDefault());
    const setBudget = (v) => { clearTimeout(budgetTimer); budgetTimer = setTimeout(() => { const n = Math.max(50, Math.round(+v)); if (n) replan({ budget_sar: n }); }, 380); };
    $("#budget").addEventListener("input", (e) => { $("#budget-range").value = e.target.value; setBudget(e.target.value); });
    $("#budget-range").addEventListener("input", (e) => { $("#budget").value = e.target.value; setBudget(e.target.value); });
    // the map tiles follow light/dark mode
    if (window.matchMedia) matchMedia("(prefers-color-scheme: dark)").addEventListener?.("change", () => EJMap.redrawAll());
  }

  bind();
  const first = parseHash();
  state.city = first.city;
  applyLang(); renderCityChrome(); renderHome(); setModeNote(); route();
})();
