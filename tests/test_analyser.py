import pytest

import analyser
from analyser import AnalysisError, repository_name


@pytest.mark.parametrize("value, expected", [
    ("expressjs/express", "expressjs/express"),
    ("https://github.com/expressjs/express", "expressjs/express"),
    ("https://github.com/expressjs/express/", "expressjs/express"),
    ("https://github.com/expressjs/express.git", "expressjs/express"),
    ("github.com/owner/repo.name", "owner/repo.name"),
    ("  owner/repo  ", "owner/repo"),
])
def test_repository_name_accepts(value, expected):
    assert repository_name(value) == expected


@pytest.mark.parametrize("value", [
    "", "express", "a/b/c", "owner/..", "https://gitlab.com/a/b", "owner/re po",
])
def test_repository_name_rejects(value):
    with pytest.raises(AnalysisError):
        repository_name(value)


def test_inspect_tree_counts(monkeypatch):
    tree = {
        "sha": "abc",
        "truncated": False,
        "tree": [
            {"path": "README.md", "type": "blob", "sha": "1", "size": 10},
            {"path": "src/main.py", "type": "blob", "sha": "2", "size": 20},
            {"path": "src/copy.py", "type": "blob", "sha": "2", "size": 20},
            {"path": "tests/test_main.py", "type": "blob", "sha": "3", "size": 5},
            {"path": ".github/workflows/ci.yml", "type": "blob", "sha": "4", "size": 5},
            {"path": "package.json", "type": "blob", "sha": "5", "size": 5},
            {"path": "link", "type": "blob", "sha": "6", "size": 5, "mode": "120000"},
            {"path": "src", "type": "tree", "sha": "7"},
        ],
    }
    monkeypatch.setattr(analyser, "github_get", lambda path: tree)
    facts, files = analyser.inspect_tree("o/r", "main")
    assert facts["files_seen"] == 6
    assert "link" not in files
    assert facts["possible_test_files"] == 1
    assert facts["root_readmes"] == ["README.md"]
    assert facts["workflow_examples"] == [".github/workflows/ci.yml"]
    assert facts["identical_file_groups"] == 1


def test_ai_skipped_without_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    text, ok = analyser.analyze_with_ai({}, {})
    assert ok is False
    assert "GROQ_API_KEY" in text


def test_default_model(monkeypatch):
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    assert analyser.model_name() == analyser.DEFAULT_MODEL


class FakeStatusError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status_code = status
        self.message = message


def test_explain_404_names_model_and_hides_key():
    key = "gsk_" + "A" * 40
    text = analyser.explain_ai_error(FakeStatusError(404, f"model not found {key}"), "bad/model", key)
    assert "bad/model" in text and "HTTP 404" in text
    assert key not in text


def test_explain_401_suggests_new_key():
    text = analyser.explain_ai_error(FakeStatusError(401, "Invalid API Key"), "m")
    assert "console.groq.com/keys" in text


def test_groq_key_strips_quotes(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", ' "gsk_abc" ')
    assert analyser.groq_key() == "gsk_abc"


def test_issues_page_uses_search_totals(monkeypatch):
    calls = []

    def fake_request(path):
        calls.append(path)
        return {"total_count": 23, "items": [
            {"number": 1, "title": "Bug\x07 report", "user": {"login": "amy"},
             "labels": [{"name": "bug"}], "comments": 2,
             "html_url": "https://github.com/o/r/issues/1"},
        ]}, ""

    monkeypatch.setattr(analyser, "github_request", fake_request)
    page = analyser.list_page("o/r", "issues", 2)
    assert calls[0].startswith("search/issues?q=repo%3Ao%2Fr%20is%3Aissue%20is%3Aopen")
    assert "page=2" in calls[0]
    assert page["total"] == 23 and page["total_pages"] == 3 and page["has_next"] is True
    assert page["items"][0]["title"] == "Bug report"
    assert page["items"][0]["labels"] == ["bug"]


def test_issues_fall_back_when_search_fails(monkeypatch):
    def fake_request(path):
        if path.startswith("search/"):
            raise AnalysisError("GitHub HTTP 403. Rate limit.")
        return [{"number": 5, "title": "Real issue"}, {"number": 6, "title": "A PR", "pull_request": {}}], \
            '<https://api.github.com/x?page=2>; rel="next", <https://api.github.com/x?page=4>; rel="last"'

    monkeypatch.setattr(analyser, "github_request", fake_request)
    page = analyser.list_page("o/r", "issues", 1)
    assert [i["number"] for i in page["items"]] == [5]
    assert page["total"] is None and page["total_pages"] == 4 and page["has_next"] is True


def test_pull_request_page_reads_link_header(monkeypatch):
    pr = {"number": 2, "title": "Fix", "user": {"login": "bo"}, "draft": True,
          "base": {"ref": "main"}, "head": {"label": "bo:fix"},
          "html_url": "https://github.com/o/r/pull/2"}
    monkeypatch.setattr(analyser, "github_request", lambda path: (
        [pr], '<https://api.github.com/x?per_page=10&page=2>; rel="prev", '
              '<https://api.github.com/x?per_page=10&page=1>; rel="first"'))
    page = analyser.list_page("o/r", "pull_requests", 3)
    assert page["items"][0]["draft"] is True and page["items"][0]["head"] == "bo:fix"
    assert page["has_next"] is False and page["total_pages"] == 3


def test_workflows_page_attaches_latest_run(monkeypatch):
    def fake_request(path):
        if "/actions/workflows" in path:
            return {"total_count": 12, "workflows": [
                {"id": 1, "name": "CI", "path": ".github/workflows/ci.yml", "state": "active",
                 "html_url": "https://github.com/o/r/actions/workflows/ci.yml"},
                {"id": 2, "name": "Release", "path": ".github/workflows/release.yml", "state": "active"},
            ]}, ""
        return {"workflow_runs": [
            {"workflow_id": 1, "status": "completed", "conclusion": "failure", "html_url": "new"},
            {"workflow_id": 1, "status": "completed", "conclusion": "success", "html_url": "old"},
        ]}, ""

    monkeypatch.setattr(analyser, "github_request", fake_request)
    page = analyser.list_page("o/r", "workflows", 1)
    assert page["total"] == 12 and page["total_pages"] == 2 and page["has_next"] is True
    assert page["items"][0]["latest_run"]["conclusion"] == "failure"
    assert page["items"][1]["latest_run"] is None


def test_contributors_page(monkeypatch):
    monkeypatch.setattr(analyser, "github_request", lambda path: ([
        {"login": "amy", "avatar_url": "https://avatars.githubusercontent.com/u/1?v=4",
         "html_url": "https://github.com/amy", "contributions": 40, "type": "User"},
        {"login": "dependabot[bot]", "contributions": 5, "type": "Bot"},
        {"type": "Anonymous", "contributions": 3},
    ], ""))
    page = analyser.list_page("o/r", "contributors", 1)
    assert [p["login"] for p in page["items"]] == ["amy", "dependabot[bot]"]
    assert page["items"][1]["bot"] is True
    assert page["has_next"] is False and page["total_pages"] == 1


def test_fetch_lists_turns_failures_into_warnings(monkeypatch):
    def fail(path):
        raise AnalysisError("GitHub HTTP 403. Rate limit.")

    monkeypatch.setattr(analyser, "github_request", fail)
    lists, warnings = analyser.fetch_lists("o/r", 5)
    assert set(lists) == set(analyser.LIST_KINDS)
    assert all(not v["items"] for v in lists.values())
    assert len(warnings) == 4


def test_fetch_lists_derives_pull_request_total(monkeypatch):
    def fake_list_page(repo, kind, page):
        total = {"issues": 7, "pull_requests": None, "workflows": 0, "contributors": None}[kind]
        return analyser._page_result(kind, [{}] * 3 if kind == "pull_requests" else [], 1, total=total)

    monkeypatch.setattr(analyser, "list_page", fake_list_page)
    lists, _ = analyser.fetch_lists("o/r", 30)
    assert lists["pull_requests"]["total"] == 23
    assert lists["pull_requests"]["total_pages"] == 3


def test_unknown_list_kind():
    with pytest.raises(AnalysisError):
        analyser.list_page("o/r", "stars", 1)



def test_page_count_is_capped():
    big = analyser._page_result("pull_requests", [], 100, total=50_000)
    assert big["total_pages"] == analyser.MAX_PAGE and big["has_next"] is False
    linked = analyser._page_result("contributors", [], 1,
                                   '<https://x?page=2>; rel="next", <https://x?page=500>; rel="last"')
    assert linked["total_pages"] == analyser.MAX_PAGE


# ---------- Groq rate limits ----------

DAILY_LIMIT = ("Rate limit reached for model `openai/gpt-oss-120b` in organization `org_abc` service tier "
               "`on_demand` on tokens per day (TPD): Limit 200000, Used 199668, Requested 3241. "
               "Please try again in 20m56.688s. Need more tokens?")


@pytest.fixture(autouse=True)
def no_ai_pause(monkeypatch):
    analyser._ai_paused.clear()
    yield
    analyser._ai_paused.clear()


@pytest.mark.parametrize("message, seconds, scope", [
    (DAILY_LIMIT, 1257, "day"),
    ("on tokens per minute (TPM): Limit 8000. Please try again in 4.2s.", 5, "minute"),
    ("requests per day (RPD). Please try again in 1h2m3s.", 3723, "day"),
    ("Please try again in 350ms.", 1, "minute"),
    ("Rate limited.", 60, "minute"),
])
def test_ai_wait_info(message, seconds, scope):
    wait = analyser.ai_wait_info(FakeStatusError(429, message))
    assert wait["seconds"] == seconds and wait["scope"] == scope and wait["until"]


def test_ai_wait_info_ignores_other_errors():
    assert analyser.ai_wait_info(FakeStatusError(401, "Invalid API Key")) is None
    assert analyser.ai_wait_info(FakeStatusError(413, "Request too large: too many tokens")) is None


def test_rate_limit_message_is_friendly():
    text = analyser.rate_limit_message({"seconds": 1257, "scope": "day"})
    assert text == "Today's free AI quota is used up. The AI will be ready again in about 20 min 57 s."
    assert "1 h 2 min" in analyser.rate_limit_message({"seconds": 3723, "scope": "day"})


class FakeAI:
    """Stands in for the OpenAI SDK: `answers` maps a model to a reply or an exception."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, provider):
        fake = self

        class Completions:
            def create(self, **kwargs):
                fake.calls.append((provider.name, kwargs["model"], kwargs))
                answer = fake.answers[kwargs["model"]]
                if isinstance(answer, list):   # replies in order, one per call
                    answer = answer.pop(0)
                if isinstance(answer, Exception):
                    raise answer
                finish = "stop"
                if isinstance(answer, tuple):  # (text, finish_reason)
                    answer, finish = answer
                message = type("M", (), {"content": answer})()
                choice = type("C", (), {"message": message, "finish_reason": finish})()
                return type("R", (), {"choices": [choice]})()

        return type("Client", (), {"chat": type("Chat", (), {"completions": Completions()})()})()


def test_provider_chain_order(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    assert [p.label for p in analyser.ai_providers()] == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
    monkeypatch.setenv("OLLAMA_API_KEY", "ok")
    chain = analyser.ai_providers()
    assert chain[-1].label == "gpt-oss:120b via Ollama" and chain[-1].base_url == "https://ollama.com/v1"
    monkeypatch.delenv("OLLAMA_API_KEY")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434")
    monkeypatch.setenv("GROQ_FALLBACK_MODEL", "none")
    chain = analyser.ai_providers()
    assert [p.label for p in chain] == ["openai/gpt-oss-120b", "gpt-oss:20b via Ollama"]
    assert chain[-1].base_url == "http://localhost:11434/v1"


def test_falls_back_on_rate_limit(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434")
    fake = FakeAI({"openai/gpt-oss-120b": FakeStatusError(429, DAILY_LIMIT),
                   "openai/gpt-oss-20b": FakeStatusError(429, "per minute. Please try again in 30s."),
                   "gpt-oss:20b": "## Review from Ollama"})
    monkeypatch.setattr(analyser, "_client", fake)
    text, ok, wait = analyser.analyze_with_ai_details({}, {})
    assert ok and text == "## Review from Ollama" and wait is None
    assert analyser.last_answer_model() == ("gpt-oss:20b via Ollama", True)
    assert [c[1] for c in fake.calls] == ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "gpt-oss:20b"]
    assert "max_tokens" in fake.calls[2][2] and "reasoning_effort" not in fake.calls[2][2]
    # Paused models are skipped next time: only Ollama is called.
    analyser.analyze_with_ai_details({}, {})
    assert [c[1] for c in fake.calls[3:]] == ["gpt-oss:20b"]


def test_all_rate_limited_gives_soonest_wait(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    fake = FakeAI({"openai/gpt-oss-120b": FakeStatusError(429, DAILY_LIMIT),
                   "openai/gpt-oss-20b": FakeStatusError(429, "per minute (TPM). Please try again in 30s.")})
    monkeypatch.setattr(analyser, "_client", fake)
    text, ok, wait = analyser.analyze_with_ai_details({}, {})
    assert not ok and wait["seconds"] == 30 and wait["scope"] == "minute" and "org_" not in text
    assert analyser.current_ai_wait()["seconds"] <= 30
    # While every model is paused, nothing is called.
    analyser.analyze_with_ai_details({}, {})
    assert len(fake.calls) == 2
    assert analyser.analyze_with_ai({}, {})[1] is False


def test_primary_error_is_not_hidden_by_fallback(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    monkeypatch.setenv("GROQ_MODEL", "bad/model")
    fake = FakeAI({"bad/model": FakeStatusError(404, "model not found"), "openai/gpt-oss-20b": "fine"})
    monkeypatch.setattr(analyser, "_client", fake)
    text, ok, _ = analyser.analyze_with_ai_details({}, {})
    assert not ok and "no model called 'bad/model'" in text and len(fake.calls) == 1


def test_broken_fallback_is_skipped(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434")
    fake = FakeAI({"openai/gpt-oss-120b": FakeStatusError(429, DAILY_LIMIT),
                   "openai/gpt-oss-20b": FakeStatusError(500, "server error"),
                   "gpt-oss:20b": FakeStatusError(None, "connection refused")})
    monkeypatch.setattr(analyser, "_client", fake)
    text, ok, wait = analyser.analyze_with_ai_details({}, {})
    assert not ok and wait["scope"] == "day"  # Groq's wait wins over the broken fallbacks



def test_picked_model_is_used_alone(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    fake = FakeAI({"openai/gpt-oss-120b": "from 120b", "openai/gpt-oss-20b": "from 20b"})
    monkeypatch.setattr(analyser, "_client", fake)
    analyser.choose_model("Groq:openai/gpt-oss-20b")
    text, ok, _ = analyser.analyze_with_ai_details({}, {})
    assert ok and text == "from 20b" and [c[1] for c in fake.calls] == ["openai/gpt-oss-20b"]
    assert analyser.last_answer_model() == ("openai/gpt-oss-20b", False)   # picked, not a fallback
    assert len(analyser.all_ai_providers()) == 2                           # the full chain is unchanged


def test_picked_model_waits_instead_of_falling_back(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    fake = FakeAI({"openai/gpt-oss-120b": FakeStatusError(429, DAILY_LIMIT), "openai/gpt-oss-20b": "fine"})
    monkeypatch.setattr(analyser, "_client", fake)
    analyser.choose_model("Groq:openai/gpt-oss-120b")
    text, ok, wait = analyser.analyze_with_ai_details({}, {})
    assert not ok and wait["scope"] == "day" and len(fake.calls) == 1
    analyser.choose_model("auto")   # back on Auto, the backup answers
    assert analyser.analyze_with_ai_details({}, {})[:2] == ("fine", True)


def test_unknown_model_is_refused(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    with pytest.raises(analyser.AnalysisError):
        analyser.choose_model("Groq:not-a-model")


JSON_CUT_OFF = ("Failed to generate JSON. Please adjust your prompt. json_validate_failed: "
                "max completion tokens reached before generating a valid document")


def test_cut_off_json_is_retried_with_more_room_and_less_thinking(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    fake = FakeAI({"openai/gpt-oss-120b": [FakeStatusError(400, JSON_CUT_OFF), '{"ok": true}']})
    monkeypatch.setattr(analyser, "_client", fake)
    text, provider = analyser.ai_chat([], temperature=0, max_tokens=3000, json_mode=True)
    assert text == '{"ok": true}' and provider.model == "openai/gpt-oss-120b"
    first, retry = fake.calls[0][2], fake.calls[1][2]
    assert (first["max_completion_tokens"], first["reasoning_effort"]) == (3000, "medium")
    assert (retry["max_completion_tokens"], retry["reasoning_effort"]) == (4500, "low")


def test_still_cut_off_moves_to_the_backup(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434")
    fake = FakeAI({"openai/gpt-oss-120b": FakeStatusError(400, JSON_CUT_OFF),
                   "openai/gpt-oss-20b": [FakeStatusError(400, JSON_CUT_OFF), FakeStatusError(413, "too large")],
                   "gpt-oss:20b": [('{"half": ', "length"), '{"done": 1}']})   # Ollama cuts off quietly
    monkeypatch.setattr(analyser, "_client", fake)
    text, provider = analyser.ai_chat([], temperature=0, max_tokens=3000, json_mode=True)
    assert text == '{"done": 1}' and provider.name == "Ollama"
    assert analyser._paused_wait("Groq:openai/gpt-oss-20b") is None   # a too-large retry doesn't pause it


def test_cut_off_everywhere_explains_itself(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    fake = FakeAI({"openai/gpt-oss-120b": FakeStatusError(400, JSON_CUT_OFF),
                   "openai/gpt-oss-20b": FakeStatusError(400, JSON_CUT_OFF)})
    monkeypatch.setattr(analyser, "_client", fake)
    with pytest.raises(analyser.AICutOff) as caught:
        analyser.ai_chat([], temperature=0, max_tokens=3000, json_mode=True)
    message = str(caught.value)
    assert "ran out of room" in message and "4,500 tokens" in message and "FIX_MAX_OUTPUT_TOKENS" in message
    assert "Check the key" not in message and len(fake.calls) == 4
    analyser.choose_model("Groq:openai/gpt-oss-120b")
    with pytest.raises(analyser.AICutOff, match="pick Auto"):
        analyser.ai_chat([], temperature=0, max_tokens=3000, json_mode=True)


def test_plain_text_answers_are_not_retried(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    fake = FakeAI({"openai/gpt-oss-120b": ("a long review that stopped", "length")})
    monkeypatch.setattr(analyser, "_client", fake)
    assert analyser.ai_chat([], temperature=0, max_tokens=10)[0] == "a long review that stopped"
    assert len(fake.calls) == 1


def test_turned_off_lists_are_not_requested(monkeypatch):
    asked = []

    def fake_list(repo, kind, page):
        asked.append(kind)
        return analyser._page_result(kind, [], 1, total=0)

    monkeypatch.setattr(analyser, "list_page", fake_list)
    lists, warnings = analyser.fetch_lists("o/r", 0, turned_off=["pull_requests"])
    assert "pull_requests" not in asked and not warnings
    assert "turned off" in lists["pull_requests"]["turned_off"]


# ---------- settings ----------

def test_config_reads_env_file_then_environment(tmp_path, monkeypatch):
    import config

    env = tmp_path / ".env"
    env.write_text('GROQ_MODEL="from/file"\nOLLAMA_BASE_URL=http://localhost:11434\nPUBLIC_URL=\n')
    monkeypatch.setattr(config, "ENV_FILE", env)
    assert config.get("GROQ_MODEL") == "from/file"            # quotes removed
    assert config.get("PUBLIC_URL") == ""                    # empty stays empty (default is "")
    assert config.get("GROQ_FALLBACK_MODEL") == "openai/gpt-oss-20b"  # default
    monkeypatch.setenv("GROQ_MODEL", "from/environment")
    assert config.get("GROQ_MODEL") == "from/environment"    # the environment wins (Render)
    monkeypatch.delenv("GROQ_MODEL")
    import os, time
    env.write_text("GROQ_MODEL=edited/model\n")
    os.utime(env, (time.time() + 5, time.time() + 5))
    assert config.get("GROQ_MODEL") == "edited/model"        # edits apply without a restart
    assert config.get_int("CACHE_SECONDS") == 600


def test_chain_uses_configured_urls(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    monkeypatch.setenv("GROQ_BASE_URL", "https://proxy.example/v1/")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://gpu-box:11434")
    monkeypatch.setenv("OLLAMA_MODEL", "gpt-oss:latest")
    chain = analyser.ai_providers()
    assert chain[0].base_url == "https://proxy.example/v1"
    assert (chain[-1].base_url, chain[-1].model) == ("http://gpu-box:11434/v1", "gpt-oss:latest")
