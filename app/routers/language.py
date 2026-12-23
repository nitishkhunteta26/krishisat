"""Language selection for a farmer, and the supported-language catalogue."""

from typing import Optional

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel

from .. import database as db
from ..services import i18n
from ..services.auth import normalize_phone

router = APIRouter(prefix="/api", tags=["language"])


class LanguageChoice(BaseModel):
    phone: str
    language: str


@router.get("/languages")
async def languages() -> dict:
    """Every language the API can answer in — drives the app's picker."""
    return {
        "default": i18n.DEFAULT_LANG,
        "languages": [
            {"code": code, **meta} for code, meta in i18n.LANGUAGES.items()
        ],
    }


@router.get("/user/language")
async def get_language(phone: str = Query(..., description="Farmer's mobile number")) -> dict:
    norm = normalize_phone(phone)
    if not norm:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid mobile number")
    lang = db.get_user_language(norm) or i18n.DEFAULT_LANG
    return {"phone": norm, **i18n.language_block(i18n.normalize(lang), False)}


@router.post("/user/language")
async def set_language(body: LanguageChoice) -> dict:
    """Set or update the farmer's language. Creates the farmer record if the
    number is new, so the app can ask for a language before the first field."""
    norm = normalize_phone(body.phone)
    if not norm:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid mobile number")
    # normalize() falls back to English for anything it doesn't recognise, which
    # is right for a header but wrong for an explicit choice — a typo would
    # silently leave the farmer reading English. So validate the input first.
    lang = i18n.resolve_explicit(body.language)
    if lang is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Unsupported language '{body.language}'. "
            f"Supported: {', '.join(sorted(i18n.LANGUAGES))}")
    user = db.get_or_create_user(norm)
    db.set_user_language(user["id"], lang)
    return {"phone": norm, "updated": True, **i18n.language_block(lang, False)}
