import pytest

import fixer
import github_pr
from analyser import AnalysisError

SOURCE = "def div(a, b):\n    return a / b\n\n\ndef read(path):\n    return open(path).read()\n"


def proposal_with(findings_json, contents=None):
    contents = contents or {"app.py": SOURCE}
    findings = fixer.normalise_findings(findings_json, contents)
    return {
        "id": "p1", "created": 0, "repository": "o/r", "branch": "main", "base_sha": "abc1234def",
        "model": "test-model", "summary": "Two issues.", "files_reviewed": list(contents),
        "modes": {p: "100644" for p in contents}, "contents": contents, "findings": findings,
    }


def test_apply_edits_requires_unique_exact_match():
    assert fixer.apply_edits("a = 1\n", [{"search": "a = 1", "replace": "a = 2"}]) == "a = 2\n"
    with pytest.raises(fixer.EditError, match="not found"):
        fixer.apply_edits("a = 1\n", [{"search": "b = 1", "replace": "x"}])
    with pytest.raises(fixer.EditError, match="2 times"):
        fixer.apply_edits("x\nx\n", [{"search": "x", "replace": "y"}])


def test_parse_model_json_handles_fences_and_noise():
    assert fixer.parse_model_json('```json\n{"findings": []}\n```') == {"findings": []}
    assert fixer.parse_model_json('Here you go: {"summary": "ok"} thanks') == {"summary": "ok"}
    with pytest.raises(AnalysisError):
        fixer.parse_model_json("no json here")


def test_normalise_findings_validates_and_sorts():
    data = {"findings": [
        {"file": "app.py", "line": 2, "severity": "low", "category": "quality", "title": "Style",
         "edits": []},
        {"file": "./app.py", "line": 2, "severity": "HIGH", "category": "bug", "title": "Divide by zero",
         "detail": "b can be 0", "edits": [{"search": "    return a / b\n",
                                             "replace": "    if b == 0:\n        raise ValueError('b is 0')\n    return a / b\n"}]},
        {"file": "other.py", "title": "Not a reviewed file", "edits": []},
        {"file": "app.py", "severity": "medium", "category": "security", "title": "Bad edit",
         "edits": [{"search": "does not exist", "replace": "x"}]},
        "not a dict",
    ]}
    findings = fixer.normalise_findings(data, {"app.py": SOURCE})
    assert [f["title"] for f in findings] == ["Divide by zero", "Bad edit", "Style"]
    assert [f["id"] for f in findings] == ["F1", "F2", "F3"]
    assert findings[0]["status"] == "ready" and "+    if b == 0:" in findings[0]["diff"]
    assert findings[1]["status"] == "failed" and "not found" in findings[1]["reason"]
    assert findings[2]["status"] == "no_fix"


def test_build_changes_combines_and_skips_conflicts():
    proposal = proposal_with({"findings": [
        {"file": "app.py", "severity": "high", "category": "bug", "title": "Zero",
         "edits": [{"search": "return a / b", "replace": "return a / b if b else 0"}]},
        {"file": "app.py", "severity": "medium", "category": "bug", "title": "Same line",
         "edits": [{"search": "return a / b", "replace": "return a // b"}]},
        {"file": "app.py", "severity": "low", "category": "quality", "title": "Close file",
         "edits": [{"search": "return open(path).read()",
                    "replace": "with open(path) as handle:\n        return handle.read()"}]},
    ]})
    changes, applied, skipped = fixer.build_changes(proposal, ["F1", "F2", "F3"])
    assert [f["id"] for f in applied] == ["F1", "F3"]
    assert skipped[0][0] == "F2" and "same lines" in skipped[0][1]
    assert "return a / b if b else 0" in changes["app.py"]
    assert "with open(path) as handle" in changes["app.py"]


def test_public_view_hides_contents_and_edits():
    proposal = proposal_with({"findings": [
        {"file": "app.py", "severity": "high", "category": "bug", "title": "Zero",
         "edits": [{"search": "return a / b", "replace": "return 0"}]}]})
    view = fixer.public_view(proposal)
    assert "contents" not in view
    assert "edits" not in view["findings"][0]
    assert view["findings"][0]["diff"]


def test_pull_request_text():
    proposal = proposal_with({"findings": [
        {"file": "app.py", "line": 2, "severity": "high", "category": "security", "title": "Fix A",
         "edits": [{"search": "return a / b", "replace": "return 0"}]}]})
    message, title, body = fixer.pull_request_text(proposal, proposal["findings"])
    assert title == "Fix 1 security fix"
    assert "Fix A" in message and "app.py" in body and "abc1234" in body
    assert "Claude" not in message + body
    assert fixer.pull_request_text(proposal, proposal["findings"], "My title")[1] == "My title"


def test_select_source_files_prefers_entry_points_and_skips_tests():
    files = {
        "src/big.py": {"size": 5000}, "main.py": {"size": 100}, "tests/test_x.py": {"size": 50},
        "dist/bundle.js": {"size": 10}, "huge.py": {"size": 99_999}, "README.md": {"size": 10},
        "empty.py": {"size": 0},
    }
    assert fixer.select_source_files(files) == ["main.py", "src/big.py"]


class FakeGitHub:
    """Records calls and answers like GitHub for the pull request flow."""

    def __init__(self, can_push):
        self.can_push = can_push
        self.calls = []

    def __call__(self, path, method="GET", body=None, token=None):
        assert token == "user-token"
        self.calls.append((method, path, body))
        if path == "user":
            return {"login": "amy", "avatar_url": "", "html_url": ""}, ""
        if path == "repos/o/r":
            return {"permissions": {"push": self.can_push}}, ""
        if path == "repos/o/r/forks":
            return {"full_name": "amy/r"}, ""
        if path.endswith("/git/commits/abc1234def"):
            return {"tree": {"sha": "tree0"}}, ""
        if path.endswith("/git/trees"):
            return {"sha": "tree1"}, ""
        if path.endswith("/git/commits"):
            return {"sha": "commit1"}, ""
        if path.endswith("/git/refs"):
            return {}, ""
        if path == "repos/o/r/pulls":
            return {"html_url": "https://github.com/o/r/pull/7", "number": 7}, ""
        return {}, ""


@pytest.mark.parametrize("can_push", [True, False])
def test_open_pull_request(monkeypatch, can_push):
    fake = FakeGitHub(can_push)
    monkeypatch.setattr(github_pr, "github_request", fake)
    proposal = proposal_with({"findings": []})
    result = github_pr.open_pull_request("user-token", proposal, {"app.py": "new"}, "msg", "Title", "Body")

    assert result["url"] == "https://github.com/o/r/pull/7" and result["forked"] is (not can_push)
    target = "o/r" if can_push else "amy/r"
    tree_call = next(c for c in fake.calls if c[1] == f"repos/{target}/git/trees")
    assert tree_call[2]["base_tree"] == "tree0"
    assert tree_call[2]["tree"] == [{"path": "app.py", "mode": "100644", "type": "blob", "content": "new"}]
    commit_call = next(c for c in fake.calls if c[1] == f"repos/{target}/git/commits" and c[0] == "POST")
    assert commit_call[2]["parents"] == ["abc1234def"]
    pr_call = next(c for c in fake.calls if c[1] == "repos/o/r/pulls")
    assert pr_call[2]["base"] == "main"
    assert pr_call[2]["head"] == (result["branch"] if can_push else f"amy:{result['branch']}")
    assert any(c[1] == "repos/o/r/forks" for c in fake.calls) is (not can_push)


def test_branch_name_retries_when_taken(monkeypatch):
    attempts = []

    def fake(path, method="GET", body=None, token=None):
        attempts.append(body["ref"])
        if len(attempts) < 3:
            error = AnalysisError("taken")
            error.status = 422
            raise error
        return {}, ""

    monkeypatch.setattr(github_pr, "github_request", fake)
    name = github_pr._create_branch("o/r", "repo-analyser/fixes-1", "sha", "t")
    assert name == "repo-analyser/fixes-1-3"
    assert attempts[0] == "refs/heads/repo-analyser/fixes-1"
