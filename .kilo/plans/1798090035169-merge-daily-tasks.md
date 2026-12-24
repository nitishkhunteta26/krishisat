# Plan: merge web task sections into one "Daily tasks"

## Goal
Consolidate the web portal's two task sections under the Advisory tab — "Tasks for you" (weekly list) and "Today's tasks" (daily checklist) — into a single "Daily tasks" section.

## Decisions
- Keep both backend endpoints: `GET /api/fields/{id}/tasks` (mobile app relies on it per MOBILE_API.md §4) and `GET /api/fields/{id}/daily-tasks`. Do NOT delete or change backend routes.
- The merged web section is backed by `/api/fields/{id}/daily-tasks` (per-day completion; an item done today reappears tomorrow if the condition persists). Rename the heading to "📅 Daily tasks".
- Remove the weekly "Tasks for you" section and its JS (`loadTasks`/`renderTasks`/`refreshTaskBadge`). Remove `loadTasks(id)` from `loadDetails()`; keep `loadDailyTasks(id)`.
- Keep DOM IDs `daily-tasks-*` and shared `tasks-panel`/`tasks-badge`/`tasks-summary`/`tasks-list` classes to minimize CSS/JS churn.
- Minor: update the push title in `app/routers/daily.py:96` from "Today's tasks for" to "Daily tasks for".

## Affected files
- `static/index.html` — remove the `tasks-panel` ("Tasks for you") section; retitle `daily-tasks-panel` heading; refresh comments.
- `static/app.js` — delete `loadTasks`/`renderTasks`/`refreshTaskBadge` (~lines 385–460); keep the `loadDailyTasks`/`renderDailyTasks`/`refreshDailyTaskBadge` block; update `loadDetails()` to call only `loadDailyTasks` (line 570–571); `state.tasks` assignment becomes unused and is removed with `loadTasks`.
- `app/routers/daily.py:96` — optional title wording change.

## Risks / trade-offs
- Web loses the weekly 72h-completion suppression semantics of `/tasks`; merged section uses per-day semantics (pending items reappear the next calendar day). Mobile app is unaffected (still uses `/tasks`).
- Two completion APIs exist (`/tasks/{id}/complete` vs `/daily-tasks/{id}/complete?date=`); the merged section uses the daily-tasks completion path only.

## Validation
- Open a field detail in the web portal → Advisory tab: exactly one "Daily tasks" section renders; no "Tasks for you" section.
- Toggling a checkbox persists to `POST/DELETE /api/fields/{id}/daily-tasks/{task_id}/complete?date=` and the badge ("N to do" / "all done") updates.
- Confirm `GET /api/fields/{id}/tasks` still returns 200 (mobile backward compat) — e.g. a quick curl against a known field id.
- Run any frontend lint/build and backend typecheck/lint commands present in the repo if available.

## Open questions
- None blocking. The semantics trade-off above is accepted per the user's "make them one as daily tasks" request.
