# Data verification (task T1)

Checked on 15 October 2026. No Google Maps key was used (plan B), and no coordinate was typed in from memory:
every pin on the site now comes from OpenStreetMap, from the place's official Visit Saudi page, or from a
person's decision that names its evidence.

## Method

1. **Automatic check** — `python -m collect.osm_verify` searches OpenStreetMap (Nominatim) for every
   attraction, restaurant, café and hotel, compares the name and the distance to our pin, and marks it
   `OK` (under 300 m), `FIXED` (same name, moved automatically), `BRANCH` (nearest real branch of a chain),
   `REVIEW` or `NOT_FOUND`. Result: `data/raw/location_report.csv`, one row per place, with map links.
2. **Second source** — `python -m collect.visitsaudi` reads the official Visit Saudi page of each attraction
   (`data/raw/visitsaudi_pages.json`). The page carries the Tourism Authority's own map pin, so a place is
   *confirmed* when OSM and Visit Saudi agree.
3. **Decisions for every `REVIEW` and `NOT_FOUND` place** — written to `data/seed/location_overrides.json`
   with the evidence in `reason`, and shown in the report's `decision` column. Rules used:
   - two independent sources agree (OSM, Visit Saudi, Wikipedia coordinates) → that pin is used;
   - a chain restaurant or café → the nearest branch that OSM really has inside the city;
   - a hotel or restaurant whose only match is a *different* branch or property → removed;
   - nothing found under any spelling → removed (never guessed). It can come back once someone confirms it.
4. **Spot check of the automatic fixes** — 13 of the `FIXED` attractions have a Visit Saudi page; all 13
   agree with the official pin within 400 m (e.g. Marjan Island 40 m, Scitech 10 m, Masjid al-Jinn 20 m).
   The remaining fixes were read one by one in the report: names match and none moved to the wrong kind of place.
5. **Visit Saudi pins are not trusted blindly** — three official pins were clearly wrong and were not used:
   Bab Makkah Souq (7 km east of Al-Balad), Bujairi Terrace (4 km west, in the wadi) and Rijal Almaa
   (2.3 km from the village; OSM's pin is used). The Visit Saudi-only pins of Abha and Taif were reverse-geocoded:
   each falls in the right town and district.
6. **Tests** — `python -m unittest` checks that every decision has a reason, that removed places are really
   gone, and that every place stays inside its city.

## Result per city

Before: 178 hand-placed places, of which 101 needed a person (31 `REVIEW`, 70 `NOT_FOUND`).
After: every one has a decision — **54 pins set from evidence, 47 removed** — and no place on the site is
labelled "approximate location" any more.

| City | Pins set | Removed | Attractions | Restaurants | Cafés | Hotels |
|---|---|---|---|---|---|---|
| Jeddah | 4 | 2 | 18 | 122 | 71 | 43 |
| Riyadh | 21 | 8 | 14 | 12 | 5 | 7 |
| Makkah | 6 | 11 | 11 | 13 | 4 | 7 |
| Madinah | 6 | 8 | 9 | 7 | 5 | 5 |
| Dammam | 10 | 7 | 6 | 6 | 1 | 6 |
| Al Khobar | 7 | 11 | 7 | 9 | 2 | 6 |
| Abha (new) | — | — | 13 | 11 | 8 | 7 |
| Taif (new) | — | — | 12 | 11 | 3 | 7 |

To keep every city usable after the removals, real places were added straight from OpenStreetMap
(their pin *is* the OSM object): 8 restaurants and 4 cafés in Makkah, 5 cafés in Madinah, 7 restaurants
in Khobar, 4 hotels in Dammam, and restaurants and hotels in Abha and Taif. Their `osm_id` is stored in
`places.json`.

## Manual changes (attractions)

| Place | Decision | Evidence |
|---|---|---|
| Souq Al-Alawi (Jeddah) | pin confirmed | OSM street "سوق العلوي" + Visit Saudi pin, 20 m apart |
| Al-Shafi'i Mosque (Jeddah) | now on the map | OSM attraction + Visit Saudi pin, 34 m apart (the automatic check had picked another mosque 6 km away) |
| Jeddah Flagpole | now on the map | Wikipedia coordinates; OSM at that point is King Abdullah Roundabout |
| Obhur beaches (Jeddah) | moved | Visit Saudi pin for Obhur Corniche; OSM: North Corniche Road |
| Hayy Jameel, Sculpture Museum (Jeddah) | removed | no source gives a location |
| Bujairi Terrace (Riyadh) | moved 260 m | Visit Saudi pin of the terrace's restaurants; OSM neighbourhood "Al-Bujairi" 150 m away |
| Al-Murabba Palace, Kingdom Centre Sky Bridge (Riyadh) | Visit Saudi pin | 330 m / 90 m from the old pin |
| Tahlia Street, Justice Square (Riyadh) | OSM pin | the street itself; the "Qasr Al-Hukm" building on the square |
| Kiswa Complex (Makkah) | moved 2.8 km | OSM factory + Visit Saudi pin, 115 m apart |
| Seerah Museum, Uhud, Quba Walkway (Madinah) | moved | Visit Saudi pin; OSM Uhud martyrs' cemetery; OSM "جادة قباء" |
| Hejaz Railway Museum (Madinah) | removed | Wikipedia says it is closed for refurbishment; nothing official says it reopened |
| Heritage Village (Dammam) | Visit Saudi pin | the only source; old pin was 5.5 km off |
| Tarut Castle, Qatif Thursday Market (Dammam) | OSM pin | 1.8 km / 450 m from the old pin |
| Al-Fihani House, Darin (Dammam) | removed | not in OSM, no official page |

Restaurant, café and hotel decisions (81) are listed with their evidence in `data/seed/location_overrides.json`
and in the `decision` column of `data/raw/location_report.csv`.

## Third source: Google Maps (November 2026)

`python -m collect.google_maps_serp` compared our Abha and Taif places with Google Maps (through SerpApi,
26 searches). A place is matched when the names agree (words every place shares, like "restaurant" or the city,
are ignored) and the pins are within 1.5 km. A person checked every match, conflict and nearby pair;
the decisions and their reasons are in `data/seed/google_maps_review.json`.

- 21 of our places matched, among them Zurna, Giorno, Joy Venue, Warwick Taif and Al-Kaaki Palace. They now
  carry Google's pin, rating, review count, opening hours and photo.
- **Braira Hotel (Abha)**: Google's pin has the same latitude as the Visit Saudi pin but a longitude 16 km
  further east, in the hotel's district. The Visit Saudi longitude was wrong; Google's pin is used.
- 4 automatic matches were wrong and rejected (Fog Coffee vs. the Fog Walkway, Meteora vs. Meshraq,
  Ramaj Hotel vs. a restaurant of the same name, Lavender vs. Vender Hotel). Two places Google lists under
  another name were matched by hand (W Suites, Kinda).

### Riyadh, Makkah, Madinah, Dammam, Khobar (65 searches)

Compared against the pins the site really uses (after the decisions above), Google agrees with our hotel and
landmark pins: 43 places matched automatically, almost all within 100 m (for example Kempinski Al Othman 30 m, Mövenpick
Al Khobar 20 m, Novotel Dammam Business Park 30 m, Al Kiswah Towers 50 m). That confirms the OSM-based fixes.

- **Two Dammam hotels restored**: Park Inn by Radisson Dammam and Braira Al Dammam had been removed because
  OpenStreetMap had no match. Google lists both under the same name inside the city, so they are back with
  Google's pin (`location_overrides.json`).
- 3 automatic matches rejected (Bujairi Terrace vs. the heritage park next to it, Tahlia Street vs. a café on
  it, Al Baik vs. a nearby restaurant). Chains with many branches (Al Romansiah, Barn's, dr.CAFE) are not
  matched by name alone.

### Jeddah (13 searches)

Jeddah's restaurants, cafés and hotels come from OpenStreetMap, so they were compared as they are. 26 matched
(13 hotels, among them Park Hyatt, Shangri-La, Waldorf Astoria Qasr Al Sharq and Rosewood, all within 50 m),
including one matched by hand (OSM's "Speciality coffee Talent" is Google's "Talent Cafe", 4 m apart). Two
automatic matches were rejected (The Waterfront Kitchen vs. the waterfront harbour, Juffreys vs. Overdose).

### Photos for places still without one (120 searches)

`python -m collect.google_maps_serp --fill attractions|hotels|jeddah-food` searched each attraction and hotel
that still had no photo by its own name near its own pin (one search each), and Jeddah's restaurants and cafés
by area. A result is used only when the names agree and it is within 3 km (attractions), 1 km (hotels) or
300 m (restaurants); only its photo, rating and hours are taken, never its pin. 9 wrong results were rejected
by hand (`reject_fill` in `data/seed/google_maps_review.json`), for example a physiotherapy centre called
"Sahab" and a bird market for Qatif's Thursday market. Attractions without a photo went from 54 to 15,
hotels from 49 to 22. Chains (Al Baik, Kudu, Al Romansiah and others) are left without a branch photo on purpose.

Update, December 2026: these Google photo links stopped working (Google returns "403 Forbidden" for them after a
few weeks), so the site no longer uses them. Places now show a free Wikimedia Commons photo where one exists and
a placeholder with an icon of their kind otherwise. `collect/wiki_photos.py` takes a photo either from the
attraction's Wikidata ID or from a Wikipedia article whose title matches the place's name and whose pin is close
to ours (1 km for attractions, 400 m for hotels, 200 m for restaurants). Every such match is listed in
`data/raw/wiki_matches.json` and was checked by hand. This gives 21 places a photo.

## Still open

- 45 Abha/Taif places and one Dammam museum rest on a single source (the official Visit Saudi pin), because
  OpenStreetMap is thin there. They are marked `visit saudi` in the report's `pin_source` column.
- The Google Places check (`collect/google_places.py`) can be run later as a third source once a key is available.
