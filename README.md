# Explore Kingdom of Saudi Arabia — اكتشف المملكة العربية السعودية

Working prototype of the Senior Project: an Arabic/English tourism guide for **eight Saudi cities — Jeddah, Riyadh,
Makkah, Madinah, Dammam, Al Khobar, Abha and Taif** — with an AI agent that understands a free-text request, plans a
day-by-day itinerary from a real places database, and keeps the whole trip inside the user's budget
(and re-balances it when the user changes one thing).

It follows the report's architecture (Ch. 5): browser UI → Flask API gateway → AI engine
(NLP + budget logic) → City & Places DB, with Google Maps / Booking as external sources.

## Run it locally (for the demo)

**Easiest**

| Windows | macOS |
|---|---|
| double-click `run_windows.bat` | double-click `run_mac.command` (first time: right-click → Open) |

The script creates a private Python environment, installs Flask, starts the server and opens
**http://localhost:5000**. Needs Python 3.9+ ([python.org](https://www.python.org/downloads/) — on Windows tick "Add python.exe to PATH").

**By hand**

```bash
pip install -r requirements.txt
python app.py                 # http://localhost:5000
python -m unittest -v         # 72 tests, incl. a 2,000-scenario planner sweep over all eight cities
```

**Showing it to colleagues on the same Wi-Fi:** the server prints a second address such as
`http://192.168.1.23:5000` — anyone on the same network can open it. (Windows may ask to allow
Python through the firewall: allow it on *private* networks.)

**No Python at all?** Open `dist/explore-ksa-preview.html` by double-clicking it. It is the whole site in one
file; the agent runs inside the browser with the same planning logic (rule-based parser only).

The database (`data/explore_ksa.db`) is included. No API key is needed to run the demo.

Optional keys — copy `.env.example` to `.env`:

| Key | What it switches on |
|---|---|
| `ANTHROPIC_API_KEY` | Claude reads the request (better understanding of free Arabic) and writes the reply from the finished plan, checked against it. Without it, the rule-based Saudi-dialect parser and the template reply are used. Optional `EXPLORE_LLM_MODEL` picks the model (default Claude Haiku 4.5). |
| `SERPAPI_API_KEY` | **Live hotel prices**: the hotel panel gets a "Show live prices" button that lists every booking site's price for the chosen dates (Booking.com, Agoda, Expedia, Trip.com, the hotel's own site…), cheapest first, from Google Hotels via [SerpApi](https://serpapi.com/google-hotels-api). Free plan: 250 searches a month; answers are cached 6 h and `LIVE_PRICES_DAILY_CAP` (default 60) protects the quota. Google often names a hotel differently from our data (English instead of Arabic, for example), so the hotel is matched by name or by its position on the map (within 250 m, or 800 m with a partly matching name); a hotel of the same name more than 3 km away is never shown. Without the key the panel keeps its search links. |
| `GOOGLE_MAPS_API_KEY` | `python -m collect.google_places` adds ratings, Google price levels, opening hours, photos — and verifies the coordinates of the hand-curated cities. |
| `BOOKING_API_TOKEN` + `BOOKING_AFFILIATE_ID` | Live hotel prices from the Booking.com Demand API (requires an approved Booking.com affiliate account). |

## The eight cities

| City | Areas | Attractions | Restaurants & cafés | Hotels | Location source |
|---|---|---|---|---|---|
| Jeddah | 5 | 18 | 248 | 63 | OpenStreetMap + Google Maps |
| Riyadh | 5 | 14 | 72 | 27 | OSM / Visit Saudi, checked + Google Maps |
| Makkah | 5 | 11 | 72 | 27 | OSM / Visit Saudi, checked + Google Maps |
| Madinah | 4 | 9 | 61 | 25 | OSM / Visit Saudi, checked + Google Maps |
| Dammam | 3 | 6 | 59 | 26 | OSM / Visit Saudi, checked + Google Maps |
| Al Khobar | 4 | 7 | 66 | 26 | OSM / Visit Saudi, checked + Google Maps |
| Abha | 4 | 13 | 74 | 27 | Visit Saudi official pages + OSM + Google Maps |
| Taif | 4 | 12 | 69 | 27 | Visit Saudi official pages + OSM + Google Maps |

Official data (tasks T1–T4): every city shows the Ministry of Tourism's average hotel and serviced-apartment
rate (H1 2026); 72 attractions link to their official Visit Saudi page; events carry officially announced dates
with their source and a ticket button (webook or the official site). Sources: `docs/sources.md`.
Location checks: `docs/data_verification.md`.

Google Maps data (fallback for the official Places API, which needs a Google Cloud account we could not get in
time): `collect/google_maps_serp.py` runs Google Maps searches through SerpApi from a GitHub Actions workflow
(`.github/workflows/google-maps.yml`, key in the repository secret `SERPAPI_API_KEY`). It adds up to 55 restaurants
and cafés and 20 hotels to every city (rated 4.0 or more with 50+ reviews, still open, inside the
city), and gives matched places of ours a rating, opening hours and a photo. A person's decisions are in
`data/seed/google_maps_review.json`. The site credits every such rating and photo to Google Maps.

Each city has its own areas, curated attractions with Arabic descriptions, annual events, restaurants,
cafés and hotels across price tiers, its own example requests and ready-made days, and its own map.
Jeddah's OpenStreetMap rows are unchanged; Google Maps adds places and ratings on top of them.

**Honest limits:** every pin now comes from OpenStreetMap, an official Visit Saudi page, or a recorded
decision with its evidence; places that could not be confirmed were removed rather than guessed
(`docs/data_verification.md`). Abha and Taif pins rest mostly on Visit Saudi alone, because OSM is thin there; Google Maps is now a second source for the places it matched.
Prices are still estimates (`collect/pricing.py`) next to the Ministry's city average. Dammam, Madinah and
Khobar lack some hotel tiers, so such requests fall back to the nearest available tier.

The Gulf coastline on the Dammam/Khobar maps comes from Natural Earth (1:10m, public domain);
Tarut and Marjan islands are drawn as rough outlines because Natural Earth omits them.

## Step 1 — Data (نجمع البيانات)

```bash
python -m collect.osm_collect     # Jeddah: real places + coordinates from OpenStreetMap (free, cached)
python -m collect.visitsaudi --sitemap --section aseer taif   # official Visit Saudi pages (name, pin, description), cached
python -m collect.osm_verify      # check every hand-placed place against OpenStreetMap → data/raw/location_report.csv
python -m collect.visitsaudi --check   # re-open every official source link used in the data
python -m collect.wiki_photos     # free Wikimedia Commons photos (with credit) for attractions with a Wikidata ID
python -m collect.build_db        # → data/explore_ksa.db (all eight cities)
python tools/make_sea.py          # Gulf coastline polygons for Dammam & Khobar maps (needs shapely, once)
python -m collect.export_static   # → static/data.js (map + UI data)
python tools/build_preview.py     # → dist/explore-ksa-preview.html (one-file offline version)
```

Location checks: `osm_verify` marks each place OK / FIXED / BRANCH (used automatically) or REVIEW / NOT_FOUND
(a person decides). Decisions go in `data/seed/location_overrides.json` (`{"latlng": [lat, lng]}` or
`{"remove": true}`, keyed by place id) and win over every automatic source. `collect.google_places` still works
if a Google Maps key becomes available, but nothing depends on it.

```
data/seed/cities.json             the eight cities: names, map frame, parser keywords, UI copy, example requests
data/seed/<city>/areas.json       areas (with the words that name them in a request)
data/seed/<city>/attractions.json curated attractions with Arabic descriptions
data/seed/<city>/events.json      annual events and seasons
data/seed/<city>/places.json      curated restaurants, cafés, hotels (all cities except Jeddah)
data/raw/osm_places.json          Jeddah places from OpenStreetMap
```

**Adding a ninth city** = one entry in `cities.json` + a `data/seed/<slug>/` folder with the four files,
then `build_db` and `export_static`. No code changes.

Prices: OSM has none, so costs come from the rules in `collect/pricing.py` (restaurant price level by
cuisine/brand, hotel tier by brand/stars, ride-hailing by distance) — the same rules for every city.
Every price carries a `price_source` and the UI labels it "تقديري". Google/Booking data overrides the estimates when connected.

Schema = the report's ER diagram (CITY, ATTRACTION, HOTEL, RESTAURANT, USER, ITINERARY) plus
`lat/lng`, `area`, price source, opening info, `EVENT`, and `ITINERARY_ITEM`. Every place row carries `city_id`.

## Step 2 — The AI agent (نجرب الـ AI)

`agent/core.py` mirrors the sequence diagram (Fig. 5.3):

1. **Understand** (`agent/llm.py`, `agent/intent.py`) — Claude fills a strict JSON schema via tool use
   (city, budget, days, travelers, interests, style, pace, hotel level, areas). The output is validated.
   If the API is missing, slow or fails, the rule parser takes over (report §4.3: never crash).
2. **Which city** — the city named in the request wins ("يومين في الرياض", "عمرة…" → Makkah, "الدرعية" → Riyadh);
   "from Riyadh to Jeddah" means Jeddah; "باب مكة" (a Jeddah landmark) is not Makkah. Otherwise the city open
   in the interface is used. Cities outside the eight (AlUla, Tabuk, Dubai…) get a polite out-of-scope reply.
3. **Plan** (`agent/planner.py`) — deterministic, so totals are exact and never invented:
   attractions by interest + time of day + proximity → hotel near the stops → restaurants near each stop
   at an affordable price level → walk/ride legs → repair until within budget → spend leftover (by style).
   Each city has its own default interests (e.g. religious + heritage in Makkah and Madinah).
   Lunch normally sits between the morning and afternoon stops. If the nearest restaurant is far from both
   (Rijal Almaa near Abha, Al Shafa near Taif), the two stops are done together and lunch follows on the way
   back, so the day never drives out of an area and back into it (Abha day 1: 123 km → 68 km).
4. **Re-balance** — lock one category (e.g. luxury hotel) or change the budget: the other categories are
   re-fitted and the reply lists exactly what changed. If it cannot fit, it says by how much.
5. **Reply** (`agent/writer.py`, T6) — for a new request Claude writes a short reply in the interface language
   from the plan (or the suggestions). It must write places as `[[P1]]` references, which are replaced with the
   exact names, and use only the plan's numbers. The reply is shown only if every reference exists, every number
   is one of the plan's, no other place in the city is named and it is in the interface language (an English page
   gets no Arabic letters; the facts sent for an English page are English only, and a reply in the wrong language
   is asked for once more); otherwise, or if the API is slow or fails, the template reply is shown. The page then notes that Claude wrote the reply and what was checked.

Tests (`tests/test_agent.py`, 72 tests): budget never exceeded when a plan is reported feasible; totals add up;
no duplicate stops; every stop is in the requested city; lunch stays near the morning stop; no day returns to
a far place it already left; same request = same plan; city detection; LLM failure falls back; responses well under the 3 s requirement.

## Step 3 — Interface

`static/` — **Arabic and English** (the button in the header switches; the choice is remembered), RTL/LTR,
responsive (desktop / tablet / phone), light + dark. A city switcher under the header; the URL carries the city
and the page (`#riyadh/places`, `#makkah/plan`).

Pages for every city:

| Page | What it shows |
|---|---|
| Home | the city's landmark drawing and theme, opening map, the four city sections, areas, ready-made days, food, events, the eight cities |
| Places to visit (`#…/places`) | attractions with category chips (heritage, religious, sea, family, museums, shopping, evenings), list + map + detail |
| Food & drinks (`#…/food`) | restaurants and cafés, list + map + detail with nearby places |
| Stay (`#…/stay`) | hotels by level, each with **Booking.com** and **Google Hotels** links that open that exact hotel |
| Getting around (`#…/transport`) | the city's public transport (Riyadh Metro & Bus/Darb, Makkah Bus, Madinah Bus, Jeddah Buses, SAPTCO Eastern Bus, Haramain train, Riyadh–Dammam train, Uber/Careem) with official links, plus a route planner that opens **Google Maps directions** (public transport / car / walking) |
| Plan your trip | request → understood chips → itinerary → budget ledger → route map → live controls; "open the day's route in Google Maps" and "book this hotel" |

**City themes** (`styles.css`, `[data-city]`): Makkah — the black and gold of the Kiswa, with the Kaaba and the
Clock Tower; Madinah — the green of the Green Dome, with the Prophet's Mosque and its umbrellas; Riyadh — Kingdom
Centre's night-blue and Najdi mud, with Kingdom Centre and Al Faisaliah; Jeddah — Red Sea teal and roshan wood, with
the King Fahd Fountain; Dammam — Gulf navy and dhow teak, with a dhow and Tarut Castle; Al Khobar — Water Tower blue
and Corniche sunset. The line drawings are in `static/skylines.js`.

**Maps** — an interactive vector street map (MapLibre GL JS 4.7.1 in `static/vendor/maplibre/`, map from
OpenFreeMap: OpenStreetMap data, no API key). Street and district names follow the interface language
(Arabic or English), light and dark themes are real map styles in the site's own land and water colours, a
**3D** button tilts the map and raises the buildings where OpenStreetMap has them (dense in places like
Al-Balad and central Riyadh, sparse or missing in many districts, and mostly without real heights), and the plan and transport maps have a **Play the day**
button that flies from stop to stop. Every map has a "Google Maps ↗" button, and every place a Google Maps
link that uses its coordinates. Without WebGL, or if the map server can't be reached, the maps fall back
automatically to the built-in vector map.

**Translations** — interface strings in `static/i18n.js`; place data has `_en` fields from
`data/seed/<city>/en.json` and the `*_en` keys in `cities.json`. The agent's reply is built in English in the
browser from the same plan data (no invented facts). The rule parser understands simple English requests too
("2 days in Riyadh with my family, budget 3000 SAR").

`static/engine.js` is a JavaScript port of the agent used only when there is no server (the one-file preview).
Python is the source of truth; `python tests/parity.py` checks both give identical answers (153/153).

## Live transport and hotel links — what is possible

- **Now (done):** official links per city (Darb app for Riyadh Metro & Bus, Makkah Bus, Madinah Bus, Jeddah
  Buses, SAPTCO, HHR, SAR, Uber, Careem) and Google Maps directions with `travelmode=transit`, which show
  metro/bus routes where Google has the city's timetable.
- **Later:** live times need the operators' GTFS feeds or a partner API; none is public today, so this needs an
  agreement with RCRC (Riyadh), the Makkah/Madinah bus operators or SAPTCO.
- **Hotels:** the Booking.com and Expedia buttons open the exact hotel, with the chosen dates, guests and
  rooms. Each hotel's Booking.com and Expedia id comes from Google's own "book on …" links for that hotel
  (`collect/hotel_links.py`: one SerpApi Google Maps lookup per hotel by its stored Google place id, then the
  link is followed once to read the id; saved in `data/seed/hotel_links.json` with the date it was checked).
  A hotel that Google lists on neither site gets no button for that site instead of a city-wide search; the
  Google Hotels button opens every hotel. Run it with the GitHub Actions workflow `hotel-links.yml`
  (change `.github/hotel-links-run.json` on `main`). Live prices and availability inside the page come from
  the "Show live prices" button, or from the Booking.com Demand API once an affiliate account is approved
  (`collect/hotel_rates.py`, `BOOKING_API_TOKEN`).
- **Google Maps embedded inside the page** (instead of OpenStreetMap) needs a Google Maps JavaScript API key
  with billing enabled; the links to Google Maps need no key.

## Next steps

- Run Google Places over the five new cities to replace approximate coordinates and estimated prices.
- Deploy to Vercel (the app is a single Flask entry point; `.vercelignore` already excludes raw data and tests).
- Save itineraries (ITINERARY/ITINERARY_ITEM tables are ready), user accounts (JWT per the report).

Map data: © OpenStreetMap contributors (ODbL); vector tiles and styles © OpenMapTiles, served by OpenFreeMap (MIT); Gulf coastline © Natural Earth (public domain). MapLibre GL JS (BSD-3); Arabic map labels shaped with mapbox-gl-rtl-text (BSD-2).
