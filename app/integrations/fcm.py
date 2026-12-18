"""Firebase Cloud Messaging (push) driver using the HTTP v1 API.

Needs `FCM_SERVICE_ACCOUNT_JSON`: the full contents of a Firebase service-account key
file (Firebase console -> Project settings -> Service accounts -> Generate new key).
Device tokens come from the iOS/Android apps and are registered through
`POST /me/devices` (notifications module).
"""

from __future__ import annotations

import json

import httpx

from app.core.config import Settings
from app.integrations.base import IntegrationError

SCOPE = "https://www.googleapis.com/auth/firebase.messaging"


class FcmPush:
    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        if not settings.fcm_service_account_json:
            raise IntegrationError("FCM_SERVICE_ACCOUNT_JSON is not set (see docs/INTEGRATIONS.md)")
        from google.oauth2 import service_account  # noqa: PLC0415

        info = json.loads(settings.fcm_service_account_json)
        self._project = info["project_id"]
        self._credentials = service_account.Credentials.from_service_account_info(
            info, scopes=[SCOPE]
        )
        self._client = client or httpx.Client(timeout=15)

    def _access_token(self) -> str:
        from google.auth.transport.requests import Request  # noqa: PLC0415

        if not self._credentials.valid:
            self._credentials.refresh(Request())
        return self._credentials.token

    def send(
        self, tokens: list[str], title: str, body: str, data: dict[str, str] | None = None
    ) -> int:
        url = f"https://fcm.googleapis.com/v1/projects/{self._project}/messages:send"
        headers = {"Authorization": f"Bearer {self._access_token()}"}
        accepted = 0
        for token in tokens:
            message = {"message": _message(token, title, body, data or {})}
            try:
                response = self._client.post(url, headers=headers, json=message)
            except httpx.HTTPError as exc:
                raise IntegrationError(f"FCM request failed: {exc}") from exc
            # A dead token (404/400) must not stop delivery to the user's other devices.
            if response.status_code == 200:
                accepted += 1
        return accepted


def _message(token: str, title: str, body: str, data: dict[str, str]) -> dict:
    """The FCM v1 message. Calls are special: on Android they go data-only at high priority,
    so the app (even when closed) shows its own full-screen ringing screen with Answer and
    Decline, the way phone and WhatsApp calls do; iPhones get a normal alert. A call push
    with any status other than `ringing` only tells the phone to stop ringing."""
    if data.get("type") != "call":
        return {"token": token, "notification": {"title": title, "body": body}, "data": data}
    ringing = data.get("status") == "ringing"
    apns = (
        {
            "headers": {"apns-priority": "10", "apns-expiration": "0"},
            "payload": {"aps": {"alert": {"title": title, "body": body}, "sound": "default"}},
        }
        if ringing
        else {
            "headers": {"apns-priority": "5", "apns-push-type": "background"},
            "payload": {"aps": {"content-available": 1}},
        }
    )
    return {
        "token": token,
        "data": data,
        # A ring is only useful while the call rings (the server gives up after 45s).
        "android": {"priority": "HIGH", "ttl": "45s"},
        "apns": apns,
    }
