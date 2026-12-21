import pytest
from fastapi.testclient import TestClient

import app as app_module
from analyser import AnalysisError

FAKE_REPORT = {
    "generated_utc": "2026-01-01T00:00:00+00:00",
    "facts": {"repository": "o/r"},
    "review": "ok",
    "ai_ok": True,
    "model": "test-model",
}


@pytest.fixture(autouse=True)
def reset_state():
    app_module._hits.clear()
    app_module._cache.clear()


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
