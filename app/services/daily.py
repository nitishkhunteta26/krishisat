"""Per-field daily actionable task list, generated once per calendar day.

A fresh checklist per field (task_date = today), built from that field's
analyses + scouting observations via the existing tasks service, capped at
daily_task_max and cached with daily_cache_ttl so each field pays the analysis
cost once per day. The cache key rolls over at midnight via task_date, so the
list refreshes each calendar day per field.

Cross-field unified digests are explicitly out of scope — each field keeps its
own daily list.
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from .. import database as db
from ..config import get_settings
from ..schemas import DailyTasksReport, Task
from . import bundle as bundle_svc, cache, tasks
from .bundle import _TASK_INPUTS
from ..services.sentinel import SentinelService

_sentinel = SentinelService()


def _today() -> str:
    return date.today().isoformat()


def _valid_task_date(raw: Optional[str]) -> str:
    if raw:
        date.fromisoformat(raw)   # raises ValueError -> 400 in the router
        return raw
    return _today()


async def build_field_daily_tasks(field_id: int, task_date: Optional[str] = None) -> DailyTasksReport:
    """Build (or serve from cache) one field's daily actionable list."""
    task_date = _valid_task_date(task_date)
    settings = get_settings()

    field = db.get_field(field_id)
    if not field:
        raise ValueError(f"Field {field_id} not found")

    # --- cache hit: zero satellite/weather calls -----------------------------
    cache_key = {"field": field_id, "date": task_date}
    hit = cache.load_json("daily-tasks", cache_key, settings.daily_cache_ttl)
    if hit is not None:
        report = dict(hit)
    else:
        # Run the full per-field analysis bundle once today, pulling in every
        # section that tasks.generate needs as input. build_bundle emits only the
        # requested keys, so we ask for all task-input sections explicitly so the
        # grounded signals (weather, irrigation, pest_risk, …) are available to
        # tasks.generate — including optional AI polish — instead of re-using the
        # already-filtered weekly task list verbatim.
        sections_requested = ["tasks"] + sorted(_TASK_INPUTS)
        bundle = await bundle_svc.build_bundle(
            _sentinel, field, sections_requested, years=5)
        source = bundle.get("data_source", "demo")
        sections = {k: v for k, v in bundle.items()
                    if k in _TASK_INPUTS}

        report = await tasks.generate(field, sections, source)

    # Overlay today's per-day completions. A daily item done today stays done
    # today but reappears tomorrow if the condition persists (unlike the weekly
    # list's 72h suppression). Applied on both cache hit and cache miss so a
    # completion written to daily_task_completions is never shadowed by a stale
    # cached report.
    completed = db.completed_daily_task_ids(field_id, task_date)
    tasks_out: list[dict] = []
    for t in report.get("tasks", []):
        item = dict(t)
        item["done"] = bool(item.get("done")) or item["id"] in completed
        tasks_out.append(item)

    # Genuine daily checklist: today-due and urgent items first.
    def sort_key(t: dict):
        due_order = {"today": 0, "tomorrow": 1, "soon": 2, "this week": 3, "next few days": 4}
        prio_order = {"high": 0, "medium": 1, "low": 2}
        return (
            due_order.get(str(t.get("due", "")).lower(), 99),
            prio_order.get(t.get("priority", "medium"), 99),
        )
    tasks_out.sort(key=sort_key)
    tasks_out = tasks_out[: settings.daily_task_max]

    summary = report.get("summary") or _default_summary(tasks_out)
    out = DailyTasksReport(
        field_id=field_id,
        task_date=task_date,
        summary=summary,
        generated_by=report.get("generated_by", "rules"),
        model=report.get("model"),
        tasks=[Task(**t) for t in tasks_out],
    )

    cache.save_json("daily-tasks", cache_key, out.model_dump())
    return out


def _default_summary(active: list[dict]) -> str:
    pending = [t for t in active if not t.get("done")]
    highs = sum(1 for t in pending if t.get("priority") == "high")
    if not pending:
        return "All caught up for today. Keep monitoring. 👍"
    if highs:
        return f"{len(pending)} action(s) today, {highs} urgent — start with the red ones."
    return f"{len(pending)} action(s) recommended today."
