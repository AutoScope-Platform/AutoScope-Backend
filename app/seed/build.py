"""Accounts, listings, garages and provider settings for the demo (the "catalogue").

Each function is safe to run again: it looks rows up by a stable natural key (e-mail,
seller + title, owner + VIN) and only creates what is missing.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app.core.permissions import BUSINESS_ROLES, Role
from app.core.security import hash_password
from app.modules.booking import service as booking
from app.modules.catalog import service as catalog
from app.modules.catalog.models import (
    Listing,
    ListingStatus,
    ListingType,
    ServiceRecord,
    Vehicle,
)
from app.modules.haulage import service as haulage
from app.modules.identity import service as identity
from app.modules.identity.models import KycDocType, KycStatus, User, UserRole
from app.modules.orders import service as orders
from app.modules.payments import service as payments
from app.seed import data
from app.seed.helpers import LAGOS, World, back_in_time, logo, photo

# How long ago each kind of account joined (days), so profiles do not all say "joined today".
JOINED = {"staff": 420, "customer": 200, "business": 330}
CUSTOMER_KEYS = {c[0] for c in data.CUSTOMERS}

# Listing age (days) for services and insurance products; the newest of each kind comes first
# in the default browse order, which `scripts/demo.py` relies on.
SERVICE_AGE = {"ola_full_service": 5, "wuse_full_service": 40}
INSURANCE_AGE = {"saferoad_comprehensive": 4}


# ======================================================================================
# People
# ======================================================================================
def _user(world: World, key: str, *, name: str, email: str, phone: str, role: Role,
          city: str, password_hash: str, business: str | None = None,
          two_factor: bool = False, kyc: KycStatus | None = None, joined_days: int = 200) -> User:  # fmt: skip
    db = world.db
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        is_business = role in BUSINESS_ROLES
        joined = world.now - timedelta(days=joined_days)
        user = User(
            full_name=name, business_name=business, email=email, phone=phone, city=city,
            password_hash=password_hash, verified_at=joined, accepted_terms_at=joined,
            two_factor_enabled=two_factor, created_at=joined,
            kyc_status=kyc or (KycStatus.APPROVED if is_business else KycStatus.NOT_REQUIRED),
        )  # fmt: skip
        user.roles = [UserRole(role=role)]
        db.add(user)
        db.commit()
    elif role not in user.active_roles and not any(r.role == role for r in user.roles):
        user.roles.append(UserRole(role=role))
        db.commit()
    world.users[key] = user
    return user


def build_people(world: World, password: str) -> None:
    password_hash = hash_password(password)  # one hash for every demo account (same password)
    for key, name, email, phone, role in data.STAFF:
        _user(world, key, name=name, email=email, phone=phone, role=role, city="Lagos",
              password_hash=password_hash, two_factor=True, joined_days=JOINED["staff"])  # fmt: skip
    for key, name, email, phone, home in data.CUSTOMERS:
        city = data.place(home)[2]
        _user(world, key, name=name, email=email, phone=phone, role=Role.VEHICLE_OWNER,
              city=city, password_hash=password_hash, joined_days=JOINED["customer"])  # fmt: skip
    for key, person, business, email, phone, role, where, _colour in data.BUSINESSES:
        _user(world, key, name=person, email=email, phone=phone, role=role,
              city=data.place(where)[2], password_hash=password_hash, business=business,
              joined_days=JOINED["business"])  # fmt: skip
    key, person, business, email, phone, role, where, _colour = data.PENDING_KYC_BUSINESS
    _user(world, key, name=person, email=email, phone=phone, role=role,
          city=data.place(where)[2], password_hash=password_hash, business=business,
          kyc=KycStatus.NOT_SUBMITTED, joined_days=3)  # fmt: skip

    # Logos for businesses, initials avatars for customers (generated badges, not real logos).
    for key, user in world.users.items():
        is_business = user.has_role(*BUSINESS_ROLES)
        if is_business and not user.logo_key:
            identity.set_picture(world.db, user, "logo", logo(key))
        elif key in CUSTOMER_KEYS and not user.photo_key:
            identity.set_picture(world.db, user, "photo", logo(key))
    _pending_kyc(world)


def _pending_kyc(world: World) -> None:
    """The new parts seller uploads ID, CAC certificate and trade licence: the submission
    waits in the admin's KYC queue (automated checks passed, human review pending)."""
    user = world.u("alaba_spares")
    if user.kyc_status != KycStatus.NOT_SUBMITTED:
        return
    identity.set_kyc_details(world.db, user, id_type="nin", id_number="41928374650",
                             registration_number="RC1873345")  # fmt: skip
    for doc_type, filename in (
        (KycDocType.GOVERNMENT_ID, "nin-slip.pdf"),
        (KycDocType.BUSINESS_REGISTRATION, "cac-certificate.pdf"),
        (KycDocType.LICENCE, "alaba-traders-association-permit.pdf"),
    ):
        identity.upload_kyc_document(
            world.db, user, doc_type, filename, "application/pdf",
            demo_pdf(f"DEMO DOCUMENT - {doc_type.value.replace('_', ' ').title()} - {user.business_name}"),
        )  # fmt: skip


def demo_pdf(text: str) -> bytes:
    """A tiny one-page PDF with a line of text (stand-in for scanned documents)."""
    safe = text.replace("\\", "").replace("(", "").replace(")", "")
    stream = f"BT /F1 14 Tf 60 760 Td ({safe}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)


# ======================================================================================
# Provider settings
# ======================================================================================
def build_provider_settings(world: World) -> None:
    db = world.db
    for key, (bank, code, number) in data.BANKS.items():
        user = world.u(key)
        if payments.get_bank_account(db, user.id) is None:
            payments.set_bank_account(db, user, bank_name=bank, bank_code=code,
                                      account_number=number, account_name=user.display_name)  # fmt: skip
    for key, *_rest in data.BUSINESSES:
        user = world.u(key)
        if user.has_role(Role.MECHANIC) and not booking.get_availability(db, user.id):
            booking.set_availability(db, user, data.working_week())
        if user.has_role(Role.PARTS_PROVIDER) and orders.get_delivery_settings(db, user.id) is None:
            # Same-city dispatch rider, inter-state courier, free above N150,000.
            orders.set_delivery_settings(db, user, same_city_fee_minor=3_500_00,
                                         other_city_fee_minor=12_000_00,
                                         free_over_minor=150_000_00)  # fmt: skip


def set_presence(world: World, key: str, place_key: str, *, available: bool = True,
                 offset: tuple[float, float] = (0.0, 0.0)) -> None:  # fmt: skip
    _addr, _area, _city, lat, lng = data.place(place_key)
    haulage.set_presence(world.db, world.u(key), available=available,
                         latitude=lat + offset[0], longitude=lng + offset[1])  # fmt: skip


# ======================================================================================
# Listings
# ======================================================================================
def _find_listing(world: World, seller: User, title: str) -> Listing | None:
    return world.db.scalar(
        select(Listing).where(
            Listing.seller_id == seller.id,
            Listing.title == title,
            Listing.status != ListingStatus.REMOVED,
        )
    )


def _listing(world: World, key: str, *, seller_key: str, type_: ListingType, title: str,
             description: str, price: int, place_key: str, attributes: dict,
             photos: list[str], status: str = "live", age_days: float = 20,
             vin: str | None = None, sku: str | None = None, fits: list | None = None,
             stock: int | None = None, low_stock: int | None = None) -> Listing:  # fmt: skip
    db = world.db
    seller = world.u(seller_key)
    existing = _find_listing(world, seller, title)
    if existing is not None:
        # Fill in details an older seed left out (it skipped validation), never overwrite edits.
        missing = {k: v for k, v in attributes.items() if k not in (existing.attributes or {})}
        if missing:
            existing.attributes = {**(existing.attributes or {}), **missing}
            db.commit()
        world.listings[key] = existing
        return existing

    _addr, area, city, lat, lng = data.place(place_key)
    with back_in_time(world, age_days):
        listing = catalog.create_listing(db, seller, {
            "type": type_, "title": title, "description": description,
            "price_minor": price * 100, "city": city, "latitude": lat, "longitude": lng,
            "attributes": {**attributes, "area": area}, "vin": vin, "sku": sku,
            "fits": [{"make": m, "model": mo, "year_from": a, "year_to": b} for m, mo, a, b in fits or []],
            "stock": stock, "low_stock_threshold": low_stock,
        })  # fmt: skip
        for name in photos:
            catalog.add_image(db, seller, listing.id, "image/jpeg", photo(name))
        if status != "pending":
            catalog.decide_listing(db, listing.id, approve=True, reason=None,
                                   admin=world.admin, ip=None)  # fmt: skip
            if status in ("reserved", "sold"):
                catalog.set_seller_status(db, seller, listing.id, ListingStatus(status))
    world.listings[key] = listing
    return listing


def build_listings(world: World) -> None:
    for key, v in data.VEHICLES.items():
        _listing(world, key, seller_key=v["seller"], type_=ListingType.VEHICLE, title=v["title"],
                 description=v["description"], price=v["price"], place_key=v["place"],
                 attributes=v["attributes"], photos=v["photos"], status=v.get("status", "live"),
                 age_days=v["age_days"], vin=v["vin"])  # fmt: skip
    for key, p in data.PARTS.items():
        seller_place = next(b[6] for b in data.BUSINESSES if b[0] == p["seller"])
        _listing(world, key, seller_key=p["seller"], type_=ListingType.PART, title=p["title"],
                 description=p["description"], price=p["price"], place_key=seller_place,
                 attributes=p["attributes"], photos=p["photos"], status=p["status"],
                 age_days=p["age_days"], sku=p["sku"], fits=p["fits"], stock=p["stock"],
                 low_stock=p["low_stock"])  # fmt: skip
    for key, (mech, title, price, category, minutes, pricing, photo_name, text) in data.SERVICES.items():  # fmt: skip
        where = next(b[6] for b in data.BUSINESSES if b[0] == mech)
        _listing(world, key, seller_key=mech, type_=ListingType.MECHANIC_SERVICE, title=title,
                 description=text, price=price, place_key=where, photos=[photo_name] if photo_name else [],
                 attributes={"category": category, "duration_minutes": minutes, "pricing": pricing},
                 age_days=SERVICE_AGE.get(key, 15))  # fmt: skip
    for key, (insurer, title, price, cover, months, text) in data.INSURANCE.items():
        where = next(b[6] for b in data.BUSINESSES if b[0] == insurer)
        _listing(world, key, seller_key=insurer, type_=ListingType.INSURANCE_PRODUCT, title=title,
                 description=text, price=price, place_key=where, photos=[],
                 attributes={"cover_type": cover, "term_months": months},
                 age_days=INSURANCE_AGE.get(key, 30))  # fmt: skip


# ======================================================================================
# Garages
# ======================================================================================
def build_garages(world: World) -> None:
    db = world.db
    for key, (owner_key, make, model, year, plate, colour, km, fuel, vin, history) in data.GARAGE.items():  # fmt: skip
        owner = world.u(owner_key)
        vehicle = db.scalar(
            select(Vehicle).where(Vehicle.owner_id == owner.id, Vehicle.vin == vin,
                                  Vehicle.deleted_at.is_(None))
        )  # fmt: skip
        if vehicle is None:
            with back_in_time(world, 180):
                vehicle = catalog.add_vehicle(db, owner, {
                    "vin": vin, "make": make, "model": model, "year": year, "plate_number": plate,
                    "colour": colour, "mileage_km": km - 9_000, "fuel_type": fuel,
                })  # fmt: skip
            for days_ago, text, mileage, cost, workshop in history:
                with back_in_time(world, days_ago):
                    catalog.add_service_record(db, vehicle, {
                        "done_on": (world.now.astimezone(LAGOS)).date(), "description": text,
                        "mileage_km": mileage, "cost_minor": cost * 100, "mechanic_name": workshop,
                    })  # fmt: skip
            vehicle.mileage_km = max(vehicle.mileage_km or 0, km)
            db.commit()
        world.vehicles[key] = vehicle


def service_records_of(world: World, vehicle: Vehicle) -> list[ServiceRecord]:
    return list(
        world.db.scalars(select(ServiceRecord).where(ServiceRecord.vehicle_id == vehicle.id))
    )


def build_catalogue(world: World, password: str) -> None:
    build_people(world, password)
    build_provider_settings(world)
    build_listings(world)
    build_garages(world)
