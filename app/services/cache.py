"""Disk-backed TTL cache for slow external API responses.

Why: opening one field fans out to ~8 Copernicus `timeseries` calls (report,
advisory, yield, pest-risk, crop-detect, irrigation, vigor, radar) plus raster
and radar fetches. Sentinel-2 only revisits every ~5 days and Sentinel-1 every
~6-12, so those answers are stable for hours — re-fetching them per request is
pure latency. Weather refreshes hourly; mandi prices daily.

Design: content-addressed files under `data/cache/` (the mounted volume), so the
cache is **shared across gunicorn workers** and survives restarts. Writes are
atomic (temp file + rename), so a torn write can never be read. A miss simply
returns None and the caller fetches live — the cache is never load-bearing.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

import numpy as np

from ..config import get_settings

_DIR = Path("data/cache")


def _dir() -> Path:
    _DIR.mkdir(parents=True, exist_ok=True)
    return _DIR


def _enabled() -> bool:
    return get_settings().cache_enabled


def _base(kind: str, payload: Any) -> Path:
    raw = json.dumps({"k": kind, "p": payload}, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(raw.encode()).hexdigest()[:32]
    return _dir() / f"{kind}-{digest}"


def _fresh(path: Path, ttl: int) -> bool:
    try:
        return (time.time() - path.stat().st_mtime) < ttl
    except OSError:
        return False


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)  # atomic
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# --- JSON-serialisable values ------------------------------------------------

def load_json(kind: str, payload: Any, ttl: int) -> Optional[Any]:
    if not _enabled():
        return None
    path = _base(kind, payload).with_suffix(".json")
    if not _fresh(path, ttl):
        return None
    try:
        return json.loads(path.read_bytes())
    except Exception:  # noqa: BLE001 — a bad cache file must never break a request
        return None


def save_json(kind: str, payload: Any, value: Any) -> None:
    if not _enabled():
        return
    try:
        _atomic_write(_base(kind, payload).with_suffix(".json"),
                      json.dumps(value).encode())
    except Exception as exc:  # noqa: BLE001
        print(f"[cache] write failed ({kind}): {exc}")


# --- raw bytes (e.g. PNG thumbnails) -----------------------------------------

def load_bytes(kind: str, payload: Any, ttl: int) -> Optional[bytes]:
    if not _enabled():
        return None
    path = _base(kind, payload).with_suffix(".bin")
    if not _fresh(path, ttl):
        return None
    try:
        return path.read_bytes()
    except Exception:  # noqa: BLE001
        return None


def save_bytes(kind: str, payload: Any, value: bytes) -> None:
    if not _enabled():
        return
    try:
        _atomic_write(_base(kind, payload).with_suffix(".bin"), value)
    except Exception as exc:  # noqa: BLE001
        print(f"[cache] write failed ({kind}): {exc}")


# --- numpy arrays (the zonal raster) -----------------------------------------

def load_arrays(kind: str, payload: Any, ttl: int) -> Optional[dict[str, np.ndarray]]:
    if not _enabled():
        return None
    path = _base(kind, payload).with_suffix(".npz")
    if not _fresh(path, ttl):
        return None
    try:
        with np.load(path) as z:
            return {k: z[k] for k in z.files}
    except Exception:  # noqa: BLE001
        return None


def save_arrays(kind: str, payload: Any, arrays: dict[str, np.ndarray]) -> None:
    if not _enabled():
        return
    try:
        path = _base(kind, payload).with_suffix(".npz")
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".npz")
        os.close(fd)
        np.savez_compressed(tmp, **arrays)
        os.replace(tmp + ".npz" if os.path.exists(tmp + ".npz") else tmp, path)
    except Exception as exc:  # noqa: BLE001
        print(f"[cache] write failed ({kind}): {exc}")


# --- housekeeping -------------------------------------------------------------

def purge_expired(max_age_days: int = 7) -> int:
    """Drop entries older than max_age (called at startup) so the cache dir
    can't grow without bound."""
    cutoff = time.time() - max_age_days * 86400
    removed = 0
    try:
        for f in _dir().iterdir():
            if f.is_file() and f.stat().st_mtime < cutoff:
                f.unlink(missing_ok=True)
                removed += 1
    except OSError:
        pass
    return removed
