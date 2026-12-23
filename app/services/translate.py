"""Machine translation of the free-text prose in API responses.

Backend: **Bhashini** (bhashini.gov.in) — the Government of India's national
translation service. It is built for exactly the languages we support and for
Indian agricultural/government content, which general-purpose engines handle
poorly. Two-step ULCA flow: ask the auth service which model pipeline serves a
language pair (cached for a day), then post the text to the returned inference
endpoint.

Three safety rules, because this text tells farmers what to spray:

1. **Identifiers and measurements are never sent.** `product`, `dose`, `water`,
   field names, phone numbers and dates are excluded by key — a transliterated
   "Imidacloprid 17.8% SL" or a re-formatted dose helps nobody.
2. **Numbers inside prose are masked** before translation and restored after, so
   an engine cannot quietly turn 200 into 20.
3. **The result is verified.** If the restored text has lost or gained a number
   placeholder, the translation is discarded and the English kept. A farmer
   reading English is fine; a farmer reading a mangled dose is not.

Everything is cached per (text, language) — the same sentences recur across
fields and farmers, so a warm cache costs nothing.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from typing import Any, Optional

import httpx

from ..config import get_settings
from . import cache

def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:32]


def _engine() -> str:
    """Backend + model, folded into the cache key: switching provider or model
    must not serve translations produced by the previous one."""
    s = get_settings()
    if s.translate_backend == "sarvam":
        return f"sarvam:{s.sarvam_model}:{s.sarvam_mode}"
    if s.translate_backend == "bhashini":
        return f"bhashini:{s.bhashini_pipeline_id}"
    return s.translate_backend or "none"


_ULCA_CONFIG_URL = "https://meity-auth.ulcacontrib.org/ulca/apis/v0/model/getModelsPipeline"

# Keys whose string values are prose we should translate.
_PROSE_KEYS = {
    "summary", "detail", "message", "action", "note", "threshold", "reason",
    "description", "assumptions", "remark", "remarks", "title", "avoid",
    "disclaimer", "recommendation", "basis", "rvi_status", "ndvi_status",
    "grade_label", "status_text",
}
# Keys holding a list of prose strings.
_PROSE_LIST_KEYS = {
    "alerts", "drivers", "evidence", "hotspots", "cultural", "biological",
    "reasons", "items",
}
# Never translate these, whatever they contain — identifiers and measurements.
# Place and season names are shown to the farmer, so they are localised - but
# as `*_label` siblings (see i18n.localize), never in place, because the app may
# match on the original value.
_PLACE_KEYS = {"state", "best_market", "market", "district"}
_NEVER = {
    "product", "dose", "water", "phi_days", "name", "field_name", "owner",
    "phone", "device_id", "id", "key", "code", "crop", "season", "variety",
    "commodity", "date",
    "created_at", "sowing_date", "seed_variety", "emergence_date", "peak_date",
    "latest_date", "start", "end", "label", "source", "model", "geometry",
}

# Spans that must survive translation byte-for-byte. Ordered alternation, most
# specific first, so a date is one token rather than a pile of digits: a naive
# number rule shredded "2026-08-14T20:00" into eight placeholders (and read
# "2026-08" as a numeric range), and the more placeholders a sentence carries
# the likelier one is dropped and the whole translation discarded.
_NUM = re.compile(
    r"""
      \d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?   # ISO datetime
    | \d{4}-\d{2}-\d{2}                            # ISO date
    | \d{1,2}:\d{2}(?::\d{2})?                     # clock time
    | [₹$]\s?\d[\d,]*(?:\.\d+)?                    # money (keeps 1,000s)
    | \d[\d,]*(?:\.\d+)?                           # number, 1,000s allowed
      (?:\s*[-–]\s*\d[\d,]*(?:\.\d+)?)?           # optional range
      (?:\s*(?:%|ml|mL|L|l|g|kg|ha|acre|mm|cm|m[23²³]?|ppm|dB|°C|C)
        (?![A-Za-z]))?          # a unit must not run into a word:
                                # "6 markets" is 6 + "markets", not "6 m"
      (?:\s*/\s*(?:acre|ha|L|l|litre|qtl|day|hill|clump|plant|leaf|tiller|trap))?
    """,
    re.IGNORECASE | re.VERBOSE,
)


def _mask(text: str) -> tuple[str, list[str]]:
    """Replace numeric spans with placeholders the engine will carry through."""
    parts: list[str] = []

    def swap(m: re.Match) -> str:
        parts.append(m.group(0))
        return f"#{len(parts) - 1}#"

    return _NUM.sub(swap, text), parts


def _unmask(text: str, parts: list[str]) -> Optional[str]:
    """Restore the numbers. None if any placeholder was lost or duplicated —
    the caller then keeps the English original."""
    for i, original in enumerate(parts):
        token = f"#{i}#"
        # Engines sometimes add spaces around the marker.
        loose = re.compile(r"#\s*" + str(i) + r"\s*#")
        if len(loose.findall(text)) != 1:
            return None
        text = loose.sub(lambda _m, o=original: o, text, count=1)
    return None if "#" in text and re.search(r"#\d+#", text) else text


# Our language code -> the provider's. Sarvam uses BCP-47-ish codes, and Odia
# is "od-IN" there (not "or-IN") — an easy one to get wrong.
_SARVAM_LANG = {
    "hi": "hi-IN", "bn": "bn-IN", "as": "as-IN", "mr": "mr-IN", "te": "te-IN",
    "ta": "ta-IN", "gu": "gu-IN", "ur": "ur-IN", "kn": "kn-IN", "od": "od-IN",
    "or": "od-IN", "ml": "ml-IN",
}


def enabled() -> bool:
    s = get_settings()
    if s.translate_backend == "sarvam":
        return bool(s.sarvam_api_key)
    if s.translate_backend == "bhashini":
        return bool(s.bhashini_user_id and s.bhashini_api_key)
    return False


async def _pipeline(lang: str) -> Optional[dict[str, Any]]:
    """Which service + endpoint serves en->lang. Cached: it rarely changes."""
    s = get_settings()
    hit = cache.load_json("bhashini-pipeline", {"lang": lang}, 86_400)
    if hit is not None:
        return hit
    body = {
        "pipelineTasks": [{"taskType": "translation", "config": {
            "language": {"sourceLanguage": "en", "targetLanguage": lang}}}],
        "pipelineRequestConfig": {"pipelineId": s.bhashini_pipeline_id},
    }
    async with httpx.AsyncClient(timeout=s.translate_timeout) as client:
        r = await client.post(_ULCA_CONFIG_URL, json=body, headers={
            "userID": s.bhashini_user_id, "ulcaApiKey": s.bhashini_api_key})
        r.raise_for_status()
        data = r.json()
    cfg = data["pipelineResponseConfig"][0]["config"][0]
    ep = data["pipelineInferenceAPIEndPoint"]
    out = {
        "service_id": cfg["serviceId"],
        "callback_url": ep["callbackUrl"],
        "auth_name": ep["inferenceApiKey"]["name"],
        "auth_value": ep["inferenceApiKey"]["value"],
    }
    cache.save_json("bhashini-pipeline", {"lang": lang}, out)
    return out


async def _call_bhashini(texts: list[str], lang: str) -> Optional[list[str]]:
    s = get_settings()
    pipe = await _pipeline(lang)
    if not pipe:
        return None
    body = {
        "pipelineTasks": [{"taskType": "translation", "config": {
            "language": {"sourceLanguage": "en", "targetLanguage": lang},
            "serviceId": pipe["service_id"]}}],
        "inputData": {"input": [{"source": t} for t in texts]},
    }
    async with httpx.AsyncClient(timeout=s.translate_timeout) as client:
        r = await client.post(pipe["callback_url"], json=body,
                              headers={pipe["auth_name"]: pipe["auth_value"]})
        r.raise_for_status()
        data = r.json()
    out = data["pipelineResponse"][0]["output"]
    return [o.get("target", "") for o in out]


async def _call_sarvam(texts: list[str], lang: str) -> Optional[list[str]]:
    """Sarvam translates one string per request, so fan out with a small
    concurrency cap — the batches are tiny once the shape cache is warm."""
    s = get_settings()
    target = _SARVAM_LANG.get(lang)
    if not target:
        return None
    sem = asyncio.Semaphore(s.sarvam_concurrency)

    async def one(client: httpx.AsyncClient, text: str) -> str:
        async with sem:
            r = await client.post(
                "https://api.sarvam.ai/translate",
                headers={"api-subscription-key": s.sarvam_api_key,
                         "Content-Type": "application/json"},
                json={"input": text, "source_language_code": "en-IN",
                      "target_language_code": target, "model": s.sarvam_model,
                      "mode": s.sarvam_mode},
            )
            r.raise_for_status()
            return r.json().get("translated_text", "")

    async with httpx.AsyncClient(timeout=s.translate_timeout) as client:
        return list(await asyncio.gather(*(one(client, t) for t in texts)))


async def _call(texts: list[str], lang: str) -> Optional[list[str]]:
    backend = get_settings().translate_backend
    if backend == "sarvam":
        return await _call_sarvam(texts, lang)
    if backend == "bhashini":
        return await _call_bhashini(texts, lang)
    return None


async def translate_many(texts: list[str], lang: str) -> dict[str, str]:
    """English -> `lang` for each unique string. Missing keys mean 'keep English'."""
    if not texts or not enabled():
        return {}
    s = get_settings()
    result: dict[str, str] = {}
    todo: dict[str, list[tuple[str, list[str]]]] = {}  # masked -> [(original, nums)]

    # Cache on the MASKED sentence, not the raw one. Our prose is generated from
    # a bounded set of templates, so "Apply 37 mm" and "Apply 200 mm" are the
    # same sentence with different numbers — keying on the shape turns thousands
    # of variants into one translation that is reused with the numbers swapped
    # back in. Warm, this makes the whole product a few hundred strings.
    for text in dict.fromkeys(texts):
        if not text or not text.strip():
            continue
        masked, nums = _mask(text)
        key = {"lang": lang, "h": _digest(masked), "e": _engine()}
        hit = cache.load_json("mt", key, s.cache_ttl_translation)
        if hit is not None:
            restored = _unmask(hit["t"], nums)
            if restored:
                result[text] = restored
        else:
            # Several sentences can share a shape ("Apply 37 mm" / "Apply 200 mm");
            # keep them all so each gets its own numbers restored.
            todo.setdefault(masked, []).append((text, nums))

    pending = list(todo)
    for batch_start in range(0, len(pending), s.translate_batch):
        batch = pending[batch_start:batch_start + s.translate_batch]
        try:
            got = await _call(batch, lang)
        except Exception as exc:  # noqa: BLE001 — English is an acceptable answer
            print(f"[translate] {s.translate_backend} failed ({lang}): "
                  f"{type(exc).__name__}: {exc}")
            return result
        if not got or len(got) != len(batch):
            return result
        for masked, translated in zip(batch, got):
            if not translated:
                continue
            ok = False
            for original, nums in todo[masked]:
                restored = _unmask(translated, nums)
                if restored:            # numbers survived — keep the translation
                    result[original] = restored
                    ok = True
            if ok:
                # Store the masked translation so every numeric variant reuses it.
                cache.save_json("mt", {"lang": lang, "h": _digest(masked),
                                       "e": _engine()}, {"t": translated})
    return result


def collect(obj: Any, out: list[str], parent: Optional[str] = None) -> None:
    """Gather the prose strings from a response payload."""
    if isinstance(obj, list):
        for item in obj:
            if isinstance(item, str):
                if parent in _PROSE_LIST_KEYS:
                    out.append(item)
            else:
                collect(item, out, parent)
        return
    if not isinstance(obj, dict):
        return
    for key, value in obj.items():
        if key in _NEVER:
            continue
        if isinstance(value, str):
            if key in _PROSE_KEYS or key in _PLACE_KEYS:
                out.append(value)
        else:
            collect(value, out, key)


def apply(obj: Any, mapping: dict[str, str], parent: Optional[str] = None) -> Any:
    """Rewrite the prose strings we managed to translate."""
    if isinstance(obj, list):
        return [
            mapping.get(item, item) if isinstance(item, str) and parent in _PROSE_LIST_KEYS
            else apply(item, mapping, parent)
            for item in obj
        ]
    if not isinstance(obj, dict):
        return obj
    out: dict[str, Any] = {}
    for key, value in obj.items():
        # i18n.localize already seeded `<place>_label` with the untranslated
        # name; skip it here so the translated spelling below isn't overwritten
        # by the identity value when it comes round in the iteration.
        if key.endswith("_label") and key[: -len("_label")] in _PLACE_KEYS:
            out.setdefault(key, value)
        elif key in _NEVER:
            out[key] = value
        elif isinstance(value, str):
            if key in _PROSE_KEYS:
                out[key] = mapping.get(value, value)
            elif key in _PLACE_KEYS:
                # Keep the original (the app may match on it) and add the
                # localised spelling alongside.
                out[key] = value
                localized = mapping.get(value)
                out[f"{key}_label"] = localized or value
            else:
                out[key] = value
        else:
            out[key] = apply(value, mapping, key)
    return out


async def translate_payload(payload: Any, lang: str) -> tuple[Any, bool]:
    """Translate the prose in a response. Returns (payload, did_translate)."""
    if not enabled():
        return payload, False
    texts: list[str] = []
    collect(payload, texts)
    if not texts:
        return payload, False
    try:
        mapping = await asyncio.wait_for(
            translate_many(texts, lang), timeout=get_settings().translate_timeout + 5)
    except Exception as exc:  # noqa: BLE001
        print(f"[translate] giving up, serving English: {type(exc).__name__}")
        return payload, False
    if not mapping:
        return payload, False
    return apply(payload, mapping), True
