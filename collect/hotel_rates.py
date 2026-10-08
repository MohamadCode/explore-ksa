"""
Hotel price providers.

The planner asks a provider for a nightly price. Two implementations:

1. EstimateProvider      – uses the tier estimate stored in the DB (works offline, default).
2. BookingDemandProvider – live prices from the Booking.com Demand API.

Booking.com's Demand API is only available to approved Booking.com affiliate
partners: you need an API token and an X-Affiliate-Id, and there is a sandbox
for testing. Until the team has those credentials, the app uses the estimates.
This adapter is written against the public docs but has NOT been run against
the live API — expect to adjust field names on first real call.
Docs: https://developers.booking.com/demand/docs/accommodations/accommodation-quick-guide
"""
from __future__ import annotations

import json
import os
import urllib.request


class EstimateProvider:
    name = "estimate"

    def nightly_rate(self, hotel: dict, checkin: str | None = None, checkout: str | None = None,
                     adults: int = 2) -> tuple[float, str]:
        return float(hotel["price_per_night"]), hotel.get("price_source") or "estimate"


class BookingDemandProvider:
    """Needs BOOKING_API_TOKEN, BOOKING_AFFILIATE_ID, and each hotel's Booking.com accommodation id
    (store it in a `booking_id` column once you map hotels → Booking properties)."""
    name = "booking"

    def __init__(self):
        self.token = os.environ["BOOKING_API_TOKEN"]
        self.affiliate = os.environ["BOOKING_AFFILIATE_ID"]
        sandbox = os.environ.get("BOOKING_SANDBOX", "1") == "1"
        self.base = ("https://demandapi-sandbox.booking.com/3.1" if sandbox
                     else "https://demandapi.booking.com/3.1")
        self.fallback = EstimateProvider()

    def nightly_rate(self, hotel, checkin=None, checkout=None, adults=2):
        if not (hotel.get("booking_id") and checkin and checkout):
            return self.fallback.nightly_rate(hotel)
        body = {
            "booker": {"platform": "desktop", "country": "sa"},
            "accommodations": [int(hotel["booking_id"])],
            "checkin": checkin, "checkout": checkout,
            "guests": {"number_of_rooms": 1, "number_of_adults": adults},
            "currency": "SAR",
        }
        req = urllib.request.Request(self.base + "/accommodations/search", data=json.dumps(body).encode(),
                                     method="POST", headers={
                                         "Authorization": f"Bearer {self.token}",
                                         "X-Affiliate-Id": self.affiliate,
                                         "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                data = json.loads(r.read().decode()).get("data", [])
            price = (data[0].get("price") or {}) if data else {}
            total = price.get("book") or price.get("total")
            if total:
                from datetime import date
                nights = max(1, (date.fromisoformat(checkout) - date.fromisoformat(checkin)).days)
                return float(total) / nights, "booking.com"
        except Exception:
            pass  # Booking down or unmapped → never crash the planner (NFR: safety)
        return self.fallback.nightly_rate(hotel)


def get_provider():
    if os.environ.get("BOOKING_API_TOKEN") and os.environ.get("BOOKING_AFFILIATE_ID"):
        return BookingDemandProvider()
    return EstimateProvider()
