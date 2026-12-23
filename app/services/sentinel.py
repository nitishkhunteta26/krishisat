"""Sentinel-2 access via the Copernicus Data Space Ecosystem.

Two modes, chosen automatically:

* **Live** — when CDSE OAuth credentials are configured, query the Sentinel Hub
  Statistical API (free tier on the Copernicus deployment) for a real NDVI/NDWI
  time series over the field polygon, and the Process API for an NDVI thumbnail.
* **Demo** — with no credentials, synthesise a physically-plausible seasonal
  NDVI curve from an Indian crop-calendar model so the app is usable instantly.
"""

from __future__ import annotations

import io
import math
import random
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx
import numpy as np
from PIL import Image

from ..config import Settings, get_settings
from ..schemas import IndexPoint
from . import cache
from .geo import bbox, centroid, raster_dims

# Sentinel-2 L2A evalscript: NDVI + NDWI, cloud/shadow masked via the Scene
# Classification Layer (SCL). Keep only vegetation / bare-soil / water pixels.
_EVALSCRIPT = """//VERSION=3
function setup() {
  return {
    input: [{ bands: ["B02", "B03", "B04", "B05", "B08", "SCL", "dataMask"] }],
    output: [
      { id: "ndvi", bands: 1, sampleType: "FLOAT32" },
      { id: "ndwi", bands: 1, sampleType: "FLOAT32" },
      { id: "ndre", bands: 1, sampleType: "FLOAT32" },
      { id: "savi", bands: 1, sampleType: "FLOAT32" },
      { id: "evi",  bands: 1, sampleType: "FLOAT32" },
      { id: "dataMask", bands: 1 }
    ]
  };
}
function evaluatePixel(s) {
  var ndvi = index(s.B08, s.B04);            // greenness (saturates in dense canopy)
  var ndwi = index(s.B03, s.B08);            // surface water
  var ndre = index(s.B08, s.B05);            // red-edge: N status, does NOT saturate
  var L = 0.5;
  var savi = ((s.B08 - s.B04) / (s.B08 + s.B04 + L)) * (1.0 + L);  // soil-adjusted
  var evi = 2.5 * (s.B08 - s.B04) / (s.B08 + 6.0 * s.B04 - 7.5 * s.B02 + 1.0);
  // SCL: 4=vegetation 5=bare 6=water 7=unclassified. Drop clouds/shadow/snow.
  var clear = (s.SCL == 4 || s.SCL == 5 || s.SCL == 6 || s.SCL == 7) ? 1 : 0;
  return { ndvi: [ndvi], ndwi: [ndwi], ndre: [ndre], savi: [savi], evi: [evi],
           dataMask: [s.dataMask * clear] };
}
"""

# Coloured NDVI visualisation for the Process API thumbnail.
_NDVI_VIZ_EVALSCRIPT = """//VERSION=3
function setup() {
  return { input: ["B04", "B08", "dataMask"], output: { bands: 4 } };
}
const ramp = [
  [0.0, [0.75, 0.55, 0.35]], [0.2, [0.9, 0.85, 0.5]],
  [0.4, [0.7, 0.85, 0.35]], [0.6, [0.35, 0.7, 0.2]],
  [0.8, [0.1, 0.45, 0.1]],  [1.0, [0.0, 0.27, 0.0]]
];
const vis = new ColorRampVisualizer(ramp);
function evaluatePixel(s) {
  let ndvi = index(s.B08, s.B04);
  let c = vis.process(ndvi);
  return [c[0], c[1], c[2], s.dataMask];
}
"""

# Raster evalscript: encode NDVI and NDMI (moisture) into an 8-bit RGBA image.
#   R = NDVI, G = NDMI, both mapped from [-1, 1] to [0, 255]; A = valid mask.
# NDMI = (B08 - B11)/(B08 + B11) uses the SWIR band and tracks canopy water,
# so it is the proper moisture-stress index (unlike the green-based NDWI).
_ZONAL_EVALSCRIPT = """//VERSION=3
function setup() {
  return {
    input: ["B04", "B08", "B11", "SCL", "dataMask"],
    output: { bands: 4, sampleType: "UINT8" }
  };
}
function evaluatePixel(s) {
  var ndvi = index(s.B08, s.B04);
  var ndmi = index(s.B08, s.B11);
  var clear = (s.SCL == 4 || s.SCL == 5 || s.SCL == 6 || s.SCL == 7) ? 1 : 0;
  var m = s.dataMask * clear;
  return [
    Math.round((ndvi + 1) / 2 * 255),
    Math.round((ndmi + 1) / 2 * 255),
    0,
    m * 255
  ];
}
"""

# Sentinel-1 GRD evalscript: VV & VH backscatter (linear power) + the Radar
# Vegetation Index RVI = 4·VH/(VV+VH), an all-weather greenness proxy.
_S1_EVALSCRIPT = """//VERSION=3
function setup() {
  return {
    input: ["VV", "VH", "dataMask"],
    output: [
      { id: "vv", bands: 1, sampleType: "FLOAT32" },
      { id: "vh", bands: 1, sampleType: "FLOAT32" },
      { id: "rvi", bands: 1, sampleType: "FLOAT32" },
      { id: "dataMask", bands: 1 }
    ]
  };
}
function evaluatePixel(s) {
  var denom = s.VV + s.VH;
  var rvi = denom > 0 ? (4 * s.VH) / denom : 0;
  return { vv: [s.VV], vh: [s.VH], rvi: [rvi], dataMask: [s.dataMask] };
}
"""

_CRS = "http://www.opengis.net/def/crs/EPSG/0/4326"


def _to_db(power: Optional[float]) -> Optional[float]:
    """Linear backscatter power → decibels."""
    if power is None or power <= 0:
        return None
    return round(10.0 * math.log10(power), 2)


class SentinelService:
    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self._token: Optional[str] = None
        self._token_expiry: float = 0.0

    # ---- public API ---------------------------------------------------------

    @property
    def source(self) -> str:
        return "copernicus" if self.settings.live_mode else "demo"

    def _ckey(self, geometry: dict[str, Any],
              days: Optional[int] = None) -> dict[str, Any]:
        """Cache key: the geometry plus every setting that changes the answer."""
        return {
            "geom": geometry,
            "days": days or self.settings.history_days,
            "cc": self.settings.max_cloud_cover,
            "src": self.source,
            "v": 2,  # bump when the evalscript changes (new indices)
        }

    async def timeseries(self, geometry: dict[str, Any],
                         days: Optional[int] = None) -> list[IndexPoint]:
        """NDVI/NDWI/NDRE/SAVI/EVI series. `days` defaults to history_days; pass a
        larger value (e.g. 5 years) for the historical archive."""
        window = days or self.settings.history_days
        key = self._ckey(geometry, window)
        ttl = self.settings.cache_ttl_satellite
        hit = cache.load_json("s2-ts", key, ttl)
        if hit is not None:
            return [IndexPoint(**p) for p in hit]

        if self.settings.live_mode:
            try:
                points = await self._live_timeseries(geometry, window)
            except Exception as exc:  # noqa: BLE001 - degrade gracefully to demo
                print(f"[sentinel] live query failed, using demo data: {exc}")
                points = self._demo_timeseries(geometry, window)
        else:
            points = self._demo_timeseries(geometry, window)

        cache.save_json("s2-ts", key, [p.model_dump() for p in points])
        return points

    async def ndvi_image(self, geometry: dict[str, Any]) -> Optional[bytes]:
        """Return a PNG NDVI thumbnail (live mode only)."""
        if not self.settings.live_mode:
            return None
        key = self._ckey(geometry)
        ttl = self.settings.cache_ttl_satellite
        hit = cache.load_bytes("s2-img", key, ttl)
        if hit is not None:
            return hit
        try:
            png = await self._live_image(geometry)
        except Exception as exc:  # noqa: BLE001
            print(f"[sentinel] image query failed: {exc}")
            return None
        if png:
            cache.save_bytes("s2-img", key, png)
        return png

    async def zonal_raster(self, geometry: dict[str, Any]) -> dict[str, Any]:
        """Return per-pixel NDVI/NDMI arrays over the field bbox for zonal analysis.

        Result: {ndvi, ndmi: HxW float arrays, mask: HxW bool, bbox: [..], w, h}.
        """
        key = self._ckey(geometry)
        ttl = self.settings.cache_ttl_satellite
        hit = cache.load_arrays("s2-raster", key, ttl)
        if hit is not None:
            h, w = hit["ndvi"].shape
            return {"ndvi": hit["ndvi"], "ndmi": hit["ndmi"],
                    "mask": hit["mask"].astype(bool),
                    "bbox": hit["bbox"].tolist(), "width": w, "height": h}

        if self.settings.live_mode:
            try:
                result = await self._live_raster(geometry)
            except Exception as exc:  # noqa: BLE001
                print(f"[sentinel] zonal raster failed, using demo: {exc}")
                result = self._demo_raster(geometry)
        else:
            result = self._demo_raster(geometry)

        cache.save_arrays("s2-raster", key, {
            "ndvi": result["ndvi"], "ndmi": result["ndmi"],
            "mask": result["mask"], "bbox": np.asarray(result["bbox"], dtype=float),
        })
        return result

    async def radar_series(self, geometry: dict[str, Any]) -> list[dict[str, Any]]:
        """Sentinel-1 VV/VH backscatter (dB) + RVI time series (cloud-penetrating)."""
        key = self._ckey(geometry)
        ttl = self.settings.cache_ttl_satellite
        hit = cache.load_json("s1-radar", key, ttl)
        if hit is not None:
            return hit

        if self.settings.live_mode:
            try:
                points = await self._live_radar(geometry)
            except Exception as exc:  # noqa: BLE001
                print(f"[sentinel] radar query failed, using demo: {exc}")
                points = self._demo_radar(geometry)
        else:
            points = self._demo_radar(geometry)

        cache.save_json("s1-radar", key, points)
        return points

    async def _live_radar(self, geometry: dict[str, Any]) -> list[dict[str, Any]]:
        token = await self._get_token()
        now = datetime.now(timezone.utc)
        start = now - timedelta(days=self.settings.history_days)
        body = {
            "input": {
                "bounds": {"geometry": geometry, "properties": {"crs": _CRS}},
                "data": [
                    {
                        "type": "sentinel-1-grd",
                        "dataFilter": {"acquisitionMode": "IW", "polarization": "DV"},
                        "processing": {"orthorectify": True,
                                       "backCoeff": "GAMMA0_TERRAIN"},
                    }
                ],
            },
            "aggregation": {
                "timeRange": {
                    "from": start.strftime("%Y-%m-%dT00:00:00Z"),
                    "to": now.strftime("%Y-%m-%dT23:59:59Z"),
                },
                "aggregationInterval": {"of": "P1D"},
                "evalscript": _S1_EVALSCRIPT,
                "resx": 10, "resy": 10,
            },
        }
        async with httpx.AsyncClient(timeout=90) as client:
            resp = await client.post(
                self.settings.cdse_statistics_url,
                headers={"Authorization": f"Bearer {token}"},
                json=body,
            )
            resp.raise_for_status()
            data = resp.json()

        points: list[dict[str, Any]] = []
        for bucket in data.get("data", []):
            date = (bucket.get("interval", {}).get("from") or "")[:10]
            out = bucket.get("outputs", {})
            vv = self._stat_mean(out.get("vv"))
            vh = self._stat_mean(out.get("vh"))
            rvi = self._stat_mean(out.get("rvi"))
            if date and rvi is not None:
                points.append({"date": date, "vv_db": _to_db(vv),
                               "vh_db": _to_db(vh), "rvi": round(rvi, 3)})
        points.sort(key=lambda p: p["date"])
        return points

    def _demo_radar(self, geometry: dict[str, Any]) -> list[dict[str, Any]]:
        """Synthetic S1 series: RVI tracks the crop; VV carries soil-moisture &
        occasional monsoon waterlogging (very low VV)."""
        lon, lat = centroid(geometry)
        rng = random.Random(int((lon * 1000 + lat * 1000) * 100) ^ 0x5A17)
        now = datetime.now(timezone.utc)
        points: list[dict[str, Any]] = []
        for days_ago in range(self.settings.history_days, -1, -8):  # ~S1 revisit
            date = now - timedelta(days=days_ago)
            ndvi = self._seasonal_ndvi(date, rng)
            rvi = max(0.05, min(0.9, 0.12 + ndvi * 0.78 + rng.uniform(-0.04, 0.04)))
            vh_db = round(-23 + rvi * 11 + rng.uniform(-0.6, 0.6), 2)
            vv_db = round(-13 + rvi * 4 + rng.uniform(-0.8, 0.8), 2)
            # Rare monsoon waterlogging event: standing water → very low VV.
            if 6 <= date.month <= 9 and rng.random() < 0.06:
                vv_db = round(-20 + rng.uniform(-1.5, 1.0), 2)
                rvi = round(rvi * 0.5, 3)
            points.append({"date": date.strftime("%Y-%m-%d"),
                           "vv_db": vv_db, "vh_db": vh_db, "rvi": round(rvi, 3)})
        return points

    # ---- Copernicus (live) --------------------------------------------------

    async def _get_token(self) -> str:
        if self._token and time.time() < self._token_expiry - 60:
            return self._token
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                self.settings.cdse_token_url,
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.settings.cdse_client_id,
                    "client_secret": self.settings.cdse_client_secret,
                },
            )
            resp.raise_for_status()
            payload = resp.json()
        self._token = payload["access_token"]
        self._token_expiry = time.time() + payload.get("expires_in", 600)
        return self._token

    async def _live_timeseries(self, geometry: dict[str, Any],
                               days: Optional[int] = None) -> list[IndexPoint]:
        token = await self._get_token()
        window = days or self.settings.history_days
        now = datetime.now(timezone.utc)
        start = now - timedelta(days=window)
        # Coarser buckets on long (multi-year) windows to keep the response sane.
        interval = "P5D" if window <= 400 else "P10D"
        body = {
            "input": {
                "bounds": {"geometry": geometry, "properties": {"crs": _CRS}},
                "data": [
                    {
                        "type": "sentinel-2-l2a",
                        "dataFilter": {
                            "maxCloudCoverage": self.settings.max_cloud_cover
                        },
                    }
                ],
            },
            "aggregation": {
                "timeRange": {
                    "from": start.strftime("%Y-%m-%dT00:00:00Z"),
                    "to": now.strftime("%Y-%m-%dT23:59:59Z"),
                },
                "aggregationInterval": {"of": interval},
                "evalscript": _EVALSCRIPT,
                "resx": 10,
                "resy": 10,
            },
        }
        async with httpx.AsyncClient(timeout=180) as client:
            resp = await client.post(
                self.settings.cdse_statistics_url,
                headers={"Authorization": f"Bearer {token}"},
                json=body,
            )
            resp.raise_for_status()
            data = resp.json()
        return self._parse_statistics(data)

    @staticmethod
    def _parse_statistics(data: dict[str, Any]) -> list[IndexPoint]:
        points: list[IndexPoint] = []
        for bucket in data.get("data", []):
            interval = bucket.get("interval", {})
            date = (interval.get("from") or "")[:10]
            out = bucket.get("outputs", {})
            m = SentinelService._stat_mean
            ndvi = m(out.get("ndvi"))
            if date and ndvi is not None:
                points.append(IndexPoint(
                    date=date, ndvi=ndvi, ndwi=m(out.get("ndwi")),
                    ndre=m(out.get("ndre")), savi=m(out.get("savi")),
                    evi=m(out.get("evi")),
                ))
        points.sort(key=lambda p: p.date)
        return points

    @staticmethod
    def _num(value: Any) -> Optional[float]:
        """Coerce a Sentinel Hub statistic to a finite float, else None.

        JSON has no NaN/Infinity literal, so when a bucket's pixels all mask out
        the API sends the *string* "NaN" rather than a number. Calling
        math.isnan() on that raises TypeError, which previously escaped and
        killed the whole response — silently downgrading the field to demo data.
        """
        try:
            f = float(value)
        except (TypeError, ValueError):
            return None
        return f if math.isfinite(f) else None

    @staticmethod
    def _stat_mean(output: Optional[dict[str, Any]]) -> Optional[float]:
        if not output:
            return None
        bands = output.get("bands", {})
        for band in bands.values():
            stats = band.get("stats", {})
            # No sampled pixels (fully cloud-masked bucket) -> nothing to report.
            if not (SentinelService._num(stats.get("sampleCount")) or 0):
                continue
            mean = SentinelService._num(stats.get("mean"))
            if mean is not None:
                return round(mean, 4)
        return None

    async def _live_image(self, geometry: dict[str, Any]) -> bytes:
        token = await self._get_token()
        now = datetime.now(timezone.utc)
        start = now - timedelta(days=30)
        body = {
            "input": {
                "bounds": {"geometry": geometry, "properties": {"crs": _CRS}},
                "data": [
                    {
                        "type": "sentinel-2-l2a",
                        "dataFilter": {
                            "maxCloudCoverage": self.settings.max_cloud_cover,
                            "timeRange": {
                                "from": start.strftime("%Y-%m-%dT00:00:00Z"),
                                "to": now.strftime("%Y-%m-%dT23:59:59Z"),
                            },
                            "mosaickingOrder": "leastCC",
                        },
                    }
                ],
            },
            "output": {
                "width": 512,
                "height": 512,
                "responses": [
                    {"identifier": "default", "format": {"type": "image/png"}}
                ],
            },
            "evalscript": _NDVI_VIZ_EVALSCRIPT,
        }
        async with httpx.AsyncClient(timeout=90) as client:
            resp = await client.post(
                self.settings.cdse_process_url,
                headers={"Authorization": f"Bearer {token}"},
                json=body,
            )
            resp.raise_for_status()
            return resp.content

    async def _live_raster(self, geometry: dict[str, Any]) -> dict[str, Any]:
        token = await self._get_token()
        box = bbox(geometry)
        width, height = raster_dims(box)
        now = datetime.now(timezone.utc)
        start = now - timedelta(days=30)
        body = {
            "input": {
                "bounds": {
                    "bbox": list(box),
                    "properties": {"crs": _CRS},
                },
                "data": [
                    {
                        "type": "sentinel-2-l2a",
                        "dataFilter": {
                            "maxCloudCoverage": self.settings.max_cloud_cover,
                            "timeRange": {
                                "from": start.strftime("%Y-%m-%dT00:00:00Z"),
                                "to": now.strftime("%Y-%m-%dT23:59:59Z"),
                            },
                            "mosaickingOrder": "leastCC",
                        },
                    }
                ],
            },
            "output": {
                "width": width,
                "height": height,
                "responses": [
                    {"identifier": "default", "format": {"type": "image/png"}}
                ],
            },
            "evalscript": _ZONAL_EVALSCRIPT,
        }
        async with httpx.AsyncClient(timeout=90) as client:
            resp = await client.post(
                self.settings.cdse_process_url,
                headers={"Authorization": f"Bearer {token}"},
                json=body,
            )
            resp.raise_for_status()
            png = resp.content

        arr = np.asarray(Image.open(io.BytesIO(png)).convert("RGBA"), dtype=np.float32)
        ndvi = arr[..., 0] / 255.0 * 2.0 - 1.0
        ndmi = arr[..., 1] / 255.0 * 2.0 - 1.0
        mask = arr[..., 3] > 0
        return {
            "ndvi": ndvi, "ndmi": ndmi, "mask": mask,
            "bbox": list(box), "width": width, "height": height,
        }

    # ---- demo (synthetic) ---------------------------------------------------

    def _demo_raster(self, geometry: dict[str, Any]) -> dict[str, Any]:
        """Synthesise an NDVI/NDMI raster with a plausible in-field stress pattern."""
        box = bbox(geometry)
        lon, lat = centroid(geometry)
        seed = int(abs(lon * 1000 + lat * 1000) * 100) % (2**31)
        rng = np.random.default_rng(seed)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        base = self._seasonal_ndvi(now, random.Random(seed))

        n = 64
        ys, xs = np.mgrid[0:n, 0:n] / n
        gradient = (xs + ys) / 2 * 0.16 - 0.08  # gentle fertility/slope gradient
        # A localised stress patch (waterlogging / pest / poor soil).
        cx, cy = rng.uniform(0.15, 0.85, size=2)
        patch = -0.38 * np.exp(-(((xs - cx) ** 2 + (ys - cy) ** 2) / (2 * 0.10**2)))
        ndvi = np.clip(base + gradient + patch + rng.normal(0, 0.02, (n, n)), 0.05, 0.92)

        # Moisture broadly tracks vigour, plus an independent dry patch.
        dx, dy = rng.uniform(0.15, 0.85, size=2)
        dry = -0.30 * np.exp(-(((xs - dx) ** 2 + (ys - dy) ** 2) / (2 * 0.12**2)))
        ndmi = np.clip((ndvi - 0.5) * 0.6 + 0.15 + dry + rng.normal(0, 0.02, (n, n)),
                       -0.45, 0.6)

        mask = np.ones((n, n), dtype=bool)
        return {
            "ndvi": ndvi.astype(np.float32), "ndmi": ndmi.astype(np.float32),
            "mask": mask, "bbox": list(box), "width": n, "height": n,
        }

    def _demo_timeseries(self, geometry: dict[str, Any],
                         days: Optional[int] = None) -> list[IndexPoint]:
        """Seasonal NDVI curve driven by an Indian crop-calendar model.

        Deterministic per field (seeded by centroid) so a field's history is
        stable between requests, yet distinct from its neighbours.
        """
        lon, lat = centroid(geometry)
        rng = random.Random(int((lon * 1000 + lat * 1000) * 100))

        window = days or self.settings.history_days
        step = 5 if window <= 400 else 10
        now = datetime.now(timezone.utc)
        points: list[IndexPoint] = []
        for days_ago in range(window, -1, -step):
            date = now - timedelta(days=days_ago)
            ndvi = self._seasonal_ndvi(date, rng)

            # Simulate cloudy passes (monsoon months are cloudier) as data gaps.
            cloud = self._demo_cloud(date, rng)
            if cloud > self.settings.max_cloud_cover and rng.random() < 0.7:
                points.append(
                    IndexPoint(date=date.strftime("%Y-%m-%d"), ndvi=None,
                               ndwi=None, cloud_cover=round(cloud, 1))
                )
                continue

            ndwi = round(-0.35 * ndvi + rng.uniform(-0.05, 0.05), 4)
            points.append(
                IndexPoint(
                    date=date.strftime("%Y-%m-%d"),
                    ndvi=round(ndvi, 4),
                    ndwi=ndwi,
                    # NDRE runs lower than NDVI and keeps climbing where NDVI saturates.
                    ndre=round(max(0.02, ndvi * 0.62 + rng.uniform(-0.03, 0.03)), 4),
                    savi=round(max(0.02, ndvi * 0.92 + rng.uniform(-0.02, 0.02)), 4),
                    evi=round(max(0.02, ndvi * 0.85 + rng.uniform(-0.03, 0.03)), 4),
                    cloud_cover=round(cloud, 1),
                )
            )
        return points

    @staticmethod
    def _seasonal_ndvi(date: datetime, rng: random.Random) -> float:
        """NDVI as a crop grows and senesces across the Indian agri seasons.

        Kharif (sown ~Jun, peak Aug–Sep) and Rabi (sown ~Nov, peak Feb) each
        produce a green-up/peak/harvest bell curve; the year has two humps.
        """
        doy = date.timetuple().tm_yday
        # Two Gaussian humps: Kharig peak ~day 245 (early Sep), Rabi ~day 45 (mid Feb).
        kharif = 0.72 * math.exp(-((doy - 245) ** 2) / (2 * 38**2))
        rabi = 0.68 * math.exp(-((doy - 45) ** 2) / (2 * 40**2))
        # Rabi season wraps the new year; add a shoulder near day 365.
        rabi += 0.68 * math.exp(-((doy - 410) ** 2) / (2 * 40**2))
        base = 0.14 + max(kharif, rabi)
        base += rng.uniform(-0.04, 0.04)  # sensor + field variability
        return max(0.05, min(0.92, base))

    @staticmethod
    def _demo_cloud(date: datetime, rng: random.Random) -> float:
        """Higher cloud cover during the SW monsoon (Jun–Sep)."""
        month = date.month
        monsoon = 45 if 6 <= month <= 9 else 12
        return max(0.0, min(100.0, rng.gauss(monsoon, 18)))
