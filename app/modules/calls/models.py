"""In-app voice calls between two people (Agora). One row per call attempt."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamps, UUIDPrimaryKey, enum_type


class CallStatus(StrEnum):
    RINGING = "ringing"
    ANSWERED = "answered"
    DECLINED = "declined"
    MISSED = "missed"  # nobody answered in time, or the caller hung up first
    ENDED = "ended"


class Call(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "calls"

    caller_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    callee_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # What the call is about (optional), shown on the ringing screen.
    listing_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("listings.id", ondelete="SET NULL")
    )
    # The Agora channel both phones join; random, so it cannot be guessed.
    channel: Mapped[str] = mapped_column(String(64), unique=True)
    status: Mapped[CallStatus] = mapped_column(
        enum_type(CallStatus), default=CallStatus.RINGING, index=True
    )
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
