"""Land-cover statistics for an arbitrary area drawn on the map."""

from typing import Optional

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from ..schemas import GeoPolygon
from ..services import areastats

router = APIRouter(prefix="/api", tags=["area"])


class AreaQuery(BaseModel):
    geometry: GeoPolygon
    # Optional: skip the reverse-geocode and use this state's average holding
    # size (e.g. "Punjab"). Detected from the centroid when omitted.
    state: Optional[str] = None


@router.post("/area-summary")
async def area_summary(body: AreaQuery) -> dict:
    """Land-cover breakdown for a drawn region, plus how much of it is cropland
    and an indicative number of holdings that represents.

    `measured` is a direct pixel count against ESA WorldCover 10 m. `estimated`
    divides that cropland area by the state's average holding size — a planning
    figure, not a count of farms.
    """
    try:
        return await areastats.summarize(body.geometry.model_dump(), body.state)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
    except TimeoutError:
        raise HTTPException(status.HTTP_504_GATEWAY_TIMEOUT,
                            "Land-cover lookup timed out - try a smaller area")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            f"Land-cover data unavailable ({type(exc).__name__})")
