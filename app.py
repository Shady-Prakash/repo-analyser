"""Web app: a page with a form, and a JSON API that runs the analyser.

Run locally:  uvicorn app:app --reload
"""
from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from analyser import AnalysisError, analyze_repository, groq_key, model_name, repository_name

STATIC_DIR = Path(__file__).parent / "static"
RATE_LIMIT = int(os.getenv("RATE_LIMIT_PER_MINUTE", "5"))
CACHE_SECONDS = int(os.getenv("CACHE_SECONDS", "600"))

app = FastAPI(title="GitHub Repository Analyser", docs_url="/api/docs", redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

_lock = threading.Lock()
_hits: dict[str, deque] = defaultdict(deque)
_cache: dict[tuple, tuple[float, dict]] = {}


class AnalyzeRequest(BaseModel):
    repository: str = Field(..., min_length=3, max_length=200)
    use_ai: bool = True
    include_samples: bool = True


def client_ip(request: Request) -> str:
    # Render and most hosts put the real client first in X-Forwarded-For.
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def check_rate_limit(ip: str) -> None:
    now = time.monotonic()
    with _lock:
        hits = _hits[ip]
        while hits and now - hits[0] > 60:
            hits.popleft()
        if len(hits) >= RATE_LIMIT:
            raise HTTPException(429, f"Limit is {RATE_LIMIT} analyses per minute. Wait a moment.")
        hits.append(now)


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"status": "ok"}


@app.get("/api/config")
def config():
    """Tell the page whether the AI review is available, without exposing the key."""
    return {
        "ai_available": bool(groq_key()),
        "model": model_name(),
        "rate_limit_per_minute": RATE_LIMIT,
        "cache_minutes": CACHE_SECONDS // 60,
    }


@app.post("/api/analyze")
def analyze(body: AnalyzeRequest, request: Request):
    # A plain `def` runs in FastAPI's thread pool, so slow GitHub/Groq calls
    # do not block other requests.
    try:
        repo = repository_name(body.repository)
    except AnalysisError as exc:
        raise HTTPException(400, str(exc)) from exc

    key = (repo.lower(), body.use_ai, body.include_samples)
    with _lock:
        cached = _cache.get(key)
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        return {**cached[1], "cached": True}

    check_rate_limit(client_ip(request))
    try:
        report = analyze_repository(repo, use_ai=body.use_ai,
                                    include_samples=body.include_samples)
    except AnalysisError as exc:
        raise HTTPException(502, str(exc)) from exc

    if report["ai_ok"] or not body.use_ai:
        with _lock:
            if len(_cache) > 200:
                _cache.clear()
            _cache[key] = (time.monotonic(), report)
    return {**report, "cached": False}
