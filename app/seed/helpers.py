"""Plumbing for the demo seed: the world being built, run-once markers, time travel and
the switches that keep a seed run from contacting anyone.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import Date, DateTime, case, event, or_, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.db import Base, utcnow
from app.core.idempotency import IdempotencyRecord
from app.integrations import mock, registry
from app.modules.catalog.models import Listing, Vehicle
from app.modules.identity.models import User
from app.modules.payments import service as payments
from app.modules.payments.models import PaymentMethod, Transaction

log = logging.getLogger("seed")
LAGOS = ZoneInfo("Africa/Lagos")
ASSETS = Path(__file__).resolve().parent.parent / "seed_assets"

# Marker rows live in the idempotency table under this scope: "this part of the demo was
# already built". They are invisible to app users and make every re-run skip finished work.
MARKER_SCOPE = "demo-seed"


# ======================================================================================
# The world being built
# ======================================================================================
@dataclass
class World:
    db: Session
    now: datetime  # when this run started; "N days ago" is measured from here
    users: dict[str, User] = field(default_factory=dict)
    listings: dict[str, Listing] = field(default_factory=dict)
    vehicles: dict[str, Vehicle] = field(default_factory=dict)

    def u(self, key: str) -> User:
        return self.users[key]

    def lst(self, key: str) -> Listing:
        return self.listings[key]

    def veh(self, key: str) -> Vehicle:
        return self.vehicles[key]

    @property
    def admin(self) -> User:
        return self.users["adaora"]

    @property
    def today(self) -> date:
        return self.now.astimezone(LAGOS).date()


def photo(name: str) -> bytes:
    return (ASSETS / "photos" / f"{name}.jpg").read_bytes()


def logo(name: str) -> bytes:
    return (ASSETS / "logos" / f"{name}.png").read_bytes()


# ======================================================================================
# Run-once markers
# ======================================================================================
def done(db: Session, key: str) -> bool:
    return (
        db.scalar(
            select(IdempotencyRecord.id).where(
                IdempotencyRecord.scope == MARKER_SCOPE, IdempotencyRecord.key == key
            )
        )
        is not None
    )


def mark_done(db: Session, owner: User, key: str) -> None:
    db.add(
        IdempotencyRecord(
            user_id=owner.id, scope=MARKER_SCOPE, key=key, request_hash="-",
            response={"seeded": True},
        )
    )  # fmt: skip
    db.commit()


# ======================================================================================
# Time travel
# ======================================================================================
# Activity happens through the real services, which stamp everything "now". To make the demo
# look lived-in, each step runs inside `back_in_time`: every timestamp written during the
# step is moved back to the moment the story says it happened. Only values written inside
# the window move (future appointment times and earlier rows are left alone).
_SKIP_TABLES = {
    "provider_locations",  # live presence must stay fresh or dispatch ignores the provider
    "idempotency_records",
    "otp_codes",
    "refresh_tokens",
    "webhook_events",
}


def _shiftable() -> list[tuple]:
    out = []
    for table in Base.metadata.sorted_tables:
        if table.name in _SKIP_TABLES:
            continue
        stamps = [c for c in table.columns if isinstance(c.type, DateTime)]
        dates = [c for c in table.columns if isinstance(c.type, Date) and not isinstance(c.type, DateTime)]  # fmt: skip
        created = table.columns.get("created_at")
        if stamps or (dates and created is not None):
            out.append((table, stamps, dates if created is not None else [], created))
    return out


_SHIFTABLE: list[tuple] | None = None


def when(world: World, days_ago: float, at: time | None = None) -> datetime:
    """The moment `days_ago` days before the run, optionally at a Lagos clock time."""
    moment = world.now - timedelta(days=days_ago)
    if at is not None:
        local = moment.astimezone(LAGOS)
        moment = datetime.combine(local.date(), at, tzinfo=LAGOS).astimezone(UTC)
        while moment > world.now - timedelta(minutes=5):  # "today at 6pm" before 6pm: yesterday
            moment -= timedelta(days=1)
    return moment


_WRITE = re.compile(r"^\s*(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+\"?(\w+)", re.I)


@contextmanager
def _tables_written() -> Iterator[set[str]]:
    """Collect the names of the tables written while the block runs (any session)."""
    seen: set[str] = set()

    def spy(conn, cursor, statement, parameters, context, executemany) -> None:
        match = _WRITE.match(statement)
        if match:
            seen.add(match.group(1))

    event.listen(Engine, "before_cursor_execute", spy)
    try:
        yield seen
    finally:
        event.remove(Engine, "before_cursor_execute", spy)


@contextmanager
def back_in_time(world: World, days_ago: float, at: time | None = None) -> Iterator[datetime]:
    """Run the block, then move everything it stamped to `days_ago` (at `at`, Lagos time)."""
    global _SHIFTABLE
    if _SHIFTABLE is None:
        _SHIFTABLE = _shiftable()
    db = world.db
    target = when(world, days_ago, at)
    start = utcnow()
    with _tables_written() as written:
        yield target
        db.commit()
    end = utcnow()
    delta = target - start
    if abs(delta) < timedelta(seconds=1):
        return
    day_delta = timedelta(days=round(delta / timedelta(days=1)))
    for table, stamps, dates, created in _SHIFTABLE:
        if table.name not in written:
            continue
        # One statement per table: every SET expression sees the old values, so created_at
        # still says which rows are new when the calendar dates are moved.
        values = {c.name: case((c.between(start, end), c + delta), else_=c) for c in stamps}
        if dates and day_delta:
            new_row = created.between(start, end)
            values |= {c.name: case((new_row, c + day_delta), else_=c) for c in dates}
        db.execute(
            table.update().where(or_(*(c.between(start, end) for c in stamps))).values(values)
        )
    db.commit()


# ======================================================================================
# Money
# ======================================================================================
def pay(world: World, customer: User, tx: Transaction) -> Transaction:
    """Pay through the mock gateway the way the app does: start, then verify."""
    payment, _, _ = payments.start_payment(world.db, customer, tx.id, PaymentMethod.CARD)
    world.db.commit()
    return payments.confirm_payment(world.db, payment.reference)


# ======================================================================================
# Keep the seed run quiet
# ======================================================================================
@contextmanager
def quiet_integrations() -> Iterator[None]:
    """Use the mock gateway, SMS, e-mail, push and KYC drivers for the run, and do not send
    push/SMS/e-mail at all (the in-app inbox is still written).

    Demo phone numbers and addresses are made up: a staging server with real drivers
    switched on must never text or e-mail them, or charge anyone.
    """
    from app.modules.notifications import service as notifications  # noqa: PLC0415

    names = ("sms", "email", "push", "payments", "kyc")
    saved = {n: registry._instances.get(n) for n in names}
    registry.override("sms", mock.MockSms())
    registry.override("email", mock.MockEmail())
    registry.override("push", mock.MockPush())
    registry.override("payments", mock.MockPaymentGateway())
    registry.override("kyc", mock.MockKyc())
    queue_send: Callable = notifications._queue_send
    notifications._queue_send = lambda payload: None
    try:
        yield
    finally:
        notifications._queue_send = queue_send
        for name, instance in saved.items():
            registry.override(name, instance)


def new_id() -> str:
    return uuid.uuid4().hex
