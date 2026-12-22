"""Web app: a page with a form, and a JSON API that runs the analyser.

Run locally:  uvicorn app:app --reload
"""
from __future__ import annotations

import secrets
import threading
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import analyser
import config as settings
import fixer
import github_pr
import usage
from analyser import (LIST_KINDS, MAX_PAGE, AnalysisError, analyze_repository,
                      list_page, model_name, repository_name)

STATIC_DIR = Path(__file__).parent / "static"
RATE_LIMIT = settings.get_int("RATE_LIMIT_PER_MINUTE")
LIST_RATE_LIMIT = settings.get_int("LIST_RATE_LIMIT_PER_MINUTE")
CACHE_SECONDS = settings.get_int("CACHE_SECONDS")
FIX_RATE_LIMIT = settings.get_int("FIX_RATE_LIMIT_PER_MINUTE")
PR_RATE_LIMIT = settings.get_int("PR_RATE_LIMIT_PER_MINUTE")
PROPOSAL_SECONDS = 60 * 60       # how long generated fixes can be turned into a PR
SESSION_SECONDS = 8 * 60 * 60    # how long a GitHub sign-in lasts
SESSION_COOKIE = "ra_session"

app = FastAPI(title="GitHub Repository Analyser", docs_url="/api/docs", redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

_lock = threading.Lock()
_hits: dict[tuple, deque] = defaultdict(deque)
_cache: dict[tuple, tuple[float, dict]] = {}
_proposals: dict[str, dict] = {}
_sessions: dict[str, dict] = {}       # session id -> {"token", "user", "expires"}
_oauth_states: dict[str, tuple] = {}  # state -> (next path, expires)


class FixRequest(BaseModel):
    repository: str = Field(..., min_length=3, max_length=200)
    model: Optional[str] = Field(None, max_length=200)   # a model id from /api/config, or "auto"


class PullRequestRequest(BaseModel):
    finding_ids: List[str] = Field(..., min_length=1, max_length=fixer.MAX_FINDINGS)
    title: Optional[str] = Field(None, max_length=120)


class AnalyzeRequest(BaseModel):
    repository: str = Field(..., min_length=3, max_length=200)
    use_ai: bool = True
    include_samples: bool = True
    model: Optional[str] = Field(None, max_length=200)   # a model id from /api/config, or "auto"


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


APP_DIR = STATIC_DIR / "app"   # the React build (npm run build in frontend/)


@app.middleware("http")
async def cache_headers(request: Request, call_next):
    response = await call_next(request)
    # Built files have a content hash in their name, so browsers can keep them for good.
    if request.url.path.startswith("/static/app/assets/") and response.status_code == 200:
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return response


def page() -> HTMLResponse:
    index_file = APP_DIR / "index.html"
    if not index_file.exists():
        return HTMLResponse("<h1>Frontend not built</h1><p>Run <code>cd frontend && npm install && npm run build</code>.</p>",
                            status_code=503)
    # no-cache: always check for a new build, whose asset names change with their content.
    return HTMLResponse(index_file.read_text(encoding="utf-8"), headers={"Cache-Control": "no-cache"})


@app.get("/", include_in_schema=False)
def index():
    return page()


@app.get("/settings", include_in_schema=False)
@app.get("/settings/{section}", include_in_schema=False)
def settings_page(section: str = ""):
    return page()


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"status": "ok"}


@app.get("/api/config")
def config():
    """Tell the page whether the AI review is available, without exposing the key."""
    return {
        "ai_available": bool(analyser.ai_providers()),
        "model": model_name(),
        "fallback_models": [p.label for p in analyser.ai_providers()[1:]],
        # What the model picker offers, besides "Auto" (the whole chain, in this order).
        "models": [{"id": p.id, "label": p.label, "provider": p.name,
                    "role": usage.ROLES[min(i, 2)],
                    "paused": analyser._paused_wait(p.id)}
                   for i, p in enumerate(analyser.all_ai_providers())],
        "rate_limit_per_minute": RATE_LIMIT,
        "cache_minutes": CACHE_SECONDS // 60,
        "fixes_available": bool(analyser.ai_providers()),
        "github_sign_in_available": github_pr.oauth_configured(),
    }


@app.post("/api/analyze")
def analyze(body: AnalyzeRequest, request: Request):
    # A plain `def` runs in FastAPI's thread pool, so slow GitHub/Groq calls
    # do not block other requests.
    try:
        repo = repository_name(body.repository)
    except AnalysisError as exc:
        raise HTTPException(400, str(exc)) from exc

    try:
        analyser.choose_model(body.model if body.use_ai else None)
    except AnalysisError as exc:
        raise HTTPException(400, str(exc)) from exc
    picked = analyser.chosen_model.get() if body.use_ai else None
    key = ("report", repo.lower(), body.use_ai, body.include_samples, picked)
    cached = cache_get(key)
    if cached:
        return {**cached, "cached": True}

    check_rate_limit(client_ip(request))
    try:
        signed_in_as(request)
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


# ---------- GitHub sign-in ----------

def is_https(request: Request) -> bool:
    return request.headers.get("x-forwarded-proto", request.url.scheme) == "https"


def callback_url(request: Request) -> str:
    base = settings.get("PUBLIC_URL").rstrip("/")
    if not base:
        host = request.headers.get("host", "127.0.0.1:8000")
        base = f"{'https' if is_https(request) else 'http'}://{host}"
    return f"{base}/auth/callback"


def safe_next(value: Optional[str]) -> str:
    """Only allow redirects back into this site."""
    parsed = urlparse(value or "/")
    if parsed.scheme or parsed.netloc or not (value or "/").startswith("/") or (value or "").startswith("//"):
        return "/"
    return value or "/"


def current_session(request: Request) -> Optional[dict]:
    sid = request.cookies.get(SESSION_COOKIE)
    if not sid:
        return None
    with _lock:
        session = _sessions.get(sid)
        if session and session["expires"] < time.time():
            _sessions.pop(sid, None)
            session = None
    return session


def signed_in_as(request: Request) -> Optional[str]:
    """Credit this request's AI usage to the signed-in user, if any."""
    session = current_session(request)
    login = (session or {}).get("user", {}).get("login")
    usage.current_user.set(login)
    return login


def require_same_site(request: Request) -> None:
    # Cookie-authenticated writes must come from our own page's fetch() calls.
    if request.headers.get("x-requested-with") != "repo-analyser":
        raise HTTPException(403, "Request blocked.")


@app.get("/auth/login", include_in_schema=False)
def auth_login(request: Request, next: str = "/"):
    if not github_pr.oauth_configured():
        raise HTTPException(503, "GitHub sign-in is not set up on this server.")
    state = secrets.token_urlsafe(24)
    with _lock:
        now = time.time()
        for key in [k for k, (_, exp) in _oauth_states.items() if exp < now]:
            _oauth_states.pop(key, None)
        _oauth_states[state] = (safe_next(next), now + 600)
    return RedirectResponse(github_pr.authorize_url(state, callback_url(request)), status_code=302)


@app.get("/auth/callback", include_in_schema=False)
def auth_callback(request: Request, code: str = "", state: str = ""):
    with _lock:
        saved = _oauth_states.pop(state, None)
    if not saved or saved[1] < time.time() or not code:
        return RedirectResponse("/?signin=failed", status_code=302)
    try:
        token = github_pr.exchange_code(code, callback_url(request))
        user = github_pr.get_user(token)
    except AnalysisError:
        return RedirectResponse("/?signin=failed", status_code=302)

    sid = secrets.token_urlsafe(32)
    with _lock:
        _sessions[sid] = {"token": token, "user": user, "expires": time.time() + SESSION_SECONDS}
    response = RedirectResponse(saved[0], status_code=302)
    response.set_cookie(SESSION_COOKIE, sid, max_age=SESSION_SECONDS, httponly=True,
                        secure=is_https(request), samesite="lax", path="/")
    return response


@app.post("/auth/logout", include_in_schema=False)
def auth_logout(request: Request):
    require_same_site(request)
    sid = request.cookies.get(SESSION_COOKIE)
    with _lock:
        _sessions.pop(sid or "", None)
    response = HTMLResponse("", status_code=204)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@app.get("/api/me")
def me(request: Request):
    session = current_session(request)
    return {
        "signed_in": bool(session),
        "user": session["user"] if session else None,
        "sign_in_available": github_pr.oauth_configured(),
    }


@app.get("/api/usage")
def ai_usage(request: Request):
    """Token usage and limits for every AI model, for signed-in users."""
    session = current_session(request)
    if not session:
        raise HTTPException(401, "Sign in with GitHub to see AI usage.")
    login = session["user"].get("login")
    return usage.snapshot(analyser.all_ai_providers(), login, paused=analyser._paused_wait)


# ---------- AI fixes and pull requests ----------

def store_proposal(proposal: dict) -> None:
    with _lock:
        now = time.time()
        for key in [k for k, v in _proposals.items() if now - v["created"] > PROPOSAL_SECONDS]:
            _proposals.pop(key, None)
        _proposals[proposal["id"]] = proposal


def get_proposal(proposal_id: str) -> dict:
    with _lock:
        proposal = _proposals.get(proposal_id)
    if not proposal or time.time() - proposal["created"] > PROPOSAL_SECONDS:
        raise HTTPException(404, "These fixes have expired or the server restarted. Generate them again.")
    return proposal


@app.post("/api/fixes")
def create_fixes(body: FixRequest, request: Request):
    """Review the main source files with AI and propose fixes. Nothing is written to GitHub."""
    try:
        repo = repository_name(body.repository)
    except AnalysisError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not analyser.ai_providers():
        raise HTTPException(503, "AI fixes need GROQ_API_KEY on the server.")
    try:
        analyser.choose_model(body.model)
    except AnalysisError as exc:
        raise HTTPException(400, str(exc)) from exc
    check_rate_limit(client_ip(request), "fixes", FIX_RATE_LIMIT)
    try:
        signed_in_as(request)
        proposal = fixer.generate_fixes(repo)
    except analyser.AIRateLimited as exc:
        raise HTTPException(429, {"message": str(exc), "wait": exc.wait},
                            headers={"Retry-After": str(exc.wait["seconds"])}) from exc
    except AnalysisError as exc:
        raise HTTPException(502, str(exc)) from exc
    store_proposal(proposal)
    return fixer.public_view(proposal)


@app.get("/api/fixes/{proposal_id}")
def read_fixes(proposal_id: str):
    return fixer.public_view(get_proposal(proposal_id))


class PatchRequest(BaseModel):
    finding_ids: List[str] = Field(..., min_length=1, max_length=fixer.MAX_FINDINGS)


@app.post("/api/fixes/{proposal_id}/patch")
def download_patch(proposal_id: str, body: PatchRequest):
    """The chosen fixes as a .patch file. Needs no sign-in: nothing is written to GitHub."""
    proposal = get_proposal(proposal_id)
    changes, _, skipped = fixer.build_changes(proposal, body.finding_ids)
    if not changes:
        reasons = "; ".join(reason for _, reason in skipped) or "Select at least one fix that can be applied."
        raise HTTPException(400, f"Nothing to download. {reasons}")
    name = proposal["repository"].replace("/", "__") + "-fixes.patch"
    return PlainTextResponse(fixer.make_patch(proposal, changes), media_type="text/x-diff",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.post("/api/fixes/{proposal_id}/pull-request")
def create_pull_request(proposal_id: str, body: PullRequestRequest, request: Request):
    """Commit the chosen fixes to a new branch and open a PR from the signed-in user's account."""
    require_same_site(request)
    session = current_session(request)
    if not session:
        raise HTTPException(401, "Sign in with GitHub to open a pull request.")
    proposal = get_proposal(proposal_id)
    if proposal.get("pull_requests_enabled") is False:   # known before forking anything
        raise HTTPException(409, f"{proposal['repository']} doesn't accept pull requests on GitHub: its "
                                 "maintainers turned them off. Download the fixes as a patch instead.")
    check_rate_limit(client_ip(request), "pr", PR_RATE_LIMIT)

    changes, applied, skipped = fixer.build_changes(proposal, body.finding_ids)
    if not changes:
        reasons = "; ".join(reason for _, reason in skipped) or "Select at least one fix that can be applied."
        raise HTTPException(400, f"Nothing to commit. {reasons}")
    message, title, pr_body = fixer.pull_request_text(proposal, applied, body.title or "")
    try:
        result = github_pr.open_pull_request(session["token"], proposal, changes, message, title, pr_body)
    except AnalysisError as exc:
        if getattr(exc, "status", None) == 401:
            with _lock:
                _sessions.pop(request.cookies.get(SESSION_COOKIE, ""), None)
        raise HTTPException(502, str(exc)) from exc
    return {
        **result,
        "title": title,
        "applied": [f["id"] for f in applied],
        "skipped": [{"id": fid, "reason": reason} for fid, reason in skipped],
        "files_changed": sorted(changes),
    }
