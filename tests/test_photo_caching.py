"""Photos load fast: stable links for listing photos and logos, which the device may cache."""

from __future__ import annotations

import time

from app.integrations import registry
from app.integrations.storage import LocalStorage, stable_expiry


def test_stable_expiry_is_shared_by_a_window_and_never_too_soon():
    day = 86400
    start = 1_800_000_000 - (1_800_000_000 % day)
    assert stable_expiry(day, start) == stable_expiry(day, start + day - 1)
    assert stable_expiry(day, start + day) == stable_expiry(day, start) + day
    for now in (start, start + 1, start + day - 1):
        assert stable_expiry(day, now) - now > day


def test_local_links_repeat_only_when_stable(tmp_path):
    storage = LocalStorage(str(tmp_path), "secret")
    assert storage.url("listings/a/1.jpg", 86400, stable=True) == storage.url(
        "listings/a/1.jpg", 86400, stable=True
    )
    expires = int(
        storage.url("listings/a/1.jpg", 86400, stable=True).split("expires=")[1].split("&")[0]
    )
    assert expires - time.time() > 86400


def test_photos_and_logos_may_be_cached_but_private_files_may_not(client):
    storage = registry.get_storage()
    storage.put("listings/x/photo.jpg", b"\xff\xd8\xff\xe0jpeg", "image/jpeg")
    storage.put("users/x/logo-1.png", b"\x89PNG\r\n\x1a\npng", "image/png")
    storage.put("kyc/x/s/id-1.pdf", b"%PDF-1.4", "application/pdf")

    for key in ("listings/x/photo.jpg", "users/x/logo-1.png"):
        served = client.get(storage.url(key, 86400, stable=True))
        assert served.status_code == 200
        cache = served.headers["cache-control"]
        assert cache.startswith("private, max-age=") and "immutable" in cache
        assert int(cache.split("max-age=")[1].split(",")[0]) > 86400 - 60

    kyc = client.get(storage.url("kyc/x/s/id-1.pdf"))
    assert kyc.status_code == 200 and kyc.headers["cache-control"] == "no-store"


def test_listing_photo_links_from_the_api_do_not_change_between_requests(client, db):
    from app.modules.catalog.models import ListingImage  # noqa: PLC0415
    from app.modules.catalog.service import image_url  # noqa: PLC0415

    image = ListingImage(storage_key="listings/y/1.jpg", sha256="0" * 64, position=0)
    assert image_url(image) == image_url(image)
