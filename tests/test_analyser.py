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


def test_fetch_activity_splits_issues_and_prs(monkeypatch):
    issue = {"number": 1, "title": "Bug\x07 report", "user": {"login": "amy"},
             "labels": [{"name": "bug"}], "comments": 2,
             "html_url": "https://github.com/o/r/issues/1", "created_at": "2026-01-01T00:00:00Z"}
    pr_as_issue = {"number": 2, "title": "Fix", "pull_request": {}}
    pr = {"number": 2, "title": "Fix", "user": {"login": "bo"}, "draft": True,
          "base": {"ref": "main"}, "head": {"label": "bo:fix"},
          "html_url": "https://github.com/o/r/pull/2"}

    def fake_get(path):
        return [issue, pr_as_issue] if "/issues?" in path else [pr]

    monkeypatch.setattr(analyser, "github_get", fake_get)
    activity, warnings = analyser.fetch_activity("o/r")
    assert warnings == []
    assert [i["number"] for i in activity["issues"]] == [1]
    assert activity["issues"][0]["title"] == "Bug report"
    assert activity["issues"][0]["labels"] == ["bug"]
    assert activity["pull_requests"][0]["draft"] is True
    assert activity["pull_requests"][0]["head"] == "bo:fix"


def test_fetch_activity_failure_is_a_warning(monkeypatch):
    def fail(path):
        raise AnalysisError("GitHub HTTP 403. Rate limit.")

    monkeypatch.setattr(analyser, "github_get", fail)
    activity, warnings = analyser.fetch_activity("o/r")
    assert activity == {"issues": [], "pull_requests": []}
    assert len(warnings) == 2


def test_fetch_workflows_attaches_latest_run(monkeypatch):
    def fake_get(path):
        if "/actions/workflows" in path:
            return {"workflows": [
                {"id": 1, "name": "CI", "path": ".github/workflows/ci.yml", "state": "active",
                 "html_url": "https://github.com/o/r/actions/workflows/ci.yml"},
                {"id": 2, "name": "Release", "path": ".github/workflows/release.yml", "state": "active"},
            ]}
        return {"workflow_runs": [
            {"workflow_id": 1, "status": "completed", "conclusion": "failure", "html_url": "new"},
            {"workflow_id": 1, "status": "completed", "conclusion": "success", "html_url": "old"},
        ]}

    monkeypatch.setattr(analyser, "github_get", fake_get)
    workflows, warnings = analyser.fetch_workflows("o/r")
    assert warnings == []
    assert workflows[0]["latest_run"]["conclusion"] == "failure"
    assert workflows[0]["latest_run"]["url"] == "new"
    assert workflows[1]["latest_run"] is None


def test_fetch_contributors(monkeypatch):
    monkeypatch.setattr(analyser, "github_get", lambda path: [
        {"login": "amy", "avatar_url": "https://avatars.githubusercontent.com/u/1?v=4",
         "html_url": "https://github.com/amy", "contributions": 40, "type": "User"},
        {"login": "dependabot[bot]", "contributions": 5, "type": "Bot"},
        {"type": "Anonymous", "contributions": 3},
    ])
    people, warnings = analyser.fetch_contributors("o/r")
    assert warnings == []
    assert [p["login"] for p in people] == ["amy", "dependabot[bot]"]
    assert people[0]["commits"] == 40 and people[1]["bot"] is True
