"""Field scouting log — geo-tagged ground-truth observations + photos."""

from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile, status
from fastapi.responses import FileResponse

from .. import database as db
from ..schemas import ScoutObs
from ..services import scouting as sc

router = APIRouter(prefix="/api", tags=["scouting"])


@router.get("/fields/{field_id}/scout", response_model=list[ScoutObs])
def list_scout(field_id: int) -> list[dict]:
    if not db.get_field(field_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    return [sc.serialize(o) for o in db.list_scout(field_id)]


@router.post("/fields/{field_id}/scout", response_model=ScoutObs,
             status_code=status.HTTP_201_CREATED)
async def create_scout(
    field_id: int,
    lat: float = Form(...),
    lon: float = Form(...),
    category: str = Form("other"),
    severity: str = Form("medium"),
    note: str = Form(""),
    source: str = Form("gps"),
    photo: Optional[UploadFile] = File(None),
) -> dict:
    if not db.get_field(field_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    if category not in sc.CATEGORIES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid category")
    if severity not in sc.SEVERITIES:
        severity = "medium"
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid coordinates")

    obs = db.create_scout({
        "field_id": field_id, "lat": lat, "lon": lon, "category": category,
        "severity": severity, "note": note.strip()[:1000], "source": source,
    })

    if photo is not None:
        content = await photo.read()
        filename = sc.save_photo(obs["id"], content, photo.content_type)
        if filename:
            db.set_scout_photo(obs["id"], filename)
            obs["photo"] = filename

    return sc.serialize(obs)


@router.delete("/scout/{obs_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_scout(obs_id: int) -> None:
    obs = db.get_scout(obs_id)
    if not obs:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Observation not found")
    if obs.get("photo"):
        sc.delete_photo(obs["photo"])
    db.delete_scout(obs_id)


@router.get("/scout/{obs_id}/photo")
def scout_photo(obs_id: int) -> Response:
    obs = db.get_scout(obs_id)
    if not obs or not obs.get("photo"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No photo")
    path = sc.photo_path(obs["photo"])
    if not path:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Photo missing")
    return FileResponse(path)
