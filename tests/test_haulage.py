"""Haulage: estimate, dispatch by distance (PostGIS), first-to-accept, trip, tracking, SOS."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from starlette.websockets import WebSocketDisconnect

from app.core.db import utcnow
from app.core.permissions import Role
from app.core.security import create_token
from app.modules.haulage import service
from app.modules.haulage.models import ProviderLocation
from app.modules.identity.models import KycStatus
from tests.factories import auth_headers, make_user

API = "/api/v1"
VI = {"latitude": 6.4281, "longitude": 3.4219, "address": "Victoria Island"}  # pickup
IKEJA = {"latitude": 6.6018, "longitude": 3.3515, "address": "Ikeja"}  # drop


def _provider(client, db, lat, lng, *, available=True, kyc=KycStatus.APPROVED):
    user = make_user(db, Role.HAULAGE_PROVIDER, kyc=kyc)
    client.put(
        f"{API}/me/haulage/presence",
        json={"available": available, "latitude": lat, "longitude": lng},
        headers=auth_headers(user),
    )
    return user


def _request(client, customer, sos=False):
    response = client.post(
        f"{API}/haulage/jobs",
        json={"pickup": VI, "drop": IKEJA, "vehicle_description": "Corolla", "sos": sos},
        headers=auth_headers(customer),
    )
    assert response.status_code == 201, response.text
    return response.json()


def _pay(client, customer, job):
    paid = client.post(
        f"{API}/payments",
        json={"transaction_id": job["transaction_id"]},
        headers={**auth_headers(customer), "Idempotency-Key": f"p-{job['id']}"},
    )
    assert paid.status_code == 200, paid.text
    client.post(f"{API}/payments/{paid.json()['reference']}/verify", headers=auth_headers(customer))


def _offers(client, provider):
    return client.get(f"{API}/me/haulage/offers", headers=auth_headers(provider)).json()


@pytest.fixture
def customer(db):
    return make_user(db, Role.VEHICLE_OWNER)


def test_fare_estimate_and_sos_surcharge(client):
    q = "pickup_lat=6.4281&pickup_lng=3.4219&drop_lat=6.6018&drop_lng=3.3515"
    normal = client.get(f"{API}/haulage/estimate?{q}").json()
    sos = client.get(f"{API}/haulage/estimate?{q}&sos=true").json()
    assert 20 < normal["distance_km"] < 35  # about 22 km straight line x 1.3
    assert sos["fare_minor"] == pytest.approx(normal["fare_minor"] * 1.5, abs=200)
    assert normal["fare_minor"] >= service.MIN_FARE_MINOR


def test_dispatch_offers_nearest_available_verified_providers(client, db, customer):
    near = _provider(client, db, 6.4300, 3.4200)  # ~300 m from the pickup
    mid = _provider(client, db, 6.4700, 3.4000)  # ~5 km
    _provider(client, db, 9.0765, 7.3986)  # Abuja: far outside the radius
    _provider(client, db, 6.4290, 3.4210, available=False)  # offline
    _provider(client, db, 6.4290, 3.4210, kyc=KycStatus.PENDING)  # not verified
    job = _request(client, customer)
    assert job["status"] == "pending" and job["payment_due"] is True
    assert _offers(client, near) == []  # nothing is offered before payment
    _pay(client, customer, job)
    assert (
        client.get(f"{API}/haulage/jobs/{job['id']}", headers=auth_headers(customer)).json()[
            "status"
        ]
        == "searching"
    )
    near_offer, mid_offer = _offers(client, near), _offers(client, mid)
    assert len(near_offer) == 1 and len(mid_offer) == 1
    assert near_offer[0]["distance_to_pickup_m"] < mid_offer[0]["distance_to_pickup_m"]
    # The driver sees both pins on the map before accepting.
    assert near_offer[0]["pickup"] == VI and near_offer[0]["drop"] == IKEJA


def test_first_to_accept_wins_and_trip_lifecycle(client, db, customer):
    a = _provider(client, db, 6.4300, 3.4200)
    b = _provider(client, db, 6.4400, 3.4100)
    job = _request(client, customer)
    _pay(client, customer, job)
    offer_a, offer_b = _offers(client, a)[0], _offers(client, b)[0]
    won = client.post(f"{API}/haulage/offers/{offer_a['offer_id']}/accept", headers=auth_headers(a))
    assert won.status_code == 200 and won.json()["status"] == "confirmed"
    lost = client.post(
        f"{API}/haulage/offers/{offer_b['offer_id']}/accept", headers=auth_headers(b)
    )
    assert lost.status_code == 422  # b's offer was expired when a won
    assert (
        client.post(
            f"{API}/haulage/offers/{offer_a['offer_id']}/accept", headers=auth_headers(b)
        ).status_code
        == 404
    )

    path = f"{API}/haulage/jobs/{job['id']}"
    assert client.post(f"{path}/pickup", headers=auth_headers(a)).status_code == 422  # not started
    assert client.post(f"{path}/start", headers=auth_headers(b)).status_code == 404
    assert client.post(f"{path}/start", headers=auth_headers(a)).json()["status"] == "en_route"
    track = client.get(f"{path}/tracking", headers=auth_headers(customer)).json()
    assert track["provider_location"] and track["eta_minutes"] >= 1
    assert client.post(f"{path}/pickup", headers=auth_headers(a)).json()["status"] == "in_transit"
    assert client.post(f"{path}/cancel", json={}, headers=auth_headers(customer)).status_code == 422
    done = client.post(f"{path}/complete", headers=auth_headers(a)).json()
    assert done["status"] == "completed" and done["escrow_status"] == "held"
    assert (
        client.get(f"{path}", headers=auth_headers(make_user(db, Role.VEHICLE_OWNER))).status_code
        == 404
    )


def test_busy_provider_gets_no_new_offers(client, db, customer):
    provider = _provider(client, db, 6.4300, 3.4200)
    first = _request(client, customer)
    _pay(client, customer, first)
    offer = _offers(client, provider)[0]
    client.post(f"{API}/haulage/offers/{offer['offer_id']}/accept", headers=auth_headers(provider))
    second = _request(client, make_user(db, Role.VEHICLE_OWNER))
    _pay(client, db.get(type(customer), second["customer_id"]), second)
    assert _offers(client, provider) == []


def test_cancel_refunds_and_withdraws_offers(client, db, customer):
    provider = _provider(client, db, 6.4300, 3.4200)
    job = _request(client, customer)
    _pay(client, customer, job)
    cancelled = client.post(
        f"{API}/haulage/jobs/{job['id']}/cancel",
        json={"reason": "Fixed it"},
        headers=auth_headers(customer),
    )
    assert (
        cancelled.json()["status"] == "cancelled"
        and cancelled.json()["escrow_status"] == "refunded"
    )
    assert _offers(client, provider) == []


def test_redispatch_widens_the_search(client, db, customer):
    far = _provider(client, db, 6.60, 3.35)  # ~22 km from VI: outside the 10 km first round
    job = _request(client, customer)
    _pay(client, customer, job)
    assert _offers(client, far) == []
    from datetime import timedelta

    from app.core.db import utcnow
    from app.modules.haulage.models import JobOffer

    for offer in db.query(JobOffer).all():  # none exist, but age any that do
        offer.expires_at = utcnow() - timedelta(minutes=1)
    assert service.redispatch_searching(db) == 0  # round 2 = 20 km, still too far
    assert service.redispatch_searching(db) == 1  # round 3 = 30 km
    assert len(_offers(client, far)) == 1


def test_sos_board_priority_and_permissions(client, db, customer):
    provider = _provider(client, db, 6.4300, 3.4200)
    sos = _request(client, customer, sos=True)
    normal = _request(client, customer)
    _pay(client, customer, sos)
    _pay(client, customer, normal)
    assert _offers(client, provider)[0]["is_sos"] is True  # SOS listed first
    support = make_user(db, Role.SUPPORT)
    board = client.get(f"{API}/admin/haulage/sos", headers=auth_headers(support)).json()
    assert [b["ref"] for b in board] == [sos["ref"]] and board[0]["provider"] is None
    assert client.get(f"{API}/admin/haulage/sos", headers=auth_headers(customer)).status_code == 403


def test_websocket_tracking(client, db, customer):
    provider = _provider(client, db, 6.4300, 3.4200)
    job = _request(client, customer)
    _pay(client, customer, job)
    offer = _offers(client, provider)[0]
    client.post(f"{API}/haulage/offers/{offer['offer_id']}/accept", headers=auth_headers(provider))
    url = f"{API}/ws/jobs/{job['id']}/track"
    with client.websocket_connect(f"{url}?token={create_token(customer.id)}") as ws:
        first = ws.receive_json()
        assert first["status"] == "confirmed"
        client.post(f"{API}/haulage/jobs/{job['id']}/start", headers=auth_headers(provider))
        assert ws.receive_json()["status"] == "en_route"
        client.put(
            f"{API}/me/haulage/presence",
            json={"available": True, "latitude": 6.4290, "longitude": 3.4210},
            headers=auth_headers(provider),
        )
        moved = ws.receive_json()
        assert moved["provider_location"]["latitude"] == pytest.approx(6.4290)
    stranger = make_user(db, Role.VEHICLE_OWNER)
    with pytest.raises(Exception):  # noqa: B017,PT011 - connection is refused
        with client.websocket_connect(f"{url}?token={create_token(stranger.id)}"):
            pass


def test_reviewed_tow_replays_and_new_tracking_socket_sees_dispatch(client, db, customer):
    headers = {**auth_headers(customer), "Idempotency-Key": "reviewed-tow"}
    body = {"pickup": VI, "drop": IKEJA, "expected_fare_minor": 1}
    url = f"{API}/haulage/jobs"
    assert client.post(url, json=body, headers=headers).status_code == 409
    _, fare = service.estimate_fare(
        db, (VI["latitude"], VI["longitude"]), (IKEJA["latitude"], IKEJA["longitude"]), False
    )
    body["expected_fare_minor"] = fare
    result = client.post(url, json=body, headers=headers)
    assert result.status_code == 201
    job = result.json()
    assert job["pickup"] == VI and job["drop"] == IKEJA
    assert client.post(url, json=body, headers=headers).json() == job
    assert len(client.get(url, headers=headers).json()["items"]) == 1

    track = f"{API}/ws/jobs/{job['id']}/track"
    with client.websocket_connect(track) as ws:
        ws.send_json({"type": "auth", "token": create_token(customer.id)})
        assert ws.receive_json()["status"] == "pending"
        _pay(client, customer, job)
        assert ws.receive_json()["status"] == "searching"

    stranger = make_user(db, Role.VEHICLE_OWNER)
    with client.websocket_connect(track) as ws:
        ws.send_json({"type": "auth", "token": create_token(stranger.id)})
        with pytest.raises(WebSocketDisconnect) as denied:
            ws.receive_json()
        assert denied.value.code == 4401
    assert client.get(url, headers=auth_headers(stranger)).json()["items"] == []


def test_background_updates_only_work_for_the_current_job_session(client, db, customer):
    provider = _provider(client, db, 6.43, 3.42)
    job = _request(client, customer)
    _pay(client, customer, job)
    offer = _offers(client, provider)[0]
    client.post(f"{API}/haulage/offers/{offer['offer_id']}/accept", headers=auth_headers(provider))
    url = f"{API}/haulage/jobs/{job['id']}"
    session = f"{url}/tracking-session"
    assert client.post(session, headers=auth_headers(customer)).status_code == 403
    response = client.post(session, headers=auth_headers(provider))
    assert response.status_code == 200
    token = response.json()["token"]
    scoped = {"Authorization": f"Bearer {token}"}
    assert client.get(f"{url}/tracking", headers=scoped).status_code == 401
    other = _request(client, customer)
    update = {"latitude": 6.45, "longitude": 3.41, "observed_at": utcnow().isoformat()}
    assert (
        client.put(f"{url}/location", json=update, headers=auth_headers(provider)).status_code
        == 401
    )
    assert (
        client.put(
            f"{API}/haulage/jobs/{other['id']}/location", json=update, headers=scoped
        ).status_code
        == 401
    )
    assert client.put(f"{url}/location", json=update, headers=scoped).status_code == 204
    state = client.get(f"{url}/tracking", headers=auth_headers(customer)).json()
    assert state["provider_location"]["latitude"] == pytest.approx(6.45)
    update["latitude"] = 6.51
    assert client.put(f"{url}/location", json=update, headers=scoped).status_code == 204
    assert client.get(f"{url}/tracking", headers=auth_headers(customer)).json()[
        "provider_location"
    ]["latitude"] == pytest.approx(6.45)
    assert client.delete(session, headers=auth_headers(provider)).status_code == 204
    assert client.put(f"{url}/location", json=update, headers=scoped).status_code == 403

    current = client.post(session, headers=auth_headers(provider)).json()["token"]
    assert client.post(f"{url}/start", headers=auth_headers(provider)).status_code == 200
    assert client.post(f"{url}/pickup", headers=auth_headers(provider)).status_code == 200
    assert client.post(f"{url}/complete", headers=auth_headers(provider)).status_code == 200
    assert (
        client.put(
            f"{url}/location", json=update, headers={"Authorization": f"Bearer {current}"}
        ).status_code
        == 403
    )


def test_expired_mobile_presence_is_ineligible_for_dispatch(client, db, customer):
    provider = _provider(client, db, 6.43, 3.42)
    route = f"{API}/me/haulage/presence"
    value = {"available": True, "latitude": 6.43, "longitude": 3.42, "mobile_lease": True}
    assert client.put(route, json=value, headers=auth_headers(provider)).json()["lease_expires_at"]
    db.get(ProviderLocation, provider.id).lease_expires_at = utcnow() - timedelta(seconds=1)
    db.commit()

    _pay(client, customer, _request(client, customer))
    assert _offers(client, provider) == []


def test_customer_sees_which_companies_got_and_opened_the_request(client, db, customer):
    near = _provider(client, db, 6.43, 3.43)
    far = _provider(client, db, 6.44, 3.44)
    job = _request(client, customer)
    before = client.get(
        f"{API}/haulage/jobs/{job['id']}/search", headers=auth_headers(customer)
    ).json()
    assert before["paid"] is False and before["companies"] == []  # nothing is sent before payment
    _pay(client, customer, job)
    _offers(client, near)  # only this company opens the app
    progress = client.get(f"{API}/haulage/jobs/{job['id']}/search", headers=auth_headers(customer))
    assert progress.status_code == 200, progress.text
    body = progress.json()
    assert body["paid"] is True and body["status"] == "searching"
    seen = {c["name"]: c["seen"] for c in body["companies"]}
    assert seen == {near.display_name: True, far.display_name: False}
    stranger = make_user(db, Role.VEHICLE_OWNER)
    assert (
        client.get(
            f"{API}/haulage/jobs/{job['id']}/search", headers=auth_headers(stranger)
        ).status_code
        == 404
    )


def test_pay_after_searches_at_once_and_needs_payment_before_loading(client, db, customer):
    truck = _provider(client, db, 6.43, 3.42)
    r = client.post(
        f"{API}/haulage/jobs",
        json={"pickup": VI, "drop": IKEJA, "vehicle_description": "Corolla", "pay_later": True},
        headers=auth_headers(customer),
    )
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["status"] == "searching" and job["pay_later"] is True
    assert "pay" not in job["actions"]  # nothing to pay until a truck accepts
    offer = _offers(client, truck)[0]  # dispatched without payment
    accepted = client.post(
        f"{API}/haulage/offers/{offer['offer_id']}/accept", headers=auth_headers(truck)
    )
    assert accepted.status_code == 200
    mine = client.get(f"{API}/haulage/jobs/{job['id']}", headers=auth_headers(customer)).json()
    assert "pay" in mine["actions"] and mine["payment_due"] is True

    path = f"{API}/haulage/jobs/{job['id']}"
    client.post(f"{path}/start", headers=auth_headers(truck))
    blocked = client.post(f"{path}/pickup", headers=auth_headers(truck))
    assert blocked.status_code == 422 and blocked.json()["error"]["code"] == "payment_required"
    _pay(client, customer, job)
    loaded = client.post(f"{path}/pickup", headers=auth_headers(truck))
    assert loaded.status_code == 200 and loaded.json()["escrow_status"] == "held"


def test_requests_nobody_takes_are_cancelled_after_30_minutes(client, db, customer):
    from app.modules.payments.models import Transaction

    job = _request(client, customer)
    _pay(client, customer, job)
    tx = db.get(Transaction, uuid.UUID(job["transaction_id"]))
    tx.paid_at = tx.paid_at - timedelta(minutes=31)
    db.commit()
    service.redispatch_searching(db)
    db.expire_all()
    after = client.get(f"{API}/haulage/jobs/{job['id']}", headers=auth_headers(customer)).json()
    assert after["status"] == "cancelled" and after["escrow_status"] == "refunded"


def test_an_offer_that_ran_out_comes_back_until_someone_accepts(client, db, customer):
    from app.modules.haulage.models import JobOffer

    slow = _provider(client, db, 6.43, 3.42)
    no = _provider(client, db, 6.431, 3.421)
    job = _request(client, customer)
    _pay(client, customer, job)
    declined = _offers(client, no)[0]
    client.post(f"{API}/haulage/offers/{declined['offer_id']}/decline", headers=auth_headers(no))
    for round_ in range(6):  # well past the rounds in which the search area grows
        assert len(_offers(client, slow)) == 1, f"round {round_}"
        for offer in db.query(JobOffer).filter(JobOffer.status == "pending").all():
            offer.expires_at = utcnow() - timedelta(seconds=1)  # the countdown ran out
        db.commit()
        service.redispatch_searching(db)
        db.expire_all()
    assert _offers(client, no) == []  # a company that said no is not asked again
