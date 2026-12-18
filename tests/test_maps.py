"""Server-side driving directions (Google Routes API, mocked)."""

from __future__ import annotations

import httpx
import pytest

from app.core.config import get_settings
from app.modules.maps import service

API = "/api/v1"
Q = "from_lat=6.5244&from_lng=3.3792&to_lat=6.6018&to_lng=3.3515"


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("GOOGLE_ROUTES_API_KEY", "server-key")
    get_settings.cache_clear()
    service._cache.clear()
    yield
    get_settings.cache_clear()
    service._cache.clear()


def _google(monkeypatch, status, payload, seen=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json=payload)

    transport = httpx.MockTransport(handler)
    real = httpx.Client
    monkeypatch.setattr(service.httpx, "Client", lambda **kw: real(transport=transport))


def test_route_comes_from_google_with_the_server_key_and_is_cached(client, key, monkeypatch):
    seen = []
    payload = {
        "routes": [
            {"distanceMeters": 14210, "duration": "1745s", "polyline": {"encodedPolyline": "abc~d"}}
        ]
    }
    _google(monkeypatch, 200, payload, seen)
    r = client.get(f"{API}/maps/route?{Q}")
    assert r.status_code == 200, r.text
    assert r.json() == {"polyline": "abc~d", "distance_m": 14210, "duration_s": 1745}
    assert seen[0].headers["X-Goog-Api-Key"] == "server-key"
    client.get(f"{API}/maps/route?{Q}")
    assert len(seen) == 1  # second ask answered from the cache


def test_route_explains_google_errors(client, key, monkeypatch):
    _google(
        monkeypatch,
        403,
        {
            "error": {
                "status": "PERMISSION_DENIED",
                "message": "Routes API has not been used in project 1 before or it is disabled. SERVICE_DISABLED",
            }
        },
    )
    r = client.get(f"{API}/maps/route?{Q}")
    assert r.status_code == 503
    assert "isn't turned on" in r.json()["error"]["message"]


def test_route_without_key_or_road(client, monkeypatch, key):
    _google(monkeypatch, 200, {})
    assert client.get(f"{API}/maps/route?{Q}").json()["error"]["code"] == "no_route"
    monkeypatch.setenv("GOOGLE_ROUTES_API_KEY", "")
    get_settings.cache_clear()
    r = client.get(f"{API}/maps/route?from_lat=1&from_lng=1&to_lat=2&to_lng=2")
    assert r.status_code == 503 and r.json()["error"]["code"] == "directions_unavailable"
