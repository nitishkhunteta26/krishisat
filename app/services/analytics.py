"""Turn an NDVI time series into an actionable crop-health report."""

import math
from typing import Optional

from ..schemas import IndexPoint


def _is_num(v: Optional[float]) -> bool:
    """True only for a real, finite NDVI value (rejects None and NaN)."""
    return v is not None and not math.isnan(v)

# NDVI thresholds tuned for optical vegetation monitoring.
#   < 0.15  bare soil / water / built-up
#   0.15-0.3 sparse or very early crop / senescence
#   0.3-0.5  moderate canopy
#   0.5-0.7  healthy, actively growing crop
#   > 0.7    dense, vigorous canopy (peak vegetative stage)
_STATUS_BANDS = [
    (0.70, "excellent"),
    (0.50, "healthy"),
    (0.30, "moderate"),
    (0.15, "stressed"),
    (-1.0, "bare"),
]


def classify_ndvi(ndvi: Optional[float]) -> str:
    if ndvi is None:
        return "unknown"
    for threshold, label in _STATUS_BANDS:
        if ndvi >= threshold:
            return label
    return "bare"


def _valid_points(series: list[IndexPoint]) -> list[IndexPoint]:
    return [p for p in series if _is_num(p.ndvi)]


def compute_trend(series: list[IndexPoint]) -> str:
    """Compare the mean of the last 3 valid readings against the prior 3."""
    pts = _valid_points(series)
    if len(pts) < 4:
        return "unknown"
    recent = [p.ndvi for p in pts[-3:]]
    prior = [p.ndvi for p in pts[-6:-3]] or [p.ndvi for p in pts[:-3]]
    delta = (sum(recent) / len(recent)) - (sum(prior) / len(prior))  # type: ignore[arg-type]
    if delta > 0.05:
        return "improving"
    if delta < -0.05:
        return "declining"
    return "stable"


def build_alerts(series: list[IndexPoint], trend: str) -> list[str]:
    alerts: list[str] = []
    pts = _valid_points(series)
    if not pts:
        alerts.append("No cloud-free imagery available yet for this field.")
        return alerts

    latest = pts[-1]
    if latest.ndvi is not None and latest.ndvi < 0.2:
        alerts.append(
            "Very low greenness — field looks bare or crop is severely stressed. "
            "Check for water shortage, pest damage, or that a crop is planted."
        )
    if latest.cloud_cover is not None and latest.cloud_cover > 60:
        alerts.append(
            f"Latest scene is {latest.cloud_cover:.0f}% cloudy — readings are "
            "less reliable; wait for a clearer pass."
        )
    if trend == "declining":
        alerts.append(
            "Crop greenness has been falling recently. If the crop is not near "
            "harvest, inspect for drought, nutrient deficiency, or disease."
        )

    # Detect a sharp single-pass drop (possible harvest, flooding, or damage).
    if len(pts) >= 2 and pts[-1].ndvi is not None and pts[-2].ndvi is not None:
        drop = pts[-2].ndvi - pts[-1].ndvi  # type: ignore[operator]
        if drop > 0.25:
            alerts.append(
                f"Greenness dropped sharply ({drop:.2f}) since the previous check — "
                "could indicate harvest, lodging, flooding, or crop damage."
            )

    if not alerts:
        alerts.append("Crop health looks normal. No action needed.")
    return alerts
