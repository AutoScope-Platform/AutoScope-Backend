"""Listing photos get a card-size thumbnail, and old photos can be backfilled."""

from __future__ import annotations

import io

from PIL import Image

from app.core.thumbnails import THUMB_MAX_SIDE, make_thumbnail
from app.integrations import registry
from app.modules.catalog import service
from app.modules.catalog.models import ListingImage
from tests.factories import auth_headers
from tests.test_catalog import _listing, dealer  # noqa: F401  (dealer is a fixture)

API = "/api/v1"


def _jpeg(width: int, height: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), (200, 40, 40)).save(out, "JPEG", quality=95)
    return out.getvalue()


def _png_with_alpha(width: int, height: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGBA", (width, height), (0, 0, 255, 120)).save(out, "PNG")
    return out.getvalue()


def test_thumbnails_are_small_jpegs_that_keep_the_shape():
    thumb = make_thumbnail(_jpeg(3000, 2000))
    assert thumb is not None and thumb[:3] == b"\xff\xd8\xff"
    with Image.open(io.BytesIO(thumb)) as image:
        assert image.size == (THUMB_MAX_SIDE, round(THUMB_MAX_SIDE * 2 / 3))
    transparent = make_thumbnail(_png_with_alpha(800, 800))
    assert transparent is not None and transparent[:3] == b"\xff\xd8\xff"


def test_small_photos_are_not_enlarged_and_junk_is_refused():
    with Image.open(io.BytesIO(make_thumbnail(_jpeg(300, 200)))) as image:
        assert image.size == (300, 200)
    assert make_thumbnail(b"not an image") is None


def test_uploads_get_a_thumbnail_link(client, db, dealer):  # noqa: F811
    listing = _listing(client, dealer)
    response = client.post(
        f"{API}/listings/{listing['id']}/images",
        files={"file": ("car.jpg", _jpeg(2400, 1600), "image/jpeg")},
        headers=auth_headers(dealer),
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["thumb_url"] != body["url"]
    full, thumb = client.get(body["url"]), client.get(body["thumb_url"])
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/jpeg"
    assert len(thumb.content) < len(full.content)
    image = db.get(ListingImage, body["id"])
    service.delete_image(db, dealer, image.listing_id, image.id)
    try:
        registry.get_storage().get(image.thumb_key)
        raise AssertionError("thumbnail should be deleted with the photo")
    except FileNotFoundError:
        pass


def test_backfill_makes_missing_thumbnails_once(client, db, dealer):  # noqa: F811
    dealer_listing = db.get(service.Listing, _listing(client, dealer)["id"])
    storage = registry.get_storage()
    key = f"listings/{dealer_listing.id}/old.jpg"
    storage.put(key, _jpeg(2000, 1500), "image/jpeg")
    broken = f"listings/{dealer_listing.id}/broken.jpg"
    storage.put(broken, b"\xff\xd8\xff not really", "image/jpeg")
    old = ListingImage(listing_id=dealer_listing.id, storage_key=key, sha256="a" * 64, position=5)
    bad = ListingImage(
        listing_id=dealer_listing.id, storage_key=broken, sha256="b" * 64, position=6
    )
    db.add_all([old, bad])
    db.commit()

    assert service.backfill_thumbnails(db) >= 1
    db.refresh(old)
    db.refresh(bad)
    assert old.thumb_key and old.thumb_key.endswith("-thumb.jpg")
    assert len(storage.get(old.thumb_key)) < len(storage.get(key))
    assert bad.thumb_key == broken  # unreadable: the card shows the original
    assert service.thumb_url(bad) == service.image_url(bad)
    assert service.backfill_thumbnails(db) == 0
