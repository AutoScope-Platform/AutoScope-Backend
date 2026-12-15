"""The activity in the demo: orders, bookings, tows, insurance, offers, chats and reviews.

Every story goes through the real service functions (so ledgers, escrow, notifications and
service history are genuine) and is then moved back in time to when it "happened".
Each story runs once: a marker row records that it is done, so re-running the seed skips it.

The hero account is kunle@demo.ng: something in every state, on every screen.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, time, timedelta

from sqlalchemy import select, update

from app.modules.booking import service as booking
from app.modules.booking.models import Booking
from app.modules.catalog import service as catalog
from app.modules.catalog.models import InquiryKind, ListingStatus
from app.modules.haulage import service as haulage
from app.modules.haulage.models import HaulageJob, JobOffer
from app.modules.identity.models import User
from app.modules.insurance import service as insurance
from app.modules.insurance.models import Application, ClaimStatus, Policy
from app.modules.messaging import service as messaging
from app.modules.messaging.models import Message, Thread
from app.modules.notifications.models import Notification
from app.modules.orders import service as orders
from app.modules.orders.models import Order
from app.modules.payments import service as payments
from app.modules.payments.models import (
    Dispute,
    DisputeStatus,
    EscrowStatus,
    Payout,
    PayoutStatus,
    Transaction,
)
from app.modules.reviews import service as reviews
from app.seed import data
from app.seed.build import demo_pdf, set_presence
from app.seed.helpers import LAGOS, World, back_in_time, done, mark_done, pay, when

STORIES: list[tuple[str, Callable[[World], None]]] = []


def story(key: str):
    def register(fn: Callable[[World], None]) -> Callable[[World], None]:
        STORIES.append((key, fn))
        return fn

    return register


def run_stories(world: World) -> None:
    for key, fn in STORIES:
        if done(world.db, key):
            continue
        fn(world)
        mark_done(world.db, world.admin, key)


# ======================================================================================
# Small helpers
# ======================================================================================
def _tx(w: World, tx_id) -> Transaction:
    return w.db.get(Transaction, tx_id)


def _review(w: World, author: str, tx: Transaction, rating: int, comment: str,
            days_ago: float, reply: tuple[float, str] | None = None) -> None:  # fmt: skip
    with back_in_time(w, days_ago, time(19, 20)):
        review = reviews.create_review(w.db, w.u(author), tx.ref, rating, comment)
    if reply:
        reply_days, text = reply
        provider = w.db.get(User, tx.provider_id)
        with back_in_time(w, reply_days, time(9, 5)):
            reviews.reply_to_review(w.db, provider, review.id, text)


def _address(place_key: str) -> tuple[str, str]:
    street, area, city, _lat, _lng = data.place(place_key)
    return f"{street}, {area}, {city}", city


# --- Parts orders -------------------------------------------------------------------------
def _order(w: World, buyer: str, items: list[tuple[str, int]], days_ago: float,
           ship: tuple[float, str] | None = None, receive: float | None = None,
           pay_it: bool = True, deliver_to: str | None = None) -> Order:  # fmt: skip
    """Cart -> checkout -> pay -> ship -> received, each step at its own time."""
    db, user = w.db, w.u(buyer)
    home = deliver_to or next(c[4] for c in data.CUSTOMERS if c[0] == buyer)
    address, city = _address(home)
    with back_in_time(w, days_ago, time(11, 40)):
        orders.clear_cart(db, user)
        for key, qty in items:
            orders.set_cart_item(db, user, w.lst(key).id, qty)
        order = orders.checkout(db, user, delivery_address=address, delivery_city=city,
                                contact_phone=user.phone)[0]  # fmt: skip
        db.commit()
        if pay_it:
            pay(w, user, _tx(w, order.transaction_id))
    seller = db.get(User, order.seller_id)
    if ship:
        ship_days, note = ship
        with back_in_time(w, ship_days, time(15, 10)):
            orders.ship_order(db, seller, order.id, note)
    if receive is not None:
        with back_in_time(w, receive, time(17, 45)):
            orders.confirm_received(db, user, order.id)
    return order


# --- Bookings -------------------------------------------------------------------------------
def _slot(w: World, mechanic: User, minutes: int, days_ahead: int = 1, hour: int = 9) -> datetime:
    """The first free slot from `days_ahead` days on, at or after `hour` (Lagos time)."""
    day = w.today + timedelta(days=days_ahead)
    for _ in range(30):
        for start in booking.free_slots(w.db, mechanic.id, day, minutes):
            if start.astimezone(LAGOS).hour >= hour:
                return start
        day += timedelta(days=1)
    raise RuntimeError(f"No free slot for {mechanic.display_name}")


def _request(w: World, customer: str, service: str | None, vehicle: str | None,
             description: str, *, mechanic: str | None = None, days_ahead: int = 1,
             hour: int = 9) -> Booking:  # fmt: skip
    db = w.db
    listing = w.lst(service) if service else None
    mech = db.get(User, listing.seller_id) if listing else w.u(mechanic)
    minutes = int(listing.attributes.get("duration_minutes", 60)) if listing else 60
    item = booking.request_booking(
        db, w.u(customer), mechanic_id=mech.id, listing_id=listing.id if listing else None,
        vehicle_id=w.veh(vehicle).id if vehicle else None,
        scheduled_for=_slot(w, mech, minutes, days_ahead, hour), description=description,
        quote_requested=listing is None,
    )  # fmt: skip
    db.commit()
    booking.publish_booking_requested(
        str(item.id), str(item.mechanic_id), _tx(w, item.transaction_id).ref
    )
    return item


def _past_booking(w: World, customer: str, service: str, vehicle: str | None, description: str,
                  days_ago: float, hour: int = 10) -> Transaction:  # fmt: skip
    """A fixed-price booking that was requested, accepted, paid, done and completed."""
    db = w.db
    with back_in_time(w, days_ago + 2, time(20, 15)):
        item = _request(w, customer, service, vehicle, description)
        mech = db.get(User, item.mechanic_id)
        booking.accept_booking(db, mech, item.id)
        pay(w, w.u(customer), _tx(w, item.transaction_id))
    with back_in_time(w, days_ago, time(hour, 0)) as start:
        booking.start_work(db, mech, item.id)
        booking.complete_work(db, mech, item.id)
    tx = _tx(w, item.transaction_id)
    item.scheduled_for = start
    item.started_at = start + timedelta(minutes=10)
    tx.completed_at = start + timedelta(minutes=item.duration_minutes + 15)
    db.commit()
    return tx


# --- Towing -----------------------------------------------------------------------------------
TOW_BASES = {"fastlane": "lekki_toll", "eko_recovery": "maryland", "apapa_haulage": "apapa"}


def _only_online(w: World, provider: str | None, near: str | None) -> None:
    """Every free tow provider offline except `provider`, which waits near `near`.
    (Providers on a trip are already busy, so dispatch skips them anyway.)"""
    for key, base in TOW_BASES.items():
        if key != provider and haulage._active_job_of(w.db, w.u(key).id) is None:
            set_presence(w, key, base, available=False)
    if provider:
        set_presence(w, provider, near, offset=(0.004, -0.006))


def _tow(w: World, customer: str, vehicle: str | None, pickup: str, drop: str, notes: str,
         *, sos: bool = False, vehicle_class: str = "car", description: str = "") -> HaulageJob:  # fmt: skip
    db = w.db
    p, d = data.place(pickup), data.place(drop)
    job = haulage.request_job(
        db, w.u(customer), pickup=(p[3], p[4], f"{p[0]}, {p[1]}"), drop=(d[3], d[4], f"{d[0]}, {d[1]}"),
        vehicle_id=w.veh(vehicle).id if vehicle else None, vehicle_description=description,
        notes=notes, sos=sos, vehicle_class=vehicle_class,
    )  # fmt: skip
    db.commit()
    pay(w, w.u(customer), _tx(w, job.transaction_id))
    return job


def _accept(w: World, provider: str, job: HaulageJob) -> None:
    offer = w.db.scalar(
        select(JobOffer).where(JobOffer.job_id == job.id, JobOffer.provider_id == w.u(provider).id)
    )
    haulage.accept_offer(w.db, w.u(provider), offer.id)


# --- Insurance --------------------------------------------------------------------------------
def _apply(w: World, customer: str, product: str, vehicle: str, details: str) -> Application:
    app = insurance.apply(w.db, w.u(customer), product_id=w.lst(product).id,
                          vehicle_id=w.veh(vehicle).id, details=details)  # fmt: skip
    w.db.commit()
    insurance.announce_application(w.db, app)
    return app


def _policy(w: World, customer: str, product: str, vehicle: str, details: str, premium: int,
            terms: str, days_ago: float) -> Policy:  # fmt: skip
    """Apply, get an offer, accept and pay: the policy is issued on payment."""
    db = w.db
    insurer = db.get(User, w.lst(product).seller_id)
    with back_in_time(w, days_ago + 1, time(10, 30)):
        app = _apply(w, customer, product, vehicle, details)
    with back_in_time(w, days_ago, time(12, 0)):
        insurance.make_offer(
            db, insurer, app.id, premium_minor=premium * 100, terms=terms, valid_days=14
        )
        insurance.answer_offer(db, w.u(customer), app.id, True)
        pay(w, w.u(customer), _tx(w, app.transaction_id))
    return db.scalar(select(Policy).where(Policy.application_id == app.id))


def _claim(w: World, holder: str, policy: Policy, days_ago: float, incident_days_before: int,
           text: str, amount: int, steps: list[tuple[float, ClaimStatus, int | None, str]],
           document: str | None = None) -> None:  # fmt: skip
    db = w.db
    with back_in_time(w, days_ago, time(9, 40)):
        claim = insurance.submit_claim(
            db, w.u(holder), policy.id, incident_date=w.today - timedelta(days=incident_days_before),
            description=text, amount_minor=amount * 100,
        )  # fmt: skip
        db.commit()
        insurance.announce_claim(claim)
        if document:
            insurance.add_claim_document(db, w.u(holder), claim.id, document, "application/pdf",
                                         demo_pdf(f"DEMO - {document} - {claim.ref}"))  # fmt: skip
    insurer = db.get(User, policy.insurer_id)
    for step_days, status, approved, note in steps:
        with back_in_time(w, step_days, time(14, 30)):
            insurance.decide_claim(db, insurer, claim.id, status=status,
                                   approved_amount_minor=approved * 100 if approved else None,
                                   note=note)  # fmt: skip


# --- Chat ---------------------------------------------------------------------------------------
def _chat(w: World, tag: str, lines: list[tuple[str, datetime, str]], *, listing: str | None = None,
          booking_id=None, job_id=None, unread: int = 0) -> None:  # fmt: skip
    """A conversation. `lines` are (sender key, time, text); the last `unread` messages are
    left unread by the other person."""
    db = w.db
    first_sender, _, first_text = lines[0]
    other = next(s for s, _, _ in lines if s != first_sender)
    thread, _msg = messaging.start_thread(
        db, w.u(first_sender), w.u(other).id, w.lst(listing).id if listing else None, first_text,
        booking_id=booking_id, job_id=job_id, client_id=f"seed-{tag}-0",
    )  # fmt: skip
    for i, (sender, _at, text) in enumerate(lines[1:], start=1):
        messaging.send_message(db, w.u(sender), thread.id, text, client_id=f"seed-{tag}-{i}")
    for i, (sender, at, _text) in enumerate(lines):
        read_at = None if i >= len(lines) - unread else at + timedelta(minutes=3)
        db.execute(
            update(Message)
            .where(Message.sender_id == w.u(sender).id, Message.client_id == f"seed-{tag}-{i}")
            .values(created_at=at, updated_at=at, read_at=read_at)
        )
    thread = db.get(Thread, thread.id)
    thread.created_at, thread.last_message_at = lines[0][1], lines[-1][1]
    db.commit()


def at(w: World, days_ago: float, hh: int, mm: int = 0) -> datetime:
    return when(w, days_ago, time(hh, mm))


# ======================================================================================
# Garage: nothing to add here (built with the catalogue).
# ======================================================================================


# ======================================================================================
# Vehicle sales, offers and viewings
# ======================================================================================
@story("chioma-buys-corolla")
def chioma_buys_corolla(w: World) -> None:
    """A finished vehicle sale: bought at list price, paid, collected, reviewed."""
    db, chioma = w.db, w.u("chioma")
    listing = w.lst("corolla_2015")
    with back_in_time(w, 40, time(18, 5)):
        q = catalog.create_inquiry(db, chioma, listing.id,
                                   "Good evening. Has the car ever been in a flood? I need something reliable for the Surulere to Yaba run.",
                                   None)  # fmt: skip
    with back_in_time(w, 40, time(19, 30)):
        catalog.respond_to_inquiry(db, w.u("berger_mart"), q.id, True)
    with back_in_time(w, 38, time(13, 15)):
        order = orders.purchase_vehicle(
            db, chioma, listing.id, inquiry_id=None, contact_phone=chioma.phone
        )
        db.commit()
        orders.publish_vehicle_purchase(
            str(order.id), str(order.seller_id), _tx(w, order.transaction_id).ref
        )
        pay(w, chioma, _tx(w, order.transaction_id))
    with back_in_time(w, 36, time(16, 0)):
        orders.confirm_received(db, chioma, order.id)
    _review(
        w,
        "chioma",
        _tx(w, order.transaction_id),
        4,
        "Honest dealer. The car was exactly as described and the papers were complete. Only "
        "wish the handover had been quicker, I waited almost two hours at Berger.",
        35,
    )


@story("kunle-buys-prado")
def kunle_buys_prado(w: World) -> None:
    """Hero: an offer the dealer accepted, then paid into escrow; collection pending."""
    db, kunle, dealer = w.db, w.u("kunle"), w.u("lekki_autos")
    listing = w.lst("prado_2019")
    with back_in_time(w, 6, time(14, 20)):
        offer = catalog.create_inquiry(db, kunle, listing.id,
                                       "I saw the car today, it's very clean. Can you do 88.5 million? I can pay this week.",
                                       88_500_000_00, kind=InquiryKind.OFFER)  # fmt: skip
    with back_in_time(w, 5, time(15, 0)):
        catalog.respond_to_inquiry(db, dealer, offer.id, True)
    with back_in_time(w, 4, time(9, 5)):
        order = orders.purchase_vehicle(
            db, kunle, listing.id, inquiry_id=offer.id, contact_phone=kunle.phone
        )
        db.commit()
        orders.publish_vehicle_purchase(
            str(order.id), str(order.seller_id), _tx(w, order.transaction_id).ref
        )
        pay(w, kunle, _tx(w, order.transaction_id))
    _chat(w, "prado", [
        ("kunle", at(w, 7, 10, 2), "Good morning. Is the Prado still available? I'd like to know if the price is negotiable."),
        ("lekki_autos", at(w, 7, 10, 15), "Good morning Kunle, yes it's available. We can talk about the price after you see it. When would you like to come to the showroom?"),
        ("kunle", at(w, 7, 10, 21), "Saturday around 11. Has it been in any accident?"),
        ("lekki_autos", at(w, 7, 10, 34), "No accident. The Carfax and the Dubai service history are in the file, you can go through them on Saturday."),
        ("kunle", at(w, 6, 14, 22), "I've seen it, very clean. I've sent an offer through the app."),
        ("lekki_autos", at(w, 5, 15, 2), "We've accepted your offer. You can pay in the app; the money stays in escrow until you collect the car."),
        ("kunle", at(w, 4, 9, 12), "Payment done. When can I pick it up?"),
        ("lekki_autos", at(w, 4, 9, 30), "Thank you! We're doing a final detailing and fixing the plate number. It should be ready in a few days, we'll message you."),
        ("lekki_autos", at(w, 0.2, 13, 10), "Good afternoon Kunle, the Prado is ready. You can come for it any day from 10am. Please bring a valid ID."),
    ], listing="prado_2019", unread=1)  # fmt: skip


@story("vehicle-enquiries")
def vehicle_enquiries(w: World) -> None:
    """Questions, offers and viewing requests in every state, for buyers and dealers."""
    db = w.db
    with back_in_time(w, 1, time(21, 10)):
        catalog.create_inquiry(db, w.u("kunle"), w.lst("rx350_2020").id,
                               "Good evening. Is the price negotiable, and has the car had any paint work?", None)  # fmt: skip
    with back_in_time(w, 20, time(12, 0)):
        gle = catalog.create_inquiry(db, w.u("emeka"), w.lst("gle_2019").id,
                                     "Would you take 66 million? I can pay immediately.", 66_000_000_00,
                                     kind=InquiryKind.OFFER)  # fmt: skip
    with back_in_time(w, 19, time(10, 30)):
        catalog.respond_to_inquiry(db, w.u("lekki_autos"), gle.id, False)
    with back_in_time(w, 1, time(18, 45)):
        catalog.create_inquiry(db, w.u("halima"), w.lst("rav4_2019").id,
                               "I'm offering 36 million. I can come to Ikeja this weekend to see it.",
                               36_000_000_00, kind=InquiryKind.OFFER)  # fmt: skip
    # Viewings must be in the future: next Saturday 11am and the day after tomorrow, 4pm.
    saturday = w.today + timedelta(days=(5 - w.today.weekday()) % 7 or 7)
    viewing = datetime.combine(saturday, time(11, 0), tzinfo=LAGOS)
    with back_in_time(w, 2, time(16, 20)):
        inspection = catalog.create_inquiry(db, w.u("tobi"), w.lst("highlander_2021").id,
                                            "I'd like to inspect the car with my mechanic.", None,
                                            kind=InquiryKind.INSPECTION, viewing_at=viewing)  # fmt: skip
    with back_in_time(w, 2, time(17, 5)):
        catalog.respond_to_inquiry(db, w.u("ikeja_hub"), inspection.id, True)
    with back_in_time(w, 0.3):
        catalog.create_inquiry(db, w.u("segun"), w.lst("sienna_2014").id,
                               "Can I test drive it after work? I'm coming from Magodo.", None,
                               kind=InquiryKind.TEST_DRIVE,
                               viewing_at=datetime.combine(w.today + timedelta(days=2), time(16, 0), tzinfo=LAGOS))  # fmt: skip
    with back_in_time(w, 1, time(20, 5)):
        catalog.create_inquiry(db, w.u("aisha"), w.lst("hilux_2020").id,
                               "Is it 4x4, and do you have the service booklet?", None)  # fmt: skip
    # The GLE is now held for a buyer at the showroom.
    catalog.set_seller_status(db, w.u("lekki_autos"), w.lst("gle_2019").id, ListingStatus.RESERVED)
    _chat(w, "highlander", [
        ("tobi", at(w, 2, 16, 22), "Hello, I've asked for an inspection on Saturday at 11. I'll come with my mechanic."),
        ("ikeja_hub", at(w, 2, 17, 6), "You're welcome. Inspection confirmed for Saturday 11am at our Ikeja yard. Ask for Bola at the gate."),
        ("tobi", at(w, 2, 17, 15), "Thank you, see you then."),
    ], listing="highlander_2021")  # fmt: skip
    _chat(w, "hilux", [
        ("aisha", at(w, 1, 20, 6), "Good evening. Is the Hilux 4x4, and does it have service records?"),
        ("zone4_autos", at(w, 1, 20, 40), "Good evening madam. Yes, 4x4 with diff lock, and we have the service booklet. You're welcome to come to Wuse Zone 4 any day except Sunday."),
    ], listing="hilux_2020", unread=1)  # fmt: skip


# ======================================================================================
# Parts orders
# ======================================================================================
@story("parts-orders")
def parts_orders(w: World) -> None:
    db = w.db
    # Kunle (hero): one in each state.
    o1 = _order(
        w,
        "kunle",
        [("pads_camry", 1), ("oil_filter_toyota", 2)],
        24,
        ship=(24, "Dispatch rider, delivery today"),
        receive=23,
    )
    _review(
        w,
        "kunle",
        _tx(w, o1.transaction_id),
        5,
        "Genuine Akebono pads, well packed and delivered to Lekki the same afternoon. My "
        "mechanic confirmed they fit perfectly.",
        22,
    )
    _order(
        w,
        "kunle",
        [("tyre_michelin", 4)],
        3,
        ship=(1, "Sent with GIG Logistics, waybill GIG-LAG-882140. Expected in 24 hours."),
    )
    _order(w, "kunle", [("air_filter_rx", 1)], 0.2)  # paid, waiting for the seller to ship
    _order(w, "kunle", [("alternator_camry", 1)], 0.1, pay_it=False)  # checked out, not paid
    _chat(w, "pads", [
        ("kunle", at(w, 24, 10, 5), "Do you have these in stock? I need them today if possible."),
        ("ngozi_parts", at(w, 24, 10, 20), "Yes, plenty in stock. Order before 2pm and the rider brings them to Lekki today."),
        ("kunle", at(w, 24, 11, 45), "Ordered. I added two oil filters as well."),
        ("ngozi_parts", at(w, 24, 12, 10), "Seen, we've packed them together. Thank you for your patronage."),
    ], listing="pads_camry")  # fmt: skip

    # Chioma: delivered (money still in escrow), cancelled, and one that went wrong.
    _order(w, "chioma", [("tyre_dunlop", 2)], 4, ship=(3, "Dispatch rider"), receive=1)
    cancelled = _order(w, "chioma", [("pads_corolla", 1)], 9)
    with back_in_time(w, 8.9, time(13, 0)):
        orders.cancel_order(
            db, w.u("chioma"), cancelled.id, "Found the same pads at a shop close to me."
        )
    disputed = _order(
        w, "chioma", [("radiator_corolla", 1)], 7, ship=(6, "Dispatch rider"), receive=4
    )
    tx = _tx(w, disputed.transaction_id)
    with back_in_time(w, 3, time(10, 15)):
        dispute = payments.open_dispute(
            db, w.u("chioma"), tx.id, "Radiator leaks from the bottom tank after fitting"
        )
    with back_in_time(w, 2.8, time(12, 30)):
        payments.add_dispute_message(db, dispute, w.u("ikeja_genuine"),
                                     "We pressure-test every radiator before dispatch. Please send a photo of the leak and of how it was fitted; a clamp may be loose.",
                                     internal=False)  # fmt: skip
    with back_in_time(w, 2.5, time(15, 40)):
        payments.add_dispute_message(db, dispute, w.u("chioma"),
                                     "My mechanic re-tightened the clamps and it still drips at the seam. I have the photos and a video.",
                                     internal=False)  # fmt: skip
    with back_in_time(w, 2, time(11, 0)):
        payments.add_dispute_message(db, dispute, w.u("support"),
                                     "Seller has a good record (no previous disputes). Ask the buyer to upload the video; consider a replacement before a refund.",
                                     internal=True)  # fmt: skip
        payments.add_dispute_message(db, dispute, w.u("support"),
                                     "Hello both, we're looking into this. Chioma, please upload the video in this thread. The payment stays on hold until we decide.",
                                     internal=False)  # fmt: skip

    # Other buyers: history with reviews, and a seller-side queue for Ikeja Genuine.
    o7 = _order(w, "emeka", [("shocks_hilux", 1)], 30, ship=(29, "Dispatch rider"), receive=27)
    _review(
        w,
        "emeka",
        _tx(w, o7.transaction_id),
        4,
        "Original KYB shocks, the pickup rides much better now. Delivery took a day longer than promised.",
        26,
    )
    o9 = _order(
        w,
        "aisha",
        [("pads_gx", 1), ("oil_filter_gx", 2)],
        18,
        ship=(17, "Abuja dispatch"),
        receive=15,
    )
    _review(
        w,
        "aisha",
        _tx(w, o9.transaction_id),
        5,
        "Fast and genuine. Delivered to Wuse 2 in a few hours.",
        14,
    )
    o10 = _order(
        w,
        "ifeoma",
        [("tyre_westlake", 4)],
        28,
        ship=(27, "Sent with GIG Logistics to Port Harcourt"),
        receive=24,
    )
    _review(
        w,
        "ifeoma",
        _tx(w, o10.transaction_id),
        4,
        "Good tyres for the price. Took three days to reach Port Harcourt but well packed.",
        23,
    )
    o11 = _order(
        w,
        "emeka",
        [("oil_total", 2), ("oil_filter_toyota", 1)],
        45,
        ship=(45, "Dispatch rider"),
        receive=44,
    )
    _review(
        w,
        "emeka",
        _tx(w, o11.transaction_id),
        4,
        "Original Total oil, sealed cans. Will buy again.",
        43,
    )
    _order(w, "segun", [("fuel_pump_sienna", 1)], 1)  # paid, seller still to ship


# ======================================================================================
# Mechanic bookings
# ======================================================================================
@story("bookings")
def bookings(w: World) -> None:
    db = w.db
    # Finished jobs (fill the garage history and the mechanics' ratings).
    b1 = _past_booking(
        w, "kunle", "ola_full_service", "kunle_camry", "Due for the 70,000 km service.", 42
    )
    _review(
        w,
        "kunle",
        b1,
        5,
        "Thorough service and a clear written report. They showed me the old filters. Ola Motors is my go-to now.",
        41,
    )
    b2 = _past_booking(
        w,
        "kunle",
        "coolair_regas",
        "kunle_camry",
        "AC is blowing warm air in traffic.",
        10,
        hour=11,
    )
    _review(
        w,
        "kunle",
        b2,
        4,
        "AC is ice cold again. Took longer than the 90 minutes they said.",
        9,
        reply=(
            8.5,
            "Thank you Mr Kunle. We found a small leak at the condenser and fixed it so you don't have to come back. Sorry for the wait.",
        ),
    )
    b10 = _past_booking(
        w,
        "aisha",
        "wuse_diagnostics",
        "aisha_gx",
        "Check engine light came on after refuelling.",
        16,
    )
    _review(
        w, "aisha", b10, 5, "Found a loose fuel cap and a weak O2 sensor. Honest, no upselling.", 15
    )
    b11 = _past_booking(
        w,
        "tobi",
        "ajah_oil_change",
        "tobi_corolla",
        "Oil change, and please check the brake noise.",
        20,
        hour=14,
    )
    _review(
        w,
        "tobi",
        b11,
        3,
        "Oil change was fine but I waited almost an hour before they started.",
        19,
        reply=(18, "Sorry about the wait, Tobi. We now keep booked slots free for app customers."),
    )
    b13 = _past_booking(
        w, "halima", "ola_diagnostics", "halima_crv", "Gear shifts hard from first to second.", 70
    )
    _review(
        w, "halima", b13, 5, "Explained everything patiently. Gearbox oil service fixed it.", 69
    )
    b14 = _past_booking(
        w,
        "segun",
        "autofix_suspension",
        "segun_sienna",
        "Knocking sound from the front over bumps.",
        45,
    )
    _review(
        w, "segun", b14, 4, "Replaced both front shocks and the stabiliser links. Fair price.", 44
    )
    b15 = _past_booking(w, "chioma", "ola_full_service", "chioma_accord", "Yearly service.", 90)
    _review(w, "chioma", b15, 5, "Professional and on time. They even washed the car.", 89)

    # Kunle (hero): confirmed and paid, upcoming in a few days.
    with back_in_time(w, 2, time(19, 0)):
        b3 = _request(
            w,
            "kunle",
            "autofix_alignment",
            "kunle_camry",
            "Car pulls to the left after I hit a pothole on Lekki-Epe expressway.",
            days_ahead=3,
            hour=10,
        )
        booking.accept_booking(db, w.u("autofix"), b3.id)
    with back_in_time(w, 1.9, time(8, 15)):
        pay(w, w.u("kunle"), _tx(w, b3.transaction_id))
    _chat(w, "alignment", [
        ("kunle", at(w, 1.9, 8, 20), "Hi, please also check the steering. It vibrates at about 100 km/h."),
        ("autofix", at(w, 1.9, 9, 2), "No problem sir, that's usually wheel balancing. We'll check the tie rods too and tell you before doing any extra work."),
    ], booking_id=b3.id, unread=1)  # fmt: skip

    # Kunle: a quote is waiting for his answer.
    with back_in_time(w, 3, time(18, 30)):
        b4 = _request(
            w,
            "kunle",
            None,
            "kunle_rx",
            "Rear bumper scratched and cracked at a parking lot in Ikeja City Mall. Need a quote for repair and paint.",
            mechanic="ikeja_panel",
            days_ahead=4,
            hour=9,
        )
    with back_in_time(w, 2, time(11, 20)):
        booking.send_quote(db, w.u("ikeja_panel"), b4.id, [
            {"description": "Plastic welding of the cracked rear bumper", "amount_minor": 25_000_00},
            {"description": "Paint and clear coat, rear bumper (computer colour match)", "amount_minor": 45_000_00},
            {"description": "Refit parking sensor bracket", "amount_minor": 10_000_00},
        ], "Car will be ready the same evening if you drop it by 9am.")  # fmt: skip
    _chat(w, "bumper", [
        ("ikeja_panel", at(w, 2, 11, 25), "Good morning Mr Kunle, I've sent the quote for the rear bumper. The parking sensor bracket is broken, that's the third line."),
        ("kunle", at(w, 2, 12, 40), "Thanks. Will the colour match? It's Nebula Grey."),
        ("ikeja_panel", at(w, 2, 12, 52), "Yes, we mix the paint by computer from the paint code on the door pillar. It will match."),
        ("kunle", at(w, 2, 13, 5), "Okay, let me think about it. I'll answer tomorrow."),
    ], booking_id=b4.id)  # fmt: skip

    # Kunle: just requested; the mechanic suggested another time.
    with back_in_time(w, 0.5):
        b5 = _request(
            w,
            "kunle",
            "ajah_diagnostics",
            "kunle_rx",
            "Transmission warning light comes on and off.",
            days_ahead=2,
            hour=9,
        )
    with back_in_time(w, 0.3):
        later = _slot(w, w.u("ajah_autocare"), 60, days_ahead=2, hour=15)
        booking.propose_time(db, w.u("ajah_autocare"), b5.id, later,
                             "Our diagnostic machine is booked in the morning. Can you come at 3pm instead?")  # fmt: skip

    # Chioma: work in progress right now at Ola Motors.
    with back_in_time(w, 1, time(17, 0)):
        b6 = _request(
            w,
            "chioma",
            "ola_brakes",
            "chioma_corolla",
            "Brakes squeal and the pedal feels soft.",
            days_ahead=1,
        )
        booking.accept_booking(db, w.u("ola_motors"), b6.id)
        pay(w, w.u("chioma"), _tx(w, b6.transaction_id))
    booking.start_work(db, w.u("ola_motors"), b6.id)
    b6.scheduled_for = w.now - timedelta(minutes=40)
    db.commit()

    # Declined, awaiting quote, accepted-but-unpaid and cancelled.
    with back_in_time(w, 12, time(9, 0)):
        b7 = _request(w, "chioma", "autofix_brakes", "chioma_corolla", "Brake service please.")
    with back_in_time(w, 12, time(10, 5)):
        booking.decline_booking(db, w.u("autofix"), b7.id,
                                "Our brake lathe is down for repairs this week. Please try us again next week.")  # fmt: skip
    with back_in_time(w, 0.4):
        _request(w, "emeka", None, "emeka_c300", "Front bumper and grille damaged in a minor collision on Allen Avenue. Please quote.",
                 mechanic="ikeja_panel", days_ahead=3)  # fmt: skip
    with back_in_time(w, 1, time(10, 0)):
        b9 = _request(
            w,
            "segun",
            "ola_full_service",
            "segun_sienna",
            "Service due, also check the sliding door motor.",
            days_ahead=4,
        )
    with back_in_time(w, 0.5):
        booking.accept_booking(db, w.u("ola_motors"), b9.id)  # customer still has to pay
    with back_in_time(w, 6, time(9, 30)):
        b12 = _request(
            w,
            "halima",
            "coolair_electrical",
            "halima_crv",
            "Power windows stopped working.",
            days_ahead=2,
        )
        booking.accept_booking(db, w.u("coolair"), b12.id)
        pay(w, w.u("halima"), _tx(w, b12.transaction_id))
    with back_in_time(w, 5, time(8, 0)):
        booking.cancel_booking(db, w.u("halima"), b12.id, "Fixed it myself, it was a blown fuse.")


# ======================================================================================
# Towing
# ======================================================================================
@story("towing")
def towing(w: World) -> None:
    db = w.db
    # Kunle: SOS at night on Third Mainland Bridge, done and reviewed.
    with back_in_time(w, 14, time(22, 40)) as start:
        _only_online(w, "fastlane", "third_mainland")
        h1 = _tow(
            w,
            "kunle",
            "kunle_camry",
            "third_mainland",
            "yaba",
            "Engine overheated and cut off on the bridge. Hazard lights on, inbound lane.",
            sos=True,
        )
        _accept(w, "fastlane", h1)
        for step in (haulage.start_trip, haulage.pick_up, haulage.complete_job):
            step(db, w.u("fastlane"), h1.id)
    h1.accepted_at, h1.picked_up_at = start + timedelta(minutes=2), start + timedelta(minutes=27)
    tx1 = _tx(w, h1.transaction_id)
    tx1.completed_at = start + timedelta(minutes=58)
    db.commit()
    _review(
        w,
        "kunle",
        tx1,
        5,
        "Arrived in 25 minutes at 11pm on Third Mainland Bridge. Calm, professional driver. Lifesavers.",
        13,
    )

    # Chioma: an older tow, done and reviewed.
    with back_in_time(w, 50, time(8, 0)) as start:
        _only_online(w, "eko_recovery", "surulere")
        h5 = _tow(
            w,
            "chioma",
            "chioma_accord",
            "surulere",
            "yaba",
            "Car will not start, battery is fine. Parked in front of the house.",
        )
        _accept(w, "eko_recovery", h5)
        for step in (haulage.start_trip, haulage.pick_up, haulage.complete_job):
            step(db, w.u("eko_recovery"), h5.id)
    h5.accepted_at, h5.picked_up_at = start + timedelta(minutes=3), start + timedelta(minutes=35)
    tx5 = _tx(w, h5.transaction_id)
    tx5.completed_at = start + timedelta(minutes=70)
    db.commit()
    _review(
        w,
        "chioma",
        tx5,
        4,
        "Good service, the truck was clean and they handled the car carefully.",
        49,
    )

    # Live jobs right now: en route (Segun), loaded and moving (Emeka).
    _only_online(w, "eko_recovery", "gbagada")
    h2 = _tow(
        w,
        "segun",
        "segun_elantra",
        "gbagada",
        "surulere",
        "Car stopped suddenly, smells of burning. I'm by the filling station.",
    )
    _accept(w, "eko_recovery", h2)
    haulage.start_trip(db, w.u("eko_recovery"), h2.id)
    set_presence(w, "eko_recovery", "gbagada", offset=(-0.012, -0.008))  # on the way
    _chat(w, "tow-gbagada", [
        ("eko_recovery", w.now - timedelta(minutes=12), "Hello, this is Gbenga from Eko Recovery. I'm on my way, about 15 minutes away."),
        ("segun", w.now - timedelta(minutes=10), "Thank you. I'm in front of the filling station on Diya Street, silver Elantra with the hazard lights on."),
        ("eko_recovery", w.now - timedelta(minutes=8), "Seen. Please keep your hazard lights on and stay off the road."),
    ], job_id=h2.id, unread=1)  # fmt: skip

    _only_online(w, "apapa_haulage", "apapa")
    h3 = _tow(w, "emeka", "emeka_hilux", "apapa", "ikeja_gra", "Gearbox failure at the port gate. Pickup is loaded with tools; please use a flatbed.",
              vehicle_class="van")  # fmt: skip
    _accept(w, "apapa_haulage", h3)
    haulage.start_trip(db, w.u("apapa_haulage"), h3.id)
    haulage.pick_up(db, w.u("apapa_haulage"), h3.id)
    set_presence(w, "apapa_haulage", "oshodi", offset=(-0.01, 0.0))  # halfway to Ikeja

    # Tobi: SOS still searching for a truck (FastLane has been offered the job).
    _only_online(w, "fastlane", "lekki_toll")
    _tow(w, "tobi", "tobi_corolla", "sangotedo", "ajah", "Tyre burst and the spare is flat. Car is on the hard shoulder, I'm with my two children.",
         sos=True)  # fmt: skip


# ======================================================================================
# Insurance
# ======================================================================================
@story("insurance")
def insurance_stories(w: World) -> None:
    db = w.db
    # Kunle (hero): active comprehensive cover on the Camry, with two claims.
    camry = _policy(w, "kunle", "saferoad_comprehensive", "kunle_camry",
                    "Car is kept in a gated compound in Lekki, driven daily to Victoria Island. Tracker fitted.",
                    962_500, "Comprehensive cover at 3.5% of N27,500,000 agreed value. Excess N50,000 per claim. Free towing within Lagos.", 120)  # fmt: skip
    _claim(w, "kunle", camry, 60, 2,
           "Windscreen cracked by a stone from a tipper truck on the Lekki-Epe expressway.", 180_000,
           [(58, ClaimStatus.UNDER_REVIEW, None, "Assessor will inspect at Lekki on Thursday."),
            (52, ClaimStatus.APPROVED, 150_000, "Approved less the excess on glass (N30,000). Replacement at our partner workshop.")],
           document="windscreen-quote.pdf")  # fmt: skip
    _claim(w, "kunle", camry, 1, 1,
           "Right side mirror stolen while parked overnight on Fola Osibo Road. Police extract attached.", 95_000, [],
           document="police-extract.pdf")  # fmt: skip

    # Kunle: asked three insurers for RX 350 quotes; two have answered.
    with back_in_time(w, 3, time(20, 0)):
        _group, apps = insurance.request_quotes(
            db, w.u("kunle"), vehicle_id=w.veh("kunle_rx").id, cover_type="comprehensive",
            details="Second car, mostly weekend use. Garage parking at home. No claims in 5 years.",
        )  # fmt: skip
        db.commit()
        for app in apps:
            insurance.announce_application(db, app)
    # SafeRoad and Shield have quoted; Harmony has not answered yet.
    premiums = {
        "saferoad": (1_120_000, "Comprehensive at 3.2% of N35,000,000. Excess N75,000."),
        "shield": (1_050_000, "Comprehensive Plus at 3% with tracker discount. Flood cover and courtesy car included."),
    }  # fmt: skip
    for insurer_key, (premium, terms) in premiums.items():
        app = next(a for a in apps if a.insurer_id == w.u(insurer_key).id)
        with back_in_time(w, 2, time(11, 0)):
            insurance.make_offer(db, w.u(insurer_key), app.id, premium_minor=premium * 100,
                                 terms=terms, valid_days=14)  # fmt: skip

    # Emeka: active cover on the Hilux; one claim under review, one rejected.
    hilux = _policy(w, "emeka", "shield_comprehensive", "emeka_hilux",
                    "Company pickup used for site visits in Lagos and Ogun.", 1_350_000,
                    "Comprehensive Plus at 3% of N45,000,000 agreed value. Excess N100,000.", 200)  # fmt: skip
    _claim(w, "emeka", hilux, 90, 3,
           "Rear axle damaged while carrying cement bags for a client.", 640_000,
           [(88, ClaimStatus.UNDER_REVIEW, None, None),
            (80, ClaimStatus.REJECTED, None, "Declined: the vehicle was used for paid haulage, which the private policy excludes (section 4.2).")])  # fmt: skip
    _claim(w, "emeka", hilux, 6, 7,
           "Rear-ended at the Ikeja Along traffic light. Tailgate and rear bumper damaged; other driver's details in the police report.",
           420_000, [(4, ClaimStatus.UNDER_REVIEW, None, "Repair estimate received; assessor visit booked.")],
           document="police-report.pdf")  # fmt: skip

    # Chioma: statutory third-party cover. Halima: cover ending in three weeks.
    _policy(w, "chioma", "shield_third_party", "chioma_corolla", "Private use.", 15_000,
            "Statutory third-party liability.", 30)  # fmt: skip
    _policy(w, "halima", "saferoad_comprehensive", "halima_crv",
            "Daily commute Victoria Island to Ikoyi. Parked in an estate car park.", 735_000,
            "Comprehensive at 3.5% of N21,000,000. Excess N50,000.", 345)  # fmt: skip

    # Aisha: last year's policy has expired; the renewal is waiting for the insurer.
    old = _policy(w, "aisha", "harmony_comprehensive", "aisha_gx",
                  "Kept in a guarded compound in Wuse 2.", 1_280_000,
                  "Comprehensive at 3.2% of N40,000,000. Excess N100,000.", 400)  # fmt: skip
    insurance.run_policy_lifecycle(db)  # marks it expired (the daily job does this on staging)
    db.refresh(old)
    with back_in_time(w, 2, time(9, 0)):
        renewal = insurance.renew(db, w.u("aisha"), old.id)
        db.commit()
        insurance.announce_application(db, renewal)

    # Segun accepted an offer but has not paid; Tobi was declined; Ifeoma is waiting.
    with back_in_time(w, 5, time(13, 0)):
        seg = _apply(
            w,
            "segun",
            "saferoad_tpft",
            "segun_sienna",
            "Family car, school runs in Magodo and Ikeja.",
        )
    with back_in_time(w, 4, time(10, 0)):
        insurance.make_offer(db, w.u("saferoad"), seg.id, premium_minor=95_000_00,
                             terms="Third-party, fire and theft. Theft cover needs a working immobiliser.", valid_days=14)  # fmt: skip
    with back_in_time(w, 3, time(21, 0)):
        insurance.answer_offer(db, w.u("segun"), seg.id, True)
    with back_in_time(w, 8, time(15, 0)):
        tob = _apply(
            w,
            "tobi",
            "shield_comprehensive",
            "tobi_corolla",
            "Daily driver, Ajah to Lekki Phase 1.",
        )
    with back_in_time(w, 7, time(11, 0)):
        insurance.decline_application(db, w.u("shield"), tob.id,
                                      "We only offer comprehensive cover on cars up to 10 years old. Third-Party, Fire and Theft is available.")  # fmt: skip
    with back_in_time(w, 1, time(16, 30)):
        _apply(
            w,
            "ifeoma",
            "harmony_comprehensive",
            "ifeoma_sorento",
            "Used in Port Harcourt GRA and Trans-Amadi; parked in a secured compound.",
        )

    _chat(w, "renewal", [
        ("halima", at(w, 21, 14, 0), "Good afternoon, my CR-V policy ends soon. Can I renew it early?"),
        ("saferoad", at(w, 21, 14, 35), "Good afternoon Halima. Yes, tap Renew on the policy from 30 days before it ends; the new cover starts the day the old one ends, so there's no gap."),
        ("halima", at(w, 21, 14, 40), "Perfect, thank you."),
    ])  # fmt: skip


# ======================================================================================
# Part requests
# ======================================================================================
@story("part-requests")
def part_requests(w: World) -> None:
    db = w.db
    with back_in_time(w, 2, time(9, 15)):
        pr1 = catalog.create_part_request(
            db, w.u("kunle"), description="Rear left tail lamp (outer, on the body). The LED unit cracked after someone reversed into me.",
            vehicle_id=w.veh("kunle_rx").id, make=None, model=None, year=None, city=None,
        )  # fmt: skip
    with back_in_time(w, 1.8, time(11, 0)):
        catalog.quote_part_request(db, w.u("chukwudi_spares"), pr1.id, price_minor=145_000_00,
                                   message="Tokunbo original Koito, no cracks. You can add it to your cart from the link.",
                                   listing_id=w.lst("tail_rx").id)  # fmt: skip
    with back_in_time(w, 1.2, time(16, 30)):
        catalog.quote_part_request(db, w.u("ikeja_genuine"), pr1.id, price_minor=265_000_00,
                                   message="Brand new genuine Lexus part. Available in 3 working days from our Dubai supplier.",
                                   listing_id=None)  # fmt: skip
    with back_in_time(w, 4, time(12, 0)):
        pr2 = catalog.create_part_request(
            db, w.u("emeka"), description="Turbocharger for the 2.8 GD-6 (1GD) engine. Whistling and losing power on hills.",
            vehicle_id=w.veh("emeka_hilux").id, make=None, model=None, year=None, city=None,
        )  # fmt: skip
    with back_in_time(w, 3, time(10, 40)):
        catalog.quote_part_request(db, w.u("garki_spares"), pr2.id, price_minor=780_000_00,
                                   message="Refurbished original turbo with 3 months warranty. We can send it to Lagos in 2 days.",
                                   listing_id=None)  # fmt: skip
    with back_in_time(w, 15, time(8, 30)):
        pr3 = catalog.create_part_request(
            db, w.u("chioma"), description="Driver side power window regulator and motor.",
            vehicle_id=w.veh("chioma_accord").id, make=None, model=None, year=None, city=None,
        )  # fmt: skip
    with back_in_time(w, 14, time(13, 0)):
        catalog.quote_part_request(db, w.u("chukwudi_spares"), pr3.id, price_minor=48_000_00,
                                   message="Tokunbo regulator with motor, tested.", listing_id=None)  # fmt: skip
    with back_in_time(w, 12, time(9, 0)):
        catalog.close_part_request(db, w.u("chioma"), pr3.id)
    with back_in_time(w, 0.5):
        catalog.create_part_request(
            db, w.u("aisha"), description="Front grille for the 2016 facelift, chrome. Mine was damaged by a pothole on the airport road.",
            vehicle_id=w.veh("aisha_gx").id, make=None, model=None, year=None, city=None,
        )  # fmt: skip


# ======================================================================================
# Money settles: escrow releases and payouts
# ======================================================================================
def _release_due(w: World, min_days_ago: float) -> None:
    """Release escrow the way the scheduled job would have: `hold_days` after completion,
    unless a dispute is open. Only demo customers' transactions are touched."""
    db = w.db
    hold = timedelta(days=payments.get_payout_settings(db).hold_days)
    customers = [w.u(c[0]).id for c in data.CUSTOMERS]
    open_disputes = select(Dispute.transaction_id).where(Dispute.status != DisputeStatus.RESOLVED)
    rows = db.scalars(
        select(Transaction)
        .where(
            Transaction.escrow_status == EscrowStatus.HELD,
            Transaction.completed_at.is_not(None),
            Transaction.completed_at <= w.now - hold,
            Transaction.customer_id.in_(customers),
            Transaction.id.not_in(open_disputes),
        )
        .order_by(Transaction.completed_at)
    ).all()
    for tx in rows:
        released_at = tx.completed_at + hold
        days_ago = (w.now - released_at) / timedelta(days=1)
        if days_ago < min_days_ago:
            continue
        with back_in_time(w, days_ago):
            payments.release_escrow(db, tx.id)


@story("escrow-older")
def escrow_older(w: World) -> None:
    _release_due(w, 10)


@story("payouts")
def payouts(w: World) -> None:
    """Ten days ago the weekly payout run sent providers their earnings; one was held."""
    db = w.db
    with back_in_time(w, 10, time(7, 0)) as moment:
        payments.schedule_payouts(db, today=w.today)
        rows = db.scalars(select(Payout).where(Payout.status == PayoutStatus.SCHEDULED)).all()
        for payout in rows:
            if payout.provider_id == w.u("berger_mart").id:
                payments.hold_payout(db, payout.id, admin=w.admin, ip=None)
            else:
                payments.release_payout(db, payout.id, admin=w.admin, ip=None)
    for payout in rows:
        payout.due_date = moment.astimezone(LAGOS).date()
    db.commit()


@story("escrow-recent")
def escrow_recent(w: World) -> None:
    _release_due(w, 0)


# ======================================================================================
# Last touches
# ======================================================================================
@story("hero-cart")
def hero_cart(w: World) -> None:
    """Kunle has a few parts waiting in his cart, from two sellers."""
    for key, qty in (("wipers_bosch", 1), ("plugs_denso", 1), ("battery_varta", 1)):
        orders.set_cart_item(w.db, w.u("kunle"), w.lst(key).id, qty)


@story("tow-presence")
def tow_presence(w: World) -> None:
    """Free tow trucks are online at their usual spots (busy ones keep their trip position).
    Presence goes stale after 30 minutes without the app: providers go online in the app."""
    db = w.db
    busy = set(db.scalars(
        select(HaulageJob.provider_id)
        .join(Transaction, Transaction.id == HaulageJob.transaction_id)
        .where(Transaction.status.in_(haulage.ACTIVE_STATUSES))
    ))  # fmt: skip
    for key, base in TOW_BASES.items():
        if w.u(key).id not in busy:
            set_presence(w, key, base)


@story("inbox-read")
def inbox_read(w: World) -> None:
    """People have read their older notifications; the last two days stay unread."""
    ids = [u.id for u in w.users.values()]
    cutoff = w.now - timedelta(days=2)
    w.db.execute(
        update(Notification)
        .where(Notification.user_id.in_(ids), Notification.read_at.is_(None), Notification.created_at < cutoff)
        .values(read_at=Notification.created_at + timedelta(hours=2))
    )  # fmt: skip
    w.db.commit()
