"""FastAPI application entry point."""

import json
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from . import __version__, database
from . import database as db
from .branding import get_brand, render_index
from .config import get_settings
from .routers import area, fields, language, monitoring, notifications, scouting, daily
from .services import auth, cache, i18n, translate
from .seed import seed_if_empty

_STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

# Endpoints reachable without the API key (health check + section catalogue).
_PUBLIC_API = {"/api/status", "/api/mobile-sections"}
_FIELD_PATH = re.compile(r"^/api/fields/(\d+)(?:/|$)")


async def auth_gate(request, call_next):
    """API-key client gate. If `API_KEYS` is configured, every /api/* call must
    send a matching `X-API-Key` header (a couple of public endpoints exempt).
    When no keys are configured the gate is a no-op and the API stays open."""
    path = request.url.path
    if request.method == "OPTIONS" or not path.startswith("/api/") or path in _PUBLIC_API:
        return await call_next(request)

    keys = get_settings().api_key_set
    if keys:
        # Header is the norm; the query param lets the browser portal load gated
        # <img> URLs (NDVI overlay, scout photos) that can't carry a header.
        key = request.headers.get("x-api-key") or request.query_params.get("api_key")
        if key not in keys:
            return JSONResponse({"detail": "Valid X-API-Key required"}, status_code=401)

    return await call_next(request)


async def language_gate(request, call_next):
    """Localise JSON responses to the caller's language.

    Resolution order: explicit `?lang=` > the farmer's saved preference (looked
    up from a `phone` param) > `Accept-Language` > English. English costs
    nothing — we return the response untouched without re-serialising it.
    """
    response = await call_next(request)
    path = request.url.path
    # 4xx bodies carry farmer-facing text (e.g. the "not farmland" rejection),
    # so they must be localised too; 5xx are internal and left alone.
    if not path.startswith("/api/") or response.status_code >= 500:
        return response
    if response.headers.get("content-type", "").split(";")[0] != "application/json":
        return response

    # Test on whether `lang` was SUPPLIED, not on what it resolved to: an
    # explicit `lang=en` must win over a saved non-English preference, and
    # resolving first makes those two cases indistinguishable.
    requested = request.query_params.get("lang")
    if requested:
        lang = i18n.normalize(requested)
    else:
        saved = None
        phone = request.query_params.get("phone")
        if phone:
            norm = auth.normalize_phone(phone)
            saved = db.get_user_language(norm) if norm else None
        if not saved:
            # POST /api/fields carries the phone in the BODY, so the endpoint
            # stashes the language it resolved; read it back here.
            saved = (request.scope.get("state") or {}).get("resolved_lang")
        if not saved:
            # Field-scoped URLs (/api/fields/{id}/...) carry no phone, so resolve
            # through the field's owner — otherwise a farmer who picked Hindi
            # still gets English for every per-field screen.
            m = _FIELD_PATH.match(path)
            if m:
                try:
                    saved = db.get_field_language(int(m.group(1)))
                except Exception:  # noqa: BLE001 — never break a response over this
                    saved = None
        lang = i18n.normalize(saved) if saved else i18n.normalize(
            (request.headers.get("accept-language") or "").split(",")[0])
    # NOTE: English is no longer short-circuited. The app asked for `*_label`
    # fields in every language so it never has to branch on the locale, and that
    # means English responses get walked and re-serialised too.
    body = b"".join([chunk async for chunk in response.body_iterator])
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return Response(content=body, status_code=response.status_code,
                        headers=dict(response.headers),
                        media_type=response.media_type)
    payload = i18n.localize(payload, lang)
    # Prose needs a translation backend; labels above never did.
    payload, prose = await translate.translate_payload(payload, lang)
    if isinstance(payload, dict):
        payload.setdefault("language", i18n.language_block(
            lang, prose_translated=prose))
    data = json.dumps(payload, ensure_ascii=False).encode()
    headers = dict(response.headers)
    headers.pop("content-length", None)
    headers["content-language"] = lang
    return Response(content=data, status_code=response.status_code,
                    headers=headers, media_type="application/json")


class NoCacheStaticFiles(StaticFiles):
    """Serve static assets with no-cache so browsers always get the latest
    HTML/CSS/JS (avoids stale-asset bugs during active development)."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return response


@asynccontextmanager
async def lifespan(app: FastAPI):
    database.init_db()
    seed_if_empty()
    settings = get_settings()
    mode = "LIVE (Copernicus Sentinel-2)" if settings.live_mode else "DEMO (synthetic)"
    if settings.cache_enabled:
        dropped = cache.purge_expired()
        print(f"[startup] cache on (satellite {settings.cache_ttl_satellite}s, "
              f"weather {settings.cache_ttl_weather}s); purged {dropped} stale entries")
    print(f"[startup] {get_brand().app_name} v{__version__} — data mode: {mode}")
    yield


app = FastAPI(
    title=f"{get_brand().app_name} — Crop Monitoring (Sentinel-2)",
    version=__version__,
    lifespan=lifespan,
)

# Auth gate first (inner), then CORS added last so it stays outermost and even
# 401/404 responses carry CORS headers.
app.add_middleware(BaseHTTPMiddleware, dispatch=auth_gate)
app.add_middleware(BaseHTTPMiddleware, dispatch=language_gate)
_origins = [o.strip() for o in get_settings().cors_allow_origins.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins or ["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(area.router)
app.include_router(language.router)
app.include_router(fields.router)
app.include_router(monitoring.router)
app.include_router(notifications.router)
app.include_router(daily.router)
app.include_router(scouting.router)


@app.get("/config.js")
async def config_js() -> Response:
    """Injects the browser portal's API key so the public web app keeps working
    when the API-key gate is on. Public (served under / , not /api/). Empty when
    WEB_API_KEY isn't set, so the portal stays open in that case."""
    key = get_settings().web_api_key.replace("\\", "").replace('"', "")
    body = f'window.KRISHISAT_API_KEY = "{key}";\n'
    return Response(content=body, media_type="application/javascript",
                    headers={"Cache-Control": "no-cache, no-store, must-revalidate"})


_NO_CACHE = {"Cache-Control": "no-cache, no-store, must-revalidate"}


@app.get("/", include_in_schema=False)
@app.get("/index.html", include_in_schema=False)
async def index() -> Response:
    """The portal page, with this deployment's name / logo filled in (APP_BRAND)."""
    html = render_index((_STATIC_DIR / "index.html").read_text(encoding="utf-8"))
    return Response(content=html, media_type="text/html", headers=_NO_CACHE)


@app.get("/brand/{name}", include_in_schema=False)
async def brand_asset(name: str) -> Response:
    """Balwaan logo files exist only for the Balwaan site; the KrishiSat site
    must not expose them."""
    path = (_STATIC_DIR / "brand" / name).resolve()
    if (not get_brand().has_logo_image or path.parent != (_STATIC_DIR / "brand").resolve()
            or not path.is_file()):
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    return FileResponse(path, headers=_NO_CACHE)


# Serve the SPA + assets at the root (no-cache so updates always reach the browser).
app.mount("/", NoCacheStaticFiles(directory=_STATIC_DIR, html=True), name="static")
