"""The demo seed must keep working as the models evolve (it is what the demo runs on)."""

from __future__ import annotations

from sqlalchemy import func, select

from app import seed
from app.core.config import get_settings
from app.modules.booking.models import MechanicAvailability
from app.modules.catalog.models import Listing, ListingStatus, ListingType
from app.modules.haulage.models import HaulageJob, ProviderLocation
from app.modules.identity.models import User
from app.modules.insurance.models import Claim, Policy
from app.modules.messaging.models import Message
from app.modules.notifications.models import Notification
from app.modules.payments.models import Transaction
from app.modules.reviews.models import Review

COUNTED = (User, Listing, Transaction, HaulageJob, Policy, Claim, Message, Notification, Review)


def _counts(db) -> dict[str, int]:
    return {m.__name__: db.scalar(select(func.count()).select_from(m)) or 0 for m in COUNTED}


def test_seed_builds_a_lived_in_demo_and_is_repeatable(db):
    seed.run(db)
    first = _counts(db)
    seed.run(db)  # second run adds nothing
    assert _counts(db) == first

    # Every kind of thing a tester opens in the app exists.
    assert first["User"] >= 30
    assert first["Transaction"] >= 40
    assert first["HaulageJob"] >= 5 and first["Policy"] >= 4 and first["Claim"] >= 4
    assert first["Message"] >= 20 and first["Review"] >= 5 and first["Notification"] >= 50

    def live(type_: ListingType) -> list[Listing]:
        return list(
            db.scalars(
                select(Listing).where(Listing.type == type_, Listing.status == ListingStatus.LIVE)
            )
        )

    assert len(live(ListingType.VEHICLE)) >= 20
    assert len(live(ListingType.PART)) >= 35
    assert len(live(ListingType.MECHANIC_SERVICE)) >= 10
    assert len(live(ListingType.INSURANCE_PRODUCT)) >= 5

    # Live listings look real: a map location and no fraud warnings (one pending listing carries
    # a deliberate one for the admin queue). Many have a photo; the rest show the app's
    # placeholder, so the empty state gets tested too.
    for type_ in (ListingType.VEHICLE, ListingType.PART, ListingType.MECHANIC_SERVICE):
        listings = live(type_)
        assert sum(1 for listing in listings if listing.images) * 3 > len(listings), type_
        for listing in listings:
            assert listing.location is not None, listing.title
            assert not listing.fraud_signals, (listing.title, listing.fraud_signals)
    pending = list(db.scalars(select(Listing).where(Listing.status == ListingStatus.PENDING)))
    assert any("contact_details" in (p.fraud_signals or []) for p in pending)

    # No two listings share a photo (identical photos raise a fraud signal across sellers).
    hashes = [i.sha256 for listing in db.scalars(select(Listing)) for i in listing.images]
    assert len(hashes) == len(set(hashes))

    # Mechanics offering services have working hours, so booking slots appear.
    mechanics = {s.seller_id for s in live(ListingType.MECHANIC_SERVICE)}
    with_hours = set(db.scalars(select(MechanicAvailability.mechanic_id).distinct()))
    assert mechanics <= with_hours

    # Tow companies are online somewhere, or dispatch would find nobody.
    online = select(func.count()).select_from(ProviderLocation).where(ProviderLocation.available)
    assert (db.scalar(online) or 0) >= 1

    # Every demo account signs in with the fixed test code, even once real e-mail is on.
    domains = {d.strip() for d in get_settings().otp_test_email_domains.split(",")}
    for email in db.scalars(select(User.email)):
        assert email.rsplit("@", 1)[1] in domains, email
