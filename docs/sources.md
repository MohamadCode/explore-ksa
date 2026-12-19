# Data sources · مصادر البيانات

## العربية

- **وزارة السياحة — تقرير الضيافة للنصف الأول 2026**: متوسط سعر الليلة في الفنادق والشقق المخدومة لكل مدينة، ويظهر بجانب تقديرنا في لوحة مقارنة الفنادق. [التقرير (PDF)](https://cdn.mt.gov.sa/mtweb/prod/uploads/202608_H1_Hospitality_Report_AR_5d75d2a4cd.pdf) · [السياحة في أرقام](https://mt.gov.sa/ar/tourism-in-numbers). التقرير لا يفصل الخبر، فنعرض لها رقم الدمام مع ملاحظة.
- **Visit Saudi (الهيئة السعودية للسياحة)**: الصفحة الرسمية لكل معلم لها صفحة في الموقع، ومنها أماكن أبها والطائف ومواقعها على الخريطة. كل رابط في الموقع فُتح وتأكدنا أنه يعمل بالعربية والإنجليزية (`data/raw/visitsaudi_pages.json`).
- **OpenStreetMap (رخصة ODbL)**: الخرائط ومواقع المطاعم والمقاهي والفنادق، والتحقق من مواقع الأماكن. © OpenStreetMap contributors. تُعرض الخريطة من خدمة [OpenFreeMap](https://openfreemap.org) وتُرسم بمكتبة [MapLibre GL JS](https://maplibre.org).
- **Wikimedia Commons**: صور المعالم برخص حرة، ويظهر اسم المصوّر والرخصة تحت كل صورة.
- **خرائط Google (عبر SerpApi)**: بديل مؤقت لواجهة Google Places الرسمية التي تحتاج حساب Google Cloud لم نحصل عليه في الوقت. أضفنا منها حتى 55 مطعمًا ومقهى و20 فندقًا في كل مدينة (تقييم 4.0 فأعلى، و50 مراجعة على الأقل، وما زالت تعمل، وداخل المدينة)، وأعطينا الأماكن المطابقة عندنا تقييمها وساعات عملها وصورتها. يظهر "خرائط Google" بجانب كل تقييم وتحت كل صورة. جُمعت في نوفمبر 2026 (`data/raw/google_maps_cache.json`).
- **مواعيد الفعاليات**: من الجهة المنظمة أو من خبر ينقل إعلانها، والرابط محفوظ مع كل موعد (`dates_source_url`). التذاكر: webook أو الموقع الرسمي للفعالية.

## English

- **Ministry of Tourism — Hospitality Report H1 2026**: average nightly rate for hotels and serviced apartments in each city, shown next to our estimate in the hotel comparison panel. [Report (PDF)](https://cdn.mt.gov.sa/mtweb/prod/uploads/202608_H1_Hospitality_Report_AR_5d75d2a4cd.pdf) · [Tourism in numbers](https://mt.gov.sa/ar/tourism-in-numbers). The report has no separate figure for Khobar, so Khobar shows Dammam's, with a note.
- **Visit Saudi (Saudi Tourism Authority)**: the official page of every attraction that has one, and the places and map pins for Abha and Taif. Every link was opened and checked in Arabic and English (`data/raw/visitsaudi_pages.json`).
- **OpenStreetMap (ODbL)**: the street map, restaurant, café and hotel locations, and the location checks. © OpenStreetMap contributors. The map itself is served as vector tiles by [OpenFreeMap](https://openfreemap.org) (OpenMapTiles schema, no API key) and drawn with [MapLibre GL JS](https://maplibre.org).
- **Wikimedia Commons**: freely licensed photos, with photographer and licence under each one.
- **Google Maps (via SerpApi)**: a stand-in for the official Google Places API, which needs a Google Cloud account we could not get in time. It adds up to 55 restaurants and cafés and 20 hotels to every city (rated 4.0 or more, at least 50 reviews, still open, inside the city), and gives matched places of ours their rating and opening hours, credited to Google Maps on the site. Its photo links stopped working in December 2026 (Google only serves them for a few weeks), so the site no longer shows Google photos. Collected in November 2026 (`data/raw/google_maps_cache.json`).
- **Event dates**: from the organiser or a news report of its announcement; the link is stored with each date (`dates_source_url`). Tickets: webook or the event's official site.

## Attractions still without an official page

These have no page on Visit Saudi, so `source_url` is empty (never guessed). They need a source from the Ministry of Culture / Heritage Commission or the venue itself:

| City | Attraction |
|---|---|
| Jeddah | Jeddah Open-Air Sculpture Museum, Jeddah Flagpole, Stars Avenue Mall, Al Andalus Mall |
| Riyadh | Justice Square & Qasr Al-Hukm, Salam Park, Tahlia Street |
| Makkah | Jabal Thawr, Jabal al-Rahmah (Arafat), Muzdalifah |
| Madinah | Al-Baqi Cemetery, Hejaz Railway Museum, Quba Walkway, The Seven Mosques |
| Dammam | Dammam Corniche, Tarut Castle, Al-Fihani House (Darin), Qatif Thursday Market |
| Khobar | Khobar Water Tower, Mall of Dhahran, Half Moon Beach |

Run `python -m collect.visitsaudi --check` to re-open every source link.
