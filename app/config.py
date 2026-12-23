"""Application configuration loaded from environment / .env file."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Copernicus Data Space Ecosystem OAuth client credentials.
    cdse_client_id: str = ""
    cdse_client_secret: str = ""

    # Sentinel Hub (CDSE deployment) endpoints.
    cdse_token_url: str = (
        "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/"
        "protocol/openid-connect/token"
    )
    cdse_statistics_url: str = "https://sh.dataspace.copernicus.eu/api/v1/statistics"
    cdse_process_url: str = "https://sh.dataspace.copernicus.eu/api/v1/process"

    # Open-Meteo — free weather / agro-met forecast (no API key required).
    open_meteo_url: str = "https://api.open-meteo.com/v1/forecast"

    # data.gov.in — Agmarknet daily mandi prices (free key at data.gov.in).
    data_gov_api_key: str = ""
    data_gov_mandi_url: str = (
        "https://api.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070"
    )

    @property
    def mandi_live(self) -> bool:
        return bool(self.data_gov_api_key)

    max_cloud_cover: int = 40
    history_days: int = 180
    database_path: str = "data/crops.db"

    # Which website identity this container serves: "balwaan" (genie.balwaan.com,
    # the default) or "krishisat" (krishisat.purplesweetbox.com). See app/branding.py.
    app_brand: str = "balwaan"

    # `isBeta` flag returned to the mobile app on the field object (GET/POST/PATCH
    # /api/fields, /api/fields/{id}) and on /api/fields/{id}/bundle. Env: IS_BETA.
    is_beta: bool = True

    # Response caching. Sentinel-2 revisits ~every 5 days and Sentinel-1 ~6-12,
    # so satellite answers are stable for hours; weather refreshes hourly.
    # CORS — allow the mobile/web app to call the API cross-origin. Comma list
    # of origins, or "*" for any (native apps ignore CORS; PWAs/web apps need it).
    cors_allow_origins: str = "*"

    # --- Auth --------------------------------------------------------------
    # API-key client gate. Comma list of keys; if set, every /api/* call must
    # send a matching `X-API-Key` header (a few public endpoints are exempt).
    # Empty = gate disabled (the API is open, as before). Give the mobile app
    # its own key. There is no per-user login: fields are tagged with the
    # farmer's mobile number (unverified) at creation time.
    api_keys: str = ""

    # Key handed to the browser portal via /config.js so the public web app keeps
    # working once the gate is on. Add it to api_keys too. It is visible to any
    # visitor (a public page can't hide it), so keep the mobile app's key separate
    # and private, and rotate this one independently.
    web_api_key: str = ""

    @property
    def api_key_set(self) -> set[str]:
        return {k.strip() for k in self.api_keys.split(",") if k.strip()}

    # --- Farmland check on field creation ----------------------------------
    # Rejects boundaries drawn over built-up land / water, using ESA WorldCover
    # 10 m land cover. Measured separation: open countryside 0-3% built-up vs
    # city centres 74-98%, so 50% sits in a wide gap. Always fails open — if the
    # land-cover read fails, the save is allowed.
    landcheck_enabled: bool = True
    landcheck_max_built_fraction: float = 0.50   # >50% buildings -> reject
    landcheck_max_water_fraction: float = 0.60   # >60% water -> reject
    landcheck_timeout: float = 20.0              # seconds before giving up

    # --- Area summary (land cover over a drawn region) ---------------------
    area_summary_max_ha: float = 500_000.0       # 5,000 km2 cap on a selection
    area_summary_max_pixels: int = 1_000_000     # decimate above this (plenty for area stats)
    area_summary_timeout: float = 45.0

    # --- Translation (Bhashini) --------------------------------------------
    # Free-text prose in API responses is machine-translated when this is on.
    # Register at bhashini.gov.in to get a userID + ULCA API key. Without them
    # the labels are still localised and prose stays English (prose_translated
    # reports which you are getting).
    translate_backend: str = ""          # "sarvam" | "bhashini" | "" (off)
    bhashini_user_id: str = ""
    bhashini_api_key: str = ""
    # MeitY/AI4Bharat public translation pipeline.
    bhashini_pipeline_id: str = "64392f96daac500b55c543cd"
    # Sarvam AI (api.sarvam.ai) — India-focused translation.
    sarvam_api_key: str = ""
    sarvam_model: str = "sarvam-translate:v1"   # covers all 12; mayura:v1 is narrower
    sarvam_mode: str = "formal"                 # formal | modern-colloquial
    sarvam_concurrency: int = 5                 # it takes one string per request

    translate_timeout: float = 20.0
    translate_batch: int = 25            # strings per request

    cache_enabled: bool = True
    cache_ttl_satellite: int = 21_600    # 6 h
    cache_ttl_weather: int = 3_600       # 1 h
    cache_ttl_market: int = 21_600       # 6 h
    cache_ttl_geo: int = 2_592_000       # 30 d (reverse-geocoded state)
    cache_ttl_tasks: int = 10_800        # 3 h (AI task suggestions)
    cache_ttl_translation: int = 7_776_000  # 90 d (translations don't change)

    # --- Push notifications (Firebase Cloud Messaging) ---------------------
    # The app already syncs each farmer's `fcm_token`/`device_id` via the
    # Fields APIs (see database.set_user_device); this is what actually sends.
    # FCM's HTTP v1 API is authenticated with a service-account OAuth2 token,
    # not the legacy per-project "server key". Generate one at:
    #   Firebase console -> Project settings -> Service accounts
    #   -> Generate new private key (downloads a JSON file).
    # Paste the JSON's contents here directly, or give a path to the file.
    # Blank = notifications disabled; push.send() is then a no-op.
    firebase_service_account: str = ""
    fcm_timeout: float = 10.0

    # --- AI task suggestions (Hugging Face) --------------------------------
    # A Hugging Face access token turns on LLM-written farmer tasks. Without it
    # the app still generates grounded rule-based tasks, so the feature always
    # works. Get a token at https://huggingface.co/settings/tokens (read scope).
    hf_api_token: str = ""
    # Any chat model on HF Inference Providers (OpenAI-compatible router).
    hf_model: str = "Qwen/Qwen2.5-7B-Instruct"
    hf_base_url: str = "https://router.huggingface.co/v1"
    tasks_max: int = 6                    # cap on tasks shown to a farmer
    # A task the farmer marked done is suppressed from regeneration for this long
    # (after which, if the condition still holds, it can resurface — e.g. a new
    # irrigation is due). Keeps just-finished to-dos from popping straight back.
    tasks_suppress_hours: int = 72

    # --- Per-field daily actionable checklist --------------------------------
    # A fresh per-field list generated once per calendar day (task_date = today),
    # delivered on demand via GET /api/fields/{id}/daily-tasks and proactively via
    # an external cron hitting POST /api/fields/{id}/daily-tasks/send.
    daily_tasks_enabled: bool = True          # master switch for the daily list
    daily_push_time: str = "08:00"            # HH:MM (local box time) the cron fires
    daily_push_type: str = "normal"           # "normal" = tray banner, "voice" = TTS
    daily_task_max: int = 8                   # cap on items in one field's daily list
    daily_cache_ttl: int = 86_400             # 24 h; list refreshes once per calendar day

    # --- Advice LLM backend (pluggable) ------------------------------------
    # The task-writer LLM. By default it reuses the HF router + hf_model above.
    # To point at a DEDICATED model instead — e.g. CropSeek-LLM on an HF
    # Inference Endpoint — set these (each falls back to the hf_* value):
    #   ADVICE_BASE_URL=https://xxxx.endpoints.huggingface.cloud/v1
    #   ADVICE_MODEL=<name the endpoint serves, often "tgi">
    #   ADVICE_TOKEN=<endpoint token>            (else reuses HF_API_TOKEN)
    #   ADVICE_STRIP_THINK=true                  (reasoning models, e.g. R1)
    advice_base_url: str = ""
    advice_model: str = ""
    advice_token: str = ""
    advice_strip_think: bool = False      # strip <think>...</think> chains

    @property
    def advice_enabled(self) -> bool:
        return bool(self.advice_key)

    # Back-compat alias.
    @property
    def hf_enabled(self) -> bool:
        return self.advice_enabled

    @property
    def advice_url(self) -> str:
        return (self.advice_base_url or self.hf_base_url).rstrip("/")

    @property
    def advice_model_name(self) -> str:
        return self.advice_model or self.hf_model

    @property
    def advice_key(self) -> str:
        return self.advice_token or self.hf_api_token

    @property
    def live_mode(self) -> bool:
        """True when real Copernicus credentials are configured."""
        return bool(self.cdse_client_id and self.cdse_client_secret)


@lru_cache
def get_settings() -> Settings:
    return Settings()
