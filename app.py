"""Web app: a page with a form, and a JSON API that runs the analyser.

Run locally:  uvicorn app:app --reload
"""
from __future__ import annotations

import secrets
from pathlib import Path
from typing import Optional   # pydantic models need it on Python 3.9
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import ai
import config as settings
import fixer
import github_pr
import usage
from store import ExpiringStore, LRUCache, RateLimiter
from analyser import analyze_repository
from errors import AIRateLimited, AnalysisError
from github_api import LIST_KINDS, MAX_PAGE, list_page, repository_name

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

_limits = RateLimiter(window=60)
_cache = LRUCache(ttl=CACHE_SECONDS, max_items=500)
_proposals = ExpiringStore(ttl=PROPOSAL_SECONDS, max_items=500)    # id -> proposal
_sessions = ExpiringStore(ttl=SESSION_SECONDS)                     # session id -> {"token", "user"}
_oauth_states = ExpiringStore(ttl=600)                             # state -> path to return to


class FixRequest(BaseModel):
    repository: str = Field(..., min_length=3, max_length=200)
    model: Optional[str] = Field(None, max_length=200)   # a model id from /api/config, or "auto"


class PullRequestRequest(BaseModel):
    finding_ids: list[str] = Field(..., min_length=1, max_length=fixer.MAX_FINDINGS)
    title: Optional[str] = Field(None, max_length=120)


class AnalyzeRequest(BaseModel):
    repository: str = Field(..., min_length=3, max_length=200)
    use_ai: bool = True
    include_samples: bool = True
    model: Optional[str] = Field(None, max_length=200)   # a model id from /api/config, or "auto"


def client_ip(request: Request) -> str:
    """The visitor's address, for rate limits.

    Proxies append to X-Forwarded-For, so its *last* TRUSTED_PROXY_HOPS entries were written by
    proxies we trust; anything before them came from the client and could be made up.
    """
    hops = settings.get_int("TRUSTED_PROXY_HOPS")
    forwarded = [part.strip() for part in request.headers.get("x-forwarded-for", "").split(",") if part.strip()]
    if hops > 0 and forwarded:
        return forwarded[-min(hops, len(forwarded))]
    return request.client.host if request.client else "unknown"


LIMIT_NAMES = {"analyze": "analyses", "list": "page loads", "fixes": "AI fix reviews", "pr": "pull requests"}


def check_rate_limit(request: Request, bucket: str, limit: int) -> None:
    if not _limits.hit((bucket, client_ip(request)), limit):
        raise HTTPException(429, f"The limit is {limit} {LIMIT_NAMES[bucket]} per minute. Wait a moment.")


def parse_repository(value: str) -> str:
    try:
        return repository_name(value)
    except AnalysisError as exc:
        raise HTTPException(400, str(exc)) from exc


def pick_model(model_id: str | None) -> None:
    try:
        ai.choose_model(model_id)
    except AnalysisError as exc:
        raise HTTPException(400, str(exc)) from exc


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
        return HTMLResponse("<h1>Frontend not built</h1>"
                            "<p>Run <code>cd frontend && npm install && npm run build</code>.</p>", status_code=503)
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
    """Tell the page what this server offers, without exposing any key."""
    chain = ai.all_ai_providers()
    return {
        "ai_available": bool(chain),
        "model": ai.model_name(),
        "fallback_models": [p.label for p in chain[1:]],
        # What the model picker offers, besides "Auto" (the whole chain, in this order).
        "models": [{"id": p.id, "label": p.label, "provider": p.name, "role": usage.role(i),
                    "paused": ai.paused_wait(p.id)} for i, p in enumerate(chain)],
        "rate_limit_per_minute": RATE_LIMIT,
        "cache_minutes": CACHE_SECONDS // 60,
        "fixes_available": bool(chain),
        "github_sign_in_available": github_pr.oauth_configured(),
    }


@app.post("/api/analyze")
def analyze(body: AnalyzeRequest, request: Request):
    # A plain `def` runs in FastAPI's thread pool, so slow GitHub/Groq calls
    # do not block other requests.
    repo = parse_repository(body.repository)
    pick_model(body.model if body.use_ai else None)
    picked = ai.chosen_model.get() if body.use_ai else None
    key = ("report", repo.lower(), body.use_ai, body.include_samples, picked)
    cached = _cache.get(key)
    if cached:
        return {**cached, "cached": True}

    check_rate_limit(request, "analyze", RATE_LIMIT)
    signed_in_as(request)
    try:
        report = analyze_repository(repo, use_ai=body.use_ai, include_samples=body.include_samples)
    except AnalysisError as exc:
        raise HTTPException(502, str(exc)) from exc

    if report["ai_ok"] or not body.use_ai:   # a failed review is worth retrying, not caching
        _cache.put(key, report)
    for kind, listing in report["activity"].items():
        if "error" not in listing:
            _cache.put(("list", repo.lower(), kind, 1), listing)
    return {**report, "cached": False}


@app.get("/api/list")
def list_items(request: Request,
               repository: str = Query(..., min_length=3, max_length=200),
               kind: str = Query(..., description="issues, pull_requests, workflows or contributors"),
               page: int = Query(1, ge=1, le=MAX_PAGE)):
    """One page of a repository's open issues, open pull requests, workflows or contributors."""
    if kind not in LIST_KINDS:
        raise HTTPException(400, f"kind must be one of: {', '.join(LIST_KINDS)}")
    repo = parse_repository(repository)
    key = ("list", repo.lower(), kind, page)
    cached = _cache.get(key)
    if cached:
        return cached
    check_rate_limit(request, "list", LIST_RATE_LIMIT)
    try:
        result = list_page(repo, kind, page)
    except AnalysisError as exc:
        raise HTTPException(502, str(exc)) from exc
    _cache.put(key, result)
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


def safe_next(value: str | None) -> str:
    """Only allow redirects back into this site."""
    parsed = urlparse(value or "/")
    if parsed.scheme or parsed.netloc or not (value or "/").startswith("/") or (value or "").startswith("//"):
        return "/"
    return value or "/"


def current_session(request: Request) -> dict | None:
    sid = request.cookies.get(SESSION_COOKIE)
    return _sessions.get(sid) if sid else None


def signed_in_as(request: Request) -> str | None:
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
    _oauth_states.put(state, safe_next(next))
    return RedirectResponse(github_pr.authorize_url(state, callback_url(request)), status_code=302)


@app.get("/auth/callback", include_in_schema=False)
def auth_callback(request: Request, code: str = "", state: str = ""):
    next_path = _oauth_states.pop(state) if state else None
    if not next_path or not code:
        return RedirectResponse("/?signin=failed", status_code=302)
    try:
        token = github_pr.exchange_code(code, callback_url(request))
        user = github_pr.get_user(token)
    except AnalysisError:
        return RedirectResponse("/?signin=failed", status_code=302)

    sid = secrets.token_urlsafe(32)
    _sessions.put(sid, {"token": token, "user": user})
    response = RedirectResponse(next_path, status_code=302)
    response.set_cookie(SESSION_COOKIE, sid, max_age=SESSION_SECONDS, httponly=True,
                        secure=is_https(request), samesite="lax", path="/")
    return response


@app.post("/auth/logout", include_in_schema=False)
def auth_logout(request: Request):
    require_same_site(request)
    _sessions.pop(request.cookies.get(SESSION_COOKIE, ""))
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
    return usage.snapshot(ai.all_ai_providers(), login, paused=ai.paused_wait)


# ---------- AI fixes and pull requests ----------

def get_proposal(proposal_id: str) -> dict:
    proposal = _proposals.get(proposal_id)
    if not proposal:
        raise HTTPException(404, "These fixes have expired or the server restarted. Generate them again.")
    return proposal


def chosen_changes(proposal: dict, finding_ids: list, nothing: str) -> tuple[dict, list, list]:
    changes, applied, skipped = fixer.build_changes(proposal, finding_ids)
    if not changes:
        reasons = "; ".join(reason for _, reason in skipped) or "Select at least one fix that can be applied."
        raise HTTPException(400, f"{nothing} {reasons}")
    return changes, applied, skipped


@app.post("/api/fixes")
def create_fixes(body: FixRequest, request: Request):
    """Review the main source files with AI and propose fixes. Nothing is written to GitHub."""
    repo = parse_repository(body.repository)
    if not ai.all_ai_providers():
        raise HTTPException(503, "AI fixes need GROQ_API_KEY on the server.")
    pick_model(body.model)
    check_rate_limit(request, "fixes", FIX_RATE_LIMIT)
    signed_in_as(request)
    try:
        proposal = fixer.generate_fixes(repo)
    except AIRateLimited as exc:
        raise HTTPException(429, {"message": str(exc), "wait": exc.wait},
                            headers={"Retry-After": str(exc.wait["seconds"])}) from exc
    except AnalysisError as exc:
        raise HTTPException(502, str(exc)) from exc
    _proposals.put(proposal["id"], proposal)
    return fixer.public_view(proposal)


@app.get("/api/fixes/{proposal_id}")
def read_fixes(proposal_id: str):
    return fixer.public_view(get_proposal(proposal_id))


class PatchRequest(BaseModel):
    finding_ids: list[str] = Field(..., min_length=1, max_length=fixer.MAX_FINDINGS)


@app.post("/api/fixes/{proposal_id}/patch")
def download_patch(proposal_id: str, body: PatchRequest):
    """The chosen fixes as a .patch file. Needs no sign-in: nothing is written to GitHub."""
    proposal = get_proposal(proposal_id)
    changes, _, _ = chosen_changes(proposal, body.finding_ids, "Nothing to download.")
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
    check_rate_limit(request, "pr", PR_RATE_LIMIT)
    changes, applied, skipped = chosen_changes(proposal, body.finding_ids, "Nothing to commit.")
    message, title, pr_body = fixer.pull_request_text(proposal, applied, body.title or "")
    try:
        result = github_pr.open_pull_request(session["token"], proposal, changes, message, title, pr_body)
    except AnalysisError as exc:
        if getattr(exc, "status", None) == 401:   # the GitHub token was revoked: sign out here too
            _sessions.pop(request.cookies.get(SESSION_COOKIE, ""))
        raise HTTPException(502, str(exc)) from exc
    return {
        **result,
        "title": title,
        "applied": [f["id"] for f in applied],
        "skipped": [{"id": fid, "reason": reason} for fid, reason in skipped],
        "files_changed": sorted(changes),
    }
