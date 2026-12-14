"""Profile photos and business logos: upload, replace, remove, and where vendors appear."""

from __future__ import annotations

import pytest

from app.core.permissions import Role
from app.integrations import registry
from app.modules.identity.models import KycStatus
from tests.factories import PASSWORD, auth_headers, make_user

API = "/api/v1"
PNG = b"\x89PNG\r\n\x1a\n" + b"logo-bytes" * 20
JPEG = b"\xff\xd8\xff\xe0" + b"photo-bytes" * 20


def _upload(client, user, kind, data, name="pic.png"):
    return client.put(
        f"{API}/me/{kind}", headers=auth_headers(user), files={"file": (name, data, "image/png")}
    )


@pytest.fixture
def dealer(db):
    return make_user(db, Role.DEALER, kyc=KycStatus.APPROVED, business_name="Lekki Autos")


def test_upload_replace_and_remove_a_profile_photo(client, db):
    user = make_user(db)
    assert client.get(f"{API}/me", headers=auth_headers(user)).json()["photo_url"] is None

    first = _upload(client, user, "photo", JPEG)
    assert first.status_code == 200, first.text
    url = first.json()["photo_url"]
    served = client.get(url)  # the time-limited link works, and says it is an image
    assert served.content == JPEG and served.headers["content-type"] == "image/jpeg"

    db.refresh(user)
    old_key = user.photo_key
    assert _upload(client, user, "photo", PNG).status_code == 200
    db.refresh(user)
    assert user.photo_key != old_key
    with pytest.raises(FileNotFoundError):  # the replaced file is deleted
        registry.get_storage().get(old_key)

    removed = client.delete(f"{API}/me/photo", headers=auth_headers(user))
    assert removed.status_code == 200 and removed.json()["photo_url"] is None


def test_pictures_must_be_images_and_logos_need_a_business(client, db, dealer):
    owner = make_user(db)
    bad = _upload(client, owner, "photo", b"%PDF-1.7 not a picture", name="x.pdf")
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_file_type"
    big = _upload(client, owner, "photo", PNG + b"0" * (5 * 1024 * 1024))
    assert big.status_code == 400 and big.json()["error"]["code"] == "file_too_large"
    no_logo = _upload(client, owner, "logo", PNG)
    assert no_logo.status_code == 403 and no_logo.json()["error"]["code"] == "not_a_business"
    assert _upload(client, dealer, "logo", PNG).json()["logo_url"]


def test_vendor_logo_shows_on_listings_and_mechanics(client, db, dealer):
    admin = make_user(db, Role.ADMIN)
    _upload(client, dealer, "logo", PNG)
    created = client.post(
        f"{API}/listings",
        headers=auth_headers(dealer),
        json={
            "type": "vehicle",
            "title": "2018 Toyota Camry",
            "price_minor": 9_800_000_00,
            "attributes": {"make": "Toyota", "model": "Camry", "year": 2018, "mileage_km": 64000},
        },
    ).json()
    client.post(
        f"{API}/admin/listings/{created['id']}/decision",
        json={"approve": True},
        headers=auth_headers(admin),
    )
    listing = client.get(f"{API}/listings/{created['id']}").json()
    logo = client.get(listing["seller"]["logo_url"])
    assert logo.content == PNG and logo.headers["content-type"] == "image/png"

    # A mechanic without a logo falls back to the profile photo.
    mech = make_user(db, Role.MECHANIC, kyc=KycStatus.APPROVED, business_name="Ola Motors")
    _upload(client, mech, "photo", JPEG)
    service = client.post(
        f"{API}/listings",
        headers=auth_headers(mech),
        json={"type": "mechanic_service", "title": "Full service", "price_minor": 45_000_00,
              "attributes": {"category": "servicing", "duration_minutes": 60}},
    ).json()  # fmt: skip
    client.post(
        f"{API}/admin/listings/{service['id']}/decision",
        json={"approve": True},
        headers=auth_headers(admin),
    )
    found = client.get(f"{API}/mechanics").json()["items"][0]
    assert client.get(found["logo_url"]).content == JPEG


def test_erasure_deletes_the_pictures(client, db, dealer):
    _upload(client, dealer, "photo", JPEG)
    _upload(client, dealer, "logo", PNG)
    db.refresh(dealer)
    keys = [dealer.photo_key, dealer.logo_key]
    r = client.request(
        "DELETE", f"{API}/me", headers=auth_headers(dealer), json={"password": PASSWORD}
    )
    assert r.status_code == 204
    db.refresh(dealer)
    assert dealer.photo_key is None and dealer.logo_key is None
    for key in keys:
        with pytest.raises(FileNotFoundError):
            registry.get_storage().get(key)
