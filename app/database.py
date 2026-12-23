"""Tiny SQLite persistence layer for farm fields (no ORM needed)."""

import json
import sqlite3
from pathlib import Path
from typing import Any, Optional

from .config import get_settings

_SCHEMA = """
CREATE TABLE IF NOT EXISTS fields (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    crop        TEXT    NOT NULL DEFAULT 'unknown',
    season      TEXT    NOT NULL DEFAULT 'kharif',
    geometry    TEXT    NOT NULL,          -- GeoJSON Polygon (stringified)
    area_ha     REAL    NOT NULL DEFAULT 0,
    owner       TEXT    NOT NULL DEFAULT '',
    notes       TEXT    NOT NULL DEFAULT '',
    seed_variety TEXT   NOT NULL DEFAULT '',  -- e.g. 'PBW 343', 'Pusa Basmati 1121'
    sowing_date TEXT    NOT NULL DEFAULT '',  -- 'YYYY-MM-DD' ('' = unknown)
    user_id     INTEGER,                     -- owner (NULL = public/demo field)
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    phone       TEXT    NOT NULL UNIQUE,
    name        TEXT    NOT NULL DEFAULT '',
    -- Push target for this farmer, shared by all their fields. One write per
    -- token rotation instead of one per field.
    device_id   TEXT    NOT NULL DEFAULT '',  -- app install id
    fcm_token   TEXT    NOT NULL DEFAULT '',  -- push token; WRITE-ONLY, never echoed
    language    TEXT    NOT NULL DEFAULT 'en',  -- UI/API language for this farmer
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS scout_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    field_id    INTEGER NOT NULL,
    lat         REAL    NOT NULL,
    lon         REAL    NOT NULL,
    category    TEXT    NOT NULL DEFAULT 'other',
    severity    TEXT    NOT NULL DEFAULT 'medium',
    note        TEXT    NOT NULL DEFAULT '',
    photo       TEXT    NOT NULL DEFAULT '',   -- stored filename or ''
    source      TEXT    NOT NULL DEFAULT '',   -- e.g. 'zone-3' / 'gps' / 'manual'
    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (field_id) REFERENCES fields (id)
);

-- A farmer marking a generated task as done. task_id is the task's stable slug.
CREATE TABLE IF NOT EXISTS task_completions (
    field_id     INTEGER NOT NULL,
    task_id      TEXT    NOT NULL,
    completed_at TEXT    NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (field_id, task_id)
);

-- Per-day completion of a daily checklist item. PK (field_id, task_id, task_date)
-- so the same item can be done once per calendar day and reappears the next day
-- if the condition still holds.
CREATE TABLE IF NOT EXISTS daily_task_completions (
    field_id    INTEGER NOT NULL,
    task_id     TEXT    NOT NULL,
    task_date   TEXT    NOT NULL,   -- 'YYYY-MM-DD'
    completed_at TEXT   NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (field_id, task_id, task_date)
);
"""


def _db_path() -> Path:
    path = Path(get_settings().database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(_db_path())
    conn.row_factory = sqlite3.Row
    return conn


# Columns added after the first release — applied to pre-existing databases on
# startup (name -> column definition).
_FIELD_MIGRATIONS = {
    "user_id": "INTEGER",
    "seed_variety": "TEXT NOT NULL DEFAULT ''",
    "sowing_date": "TEXT NOT NULL DEFAULT ''",
}
_USER_MIGRATIONS = {
    "device_id": "TEXT NOT NULL DEFAULT ''",
    "fcm_token": "TEXT NOT NULL DEFAULT ''",
    "language": "TEXT NOT NULL DEFAULT 'en'",
}
# device_id/fcm_token briefly lived on `fields`; they belong to the farmer.
_MOVED_TO_USERS = ("device_id", "fcm_token")


def _add_columns(conn: sqlite3.Connection, table: str, ddl: dict[str, str]) -> None:
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    for col, spec in ddl.items():
        if col not in cols:
            try:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {spec}")
            except sqlite3.OperationalError:
                pass  # another worker added it first (concurrent startup)


def _move_device_cols_to_users(conn: sqlite3.Connection) -> None:
    """One-time: lift any per-field device_id/fcm_token onto the owning user,
    then drop the columns. No-op once the columns are gone."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(fields)").fetchall()}
    legacy = [c for c in _MOVED_TO_USERS if c in cols]
    if not legacy:
        return
    try:
        # Carry over the most recently set non-empty value per owner.
        conn.execute("""
            UPDATE users SET
              device_id = COALESCE((SELECT f.device_id FROM fields f
                  WHERE f.user_id = users.id AND f.device_id <> ''
                  ORDER BY f.id DESC LIMIT 1), device_id),
              fcm_token = COALESCE((SELECT f.fcm_token FROM fields f
                  WHERE f.user_id = users.id AND f.fcm_token <> ''
                  ORDER BY f.id DESC LIMIT 1), fcm_token)
        """)
    except sqlite3.OperationalError:
        pass
    for col in legacy:
        try:
            conn.execute(f"ALTER TABLE fields DROP COLUMN {col}")
        except sqlite3.OperationalError:
            pass  # SQLite < 3.35 (no DROP COLUMN) — the column just goes unused


def init_db() -> None:
    with connect() as conn:
        conn.executescript(_SCHEMA)
        # Migrations: bring pre-existing databases up to the current schema.
        _add_columns(conn, "fields", _FIELD_MIGRATIONS)
        _add_columns(conn, "users", _USER_MIGRATIONS)
        _move_device_cols_to_users(conn)
        conn.commit()


# --- users & OTPs -----------------------------------------------------------

def get_or_create_user(phone: str, name: str = "") -> dict[str, Any]:
    with connect() as conn:
        row = conn.execute("SELECT * FROM users WHERE phone = ?", (phone,)).fetchone()
        if row:
            return dict(row)
        cur = conn.execute(
            "INSERT INTO users (phone, name) VALUES (?, ?)", (phone, name))
        conn.commit()
        uid = cur.lastrowid
        return dict(conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone())


def get_user(user_id: int) -> Optional[dict[str, Any]]:
    with connect() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return dict(row) if row else None


def get_user_by_phone(phone: str) -> Optional[dict[str, Any]]:
    with connect() as conn:
        row = conn.execute("SELECT * FROM users WHERE phone = ?", (phone,)).fetchone()
    return dict(row) if row else None


# Every field read joins the owner's phone + device (NULL for public/demo
# fields). fcm_token is deliberately NOT selected — see _row_to_field.
_FIELD_SELECT = (
    "SELECT f.*, u.phone AS phone, COALESCE(u.device_id, '') AS device_id "
    "FROM fields f LEFT JOIN users u ON f.user_id = u.id"
)


def _row_to_field(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    data["geometry"] = json.loads(data["geometry"])
    # An FCM token lets its holder push notifications to that phone, so it never
    # leaves this layer with the field. Read it explicitly via push_target().
    data.pop("fcm_token", None)
    return data


def push_target(field_id: int) -> Optional[dict[str, str]]:
    """The device/token to notify about this field — resolved via its owner.
    Kept out of the normal field payload on purpose."""
    with connect() as conn:
        row = conn.execute(
            "SELECT u.device_id, u.fcm_token FROM fields f "
            "JOIN users u ON f.user_id = u.id WHERE f.id = ?", (field_id,)
        ).fetchone()
    if not row or not row["fcm_token"]:
        return None
    return {"device_id": row["device_id"], "fcm_token": row["fcm_token"]}


def get_field_language(field_id: int) -> Optional[str]:
    """The language of the farmer who owns this field, if any. Lets field-scoped
    endpoints (/api/fields/{id}/...) answer in the owner's language even though
    the URL carries no phone number."""
    with connect() as conn:
        row = conn.execute(
            "SELECT u.language FROM fields f JOIN users u ON f.user_id = u.id "
            "WHERE f.id = ?", (field_id,)).fetchone()
    return row["language"] if row else None


def set_user_language(user_id: int, language: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE users SET language = ? WHERE id = ?", (language, user_id))
        conn.commit()


def get_user_language(phone: str) -> Optional[str]:
    """The farmer's saved language, or None if we've never seen this number."""
    with connect() as conn:
        row = conn.execute(
            "SELECT language FROM users WHERE phone = ?", (phone,)).fetchone()
    return row["language"] if row else None


def set_user_device(user_id: int, device_id: Optional[str] = None,
                    fcm_token: Optional[str] = None) -> None:
    """Register/refresh a farmer's push target. Applies to all their fields."""
    sets = {k: v for k, v in (("device_id", device_id), ("fcm_token", fcm_token))
            if v is not None}
    if not sets:
        return
    clause = ", ".join(f"{k} = :{k}" for k in sets)
    with connect() as conn:
        conn.execute(f"UPDATE users SET {clause} WHERE id = :id",
                     {**sets, "id": user_id})
        conn.commit()


def list_fields(user_id: Optional[int] = None) -> list[dict[str, Any]]:
    """Scope by owner: a user_id returns that farmer's fields; None returns the
    public/demo fields (user_id IS NULL)."""
    with connect() as conn:
        if user_id is None:
            rows = conn.execute(
                f"{_FIELD_SELECT} WHERE f.user_id IS NULL ORDER BY f.id").fetchall()
        else:
            rows = conn.execute(
                f"{_FIELD_SELECT} WHERE f.user_id = ? ORDER BY f.id", (user_id,)).fetchall()
    return [_row_to_field(r) for r in rows]


def get_field(field_id: int) -> Optional[dict[str, Any]]:
    with connect() as conn:
        row = conn.execute(f"{_FIELD_SELECT} WHERE f.id = ?", (field_id,)).fetchone()
    return _row_to_field(row) if row else None


def create_field(field: dict[str, Any]) -> dict[str, Any]:
    with connect() as conn:
        cur = conn.execute(
            """INSERT INTO fields (name, crop, season, geometry, area_ha, owner, notes,
                                   seed_variety, sowing_date, user_id)
               VALUES (:name, :crop, :season, :geometry, :area_ha, :owner, :notes,
                       :seed_variety, :sowing_date, :user_id)""",
            {"user_id": None, "seed_variety": "", "sowing_date": "",
             **field, "geometry": json.dumps(field["geometry"])},
        )
        conn.commit()
        field_id = cur.lastrowid
    return get_field(field_id)  # type: ignore[return-value]


def update_field(field_id: int, changes: dict[str, Any]) -> Optional[dict[str, Any]]:
    # device_id/fcm_token live on the user — see set_user_device().
    allowed = {"name", "crop", "season", "owner", "notes",
               "seed_variety", "sowing_date"}
    fields = {k: v for k, v in changes.items() if k in allowed and v is not None}
    if not fields:
        return get_field(field_id)
    sets = ", ".join(f"{k} = :{k}" for k in fields)
    with connect() as conn:
        conn.execute(f"UPDATE fields SET {sets} WHERE id = :id",
                     {**fields, "id": field_id})
        conn.commit()
    return get_field(field_id)


def delete_field(field_id: int) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM fields WHERE id = ?", (field_id,))
        conn.commit()
    return cur.rowcount > 0


def count_fields() -> int:
    with connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM fields").fetchone()[0]


# --- scout logs -------------------------------------------------------------

def list_scout(field_id: int) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM scout_logs WHERE field_id = ? ORDER BY id DESC",
            (field_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_scout(obs_id: int) -> Optional[dict[str, Any]]:
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM scout_logs WHERE id = ?", (obs_id,)
        ).fetchone()
    return dict(row) if row else None


def create_scout(obs: dict[str, Any]) -> dict[str, Any]:
    with connect() as conn:
        cur = conn.execute(
            """INSERT INTO scout_logs (field_id, lat, lon, category, severity, note, source)
               VALUES (:field_id, :lat, :lon, :category, :severity, :note, :source)""",
            obs,
        )
        conn.commit()
        obs_id = cur.lastrowid
    return get_scout(obs_id)  # type: ignore[return-value]


def set_scout_photo(obs_id: int, filename: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE scout_logs SET photo = ? WHERE id = ?", (filename, obs_id))
        conn.commit()


def delete_scout(obs_id: int) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM scout_logs WHERE id = ?", (obs_id,))
        conn.commit()
    return cur.rowcount > 0


# --- task completions -------------------------------------------------------

def complete_task(field_id: int, task_id: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO task_completions (field_id, task_id, completed_at) "
            "VALUES (?, ?, datetime('now')) "
            "ON CONFLICT(field_id, task_id) DO UPDATE SET completed_at=datetime('now')",
            (field_id, task_id))
        conn.commit()


def uncomplete_task(field_id: int, task_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute(
            "DELETE FROM task_completions WHERE field_id = ? AND task_id = ?",
            (field_id, task_id))
        conn.commit()
    return cur.rowcount > 0


def recent_completed_task_ids(field_id: int, since: str) -> set[str]:
    """task_ids the farmer marked done at/after `since` (a 'YYYY-MM-DD HH:MM:SS'
    UTC string) — used to suppress just-completed tasks from regeneration."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT task_id FROM task_completions "
            "WHERE field_id = ? AND completed_at >= ?", (field_id, since)).fetchall()
    return {r[0] for r in rows}


# --- per-day daily-task completions ------------------------------------------

def complete_daily_task(field_id: int, task_id: str, task_date: str) -> None:
    """Mark a daily checklist item done for one calendar day (idempotent)."""
    with connect() as conn:
        conn.execute(
            "INSERT INTO daily_task_completions (field_id, task_id, task_date, completed_at) "
            "VALUES (?, ?, ?, datetime('now')) "
            "ON CONFLICT(field_id, task_id, task_date) DO UPDATE SET completed_at=datetime('now')",
            (field_id, task_id, task_date))
        conn.commit()


def uncomplete_daily_task(field_id: int, task_id: str, task_date: str) -> bool:
    """Un-mark a daily checklist item done. True if a row was removed."""
    with connect() as conn:
        cur = conn.execute(
            "DELETE FROM daily_task_completions WHERE field_id = ? AND task_id = ? AND task_date = ?",
            (field_id, task_id, task_date))
        conn.commit()
    return cur.rowcount > 0


def completed_daily_task_ids(field_id: int, task_date: str) -> set[str]:
    """task_ids the farmer marked done on `task_date` ('YYYY-MM-DD')."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT task_id FROM daily_task_completions "
            "WHERE field_id = ? AND task_date = ?", (field_id, task_date)).fetchall()
    return {r[0] for r in rows}
