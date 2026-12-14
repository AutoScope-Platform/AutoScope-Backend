"""Request and response bodies for the booking module."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field, model_validator

from app.modules.payments.models import EscrowStatus, TxStatus


class WindowIn(BaseModel):
    weekday: int = Field(ge=0, le=6, description="0 = Monday ... 6 = Sunday.")
    start_minute: int = Field(
        ge=0, le=1439, description="Minutes after midnight, e.g. 480 = 08:00."
    )
    end_minute: int = Field(ge=1, le=1440)


class AvailabilityIn(BaseModel):
    windows: list[WindowIn] = Field(max_length=40)


class WindowOut(WindowIn):
    pass


class SlotsOut(BaseModel):
    date: date
    duration_minutes: int
    slots: list[datetime] = Field(description="Free start times (UTC).")


class BookingIn(BaseModel):
    listing_id: uuid.UUID | None = Field(None, description="A mechanic's priced service.")
    mechanic_id: uuid.UUID | None = Field(None, description="Used with `quote_requested`.")
    vehicle_id: uuid.UUID | None = Field(None, description="A vehicle in your garage.")
    scheduled_for: datetime = Field(description="Start time, with a timezone offset.")
    description: str = Field("", max_length=2000, examples=["Brakes squeal when stopping"])
    quote_requested: bool = False
    expected_price_minor: int | None = Field(None, ge=0)

    @model_validator(mode="after")
    def _needs_target(self) -> BookingIn:
        if not self.listing_id and not self.mechanic_id:
            raise ValueError("Give a listing_id or a mechanic_id")
        if self.scheduled_for.tzinfo is None:
            raise ValueError(
                "scheduled_for needs a timezone offset, e.g. 2026-12-01T10:00:00+01:00"
            )
        return self


class LineIn(BaseModel):
    description: str = Field(min_length=2, max_length=200, examples=["Brake pads (front)"])
    amount_minor: int = Field(ge=0)


class QuoteIn(BaseModel):
    lines: list[LineIn] = Field(min_length=1, max_length=30)
    note: str | None = Field(None, max_length=500)


class ReasonIn(BaseModel):
    reason: str | None = Field(None, max_length=300)


class CancelBookingIn(ReasonIn):
    expected_fee_minor: int | None = Field(None, ge=0)


class QuoteAnswerIn(BaseModel):
    accept: bool
    expected_quote: str | None = Field(None, max_length=64)


class ProposeTimeIn(BaseModel):
    scheduled_for: datetime = Field(description="New start time, with a timezone offset.")
    note: str | None = Field(None, max_length=300, examples=["I am fully booked that morning"])

    @model_validator(mode="after")
    def _tz(self) -> ProposeTimeIn:
        if self.scheduled_for.tzinfo is None:
            raise ValueError(
                "scheduled_for needs a timezone offset, e.g. 2026-12-01T10:00:00+01:00"
            )
        return self


class TimeAnswerIn(BaseModel):
    accept: bool
    expected_time: datetime | None = None


class LineOut(BaseModel):
    description: str
    amount_minor: int


class CancellationTermsOut(BaseModel):
    """What the customer pays if they cancel (FR-9.4). Paid bookings show the terms fixed
    at payment; unpaid ones show the mechanic's current terms."""

    free_until: datetime | None = Field(None, description="Free cancellation until then.")
    late_fee_bps: int = Field(0, description="Share kept after that (2000 = 20%).")
    fee_if_cancelled_now_minor: int = 0


class BookingOut(BaseModel):
    id: uuid.UUID
    transaction_id: uuid.UUID
    ref: str = Field(examples=["BKG-80420"])
    status: TxStatus
    escrow_status: EscrowStatus
    amount_minor: int
    payment_due: bool
    paid_at: datetime | None = None
    customer_name: str | None = None
    mechanic_name: str | None = None
    mechanic_logo_url: str | None = Field(
        None, description="Time-limited link to the business logo (or photo)."
    )
    quote_revision: str | None = None
    actions: list[str] = Field(default_factory=list)
    customer_id: uuid.UUID
    mechanic_id: uuid.UUID
    vehicle_id: uuid.UUID | None
    vehicle_label: str | None = None
    service_title: str
    description: str
    scheduled_for: datetime
    duration_minutes: int
    quote_requested: bool
    quote_note: str | None
    decline_reason: str | None
    proposed_for: datetime | None = Field(
        None, description="A new time the mechanic suggested, waiting for the customer."
    )
    proposal_note: str | None = None
    cancellation: CancellationTermsOut | None = Field(
        None, description="Null once the work has started or the booking is over."
    )
    lines: list[LineOut]
    created_at: datetime


class BookingPage(BaseModel):
    items: list[BookingOut]
    next_cursor: str | None = None


class InvoiceOut(BaseModel):
    ref: str
    issued_to: str
    issued_by: str
    service_title: str
    lines: list[LineOut]
    total_minor: int
    paid: bool
    paid_at: datetime | None
