"""Render per-nutrient field maps (matplotlib) as PNG bytes for the PDF."""

from __future__ import annotations

import io
import math
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402
from matplotlib.patches import PathPatch  # noqa: E402
from matplotlib.path import Path  # noqa: E402

# Red (low) -> orange -> yellow -> green -> cyan -> blue (high).
_CMAP = LinearSegmentedColormap.from_list("soil", [
    (0.00, (0.85, 0.12, 0.12)), (0.20, (0.96, 0.55, 0.13)),
    (0.36, (0.96, 0.94, 0.16)), (0.55, (0.35, 0.80, 0.22)),
    (0.78, (0.13, 0.72, 0.72)), (1.00, (0.10, 0.32, 0.90)),
])
_CMAP.set_bad(alpha=0.0)


def render(title: str, date: str, grid: np.ndarray, bbox: list[float],
           ring: list, vmin: float, vmax: float, ticks: list) -> bytes:
    min_lon, min_lat, max_lon, max_lat = bbox
    mid = math.radians((min_lat + max_lat) / 2) or 0.0001
    fig, ax = plt.subplots(figsize=(7.0, 4.2), dpi=130)

    im = ax.imshow(np.ma.masked_invalid(grid),
                   extent=[min_lon, max_lon, min_lat, max_lat], origin="upper",
                   cmap=_CMAP, vmin=vmin, vmax=vmax, interpolation="nearest",
                   aspect=1.0 / math.cos(mid))

    path = Path([(p[0], p[1]) for p in ring] + [(ring[0][0], ring[0][1])])
    patch = PathPatch(path, transform=ax.transData, facecolor="none",
                      edgecolor="black", lw=1.6)
    ax.add_patch(patch)
    im.set_clip_path(patch)

    pad_x = (max_lon - min_lon) * 0.06
    pad_y = (max_lat - min_lat) * 0.06
    ax.set_xlim(min_lon - pad_x, max_lon + pad_x)
    ax.set_ylim(min_lat - pad_y, max_lat + pad_y)
    ax.axis("off")
    ax.set_title(f"{title}   ({date})", fontsize=13, fontweight="bold", pad=6)

    cb = fig.colorbar(im, ax=ax, ticks=ticks, shrink=0.92, pad=0.03)
    cb.ax.tick_params(labelsize=9)
    cb.outline.set_visible(False)

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return buf.getvalue()


def render_timeline(series: list, event: dict[str, Any]) -> bytes:
    """NDVI history with the damage event annotated — the core claim evidence."""
    import datetime as _dt

    pts = [(p.date, p.ndvi) for p in series
           if p.ndvi is not None and p.ndvi == p.ndvi]
    xs = [_dt.datetime.strptime(d, "%Y-%m-%d") for d, _ in pts]
    ys = [v for _, v in pts]

    fig, ax = plt.subplots(figsize=(9.0, 3.6), dpi=130)
    ax.plot(xs, ys, "-o", color="#2e7d32", lw=1.6, ms=3, label="Crop greenness")
    ax.fill_between(xs, 0, ys, color="#2e7d32", alpha=0.10)

    if event:
        d0 = _dt.datetime.strptime(event["date_before"], "%Y-%m-%d")
        d1 = _dt.datetime.strptime(event["date"], "%Y-%m-%d")
        ax.plot([d0, d1], [event["ndvi_before"], event["ndvi_after"]],
                "-o", color="#d32f2f", lw=2.6, ms=7, zorder=5, label="Damage event")
        ax.axvspan(d0, d1, color="#d32f2f", alpha=0.12)
        ax.annotate(
            f"  Greenness {event['ndvi_before']:.2f} -> {event['ndvi_after']:.2f}\n"
            f"  (drop {event['ndvi_drop']:.2f}) on {event['date']}",
            xy=(d1, event["ndvi_after"]), xytext=(10, -34),
            textcoords="offset points", fontsize=9, color="#a02020", fontweight="bold",
        )

    ax.set_ylim(0, 1.0)
    ax.set_ylabel("Greenness", fontsize=9)
    ax.grid(alpha=0.25, lw=0.6)
    ax.tick_params(labelsize=8)
    ax.legend(fontsize=8, loc="upper left")
    ax.set_title("Crop canopy history", fontsize=12, fontweight="bold")
    fig.autofmt_xdate(rotation=30)

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return buf.getvalue()


def render_all(est: dict[str, Any], date: str, scale: dict) -> dict[str, bytes]:
    names = {"N": "Nitrogen", "P": "Phosphorus", "K": "Potassium",
             "SOC": "Soil Organic Carbon", "pH": "pH",
             "EC": "Electrical Conductivity (EC)", "Zn": "Zinc (Zn)",
             "Fe": "Iron (Fe)", "B": "Boron (B)"}
    out: dict[str, bytes] = {}
    for key, title in names.items():
        vmin, vmax, ticks = scale[key]
        out[key] = render(title, date, est["grids"][key], est["bbox"],
                          est["ring"], vmin, vmax, ticks)
    return out
