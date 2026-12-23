"""CRUD endpoints for farm fields."""

from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request, status

from .. import database as db
from ..schemas import FieldCreate, FieldOut, FieldUpdate
from ..services import i18n, landcheck
from ..services.auth import normalize_phone
from ..services.geo import polygon_area_ha

router = APIRouter(prefix="/api/fields", tags=["fields"])


@router.get("", response_model=list[FieldOut])
def list_fields(
    phone: Optional[str] = Query(
        None, description="A farmer's mobile number — returns their fields. "
        "Omit to list the public/demo fields."),
) -> list[dict]:
    if phone:
        norm = normalize_phone(phone)
        user = db.get_user_by_phone(norm) if norm else None
        return db.list_fields(user["id"]) if user else []
    return db.list_fields(None)


@router.post("", response_model=FieldOut, status_code=status.HTTP_201_CREATED)
async def create_field(payload: FieldCreate, request: Request) -> dict:
    geometry = payload.geometry.model_dump()

    # The farmer's phone is in the body, so the language middleware cannot see
    # it. Resolve here and publish it, so even a rejection (422) comes back in
    # their language.
    if payload.phone.strip():
        norm_phone = normalize_phone(payload.phone)
        if norm_phone:
            saved = db.get_user_language(norm_phone)
            if saved:
                request.state.resolved_lang = i18n.normalize(saved)

    # Reject boundaries drawn over built-up land / water before anything is
    # written. Fails open (see landcheck) so an imagery outage can't block a
    # genuine farmer, and `allow_non_farmland` overrides a wrong verdict.
    if not payload.allow_non_farmland:
        verdict = await landcheck.assess(geometry)
        if verdict["checked"] and not verdict["is_farmland"]:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "not_farmland",
                    "message": landcheck.rejection_message(verdict),
                    "built_up_pct": verdict["built_pct"],
                    "water_pct": verdict["water_pct"],
                    "dominant_land_cover": verdict["dominant"],
                    "override_with": "allow_non_farmland",
                },
            )

    # Tag the field to the farmer's mobile number (unverified). Blank -> a
    # public/demo field. A bad number is rejected so it isn't silently dropped.
    user_id = None
    if payload.phone.strip():
        norm = normalize_phone(payload.phone)
        if not norm:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                "Invalid mobile number")
        user_id = db.get_or_create_user(norm, payload.owner.strip())["id"]

    record = {
        "name": payload.name,
        "crop": payload.crop,
        "season": payload.season,
        "geometry": geometry,
        "area_ha": polygon_area_ha(geometry),
        "owner": payload.owner,
        "notes": payload.notes,
        "seed_variety": payload.seed_variety.strip(),
        "sowing_date": payload.sowing_date,
        "user_id": user_id,
    }
    field = db.create_field(record)

    # The push target belongs to the farmer, not the plot — register it on the
    # user so it covers every field they own.
    device_id, fcm_token = payload.device_id.strip(), payload.fcm_token.strip()
    if device_id or fcm_token:
        if user_id is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "device_id/fcm_token need an owner — send `phone` with the field")
        db.set_user_device(user_id, device_id or None, fcm_token or None)
        field = db.get_field(field["id"])   # re-read so device_id is echoed
    return field


@router.get("/{field_id}", response_model=FieldOut)
def get_field(field_id: int) -> dict:
    field = db.get_field(field_id)
    if not field:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    return field


@router.patch("/{field_id}", response_model=FieldOut)
def update_field(field_id: int, payload: FieldUpdate) -> dict:
    existing = db.get_field(field_id)
    if not existing:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")

    changes = payload.model_dump(exclude_none=True)
    # device_id/fcm_token are stored on the farmer, so they're routed to the
    # field's owner rather than written onto the field row.
    device_id = changes.pop("device_id", None)
    fcm_token = changes.pop("fcm_token", None)
    if device_id is not None or fcm_token is not None:
        if existing.get("user_id") is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "device_id/fcm_token need an owner — this field has no `phone`")
        db.set_user_device(existing["user_id"], device_id, fcm_token)

    db.update_field(field_id, changes)
    return db.get_field(field_id)


@router.delete("/{field_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_field(field_id: int) -> None:
    if not db.delete_field(field_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
