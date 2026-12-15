"""Demo data for local development and the staging demo.   Run: `make seed`

Builds a small, believable AutoScope in Lagos, Abuja and Port Harcourt: staff, dealers,
parts sellers, mechanics, tow companies and insurers with photos, prices and working hours,
customers with garages and service history, and a few weeks of history in every state
(orders, bookings, tows, insurance applications, policies and claims, chats, reviews,
a dispute, wallets and payouts). See docs/VM_STAGING.md for the accounts and what exists.

It goes through the real service functions, so ledger rows, escrow, notifications and
audit records are genuine, then moves each step back in time so the history reads
naturally ("delivered 12 days ago").

Safe to run again: people, settings and listings are looked up before they are created,
and each story records a marker when it is done, so a second run adds nothing. It never
deletes anything. It refuses to run in production because every demo account shares the
published password below, and it never sends SMS, e-mail or push or charges a card,
whatever drivers are configured.

Package layout: data.py (the people, places, listings and prices), build.py (accounts,
settings and listings), stories.py (the history), helpers.py (time travel, run-once
markers, quiet drivers). Photos and logos live in app/seed_assets (see CREDITS.md there).
"""

from __future__ import annotations

import logging

from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.models  # noqa: F401  (registers every table, so time travel can see them all)
from app.core import db as db_module
from app.core.config import get_settings
from app.core.db import utcnow
from app.seed.build import build_catalogue
from app.seed.helpers import World, quiet_integrations
from app.seed.stories import run_stories

log = logging.getLogger("seed")

# Shared by every demo account. Published on purpose: this data never runs in production.
PASSWORD = "AutoScope#2026"


def run(db: Session) -> None:
    """Create (or complete) the demo data. Commits as it goes."""
    world = World(db=db, now=utcnow())
    with quiet_integrations():
        build_catalogue(world, PASSWORD)
        db.commit()
        run_stories(world)
        db.commit()


def summary(db: Session) -> dict[str, int]:
    from app.modules.catalog.models import Listing  # noqa: PLC0415
    from app.modules.identity.models import User  # noqa: PLC0415
    from app.modules.payments.models import Transaction  # noqa: PLC0415

    def count(model) -> int:
        return db.scalar(select(func.count()).select_from(model)) or 0

    return {"users": count(User), "listings": count(Listing), "transactions": count(Transaction)}


def main() -> None:
    settings = get_settings()
    if settings.env == "production":
        raise SystemExit("Refusing to seed demo data in production.")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    with db_module.new_session() as db:
        run(db)
        counts = ", ".join(f"{v} {k}" for k, v in summary(db).items())
    log.info("Demo data ready (%s). Accounts and the shared password: docs/VM_STAGING.md.", counts)
