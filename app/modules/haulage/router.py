"""Haulage endpoints (REST) and the live tracking WebSocket."""

from __future__ import annotations

import asyncio
import json
import time
import uuid

import jwt
from fastapi import APIRouter, Depends, Header, Query, WebSocket, WebSocketDisconnect, status
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core import db as db_module
from app.core.db import get_db
from app.core.errors import Unauthorized, error_responses
from app.core.idempotency import run_idempotent
from app.core.permissions import Capability
from app.core.ratelimit import rate_limit
from app.core.realtime import pump
from app.core.security import decode_token
from app.modules.haulage import service
from app.modules.haulage.models import HaulageJob, ProviderLocation
from app.modules.haulage.schemas import (
    CancelIn,
    EstimateOut,
    JobIn,
    JobLocationIn,
    JobOut,
    JobPage,
    NearbyTruckOut,
    NearbyTrucksOut,
    OfferOut,
    PlaceIn,
    PresenceIn,
    PresenceOut,
    SearchProgressOut,
    SosJobOut,
    TrackingOut,
    TrackingSessionOut,
    VehicleClass,
)
from app.modules.identity.deps import CurrentUser, require_admin, require_capability
from app.modules.identity.models import AccountStatus, User
from app.modules.payments import service as payments
from app.modules.payments.models import EscrowStatus, TxStatus

router = APIRouter(tags=["Haulage"])

Customer = Depends(require_capability(Capability.PURCHASE))
Provider = Depends(require_capability(Capability.OFFER_HAULAGE))


def _out(db: Session, job: HaulageJob, user: User, tx=None) -> JobOut:
    tx = tx or payments.get_transaction(db, job.transaction_id)
    provider = db.get(User, job.provider_id) if job.provider_id else None
    actions = []
    if job.customer_id == user.id:
        if payments.can_pay(tx, user):
            actions.append("pay")
        if tx.status in service.CANCELLABLE and (
            (tx.paid_at is None and not payments.payment_in_progress(db, tx.id))
            or tx.escrow_status == EscrowStatus.HELD
        ):
            actions.append("cancel")
    if job.provider_id == user.id:
        action = {
            TxStatus.CONFIRMED: "start",
            TxStatus.EN_ROUTE: "pickup",
            TxStatus.IN_TRANSIT: "complete",
        }.get(tx.status)
        if action:
            actions.extend([action, "share_location"])
    return JobOut(
        id=job.id, transaction_id=tx.id, ref=tx.ref, status=tx.status, escrow_status=tx.escrow_status,
        is_sos=job.is_sos, payment_due=tx.payment_due, pay_later=job.pay_later,
        customer_id=job.customer_id,
        provider_id=job.provider_id, vehicle_description=job.vehicle_description,
        vehicle_class=job.vehicle_class, pickup_address=job.pickup_address,
        drop_address=job.drop_address, distance_km=job.distance_km, fare_minor=job.fare_minor,
        created_at=job.created_at, paid_at=tx.paid_at,
        pickup=PlaceIn(latitude=job.pickup_lat, longitude=job.pickup_lng, address=job.pickup_address),
        drop=PlaceIn(latitude=job.drop_lat, longitude=job.drop_lng, address=job.drop_address),
        provider_name=provider.display_name if provider else None,
        provider_logo_url=provider.vendor_image_url if provider else None, actions=actions,
        scheduled_for=job.scheduled_for,
    )  # fmt: skip


# --- Customer ----------------------------------------------------------------------------
@router.get(
    "/haulage/nearby",
    response_model=NearbyTrucksOut,
    summary="Tow trucks near a place",
    description="Public: tow trucks that could take a job now (online in the last 30 minutes, "
    "KYC approved, not on a job), nearest first, at most 30. Positions are rounded to about "
    "1 km so drivers cannot be tracked. Booking a tow still dispatches the real nearest truck.",
    dependencies=[Depends(rate_limit("haulage-nearby", 60, 60))],
)
def nearby(
    lat: float = Query(ge=-90, le=90),
    lng: float = Query(ge=-180, le=180),
    radius_km: float = Query(25, gt=0, le=100),
    db: Session = Depends(get_db),
) -> NearbyTrucksOut:
    items = service.nearby_trucks(db, lat, lng, radius_km)
    return NearbyTrucksOut(items=[NearbyTruckOut(**item) for item in items])


@router.get(
    "/haulage/estimate",
    response_model=EstimateOut,
    summary="Fare estimate for a tow",
    description="Distance uses PostGIS (straight line x 1.3). By vehicle class (FR-6.5): "
    "motorcycle 0.6x, car 1x, suv 1.25x, van 1.4x, truck 2x. SOS costs 1.5x on top.",
)
def estimate(
    pickup_lat: float = Query(ge=-90, le=90),
    pickup_lng: float = Query(ge=-180, le=180),
    drop_lat: float = Query(ge=-90, le=90),
    drop_lng: float = Query(ge=-180, le=180),
    sos: bool = False,
    vehicle_class: VehicleClass = "car",
    db: Session = Depends(get_db),
) -> EstimateOut:
    km, fare = service.estimate_fare(
        db, (pickup_lat, pickup_lng), (drop_lat, drop_lng), sos, vehicle_class
    )
    return EstimateOut(distance_km=km, fare_minor=fare, sos=sos, vehicle_class=vehicle_class)


@router.post(
    "/haulage/jobs",
    response_model=JobOut,
    status_code=status.HTTP_201_CREATED,
    summary="Request a tow or SOS",
    description="Pay now: pay the fare with `POST /payments` using the returned "
    "`transaction_id`; dispatch starts when payment succeeds. With `pay_later`, dispatch starts "
    "at once and the fare is due once a truck accepts, before the car is loaded.",
    responses=error_responses(404, 422),
)
def request_job(
    body: JobIn,
    user: User = Customer,
    db: Session = Depends(get_db),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
):
    def operation() -> dict:
        job = service.request_job(
            db, user,
            pickup=(body.pickup.latitude, body.pickup.longitude, body.pickup.address),
            drop=(body.drop.latitude, body.drop.longitude, body.drop.address),
            vehicle_id=body.vehicle_id, vehicle_description=body.vehicle_description,
            notes=body.notes, sos=body.sos, vehicle_class=body.vehicle_class,
            expected_fare_minor=body.expected_fare_minor, pay_later=body.pay_later,
        )  # fmt: skip
        return _out(db, job, user).model_dump(mode="json")

    if idempotency_key is None:
        result = operation()
        db.commit()
        return result
    service.lock_scope(db, f"tow-request:{user.id}:{idempotency_key}")
    return run_idempotent(
        db, user.id, idempotency_key, "tow-request", body.model_dump(mode="json"), operation
    )


@router.get("/haulage/jobs", response_model=JobPage, summary="My tows or assigned jobs")
def jobs(
    user: CurrentUser,
    as_provider: bool = False,
    limit: int = Query(20, ge=1, le=100),
    cursor: str | None = None,
    db: Session = Depends(get_db),
) -> JobPage:
    rows, next_cursor = service.list_jobs(
        db, user, as_provider=as_provider, limit=limit, cursor=cursor
    )
    return JobPage(items=[_out(db, job, user) for job in rows], next_cursor=next_cursor)


@router.get(
    "/haulage/jobs/{job_id}",
    response_model=JobOut,
    summary="One job (customer, provider or staff)",
    responses=error_responses(404),
)
def get_job(job_id: uuid.UUID, user: CurrentUser, db: Session = Depends(get_db)):
    job, tx = service.get_job(db, job_id, user)
    return _out(db, job, user, tx)


@router.get(
    "/haulage/jobs/{job_id}/search",
    response_model=SearchProgressOut,
    summary="Customer: which nearby tow companies were sent the request and who opened it",
    responses=error_responses(404),
)
def search_progress(job_id: uuid.UUID, user: CurrentUser, db: Session = Depends(get_db)):
    job, _ = service.get_job(db, job_id, user)
    return service.search_progress(db, job)


@router.get(
    "/haulage/jobs/{job_id}/tracking",
    response_model=TrackingOut,
    summary="Provider position and ETA (poll this, or use the WebSocket)",
    responses=error_responses(404),
)
def tracking(job_id: uuid.UUID, user: CurrentUser, db: Session = Depends(get_db)):
    job, _ = service.get_job(db, job_id, user)
    return service.tracking_payload(db, job)


@router.post(
    "/haulage/jobs/{job_id}/cancel",
    response_model=JobOut,
    summary="Cancel up to pickup (paid jobs are refunded)",
    responses=error_responses(404, 422),
)
def cancel(job_id: uuid.UUID, body: CancelIn, user: User = Customer, db: Session = Depends(get_db)):
    return _out(db, service.cancel_job(db, user, job_id, body.reason), user)


# --- Provider ----------------------------------------------------------------------------
@router.get("/me/haulage/presence", response_model=PresenceOut | None)
def my_presence(user: User = Provider, db: Session = Depends(get_db)):
    return db.get(ProviderLocation, user.id)


@router.put(
    "/me/haulage/presence",
    response_model=PresenceOut,
    summary="Provider: go online/offline and report my position",
    description="Send this regularly while online. Only providers who are online and have "
    "reported a position in the last 30 minutes are offered jobs.",
)
def presence(body: PresenceIn, user: User = Provider, db: Session = Depends(get_db)):
    return service.set_presence(
        db,
        user,
        available=body.available,
        latitude=body.latitude,
        longitude=body.longitude,
        mobile_lease=body.mobile_lease,
    )


@router.get(
    "/me/haulage/offers",
    response_model=list[OfferOut],
    summary="Provider: jobs currently offered to me (SOS first)",
)
def offers(user: User = Provider, db: Session = Depends(get_db)) -> list[OfferOut]:
    return [
        OfferOut(
            offer_id=o.id, job_id=j.id, is_sos=j.is_sos, distance_to_pickup_m=o.distance_m,
            pickup_address=j.pickup_address, drop_address=j.drop_address, fare_minor=j.fare_minor,
            expires_at=o.expires_at,
            pickup=PlaceIn(latitude=j.pickup_lat, longitude=j.pickup_lng, address=j.pickup_address),
            drop=PlaceIn(latitude=j.drop_lat, longitude=j.drop_lng, address=j.drop_address),
        )
        for o, j in service.list_offers(db, user)
    ]  # fmt: skip


@router.post(
    "/haulage/offers/{offer_id}/accept",
    response_model=JobOut,
    summary="Provider: accept an offered job (first to accept gets it)",
    responses=error_responses(404, 409, 422),
)
def accept(offer_id: uuid.UUID, user: User = Provider, db: Session = Depends(get_db)):
    return _out(db, service.accept_offer(db, user, offer_id), user)


@router.post(
    "/haulage/offers/{offer_id}/decline",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Provider: decline an offered job",
    responses=error_responses(404),
)
def decline(offer_id: uuid.UUID, user: User = Provider, db: Session = Depends(get_db)) -> None:
    service.decline_offer(db, user, offer_id)


@router.post(
    "/haulage/jobs/{job_id}/start",
    response_model=JobOut,
    summary="Provider: heading to the pickup point",
    responses=error_responses(404, 422),
)
def start(job_id: uuid.UUID, user: User = Provider, db: Session = Depends(get_db)):
    return _out(db, service.start_trip(db, user, job_id), user)


@router.post(
    "/haulage/jobs/{job_id}/pickup",
    response_model=JobOut,
    summary="Provider: vehicle loaded, heading to the drop-off",
    responses=error_responses(404, 422),
)
def pickup(job_id: uuid.UUID, user: User = Provider, db: Session = Depends(get_db)):
    return _out(db, service.pick_up(db, user, job_id), user)


@router.post(
    "/haulage/jobs/{job_id}/complete",
    response_model=JobOut,
    summary="Provider: delivered",
    responses=error_responses(404, 422),
)
def complete(job_id: uuid.UUID, user: User = Provider, db: Session = Depends(get_db)):
    return _out(db, service.complete_job(db, user, job_id), user)


@router.post("/haulage/jobs/{job_id}/tracking-session", response_model=TrackingSessionOut)
def issue_tracking_session(job_id: uuid.UUID, user: User = Provider, db: Session = Depends(get_db)):
    token, expires_at = service.issue_tracking_session(db, user, job_id)
    return TrackingSessionOut(token=token, expires_at=expires_at)


@router.delete("/haulage/jobs/{job_id}/tracking-session", status_code=204)
def revoke_tracking_session(
    job_id: uuid.UUID, user: User = Provider, db: Session = Depends(get_db)
) -> None:
    service.revoke_tracking_session(db, user, job_id)


tracking_bearer = HTTPBearer(auto_error=False)


@router.put("/haulage/jobs/{job_id}/location", status_code=204)
def report_location(
    job_id: uuid.UUID,
    body: JobLocationIn,
    auth: HTTPAuthorizationCredentials | None = Depends(tracking_bearer),
    db: Session = Depends(get_db),
) -> None:
    try:
        if auth is None:
            raise ValueError
        claims = decode_token(auth.credentials, expected_type="tow_location")
        if claims.get("job") != str(job_id):
            raise ValueError
        provider = uuid.UUID(claims["sub"])
        session = uuid.UUID(claims["tracking_session"])
    except (jwt.PyJWTError, ValueError, KeyError) as exc:
        raise Unauthorized(
            "Location session expired or invalid", code="tracking_session_invalid"
        ) from exc
    service.update_job_location(
        db, job_id, provider, session, body.latitude, body.longitude, body.observed_at
    )


# --- Admin -------------------------------------------------------------------------------
@router.get(
    "/admin/haulage/sos",
    response_model=list[SosJobOut],
    summary="Live SOS board (admin)",
    description="Open, paid SOS jobs, longest waiting first.",
    dependencies=[Depends(require_admin)],
)
def sos_board(db: Session = Depends(get_db)):
    return service.sos_board(db)


# --- WebSocket ---------------------------------------------------------------------------
def _authorise_watcher(job_id: uuid.UUID, token: str) -> tuple[dict, float] | None:
    """Blocking helper (runs in a thread): the token's user may watch the job -> snapshot."""
    try:
        claims = decode_token(token, expected_type="access")
        user_id = uuid.UUID(claims["sub"])
        expires = float(claims["exp"])
    except (jwt.PyJWTError, ValueError, KeyError):
        return None
    db = db_module.new_session()
    try:
        user = db.get(User, user_id)
        if user is None or user.status == AccountStatus.SUSPENDED or user.erased_at is not None:
            return None
        if not service.user_may_watch(db, job_id, user):
            return None
        return service.tracking_payload(db, db.get(HaulageJob, job_id)), expires
    finally:
        db.close()


@router.websocket("/ws/jobs/{job_id}/track")
async def track(websocket: WebSocket, job_id: uuid.UUID, token: str = Query("")) -> None:
    """Authenticate in the first frame. Accept the legacy query token during rollout."""
    legacy = bool(token)
    if not legacy:
        await websocket.accept()
        try:
            async with asyncio.timeout(5):
                frame = await websocket.receive_text()
            payload = json.loads(frame) if len(frame) <= 8192 else None
            if isinstance(payload, dict) and payload.get("type") == "auth":
                token = payload.get("token", "")
        except WebSocketDisconnect:
            return
        except (TimeoutError, ValueError):
            token = ""
    if not isinstance(token, str) or not token:
        await websocket.close(code=4401)
        return
    authorised = await run_in_threadpool(_authorise_watcher, job_id, token)
    if authorised is None:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION if legacy else 4401)
        return
    snapshot, expires = authorised
    if legacy:
        await websocket.accept()
    try:
        async with asyncio.timeout(max(0, expires - time.time())):
            await pump(
                websocket, service.hub, job_id, first=snapshot, heartbeat=None if legacy else 20
            )
    except TimeoutError:
        await websocket.close(code=4401)
