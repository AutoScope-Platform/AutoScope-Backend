"""In-app voice calls: ringing, answering, declining, hanging up and Agora tokens."""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.core.agora_token.AccessToken2 import AccessToken, ServiceRtc
from app.core.config import get_settings
from app.core.permissions import Role
from app.core.security import create_token
from app.modules.calls.models import Call, CallStatus
from tests.factories import auth_headers, make_user

API = "/api/v1"
APP_ID = "970CA35de60c44645bbae8a215061b33"
CERT = "5CFd2fd1755d40ecb72977518be15d3b"


@pytest.fixture
def agora(monkeypatch):
    monkeypatch.setenv("AGORA_APP_ID", APP_ID)
    monkeypatch.setenv("AGORA_APP_CERTIFICATE", CERT)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def pair(db):
    return make_user(db, Role.VEHICLE_OWNER, name="Buyer Bola"), make_user(
        db, Role.DEALER, business_name="Car Mart"
    )


def _call(client, caller, callee, **extra):
    return client.post(
        f"{API}/calls", json={"callee_id": str(callee.id), **extra}, headers=auth_headers(caller)
    )


def test_calling_is_off_without_agora_keys(client, pair):
    buyer, seller = pair
    r = _call(client, buyer, seller)
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "calls_unavailable"


def test_call_answer_and_hang_up(client, db, pair, agora):
    buyer, seller = pair
    started = _call(client, buyer, seller)
    assert started.status_code == 201, started.text
    body = started.json()
    assert body["status"] == "ringing" and body["callee"]["name"] == "Car Mart"
    join = body["join"]
    assert join["app_id"] == APP_ID and join["uid"] == 1 and join["channel"].startswith("call-")

    # The token is a real Agora AccessToken2 for this channel and uid.
    token = AccessToken()
    assert token.from_string(join["token"])
    [rtc] = token.get_services(ServiceRtc.kServiceType)
    assert rtc._ServiceRtc__channel_name == join["channel"].encode()
    assert rtc._ServiceRtc__uid == b"1"

    call_id = body["id"]
    # Only the callee can answer; outsiders cannot see the call at all.
    assert (
        client.post(f"{API}/calls/{call_id}/answer", headers=auth_headers(buyer)).status_code == 422
    )
    stranger = make_user(db, Role.VEHICLE_OWNER)
    assert client.get(f"{API}/calls/{call_id}", headers=auth_headers(stranger)).status_code == 404

    answered = client.post(f"{API}/calls/{call_id}/answer", headers=auth_headers(seller))
    assert answered.status_code == 200
    assert answered.json()["status"] == "answered" and answered.json()["join"]["uid"] == 2
    # Looking a call up does not hand out tokens.
    assert client.get(f"{API}/calls/{call_id}", headers=auth_headers(buyer)).json()["join"] is None

    ended = client.post(f"{API}/calls/{call_id}/end", headers=auth_headers(buyer))
    assert ended.json()["status"] == "ended" and ended.json()["ended_at"]
    again = client.post(f"{API}/calls/{call_id}/end", headers=auth_headers(seller))
    assert again.json()["status"] == "ended"  # hanging up twice is fine


def test_decline_and_caller_hang_up_before_answer(client, pair, agora):
    buyer, seller = pair
    first = _call(client, buyer, seller).json()["id"]
    declined = client.post(f"{API}/calls/{first}/decline", headers=auth_headers(seller))
    assert declined.json()["status"] == "declined"
    late = client.post(f"{API}/calls/{first}/answer", headers=auth_headers(seller))
    assert late.status_code == 422 and late.json()["error"]["code"] == "call_finished"

    second = _call(client, buyer, seller).json()["id"]
    hung_up = client.post(f"{API}/calls/{second}/end", headers=auth_headers(buyer))
    assert hung_up.json()["status"] == "missed"


def test_unanswered_call_becomes_missed(client, db, pair, agora):
    buyer, seller = pair
    call_id = _call(client, buyer, seller).json()["id"]
    call = db.get(Call, call_id)
    call.created_at = call.created_at - timedelta(minutes=5)
    db.commit()
    r = client.post(f"{API}/calls/{call_id}/answer", headers=auth_headers(seller))
    assert r.status_code == 422
    assert db.get(Call, call_id).status == CallStatus.MISSED


def test_cannot_call_yourself_or_nobody(client, db, pair, agora):
    buyer, _ = pair
    assert _call(client, buyer, buyer).status_code == 422
    ghost = make_user(db, Role.DEALER)
    ghost_id = ghost.id
    db.delete(ghost)
    db.commit()
    r = client.post(f"{API}/calls", json={"callee_id": str(ghost_id)}, headers=auth_headers(buyer))
    assert r.status_code == 404


def test_callee_gets_a_live_ring_and_a_push(client, db, pair, agora, monkeypatch):
    from app.integrations import registry

    sent = []

    class Push:
        def send(self, tokens, title, body, data):
            sent.append((title, body, data))

    monkeypatch.setattr(registry, "get_push", lambda: Push())
    buyer, seller = pair
    client.post(
        f"{API}/me/devices",
        json={"token": "fcm-token-0123456789", "platform": "android"},
        headers=auth_headers(seller),
    )
    with client.websocket_connect(f"{API}/ws/events?token={create_token(seller.id)}") as ws:
        assert ws.receive_json() == {"type": "ready"}
        call_id = _call(client, buyer, seller).json()["id"]
        ring = ws.receive_json()
    assert ring == {
        "type": "call", "call_id": call_id, "status": "ringing", "caller_name": "Buyer Bola"
    }  # fmt: skip
    ring = {"type": "call", "call_id": call_id, "status": "ringing", "caller_name": "Buyer Bola"}
    assert sent == [("Incoming call", "Open AutoScope to answer.", ring)]

    # When the caller hangs up, the callee's phone is told to stop ringing.
    client.post(f"{API}/calls/{call_id}/end", headers=auth_headers(buyer))
    assert sent[-1][2] == {"type": "call", "call_id": call_id, "status": "missed"}


def test_fcm_call_pushes_are_data_only_on_android():
    from app.integrations.fcm import _message

    plain = _message("t", "AutoScope", "You have a new update.", {"notification_id": "n"})
    assert plain["notification"]["title"] == "AutoScope" and "android" not in plain

    ring = _message(
        "t",
        "Incoming call",
        "Open AutoScope to answer.",
        {"type": "call", "status": "ringing", "call_id": "c"},
    )
    assert "notification" not in ring
    assert ring["android"] == {"priority": "HIGH", "ttl": "45s"}
    assert ring["apns"]["payload"]["aps"]["alert"]["title"] == "Incoming call"

    stop = _message("t", "Call ended", "", {"type": "call", "status": "missed", "call_id": "c"})
    assert "notification" not in stop and stop["apns"]["payload"]["aps"] == {"content-available": 1}
