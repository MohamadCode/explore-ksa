"""
Explore Kingdom of Saudi Arabia — demo server (Flask).
Report Fig. 5.1: API Gateway + AI Engine + City & Places DB.

Run:
    pip install -r requirements.txt
    python app.py                     # → http://localhost:5000  (and http://<this-computer's-IP>:5000 on the same Wi-Fi)

Optional keys (see .env.example): ANTHROPIC_API_KEY, SERPAPI_API_KEY (live hotel prices), GOOGLE_MAPS_API_KEY,
BOOKING_API_TOKEN/BOOKING_AFFILIATE_ID
"""
import os
import socket
import urllib.request
from pathlib import Path

from flask import Flask, Response, abort, jsonify, request, send_from_directory

from agent import llm
from agent.core import handle
from agent.data import get_store
from collect import live_prices
from collect.hotel_rates import get_provider

ROOT = Path(__file__).resolve().parent
app = Flask(__name__, static_folder=None)


def _load_env():
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


_load_env()


@app.get("/")
def index():
    return send_from_directory(ROOT / "static", "index.html")


@app.get("/robots.txt")
def robots():
    # Every crawler may read the site, including the link-preview bots (LinkedIn, WhatsApp, X, Slack).
    return Response("User-agent: *\nAllow: /\n", mimetype="text/plain")


@app.get("/static/<path:name>")
def static_files(name):
    return send_from_directory(ROOT / "static", name)


@app.get("/api/health")
def health():
    s = get_store()
    return jsonify({
        "ok": True,
        "llm": "claude" if llm.available() else "rules only (set ANTHROPIC_API_KEY)",
        "google_places": bool(os.environ.get("GOOGLE_MAPS_API_KEY")),
        "hotel_prices": get_provider().name,
        "live_hotel_prices": live_prices.available(),
        "counts": {"attractions": len(s.attractions), "hotels": len(s.hotels), "restaurants": len(s.restaurants)},
        "cities": {slug: {"attractions": len(v.attractions), "hotels": len(v.hotels), "restaurants": len(v.restaurants)}
                   for slug, v in ((c, s.for_city(c)) for c in s.cities)},
    })


@app.post("/api/agent")
def agent():
    body = request.get_json(silent=True) or {}
    message = (body.get("message") or "").strip()[:600]
    if not message and not body.get("intent"):
        return jsonify({"error": "اكتب طلبك أولًا"}), 400
    try:
        return jsonify(handle(message, adjustments=body.get("adjustments"), previous=body.get("previous"),
                              intent=body.get("intent"), city=body.get("city"),
                              lang=body.get("lang") or "ar"))
    except Exception as e:  # NFR: a failure must show a friendly message, never a crash page
        app.logger.exception(e)
        return jsonify({"error": "حدث خلل مؤقت في المساعد. حاول مرة أخرى بعد لحظات."}), 500


@app.get("/api/place/<pid>")
def place(pid):
    s = get_store()
    item = s.by_id.get(pid)
    if not item:
        abort(404)
    view = s.for_city(item["city"])
    near = [{"id": x["id"], "name": view.display_name(x), "kind": x.get("kind"), "km": d} for d, x in view.nearby(item, limit=8)]
    return jsonify({"place": {k: v for k, v in item.items() if k != "lat_lng"}, "nearby": near})


@app.get("/api/hotel-prices/<hid>")
def hotel_prices(hid):
    """Live prices from many booking sites for one hotel and stay (collect/live_prices.py).
    The SerpApi key stays on the server; without it the browser keeps the search links."""
    s = get_store()
    hotel = s.by_id.get(hid)
    if not hotel or hotel.get("kind") != "hotel":
        abort(404)
    a = request.args
    try:
        return jsonify(live_prices.live_prices(hotel, s.cities[hotel["city"]]["name_en"], a.get("check_in", ""),
                                               a.get("check_out", ""), a.get("adults", 2), a.get("lang", "en")))
    except live_prices.PriceError as e:
        return jsonify({"ok": False, "reason": e.reason}), e.status


@app.get("/api/photo/<path:photo_ref>")
def photo(photo_ref):
    """Proxy Google Place Photos so the API key never reaches the browser."""
    key = os.environ.get("GOOGLE_MAPS_API_KEY")
    if not key or not photo_ref.startswith("places/"):
        abort(404)
    from collect.google_places import photo_url
    try:
        with urllib.request.urlopen(photo_url(photo_ref, key), timeout=10) as r:
            return Response(r.read(), mimetype=r.headers.get("Content-Type", "image/jpeg"),
                            headers={"Cache-Control": "public, max-age=86400"})
    except Exception:
        abort(404)


def _lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return None


if __name__ == "__main__":
    get_store()  # fail fast if the DB is missing
    port = int(os.environ.get("PORT", 5000))
    ip = _lan_ip()
    print("\n  Explore Kingdom of Saudi Arabia")
    print(f"  ▸ On this computer:        http://localhost:{port}")
    if ip:
        print(f"  ▸ Colleagues on same Wi-Fi: http://{ip}:{port}")
    print("  (Ctrl+C to stop)\n")
    app.run(host="0.0.0.0", port=port, debug=False)
