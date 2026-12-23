"""Haulage business logic: fare estimate, requesting, dispatch, the trip, tracking, SOS board.

Lifecycle (status lives on the transaction):

    pending --paid--> searching --a provider accepts--> confirmed --> en_route --> in_transit --> completed
    (the customer can cancel up to pickup; a paid job is refunded in full)

Dispatch: when a job is paid, the nearest available providers (PostGIS distance to the pickup
point) each get an offer. The first to accept gets the job. If nobody accepts, the scheduled
job `redispatch_searching` searches again over a wider area. SOS jobs search wider, offer to
more providers and cost more.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from geoalchemy2 import WKTElement
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core import db as db_module
from app.core.db import utcnow
from app.core.errors import Conflict, Forbidden, NotFound, UnprocessableEntity
from app.core.events import Event, publish, publish_after_commit, subscribe
from app.core.pagination import paginate_cursor
from app.core.permissions import ADMIN_ROLES, Role
from app.core.realtime import Hub
from app.core.security import create_token
from app.modules.catalog import service as catalog
from app.modules.haulage.models import (
    HaulageJob,
    JobOffer,
    MoveQuote,
    OfferStatus,
    ProviderLocation,
)
from app.modules.identity.models import AccountStatus, KycStatus, User, UserRole
from app.modules.payments import service as payments
from app.modules.payments.models import (
    FINAL_STATUSES,
    EscrowStatus,
    Transaction,
    TransactionKind,
    TxStatus,
)

# Live tracking connections, keyed by job id (see app/core/realtime.py).
hub = Hub("tracking")

# --- Pricing and dispatch settings (kobo / km / minutes). Change here to retune. -------------
BASE_FARE_MINOR = 3_000_00  # N3,000 call-out
PER_KM_MINOR = 250_00  # N250 per km
MIN_FARE_MINOR = 5_000_00
SOS_MULTIPLIER = 1.5
ROAD_FACTOR = 1.3  # straight-line distance x 1.3 approximates road distance
# Fare by what is towed (FR-6.5): heavier vehicles need a bigger truck.
VEHICLE_CLASS_MULTIPLIER = {
    "motorcycle": 0.6,
    "car": 1.0,
    "suv": 1.25,
    "van": 1.4,  # vans, pick-ups and minibuses
    "truck": 2.0,  # trucks and buses
}
AVERAGE_SPEED_KMH = 30  # city traffic, used for ETAs
RADIUS_KM, SOS_RADIUS_KM = 10, 25  # first search radius; it grows with each round
OFFERS_PER_ROUND, SOS_OFFERS_PER_ROUND = 5, 10
OFFER_TTL = timedelta(minutes=2)
PRESENCE_LEASE = timedelta(seconds=90)
TRACKING_TOKEN_MINUTES = 240
ETA_FRESH_FOR = timedelta(seconds=60)
CANCELLABLE = (TxStatus.PENDING, TxStatus.SEARCHING, TxStatus.CONFIRMED, TxStatus.EN_ROUTE)
LOCATION_FRESH_FOR = timedelta(minutes=30)  # ignore providers whose app went quiet
MAX_ROUNDS = 4
SEARCH_TIMEOUT = timedelta(minutes=30)  # then the request is cancelled (refunded if paid)
ACTIVE_STATUSES = (TxStatus.CONFIRMED, TxStatus.EN_ROUTE, TxStatus.IN_TRANSIT)


def busy_today():
    """SQL condition: a job keeps its company busy now, unless it is a planned move booked for
    a later day (see moves.py): a move next week must not stop them taking tows today."""
    return or_(HaulageJob.scheduled_for.is_(None), HaulageJob.scheduled_for <= utcnow().date())


def _point(lat: float, lng: float):
    """A PostGIS geography value for a coordinate."""
    return func.ST_GeogFromText(f"SRID=4326;POINT({lng} {lat})")


# ======================================================================================
# Estimate
# ======================================================================================
def estimate_fare(
    db: Session,
    pickup: tuple[float, float],
    drop: tuple[float, float],
    sos: bool,
    vehicle_class: str = "car",
) -> tuple[float, int]:
    """Returns (road distance in km, fare in kobo): distance, then the vehicle class
    multiplier (FR-6.5), then the SOS surcharge."""
    metres = db.scalar(select(func.ST_Distance(_point(*pickup), _point(*drop)))) or 0.0
    km = round(metres / 1000 * ROAD_FACTOR, 1)
    fare = max(BASE_FARE_MINOR + int(km * PER_KM_MINOR), MIN_FARE_MINOR)
    fare = int(fare * VEHICLE_CLASS_MULTIPLIER[vehicle_class])
    if sos:
        fare = int(fare * SOS_MULTIPLIER)
    return km, round(fare, -2)  # round to the nearest N1


# ======================================================================================
# Provider presence
# ======================================================================================
def lock_scope(db: Session, scope: str) -> None:
    db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(scope, 0))))


def _lock_provider(db: Session, provider_id: uuid.UUID) -> None:
    lock_scope(db, f"tow-provider:{provider_id}")


def set_presence(
    db: Session,
    provider: User,
    *,
    available: bool,
    latitude: float,
    longitude: float,
    mobile_lease: bool = False,
) -> ProviderLocation:
    """Go online/offline and report a position. Called repeatedly by the provider's app."""
    _lock_provider(db, provider.id)
    row = db.get(ProviderLocation, provider.id) or ProviderLocation(user_id=provider.id)
    row.available, row.latitude, row.longitude = available, latitude, longitude
    row.location = WKTElement(f"POINT({longitude} {latitude})", srid=4326)
    row.updated_at = utcnow()
    row.lease_expires_at = row.updated_at + PRESENCE_LEASE if mobile_lease else None
    db.add(row)
    # If they are on a trip, the customer sees the movement.
    job = _active_job_of(db, provider.id)
    tracked = False
    if job:
        job, tx = _locked_job(db, job.id)
        # New clients use the job-scoped endpoint while background tracking is active.
        if tx.status in ACTIVE_STATUSES and job.tracking_session_id is None:
            job.last_lat, job.last_lng, job.last_location_at = latitude, longitude, row.updated_at
            tracked = True
    db.commit()
    if tracked:
        hub.broadcast(job.id, tracking_payload(db, job))
    return row


def _active_job_of(db: Session, provider_id: uuid.UUID) -> HaulageJob | None:
    return db.scalar(
        select(HaulageJob)
        .join(Transaction, Transaction.id == HaulageJob.transaction_id)
        .where(
            HaulageJob.provider_id == provider_id,
            Transaction.status.in_(ACTIVE_STATUSES),
            busy_today(),
        )
    )


# ======================================================================================
# Requesting
# ======================================================================================
def request_job(
    db: Session,
    customer: User,
    *,
    pickup: tuple[float, float, str],
    drop: tuple[float, float, str],
    vehicle_id: uuid.UUID | None,
    vehicle_description: str,
    notes: str | None,
    sos: bool,
    vehicle_class: str = "car",
    expected_fare_minor: int | None = None,
    pay_later: bool = False,
) -> HaulageJob:
    """Create a job and its transaction. Pay now: the customer pays the fare
    (`POST /payments`) and dispatch starts when the payment succeeds. Pay after: dispatch
    starts at once and the fare is due when a truck accepts (before the car is loaded)."""
    if vehicle_id:
        vehicle = catalog.get_vehicle(db, customer, vehicle_id)
        vehicle_description = (
            vehicle_description or f"{vehicle.year} {vehicle.make} {vehicle.model}"
        )
    km, fare = estimate_fare(db, pickup[:2], drop[:2], sos, vehicle_class)
    if expected_fare_minor is not None and fare != expected_fare_minor:
        raise Conflict("The fare changed. Review the current estimate.", code="fare_changed")
    tx = payments.create_transaction(
        db,
        kind=TransactionKind.HAULAGE_JOB,
        customer_id=customer.id,
        provider_id=None,
        amount_minor=fare,
        is_sos=sos,
        payment_due=not pay_later,
    )
    job = HaulageJob(
        transaction_id=tx.id,
        customer_id=customer.id,
        is_sos=sos,
        pay_later=pay_later,
        vehicle_id=vehicle_id,
        vehicle_description=vehicle_description,
        vehicle_class=vehicle_class,
        notes=notes,
        pickup_lat=pickup[0],
        pickup_lng=pickup[1],
        pickup_address=pickup[2],
        pickup_location=WKTElement(f"POINT({pickup[1]} {pickup[0]})", srid=4326),
        drop_lat=drop[0],
        drop_lng=drop[1],
        drop_address=drop[2],
        distance_km=km,
        fare_minor=fare,
    )
    db.add(job)
    db.flush()
    if pay_later:
        tx.status = TxStatus.SEARCHING
        dispatch(db, job)
        publish_after_commit(
            db, "job.searching", job_id=str(job.id), customer_id=str(job.customer_id), sos=sos
        )
    return job


# ======================================================================================
# Dispatch
# ======================================================================================
@subscribe("payment.succeeded")
def _on_payment_succeeded(event: Event) -> None:
    """A paid job starts searching for a provider."""
    if event.payload.get("kind") != TransactionKind.HAULAGE_JOB.value:
        return
    db = db_module.new_session()  # looked up at call time so tests can swap it
    try:
        tx_id = uuid.UUID(event.payload["transaction_id"])
        job_id = db.scalar(select(HaulageJob.id).where(HaulageJob.transaction_id == tx_id))
        if job_id is None:
            return
        job, tx = _locked_job(db, job_id)
        if tx.status == TxStatus.PENDING and job.provider_id is not None:
            # A planned move booked from a quote: the company is already chosen.
            from app.modules.haulage import moves  # noqa: PLC0415 - moves imports this module

            moves.on_job_paid(db, job, tx)
            db.commit()
            hub.broadcast(job.id, tracking_payload(db, job))
        elif tx.status == TxStatus.PENDING:
            tx.status = TxStatus.SEARCHING
            dispatch(db, job)
            db.commit()
            hub.broadcast(job.id, tracking_payload(db, job))
            publish(
                "job.searching",
                job_id=str(job.id),
                customer_id=str(job.customer_id),
                sos=job.is_sos,
            )
    finally:
        db.close()


def dispatch(db: Session, job: HaulageJob) -> int:
    """Offer the job to the nearest available providers. Returns how many were offered."""
    job.dispatch_rounds += 1
    # The area grows for the first MAX_ROUNDS rounds, then the search keeps asking at that size.
    radius_km = (SOS_RADIUS_KM if job.is_sos else RADIUS_KM) * min(job.dispatch_rounds, MAX_ROUNDS)
    limit = SOS_OFFERS_PER_ROUND if job.is_sos else OFFERS_PER_ROUND
    point = _point(job.pickup_lat, job.pickup_lng)
    distance = func.ST_Distance(ProviderLocation.location, point)

    busy = (
        select(HaulageJob.provider_id)
        .join(Transaction, Transaction.id == HaulageJob.transaction_id)
        .where(
            Transaction.status.in_(ACTIVE_STATUSES),
            HaulageJob.provider_id.is_not(None),
            busy_today(),
        )
    )
    # A company whose offer ran out gets it again next round; one that declined does not.
    already_offered = select(JobOffer.provider_id).where(
        JobOffer.job_id == job.id, JobOffer.status != OfferStatus.EXPIRED
    )
    rows = db.execute(
        select(ProviderLocation.user_id, distance)
        .join(User, User.id == ProviderLocation.user_id)
        .join(UserRole, (UserRole.user_id == User.id) & (UserRole.role == Role.HAULAGE_PROVIDER))
        .where(
            UserRole.active.is_(True),
            User.kyc_status == KycStatus.APPROVED,
            ProviderLocation.available.is_(True),
            ProviderLocation.updated_at >= utcnow() - LOCATION_FRESH_FOR,
            or_(
                ProviderLocation.lease_expires_at.is_(None),
                ProviderLocation.lease_expires_at > utcnow(),
            ),
            func.ST_DWithin(ProviderLocation.location, point, radius_km * 1000),
            ProviderLocation.user_id.not_in(busy),
            ProviderLocation.user_id.not_in(already_offered),
        )
        .order_by(distance)
        .limit(limit)
    ).all()
    for provider_id, metres in rows:
        db.add(
            JobOffer(
                job_id=job.id,
                provider_id=provider_id,
                distance_m=int(metres),
                expires_at=utcnow() + OFFER_TTL,
            )
        )
    db.flush()
    for provider_id, _ in rows:
        publish("job.offered", job_id=str(job.id), provider_id=str(provider_id), sos=job.is_sos)
    return len(rows)


# Public "tow trucks near me": positions are rounded so the map cannot track a driver.
NEARBY_ROUNDING = 2  # decimal places of a degree: about 1.1 km


def nearby_trucks(
    db: Session, lat: float, lng: float, radius_km: float, limit: int = 30
) -> list[dict]:
    """Tow trucks that could take a job now: online, fresh position, KYC approved, active
    account and not on a job. The same rules as dispatch, without the job."""
    point = WKTElement(f"POINT({lng} {lat})", srid=4326)
    distance = func.ST_Distance(ProviderLocation.location, point)
    busy = (
        select(HaulageJob.provider_id)
        .join(Transaction, Transaction.id == HaulageJob.transaction_id)
        .where(
            Transaction.status.in_(ACTIVE_STATUSES),
            HaulageJob.provider_id.is_not(None),
            busy_today(),
        )
    )
    now = utcnow()
    rows = db.execute(
        select(ProviderLocation, User, distance)
        .join(User, User.id == ProviderLocation.user_id)
        .join(UserRole, (UserRole.user_id == User.id) & (UserRole.role == Role.HAULAGE_PROVIDER))
        .where(
            UserRole.active.is_(True),
            User.kyc_status == KycStatus.APPROVED,
            User.status == AccountStatus.ACTIVE,
            User.erased_at.is_(None),
            ProviderLocation.available.is_(True),
            ProviderLocation.updated_at >= now - LOCATION_FRESH_FOR,
            or_(
                ProviderLocation.lease_expires_at.is_(None), ProviderLocation.lease_expires_at > now
            ),
            func.ST_DWithin(ProviderLocation.location, point, radius_km * 1000),
            ProviderLocation.user_id.not_in(busy),
        )
        .order_by(distance)
        .limit(limit)
    ).all()
    items = [
        {
            "provider_id": user.id,
            "name": user.display_name,
            "logo_url": user.vendor_image_url,
            "distance_km": round(metres / 1000, 1),
            "latitude": round(loc.latitude, NEARBY_ROUNDING),
            "longitude": round(loc.longitude, NEARBY_ROUNDING),
        }
        for loc, user, metres in rows
    ]
    haulers = _haulers(db, [user.id for _, user, _ in rows])
    for item in items:
        item["haulage"] = item["provider_id"] in haulers
    return items


def _haulers(db: Session, provider_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    """Companies that also carry goods and cars (they have quoted on a haulage move)."""
    if not provider_ids:
        return set()
    return set(
        db.scalars(
            select(MoveQuote.provider_id).where(MoveQuote.provider_id.in_(provider_ids)).distinct()
        )
    )


def redispatch_searching(db: Session) -> int:
    """Scheduled job (`app/worker.py`, every minute): expire stale offers and search again,
    over a wider area, for jobs still without a provider. Jobs nobody took within
    `SEARCH_TIMEOUT` are cancelled (refunded if paid). Returns the number of new offers."""
    now = utcnow()
    for job, tx in db.execute(
        select(HaulageJob, Transaction)
        .join(Transaction, Transaction.id == HaulageJob.transaction_id)
        .where(
            Transaction.status == TxStatus.SEARCHING,
            HaulageJob.provider_id.is_(None),
            HaulageJob.scheduled_for.is_(None),
            func.coalesce(Transaction.paid_at, Transaction.created_at) <= now - SEARCH_TIMEOUT,
        )
    ).all():
        payments.cancel_and_refund(db, tx, reason="No tow truck accepted in time")
        for offer in db.scalars(
            select(JobOffer).where(
                JobOffer.job_id == job.id, JobOffer.status == OfferStatus.PENDING
            )
        ):
            offer.status = OfferStatus.EXPIRED
        publish_after_commit(
            db, "job.timed_out", job_id=str(job.id), customer_id=str(job.customer_id)
        )
    db.flush()
    for offer in db.scalars(
        select(JobOffer).where(JobOffer.status == OfferStatus.PENDING, JobOffer.expires_at <= now)
    ):
        offer.status = OfferStatus.EXPIRED
    db.flush()
    pending_jobs = select(JobOffer.job_id).where(JobOffer.status == OfferStatus.PENDING)
    offered = 0
    for job in db.scalars(
        select(HaulageJob)
        .join(Transaction, Transaction.id == HaulageJob.transaction_id)
        .where(
            Transaction.status == TxStatus.SEARCHING,
            HaulageJob.id.not_in(pending_jobs),
        )
    ):
        offered += dispatch(db, job)
    db.commit()
    return offered


# ======================================================================================
# Provider: offers and the trip
# ======================================================================================
def list_offers(db: Session, provider: User) -> list[tuple[JobOffer, HaulageJob]]:
    rows = db.execute(
        select(JobOffer, HaulageJob)
        .join(HaulageJob, HaulageJob.id == JobOffer.job_id)
        .where(
            JobOffer.provider_id == provider.id,
            JobOffer.status == OfferStatus.PENDING,
            JobOffer.expires_at > utcnow(),
        )
        .order_by(HaulageJob.is_sos.desc(), JobOffer.distance_m)
    ).all()
    now = utcnow()
    unseen = [o for o, _ in rows if o.seen_at is None]
    for offer in unseen:
        offer.seen_at = now
    if unseen:
        db.commit()
        for offer in unseen:
            publish("job.offer_seen", job_id=str(offer.job_id), provider_id=str(provider.id))
    return [(o, j) for o, j in rows]


def search_progress(db: Session, job: HaulageJob) -> dict:
    """For the customer while the search runs: which nearby companies were sent the request,
    which of them opened it, and who said no. Company names and rounded distances only."""
    tx = payments.get_transaction(db, job.transaction_id)
    rows = db.execute(
        select(JobOffer, User)
        .join(User, User.id == JobOffer.provider_id)
        .where(JobOffer.job_id == job.id)
        .order_by(JobOffer.created_at)
    ).all()
    radius = (SOS_RADIUS_KM if job.is_sos else RADIUS_KM) * min(
        max(job.dispatch_rounds, 1), MAX_ROUNDS
    )
    return {
        "status": tx.status,
        "paid": tx.paid_at is not None,
        "round": job.dispatch_rounds,
        "max_rounds": MAX_ROUNDS,
        "radius_km": radius,
        "pay_later": job.pay_later,
        "gives_up_at": (tx.paid_at or tx.created_at) + SEARCH_TIMEOUT,
        "companies": [
            {
                "name": user.display_name,
                "distance_km": round(offer.distance_m / 1000, 1),
                "status": offer.status,
                "seen": offer.seen_at is not None,
            }
            for offer, user in rows
        ],
    }


def _my_offer(db: Session, provider: User, offer_id: uuid.UUID) -> JobOffer:
    offer = db.get(JobOffer, offer_id)
    if offer is None or offer.provider_id != provider.id:
        raise NotFound("Offer not found", code="offer_not_found")
    return offer


def accept_offer(db: Session, provider: User, offer_id: uuid.UUID) -> HaulageJob:
    """First provider to accept gets the job; the job row lock makes that race safe."""
    _lock_provider(db, provider.id)
    offer = _my_offer(db, provider, offer_id)
    job, tx = _locked_job(db, offer.job_id)
    db.refresh(offer)
    if offer.status != OfferStatus.PENDING or offer.expires_at <= utcnow():
        raise UnprocessableEntity("This offer has expired", code="offer_expired")
    if job.provider_id is not None or tx.status != TxStatus.SEARCHING:
        raise Conflict("Another provider already took this job", code="job_taken")
    if _active_job_of(db, provider.id):
        raise UnprocessableEntity("Finish your current job first", code="busy")

    location = db.get(ProviderLocation, provider.id)
    if (
        location is not None
        and location.lease_expires_at is not None
        and (not location.available or location.lease_expires_at <= utcnow())
    ):
        raise UnprocessableEntity("Go online before accepting an offer", code="presence_expired")
    job.provider_id, job.accepted_at = provider.id, utcnow()
    tx.provider_id, tx.status = provider.id, TxStatus.CONFIRMED
    if job.pay_later and tx.paid_at is None:
        tx.payment_due = True  # the customer pays in the app before the car is loaded
    for other in db.scalars(select(JobOffer).where(JobOffer.job_id == job.id)):
        other.status = OfferStatus.ACCEPTED if other.id == offer.id else OfferStatus.EXPIRED
    if location:
        job.last_lat, job.last_lng, job.last_location_at = (
            location.latitude,
            location.longitude,
            location.updated_at,
        )
    db.commit()
    publish(
        "job.assigned",
        job_id=str(job.id),
        customer_id=str(job.customer_id),
        provider_id=str(provider.id),
    )
    hub.broadcast(job.id, tracking_payload(db, job))
    return job


def decline_offer(db: Session, provider: User, offer_id: uuid.UUID) -> None:
    offer = _my_offer(db, provider, offer_id)
    if offer.status == OfferStatus.PENDING:
        offer.status = OfferStatus.DECLINED
        db.commit()


def _locked_job(db: Session, job_id: uuid.UUID) -> tuple[HaulageJob, Transaction]:
    job = db.scalar(
        select(HaulageJob)
        .where(HaulageJob.id == job_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if job is None:
        raise NotFound("Job not found", code="job_not_found")
    return job, payments.get_transaction(db, job.transaction_id, lock=True)


def _provider_job(db: Session, provider: User, job_id: uuid.UUID) -> tuple[HaulageJob, Transaction]:
    job, tx = _locked_job(db, job_id)
    if job.provider_id != provider.id:
        raise NotFound("Job not found", code="job_not_found")
    return job, tx


def issue_tracking_session(db: Session, provider: User, job_id: uuid.UUID) -> tuple[str, datetime]:
    job, tx = _provider_job(db, provider, job_id)
    _need(tx, *ACTIVE_STATUSES)
    session_id = uuid.uuid4()
    job.tracking_session_id = session_id
    expires = utcnow() + timedelta(minutes=TRACKING_TOKEN_MINUTES)
    token = create_token(
        provider.id,
        token_type="tow_location",
        minutes=TRACKING_TOKEN_MINUTES,
        extra={"job": str(job.id), "tracking_session": str(session_id)},
    )
    db.commit()
    return token, expires


def revoke_tracking_session(db: Session, provider: User, job_id: uuid.UUID) -> None:
    job, _ = _provider_job(db, provider, job_id)
    job.tracking_session_id = None
    db.commit()


def update_job_location(
    db: Session,
    job_id: uuid.UUID,
    provider_id: uuid.UUID,
    session_id: uuid.UUID,
    latitude: float,
    longitude: float,
    at: datetime,
) -> None:
    job, tx = _locked_job(db, job_id)
    provider = db.get(User, provider_id)
    if (
        job.provider_id != provider_id
        or job.tracking_session_id != session_id
        or provider is None
        or provider.status != AccountStatus.ACTIVE
        or provider.erased_at
        or not provider.has_role(Role.HAULAGE_PROVIDER)
        or tx.status not in ACTIVE_STATUSES
    ):
        raise Forbidden(
            "Location sharing is unavailable for this job", code="tracking_session_ended"
        )
    now = utcnow()
    if at > now + timedelta(seconds=30):
        raise UnprocessableEntity("Location time is in the future", code="invalid_location_time")
    if at < now - timedelta(minutes=5) or (job.last_location_at and at <= job.last_location_at):
        return
    job.last_lat, job.last_lng, job.last_location_at = latitude, longitude, at
    db.commit()
    hub.broadcast(job.id, tracking_payload(db, job))


def _need(tx: Transaction, *statuses: TxStatus) -> None:
    if tx.status not in statuses:
        raise UnprocessableEntity(
            f"This job is {tx.status.value.replace('_', ' ')}, so that is not possible now",
            code="invalid_status",
        )


def start_trip(db: Session, provider: User, job_id: uuid.UUID) -> HaulageJob:
    """Provider is on the way to the pickup point."""
    job, tx = _provider_job(db, provider, job_id)
    _need(tx, TxStatus.CONFIRMED)
    tx.status = TxStatus.EN_ROUTE
    db.commit()
    publish("job.en_route", job_id=str(job.id), customer_id=str(job.customer_id))
    hub.broadcast(job.id, tracking_payload(db, job))
    return job


def pick_up(db: Session, provider: User, job_id: uuid.UUID) -> HaulageJob:
    """Vehicle loaded, heading to the drop-off."""
    job, tx = _provider_job(db, provider, job_id)
    _need(tx, TxStatus.EN_ROUTE)
    if tx.paid_at is None:
        raise UnprocessableEntity(
            "The customer hasn't paid yet. Ask them to tap Pay in the app, then load the car.",
            code="payment_required",
        )
    tx.status, job.picked_up_at = TxStatus.IN_TRANSIT, utcnow()
    db.commit()
    publish("job.in_transit", job_id=str(job.id), customer_id=str(job.customer_id))
    hub.broadcast(job.id, tracking_payload(db, job))
    return job


def complete_job(db: Session, provider: User, job_id: uuid.UUID) -> HaulageJob:
    """Delivered. Starts the dispute window; the escrow pays the provider after it."""
    job, tx = _provider_job(db, provider, job_id)
    _need(tx, TxStatus.IN_TRANSIT)
    payments.mark_completed(db, tx, TxStatus.COMPLETED)
    job.tracking_session_id = None
    db.commit()
    publish("job.completed", job_id=str(job.id), customer_id=str(job.customer_id), ref=tx.ref)
    hub.broadcast(job.id, tracking_payload(db, job))
    return job


# ======================================================================================
# Customer
# ======================================================================================
def cancel_job(db: Session, customer: User, job_id: uuid.UUID, reason: str | None) -> HaulageJob:
    """Cancel up to pickup. Paid jobs are refunded in full."""
    job, tx = _locked_job(db, job_id)
    if job.customer_id != customer.id:
        raise NotFound("Job not found", code="job_not_found")
    _need(tx, *CANCELLABLE)
    if tx.escrow_status == EscrowStatus.FROZEN:
        raise Conflict("This job has an open dispute", code="dispute_open")
    if tx.paid_at is None and payments.payment_in_progress(db, tx.id):
        raise Conflict("Check the existing payment before cancelling", code="payment_in_progress")
    job.tracking_session_id = None
    payments.cancel_and_refund(db, tx, reason=reason or "Job cancelled")
    if job.scheduled_for is not None:
        from app.modules.haulage import moves  # noqa: PLC0415 - moves imports this module

        moves.on_job_cancelled(db, job)
    for offer in db.scalars(
        select(JobOffer).where(JobOffer.job_id == job.id, JobOffer.status == OfferStatus.PENDING)
    ):
        offer.status = OfferStatus.EXPIRED
    db.commit()
    if job.provider_id:
        publish("job.cancelled", job_id=str(job.id), notify_id=str(job.provider_id))
    hub.broadcast(job.id, tracking_payload(db, job))
    return job


# ======================================================================================
# Reading and tracking
# ======================================================================================
def list_jobs(
    db: Session, user: User, *, as_provider: bool, limit: int, cursor: str | None
) -> tuple[list[HaulageJob], str | None]:
    participant = HaulageJob.provider_id if as_provider else HaulageJob.customer_id
    return paginate_cursor(
        db, select(HaulageJob).where(participant == user.id), HaulageJob, limit=limit, cursor=cursor
    )


def get_job(db: Session, job_id: uuid.UUID, viewer: User) -> tuple[HaulageJob, Transaction]:
    job = db.get(HaulageJob, job_id)
    if job is None or not (
        viewer.id in (job.customer_id, job.provider_id) or viewer.has_role(*ADMIN_ROLES)
    ):
        raise NotFound("Job not found", code="job_not_found")
    return job, payments.get_transaction(db, job.transaction_id)


def tracking_payload(db: Session, job: HaulageJob) -> dict:
    """Everything a map screen needs: status, the provider's position and an ETA."""
    tx = payments.get_transaction(db, job.transaction_id)
    target = None  # where the provider is heading
    if tx.status in (TxStatus.CONFIRMED, TxStatus.EN_ROUTE):
        target = (job.pickup_lat, job.pickup_lng)
    elif tx.status == TxStatus.IN_TRANSIT:
        target = (job.drop_lat, job.drop_lng)
    remaining_km = eta_minutes = None
    if target and job.last_location_at and utcnow() - job.last_location_at <= ETA_FRESH_FOR:
        metres = (
            db.scalar(select(func.ST_Distance(_point(job.last_lat, job.last_lng), _point(*target))))
            or 0
        )
        remaining_km = round(metres / 1000 * ROAD_FACTOR, 1)
        eta_minutes = max(1, round(remaining_km / AVERAGE_SPEED_KMH * 60))
    return {
        "job_id": str(job.id),
        "status": tx.status.value,
        "status_at": tx.updated_at.isoformat(),
        "provider_location": (
            {
                "latitude": job.last_lat,
                "longitude": job.last_lng,
                "at": job.last_location_at.isoformat(),
            }
            if job.last_lat is not None and job.last_location_at
            else None
        ),
        "remaining_km": remaining_km,
        "eta_minutes": eta_minutes,
    }


def user_may_watch(db: Session, job_id: uuid.UUID, user: User) -> bool:
    job = db.get(HaulageJob, job_id)
    return job is not None and (
        user.id in (job.customer_id, job.provider_id) or user.has_role(*ADMIN_ROLES)
    )


def sos_board(db: Session) -> list[dict]:
    """Admin 'Live SOS haulage board': open SOS jobs, longest-waiting first."""
    open_statuses = [s for s in TxStatus if s not in FINAL_STATUSES and s != TxStatus.DELIVERED]
    rows = db.execute(
        select(HaulageJob, Transaction)
        .join(Transaction, Transaction.id == HaulageJob.transaction_id)
        .where(
            HaulageJob.is_sos.is_(True),
            Transaction.status.in_(open_statuses),
            Transaction.paid_at.is_not(None),
        )
        .order_by(HaulageJob.created_at)
    ).all()
    names = (
        {
            u.id: u.display_name
            for u in db.scalars(
                select(User).where(
                    User.id.in_(
                        {j.customer_id for j, _ in rows}
                        | {j.provider_id for j, _ in rows if j.provider_id}
                    )
                )
            )
        }
        if rows
        else {}
    )
    now = utcnow()
    return [
        {
            "job_id": j.id, "ref": tx.ref, "status": tx.status,
            "customer": names.get(j.customer_id, ""), "provider": names.get(j.provider_id) if j.provider_id else None,
            "pickup_address": j.pickup_address, "waiting_minutes": int((now - j.created_at).total_seconds() // 60),
            "fare_minor": j.fare_minor,
        }
        for j, tx in rows
    ]  # fmt: skip


@payments.receipt_lines(TransactionKind.HAULAGE_JOB)
def _receipt_lines(db: Session, tx: Transaction) -> list[tuple[str, int]]:
    """Receipt line (FR-9.3): the route and distance."""
    job = db.scalar(select(HaulageJob).where(HaulageJob.transaction_id == tx.id))
    if job is None:
        return []
    kind = "SOS tow" if job.is_sos else "Tow"
    route = f"{job.pickup_address} to {job.drop_address} ({job.distance_km:.1f} km)"
    return [(f"{kind}: {route}", tx.amount_minor)]
