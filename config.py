"""Every setting the app reads, in one place.

Values come from, in order:
  1. the process environment (Render's Environment settings, or `export` in a shell);
  2. the project's .env file, re-read whenever it changes, so edits apply without a restart;
  3. the defaults below.

Nothing else in the project hard-codes a model name or a service address.
"""
from __future__ import annotations

import os
from pathlib import Path

ENV_FILE = Path(__file__).with_name(".env")

DEFAULTS = {
    # AI: Groq first, then a second Groq model, then Ollama (see README, "automatic fallback")
    "GROQ_MODEL": "openai/gpt-oss-120b",
    "GROQ_FALLBACK_MODEL": "openai/gpt-oss-20b",
    "GROQ_BASE_URL": "https://api.groq.com/openai/v1",
    "OLLAMA_BASE_URL": "",                       # e.g. http://localhost:11434
    "OLLAMA_CLOUD_URL": "https://ollama.com/v1",  # used when only OLLAMA_API_KEY is set
    "OLLAMA_MODEL": "",                          # empty: the cloud or local default below
    "OLLAMA_CLOUD_MODEL": "gpt-oss:120b",
    "OLLAMA_LOCAL_MODEL": "gpt-oss:20b",
    # GitHub
    "GITHUB_API_URL": "https://api.github.com/",
    "GITHUB_URL": "https://github.com",
    # This site's public address, for the GitHub sign-in callback. Empty: taken from the request.
    "PUBLIC_URL": "",
    # Limits
    "RATE_LIMIT_PER_MINUTE": "5",
    "LIST_RATE_LIMIT_PER_MINUTE": "40",
    "FIX_RATE_LIMIT_PER_MINUTE": "3",
    "PR_RATE_LIMIT_PER_MINUTE": "3",
    "CACHE_SECONDS": "600",
    "FIX_MAX_FILES": "4",
    "FIX_MAX_FILE_BYTES": "8000",
    "FIX_MAX_TOTAL_BYTES": "11000",
    "FIX_MAX_OUTPUT_TOKENS": "3200",
}

_file_cache: dict = {"mtime": None, "values": {}}


def _file_values() -> dict:
    try:
        mtime = ENV_FILE.stat().st_mtime
    except OSError:
        return {}
    if _file_cache["mtime"] != mtime:
        try:
            from dotenv import dotenv_values
            values = dotenv_values(ENV_FILE, interpolate=False)
        except ImportError:
            values = {}
        _file_cache.update(mtime=mtime, values={k: v for k, v in values.items() if v is not None})
    return _file_cache["values"]


def get(name: str, default: str | None = None) -> str:
    """A setting as text, with surrounding spaces and quotes removed ("" when unset)."""
    value = os.environ.get(name)
    if value is None:
        value = _file_values().get(name)
    if value is None or not value.strip():
        value = DEFAULTS.get(name, "") if default is None else default
    return value.strip().strip('"').strip("'")


def get_int(name: str) -> int:
    try:
        return int(get(name))
    except ValueError:
        return int(DEFAULTS[name])


def is_set(name: str) -> bool:
    """Whether the setting was given at all (even empty), in the environment or .env."""
    return name in os.environ or name in _file_values()
