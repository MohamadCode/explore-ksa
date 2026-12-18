# Explore Saudi (اكتشف المملكة)

A bilingual AI trip planner that turns a free-text request in Arabic or English into a costed, day-by-day itinerary for eight Saudi cities, kept within the traveller's budget.

[Live demo](https://explore-ksa-seven.vercel.app) · [Development guide](docs/DEVELOPMENT.md) · [Data sources](docs/sources.md) · [Data verification](docs/data_verification.md)

![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3-000000?logo=flask&logoColor=white)
![Claude](https://img.shields.io/badge/Claude-Haiku%204.5-D97757?logo=anthropic&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-database-003B57?logo=sqlite&logoColor=white)
![MapLibre](https://img.shields.io/badge/MapLibre%20GL%20JS-4.7.1-396CB2)
![Vercel](https://img.shields.io/badge/deployed%20on-Vercel-000000?logo=vercel&logoColor=white)
![Tests](https://img.shields.io/badge/tests-72%20passing-2E7D32)

![Scrolling through the Riyadh home page](docs/screenshots/home-scroll-v2.gif)

## Highlights

- Plans 1 to 7 days for 1 to 12 travellers across Jeddah, Riyadh, Makkah, Madinah, Dammam, Al Khobar, Abha and Taif.
- Understands Saudi-dialect Arabic and plain English, with Claude Haiku 4.5 and a rule-based parser as a fallback.
- A deterministic planner keeps a feasible plan within budget and re-balances it when one choice changes.
- Claude's reply is checked against the plan, so it cannot name a place or a number the plan doesn't have.
- 193 of 248 hotels link straight to their own Booking.com or Expedia page, and live prices come from Google Hotels.

## Team

| Name | Major | Role |
|---|---|---|
| [Ali Alwosaibi](https://github.com/AliWosaibi20) | Computer Science | Team leader, back-end lead |
| [Mohammed Manla](https://github.com/MohamadCode) | Computer Science | Front end, back end, maps and hotel price comparison |
| Meshari Aljohani | Computer Science | Team member |
| Mohammed Alghamdi | Computer Science | Team member |
| Bassam Almaydhan | Computer Science | Team member |

Supervised by Dr. Hamed Alsufyani.

## Problem

Planning a short trip in a Saudi city is fragmented, slow and uncertain. Our problem study found four gaps:

- Fragmented tools. Hotels, places, restaurants and events sit on different sites, and travellers have to work out for themselves whether the hotel is near what they want to see.
- No budget awareness. Services show single prices, but none tells two people what they can do in Riyadh in two days with 2,000 SAR, or what each part will cost. When one choice changes, nothing re-balances the rest.
- Language and local context. Most planners expect English keywords, while Saudi users write in dialect, use local names (Al-Balad, Diriyah, Quba, Al Soudah) and care about religious sites, family suitability and hot afternoons.
- Unreliable AI answers. General chatbots write fluent plans that can include places that don't exist, wrong locations or invented prices.

We found no system that targets Saudi cities, accepts Saudi-dialect requests, uses official Saudi data and keeps to a money budget.

## Solution

1. Understand the request. Claude fills a strict schema (city, budget, days, travellers, interests, style, hotel level) through tool use, and every value is range-checked. If Claude is unavailable, a rule-based Saudi-dialect parser takes over.
2. Plan in code. A deterministic planner picks attractions, a hotel and restaurants from a verified places database, prices every part, and cuts or upgrades until the plan fits the budget. If it can't fit, it says by how much.
3. Write, then check. Claude writes the reply from the plan's facts, with places as references. The reply is shown only if every place and number matches the plan. Otherwise a template reply built from the same data is used.

## Features

| Feature | What it does |
|---|---|
| Trip planner | Turns a free-text request into a day-by-day plan with stops, meals, a hotel, travel legs and a budget breakdown |
| Live controls | Budget, days, travellers, hotel level and food level re-plan instantly, and the reply lists what changed |
| Eight city guides | Places to visit, food and drinks, stays and getting around, each with a list, a map and detail pages |
| Interactive maps | Vector street maps in Arabic or English, light and dark themes, a 3D view and a "Play the day" route tour |
| Hotel booking links | Exact Booking.com and Expedia pages for 193 hotels, with the chosen dates and guests |
| Live hotel prices | Compares booking sites' prices for the chosen dates through Google Hotels, cheapest first |
| Transport | Official links for each city's metro, buses and trains, plus Google Maps directions |
| Events | Annual events with officially announced dates, sources and ticket links |
| Offline preview | A one-file version that runs the planner in the browser with no server |

## Screenshots

| | |
|---|---|
| ![Riyadh home page](docs/screenshots/home.png) | ![A 2-day Riyadh plan with its budget breakdown](docs/screenshots/plan.png) |
| Riyadh home page | A 2-day Riyadh plan with its budget breakdown |
| ![Places to visit in Riyadh](docs/screenshots/places.png) | ![Food and drinks in Jeddah](docs/screenshots/food.png) |
| Places to visit, with category filters and a map | Food and drinks in Jeddah |
| ![Hotels in Riyadh](docs/screenshots/stay.png) | ![The plan's stops and travel legs](docs/screenshots/plan-budget.png) |
| Hotels by level, with booking links | The plan's stops, travel legs and route map |

## Architecture

```mermaid
flowchart LR
    U[Browser<br/>static/app.js, map.js] -->|POST /api/agent| F[Flask API<br/>app.py]
    U -.->|no server| E[Offline engine<br/>static/engine.js]
    F --> C[Agent<br/>agent/core.py]
    C --> P1[Claude parser<br/>agent/llm.py]
    C --> P2[Rule parser<br/>agent/intent.py]
    C --> PL[Planner<br/>agent/planner.py]
    PL --> DB[(SQLite<br/>data/explore_ksa.db)]
    C --> W[Writer and checker<br/>agent/writer.py]
    P1 --> CL[Claude Haiku 4.5]
    W --> CL
    F -->|GET /api/hotel-prices| LP[Live prices<br/>collect/live_prices.py]
    LP --> SA[Google Hotels via SerpApi]
    subgraph pipeline [Offline data pipeline]
        OSM[OpenStreetMap] --> B[collect/build_db.py]
        VS[Visit Saudi] --> B
        GM[Google Maps via SerpApi] --> B
        B --> DB
    end
```

## Design decisions

- Claude reads and writes, code decides. Every place, price and total comes from the planner, which gives the same plan for the same request. The model only extracts the request and words the reply.
- A fallback for every AI step. If Claude is missing, slow or wrong, the rule parser and template reply take over, so the site keeps working without an API key.
- SQLite in the repository. The data is small and read-only at runtime, so one file ships with the code and loads into memory once. No database server is needed.
- Free map data. A Google Maps key needs a Google Cloud billing account, which we couldn't get in time, so the maps use OpenStreetMap through MapLibre and OpenFreeMap. Every place still links to Google Maps.
- Verified locations. Each pin comes from OpenStreetMap, an official Visit Saudi page or a recorded decision. Places that couldn't be confirmed were removed.
- The same planner in Python and JavaScript. `static/engine.js` ports the Python agent for the offline preview, and `tests/parity.py` checks that both give the same answers (153 of 153 scenarios).

## Security and privacy

- API keys live only in the local `.env` (ignored by Git), Vercel environment variables and GitHub Actions secrets. The browser never sees them.
- Requests are cut to 600 characters, and every value from Claude is range-checked before the planner uses it.
- Text shown on the page is escaped before it is inserted.
- Errors return a short message, never a stack trace.
- Live prices use a 6-hour cache and a daily cap to protect the search quota.
- There are no user accounts, and no personal data is stored.

## Tech stack

| Layer | Tools |
|---|---|
| Back end | Python 3.9+, Flask 3 |
| AI | Claude Haiku 4.5 (Anthropic API, tool use), rule-based fallback |
| Data | SQLite, OpenStreetMap, Visit Saudi, Google Maps and Google Hotels via SerpApi, Wikimedia Commons photos |
| Front end | HTML, CSS and JavaScript with no framework, MapLibre GL JS 4.7.1, OpenFreeMap tiles |
| Testing | `unittest` (72 tests, including a 2,000-scenario planner sweep), Python and JavaScript parity check |
| Hosting | Vercel (deploys from `main`), GitHub Actions for data collection |

## Try it

The fastest way is the [live demo](https://explore-ksa-seven.vercel.app). To run it locally:

```bash
git clone https://github.com/MohamadCode/explore-ksa.git
cd explore-ksa
pip install -r requirements.txt
python app.py                 # http://localhost:5000
python -m unittest -v         # 72 tests
```

On Windows or macOS you can double-click `run_windows.bat` or `run_mac.command` instead. The script sets up Python, installs Flask and opens the site.

No API key is needed. To switch on Claude and live hotel prices, copy `.env.example` to `.env` and add `ANTHROPIC_API_KEY` and `SERPAPI_API_KEY`. The [development guide](docs/DEVELOPMENT.md) covers every key and the data pipeline.

### Demo accounts

The site has no sign-in, so there are no demo accounts. Try these requests on the Plan your trip page:

| Request | What it shows | What to look at |
|---|---|---|
| 2 days in Riyadh for 2 people, budget 3000 SAR, we like heritage | A normal multi-day plan | The budget breakdown and the hotel near the stops |
| عندي ميزانية 600 ريال وأبغى يوم كامل في الرياض | A Saudi-dialect request | What the parser understood, shown as chips |
| 3 days in Jeddah for 4 people, budget 500 SAR | A budget that can't fit | The gap and the suggested budget |
| A plan, then a higher hotel level in the controls | Re-balancing | The reply listing what changed |

## Roadmap

- Save itineraries and add user accounts (the database tables are ready).
- Live public-transport times, once an operator shares a GTFS feed or an API.
- Live Booking.com availability through the Demand API, once an affiliate account is approved.
- More cities, which needs only seed data and no code changes.

## Background

Explore Saudi is our CS489 Senior Project II at the College of Computing and Informatics, Prince Musaid bin Abdulrahman University (formerly Saudi Electronic University). We worked on it from February to December 2026 under the supervision of Dr. Hamed Alsufyani.

## Feedback

Found a bug or have an idea? [Open an issue](https://github.com/MohamadCode/explore-ksa/issues).

## Credits

Map data © OpenStreetMap contributors (ODbL). Vector tiles and styles © OpenMapTiles, served by OpenFreeMap (MIT). Gulf coastline © Natural Earth (public domain). MapLibre GL JS (BSD-3). Arabic map labels shaped with mapbox-gl-rtl-text (BSD-2). Photos from Wikimedia Commons, credited on each page.
