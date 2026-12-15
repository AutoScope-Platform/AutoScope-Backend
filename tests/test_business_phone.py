"""Calling a business from the app: GET /users/{id}/phone."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.core.config import get_settings
from app.core.permissions import Role
from app.core.ratelimit import reset_counters
from app.modules.identity.models import AccountStatus
from tests.factories import auth_headers, make_user

URL = "/api/v1/users/{}/phone"


def test_signed_in_user_gets_a_business_number(client, db):
    dealer = make_user(db, Role.DEALER, business_name="Lekki Autos", phone="+2348031110001")
    buyer = make_user(db)
    db.commit()
    response = client.get(URL.format(dealer.id), headers=auth_headers(buyer))
    assert response.status_code == 200
    assert response.json() == {"phone": "+2348031110001"}


def test_signed_out_users_cannot_see_numbers(client, db):
    mechanic = make_user(db, Role.MECHANIC, phone="+2348031110002")
    db.commit()
    assert client.get(URL.format(mechanic.id)).status_code == 401


def test_a_customer_number_is_never_shared(client, db):
    customer = make_user(db, phone="+2348031110003")
    other = make_user(db)
    db.commit()
    response = client.get(URL.format(customer.id), headers=auth_headers(other))
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_business_without_a_number_says_so(client, db):
    insurer = make_user(db, Role.INSURER, email=f"{uuid.uuid4().hex[:8]}@insure.ng")
    insurer.phone = None
    buyer = make_user(db)
    db.commit()
    response = client.get(URL.format(insurer.id), headers=auth_headers(buyer))
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "no_phone"


def test_suspended_or_erased_businesses_and_unknown_ids_look_alike(client, db):
    suspended = make_user(db, Role.PARTS_PROVIDER, phone="+2348031110004")
    suspended.status = AccountStatus.SUSPENDED
    erased = make_user(db, Role.HAULAGE_PROVIDER, phone="+2348031110005")
    erased.erased_at = datetime.now(UTC)
    buyer = make_user(db)
    db.commit()
    for target in (suspended.id, erased.id, uuid.uuid4()):
        response = client.get(URL.format(target), headers=auth_headers(buyer))
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"


def test_lookups_are_rate_limited_per_user(client, db, monkeypatch):
    dealer = make_user(db, Role.DEALER, phone="+2348031110006")
    buyer = make_user(db)
    db.commit()
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    get_settings.cache_clear()
    reset_counters()
    try:
        codes = [
            client.get(URL.format(dealer.id), headers=auth_headers(buyer)).status_code
            for _ in range(31)
        ]
        assert codes[:30] == [200] * 30
        assert codes[30] == 429
    finally:
        monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")
        get_settings.cache_clear()
        reset_counters()
