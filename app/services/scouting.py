"""Helpers for the field scouting log — photo storage + serialisation."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

_UPLOAD_DIR = Path("data/uploads")
_MAX_BYTES = 6 * 1024 * 1024  # 6 MB cap per photo
_EXT = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}

CATEGORIES = {"pest", "disease", "weed", "water", "nutrient", "damage", "healthy", "other"}
SEVERITIES = {"low", "medium", "high"}


def upload_dir() -> Path:
    _UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    return _UPLOAD_DIR


def save_photo(obs_id: int, content: bytes, content_type: Optional[str]) -> Optional[str]:
    """Persist an uploaded photo; returns the stored filename or None if invalid."""
    ext = _EXT.get((content_type or "").lower())
    if not ext or not content or len(content) > _MAX_BYTES:
        return None
    filename = f"{obs_id}{ext}"
    (upload_dir() / filename).write_bytes(content)
    return filename


def photo_path(filename: str) -> Optional[Path]:
    if not filename:
        return None
    path = upload_dir() / filename
    return path if path.exists() else None


def delete_photo(filename: str) -> None:
    path = photo_path(filename)
    if path:
        try:
            path.unlink()
        except OSError:
            pass


def serialize(obs: dict[str, Any]) -> dict[str, Any]:
    return {**obs, "has_photo": bool(obs.get("photo"))}
