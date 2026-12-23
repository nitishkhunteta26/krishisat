"""Seed a few sample fields in Indian agricultural belts on first launch."""

import json

from . import database as db
from .services.geo import polygon_area_ha


def _rect(lon: float, lat: float, w: float = 0.006, h: float = 0.004) -> dict:
    """Small axis-aligned rectangle polygon around a centre point."""
    return {
        "type": "Polygon",
        "coordinates": [[
            [lon - w, lat - h], [lon + w, lat - h],
            [lon + w, lat + h], [lon - w, lat + h],
            [lon - w, lat - h],
        ]],
    }


_SAMPLES = [
    # Ludhiana, Punjab — wheat (Rabi) / rice (Kharif) belt.
    dict(name="Ludhiana Wheat Plot", crop="wheat", season="rabi",
         owner="Gurpreet Singh", geometry=_rect(75.857, 30.901),
         notes="Rabi wheat, canal irrigated."),
    # Nashik, Maharashtra — grapes / onion.
    dict(name="Nashik Onion Field", crop="onion", season="rabi",
         owner="Anjali Patil", geometry=_rect(73.790, 20.011),
         notes="Drip irrigated onion."),
    # Guntur, Andhra Pradesh — chilli / cotton.
    dict(name="Guntur Cotton Field", crop="cotton", season="kharif",
         owner="R. Naidu", geometry=_rect(80.437, 16.306),
         notes="Rain-fed Kharif cotton."),
    # Thanjavur, Tamil Nadu — paddy in the Cauvery delta.
    dict(name="Thanjavur Paddy", crop="rice", season="kharif",
         owner="M. Kumar", geometry=_rect(79.139, 10.787),
         notes="Cauvery delta paddy."),
]


def seed_if_empty() -> None:
    """Insert the sample fields once. Safe under multiple worker processes:
    an EXCLUSIVE transaction serialises the check-then-insert, so concurrent
    gunicorn workers can't each seed a duplicate set."""
    conn = db.connect()
    conn.isolation_level = None  # take explicit control of the transaction
    try:
        conn.execute("BEGIN EXCLUSIVE")
        if conn.execute("SELECT COUNT(*) FROM fields").fetchone()[0] == 0:
            for s in _SAMPLES:
                geom = s["geometry"]
                conn.execute(
                    "INSERT INTO fields (name, crop, season, geometry, area_ha, owner, notes)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (s["name"], s["crop"], s["season"], json.dumps(geom),
                     polygon_area_ha(geom), s.get("owner", ""), s.get("notes", "")),
                )
            print(f"[seed] inserted {len(_SAMPLES)} sample fields")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
