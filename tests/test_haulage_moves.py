"""Haulage moves: post a planned move, companies quote, accept one, pay, deliver."""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.core.db import utcnow
from app.core.permissions import Role
from app.modules.haulage.models import MoveRequest
from app.modules.identity.models import KycStatus
from tests.factories import auth_headers, make_user
from tests.test_haulage import IKEJA, VI, _offers, _pay, _provider, _request

API = "/api/v1"
ABUJA = {"latitude": 9.0765, "longitude": 7.3986, "address": "Wuse 2, Abuja"}


def _day(days: int = 3) -> str:
    return (utcnow().date() + timedelta(days=days)).isoformat()


def _post(client, customer, **extra):
    body = {
        "kind": "vehicle", "pickup": VI, "drop": ABUJA, "move_date": _day(),
        "description": "Black Toyota Corolla 2014", "drivable": False, **extra,
    }  # fmt: skip
    r = client.post(f"{API}/haulage/moves", json=body, headers=auth_headers(customer))
    assert r.status_code == 201, r.text
    return r.json()


def _quote(client, provider, move_id, naira, note=None):
    return client.put(
        f"{API}/haulage/moves/{move_id}/quote",
        json={"price_minor": naira * 100, "note": note},
        headers=auth_headers(provider),
    )


@pytest.fixture
def customer(db):
    return make_user(db, Role.VEHICLE_OWNER)


def test_move_quotes_accept_pay_and_deliver(client, db, customer):
    a = _provider(client, db, 6.43, 3.42)
    b = _provider(client, db, 6.45, 3.40)
    move = _post(client, customer)
    assert move["status"] == "open" and move["ref"].startswith("MOV-")
    assert move["distance_km"] > 500  # Lagos to Abuja
    assert move["actions"] == ["cancel"]

    # Companies see it on the board and quote; one revises.
    board = client.get(f"{API}/haulage/moves/board", headers=auth_headers(a)).json()["items"]
    assert [m["id"] for m in board] == [move["id"]] and board[0]["actions"] == ["quote"]
    assert _quote(client, a, move["id"], 450_000, "Open carrier, 2 days").status_code == 200
    assert _quote(client, b, move["id"], 420_000).status_code == 200
    revised = _quote(client, a, move["id"], 400_000, "Open carrier, 2 days").json()
    assert revised["quotes"][0]["price_minor"] == 400_000_00 and "withdraw" in revised["actions"]

    # The customer sees both, cheapest first; a company sees only its own.
    mine = client.get(f"{API}/haulage/moves/{move['id']}", headers=auth_headers(customer)).json()
    assert [q["price_minor"] for q in mine["quotes"]] == [400_000_00, 420_000_00]
    assert "accept" in mine["actions"] and mine["quote_count"] == 2
    seen_by_b = client.get(f"{API}/haulage/moves/{move['id']}", headers=auth_headers(b)).json()
    assert len(seen_by_b["quotes"]) == 1 and seen_by_b["quotes"][0]["price_minor"] == 420_000_00

    # Accept a's quote: a job with a, at a's price, waiting for payment.
    quote_a = mine["quotes"][0]["id"]
    booked = client.post(
        f"{API}/haulage/moves/{move['id']}/quotes/{quote_a}/accept", headers=auth_headers(customer)
    )
    assert booked.status_code == 200, booked.text
    job = booked.json()["job"]
    assert booked.json()["move"]["status"] == "booked"
    assert job["provider_id"] == str(a.id) and job["fare_minor"] == 400_000_00
    assert job["status"] == "pending" and "pay" in job["actions"]
    assert job["scheduled_for"] == _day()
    # Accepting again returns the same job; the other quote is closed.
    again = client.post(
        f"{API}/haulage/moves/{move['id']}/quotes/{quote_a}/accept", headers=auth_headers(customer)
    )
    assert again.json()["job"]["id"] == job["id"]
    assert _quote(client, b, move["id"], 300_000).status_code == 422

    # Paying confirms it with a straight away (no search, no offers to others).
    _pay(client, customer, job)
    path = f"{API}/haulage/jobs/{job['id']}"
    paid = client.get(path, headers=auth_headers(customer)).json()
    assert paid["status"] == "confirmed" and paid["escrow_status"] == "held"
    assert _offers(client, b) == []
    for step, expected in (
        ("start", "en_route"),
        ("pickup", "in_transit"),
        ("complete", "completed"),
    ):
        r = client.post(f"{path}/{step}", headers=auth_headers(a))
        assert r.json()["status"] == expected, r.text


def test_a_booked_move_for_later_does_not_block_tows_today(client, db, customer):
    company = _provider(client, db, 6.43, 3.42)
    move = _post(client, customer, move_date=_day(5))
    quote = _quote(client, company, move["id"], 300_000).json()["quotes"][0]["id"]
    job = client.post(
        f"{API}/haulage/moves/{move['id']}/quotes/{quote}/accept", headers=auth_headers(customer)
    ).json()["job"]
    _pay(client, customer, job)
    # Still free for an emergency tow today.
    other = make_user(db, Role.VEHICLE_OWNER)
    tow = _request(client, other)
    _pay(client, other, tow)
    offers = _offers(client, company)
    assert [o["job_id"] for o in offers] == [tow["id"]]
    accepted = client.post(
        f"{API}/haulage/offers/{offers[0]['offer_id']}/accept", headers=auth_headers(company)
    )
    assert accepted.status_code == 200, accepted.text


def test_goods_moves_and_rules(client, db, customer):
    company = _provider(client, db, 6.43, 3.42)
    goods = _post(
        client, customer, kind="goods", description="Generator and 20 bags of cement",
        drop=IKEJA, drivable=True, vehicle_class="suv",
    )  # fmt: skip
    assert goods["kind"] == "goods" and goods["drivable"] is None and goods["vehicle_class"] is None

    # Dates: not in the past, not too far ahead.
    for days, code in ((-1, "move_date_past"), (400, "move_date_far")):
        r = client.post(
            f"{API}/haulage/moves",
            json={"kind": "goods", "pickup": VI, "drop": IKEJA, "move_date": _day(days), "description": "x"},
            headers=auth_headers(customer),
        )  # fmt: skip
        assert r.json()["error"]["code"] == code

    # Only verified companies quote; customers can't quote; nobody quotes their own request.
    unverified = _provider(client, db, 6.43, 3.42, kyc=KycStatus.PENDING)
    assert _quote(client, unverified, goods["id"], 50_000).status_code == 403
    assert _quote(client, customer, goods["id"], 50_000).status_code == 403
    own = _post(client, company, kind="goods", description="Spare tyres")
    assert _quote(client, company, own["id"], 50_000).json()["error"]["code"] == "own_move"

    # Withdrawn quotes disappear for the customer; cancelling closes the request.
    _quote(client, company, goods["id"], 60_000)
    client.delete(f"{API}/haulage/moves/{goods['id']}/quote", headers=auth_headers(company))
    seen = client.get(f"{API}/haulage/moves/{goods['id']}", headers=auth_headers(customer)).json()
    assert seen["quotes"] == [] and seen["quote_count"] == 0
    cancelled = client.post(
        f"{API}/haulage/moves/{goods['id']}/cancel", headers=auth_headers(customer)
    ).json()
    assert cancelled["status"] == "cancelled"
    assert _quote(client, company, goods["id"], 60_000).json()["error"]["code"] == "move_closed"
    # A stranger who never quoted can't open a closed request.
    stranger = _provider(client, db, 6.43, 3.42)
    r = client.get(f"{API}/haulage/moves/{goods['id']}", headers=auth_headers(stranger))
    assert r.status_code == 404


def test_past_moving_day_expires_and_cancelled_job_cancels_move(client, db, customer):
    company = _provider(client, db, 6.43, 3.42)
    old = _post(client, customer)
    row = db.get(MoveRequest, old["id"])
    row.move_date = utcnow().date() - timedelta(days=1)
    db.commit()
    seen = client.get(f"{API}/haulage/moves/{old['id']}", headers=auth_headers(customer)).json()
    assert seen["status"] == "expired" and seen["actions"] == []
    board = client.get(f"{API}/haulage/moves/board", headers=auth_headers(company)).json()
    assert board["items"] == []

    move = _post(client, customer)
    quote = _quote(client, company, move["id"], 300_000).json()["quotes"][0]["id"]
    job = client.post(
        f"{API}/haulage/moves/{move['id']}/quotes/{quote}/accept", headers=auth_headers(customer)
    ).json()["job"]
    r = client.post(
        f"{API}/haulage/jobs/{job['id']}/cancel", json={}, headers=auth_headers(customer)
    )
    assert r.status_code == 200, r.text
    after = client.get(f"{API}/haulage/moves/{move['id']}", headers=auth_headers(customer)).json()
    assert after["status"] == "cancelled"


def test_nearby_companies_are_notified_and_customer_hears_of_quotes(client, db, customer):
    near = _provider(client, db, 6.43, 3.42)
    _provider(client, db, 12.0, 8.5)  # Kano: too far to be told
    move = _post(client, customer)
    inbox = client.get(f"{API}/me/notifications", headers=auth_headers(near)).json()
    assert inbox["items"][0]["data"]["move_id"] == move["id"]
    _quote(client, near, move["id"], 350_000)
    told = client.get(f"{API}/me/notifications", headers=auth_headers(customer)).json()
    assert "₦350,000" in told["items"][0]["body"]


def test_quotes_show_the_company_rating_from_reviews(client, db, customer):
    company = _provider(client, db, 6.43, 3.42)
    move = _post(client, customer)
    quote = _quote(client, company, move["id"], 300_000).json()["quotes"][0]
    assert quote["rating_average"] == 0.0 and quote["rating_count"] == 0
    job = client.post(
        f"{API}/haulage/moves/{move['id']}/quotes/{quote['id']}/accept",
        headers=auth_headers(customer),
    ).json()["job"]
    _pay(client, customer, job)
    for step in ("start", "pickup", "complete"):
        client.post(f"{API}/haulage/jobs/{job['id']}/{step}", headers=auth_headers(company))
    review = client.post(
        f"{API}/reviews",
        json={"transaction_ref": job["ref"], "rating": 4, "comment": "On time, careful."},
        headers=auth_headers(customer),
    )
    assert review.status_code == 201, review.text

    other = make_user(db, Role.VEHICLE_OWNER)
    next_move = _post(client, other)
    _quote(client, company, next_move["id"], 280_000)
    seen = client.get(f"{API}/haulage/moves/{next_move['id']}", headers=auth_headers(other)).json()
    assert seen["quotes"][0]["rating_average"] == 4.0
    assert seen["quotes"][0]["rating_count"] == 1
    assert seen["quotes"][0]["jobs_done"] == 1
