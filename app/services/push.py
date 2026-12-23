"""Firebase Cloud Messaging (FCM) — push notifications to a farmer's phone.

`fcm_token`/`device_id` are already synced per-farmer via the Fields APIs (see
`database.set_user_device`); this module is what actually sends. It talks to
FCM's HTTP v1 API, which is authenticated with a service-account OAuth2
**access token**, not the legacy per-project "server key" — so the flow is:
sign a short-lived JWT with the service account's private key, exchange it
with Google for an access token (cached — it's valid an hour), then POST the
message with that token as a Bearer.

Two notification types, both sent as a single FCM message:

* **normal** — carries an FCM `notification` payload, so the OS shows a tray
  banner even if the app is backgrounded or killed.
* **voice** — data-only (no `notification` block), sent high-priority/
  background-wake so the app is invoked without a banner and reads the
  message aloud via on-device text-to-speech in the farmer's language. Built
  for the same low-literacy audience as the rest of this app's localisation
  work — a banner in a script the farmer can't read is nearly as useless as
  English.

Fails open like every other external integration in this app: a missing
service account, an expired/unreachable token endpoint, or an FCM error never
raises past `send()` — it returns `False` and the caller decides whether that
farmer's alert is worth retrying.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Optional

import httpx
import jwt

from ..config import get_settings
from . import cache

_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
_FCM_URL = "https://fcm.googleapis.com/v1/projects/{project}/messages:send"


def _service_account() -> Optional[dict[str, Any]]:
    raw = get_settings().firebase_service_account.strip()
    if not raw:
        return None
    try:
        text = raw if raw.startswith("{") else Path(raw).read_text(encoding="utf-8")
        sa = json.loads(text)
        if not sa.get("client_email") or not sa.get("private_key") or not sa.get("token_uri"):
            raise ValueError("missing client_email/private_key/token_uri")
        return sa
    except Exception as exc:  # noqa: BLE001 — a bad key must never break a request
        print(f"[push] bad FIREBASE_SERVICE_ACCOUNT ({exc})")
        return None


def enabled() -> bool:
    return _service_account() is not None


async def _access_token(sa: dict[str, Any]) -> Optional[str]:
    """OAuth2 access token for the service account, cached ~50 min (tokens last
    an hour) so a batch of notifications shares one instead of round-tripping
    to Google per farmer."""
    cache_key = {"client": sa["client_email"]}
    hit = cache.load_json("fcm-token", cache_key, 3000)
    if hit:
        return hit["token"]
    now = int(time.time())
    assertion = jwt.encode(
        {
            "iss": sa["client_email"],
            "scope": _SCOPE,
            "aud": sa["token_uri"],
            "iat": now,
            "exp": now + 3600,
        },
        sa["private_key"],
        algorithm="RS256",
    )
    try:
        async with httpx.AsyncClient(timeout=get_settings().fcm_timeout) as client:
            r = await client.post(sa["token_uri"], data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": assertion,
            })
            r.raise_for_status()
            token = r.json()["access_token"]
    except Exception as exc:  # noqa: BLE001
        print(f"[push] token mint failed: {exc}")
        return None
    cache.save_json("fcm-token", cache_key, {"token": token})
    return token


async def send(
    *,
    fcm_token: str,
    title: str = "",
    body: str = "",
    notif_type: str = "normal",
    data: Optional[dict[str, str]] = None,
    lang: str = "en",
) -> bool:
    """Send one push. `notif_type` is "normal" (tray banner) or "voice"
    (silent data message; the app speaks it via TTS). Returns whether FCM
    accepted the message — never raises."""
    if notif_type not in ("normal", "voice"):
        notif_type = "normal"
    sa = _service_account()
    if not sa or not fcm_token:
        return False
    project = sa.get("project_id")
    if not project:
        return False
    token = await _access_token(sa)
    if not token:
        return False

    payload_data = {str(k): str(v) for k, v in (data or {}).items()}
    payload_data.setdefault("type", notif_type)
    payload_data.setdefault("lang", lang)
    payload_data.setdefault("title", title)
    payload_data.setdefault("body", body)

    message: dict[str, Any] = {"token": fcm_token, "data": payload_data}
    if notif_type == "voice":
        # Data-only + high priority wakes the app without a banner so it can
        # speak the message instead of (or before) showing it.
        message["android"] = {"priority": "high"}
        message["apns"] = {
            "headers": {"apns-priority": "5", "apns-push-type": "background"},
            "payload": {"aps": {"content-available": 1}},
        }
    else:
        message["notification"] = {"title": title, "body": body}
        message["android"] = {"priority": "high"}
        message["apns"] = {"headers": {"apns-priority": "10"}}

    try:
        async with httpx.AsyncClient(timeout=get_settings().fcm_timeout) as client:
            r = await client.post(
                _FCM_URL.format(project=project),
                headers={"Authorization": f"Bearer {token}"},
                json={"message": message},
            )
        if r.status_code == 200:
            return True
        print(f"[push] FCM send failed {r.status_code}: {r.text[:300]}")
        return False
    except Exception as exc:  # noqa: BLE001
        print(f"[push] FCM send error: {exc}")
        return False
