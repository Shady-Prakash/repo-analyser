"""Web app: a page with a form, and a JSON API that runs the analyser.

Run locally:  uvicorn app:app --reload
"""
from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from analyser import (LIST_KINDS, MAX_PAGE, AnalysisError, analyze_repository, groq_key,
                      list_page, model_name, repository_name)

STATIC_DIR = Path(__file__).parent / "static"
RATE_LIMIT = int(os.getenv("RATE_LIMIT_PER_MINUTE", "5"))
LIST_RATE_LIMIT = int(os.getenv("LIST_RATE_LIMIT_PER_MINUTE", "40"))
CACHE_SECONDS = int(os.getenv("CACHE_SECONDS", "600"))

app = FastAPI(title="GitHub Repository Analyser", docs_url="/api/docs", redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

_lock = threading.Lock()
_hits: dict[tuple, deque] = defaultdict(deque)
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


def check_rate_limit(ip: str, bucket: str = "analyze", limit: int = 0) -> None:
    limit = limit or RATE_LIMIT
    now = time.monotonic()
    with _lock:
        hits = _hits[(bucket, ip)]
        while hits and now - hits[0] > 60:
            hits.popleft()
        if len(hits) >= limit:
            what = "analyses" if bucket == "analyze" else "page loads"
            raise HTTPException(429, f"Limit is {limit} {what} per minute. Wait a moment.")
        hits.append(now)


def cache_get(key: tuple):
    with _lock:
        cached = _cache.get(key)
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        return cached[1]
    return None


def cache_put(key: tuple, value: dict) -> None:
    with _lock:
        if len(_cache) > 500:
            _cache.clear()
        _cache[key] = (time.monotonic(), value)


def asset_version() -> str:
    """Changes whenever a static file changes, so browsers never run stale JS or CSS."""
    stamps = [int(f.stat().st_mtime) for f in STATIC_DIR.iterdir() if f.is_file()]
    return format(max(stamps, default=0), "x")


@app.get("/", include_in_schema=False)
def index():
    version = asset_version()
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    html = html.replace('/static/app.js"', f'/static/app.js?v={version}"')
    html = html.replace('/static/style.css"', f'/static/style.css?v={version}"')
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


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

    key = ("report", repo.lower(), body.use_ai, body.include_samples)
    cached = cache_get(key)
    if cached:
        return {**cached, "cached": True}

    check_rate_limit(client_ip(request))
    try:
        report = analyze_repository(repo, use_ai=body.use_ai,
                                    include_samples=body.include_samples)
    except AnalysisError as exc:
        raise HTTPException(502, str(exc)) from exc

    if report["ai_ok"] or not body.use_ai:
        cache_put(key, report)
    for kind, listing in report["activity"].items():
        if "error" not in listing:
            cache_put(("list", repo.lower(), kind, 1), listing)
    return {**report, "cached": False}


@app.get("/api/list")
def list_items(request: Request,
               repository: str = Query(..., min_length=3, max_length=200),
               kind: str = Query(..., description="issues, pull_requests, workflows or contributors"),
               page: int = Query(1, ge=1, le=MAX_PAGE)):
    """One page of a repository's open issues, open pull requests, workflows or contributors."""
    if kind not in LIST_KINDS:
        raise HTTPException(400, f"kind must be one of: {', '.join(LIST_KINDS)}")
    try:
        repo = repository_name(repository)
    except AnalysisError as exc:
        raise HTTPException(400, str(exc)) from exc

    key = ("list", repo.lower(), kind, page)
    cached = cache_get(key)
    if cached:
        return cached
    check_rate_limit(client_ip(request), "list", LIST_RATE_LIMIT)
    try:
        result = list_page(repo, kind, page)
    except AnalysisError as exc:
        raise HTTPException(502, str(exc)) from exc
    cache_put(key, result)
    return result
