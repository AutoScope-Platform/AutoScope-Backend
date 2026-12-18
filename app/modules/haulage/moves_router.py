"""Haulage moves: planned transport of a car or goods, priced by quotes (see moves.py)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import error_responses
from app.core.permissions import Capability
from app.modules.haulage import moves
from app.modules.haulage.models import MoveQuote, MoveRequest, MoveStatus, QuoteStatus
from app.modules.haulage.router import _out as job_out
from app.modules.haulage.schemas import (
    BookedOut,
    MoveIn,
    MoveList,
    MoveOut,
    PlaceIn,
    QuoteIn,
    QuoteOut,
)
from app.modules.identity.deps import CurrentUser, require_capability, user_rate_limit
from app.modules.identity.models import User
from app.modules.reviews.models import RatingSummary

router = APIRouter(tags=["Haulage moves"])

Customer = Depends(require_capability(Capability.PURCHASE))
Provider = Depends(require_capability(Capability.OFFER_HAULAGE))
POST_LIMIT = [Depends(user_rate_limit("move-post", 10, 3600))]


def _quote(
    quote: MoveQuote, provider: User | None, done: int, rating: RatingSummary | None
) -> QuoteOut:
    return QuoteOut(
        id=quote.id, provider_id=quote.provider_id,
        provider_name=provider.display_name if provider else "AutoScope company",
        provider_logo_url=provider.vendor_image_url if provider else None, jobs_done=done,
        rating_average=round(rating.average, 1) if rating else 0.0,
        rating_count=rating.count if rating else 0,
        price_minor=quote.price_minor, note=quote.note, status=quote.status.value,
        updated_at=quote.updated_at,
    )  # fmt: skip


def _move(db: Session, move: MoveRequest, viewer: User) -> MoveOut:
    owner = move.customer_id == viewer.id
    shown = moves.shown_status(move)
    if owner:
        quotes = moves.visible_quotes(db, move)
    else:
        mine = moves.my_quote(db, move.id, viewer.id)
        quotes = [mine] if mine else []
    companies = {q.provider_id: db.get(User, q.provider_id) for q in quotes}
    done = moves.jobs_done(db, list(companies))
    ratings = {q.provider_id: db.get(RatingSummary, q.provider_id) for q in quotes}
    actions: list[str] = []
    if owner and shown == "open":
        actions.append("cancel")
        if any(q.status == QuoteStatus.PENDING for q in quotes):
            actions.append("accept")
    if not owner and shown == "open" and moves.is_provider(viewer):
        actions.append("quote")
        if quotes and quotes[0].status == QuoteStatus.PENDING:
            actions.append("withdraw")
    return MoveOut(
        id=move.id, ref=move.ref, kind=move.kind.value, status=shown,
        description=move.description, vehicle_class=move.vehicle_class, drivable=move.drivable,
        notes=move.notes,
        pickup=PlaceIn(latitude=move.pickup_lat, longitude=move.pickup_lng, address=move.pickup_address),
        drop=PlaceIn(latitude=move.drop_lat, longitude=move.drop_lng, address=move.drop_address),
        distance_km=move.distance_km, move_date=move.move_date, created_at=move.created_at,
        job_id=move.job_id if owner or move.status == MoveStatus.BOOKED else None,
        quote_count=moves.live_quote_count(db, move.id),
        quotes=[
            _quote(q, companies.get(q.provider_id), done.get(q.provider_id, 0), ratings.get(q.provider_id))
            for q in quotes
        ],
        actions=actions, mine=owner,
    )  # fmt: skip


@router.post(
    "/haulage/moves",
    response_model=MoveOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=POST_LIMIT,
    responses=error_responses(404, 422, 429),
    summary="Ask for haulage quotes",
    description="Post a planned move of a car or goods. Nearby tow and haulage companies are "
    "told and send quotes; accept one with `POST /haulage/moves/{id}/quotes/{quote_id}/accept`.",
)
def create_move(body: MoveIn, user: User = Customer, db: Session = Depends(get_db)) -> MoveOut:
    move = moves.create_move(
        db, user, kind=moves.MoveKind(body.kind),
        pickup=(body.pickup.latitude, body.pickup.longitude, body.pickup.address),
        drop=(body.drop.latitude, body.drop.longitude, body.drop.address),
        move_date=body.move_date, description=body.description, vehicle_id=body.vehicle_id,
        vehicle_class=body.vehicle_class, drivable=body.drivable, notes=body.notes,
    )  # fmt: skip
    return _move(db, move, user)


@router.get("/haulage/moves", response_model=MoveList, summary="My haulage requests")
def my_moves(user: CurrentUser, db: Session = Depends(get_db)) -> MoveList:
    return MoveList(items=[_move(db, m, user) for m in moves.list_mine(db, user)])


@router.get(
    "/haulage/moves/board",
    response_model=MoveList,
    summary="Open haulage requests to quote on (companies)",
)
def move_board(
    lat: float | None = Query(None, ge=-90, le=90),
    lng: float | None = Query(None, ge=-180, le=180),
    user: User = Provider,
    db: Session = Depends(get_db),
) -> MoveList:
    return MoveList(items=[_move(db, m, user) for m in moves.board(db, user, lat, lng)])


@router.get(
    "/haulage/moves/{move_id}",
    response_model=MoveOut,
    responses=error_responses(404),
    summary="A haulage request",
)
def get_move(move_id: uuid.UUID, user: CurrentUser, db: Session = Depends(get_db)) -> MoveOut:
    return _move(db, moves.get_move(db, move_id, user), user)


@router.post(
    "/haulage/moves/{move_id}/cancel",
    response_model=MoveOut,
    responses=error_responses(404, 422),
    summary="Stop taking quotes",
)
def cancel_move(move_id: uuid.UUID, user: CurrentUser, db: Session = Depends(get_db)) -> MoveOut:
    return _move(db, moves.cancel_move(db, user, move_id), user)


@router.put(
    "/haulage/moves/{move_id}/quote",
    response_model=MoveOut,
    responses=error_responses(403, 404, 422),
    summary="Send or revise your quote (companies)",
)
def send_quote(
    move_id: uuid.UUID, body: QuoteIn, user: User = Provider, db: Session = Depends(get_db)
) -> MoveOut:
    moves.send_quote(db, user, move_id, body.price_minor, body.note)
    return _move(db, moves.get_move(db, move_id, user), user)


@router.delete(
    "/haulage/moves/{move_id}/quote",
    response_model=MoveOut,
    responses=error_responses(404, 409),
    summary="Withdraw your quote (companies)",
)
def withdraw_quote(
    move_id: uuid.UUID, user: User = Provider, db: Session = Depends(get_db)
) -> MoveOut:
    moves.withdraw_quote(db, user, move_id)
    return _move(db, moves.get_move(db, move_id, user), user)


@router.post(
    "/haulage/moves/{move_id}/quotes/{quote_id}/accept",
    response_model=BookedOut,
    responses=error_responses(404, 422),
    summary="Book the move with this quote",
    description="Creates the job with that company at the quoted price. Pay it with "
    "`POST /payments` using the job's `transaction_id`; the money is held until delivery.",
)
def accept_quote(
    move_id: uuid.UUID, quote_id: uuid.UUID, user: User = Customer, db: Session = Depends(get_db)
) -> BookedOut:
    job = moves.accept_quote(db, user, move_id, quote_id)
    move = moves.get_move(db, move_id, user)
    return BookedOut(move=_move(db, move, user), job=job_out(db, job, user))
