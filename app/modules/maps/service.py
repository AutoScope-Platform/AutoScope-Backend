"""Driving directions from Google's Routes API, asked from the server.

The app sends two points and gets back the road shape (an encoded polyline), the distance and
the drive time. The Google key lives only here, so app builds need no key or certificate for
directions, and answers are cached briefly so the same trip isn't paid for twice.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import httpx

from app.core.config import get_settings
from app.core.errors import ServiceUnavailable, UnprocessableEntity

ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
FIELDS = "routes.distanceMeters,routes.duration,routes.polyline.encodedPolyline"
CACHE_SECONDS = 300
CACHE_MAX = 2000


@dataclass(frozen=True)
class Route:
    polyline: str
    distance_m: int
    duration_s: int


_cache: dict[tuple[float, float, float, float], tuple[float, Route]] = {}


def _key(a_lat: float, a_lng: float, b_lat: float, b_lng: float) -> tuple[float, ...]:
    # ~100 m grid: nearby requests for the same trip share an answer.
    return (round(a_lat, 3), round(a_lng, 3), round(b_lat, 3), round(b_lng, 3))


def _reason(status: int, text: str) -> str:
    low = text.lower()
    if "service_disabled" in low or "has not been used" in low:
        return "the Routes API isn't turned on for the server key's project"
    if "api_key_service_blocked" in low:
        return "the server key isn't allowed to use the Routes API"
    if "ip" in low and ("blocked" in low or "not authorized" in low):
        return "the server key doesn't allow this server's IP address"
    if "api_key_invalid" in low or "api key not valid" in low:
        return "the server key isn't valid"
    if "billing" in low:
        return "billing isn't set up on the Google Cloud project"
    return f"Google answered {status}"


def driving_route(
    a_lat: float, a_lng: float, b_lat: float, b_lng: float, client: httpx.Client | None = None
) -> Route:
    key = get_settings().google_routes_api_key
    if not key:
        raise ServiceUnavailable(
            "Directions aren't set up on the server yet.", code="directions_unavailable"
        )
    cache_key = _key(a_lat, a_lng, b_lat, b_lng)
    hit = _cache.get(cache_key)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]

    def point(lat: float, lng: float) -> dict:
        return {"location": {"latLng": {"latitude": lat, "longitude": lng}}}

    body = {
        "origin": point(a_lat, a_lng),
        "destination": point(b_lat, b_lng),
        "travelMode": "DRIVE",
        "routingPreference": "TRAFFIC_AWARE",
    }
    headers = {"X-Goog-Api-Key": key, "X-Goog-FieldMask": FIELDS}
    http = client or httpx.Client(timeout=10)
    try:
        response = http.post(ROUTES_URL, json=body, headers=headers)
    except httpx.HTTPError as exc:
        raise ServiceUnavailable(
            "Couldn't reach Google for directions.", code="directions_unavailable"
        ) from exc
    finally:
        if client is None:
            http.close()
    if response.status_code >= 400:
        raise ServiceUnavailable(
            f"No directions: {_reason(response.status_code, response.text)}.",
            code="directions_unavailable",
        )
    routes = (response.json() or {}).get("routes") or []
    first = routes[0] if routes else {}
    encoded = (first.get("polyline") or {}).get("encodedPolyline")
    if not encoded:
        raise UnprocessableEntity("No road route was found to this place.", code="no_route")
    route = Route(
        polyline=encoded,
        distance_m=int(first.get("distanceMeters") or 0),
        duration_s=int(str(first.get("duration") or "0s").rstrip("s") or 0),
    )
    if len(_cache) >= CACHE_MAX:
        _cache.clear()
    _cache[cache_key] = (time.monotonic(), route)
    return route
