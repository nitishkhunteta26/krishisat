"""Trigger a push notification to one or more farmers.

The Fields APIs already collect each farmer's `fcm_token`/`device_id`; this is
the endpoint that actually fires a notification through Firebase (see
`services.push`). Content is authored once in English and machine-translated
per recipient's *saved* language — the same pipeline used for API prose (see
`services.translate`) — so a broadcast to a mixed-language batch of farmers
doesn't quietly leave the Hindi/Tamil/etc. farmers reading English.
"""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from .. import database as db
from ..services import i18n, push, translate
from ..services.auth import normalize_phone

router = APIRouter(prefix="/api", tags=["notifications"])


class NotifyRequest(BaseModel):
    # Any combination of these may be given; they're merged into one
    # de-duplicated recipient list.
    phone: Optional[str] = None
    phones: list[str] = Field(default_factory=list)
    field_id: Optional[int] = None

    title: str = Field(..., min_length=1, max_length=200)
    body: str = Field(..., min_length=1, max_length=1000)
    # "normal" = tray banner. "voice" = silent data message; the app speaks it
    # aloud via on-device TTS instead of showing a banner.
    type: Literal["normal", "voice"] = "normal"
    # Extra key/values delivered in the FCM data payload (e.g. a deep link).
    data: dict[str, str] = Field(default_factory=dict)
    # Machine-translate title/body into each recipient's saved language.
    # Turn off if you're already sending pre-translated, per-language content.
    translate: bool = True


class NotifyResult(BaseModel):
    phone: str
    sent: bool
    reason: str = ""


def _resolve_targets(body: NotifyRequest) -> list[dict]:
    raw_phones = list(body.phones)
    if body.phone:
        raw_phones.append(body.phone)
    if body.field_id is not None:
        field = db.get_field(body.field_id)
        if not field:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
        if field.get("phone"):
            raw_phones.append(field["phone"])

    seen: set[str] = set()
    targets: list[dict] = []
    for r in raw_phones:
        norm = normalize_phone(r)
        if not norm or norm in seen:
            continue
        seen.add(norm)
        user = db.get_user_by_phone(norm)
        if not user:
            continue  # unknown number — nothing registered to notify
        targets.append({
            "phone": norm,
            "fcm_token": user.get("fcm_token") or "",
            "language": i18n.normalize(user.get("language") or i18n.DEFAULT_LANG),
        })
    return targets


@router.post("/notifications/send")
async def send_notification(body: NotifyRequest) -> dict:
    if not push.enabled():
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Push notifications are not configured (FIREBASE_SERVICE_ACCOUNT)")

    targets = _resolve_targets(body)
    if not targets:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "No recipient resolved — check phone/phones/field_id and that "
            "each number belongs to a known farmer")

    # Group by language so each language is translated once, however many
    # farmers share it, not once per farmer.
    by_lang: dict[str, list[dict]] = {}
    for t in targets:
        by_lang.setdefault(t["language"], []).append(t)

    results: list[NotifyResult] = []
    for lang, group in by_lang.items():
        title, message = body.title, body.body
        if body.translate and lang != i18n.DEFAULT_LANG:
            try:
                mapping = await translate.translate_many([body.title, body.body], lang)
            except Exception:  # noqa: BLE001 — a translation hiccup must not drop the send
                mapping = {}
            title = mapping.get(body.title, body.title)
            message = mapping.get(body.body, body.body)
        for t in group:
            if not t["fcm_token"]:
                results.append(NotifyResult(
                    phone=t["phone"], sent=False, reason="no push token on file"))
                continue
            ok = await push.send(
                fcm_token=t["fcm_token"], title=title, body=message,
                notif_type=body.type, data=body.data, lang=lang,
            )
            results.append(NotifyResult(
                phone=t["phone"], sent=ok, reason="" if ok else "FCM send failed"))

    return {
        "requested": len(targets),
        "sent": sum(1 for r in results if r.sent),
        "results": [r.model_dump() for r in results],
    }
