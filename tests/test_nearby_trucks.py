"""Public "tow trucks near me": who could take a job now, with approximate positions."""

from __future__ import annotations

from datetime import timedelta

from app.core.db import utcnow
from app.core.permissions import Role
from app.core.ratelimit import reset_counters
from app.modules.haulage.models import ProviderLocation
from app.modules.identity.models import AccountStatus, KycStatus
from tests.factories import auth_headers, make_user
from tests.test_haulage import VI, _offers, _pay, _provider, _request

API = "/api/v1"
# Far from every other test's trucks (Kano), so only this test's trucks are near.
KANO = (12.0022, 8.5920)


def _near(client, lat=KANO[0], lng=KANO[1], **params):
    response = client.get(f"{API}/haulage/nearby", params={"lat": lat, "lng": lng, **params})
    assert response.status_code == 200, response.text
    return response.json()["items"]


def test_lists_free_verified_trucks_nearest_first_without_signing_in(client, db):
    near = _provider(client, db, KANO[0] + 0.0123, KANO[1] + 0.0047)
    far = _provider(client, db, KANO[0] + 0.15, KANO[1])
    _provider(client, db, KANO[0] + 0.01, KANO[1], available=False)  # offline
    _provider(client, db, KANO[0] + 0.01, KANO[1], kyc=KycStatus.PENDING)  # not verified
    suspended = _provider(client, db, KANO[0] + 0.01, KANO[1])
    suspended.status = AccountStatus.SUSPENDED
    db.commit()

    items = _near(client)
    assert [i["provider_id"] for i in items] == [str(near.id), str(far.id)]
    first = items[0]
    assert first["name"] and 1.0 < first["distance_km"] < 2.0
    # Rounded to 2 decimals (about 1 km), never the exact position.
    assert first["latitude"] == round(KANO[0] + 0.0123, 2)
    assert first["longitude"] == round(KANO[1] + 0.0047, 2)

    assert [i["provider_id"] for i in _near(client, radius_km=5)] == [str(near.id)]


def test_quiet_and_busy_trucks_are_left_out(client, db):
    quiet = _provider(client, db, KANO[0] + 0.01, KANO[1])
    location = db.get(ProviderLocation, quiet.id)
    location.updated_at = utcnow() - timedelta(hours=2)
    db.commit()
    assert _near(client) == []

    # A truck on a job (Lagos, where the test job's pickup is) is not offered as free.
    busy = _provider(client, db, VI["latitude"] + 0.001, VI["longitude"])
    customer = make_user(db, Role.VEHICLE_OWNER)
    job = _request(client, customer)
    _pay(client, customer, job)
    offer = _offers(client, busy)[0]
    accepted = client.post(
        f"{API}/haulage/offers/{offer['offer_id']}/accept", headers=auth_headers(busy)
    )
    assert accepted.status_code == 200
    ids = [i["provider_id"] for i in _near(client, VI["latitude"], VI["longitude"], radius_km=2)]
    assert str(busy.id) not in ids


def test_bad_input_and_rate_limit(client, monkeypatch):
    assert client.get(f"{API}/haulage/nearby", params={"lat": 95, "lng": 3}).status_code == 422
    too_wide = {"lat": 6.5, "lng": 3.4, "radius_km": 500}
    assert client.get(f"{API}/haulage/nearby", params=too_wide).status_code == 422

    from app.core.config import get_settings  # noqa: PLC0415

    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    get_settings.cache_clear()
    reset_counters()
    try:
        codes = [
            client.get(f"{API}/haulage/nearby", params={"lat": 6.5, "lng": 3.4}).status_code
            for _ in range(61)
        ]
        assert codes[:60] == [200] * 60 and codes[60] == 429
    finally:
        monkeypatch.delenv("RATE_LIMIT_ENABLED")
        get_settings.cache_clear()
        reset_counters()


def test_companies_that_quote_on_moves_are_marked_as_haulage(client, db):
    from tests.test_haulage_moves import _post, _quote

    tow_only = _provider(client, db, KANO[0] + 0.01, KANO[1])
    hauler = _provider(client, db, KANO[0] + 0.02, KANO[1])
    customer = make_user(db, Role.VEHICLE_OWNER)
    move = _post(client, customer)
    _quote(client, hauler, move["id"], 50_000)

    kinds = {i["provider_id"]: i["haulage"] for i in _near(client)}
    assert kinds == {str(tow_only.id): False, str(hauler.id): True}
