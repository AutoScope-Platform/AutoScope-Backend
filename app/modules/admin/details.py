"""Detail views for the admin console: a business's whole profile, and one order or job with
its people, money, payments, disputes and history. Read-only; decisions stay in their modules.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.audit import AuditLog
from app.core.errors import NotFound
from app.modules.booking.models import Booking
from app.modules.catalog.models import Listing, ListingStatus
from app.modules.haulage.models import HaulageJob
from app.modules.identity import service as identity
from app.modules.identity.models import User
from app.modules.insurance.models import Application
from app.modules.orders.models import Order
from app.modules.payments import service as payments
from app.modules.payments.models import (
    BankAccount,
    Dispute,
    Payment,
    Refund,
    Transaction,
    TransactionKind,
)
from app.modules.reviews import service as reviews


def _person(user: User | None) -> dict[str, Any] | None:
    if user is None:
        return None
    return {
        "id": user.id,
        "ref": user.ref,
        "name": user.display_name,
        "contact_name": user.full_name,
        "email": user.email,
        "phone": user.phone,
        "city": user.city,
        "kyc_status": user.kyc_status,
    }


def business_profile(db: Session, user_id: uuid.UUID) -> dict[str, Any]:
    user = db.get(User, user_id)
    if user is None:
        raise NotFound("Account not found", code="user_not_found")
    bank = db.scalar(select(BankAccount).where(BankAccount.user_id == user.id))
    submission = identity.latest_submission(db, user)
    listing_counts = dict(
        db.execute(
            select(Listing.status, func.count())
            .where(Listing.seller_id == user.id)
            .group_by(Listing.status)
        ).all()
    )
    as_customer = db.scalar(
        select(func.count()).select_from(Transaction).where(Transaction.customer_id == user.id)
    )
    as_provider = db.scalar(
        select(func.count()).select_from(Transaction).where(Transaction.provider_id == user.id)
    )
    rating = reviews.ratings_for(db, [user.id]).get(user.id)
    return {
        "user_id": user.id,
        "business_name": user.business_name,
        "contact_name": user.full_name,
        "city": user.city,
        "logo_url": user.logo_url,
        "photo_url": user.vendor_image_url,
        "verified_at": user.verified_at,
        "bank": (
            {
                "bank_name": bank.bank_name,
                "bank_code": bank.bank_code,
                "account_name": bank.account_name,
                "account_last4": bank.account_number[-4:],
            }
            if bank
            else None
        ),
        "kyc": identity.kyc_to_out(submission, with_urls=True) if submission else None,
        "listings": {
            str(k.value if hasattr(k, "value") else k): v for k, v in listing_counts.items()
        },
        "live_listings": listing_counts.get(ListingStatus.LIVE, 0),
        "orders_as_customer": as_customer or 0,
        "orders_as_provider": as_provider or 0,
        "rating_average": rating[0] if rating else None,
        "rating_count": rating[1] if rating else 0,
    }


def _details(db: Session, tx: Transaction) -> dict[str, Any]:
    """What was bought or booked, depending on the kind of transaction."""
    if tx.kind in (TransactionKind.PARTS_ORDER, TransactionKind.VEHICLE_SALE):
        order = db.scalar(select(Order).where(Order.transaction_id == tx.id))
        if order is None:
            return {}
        return {
            "items": [
                {
                    "title": i.title,
                    "quantity": i.quantity,
                    "unit_price_minor": i.unit_price_minor,
                    "listing_id": i.listing_id,
                }
                for i in order.items
            ],
            "delivery_address": order.delivery_address,
            "delivery_city": order.delivery_city,
            "contact_phone": order.contact_phone,
            "delivery_fee_minor": order.delivery_fee_minor,
            "tracking_note": order.tracking_note,
            "shipped_at": order.shipped_at,
        }
    if tx.kind == TransactionKind.SERVICE_BOOKING:
        booking = db.scalar(select(Booking).where(Booking.transaction_id == tx.id))
        if booking is None:
            return {}
        return {
            "service": booking.service_title,
            "description": booking.description,
            "scheduled_for": booking.scheduled_for,
            "duration_minutes": booking.duration_minutes,
            "quote_requested": booking.quote_requested,
            "quote_note": booking.quote_note,
            "decline_reason": booking.decline_reason,
        }
    if tx.kind == TransactionKind.HAULAGE_JOB:
        job = db.scalar(select(HaulageJob).where(HaulageJob.transaction_id == tx.id))
        if job is None:
            return {}
        return {
            "vehicle": job.vehicle_description,
            "vehicle_class": job.vehicle_class,
            "notes": job.notes,
            "pickup": {"address": job.pickup_address, "lat": job.pickup_lat, "lng": job.pickup_lng},
            "drop": {"address": job.drop_address, "lat": job.drop_lat, "lng": job.drop_lng},
            "distance_km": round(job.distance_km, 1),
            "fare_minor": job.fare_minor,
            "dispatch_rounds": job.dispatch_rounds,
            "scheduled_for": job.scheduled_for,
            "accepted_at": job.accepted_at,
            "picked_up_at": job.picked_up_at,
            "last_location_at": job.last_location_at,
        }
    if tx.kind == TransactionKind.POLICY_PURCHASE:
        app = db.scalar(select(Application).where(Application.transaction_id == tx.id))
        if app is None:
            return {}
        return {
            "product": app.product_title,
            "cover_type": app.cover_type,
            "vehicle": app.vehicle_summary,
            "term_months": app.term_months,
            "premium_minor": app.premium_minor,
            "decline_reason": app.decline_reason,
        }
    return {}


def transaction_detail(db: Session, reference: str) -> dict[str, Any]:
    tx = payments.get_transaction_by_ref(db, reference)
    people = {u.id: u for u in db.scalars(select(User).where(User.id.in_(
        [i for i in (tx.customer_id, tx.provider_id) if i]
    )))}  # fmt: skip
    pays = db.scalars(
        select(Payment).where(Payment.transaction_id == tx.id).order_by(Payment.created_at)
    ).all()
    refunds = db.scalars(select(Refund).where(Refund.transaction_id == tx.id)).all()
    disputes = db.scalars(
        select(Dispute).where(Dispute.transaction_id == tx.id).order_by(Dispute.created_at)
    ).all()

    timeline: list[dict[str, Any]] = [{"at": tx.created_at, "label": "Created"}]
    for at, text in (
        (tx.paid_at, "Paid into escrow" if tx.uses_escrow else "Paid"),
        (tx.completed_at, "Completed"),
        (tx.released_at, "Escrow released to the provider"),
    ):
        if at:
            timeline.append({"at": at, "label": text})
    for d in disputes:
        timeline.append({"at": d.created_at, "label": f"Dispute opened: {d.reason}"})
        if d.resolved_at:
            timeline.append({"at": d.resolved_at, "label": "Dispute resolved"})
    for r in refunds:
        timeline.append({"at": r.created_at, "label": f"Refunded: {r.reason}"})
    staff_actions = db.scalars(
        select(AuditLog)
        .where(or_(AuditLog.target == tx.ref, AuditLog.target.ilike(f"%{tx.ref}%")))
        .order_by(AuditLog.created_at)
        .limit(50)
    ).all()
    for a in staff_actions:
        timeline.append({"at": a.created_at, "label": a.action, "by": a.actor_name})
    timeline.sort(key=lambda e: e["at"] or datetime.min)

    return {
        "transaction": tx,
        "customer": _person(people.get(tx.customer_id)),
        "provider": _person(people.get(tx.provider_id)) if tx.provider_id else None,
        "commission_rate_bps": tx.commission_rate_bps,
        "provider_net_minor": tx.provider_net_minor,
        "uses_escrow": tx.uses_escrow,
        "released_at": tx.released_at,
        "details": _details(db, tx),
        "payments": [
            {
                "reference": p.reference,
                "method": p.method,
                "gateway": p.gateway,
                "status": p.status,
                "amount_minor": p.amount_minor,
                "paid_at": p.paid_at,
                "created_at": p.created_at,
            }
            for p in pays
        ],
        "refunds": [
            {"amount_minor": r.amount_minor, "reason": r.reason, "created_at": r.created_at}
            for r in refunds
        ],
        "disputes": [
            {
                "id": d.id,
                "ref": d.ref,
                "status": d.status,
                "reason": d.reason,
                "outcome": d.outcome,
                "created_at": d.created_at,
            }
            for d in disputes
        ],
        "timeline": timeline,
    }
