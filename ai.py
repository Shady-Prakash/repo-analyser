"""The AI model chain: Groq's main model, a Groq backup, then Ollama. Each request asks
the first model that isn't rate limited, and the page is told how long to wait when none is free.
"""
from __future__ import annotations

import contextvars
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache

import config
import usage
from errors import AIRateLimited, AnalysisError

DEFAULT_MODEL = config.DEFAULTS["GROQ_MODEL"]  # only used in help text


def model_name() -> str:
    return config.get("GROQ_MODEL")


def last_answer_model() -> tuple[str | None, bool]:
    """(label of the model that wrote the last review, whether it was a fallback)."""
    provider = getattr(_last_provider, "provider", None)
    if not provider:
        return None, False
    chain = ai_providers()
    return provider.label, bool(chain) and provider != chain[0]


def groq_key() -> str:
    return config.get("GROQ_API_KEY")


def groq_client(key: str):
    from openai import OpenAI

    return OpenAI(api_key=key, base_url=config.get("GROQ_BASE_URL"), timeout=90, max_retries=1)


# ---------- AI provider chain ----------

@dataclass(frozen=True)
class Provider:
    name: str        # "Groq" or "Ollama"
    model: str
    base_url: str
    key: str
    timeout: float

    @property
    def id(self) -> str:
        return f"{self.name}:{self.model}"

    @property
    def label(self) -> str:
        return self.model if self.name == "Groq" else f"{self.model} via Ollama"


# The model the person picked for this request; None means "Auto": the whole fallback chain.
chosen_model: contextvars.ContextVar[str | None] = contextvars.ContextVar("chosen_model", default=None)


def choose_model(model_id: str | None) -> None:
    """Use only this model for the current request ("auto" or None: the whole chain).

    Raises AnalysisError for a model this server doesn't offer.
    """
    if model_id in (None, "", "auto"):
        chosen_model.set(None)
        return
    if model_id not in {p.id for p in all_ai_providers()}:
        raise AnalysisError("That AI model isn't available on this server. Pick another one.")
    chosen_model.set(model_id)


def ai_providers() -> list[Provider]:
    """The models this request may use: the one picked, or the whole chain on Auto."""
    chain = all_ai_providers()
    picked = chosen_model.get()
    return [p for p in chain if p.id == picked] or chain if picked else chain


def all_ai_providers() -> list[Provider]:
    """The models to try, in order: Groq primary, Groq fallback, then Ollama if set up."""
    chain = []
    key = groq_key()
    if key:
        groq_url = config.get("GROQ_BASE_URL").rstrip("/")
        primary = model_name()
        chain.append(Provider("Groq", primary, groq_url, key, 90))
        fallback = config.get("GROQ_FALLBACK_MODEL")
        if fallback.lower() != "none" and fallback != primary:
            chain.append(Provider("Groq", fallback, groq_url, key, 90))
    ollama_key, ollama_url = config.get("OLLAMA_API_KEY"), config.get("OLLAMA_BASE_URL").rstrip("/")
    if ollama_key or ollama_url:
        base = ollama_url or config.get("OLLAMA_CLOUD_URL").rstrip("/")
        if not base.endswith("/v1"):
            base += "/v1"
        local = not ollama_url.startswith("https://") if ollama_url else False
        model = config.get("OLLAMA_MODEL") or config.get("OLLAMA_LOCAL_MODEL" if local else "OLLAMA_CLOUD_MODEL")
        # A local Ollama ignores the key, but the SDK needs one.
        chain.append(Provider("Ollama", model, base, ollama_key or "ollama", 300 if local else 90))
    return chain


@lru_cache(maxsize=16)
def _client(provider: Provider):
    """One client per model, reused: it keeps its HTTP connections open between requests.
    Provider is frozen, so a changed key or URL makes a new client."""
    from openai import OpenAI

    # No automatic retries: on a rate limit we move straight to the next model.
    return OpenAI(api_key=provider.key, base_url=provider.base_url,
                  timeout=provider.timeout, max_retries=0)


class AICutOff(AnalysisError):
    """The model used up its output tokens before finishing a JSON answer."""


# A cut-off JSON answer is retried once with this much more room and less thinking:
# gpt-oss models count their reasoning against the same output budget as the answer.
CUT_OFF_RETRY_FACTOR = 1.5


def _is_cut_off(exc: Exception) -> bool:
    if isinstance(exc, AICutOff):
        return True
    text = f"{getattr(exc, 'code', '') or ''} {getattr(exc, 'message', '') or exc}"
    return "json_validate_failed" in text or "max completion tokens reached" in text


def _call(provider: Provider, messages: list, temperature: float, max_tokens: int, json_mode: bool,
          effort: str = "medium") -> str:
    options = {}
    if provider.name == "Groq":
        options["max_completion_tokens"] = max_tokens
        if provider.model.startswith("openai/gpt-oss"):
            options["reasoning_effort"] = effort
    else:
        options["max_tokens"] = max_tokens
    if json_mode:
        options["response_format"] = {"type": "json_object"}
    completions = _client(provider).chat.completions
    raw_api = getattr(completions, "with_raw_response", None)
    if raw_api is not None:  # the real SDK: keep the rate-limit headers
        raw = raw_api.create(model=provider.model, messages=messages, temperature=temperature, **options)
        response, headers = raw.parse(), raw.headers
    else:
        response, headers = completions.create(
            model=provider.model, messages=messages, temperature=temperature, **options), None
    usage.record(provider, getattr(response, "usage", None), headers)
    choice = response.choices[0]
    # Ollama returns half-written JSON instead of an error: treat it the same way.
    if json_mode and getattr(choice, "finish_reason", None) == "length":
        raise AICutOff("The answer was cut off.")
    return choice.message.content or ""


def _call_with_retry(provider: Provider, messages: list, temperature: float, max_tokens: int,
                     json_mode: bool) -> str:
    """One call; a JSON answer that runs out of room gets one more try with more room."""
    try:
        return _call(provider, messages, temperature, max_tokens, json_mode)
    except Exception as exc:  # the SDK raises many error types
        if not (json_mode and _is_cut_off(exc)):
            raise
    try:
        return _call(provider, messages, temperature, int(max_tokens * CUT_OFF_RETRY_FACTOR), json_mode, effort="low")
    except Exception as exc:
        # More room can go over Groq's per-minute token limit (HTTP 413): still a cut-off,
        # not a reason to pause this model.
        if getattr(exc, "status_code", None) == 413:
            raise AICutOff("The answer was cut off.") from exc
        raise


def cut_off_message(max_tokens: int, picked: bool) -> str:
    where = "Try again, or pick Auto so a backup model can take over." if picked else "Try again in a moment."
    return ("The AI ran out of room before it finished its answer, even after a retry with more room "
            f"({int(max_tokens * CUT_OFF_RETRY_FACTOR):,} tokens). This happens with large or complex code. "
            f"{where} If it keeps happening, raise FIX_MAX_OUTPUT_TOKENS on the server.")


_last_provider = threading.local()  # per request thread


def remember_answer(provider: Provider | None) -> None:
    """Note which model wrote this request's review (see last_answer_model)."""
    _last_provider.provider = provider


def ai_chat(messages: list, *, temperature: float, max_tokens: int,
            json_mode: bool = False) -> tuple[str, Provider]:
    """Ask the first model that isn't rate limited. Returns (text, the provider that answered).

    Raises AIRateLimited when every model is rate limited (with the soonest wait),
    or AnalysisError when the primary model fails for another reason.
    """
    chain = ai_providers()
    if not chain:
        raise AnalysisError("AI is off: set GROQ_API_KEY on the server.")
    waits, fallback_error, cut_off = [], None, False
    for index, provider in enumerate(chain):
        paused = paused_wait(provider.id)
        if paused:
            waits.append(paused)
            continue
        try:
            return _call_with_retry(provider, messages, temperature, max_tokens, json_mode), provider
        except Exception as exc:  # the SDK raises many error types
            wait = ai_wait_info(exc)
            if wait:
                usage.record_refusal(provider, exc)
                note_ai_wait(provider.id, wait)
                waits.append(wait)
                continue
            if _is_cut_off(exc):  # the answer was too long, not a setup problem: try the next model
                cut_off = True
                continue
            message = explain_ai_error(exc, provider.model, provider.key, provider.name)
            if index == 0:
                raise AnalysisError(message) from exc  # a real problem with the main model
            fallback_error = fallback_error or message  # a broken fallback: try the next one
    if cut_off:
        raise AICutOff(cut_off_message(max_tokens, picked=chosen_model.get() is not None))
    if waits:
        soonest = min(waits, key=lambda w: w["seconds"])
        raise AIRateLimited(rate_limit_message(soonest), soonest)
    raise AnalysisError(fallback_error or "The AI did not answer. Try again.")


_DURATION = re.compile(r"try again in\s+((?:\d+(?:\.\d+)?(?:h|ms|m|s))+)", re.I)
_DURATION_PART = re.compile(r"(\d+(?:\.\d+)?)(h|ms|m|s)")


def _seconds(text: str) -> float:
    unit = {"h": 3600, "m": 60, "s": 1, "ms": 0.001}
    return sum(float(n) * unit[u] for n, u in _DURATION_PART.findall(text))


def ai_wait_info(exc: Exception) -> dict | None:
    """For a Groq rate-limit error: how long to wait, and which limit was hit."""
    status = getattr(exc, "status_code", None)
    detail = str(getattr(exc, "message", "") or exc)
    if status != 429 and not (status == 413 and "per minute" in detail.lower()):
        return None
    seconds = None
    match = _DURATION.search(detail)
    if match:
        seconds = _seconds(match.group(1))
    if seconds is None:
        headers = getattr(getattr(exc, "response", None), "headers", None) or {}
        try:
            seconds = float(headers.get("retry-after"))
        except (TypeError, ValueError):
            seconds = 60.0
    lowered = detail.lower()
    scope = "day" if ("per day" in lowered or "(tpd)" in lowered or "(rpd)" in lowered) else "minute"
    seconds = max(1, int(seconds + 0.999))
    return {
        "seconds": seconds,
        "scope": scope,
        "until": datetime.fromtimestamp(time.time() + seconds, timezone.utc).isoformat(),
    }


# While Groq says to wait, skip calling it: the answer would be the same error,
# and every refused request can push the reset further away.
_ai_paused: dict = {}  # provider id -> (until timestamp, scope)


def note_ai_wait(provider_id: str, wait: dict) -> None:
    _ai_paused[provider_id] = (time.time() + wait["seconds"], wait["scope"])


def paused_wait(provider_id: str) -> dict | None:
    until, scope = _ai_paused.get(provider_id, (0.0, "minute"))
    left = until - time.time()
    if left <= 0:
        return None
    return {"seconds": max(1, int(left + 0.999)), "scope": scope,
            "until": datetime.fromtimestamp(until, timezone.utc).isoformat()}


def current_ai_wait() -> dict | None:
    """The soonest wait, but only when every model in the chain is rate limited."""
    chain = ai_providers()
    waits = [paused_wait(p.id) for p in chain]
    if not chain or not all(waits):
        return None
    return min(waits, key=lambda w: w["seconds"])


def rate_limit_message(wait: dict) -> str:
    minutes, secs = divmod(wait["seconds"], 60)
    hours, minutes = divmod(minutes, 60)
    when = (f"{hours} h {minutes} min" if hours else f"{minutes} min {secs} s" if minutes else f"{secs} s")
    limit = "Today's free AI quota is" if wait["scope"] == "day" else "The free AI limit for this minute is"
    return f"{limit} used up. The AI will be ready again in about {when}."


def explain_ai_error(exc: Exception, model: str, key: str = "", provider: str = "Groq") -> str:
    """Turn an SDK error into a message a user can act on, never including the key."""
    name = type(exc).__name__
    status = getattr(exc, "status_code", None)
    detail = str(getattr(exc, "message", "") or exc)
    if key:
        detail = detail.replace(key, "[redacted]")
    detail = re.sub(r"gsk_[A-Za-z0-9]{8,}", "[redacted]", detail)
    detail = re.sub(r"org_[A-Za-z0-9]+", "[your organisation]", detail)[:300]
    advice = {
        401: "Groq rejected the API key. Create a new key at console.groq.com/keys and update GROQ_API_KEY.",
        403: "This key is not allowed to use that model. Check your Groq account and the model name.",
        404: f"Groq has no model called '{model}'. Set GROQ_MODEL to an id from console.groq.com/docs/models, or remove it to use {DEFAULT_MODEL}.",
        413: "The request was too large for this model or for your Groq plan's per-minute token limit. Try again in a minute, or send less code.",
        429: "Groq's rate limit or daily quota was reached. Wait a minute and try again.",
    }.get(status)
    if provider != "Groq":
        advice = {
            401: "Ollama rejected the key. Check OLLAMA_API_KEY (ollama.com/settings/keys).",
            404: f"Ollama has no model called '{model}'. Check OLLAMA_MODEL, or run 'ollama pull {model}'.",
        }.get(status)
    if advice is None and name in ("APIConnectionError", "APITimeoutError"):
        advice = f"Could not reach {provider}. Check the server's internet connection and try again."
    if advice is None:
        advice = "Check the key, model name, quota and connection."
    return f"The AI request failed ({name}{f', HTTP {status}' if status else ''}). {advice}\n{provider} said: {detail}"


def check_ai() -> int:
    """Verify the Groq key and model without analysing a repository."""
    key, model = groq_key(), model_name()
    if not key:
        print("GROQ_API_KEY is not set. Put it in .env (see .env.example) or your environment.")
        return 1
    print(f"Key found (ends …{key[-4:]}). Model: {model}")
    try:
        client = groq_client(key)
        available = sorted(m.id for m in client.models.list().data)
    except Exception as exc:
        print(explain_ai_error(exc, model, key))
        return 1
    if model not in available:
        print(f"The key works, but Groq has no model '{model}'. Available models:")
        for name in available:
            print("  ", name)
        return 1
    try:
        reply = client.chat.completions.create(
            model=model, messages=[{"role": "user", "content": "Reply with the word OK."}],
            max_completion_tokens=200)
        print("Test reply:", (reply.choices[0].message.content or "").strip()[:80] or "(empty)")
    except Exception as exc:
        print(explain_ai_error(exc, model, key))
        return 1
    print("AI review is ready.")
    print("Models tried in order:", " -> ".join(p.label for p in all_ai_providers()))
    return 0
