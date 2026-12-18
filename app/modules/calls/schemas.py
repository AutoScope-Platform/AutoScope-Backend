"""Request and response shapes for in-app calls."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.modules.calls.models import CallStatus


class StartCallIn(BaseModel):
    callee_id: uuid.UUID
    listing_id: uuid.UUID | None = None


class PersonOut(BaseModel):
    id: uuid.UUID
    name: str


class JoinOut(BaseModel):
    """What the app needs to join the Agora channel. The token expires after a while."""

    app_id: str
    channel: str
    token: str
    uid: int
    expires_in: int


class CallOut(BaseModel):
    id: uuid.UUID
    status: CallStatus
    caller: PersonOut
    callee: PersonOut
    listing_id: uuid.UUID | None
    listing_title: str | None = None
    created_at: datetime
    answered_at: datetime | None
    ended_at: datetime | None
    # Present when the person asking may join the call now (caller, or callee answering).
    join: JoinOut | None = None
