"""In-app voice calls over Agora.

The server never carries audio. It records who called whom, hands each phone a short-lived
Agora token for one random channel, rings the other person (live event plus push) and
tells both sides when the call is answered, declined or ended.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.core.agora_token.RtcTokenBuilder2 import Role_Publisher, RtcTokenBuilder
from app.core.config import get_settings
from app.core.db import utcnow
from app.core.errors import NotFound, ServiceUnavailable, UnprocessableEntity
from app.core.events import publish
from app.core.realtime import user_events
from app.modules.calls.models import Call, CallStatus
from app.modules.catalog.models import Listing
from app.modules.identity.models import AccountStatus, User

hub = user_events

# How long a call rings before it counts as missed.
RING_SECONDS = 45
# Agora token lifetime. Joining needs a valid token; a call already in progress keeps going.
TOKEN_SECONDS = 2 * 60 * 60
# Fixed Agora user ids: the channel is private to the call, so 1 and 2 are enough.
CALLER_UID, CALLEE_UID = 1, 2

OPEN = (CallStatus.RINGING, CallStatus.ANSWERED)


def _agora() -> tuple[str, str]:
    settings = get_settings()
    if not settings.agora_app_id or not settings.agora_app_certificate:
        raise ServiceUnavailable(
            "In-app calling isn't available right now. Use a phone call instead.",
            code="calls_unavailable",
        )
    return settings.agora_app_id, settings.agora_app_certificate


def join_info(call: Call, user_id: uuid.UUID) -> dict[str, Any]:
    app_id, certificate = _agora()
    uid = CALLER_UID if user_id == call.caller_id else CALLEE_UID
    token = RtcTokenBuilder.build_token_with_uid(
        app_id, certificate, call.channel, uid, Role_Publisher, TOKEN_SECONDS, TOKEN_SECONDS
    )
    return {
        "app_id": app_id,
        "channel": call.channel,
        "token": token,
        "uid": uid,
        "expires_in": TOKEN_SECONDS,
    }


def other_party(call: Call, me: uuid.UUID) -> uuid.UUID:
    return call.callee_id if me == call.caller_id else call.caller_id


def event_payload(call: Call) -> dict[str, Any]:
    return {"type": "call", "call_id": str(call.id), "status": call.status.value}


def _tell_both(call: Call) -> None:
    """Every change after ringing: both apps hear it live, and the callee's phone is told by
    push to stop ringing (it may be locked, with the app closed)."""
    payload = event_payload(call)
    hub.broadcast(call.caller_id, payload)
    hub.broadcast(call.callee_id, payload)
    publish(
        "call.stopped", call_id=str(call.id), callee_id=str(call.callee_id),
        status=call.status.value,
    )  # fmt: skip


def expire_if_stale(db: Session, call: Call) -> Call:
    """A call nobody answered within RING_SECONDS becomes missed."""
    if call.status == CallStatus.RINGING and utcnow() - call.created_at > timedelta(
        seconds=RING_SECONDS
    ):
        call.status, call.ended_at = CallStatus.MISSED, utcnow()
        db.commit()
        _tell_both(call)
    return call


def get_for(db: Session, call_id: uuid.UUID, user: User) -> Call:
    call = db.get(Call, call_id)
    if call is None or user.id not in (call.caller_id, call.callee_id):
        raise NotFound("Call not found.")
    return expire_if_stale(db, call)


def start(db: Session, caller: User, callee_id: uuid.UUID, listing_id: uuid.UUID | None) -> Call:
    _agora()  # fail before ringing anyone if calling is not set up
    if callee_id == caller.id:
        raise UnprocessableEntity("You can't call yourself.")
    callee = db.get(User, callee_id)
    if callee is None or callee.erased_at or callee.status == AccountStatus.SUSPENDED:
        raise NotFound("This person can't be called.")
    if listing_id is not None and db.get(Listing, listing_id) is None:
        listing_id = None
    call = Call(
        caller_id=caller.id,
        callee_id=callee.id,
        listing_id=listing_id,
        channel=f"call-{secrets.token_hex(16)}",
    )
    db.add(call)
    db.commit()
    hub.broadcast(
        callee.id,
        {**event_payload(call), "caller_name": caller.display_name},
    )
    publish(
        "call.started", call_id=str(call.id), caller_id=str(caller.id),
        callee_id=str(callee.id), caller_name=caller.display_name,
    )  # fmt: skip
    return call


def answer(db: Session, call: Call, user: User) -> Call:
    if user.id != call.callee_id:
        raise UnprocessableEntity("Only the person being called can answer.")
    if call.status != CallStatus.RINGING:
        raise UnprocessableEntity("This call has already finished.", code="call_finished")
    _agora()
    call.status, call.answered_at = CallStatus.ANSWERED, utcnow()
    db.commit()
    _tell_both(call)
    return call


def decline(db: Session, call: Call, user: User) -> Call:
    if user.id != call.callee_id:
        raise UnprocessableEntity("Only the person being called can decline.")
    if call.status == CallStatus.RINGING:
        call.status, call.ended_at = CallStatus.DECLINED, utcnow()
        db.commit()
        _tell_both(call)
    return call


def end(db: Session, call: Call, user: User) -> Call:
    """Hang up. Safe to repeat. Hanging up before an answer counts as missed for the callee."""
    if call.status in OPEN:
        call.status = CallStatus.ENDED if call.status == CallStatus.ANSWERED else CallStatus.MISSED
        call.ended_at = utcnow()
        db.commit()
        _tell_both(call)
    return call
