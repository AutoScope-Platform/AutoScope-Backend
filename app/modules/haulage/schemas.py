"""Request and response bodies for the haulage module."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field

from app.modules.payments.models import EscrowStatus, TxStatus


class PlaceIn(BaseModel):
    latitude: float = Field(ge=-90, le=90, examples=[6.5244])
    longitude: float = Field(ge=-180, le=180, examples=[3.3792])
    address: str = Field("", max_length=300, examples=["Third Mainland Bridge, Lagos"])


VehicleClass = Literal["motorcycle", "car", "suv", "van", "truck"]


class NearbyTruckOut(BaseModel):
    provider_id: uuid.UUID
    name: str
    logo_url: str | None = None
    distance_km: float = Field(description="Straight-line distance, rounded to 0.1 km.")
    latitude: float = Field(description="Approximate: rounded to about 1 km, never exact.")
    longitude: float = Field(description="Approximate: rounded to about 1 km, never exact.")
    haulage: bool = Field(
        False, description="Also carries goods and cars (has quoted on haulage moves)."
    )


class NearbyTrucksOut(BaseModel):
    items: list[NearbyTruckOut]


class EstimateOut(BaseModel):
    distance_km: float
    fare_minor: int
    sos: bool
    vehicle_class: VehicleClass = "car"


class JobIn(BaseModel):
    expected_fare_minor: int | None = Field(None, ge=0)
    pickup: PlaceIn
    drop: PlaceIn
    vehicle_id: uuid.UUID | None = Field(None, description="A vehicle in your garage.")
    vehicle_description: str = Field("", max_length=200, examples=["Black Toyota Corolla 2014"])
    notes: str | None = Field(None, max_length=500)
    sos: bool = Field(False, description="Emergency: priority dispatch at a higher fare.")
    vehicle_class: VehicleClass = Field(
        "car",
        description="motorcycle, car, suv, van (incl. pick-ups, minibuses) or truck (incl. buses).",
    )
    pay_later: bool = Field(
        False,
        description="Pay after: the search starts now; pay in the app once a truck accepts, "
        "before the car is loaded. Otherwise pay first and the search starts after payment.",
    )


class JobOut(BaseModel):
    id: uuid.UUID
    transaction_id: uuid.UUID
    ref: str = Field(examples=["JOB-80501"])
    status: TxStatus
    escrow_status: EscrowStatus
    is_sos: bool
    payment_due: bool
    pay_later: bool = False
    customer_id: uuid.UUID
    provider_id: uuid.UUID | None
    vehicle_description: str
    vehicle_class: VehicleClass = "car"
    pickup_address: str
    drop_address: str
    distance_km: float
    fare_minor: int
    created_at: datetime
    pickup: PlaceIn | None = None
    drop: PlaceIn | None = None
    paid_at: datetime | None = None
    provider_name: str | None = None
    provider_logo_url: str | None = Field(
        None, description="Time-limited link to the business logo (or photo)."
    )
    actions: list[str] = Field(default_factory=list)
    scheduled_for: date | None = Field(
        None, description="Set on a planned move booked from a quote: the moving day."
    )


class JobPage(BaseModel):
    items: list[JobOut]
    next_cursor: str | None = None


class PresenceIn(BaseModel):
    available: bool
    mobile_lease: bool = False
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class PresenceOut(BaseModel):
    available: bool
    latitude: float
    longitude: float
    updated_at: datetime
    lease_expires_at: datetime | None = None


class TrackingSessionOut(BaseModel):
    token: str
    expires_at: datetime


class JobLocationIn(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    observed_at: AwareDatetime


class OfferOut(BaseModel):
    offer_id: uuid.UUID
    job_id: uuid.UUID
    is_sos: bool
    distance_to_pickup_m: int
    pickup_address: str
    drop_address: str
    fare_minor: int
    expires_at: datetime
    pickup: PlaceIn = Field(description="Map pin for the pickup, so the driver sees it first.")
    drop: PlaceIn = Field(description="Map pin for the drop-off.")


class CancelIn(BaseModel):
    reason: str | None = Field(None, max_length=200)


class ProviderLocationOut(BaseModel):
    latitude: float
    longitude: float
    at: datetime


class TrackingOut(BaseModel):
    job_id: uuid.UUID
    status: TxStatus
    provider_location: ProviderLocationOut | None
    remaining_km: float | None
    eta_minutes: int | None
    status_at: datetime | None = None


class SosJobOut(BaseModel):
    job_id: uuid.UUID
    ref: str
    status: TxStatus
    customer: str
    provider: str | None
    pickup_address: str
    waiting_minutes: int
    fare_minor: int


# --- Haulage moves (planned transport, priced by quotes) ------------------------------
class MoveIn(BaseModel):
    kind: Literal["vehicle", "goods"] = "vehicle"
    pickup: PlaceIn
    drop: PlaceIn
    move_date: date = Field(description="The day to collect. Today or up to 180 days ahead.")
    description: str = Field(
        "",
        max_length=300,
        examples=["Black Toyota Corolla 2014", "Generator and 20 bags of cement"],
    )
    vehicle_id: uuid.UUID | None = Field(None, description="A vehicle in your garage.")
    vehicle_class: VehicleClass | None = Field(None, description="Vehicles only.")
    drivable: bool | None = Field(None, description="Vehicles only: does it drive?")
    notes: str | None = Field(None, max_length=500)


class QuoteIn(BaseModel):
    price_minor: int = Field(ge=100_00, le=100_000_000_00, description="In kobo.")
    note: str | None = Field(None, max_length=500, examples=["Open carrier, 2 days to Abuja"])


class QuoteOut(BaseModel):
    id: uuid.UUID
    provider_id: uuid.UUID
    provider_name: str
    provider_logo_url: str | None = None
    jobs_done: int = Field(0, description="Haulage jobs this company has completed.")
    rating_average: float = Field(0.0, description="Average stars from reviews (0 when none).")
    rating_count: int = Field(0, description="How many reviews the company has.")
    price_minor: int
    note: str | None
    status: Literal["pending", "accepted", "declined", "withdrawn"]
    updated_at: datetime


class MoveOut(BaseModel):
    id: uuid.UUID
    ref: str = Field(examples=["MOV-7001"])
    kind: Literal["vehicle", "goods"]
    status: Literal["open", "booked", "cancelled", "expired"]
    description: str
    vehicle_class: VehicleClass | None
    drivable: bool | None
    notes: str | None
    pickup: PlaceIn
    drop: PlaceIn
    distance_km: float
    move_date: date
    created_at: datetime
    job_id: uuid.UUID | None
    quote_count: int = Field(description="Quotes still on offer.")
    quotes: list[QuoteOut] = Field(
        default_factory=list, description="The customer sees every quote; a company only its own."
    )
    actions: list[str] = Field(default_factory=list)
    mine: bool = Field(False, description="True for the customer who posted it.")


class MoveList(BaseModel):
    items: list[MoveOut]


class BookedOut(BaseModel):
    move: MoveOut
    job: JobOut


class SearchCompanyOut(BaseModel):
    name: str
    distance_km: float = Field(description="From the company's truck to the pickup, rounded.")
    status: str = Field(description="pending, accepted, declined or expired.")
    seen: bool = Field(description="The company's app has shown them the request.")


class SearchProgressOut(BaseModel):
    status: str
    paid: bool = Field(description="Trucks are only asked once the fare is paid into escrow.")
    round: int
    max_rounds: int
    radius_km: float
    pay_later: bool = False
    gives_up_at: datetime = Field(description="The request is cancelled if nobody accepts by then.")
    companies: list[SearchCompanyOut]
