import re

import pytest
from fastapi.testclient import TestClient

import app as app_module
from errors import AnalysisError

FAKE_REPORT = {
    "generated_utc": "2026-01-01T00:00:00+00:00",
    "facts": {"repository": "o/r"},
    "activity": {},
    "review": "ok",
    "ai_ok": True,
    "model": "test-model",
}


@pytest.fixture(autouse=True)
def reset_state():
    for store in (app_module._limits, app_module._cache, app_module._proposals,
                  app_module._sessions, app_module._oauth_states):
        store.clear()


@pytest.fixture
def client():
    return TestClient(app_module.app)


def test_health(client):
    assert client.get("/healthz").json() == {"status": "ok"}


def test_index_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Repo Analyser" in response.text


def test_bad_repository_is_400(client):
    response = client.post("/api/analyze", json={"repository": "not a repo"})
    assert response.status_code == 400


def test_success_then_cached(client, monkeypatch):
    calls = []

    def fake(repo, **kwargs):
        calls.append(repo)
        return FAKE_REPORT

    monkeypatch.setattr(app_module, "analyze_repository", fake)
    first = client.post("/api/analyze", json={"repository": "https://github.com/o/r"})
    second = client.post("/api/analyze", json={"repository": "o/r"})
    assert first.status_code == 200 and first.json()["cached"] is False
    assert second.json()["cached"] is True
    assert calls == ["o/r"]


def test_github_error_is_502(client, monkeypatch):
    def fail(repo, **kwargs):
        raise AnalysisError("GitHub HTTP 404. Not found.")

    monkeypatch.setattr(app_module, "analyze_repository", fail)
    response = client.post("/api/analyze", json={"repository": "o/missing"})
    assert response.status_code == 502
    assert "404" in response.json()["detail"]


def test_rate_limit(client, monkeypatch):
    monkeypatch.setattr(app_module, "analyze_repository",
                        lambda repo, **kw: {**FAKE_REPORT, "ai_ok": False})
    codes = [client.post("/api/analyze", json={"repository": f"o/r{i}"}).status_code
             for i in range(app_module.RATE_LIMIT + 1)]
    assert codes[-1] == 429
    assert all(code == 200 for code in codes[:-1])


def test_config_reports_ai_availability(client, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert client.get("/api/config").json()["ai_available"] is False
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    body = client.get("/api/config").json()
    assert body["ai_available"] is True
    assert "test-key" not in str(body)



def test_index_serves_the_react_build(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"
    assert '<div id="root">' in response.text
    asset = re.search(r'/static/app/assets/index-[\w-]+\.js', response.text).group(0)
    built = client.get(asset)
    assert built.status_code == 200
    assert "immutable" in built.headers["cache-control"]


def test_settings_pages_serve_the_app(client):
    for path in ("/settings", "/settings/usage", "/settings/account"):
        response = client.get(path)
        assert response.status_code == 200 and '<div id="root">' in response.text


def test_list_endpoint_pages_and_caches(client, monkeypatch):
    calls = []

    def fake(repo, kind, page):
        calls.append((repo, kind, page))
        return {"kind": kind, "items": [], "page": page, "per_page": 10,
                "total": 0, "total_pages": 1, "has_next": False}

    monkeypatch.setattr(app_module, "list_page", fake)
    first = client.get("/api/list", params={"repository": "o/r", "kind": "issues", "page": 2})
    second = client.get("/api/list", params={"repository": "https://github.com/o/r", "kind": "issues", "page": 2})
    assert first.status_code == 200 and first.json()["page"] == 2
    assert second.json() == first.json()
    assert calls == [("o/r", "issues", 2)]


def test_list_endpoint_rejects_bad_input(client):
    assert client.get("/api/list", params={"repository": "o/r", "kind": "stars"}).status_code == 400
    assert client.get("/api/list", params={"repository": "o/r", "kind": "issues", "page": 0}).status_code == 422
    assert client.get("/api/list", params={"repository": "nope", "kind": "issues"}).status_code == 400


# ---------- sign-in, AI fixes and pull requests ----------

import fixer  # noqa: E402
import github_pr  # noqa: E402

PROPOSAL = {
    "id": "abc", "created": 0, "repository": "o/r", "branch": "main", "base_sha": "deadbeef00",
    "model": "m", "summary": "s", "files_reviewed": ["app.py"], "modes": {"app.py": "100644"},
    "contents": {"app.py": "x = 1\n"},
    "findings": [{"id": "F1", "file": "app.py", "line": 1, "severity": "high", "category": "bug",
                  "title": "t", "detail": "d", "status": "ready", "reason": "", "diff": "-x = 1\n+x = 2\n",
                  "edits": [{"search": "x = 1", "replace": "x = 2"}]}],
}


@pytest.fixture
def signed_in(client):
    app_module._sessions["sid1"] = {"token": "tok", "user": {"login": "amy"}}
    client.cookies.set(app_module.SESSION_COOKIE, "sid1")
    yield client
    app_module._sessions.clear()
    app_module._proposals.clear()


def test_fixes_need_ai_key(client, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert client.post("/api/fixes", json={"repository": "o/r"}).status_code == 503


def test_fixes_hide_file_contents(client, monkeypatch):
    import time as _time
    monkeypatch.setenv("GROQ_API_KEY", "k")
    monkeypatch.setattr(fixer, "generate_fixes", lambda repo: {**PROPOSAL, "created": _time.time()})
    body = client.post("/api/fixes", json={"repository": "o/r"}).json()
    assert body["id"] == "abc" and "contents" not in body and "edits" not in body["findings"][0]
    assert client.get("/api/fixes/abc").json()["id"] == "abc"
    assert client.get("/api/fixes/nope").status_code == 404
    app_module._proposals.clear()


def test_pull_request_requires_sign_in_and_header(client):
    import time as _time
    app_module._proposals["abc"] = {**PROPOSAL, "created": _time.time()}
    headers = {"X-Requested-With": "repo-analyser"}
    assert client.post("/api/fixes/abc/pull-request", json={"finding_ids": ["F1"]}).status_code == 403
    assert client.post("/api/fixes/abc/pull-request", json={"finding_ids": ["F1"]},
                       headers=headers).status_code == 401
    app_module._proposals.clear()


def test_pull_request_opens_with_server_side_changes(signed_in, monkeypatch):
    import time as _time
    app_module._proposals["abc"] = {**PROPOSAL, "created": _time.time()}
    seen = {}

    def fake_open(token, proposal, changes, message, title, body):
        seen.update(token=token, changes=changes, title=title)
        return {"url": "https://github.com/o/r/pull/1", "number": 1, "branch": "b",
                "head_repository": "o/r", "forked": False, "commit": "c"}

    monkeypatch.setattr(github_pr, "open_pull_request", fake_open)
    response = signed_in.post("/api/fixes/abc/pull-request", json={"finding_ids": ["F1"], "title": "Fix it"},
                              headers={"X-Requested-With": "repo-analyser"})
    assert response.status_code == 200, response.text
    assert response.json()["applied"] == ["F1"] and response.json()["number"] == 1
    assert seen == {"token": "tok", "changes": {"app.py": "x = 2\n"}, "title": "Fix it"}


def test_pull_request_refused_when_turned_off(signed_in, monkeypatch):
    import time as _time
    app_module._proposals["abc"] = {**PROPOSAL, "created": _time.time(), "pull_requests_enabled": False}
    monkeypatch.setattr(github_pr, "open_pull_request", lambda *a: pytest.fail("must not reach GitHub"))
    response = signed_in.post("/api/fixes/abc/pull-request", json={"finding_ids": ["F1"]},
                              headers={"X-Requested-With": "repo-analyser"})
    assert response.status_code == 409 and "patch" in response.json()["detail"]
    app_module._proposals.clear()


def test_patch_download_needs_no_sign_in(client):
    import time as _time
    app_module._proposals["abc"] = {**PROPOSAL, "created": _time.time()}
    response = client.post("/api/fixes/abc/patch", json={"finding_ids": ["F1"]})
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/x-diff")
    assert 'filename="o__r-fixes.patch"' in response.headers["content-disposition"]
    assert "+x = 2" in response.text
    assert client.post("/api/fixes/abc/patch", json={"finding_ids": ["nope"]}).status_code == 400
    app_module._proposals.clear()


def test_me_and_login_redirect(client, monkeypatch):
    assert client.get("/api/me").json()["signed_in"] is False
    monkeypatch.delenv("GITHUB_CLIENT_ID", raising=False)
    assert client.get("/auth/login", follow_redirects=False).status_code == 503
    monkeypatch.setenv("GITHUB_CLIENT_ID", "cid")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "secret")
    response = client.get("/auth/login", params={"next": "https://evil.example/"}, follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"].startswith("https://github.com/login/oauth/authorize?client_id=cid")
    assert "scope=public_repo" in response.headers["location"]
    state = next(iter(app_module._oauth_states))
    assert app_module._oauth_states[state] == "/"  # off-site redirect was dropped
    app_module._oauth_states.clear()


def test_oauth_state_works_once(client, monkeypatch):
    app_module._oauth_states["st"] = "/"
    monkeypatch.setattr(github_pr, "exchange_code", lambda code, uri: "tok")
    monkeypatch.setattr(github_pr, "get_user", lambda token: {"login": "amy"})
    params = {"code": "c", "state": "st"}
    assert client.get("/auth/callback", params=params, follow_redirects=False).headers["location"] == "/"
    assert client.get("/auth/callback", params=params, follow_redirects=False).headers["location"] == "/?signin=failed"


def test_expired_session_is_signed_out(client, monkeypatch):
    app_module._sessions.put("old", {"token": "tok", "user": {"login": "amy"}}, ttl=-1)
    client.cookies.set(app_module.SESSION_COOKIE, "old")
    assert client.get("/api/me").json()["signed_in"] is False


@pytest.mark.parametrize("hops, header, expected", [
    (1, "6.6.6.6, 10.0.0.9", "10.0.0.9"),     # the proxy's entry, not the one the client made up
    (1, "10.0.0.9", "10.0.0.9"),
    (2, "6.6.6.6, 1.2.3.4, 10.0.0.9", "1.2.3.4"),
    (0, "6.6.6.6", "testclient"),             # no trusted proxy: ignore the header
    (1, "", "testclient"),
])
def test_client_ip_trusts_only_proxy_entries(monkeypatch, hops, header, expected):
    from starlette.requests import Request
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", str(hops))
    headers = [(b"x-forwarded-for", header.encode())] if header else []
    request = Request({"type": "http", "headers": headers, "client": ("testclient", 50000)})
    assert app_module.client_ip(request) == expected


def test_rate_limit_cannot_be_dodged_with_a_fake_forwarded_for(client, monkeypatch):
    monkeypatch.setattr(app_module, "analyze_repository", lambda *a, **k: {**FAKE_REPORT, "ai_ok": False})
    codes = [client.post("/api/analyze", json={"repository": f"o/r{i}", "use_ai": True},
                         headers={"X-Forwarded-For": f"9.9.9.{i}, 10.0.0.1"}).status_code
             for i in range(app_module.RATE_LIMIT + 1)]
    assert codes[-1] == 429


def test_callback_rejects_unknown_state(client):
    response = client.get("/auth/callback", params={"code": "c", "state": "forged"}, follow_redirects=False)
    assert response.status_code == 302 and response.headers["location"] == "/?signin=failed"


def test_callback_signs_in(client, monkeypatch):
    app_module._oauth_states["st"] = "/?repo=o/r&tab=fix"
    monkeypatch.setattr(github_pr, "exchange_code", lambda code, uri: "tok")
    monkeypatch.setattr(github_pr, "get_user", lambda token: {"login": "amy", "avatar_url": "", "url": ""})
    response = client.get("/auth/callback", params={"code": "c", "state": "st"}, follow_redirects=False)
    assert response.headers["location"] == "/?repo=o/r&tab=fix"
    assert "httponly" in response.headers["set-cookie"].lower()
    assert client.get("/api/me").json()["user"]["login"] == "amy"
    app_module._sessions.clear()


@pytest.mark.parametrize("value, expected", [
    ("/?repo=o/r", "/?repo=o/r"), ("https://evil.example", "/"), ("//evil.example", "/"),
    ("javascript:alert(1)", "/"), (None, "/"),
])
def test_safe_next(value, expected):
    assert app_module.safe_next(value) == expected


def test_fixes_rate_limited_returns_wait(client, monkeypatch):
    import analyser

    monkeypatch.setenv("GROQ_API_KEY", "k")
    wait = {"seconds": 90, "scope": "day", "until": "2026-01-01T00:00:00+00:00"}

    def limited(repo):
        raise analyser.AIRateLimited("Today's free AI quota is used up.", wait)

    monkeypatch.setattr(fixer, "generate_fixes", limited)
    response = client.post("/api/fixes", json={"repository": "o/r"})
    assert response.status_code == 429
    assert response.headers["retry-after"] == "90"
    assert response.json()["detail"] == {"message": "Today's free AI quota is used up.", "wait": wait}


# ---------- AI usage ----------

def test_usage_needs_sign_in(client):
    assert client.get("/api/usage").status_code == 401


def test_usage_reports_tokens_limits_and_your_share(signed_in, monkeypatch):
    import analyser
    import usage

    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    chain = analyser.ai_providers()
    tokens = type("U", (), {"total_tokens": 1500, "prompt_tokens": 1000, "completion_tokens": 500})()
    headers = {"x-ratelimit-limit-requests": "1000", "x-ratelimit-remaining-requests": "998",
               "x-ratelimit-limit-tokens": "8000", "x-ratelimit-remaining-tokens": "6500",
               "x-ratelimit-reset-tokens": "11.2s"}
    token = usage.current_user.set("amy")
    try:
        usage.record(chain[0], tokens, headers)
    finally:
        usage.current_user.reset(token)
    usage.record(chain[0], tokens, headers)          # someone else, not signed in
    refusal = Exception("Rate limit reached for model `openai/gpt-oss-20b` on tokens per day (TPD): "
                        "Limit 150000, Used 149000, Requested 3000. Please try again in 9m.")
    usage.record_refusal(chain[1], refusal)

    body = signed_in.get("/api/usage").json()
    main, backup = body["models"]
    assert (main["label"], main["role"]) == ("openai/gpt-oss-120b", "Main model")
    assert main["tokens_today"] == 3000 and main["requests_today"] == 2
    assert main["daily_limit"] == 200000 and main["daily_limit_source"] == "config"
    assert main["remaining"] == 197000 and main["used_percent"] == 1.5
    assert main["tokens_per_minute"] == 8000 and main["tokens_remaining_minute"] == 6500
    assert main["requests_per_day"] == 1000 and main["requests_remaining_today"] == 998
    # Learned from Groq's refusal: its real limit and count win over the configured guess.
    assert backup["daily_limit"] == 150000 and backup["daily_limit_source"] == "groq"
    assert backup["tokens_today"] == 149000 and backup["remaining"] == 1000
    assert body["you"]["tokens_today"] == 1500 and body["total_tokens_today"] == 3000
    assert body["history"][-1]["tokens"] == 3000


def test_usage_rolls_over_at_midnight(monkeypatch):
    import usage

    provider = type("P", (), {"id": "Groq:m", "label": "m", "name": "Groq", "model": "m", "base_url": ""})()
    usage.record(provider, type("U", (), {"total_tokens": 10})())
    monkeypatch.setattr(usage, "_today", lambda: "2099-01-01")
    snap = usage.snapshot([provider], None)
    assert snap["models"][0]["tokens_today"] == 0
    assert snap["history"][-2]["tokens"] == 10      # yesterday kept in the history



# ---------- model picker ----------

def test_config_lists_models_for_the_picker(client, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    models = client.get("/api/config").json()["models"]
    assert [(m["id"], m["role"], m["paused"]) for m in models] == [
        ("Groq:openai/gpt-oss-120b", "Main model", None), ("Groq:openai/gpt-oss-20b", "Backup", None)]


def test_analyse_rejects_an_unknown_model(client, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    response = client.post("/api/analyze", json={"repository": "a/b", "model": "Groq:nope"})
    assert response.status_code == 400 and "isn't available" in response.json()["detail"]
    response = client.post("/api/fixes", json={"repository": "a/b", "model": "Groq:nope"})
    assert response.status_code == 400
