# Plan: merge task sections + fix daily-task completion persistence

## Goal
1. Merge the web portal's two task sections ("Tasks for you" weekly + "Today's tasks" daily) into one "Today's tasks" section under the Advisory tab.
2. Fix completion persistence: marking a daily task complete must survive page reload.

## Decisions
- Keep both backend endpoints: `GET /api/fields/{id}/tasks` (mobile app relies on it per MOBILE_API.md §4) and `GET /api/fields/{id}/daily-tasks`. Do NOT delete or change backend routes.
- Merged web section backed by `/api/fields/{id}/daily-tasks` (per-day completion; item done today reappears tomorrow if condition persists). Heading: "📅 Today's tasks".
- Remove weekly "Tasks for you" section and its JS (`loadTasks`/`renderTasks`/`refreshTaskBadge`). Remove `loadTasks(id)` from `loadDetails()`; keep `loadDailyTasks(id)`.
- Keep DOM IDs `daily-tasks-*` and shared `tasks-panel`/`tasks-badge`/`tasks-summary`/`tasks-list` classes.
- Push title in `app/routers/daily.py:96` → "Today's tasks for …" (matches heading).
- **Persistence fix:** apply the DB completion overlay (`completed_daily_task_ids`) on the cache-HIT path too, not just cache-MISS. Currently `build_field_daily_tasks` returns `DailyTasksReport(**hit)` on cache hit without re-checking which tasks the farmer completed today, so completions made after cache population appear stale on reload.

## Database setup — ALREADY EXISTS (no migration needed)
- Table `daily_task_completions` — `app/database.py:63-69`, PK `(field_id, task_id, task_date)`, `completed_at` default `datetime('now')`.
- `init_db()` executes `_SCHEMA` which includes this table — `app/database.py:138-140`.
- Functions:
  - `complete_daily_task(field_id, task_id, task_date)` — `app/database.py:381-389` (INSERT … ON CONFLICT DO UPDATE, idempotent)
  - `uncomplete_daily_task(field_id, task_id, task_date)` — `app/database.py:392-399` (DELETE, returns bool)
  - `completed_daily_task_ids(field_id, task_date)` — `app/database.py:402-408` (SELECT task_ids done on that date)
- These are already wired into the router (`app/routers/daily.py`) and service (`app/services/daily.py`).

## Root cause of "not persisting"
`app/services/daily.py:46-48` — cache-hit early-return:
```python
hit = cache.load_json("daily-tasks", cache_key, settings.daily_cache_ttl)
if hit is not None:
    return DailyTasksReport(**hit)   # no completion overlay
```
The `done` overlay (lines 72-77) only runs on cache MISS. Once cached, subsequent GETs return stale `done` states even though `daily_task_completions` has the new row. Fix: on cache hit, still query `completed_daily_task_ids` and overlay `done` before returning.

## Affected files
- `static/index.html` — remove "Tasks for you" section; retitle to "Today's tasks".
- `static/app.js` — delete `loadTasks`/`renderTasks`/`refreshTaskBadge`; keep `loadDailyTasks` block; `loadDetails()` calls only `loadDailyTasks`.
- `app/services/daily.py` — apply completion overlay on cache-hit path (and keep on cache-miss).
- `app/routers/daily.py:96` — push title wording.

## Validation
- Open field detail → Advisory tab: exactly one "Today's tasks" section; no "Tasks for you".
- Toggle a checkbox → badge updates; reload page → task stays done (completion persisted).
- `POST/DELETE /api/fields/{id}/daily-tasks/{task_id}/complete?date=` → 200; DB row present/absent in `daily_task_completions`.
- `GET /api/fields/{id}/tasks` still returns 200 (mobile backward compat).
- Unknown field → 404; invalid date → 400; field with no tasks → empty state "No action needed today. ✅".
