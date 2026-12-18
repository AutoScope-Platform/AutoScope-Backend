"""Haulage moves: planned transport of a car or goods, priced by quotes.

Towing (service.py) is for now: the nearest free truck, priced per km, dispatched as soon as
it is paid. A move is planned: the customer says what moves, from where to where and on
which day; tow and haulage companies send quotes; the customer accepts one. Accepting
creates a HaulageJob already assigned to that company at the quoted price. From there it is
an ordinary job: paid into escrow, started, picked up, delivered, and the money released.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from geoalchemy2 import WKTElement
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.errors import Conflict, Forbidden, NotFound, UnprocessableEntity
from app.core.events import publish
from app.core.permissions import Capability, Role, has_capability
from app.modules.catalog import service as catalog
from app.modules.haulage.models import (
    HaulageJob,
    MoveKind,
    MoveQuote,
    MoveRequest,
    MoveStatus,
    ProviderLocation,
    QuoteStatus,
)
from app.modules.haulage.service import _point, estimate_fare
from app.modules.identity.models import KycStatus, User, UserRole
from app.modules.payments import service as payments
from app.modules.payments.models import Transaction, TransactionKind, TxStatus

# How far ahead a move can be planned.
MAX_DAYS_AHEAD = 180
# Companies within this distance of the pickup hear about a new request.
NOTIFY_RADIUS_KM = 150
NOTIFY_LIMIT = 50
BOARD_LIMIT = 50


def today() -> date:
    return utcnow().date()


def shown_status(move: MoveRequest) -> str:
    """`expired` is not stored: an open request whose day has passed stops taking quotes."""
    if move.status == MoveStatus.OPEN and move.move_date < today():
        return "expired"
    return move.status.value


def _open_for_quotes(move: MoveRequest) -> None:
    if move.status != MoveStatus.OPEN:
        raise UnprocessableEntity("This request is no longer taking quotes.", code="move_closed")
    if move.move_date < today():
        raise UnprocessableEntity("The moving day has passed.", code="move_expired")


def is_provider(user: User) -> bool:
    return has_capability(user.active_roles, Capability.OFFER_HAULAGE)


# ======================================================================================
# Customer
# ======================================================================================
def create_move(
    db: Session,
    customer: User,
    *,
    kind: MoveKind,
    pickup: tuple[float, float, str],
    drop: tuple[float, float, str],
    move_date: date,
    description: str,
    vehicle_id: uuid.UUID | None,
    vehicle_class: str | None,
    drivable: bool | None,
    notes: str | None,
) -> MoveRequest:
    if move_date < today():
        raise UnprocessableEntity("Choose today or a later day.", code="move_date_past")
    if move_date > today() + timedelta(days=MAX_DAYS_AHEAD):
        raise UnprocessableEntity(
            f"Plan moves at most {MAX_DAYS_AHEAD} days ahead.", code="move_date_far"
        )
    description = description.strip()
    if kind == MoveKind.VEHICLE:
        if vehicle_id:
            vehicle = catalog.get_vehicle(db, customer, vehicle_id)
            description = description or f"{vehicle.year} {vehicle.make} {vehicle.model}"
        vehicle_class = vehicle_class or "car"
    else:
        vehicle_id, vehicle_class, drivable = None, None, None
    if not description:
        raise UnprocessableEntity("Say what needs moving.", code="description_required")
    km, _ = estimate_fare(db, pickup[:2], drop[:2], False)
    move = MoveRequest(
        customer_id=customer.id,
        kind=kind,
        vehicle_id=vehicle_id,
        description=description,
        vehicle_class=vehicle_class,
        drivable=drivable,
        notes=notes,
        pickup_lat=pickup[0],
        pickup_lng=pickup[1],
        pickup_address=pickup[2],
        pickup_location=WKTElement(f"POINT({pickup[1]} {pickup[0]})", srid=4326),
        drop_lat=drop[0],
        drop_lng=drop[1],
        drop_address=drop[2],
        distance_km=km,
        move_date=move_date,
    )
    db.add(move)
    db.flush()
    providers = _providers_near(db, move, exclude=customer.id)
    db.commit()
    if providers:
        publish(
            "move.requested", move_id=str(move.id), ref=move.ref,
            provider_ids=[str(p) for p in providers], description=move.description,
            pickup=move.pickup_address, drop=move.drop_address,
        )  # fmt: skip
    return move


def _providers_near(db: Session, move: MoveRequest, exclude: uuid.UUID) -> list[uuid.UUID]:
    """Approved tow and haulage companies whose last position is near the pickup."""
    point = _point(move.pickup_lat, move.pickup_lng)
    return list(
        db.scalars(
            select(ProviderLocation.user_id)
            .join(User, User.id == ProviderLocation.user_id)
            .join(
                UserRole,
                (UserRole.user_id == User.id) & (UserRole.role == Role.HAULAGE_PROVIDER),
            )
            .where(
                UserRole.active.is_(True),
                User.kyc_status == KycStatus.APPROVED,
                User.id != exclude,
                func.ST_DWithin(ProviderLocation.location, point, NOTIFY_RADIUS_KM * 1000),
            )
            .order_by(func.ST_Distance(ProviderLocation.location, point))
            .limit(NOTIFY_LIMIT)
        )
    )


def list_mine(db: Session, customer: User) -> list[MoveRequest]:
    return list(
        db.scalars(
            select(MoveRequest)
            .where(MoveRequest.customer_id == customer.id)
            .order_by(MoveRequest.created_at.desc())
            .limit(100)
        )
    )


def _locked_move(db: Session, move_id: uuid.UUID) -> MoveRequest:
    move = db.scalar(
        select(MoveRequest)
        .where(MoveRequest.id == move_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if move is None:
        raise NotFound("Request not found", code="move_not_found")
    return move


def _own_move(db: Session, customer: User, move_id: uuid.UUID) -> MoveRequest:
    move = _locked_move(db, move_id)
    if move.customer_id != customer.id:
        raise NotFound("Request not found", code="move_not_found")
    return move


def cancel_move(db: Session, customer: User, move_id: uuid.UUID) -> MoveRequest:
    """Stop taking quotes. A booked move is cancelled through its job instead."""
    move = _own_move(db, customer, move_id)
    if move.status == MoveStatus.BOOKED:
        raise UnprocessableEntity(
            "This move is booked. Cancel the job instead.", code="move_booked"
        )
    if move.status == MoveStatus.OPEN:
        move.status = MoveStatus.CANCELLED
        for quote in _quotes(db, move.id, QuoteStatus.PENDING):
            quote.status = QuoteStatus.DECLINED
        db.commit()
    return move


def accept_quote(
    db: Session, customer: User, move_id: uuid.UUID, quote_id: uuid.UUID
) -> HaulageJob:
    """Book the move with one company. Returns the new job: the customer pays its
    transaction next (`POST /payments`), and the money is held until delivery."""
    move = _own_move(db, customer, move_id)
    quote = db.get(MoveQuote, quote_id)
    if quote is None or quote.move_id != move.id:
        raise NotFound("Quote not found", code="quote_not_found")
    if move.status == MoveStatus.BOOKED and quote.status == QuoteStatus.ACCEPTED and move.job_id:
        job = db.get(HaulageJob, move.job_id)
        if job is not None:
            return job  # the same accept, repeated
    _open_for_quotes(move)
    if quote.status != QuoteStatus.PENDING:
        raise UnprocessableEntity("This quote was withdrawn.", code="quote_unavailable")
    provider = db.get(User, quote.provider_id)
    if provider is None or provider.erased_at or not is_provider(provider):
        raise UnprocessableEntity("This company can't take jobs right now.", code="provider_gone")

    tx = payments.create_transaction(
        db,
        kind=TransactionKind.HAULAGE_JOB,
        customer_id=customer.id,
        provider_id=provider.id,
        amount_minor=quote.price_minor,
        payment_due=True,
    )
    notes = "\n".join(
        part
        for part in (
            f"Planned move {move.ref} on {move.move_date.isoformat()}.",
            "Goods" if move.kind == MoveKind.GOODS else None,
            "Does not drive" if move.drivable is False else None,
            move.notes,
        )
        if part
    )[:500]
    job = HaulageJob(
        transaction_id=tx.id,
        customer_id=customer.id,
        provider_id=provider.id,
        accepted_at=utcnow(),
        scheduled_for=move.move_date,
        is_sos=False,
        vehicle_id=move.vehicle_id,
        vehicle_description=move.description[:200],
        # Goods ride on a truck; the job keeps a vehicle class for its badge and fare rules.
        vehicle_class=move.vehicle_class or "truck",
        notes=notes,
        pickup_lat=move.pickup_lat,
        pickup_lng=move.pickup_lng,
        pickup_address=move.pickup_address,
        pickup_location=WKTElement(f"POINT({move.pickup_lng} {move.pickup_lat})", srid=4326),
        drop_lat=move.drop_lat,
        drop_lng=move.drop_lng,
        drop_address=move.drop_address,
        distance_km=move.distance_km,
        fare_minor=quote.price_minor,
    )
    db.add(job)
    db.flush()
    quote.status = QuoteStatus.ACCEPTED
    for other in _quotes(db, move.id, QuoteStatus.PENDING):
        if other.id != quote.id:
            other.status = QuoteStatus.DECLINED
    move.status, move.job_id = MoveStatus.BOOKED, job.id
    db.commit()
    publish(
        "move.booked", move_id=str(move.id), job_id=str(job.id), ref=move.ref,
        provider_id=str(provider.id), day=move.move_date.strftime("%d %b"),
    )  # fmt: skip
    return job


def on_job_paid(db: Session, job: HaulageJob, tx: Transaction) -> None:
    """A booked move was paid: it is confirmed with its company (no search needed)."""
    tx.status = TxStatus.CONFIRMED
    move = db.scalar(select(MoveRequest).where(MoveRequest.job_id == job.id))
    publish(
        "move.paid", job_id=str(job.id), provider_id=str(job.provider_id),
        ref=move.ref if move else tx.ref,
        day=job.scheduled_for.strftime("%d %b") if job.scheduled_for else "the agreed day",
    )  # fmt: skip


def on_job_cancelled(db: Session, job: HaulageJob) -> None:
    """Cancelling a booked move's job cancels the move too (flushed with the job)."""
    move = db.scalar(select(MoveRequest).where(MoveRequest.job_id == job.id))
    if move is not None and move.status == MoveStatus.BOOKED:
        move.status = MoveStatus.CANCELLED


# ======================================================================================
# Companies
# ======================================================================================
def board(db: Session, provider: User, lat: float | None, lng: float | None) -> list[MoveRequest]:
    """Open requests a company can quote on, nearest first."""
    if lat is None or lng is None:
        here = db.get(ProviderLocation, provider.id)
        if here is not None:
            lat, lng = here.latitude, here.longitude
    query = select(MoveRequest).where(
        MoveRequest.status == MoveStatus.OPEN,
        MoveRequest.move_date >= today(),
        MoveRequest.customer_id != provider.id,
    )
    if lat is not None and lng is not None:
        query = query.order_by(func.ST_Distance(MoveRequest.pickup_location, _point(lat, lng)))
    else:
        query = query.order_by(MoveRequest.move_date, MoveRequest.created_at.desc())
    return list(db.scalars(query.limit(BOARD_LIMIT)))


def get_move(db: Session, move_id: uuid.UUID, viewer: User) -> MoveRequest:
    move = db.get(MoveRequest, move_id)
    if move is None:
        raise NotFound("Request not found", code="move_not_found")
    if move.customer_id == viewer.id:
        return move
    if is_provider(viewer) and (
        move.status == MoveStatus.OPEN or my_quote(db, move.id, viewer.id) is not None
    ):
        return move
    raise NotFound("Request not found", code="move_not_found")


def send_quote(
    db: Session, provider: User, move_id: uuid.UUID, price_minor: int, note: str | None
) -> MoveQuote:
    """Quote, or revise a quote, while the request is open."""
    if provider.kyc_status != KycStatus.APPROVED:
        raise Forbidden(
            "Finish verifying your business before sending quotes.", code="kyc_required"
        )
    move = _locked_move(db, move_id)
    if move.customer_id == provider.id:
        raise UnprocessableEntity("You can't quote on your own request.", code="own_move")
    _open_for_quotes(move)
    quote = my_quote(db, move.id, provider.id)
    first = quote is None or quote.status != QuoteStatus.PENDING
    if quote is None:
        quote = MoveQuote(move_id=move.id, provider_id=provider.id, price_minor=price_minor)
        db.add(quote)
    quote.price_minor, quote.note, quote.status = price_minor, note, QuoteStatus.PENDING
    db.commit()
    publish(
        "move.quoted", move_id=str(move.id), ref=move.ref, customer_id=str(move.customer_id),
        provider_name=provider.display_name, price_minor=price_minor, revised=not first,
    )  # fmt: skip
    return quote


def withdraw_quote(db: Session, provider: User, move_id: uuid.UUID) -> None:
    move = _locked_move(db, move_id)
    quote = my_quote(db, move.id, provider.id)
    if quote is None:
        raise NotFound("Quote not found", code="quote_not_found")
    if quote.status == QuoteStatus.ACCEPTED:
        raise Conflict("This quote was accepted: the job is booked.", code="quote_accepted")
    if quote.status == QuoteStatus.PENDING:
        quote.status = QuoteStatus.WITHDRAWN
        db.commit()


# ======================================================================================
# Reading
# ======================================================================================
def _quotes(db: Session, move_id: uuid.UUID, *statuses: QuoteStatus) -> list[MoveQuote]:
    query = select(MoveQuote).where(MoveQuote.move_id == move_id)
    if statuses:
        query = query.where(MoveQuote.status.in_(statuses))
    return list(db.scalars(query.order_by(MoveQuote.price_minor)))


def visible_quotes(db: Session, move: MoveRequest) -> list[MoveQuote]:
    """What the customer sees: live quotes, cheapest first (withdrawn ones are hidden)."""
    return _quotes(db, move.id, QuoteStatus.PENDING, QuoteStatus.ACCEPTED, QuoteStatus.DECLINED)


def my_quote(db: Session, move_id: uuid.UUID, provider_id: uuid.UUID) -> MoveQuote | None:
    return db.scalar(
        select(MoveQuote).where(MoveQuote.move_id == move_id, MoveQuote.provider_id == provider_id)
    )


def live_quote_count(db: Session, move_id: uuid.UUID) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(MoveQuote)
            .where(MoveQuote.move_id == move_id, MoveQuote.status == QuoteStatus.PENDING)
        )
        or 0
    )


def jobs_done(db: Session, provider_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    """Completed haulage jobs per company: a simple trust signal next to each quote."""
    if not provider_ids:
        return {}
    rows = db.execute(
        select(HaulageJob.provider_id, func.count())
        .join(Transaction, Transaction.id == HaulageJob.transaction_id)
        .where(HaulageJob.provider_id.in_(provider_ids), Transaction.status == TxStatus.COMPLETED)
        .group_by(HaulageJob.provider_id)
    ).all()
    return {provider_id: count for provider_id, count in rows}
