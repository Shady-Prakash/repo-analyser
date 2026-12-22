"""AI token usage per model and per signed-in user, with the limits providers report.

What is known, and from where:
- tokens used: every answer carries a `usage` count (Groq and Ollama both send it);
- per-minute limits and per-day request limits: Groq's x-ratelimit-* response headers;
- per-day token limits: Groq doesn't send them in headers, so they come from config
  (USAGE_DAILY_TOKEN_LIMITS) and are corrected from Groq's own numbers whenever it refuses
  a request ("Limit 200000, Used 199668").

Counts are per UTC day and saved to a small JSON file, so a restart keeps today's numbers.
Groq counts its day on a rolling basis and includes any other use of the same API key,
so the numbers here are a close estimate, not Groq's exact bookkeeping.
"""
from __future__ import annotations

import contextvars
import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import config

HISTORY_DAYS = 14
_lock = threading.Lock()
_state: dict | None = None

# The GitHub login of whoever made the current request, if signed in.
current_user: contextvars.ContextVar[str | None] = contextvars.ContextVar("current_user", default=None)

_LIMIT_MESSAGE = re.compile(
    r"on (tokens|requests) per (day|minute)\s*\((?:TPD|TPM|RPD|RPM)\):\s*Limit (\d+),\s*Used (\d+)", re.I)


def data_file() -> Path:
    path = Path(config.get("USAGE_FILE"))
    return path if path.is_absolute() else Path(__file__).parent / path


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _empty() -> dict:
    return {"day": _today(), "models": {}, "users": {}, "limits": {}, "history": {}}


def _load() -> dict:
    global _state
    if _state is None:
        try:
            _state = json.loads(data_file().read_text(encoding="utf-8"))
            for key, value in _empty().items():
                _state.setdefault(key, value)
        except (OSError, ValueError):
            _state = _empty()
    _roll_day(_state)
    return _state


def _roll_day(state: dict) -> None:
    """Start a new day's counts at midnight UTC, keeping a short history."""
    today = _today()
    if state["day"] == today:
        return
    totals = {model: rec.get("tokens", 0) for model, rec in state["models"].items()}
    if totals:
        state["history"][state["day"]] = totals
    keep = sorted(state["history"])[-HISTORY_DAYS:]
    state["history"] = {day: state["history"][day] for day in keep}
    state.update(day=today, models={}, users={})
    for limits in state["limits"].values():
        limits.pop("groq_used_tokens_today", None)


def _save(state: dict) -> None:
    path = data_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(state), encoding="utf-8")
        temp.replace(path)
    except OSError:
        pass  # usage is informational: never fail a request over it


def _int(value) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _seconds(text) -> float | None:
    """Groq's reset values look like '7.66s', '2m59.56s' or '1h2m3s'."""
    if text is None:
        return None
    parts = re.findall(r"(\d+(?:\.\d+)?)(ms|h|m|s)", str(text))
    if not parts:
        return _int(text)
    unit = {"h": 3600, "m": 60, "s": 1, "ms": 0.001}
    return sum(float(n) * unit[u] for n, u in parts)


def _read_headers(limits: dict, headers) -> None:
    if not headers:
        return
    get = headers.get
    found = {
        "requests_per_day": _int(get("x-ratelimit-limit-requests")),
        "requests_remaining_today": _int(get("x-ratelimit-remaining-requests")),
        "tokens_per_minute": _int(get("x-ratelimit-limit-tokens")),
        "tokens_remaining_minute": _int(get("x-ratelimit-remaining-tokens")),
    }
    reset = _seconds(get("x-ratelimit-reset-tokens"))
    if reset is not None:
        found["minute_resets_at"] = time.time() + reset
    if any(v is not None for v in found.values()):
        limits.update({k: v for k, v in found.items() if v is not None}, headers_at=time.time())


def record(provider, usage, headers=None) -> None:
    """Count one answer's tokens for its model and for the signed-in user."""
    tokens = _int(getattr(usage, "total_tokens", None)) or 0
    prompt = _int(getattr(usage, "prompt_tokens", None)) or 0
    completion = _int(getattr(usage, "completion_tokens", None)) or 0
    with _lock:
        state = _load()
        rec = state["models"].setdefault(provider.id, {"tokens": 0, "prompt_tokens": 0,
                                                        "completion_tokens": 0, "requests": 0})
        rec["tokens"] += tokens
        rec["prompt_tokens"] += prompt
        rec["completion_tokens"] += completion
        rec["requests"] += 1
        rec["last_used"] = time.time()
        _read_headers(state["limits"].setdefault(provider.id, {}), headers)
        login = current_user.get()
        if login:
            user = state["users"].setdefault(login, {"tokens": 0, "requests": 0, "models": {}})
            user["tokens"] += tokens
            user["requests"] += 1
            user["models"][provider.id] = user["models"].get(provider.id, 0) + tokens
        _save(state)


def record_refusal(provider, exc) -> None:
    """Learn limits from a refused request: Groq states the limit and how much is used."""
    message = str(getattr(exc, "message", "") or exc)
    headers = getattr(getattr(exc, "response", None), "headers", None)
    with _lock:
        state = _load()
        limits = state["limits"].setdefault(provider.id, {})
        _read_headers(limits, headers)
        for kind, period, limit, used in _LIMIT_MESSAGE.findall(message):
            if kind.lower() == "tokens" and period.lower() == "day":
                limits.update(tokens_per_day=int(limit), tokens_per_day_source="groq",
                              groq_used_tokens_today=int(used))
            elif kind.lower() == "tokens" and period.lower() == "minute":
                limits["tokens_per_minute"] = int(limit)
            elif kind.lower() == "requests" and period.lower() == "day":
                limits.update(requests_per_day=int(limit), requests_remaining_today=max(0, int(limit) - int(used)))
        _save(state)


def configured_daily_limits() -> dict:
    """USAGE_DAILY_TOKEN_LIMITS, e.g. 'openai/gpt-oss-120b=200000, openai/gpt-oss-20b=200000'."""
    limits = {}
    for part in config.get("USAGE_DAILY_TOKEN_LIMITS").split(","):
        model, _, value = part.strip().rpartition("=")
        if model and _int(value):
            limits[model.strip()] = _int(value)
    return limits


def _next_midnight() -> str:
    now = datetime.now(timezone.utc)
    return (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()


ROLES = ("Main model", "Backup", "Last backup")


def role(index: int) -> str:
    """What a model's place in the chain means: the first is the main one, the last ones back it up."""
    return ROLES[min(index, len(ROLES) - 1)]


def snapshot(chain, login: str | None, paused=lambda provider_id: None) -> dict:
    """Usage and limits for every model in the chain, for the usage page."""
    configured = configured_daily_limits()
    with _lock:
        state = _load()
        models = []
        for index, provider in enumerate(chain):
            rec = state["models"].get(provider.id, {})
            limits = state["limits"].get(provider.id, {})
            ours = rec.get("tokens", 0)
            daily = limits.get("tokens_per_day") or configured.get(provider.model)
            source = limits.get("tokens_per_day_source") or ("config" if provider.model in configured else None)
            # Groq's own count also includes use of the same key elsewhere.
            used = max(ours, limits.get("groq_used_tokens_today") or 0)
            minute_reset = limits.get("minute_resets_at")
            fresh_minute = minute_reset is not None and minute_reset > time.time()
            models.append({
                "id": provider.id,
                "label": provider.label,
                "provider": provider.name,
                "role": role(index),
                "tokens_today": used,
                "tokens_counted_here": ours,
                "prompt_tokens": rec.get("prompt_tokens", 0),
                "completion_tokens": rec.get("completion_tokens", 0),
                "requests_today": rec.get("requests", 0),
                "last_used": rec.get("last_used"),
                "daily_limit": daily,
                "daily_limit_source": source,
                "remaining": max(0, daily - used) if daily else None,
                "used_percent": round(min(100.0, used * 100 / daily), 1) if daily else None,
                "requests_per_day": limits.get("requests_per_day"),
                "requests_remaining_today": limits.get("requests_remaining_today"),
                "tokens_per_minute": limits.get("tokens_per_minute"),
                # Groq refills the minute bucket: once its reset time has passed, it is full again.
                "tokens_remaining_minute": (limits.get("tokens_remaining_minute") if fresh_minute
                                            else limits.get("tokens_per_minute")),
                "paused": paused(provider.id),
                "unlimited": provider.name == "Ollama" and not provider.base_url.startswith("https://"),
            })
        user = state["users"].get(login, {}) if login else {}
        days = sorted(state["history"])[-6:]
        history = [{"day": day, "tokens": sum(state["history"][day].values())} for day in days]
        history.append({"day": state["day"], "tokens": sum(r.get("tokens", 0) for r in state["models"].values())})
        return {
            "day": state["day"],
            "resets_at": _next_midnight(),
            "models": models,
            "total_tokens_today": sum(r.get("tokens", 0) for r in state["models"].values()),
            "you": {"tokens_today": user.get("tokens", 0), "requests_today": user.get("requests", 0),
                    "by_model": user.get("models", {})},
            "history": history,
        }


def reset_for_tests(path: Path | None = None) -> None:
    global _state
    _state = None
