"""Haulage, towing and SOS (FSD 3.6).

A customer books a tow; the fare is paid up front (held in escrow); nearby providers
are offered the job; the first to accept gets it. As elsewhere, money and status live on
the job's `Transaction`; the job row holds the route, the provider and live position.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from geoalchemy2 import Geography
from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamps, UUIDPrimaryKey, enum_type, ref_column


class ProviderLocation(Base):
    """Where a haulage provider (a truck or driver) is now and whether they take jobs.
    One row per provider; the app sends updates while the provider is online."""

    __tablename__ = "provider_locations"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    available: Mapped[bool] = mapped_column(Boolean, default=False)
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    location: Mapped[Any] = mapped_column(Geography("POINT", srid=4326))  # PostGIS, for dispatch
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class HaulageJob(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "haulage_jobs"

    transaction_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("transactions.id", ondelete="RESTRICT"), unique=True
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    # Empty until a provider accepts.
    provider_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    is_sos: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    # Pay after: the search starts unpaid; the fare is due once a truck accepts and must be
    # paid in the app before the driver loads the car.
    pay_later: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    vehicle_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("vehicles.id", ondelete="SET NULL")
    )
    vehicle_description: Mapped[str] = mapped_column(String(200))
    # What is being towed; the fare depends on it (FR-6.5).
    vehicle_class: Mapped[str] = mapped_column(String(20), default="car", server_default="car")
    notes: Mapped[str | None] = mapped_column(String(500))

    pickup_address: Mapped[str] = mapped_column(String(300))
    pickup_lat: Mapped[float] = mapped_column(Float)
    pickup_lng: Mapped[float] = mapped_column(Float)
    pickup_location: Mapped[Any] = mapped_column(Geography("POINT", srid=4326))
    drop_address: Mapped[str] = mapped_column(String(300))
    drop_lat: Mapped[float] = mapped_column(Float)
    drop_lng: Mapped[float] = mapped_column(Float)
    distance_km: Mapped[float] = mapped_column(Float)
    fare_minor: Mapped[int] = mapped_column(BigInteger)

    # How many times dispatch has searched for a provider (the radius grows each round).
    dispatch_rounds: Mapped[int] = mapped_column(Integer, default=0)
    # Latest position reported by the assigned provider, for tracking.
    last_lat: Mapped[float | None] = mapped_column(Float)
    last_lng: Mapped[float | None] = mapped_column(Float)
    last_location_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tracking_session_id: Mapped[uuid.UUID | None]
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    picked_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # A planned move booked from a quote (see MoveRequest): the provider is only busy from
    # this day, so a move booked for next week does not stop them taking tows today.
    scheduled_for: Mapped[date | None] = mapped_column(Date)


class OfferStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    EXPIRED = "expired"  # timed out, or another provider took the job


class JobOffer(UUIDPrimaryKey, Timestamps, Base):
    """A job offered to one provider. Several providers get the same job; first to accept wins."""

    __tablename__ = "job_offers"

    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("haulage_jobs.id", ondelete="CASCADE"), index=True
    )
    provider_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    distance_m: Mapped[int] = mapped_column(Integer)  # provider -> pickup point
    status: Mapped[OfferStatus] = mapped_column(
        enum_type(OfferStatus), default=OfferStatus.PENDING, index=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # When the provider's app first showed them the request; the customer sees who is looking.
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ======================================================================================
# Haulage moves: planned transport of a car or goods, priced by quotes
# ======================================================================================
class MoveKind(StrEnum):
    VEHICLE = "vehicle"
    GOODS = "goods"


class MoveStatus(StrEnum):
    OPEN = "open"  # taking quotes
    BOOKED = "booked"  # a quote was accepted: the work runs as a HaulageJob
    CANCELLED = "cancelled"


class QuoteStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DECLINED = "declined"  # another quote was accepted, or the request was cancelled
    WITHDRAWN = "withdrawn"


class MoveRequest(UUIDPrimaryKey, Timestamps, Base):
    """A customer's planned move (haulage). Tow and haulage companies quote; the customer
    accepts one, which creates a HaulageJob with that company and price, paid into escrow."""

    __tablename__ = "haulage_moves"

    ref_no: Mapped[int] = ref_column(start=7000)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[MoveKind] = mapped_column(enum_type(MoveKind))
    status: Mapped[MoveStatus] = mapped_column(
        enum_type(MoveStatus), default=MoveStatus.OPEN, index=True
    )
    vehicle_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("vehicles.id", ondelete="SET NULL")
    )
    # What is moving: "Black Toyota Corolla 2014" or "Generator and 20 bags of cement".
    description: Mapped[str] = mapped_column(String(300))
    vehicle_class: Mapped[str | None] = mapped_column(String(20))
    # Vehicles only: does it drive? A car that doesn't needs a winch or a crane.
    drivable: Mapped[bool | None] = mapped_column(Boolean)
    notes: Mapped[str | None] = mapped_column(String(500))
    pickup_address: Mapped[str] = mapped_column(String(300))
    pickup_lat: Mapped[float] = mapped_column(Float)
    pickup_lng: Mapped[float] = mapped_column(Float)
    pickup_location: Mapped[Any] = mapped_column(Geography("POINT", srid=4326))
    drop_address: Mapped[str] = mapped_column(String(300))
    drop_lat: Mapped[float] = mapped_column(Float)
    drop_lng: Mapped[float] = mapped_column(Float)
    distance_km: Mapped[float] = mapped_column(Float)
    move_date: Mapped[date] = mapped_column(Date, index=True)
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("haulage_jobs.id", ondelete="SET NULL")
    )

    @property
    def ref(self) -> str:
        return f"MOV-{self.ref_no}"


class MoveQuote(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "haulage_move_quotes"
    # One quote per company per request; sending again revises it.
    __table_args__ = (UniqueConstraint("move_id", "provider_id"),)

    move_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("haulage_moves.id", ondelete="CASCADE"), index=True
    )
    provider_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    price_minor: Mapped[int] = mapped_column(BigInteger)
    note: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[QuoteStatus] = mapped_column(
        enum_type(QuoteStatus), default=QuoteStatus.PENDING, index=True
    )
