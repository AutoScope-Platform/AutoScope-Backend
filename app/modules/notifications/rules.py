"""Which events notify whom, and what the message says.

Each rule is a function `(db, payload) -> list[Notice]`. To notify about a new event:
1. make sure the owning service publishes it (`publish("thing.happened", ...)`),
2. add a function here and list it in `RULES`.

Keep the wording short: it becomes a push notification title and body.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.modules.catalog.models import Listing
from app.modules.payments.models import Dispute, Transaction


@dataclass
class Notice:
    user_id: uuid.UUID
    title: str
    body: str
    data: dict[str, str] = field(default_factory=dict)
    # Channels beyond the in-app list. "push" is cheap; "sms" and "email" are for things
    # people must not miss (money, verification).
    channels: tuple[str, ...] = ("push",)
    inbox: bool = True  # False = push only (chat messages have their own inbox)


Rule = Callable[[Session, dict[str, Any]], list[Notice]]


def _uid(value: str | None) -> uuid.UUID | None:
    return uuid.UUID(value) if value else None


def _tx(db: Session, payload: dict) -> Transaction | None:
    return db.get(Transaction, _uid(payload.get("transaction_id")))


# --- Listings and enquiries ------------------------------------------------------------
def listing_approved(db, p):
    return [
        Notice(
            _uid(p["seller_id"]),
            "Your listing is live",
            f"{p['ref']} is now visible to buyers.",
            {"listing_id": p["listing_id"]},
        )
    ]


def listing_rejected(db, p):
    listing = db.get(Listing, _uid(p["listing_id"]))
    why = f" Reason: {listing.rejection_reason}" if listing and listing.rejection_reason else ""
    return [
        Notice(
            _uid(p["seller_id"]),
            "Your listing was not approved",
            f"{p['ref']} needs changes.{why}",
            {"listing_id": p["listing_id"]},
        )
    ]


def listing_suspended(db, p):
    return [
        Notice(
            _uid(p["seller_id"]),
            "A listing was taken down",
            "One of your listings was suspended. Open it to see why.",
            {"listing_id": p["listing_id"]},
            ("push", "email"),
        )
    ]


INQUIRY_TITLES = {
    "question": ("New enquiry", "Someone asked about {title}."),
    "offer": ("New offer", "Someone made an offer on {title}."),
    "inspection": ("Inspection request", "Someone wants to inspect {title}."),
    "test_drive": ("Test drive request", "Someone wants to test-drive {title}."),
}


def _when(iso: str | None) -> str:
    """A viewing time in Lagos time, e.g. 'Sat 6 Dec, 10:00'."""
    if not iso:
        return ""
    from datetime import datetime, timedelta, timezone  # noqa: PLC0415

    local = datetime.fromisoformat(iso).astimezone(timezone(timedelta(hours=1)))
    return f"{local:%a} {local.day} {local:%b, %H:%M}"  # no %-d: it fails on Windows


def inquiry_created(db, p):
    listing = db.get(Listing, _uid(p["listing_id"]))
    if listing is None:
        return []
    title, body = INQUIRY_TITLES.get(p.get("kind") or "question", INQUIRY_TITLES["question"])
    channels = ("push", "sms") if p.get("kind") in ("inspection", "test_drive") else ("push",)
    return [
        Notice(
            listing.seller_id, title, body.format(title=listing.title),
            {"listing_id": p["listing_id"], "inquiry_id": p["inquiry_id"]}, channels,
        )
    ]  # fmt: skip


def inquiry_answered(db, p):
    verb = "accepted" if p["accepted"] else "declined"
    kind = p.get("kind") or "question"
    if kind in ("inspection", "test_drive") and p["accepted"]:
        what = "Inspection" if kind == "inspection" else "Test drive"
        title, body = f"{what} confirmed", f"See you on {_when(p.get('viewing_at'))} (Lagos time)."
        channels = ("push", "sms")
    else:
        noun = {"offer": "offer", "inspection": "inspection request",
                "test_drive": "test drive request"}.get(kind, "question")  # fmt: skip
        title, body, channels = f"Seller {verb}", f"The seller {verb} your {noun}.", ("push",)
    return [Notice(_uid(p["buyer_id"]), title, body, {"inquiry_id": p["inquiry_id"]}, channels)]


def low_stock(db, p):
    return [
        Notice(
            _uid(p["seller_id"]), "Running low",
            f"Only {p['stock']} left of {p['title']}. Restock to keep it live.",
            {"listing_id": p["listing_id"]}, ("push", "email"),
        )
    ]  # fmt: skip


def part_request_created(db, p):
    """Tell sellers who stock that make (they can quote from the part-requests feed)."""
    from app.modules.catalog import service as catalog  # noqa: PLC0415

    what = f"{p['make']} {p['model']}".strip()
    return [
        Notice(seller_id, "New part request", f"{p['ref']}: a buyer needs a part for a {what}.",
               {"request_id": p["request_id"]})
        for seller_id in catalog.sellers_stocking_make(db, p["make"])
        if str(seller_id) != p["buyer_id"]
    ]  # fmt: skip


# --- Orders ----------------------------------------------------------------------------
def order_created(db, p):
    return [
        Notice(
            _uid(p["seller_id"]),
            "New order",
            f"{p['ref']} was placed. It ships once the buyer pays.",
            {"order_id": p["order_id"]},
        )
    ]


def order_paid(db, p):
    return [
        Notice(
            _uid(p["seller_id"]),
            "Order paid",
            f"{p['ref']} is paid. Ship it to get paid.",
            {"order_id": p["order_id"]},
            ("push", "sms"),
        )
    ]


def order_shipped(db, p):
    return [
        Notice(
            _uid(p["buyer_id"]),
            "Your order has shipped",
            f"{p['ref']} is on its way. Confirm when it arrives.",
            {"order_id": p["order_id"]},
        )
    ]


def order_completed(db, p):
    return [
        Notice(
            _uid(p["seller_id"]),
            "Delivery confirmed",
            f"The buyer confirmed {p['ref']}. Payment follows the dispute window.",
            {"order_id": p["order_id"]},
        )
    ]


def cancelled(db, p):
    ref = p.get("ref", "")
    return [
        Notice(
            _uid(p["notify_id"]),
            "Cancelled",
            f"{ref} was cancelled.".strip(),
            {k: v for k, v in p.items() if k.endswith("_id")},
            ("push", "email"),
        )
    ]


# --- Money -----------------------------------------------------------------------------
def payment_succeeded(db, p):
    tx = _tx(db, p)
    if tx is None:
        return []
    out = [
        Notice(
            tx.customer_id,
            "Payment received",
            f"We received your payment for {tx.ref}.",
            {"transaction_id": str(tx.id), "payment_reference": tx.ref},
            ("push", "email"),
        )
    ]
    if tx.provider_id:
        out.append(
            Notice(
                tx.provider_id,
                "Payment held in escrow",
                f"{tx.ref} is paid and held safely until the job is done.",
                {"transaction_id": str(tx.id), "payment_reference": tx.ref},
            )
        )
    return out


def escrow_released(db, p):
    tx = _tx(db, p)
    return (
        [
            Notice(
                tx.provider_id,
                "Funds released",
                f"Earnings for {tx.ref} were added to your wallet.",
                {"transaction_id": str(tx.id), "payment_reference": tx.ref},
                ("push", "email"),
            )
        ]
        if tx and tx.provider_id
        else []
    )


def escrow_refunded(db, p):
    tx = _tx(db, p)
    return (
        [
            Notice(
                tx.customer_id,
                "Refund issued",
                f"Your payment for {tx.ref} is being refunded.",
                {"transaction_id": str(tx.id), "payment_reference": tx.ref},
                ("push", "sms", "email"),
            )
        ]
        if tx
        else []
    )


def dispute_opened(db, p):
    d = db.get(Dispute, _uid(p["dispute_id"]))
    if d is None:
        return []
    other = d.provider_id if d.opened_by_id == d.customer_id else d.customer_id
    return [
        Notice(
            other,
            "A dispute was opened",
            f"{d.ref}: {d.reason}. Payment is on hold.",
            {"dispute_id": str(d.id)},
            ("push", "email"),
        )
    ]


def dispute_resolved(db, p):
    d = db.get(Dispute, _uid(p["dispute_id"]))
    return (
        [
            Notice(
                u,
                "Dispute resolved",
                f"{d.ref} was resolved by support.",
                {"dispute_id": str(d.id)},
                ("push", "email"),
            )
            for u in (d.customer_id, d.provider_id)
        ]
        if d
        else []
    )


# --- Bookings --------------------------------------------------------------------------
def _booking(title: str, body: str, to: str, channels=("push",)):
    def rule(db, p):
        return [
            Notice(_uid(p[to]), title, body.format(**p), {"booking_id": p["booking_id"]}, channels)
        ]

    return rule


# --- Haulage ---------------------------------------------------------------------------
def _naira(minor: int) -> str:
    return f"₦{minor // 100:,}"


def move_requested(db, p):
    """A planned move near them: tow and haulage companies can quote."""
    return [
        Notice(
            _uid(provider_id),
            "New haulage request",
            f"{p['ref']}: {p['description'][:60]}. Send a quote.",
            {"move_id": p["move_id"]},
        )
        for provider_id in p["provider_ids"]
    ]


def move_quoted(db, p):
    verb = "updated their quote" if p.get("revised") else "sent a quote"
    return [
        Notice(
            _uid(p["customer_id"]),
            "Updated quote" if p.get("revised") else "New quote for your move",
            f"{p['provider_name']} {verb}: {_naira(p['price_minor'])} for {p['ref']}.",
            {"move_id": p["move_id"]},
        )
    ]


def job_offered(db, p):
    sos = p.get("sos")
    return [
        Notice(
            _uid(p["provider_id"]),
            "SOS job nearby" if sos else "New job nearby",
            "Open the app to accept before someone else does.",
            {"job_id": p["job_id"]},
            ("push", "sms") if sos else ("push",),
        )
    ]


def _job(title: str, body: str, to: str = "customer_id", channels=("push",)):
    def rule(db, p):
        return [Notice(_uid(p[to]), title, body.format(**p), {"job_id": p["job_id"]}, channels)]

    return rule


# --- Insurance -------------------------------------------------------------------------
def _simple(title: str, body: str, to: str, key: str, channels=("push",)):
    """A one-recipient rule whose data link is `{key}: payload[key]`."""

    def rule(db, p):
        return [Notice(_uid(p[to]), title, body.format(**p), {key: p[key]}, channels)]

    return rule


def claim_updated(db, p):
    return [
        Notice(
            _uid(p["claimant_id"]),
            "Claim update",
            f"{p['ref']} is now {p['status'].replace('_', ' ')}.",
            {"claim_id": p["claim_id"]},
            ("push", "email"),
        )
    ]


def review_created(db, p):
    return [
        Notice(
            _uid(p["provider_id"]),
            "New review",
            "A customer left you a review.",
            {"review_id": p["review_id"]},
        )
    ]


def call_started(db, p):
    return [
        Notice(
            _uid(p["callee_id"]),
            "Incoming call",
            f"{p['caller_name']} is calling you",
            {"call_id": p["call_id"], "caller_name": p["caller_name"], "status": "ringing"},
            inbox=False,
        )
    ]


def call_stopped(db, p):
    """The call stopped ringing (answered, declined, hung up or missed): silence the phone."""
    return [
        Notice(
            _uid(p["callee_id"]),
            "Call ended",
            "",
            {"call_id": p["call_id"], "status": p["status"]},
            inbox=False,
        )
    ]


def message_sent(db, p):
    return [
        Notice(
            _uid(p["recipient_id"]),
            p["sender_name"],
            p["preview"] or "New message",
            {"thread_id": p["thread_id"]},
            inbox=False,
        )
    ]


# --- Accounts --------------------------------------------------------------------------
def kyc_decided(db, p):
    if p["approved"]:
        return [
            Notice(
                _uid(p["user_id"]),
                "You are verified",
                "Your identity check passed. You can now list and sell.",
                {},
                ("push", "email", "sms"),
            )
        ]
    return [
        Notice(
            _uid(p["user_id"]),
            "Verification not approved",
            f"{p.get('reason') or 'Please resubmit your documents.'}",
            {},
            ("push", "email", "sms"),
        )
    ]


def user_status_changed(db, p):
    suspended = p["status"] == "suspended"
    title = "Account suspended" if suspended else "Account reactivated"
    body = (
        "Contact support if you think this is a mistake." if suspended else "You can sign in again."
    )
    return [Notice(_uid(p["user_id"]), title, body, {}, ("email",))]


# event name -> rule
RULES: dict[str, Rule] = {
    "call.started": call_started,
    "call.stopped": call_stopped,
    "move.requested": move_requested,
    "move.quoted": move_quoted,
    "move.booked": _job(
        "Quote accepted", "{ref} is booked for {day}. We'll tell you when it's paid.", "provider_id"
    ),
    "move.paid": _job(
        "Move paid", "{ref} is paid and held by AutoScope. Start the job on {day}.", "provider_id"
    ),
    "listing.approved": listing_approved,
    "listing.rejected": listing_rejected,
    "listing.suspended": listing_suspended,
    "inquiry.created": inquiry_created,
    "inquiry.answered": inquiry_answered,
    "order.created": order_created,
    "order.paid": order_paid,
    "order.shipped": order_shipped,
    "order.completed": order_completed,
    "order.cancelled": cancelled,
    "booking.cancelled": cancelled,
    "job.cancelled": cancelled,
    "payment.succeeded": payment_succeeded,
    "escrow.released": escrow_released,
    "escrow.refunded": escrow_refunded,
    "dispute.opened": dispute_opened,
    "dispute.resolved": dispute_resolved,
    "listing.low_stock": low_stock,
    "part_request.created": part_request_created,
    "part_request.quoted": _simple(
        "New quote for your part request", "{ref}: a seller sent a quote.", "buyer_id", "request_id"
    ),
    "booking.requested": _booking(
        "New booking request", "{ref}: a customer wants to book you.", "mechanic_id"
    ),
    "booking.accepted": _booking(
        "Booking accepted",
        "{ref} was accepted. Pay to confirm your slot.",
        "customer_id",
        ("push", "sms"),
    ),
    "booking.declined": _booking(
        "Booking declined", "{ref} was declined by the mechanic.", "customer_id"
    ),
    "booking.quoted": _booking(
        "You have a quote",
        "{ref}: the mechanic sent a quote to review.",
        "customer_id",
        ("push", "email"),
    ),
    "booking.quote_answered": _booking(
        "Quote answered", "{ref}: the customer answered your quote.", "mechanic_id"
    ),
    "booking.time_proposed": _booking(
        "New time suggested",
        "{ref}: the mechanic suggested a different time. Please accept or decline it.",
        "customer_id",
        ("push", "sms"),
    ),
    "booking.time_answered": _booking(
        "Time answered", "{ref}: the customer answered your suggested time.", "mechanic_id"
    ),
    "booking.started": _booking("Work started", "{ref}: the mechanic started work.", "customer_id"),
    "booking.completed": _booking(
        "Work completed", "{ref} is done. Please leave a review.", "customer_id", ("push", "email")
    ),
    "job.offered": job_offered,
    "job.assigned": _job("Driver found", "A driver accepted your job and is on the way."),
    "job.en_route": _job("Driver on the way", "Your driver is heading to the pickup point."),
    "job.in_transit": _job("Vehicle loaded", "Your vehicle is on its way to the drop-off."),
    "job.completed": _job(
        "Delivered", "Your job is complete. Please leave a review.", channels=("push", "email")
    ),
    "insurance.applied": _simple(
        "New insurance application",
        "{ref}: a customer applied for cover.",
        "insurer_id",
        "application_id",
    ),
    "insurance.offered": _simple(
        "You have an insurance offer",
        "{ref}: review the premium and terms.",
        "customer_id",
        "application_id",
        ("push", "email"),
    ),
    "insurance.declined": _simple(
        "Application declined",
        "{ref} was declined by the insurer.",
        "customer_id",
        "application_id",
    ),
    "insurance.answered": _simple(
        "Offer answered", "{ref}: the customer answered your offer.", "insurer_id", "application_id"
    ),
    "insurance.withdrawn": _simple(
        "Quote request closed",
        "{ref}: the customer chose another insurer.",
        "insurer_id",
        "application_id",
    ),
    "policy.issued": _simple(
        "Policy issued",
        "{ref}: your policy is active. Open it for the certificate.",
        "holder_id",
        "policy_id",
        ("push", "email"),
    ),
    "policy.expiring": _simple(
        "Policy expiring soon",
        "Your policy ends on {ends_on}. Renew to stay covered.",
        "holder_id",
        "policy_id",
        ("push", "sms", "email"),
    ),
    "claim.submitted": _simple(
        "New claim", "{ref}: a policy holder submitted a claim.", "insurer_id", "claim_id"
    ),
    "claim.updated": claim_updated,
    "review.created": review_created,
    "message.sent": message_sent,
    "kyc.decided": kyc_decided,
    "user.status_changed": user_status_changed,
}
