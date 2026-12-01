"""Faux client Google pour tester sans réseau."""

from __future__ import annotations

import threading
from typing import Callable

from svcheck.models.exceptions import AddressNotFoundError
from svcheck.services.geo import offset_point
from svcheck.services.rate_limiter import RateLimiter

PARIS = (48.8566, 2.3522)


def ok(lat: float, lng: float, pano: str = "PANO", date: str = "2023-05") -> dict:
    return {"status": "OK", "location": {"lat": lat, "lng": lng}, "pano_id": pano, "date": date}


ZERO = {"status": "ZERO_RESULTS"}
THROTTLE = {"status": "OVER_QUERY_LIMIT"}


class FakeClient:
    """`responder(lat, lng, radius, outdoor, call_index)` → dict JSON."""

    def __init__(self, responder: Callable[..., dict], geocode: dict | None = None):
        self.responder = responder
        self.geocode = geocode or {}
        self.calls: list[tuple] = []
        self.sv_limiter = RateLimiter(0)
        self.geo_limiter = RateLimiter(0)
        self._lock = threading.Lock()

    def sv_metadata(self, lat, lng, radius, outdoor=True):
        with self._lock:
            idx = len(self.calls)
            self.calls.append((round(lat, 6), round(lng, 6), radius, outdoor))
        return self.responder(lat, lng, radius, outdoor, idx)

    def geocode_ban(self, address):
        return self.geocode.get(("ban", address))

    def geocode_google(self, address, attempts=3):
        res = self.geocode.get(("google", address))
        if res is None:
            raise AddressNotFoundError("adresse introuvable")
        return res


def near(lat: float, lng: float, meters: float, bearing: float = 90) -> tuple[float, float]:
    return offset_point(lat, lng, bearing, meters)
