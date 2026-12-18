"""In-app voice call endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import error_responses
from app.core.ratelimit import rate_limit
from app.modules.calls import service
from app.modules.calls.models import Call
from app.modules.calls.schemas import CallOut, JoinOut, PersonOut, StartCallIn
from app.modules.catalog.models import Listing
from app.modules.identity.deps import CurrentUser
from app.modules.identity.models import User

router = APIRouter(prefix="/calls", tags=["Calls"])

# Stops a script ringing someone over and over.
START_LIMIT = [Depends(rate_limit("call-start", 20, 600))]


def _out(db: Session, call: Call, me: User, join: bool = False) -> CallOut:
    caller, callee = db.get(User, call.caller_id), db.get(User, call.callee_id)
    listing = db.get(Listing, call.listing_id) if call.listing_id else None
    return CallOut(
        id=call.id,
        status=call.status,
        caller=PersonOut(
            id=call.caller_id, name=caller.display_name if caller else "AutoScope user"
        ),
        callee=PersonOut(
            id=call.callee_id, name=callee.display_name if callee else "AutoScope user"
        ),
        listing_id=call.listing_id,
        listing_title=listing.title if listing else None,
        created_at=call.created_at,
        answered_at=call.answered_at,
        ended_at=call.ended_at,
        join=JoinOut(**service.join_info(call, me.id)) if join else None,
    )


@router.post(
    "",
    response_model=CallOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=START_LIMIT,
    responses=error_responses(404, 422, 429, 503),
    summary="Start a voice call",
)
def start_call(body: StartCallIn, user: CurrentUser, db: Session = Depends(get_db)) -> CallOut:
    """Rings the other person and returns what the caller needs to join the channel."""
    call = service.start(db, user, body.callee_id, body.listing_id)
    return _out(db, call, user, join=True)


@router.get("/{call_id}", response_model=CallOut, responses=error_responses(404), summary="A call")
def get_call(call_id: uuid.UUID, user: CurrentUser, db: Session = Depends(get_db)) -> CallOut:
    return _out(db, service.get_for(db, call_id, user), user)


@router.post(
    "/{call_id}/answer",
    response_model=CallOut,
    responses=error_responses(404, 422, 503),
    summary="Answer a ringing call",
)
def answer_call(call_id: uuid.UUID, user: CurrentUser, db: Session = Depends(get_db)) -> CallOut:
    call = service.answer(db, service.get_for(db, call_id, user), user)
    return _out(db, call, user, join=True)


@router.post(
    "/{call_id}/decline",
    response_model=CallOut,
    responses=error_responses(404, 422),
    summary="Decline a ringing call",
)
def decline_call(call_id: uuid.UUID, user: CurrentUser, db: Session = Depends(get_db)) -> CallOut:
    return _out(db, service.decline(db, service.get_for(db, call_id, user), user), user)


@router.post(
    "/{call_id}/end", response_model=CallOut, responses=error_responses(404), summary="Hang up"
)
def end_call(call_id: uuid.UUID, user: CurrentUser, db: Session = Depends(get_db)) -> CallOut:
    return _out(db, service.end(db, service.get_for(db, call_id, user), user), user)
