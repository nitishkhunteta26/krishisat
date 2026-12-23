"""Per-field daily actionable tasks: on-demand pull + optional proactive push.

GET  /api/fields/{id}/daily-tasks        — today's per-field list (pull)
POST /api/fields/{id}/daily-tasks/send   — FCM push of today's list to the owner
POST /api/fields/{id}/daily-tasks/{task_id}/complete?date=   — mark done for a day
DELETE /api/fields/{id}/daily-tasks/{task_id}/complete?date= — un-mark

The send endpoint is API-key guarded by the global auth gate (app/main.py) when
API_KEYS are configured, so an external cron/systemd timer can call it. Push is
a best-effort add-on: without FIREBASE_SERVICE_ACCOUNT the endpoint still works
and reports "push not configured" per recipient.
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, status

from .. import database as db
from ..config import get_settings
from ..schemas import DailyTasksReport
from ..services import i18n, push, translate
from ..services.auth import normalize_phone
from ..services import daily as daily_svc

router = APIRouter(prefix="/api", tags=["daily-tasks"])


def _task_date(raw: Optional[str]) -> str:
    value = raw or date.today().isoformat()
    try:
        date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "date must be YYYY-MM-DD")
    return value


def _owner_target(field_id: int) -> Optional[dict]:
    """Resolve the field owner's phone, fcm token and saved language."""
    field = db.get_field(field_id)
    if not field or not field.get("phone"):
        return None
    norm = normalize_phone(field["phone"])
    if not norm:
        return None
    user = db.get_user_by_phone(norm)
    if not user:
        return None
    return {
        "phone": norm,
        "fcm_token": user.get("fcm_token") or "",
        "language": i18n.normalize(user.get("language") or i18n.DEFAULT_LANG),
    }


@router.get("/fields/{field_id}/daily-tasks", response_model=DailyTasksReport)
async def daily_tasks(
    field_id: int,
    date: Optional[str] = Query(
        None, description="Calendar date 'YYYY-MM-DD'. Defaults to today."),
) -> DailyTasksReport:
    """One field's fresh daily actionable list (pulled on demand).

    Generated once per calendar day and cached for daily_cache_ttl; items the
    farmer already ticked off today come back done=True and reappear tomorrow
    if the condition persists.
    """
    if not db.get_field(field_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    if not get_settings().daily_tasks_enabled:
        return DailyTasksReport(
            field_id=field_id, task_date=_task_date(date),
            summary="Daily tasks are disabled for this deployment.",
            generated_by="rules", model=None, tasks=[])
    return await daily_svc.build_field_daily_tasks(field_id, _task_date(date))


@router.post("/fields/{field_id}/daily-tasks/send")
async def send_daily_tasks(field_id: int) -> dict:
    """Push today's per-field daily list to the field owner (admin/cron path).

    Returns per-recipient results mirroring POST /api/notifications/send.
    Push is silently skipped (sent=false, reason given) when Firebase is not
    configured — the endpoint itself always works.
    """
    settings = get_settings()
    field = db.get_field(field_id)
    if not field:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")

    target = _owner_target(field_id)
    report = await daily_svc.build_field_daily_tasks(field_id)

    title = f"Today's tasks for {field.get('name') or 'your field'}"
    body = report.summary or ""
    lang = target["language"] if target else i18n.DEFAULT_LANG

    # Translate title + summary into the owner's saved language.
    mapping: dict[str, str] = {}
    if lang != i18n.DEFAULT_LANG and translate.enabled() and (title or body):
        try:
            mapping = await translate.translate_many([title, body], lang)
        except Exception:  # noqa: BLE001 — English is an acceptable answer
            print(f"[daily] translation failed for field {field_id}")
            mapping = {}
    title = mapping.get(title, title)
    body = mapping.get(body, body)

    data = {"type": "daily-tasks", "field_id": str(field_id), "screen": "tasks"}

    if not target:
        return {"requested": 0, "sent": 0, "results": [],
                "reason": "field has no owner phone number on file"}

    results = []
    token = target["fcm_token"]
    if not token:
        results.append({"phone": target["phone"], "sent": False,
                        "reason": "no push token on file"})
    elif not push.enabled():
        results.append({"phone": target["phone"], "sent": False,
                        "reason": "push not configured (FIREBASE_SERVICE_ACCOUNT)"})
    else:
        ok = await push.send(
            fcm_token=token, title=title, body=body,
            notif_type=settings.daily_push_type, data=data, lang=lang,
        )
        results.append({"phone": target["phone"], "sent": bool(ok),
                        "reason": "" if ok else "FCM send failed"})

    return {"requested": 1, "sent": sum(1 for r in results if r["sent"]),
            "results": results}


@router.post("/fields/{field_id}/daily-tasks/{task_id}/complete")
async def complete_daily_task(
    field_id: int,
    task_id: str,
    date: Optional[str] = Query(None, description="Defaults to today."),
) -> dict:
    """Mark a daily checklist item done for one calendar day."""
    if not db.get_field(field_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    task_date = _task_date(date)
    db.complete_daily_task(field_id, task_id, task_date)
    return {"field_id": field_id, "task_id": task_id, "task_date": task_date,
            "done": True}


@router.delete("/fields/{field_id}/daily-tasks/{task_id}/complete")
async def uncomplete_daily_task(
    field_id: int,
    task_id: str,
    date: Optional[str] = Query(None, description="Defaults to today."),
) -> dict:
    """Un-mark a daily checklist item done for one calendar day."""
    if not db.get_field(field_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    task_date = _task_date(date)
    ok = db.uncomplete_daily_task(field_id, task_id, task_date)
    return {"field_id": field_id, "task_id": task_id, "task_date": task_date,
            "done": ok}
