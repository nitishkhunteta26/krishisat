"""Actionable farmer tasks — "what should I do right now?".

Design: we already compute rich, structured signals per field (health & trend,
advisory items, the weather spray window / disease risk / rain alerts, the
irrigation due-date, pest threats, damage, market). This service distils those
into a short, prioritised checklist a farmer can act on today.

Two layers, so the feature ALWAYS works:

1. **Grounded signals** (`_signals`) — deterministic candidate tasks mined from
   the analyses. No model, no hallucination, works in demo/offline mode.
2. **AI polish** (Hugging Face, optional) — when `HF_API_TOKEN` is set, the
   grounded signals are handed to a chat model that merges, prioritises and
   rewrites them into clear farmer-friendly language. The model is a *rewriter*
   over facts we already verified, not a free-form generator, so it can't invent
   agronomy. If the token is missing or the call/JSON fails, we return the
   grounded signals directly.

The LLM answer is cached keyed on the signal fingerprint, so identical field
state reuses one call instead of hitting the API every open.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

import httpx

from .. import database as db
from ..config import get_settings
from . import cache

_ALLOWED_CATEGORIES = {
    "irrigation", "nutrition", "pest_disease", "weather",
    "scouting", "harvest", "market", "general",
}
_ALLOWED_PRIORITIES = {"high", "medium", "low"}
_PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def _slug(category: str, title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")[:40] or "task"
    return f"{category}-{s}"


def _ok(section: Any) -> Optional[dict]:
    """Return the section dict if it's usable, else None (skips errors/None)."""
    if isinstance(section, dict) and "error" not in section:
        return section
    return None


def _days_ago(raw: Optional[str]) -> Optional[int]:
    """Whole days between a 'YYYY-MM-DD HH:MM:SS' timestamp and now (>=0), or
    None if unparseable. Used to weight recent scouting observations."""
    if not raw:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            d = datetime.strptime(raw[:19], fmt)
            break
        except ValueError:
            d = None
    if d is None:
        return None
    return max(0, (datetime.utcnow() - d).days)


def _humanize_date(raw: Optional[str]) -> str:
    """'2026-07-23' -> 'Today' / 'Tomorrow' / 'in 3 days (Thu 23 Jul)'."""
    if not raw:
        return "Soon"
    try:
        d = datetime.strptime(raw[:10], "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return "Soon"
    delta = (d - date.today()).days
    if delta <= 0:
        return "Today"
    if delta == 1:
        return "Tomorrow"
    if delta <= 7:
        return f"in {delta} days ({d.strftime('%a %d %b')})"
    return d.strftime("%a %d %b")


# --------------------------------------------------------------------------- #
# 1. Grounded signals
# --------------------------------------------------------------------------- #

def _signals(field: dict, sections: dict) -> list[dict]:
    """Mine the computed analyses for concrete candidate tasks."""
    out: list[dict] = []

    def add(category, priority, title, detail, due, source):
        out.append({"id": _slug(category, title), "category": category,
                    "priority": priority, "title": title, "detail": detail,
                    "due": due, "source": source})

    weather = _ok(sections.get("weather"))
    irrigation = _ok(sections.get("irrigation"))
    pest = _ok(sections.get("pest_risk"))
    advisory = _ok(sections.get("advisory"))
    report = _ok(sections.get("report"))
    vigor = _ok(sections.get("vigor"))
    damage = _ok(sections.get("damage"))
    market = _ok(sections.get("market"))
    scouting = sections.get("scouting")
    scouting = scouting if isinstance(scouting, list) else []

    # --- farmer's own ground-truth: recent scouting observations ---
    # A problem the farmer logged on the ground outranks a model guess, so these
    # come first. Only recent (<=14 d), problem-category, non-trivial obs.
    _cat = {"pest": "pest_disease", "disease": "pest_disease", "weed": "general",
            "water": "irrigation", "nutrient": "nutrition", "damage": "general"}
    recent_obs = [o for o in scouting
                  if o.get("category") in _cat
                  and o.get("severity") in ("medium", "high")
                  and _days_ago(o.get("created_at")) is not None
                  and _days_ago(o.get("created_at")) <= 14]
    recent_obs.sort(key=lambda o: (o.get("severity") != "high",
                                   _days_ago(o.get("created_at"))))
    for o in recent_obs[:2]:
        cat = _cat[o["category"]]
        when = _days_ago(o["created_at"])
        ago = "today" if when == 0 else ("yesterday" if when == 1 else f"{when} days ago")
        note = (o.get("note") or "").strip()
        add(cat, "high" if o["severity"] == "high" else "medium",
            f"You reported {o['category']} — it needs attention",
            f"You logged {o['severity']} {o['category']} {ago}"
            f"{f': “{note}”' if note else ''}. Please inspect that spot and treat as needed.",
            "Today", "scouting")

    # --- irrigation timing ---
    if irrigation and irrigation.get("current"):
        cur = irrigation["current"]
        nxt = irrigation.get("next_irrigation") or {}
        gross = nxt.get("gross_mm")
        vol = nxt.get("volume_m3")
        amt = f" (about {round(vol)} m³ in total)" if gross and vol else ""
        if cur.get("status") == "irrigate_now":
            add("irrigation", "high", "Your field needs irrigation now",
                f"Soil water is depleted ({round(cur.get('depletion_pct', 0))}% used)."
                f" Please give about {round(gross) if gross else 'the recommended'} mm of water{amt}.",
                "Today", "irrigation")
        elif cur.get("status") == "due_soon":
            add("irrigation", "medium", "Your next irrigation is coming up",
                f"Irrigation is due {_humanize_date(nxt.get('date'))}{amt}.",
                _humanize_date(nxt.get("date")), "irrigation")

    # --- spray window (pair with disease/pest if present) ---
    if weather:
        sw = weather.get("spray_window") or {}
        dr = weather.get("disease_risk") or {}
        if sw.get("found"):
            reason = ""
            if dr.get("level") in ("high", "moderate"):
                reason = f" Disease pressure is {dr['level']} — a protective spray is worthwhile."
            add("weather", "medium", "There is a clear period for spraying",
                f"{sw.get('detail', 'Low wind and no rain expected.')}{reason}"
                f" Window: {sw.get('start', '')} to {sw.get('end', '')}.",
                _humanize_date((sw.get("start") or "")[:10]), "weather")
        elif dr.get("level") == "high":
            add("pest_disease", "medium", "Your crop needs a disease check",
                f"Weather favours disease: {dr.get('detail', '')}. Please check the crop"
                " and be ready to spray once conditions allow.", "Today", "weather")

        for a in (weather.get("alerts") or []):
            if a.get("severity") in ("warning", "watch"):
                add("weather", "high" if a["severity"] == "warning" else "medium",
                    a.get("title", "Weather alert"),
                    a.get("detail", ""), "Next few days", "weather")

    # --- pest & disease threats ---
    if pest:
        threats = [t for t in (pest.get("threats") or [])
                   if t.get("risk_level") in ("high", "severe")]
        threats.sort(key=lambda t: t.get("score", 0), reverse=True)
        for t in threats[:2]:
            add("pest_disease", "high" if t["risk_level"] == "severe" else "medium",
                f"Your crop is at risk from {t.get('name', 'pest/disease')}",
                f"{t.get('action', 'Scout and treat if found.')}"
                + (f" Drivers: {', '.join(t.get('drivers', [])[:2])}."
                   if t.get("drivers") else ""),
                "Today", "pest_risk")

    # --- damage / insurance ---
    if damage and damage.get("detected"):
        ev = damage.get("event") or {}
        add("general", "high", "Your damage report is ready for a claim",
            f"A {ev.get('severity', '')} {ev.get('type', 'damage')} event was detected"
            f" (~{round(ev.get('affected_pct', 0))}% affected). Download the damage report"
            " and please file it with your insurer/PMFBY.", "This week", "damage")

    # --- high-priority advisory items (only genuinely actionable categories;
    #     "growth"/"general" advisory entries are usually stage descriptions) ---
    if advisory:
        _actionable = {"irrigation", "nutrition", "pest_disease", "harvest"}
        for it in (advisory.get("items") or []):
            cat = it.get("category", "general")
            if it.get("priority") == "high" and cat in _actionable:
                add(cat, "high", it.get("title", "Advisory action"),
                    it.get("detail", ""), "Today", "advisory")

    # --- spatial stress hotspots (stressed_fraction is a percentage, 0-100) ---
    if vigor and vigor.get("stressed_fraction", 0) >= 20:
        hot = "; ".join(vigor.get("hotspots") or []) or "stressed zones"
        add("scouting", "medium", "Some areas show weak growth",
            f"About {round(vigor['stressed_fraction'])}% of the field shows weak growth"
            f" ({hot}). Please walk those spots to find the cause.", "Today", "vigor")

    # --- declining health (only if not already flagged by vigor) ---
    if report and report.get("trend") == "declining" and not any(
            s["source"] == "vigor" for s in out):
        add("scouting", "medium", "Your crop health is dropping",
            "Crop greenness is trending down. Please look for water stress, pests or nutrient"
            " deficiency and address the cause.", "Today", "report")

    # --- market / harvest timing ---
    stage = (advisory or {}).get("growth_stage", "").lower()
    if market and any(k in stage for k in ("matur", "ripen", "harvest")):
        ps = market.get("price_stats") or {}
        pr = market.get("profit") or {}
        if ps.get("best_market"):
            add("market", "low", "Your crop is nearing sale time",
                f"Best nearby mandi is {ps['best_market']} at about ₹{round(ps.get('modal_avg') or 0)}/qtl"
                f"{f' (net ~₹{round(pr.get('profit'))})' if pr.get('profit') else ''}."
                " Please line up transport and grading for harvest.", "This week", "market")

    # de-dupe by id, keep the highest-priority instance
    best: dict[str, dict] = {}
    for s in out:
        cur = best.get(s["id"])
        if cur is None or _PRIORITY_RANK[s["priority"]] < _PRIORITY_RANK[cur["priority"]]:
            best[s["id"]] = s
    ordered = sorted(best.values(), key=lambda s: _PRIORITY_RANK[s["priority"]])
    return ordered[: get_settings().tasks_max]


def _fingerprint(signals: list[dict]) -> str:
    return json.dumps([{k: s[k] for k in ("category", "priority", "title", "due")}
                       for s in signals], sort_keys=True)


# --------------------------------------------------------------------------- #
# 2. AI polish (Hugging Face) — optional
# --------------------------------------------------------------------------- #

_SYSTEM = (
    "You are an agronomy assistant for Indian smallholder farmers. You are given "
    "GROUNDED signals derived from satellite and weather analysis of one field. "
    "Turn them into a short, prioritised checklist of concrete tasks the farmer "
    "should do now. Rules: use only the given facts (do NOT invent numbers, "
    "chemicals or dates); keep each task to one clear action in simple English; "
    "merge duplicates; order by urgency. Do NOT repeat anything in 'already_done' "
    "— those are finished; you may briefly acknowledge them in the summary. "
    # Responses are machine-translated into Indian languages, where a bare
    # English imperative comes out as the impolite verb form. Statement-style
    # titles and "please" keep the respectful register in every language.
    "Phrase each title as a statement of the situation (\"Your field needs "
    "irrigation now\", \"There is a clear period for spraying\"), NOT a bare command "
    "(\"Irrigate the field\"); use \"please\" for direct instructions in the "
    "detail. "
    "If seed_variety / days_since_sowing are given, use them to time and phrase "
    "advice (you may name the variety), but never invent variety-specific traits "
    "you were not told. Respond with STRICT JSON only, no prose."
)


def _strip_think(text: str) -> str:
    """Drop a reasoning model's chain-of-thought (DeepSeek-R1 / CropSeek emit
    <think>...</think> before the answer) so it doesn't confuse JSON extraction."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    low = text.lower()
    if "</think>" in low:                       # only a closing tag survived
        text = text[low.rindex("</think>") + len("</think>"):]
    return text.strip()


def _prompt_version() -> str:
    """Short hash of the system prompt, so prompt edits bust the task cache."""
    return hashlib.sha256(_SYSTEM.encode()).hexdigest()[:8]


def _extract_json(text: str) -> Optional[dict]:
    if not text:
        return None
    m = re.search(r"\{.*\}", text.strip(), re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


async def _hf_polish(field: dict, signals: list[dict],
                     done_titles: Optional[list[str]] = None) -> Optional[dict]:
    """Ask the LLM to rewrite/prioritise. Returns {summary, tasks} or None."""
    s = get_settings()
    context = {
        "crop": field.get("crop"), "season": field.get("season"),
        "area_ha": field.get("area_ha"),
        # Farmer-recorded crop facts — real ground truth, so the model can time
        # advice to the actual crop age and name the variety it's advising on.
        "seed_variety": field.get("seed_variety") or None,
        "sowing_date": field.get("sowing_date") or None,
        "days_since_sowing": _days_ago(field.get("sowing_date")),
        "max_tasks": s.tasks_max,
        "already_done": done_titles or [],   # don't re-suggest these; acknowledge
        "signals": signals,
    }
    user = (
        "Field context and grounded signals:\n"
        + json.dumps(context, ensure_ascii=False)
        + '\n\nReturn JSON: {"summary": "<one line>", "tasks": [{"title","detail",'
        '"category","priority","due","source"}]}. '
        f'category in {sorted(_ALLOWED_CATEGORIES)}; priority in '
        '["high","medium","low"]; at most max_tasks tasks; keep each source.'
    )
    try:
        # Generous timeout: a serverless provider or a scaled-to-zero Inference
        # Endpoint can cold-start on the first hit. Reasoning models (R1/CropSeek)
        # also spend tokens thinking. Any error falls back to the grounded signals.
        async with httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=10.0)) as client:
            resp = await client.post(
                f"{s.advice_url}/chat/completions",
                headers={"Authorization": f"Bearer {s.advice_key}"},
                json={
                    "model": s.advice_model_name,
                    "messages": [{"role": "system", "content": _SYSTEM},
                                 {"role": "user", "content": user}],
                    "temperature": 0.2,
                    "max_tokens": 1500 if s.advice_strip_think else 900,
                },
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
    except Exception as exc:  # noqa: BLE001 — any failure falls back to signals
        print(f"[tasks] advice LLM failed ({s.advice_model_name}): "
              f"{type(exc).__name__}: {exc}")
        return None

    if s.advice_strip_think:
        content = _strip_think(content)
    data = _extract_json(content)
    if not isinstance(data, dict) or not isinstance(data.get("tasks"), list):
        return None

    valid_sources = {s["source"] for s in signals}
    cleaned: list[dict] = []
    for t in data["tasks"]:
        if not isinstance(t, dict) or not t.get("title"):
            continue
        cat = t.get("category") if t.get("category") in _ALLOWED_CATEGORIES else "general"
        pri = t.get("priority") if t.get("priority") in _ALLOWED_PRIORITIES else "medium"
        src = t.get("source") if t.get("source") in valid_sources else "advisory"
        cleaned.append({
            "id": _slug(cat, str(t["title"])),
            "title": str(t["title"])[:120],
            "detail": str(t.get("detail", ""))[:400],
            "category": cat, "priority": pri,
            "due": str(t.get("due", "Soon"))[:40], "source": src,
        })
    if not cleaned:
        return None
    cleaned.sort(key=lambda x: _PRIORITY_RANK[x["priority"]])
    summary = str(data.get("summary", "")).strip()[:200] or _default_summary(cleaned)
    return {"summary": summary, "tasks": cleaned[: get_settings().tasks_max]}


# --------------------------------------------------------------------------- #
# Assemble
# --------------------------------------------------------------------------- #

def _default_summary(active: list[dict], done_count: int = 0) -> str:
    if not active:
        if done_count:
            return f"All caught up — {done_count} task(s) done. Keep monitoring. 👍"
        return "No urgent action — the crop looks on track. Keep monitoring."
    highs = sum(1 for t in active if t["priority"] == "high")
    tail = f" ({done_count} already done)" if done_count else ""
    if highs:
        return (f"{len(active)} action(s) to do, {highs} urgent — start with the "
                f"red ones.{tail}")
    return f"{len(active)} action(s) recommended this week.{tail}"


async def generate(field: dict, sections: dict, source: str) -> dict:
    """Build the TasksReport payload for a field from its computed sections,
    the farmer's scouting observations, and what they've already ticked off."""
    settings = get_settings()
    signals = _signals(field, sections)

    # Suppress tasks the farmer recently marked done (they don't pop straight
    # back); keep still-relevant done ones to show as completed.
    since = (datetime.now(timezone.utc)
             - timedelta(hours=settings.tasks_suppress_hours)).strftime("%Y-%m-%d %H:%M:%S")
    completed = db.recent_completed_task_ids(field["id"], since)
    active = [s for s in signals if s["id"] not in completed]
    done = [{**s, "done": True} for s in signals if s["id"] in completed]

    generated_by = "rules"
    model = None
    payload = {"summary": _default_summary(active, len(done)), "tasks": active}

    if active and settings.advice_enabled:
        advice_model = settings.advice_model_name
        done_titles = [d["title"] for d in done]
        fp = _fingerprint(active) + "|done:" + ",".join(sorted(completed))
        # Fold the prompt into the key: editing the instructions must
        # invalidate cached answers, or the old wording is served for hours.
        cache_key = {"field": field["id"], "model": advice_model, "fp": fp,
                     "p": _prompt_version()}
        cached = cache.load_json("tasks", cache_key, settings.cache_ttl_tasks)
        if cached is not None:
            payload, generated_by, model = cached["payload"], "huggingface", advice_model
        else:
            polished = await _hf_polish(field, active, done_titles)
            if polished is not None:
                payload, generated_by, model = polished, "huggingface", advice_model
                cache.save_json("tasks", cache_key, {"payload": polished})

    tasks_out = [{**t, "done": False} for t in payload["tasks"]] + done
    return {
        "field_id": field["id"],
        "crop": field.get("crop") or "unknown",
        "data_source": source,
        "generated_by": generated_by,
        "model": model,
        "generated_at": date.today().isoformat(),
        "summary": payload["summary"],
        "tasks": tasks_out,
    }
