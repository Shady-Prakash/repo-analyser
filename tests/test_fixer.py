import base64
import json

import pytest

import fixer
import scanner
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


def test_select_source_files_ranks_risky_paths_and_skips_tests():
    files = {
        "src/utils/format.py": {"size": 5000}, "main.py": {"size": 100}, "tests/test_x.py": {"size": 50},
        "dist/bundle.js": {"size": 10}, "api/auth/login.py": {"size": 3000}, "README.md": {"size": 10},
        "empty.py": {"size": 0}, "static/app.min.js": {"size": 900},
    }
    chosen = fixer.select_source_files(files)
    assert chosen[0] == "api/auth/login.py"
    assert set(chosen) == {"api/auth/login.py", "main.py", "src/utils/format.py"}


def test_excerpt_keeps_top_and_flagged_lines():
    text = "".join(f"line {n}\n" for n in range(1, 301))
    part = fixer.excerpt(text, [150], 3500)
    assert part.startswith("line 1\n") and "line 150\n" in part and "line 140\n" in part
    assert "line 80\n" not in part and "lines omitted" in part
    assert len(part.encode()) <= 3500


def test_plan_review_sends_excerpt_of_large_risky_file(monkeypatch):
    monkeypatch.setattr(fixer, "MAX_FILE_BYTES", 2000)
    big = "import os\n" + "x = 1\n" * 600 + "os.system(cmd)\n" + "y = 2\n" * 600
    texts = {"big.py": big, "small.py": "def f():\n    return 1\n", "plain_big.py": "z = 0\n" * 800}
    files = {p: {"size": len(t)} for p, t in texts.items()}
    hits = {"big.py": scanner.scan_text("big.py", big)}
    sent, partial = fixer.plan_review(files, texts, hits)
    assert list(sent)[0] == "big.py" and partial == ["big.py"]
    assert "os.system(cmd)" in sent["big.py"] and len(sent["big.py"]) < len(big)
    assert "small.py" in sent and "plain_big.py" not in sent  # large and unflagged: left out


def test_fix_that_breaks_syntax_is_rejected():
    proposal = proposal_with({"findings": [
        {"file": "app.py", "severity": "high", "category": "bug", "title": "Broken",
         "edits": [{"search": "return a / b", "replace": "return (a / b"}]},
        {"file": "app.py", "severity": "low", "category": "quality", "title": "Fine",
         "edits": [{"search": "return a / b", "replace": "return a / b if b else 0"}]}]})
    broken, fine = proposal["findings"]
    assert broken["status"] == "failed" and "syntax" in broken["reason"]
    assert fine["status"] == "ready" and fine["syntax"] == "ok"


def test_combined_fixes_that_break_syntax_are_skipped(monkeypatch):
    proposal = proposal_with({"findings": [
        {"file": "app.py", "severity": "high", "category": "bug", "title": "A",
         "edits": [{"search": "def div(a, b):", "replace": "def div(a, b):  # checked"}]},
        {"file": "app.py", "severity": "low", "category": "quality", "title": "B",
         "edits": [{"search": "def read(path):", "replace": "def read(path):  # ok"}]}]})
    real = fixer.syntax_check.check_fix
    calls = []

    def fake(path, before, after):
        calls.append(after)
        return "broken" if len(calls) == 2 else real(path, before, after)

    monkeypatch.setattr(fixer.syntax_check, "check_fix", fake)
    _, applied, skipped = fixer.build_changes(proposal, ["F1", "F2"])
    assert [f["id"] for f in applied] == ["F1"]
    assert skipped == [("F2", "Together with another selected fix, this breaks the file's syntax.")]


def test_double_check_marks_findings(monkeypatch):
    proposal = proposal_with({"findings": [
        {"file": "app.py", "severity": "high", "category": "bug", "title": "One",
         "edits": [{"search": "return a / b", "replace": "return a / b if b else 0"}]},
        {"file": "app.py", "severity": "medium", "category": "bug", "title": "Two",
         "edits": [{"search": "return open(path).read()", "replace": "return open(path, encoding='utf-8').read()"}]},
        {"file": "app.py", "severity": "low", "category": "quality", "title": "Three",
         "edits": [{"search": "def read(path):", "replace": "def read_file(path):"}]}]})
    reply = {"reviews": [
        {"id": "F1", "verdict": "confirmed", "behaviour_change": True, "note": "Returns 0 instead of raising."},
        {"id": "F2", "verdict": "doubtful", "note": "Encoding may differ."},
        {"id": "F3", "verdict": "wrong", "note": "Renaming breaks callers."}]}
    provider = type("P", (), {"label": "checker-model"})()
    monkeypatch.setattr(fixer.analyser, "ai_chat", lambda *a, **k: (json.dumps(reply), provider))
    assert fixer.double_check(proposal["findings"]) == "checker-model"
    f1, f2, f3 = proposal["findings"]
    assert f1["check"] == "confirmed" and f1["behaviour_change"] is True
    assert f2["check"] == "doubtful" and f2["status"] == "ready"
    assert f3["status"] == "rejected" and "Renaming breaks callers" in f3["reason"]
    view = fixer.public_view(proposal)
    assert view["findings"][0]["check_note"] == "Returns 0 instead of raising."


def test_double_check_failure_leaves_fixes_unchecked(monkeypatch):
    proposal = proposal_with({"findings": [
        {"file": "app.py", "severity": "high", "category": "bug", "title": "One",
         "edits": [{"search": "return a / b", "replace": "return a / b if b else 0"}]}]})

    def limited(*a, **k):
        raise fixer.analyser.AIRateLimited("busy", {"seconds": 5, "scope": "minute"})

    monkeypatch.setattr(fixer.analyser, "ai_chat", limited)
    assert fixer.double_check(proposal["findings"]) is None
    assert proposal["findings"][0]["check"] == "unchecked" and proposal["findings"][0]["status"] == "ready"


def test_unconfirmed_hits_skip_lines_the_ai_reported():
    hits = {"app.py": [
        {"file": "app.py", "line": 10, "title": "A", "severity": "high", "category": "security"},
        {"file": "app.py", "line": 50, "title": "B", "severity": "low", "category": "quality"}],
        "other.py": [{"file": "other.py", "line": 3, "title": "C", "severity": "high", "category": "security"}]}
    findings = [{"file": "app.py", "line": 12}]
    notes = fixer.unconfirmed_hits(hits, findings)
    assert [(n["file"], n["line"]) for n in notes] == [("other.py", 3), ("app.py", 50)]


def test_generate_fixes_end_to_end(monkeypatch):
    risky = "import os\n\ndef run(cmd):\n    os.system(cmd)\n"
    tree = {"app.py": {"size": len(risky), "sha": "s1", "mode": "100644"},
            "util.py": {"size": 20, "sha": "s2", "mode": "100644"},
            "lib/helpers.py": {"size": 30, "sha": "s3", "mode": "100644"}}
    blobs = {"s1": risky, "s2": "def f():\n    return 1\n", "s3": "def g():\n    return 2\n"}
    monkeypatch.setattr(fixer.analyser, "fetch_repository_info",
                        lambda repo: {"repository": "o/r", "branch": "main"})

    def github_get(path):
        if "/git/ref/heads/" in path:
            return {"object": {"sha": "abc1234def"}}
        sha = path.rsplit("/", 1)[1]
        return {"content": base64.b64encode(blobs[sha].encode()).decode()}

    monkeypatch.setattr(fixer.analyser, "github_get", github_get)
    monkeypatch.setattr(fixer.analyser, "inspect_tree", lambda repo, sha: ({}, tree))
    monkeypatch.setattr(fixer.analyser, "ai_providers", lambda: [object()])
    sent_payloads = []
    provider = type("P", (), {"label": "test-model"})()

    def ai_chat(messages, **kwargs):
        payload = json.loads(messages[1]["content"])
        sent_payloads.append(payload)
        if "fixes" in payload:
            return json.dumps({"reviews": [{"id": "F1", "verdict": "confirmed", "note": "Good."}]}), provider
        return json.dumps({"summary": "Shell injection.", "findings": [
            {"file": "app.py", "line": 4, "severity": "high", "category": "security", "title": "Shell injection",
             "edits": [{"search": "    os.system(cmd)", "replace": "    subprocess.run(cmd.split(), check=True)"}]}]}), provider

    monkeypatch.setattr(fixer.analyser, "ai_chat", ai_chat)
    proposal = fixer.generate_fixes("o/r")
    first = sent_payloads[0]
    assert list(first["files"])[0] == "app.py"           # the flagged file comes first
    assert first["scanner_hints"][0]["file"] == "app.py"
    assert proposal["files_scanned"] == 3 and proposal["checked_by"] == "test-model"
    f1 = proposal["findings"][0]
    assert f1["status"] == "ready" and f1["check"] == "confirmed" and f1["syntax"] == "ok"
    message, title, body = fixer.pull_request_text(proposal, [f1])
    assert "double-checked" in body and "not run or tested" in body and "Claude" not in body


class FakeGitHub:
    """Records calls and answers like GitHub for the pull request flow."""

    def __init__(self, can_push, scopes="public_repo, read:user", org=False, fail=None):
        self.can_push, self.scopes, self.org = can_push, scopes, org
        self.fail = dict(fail or {})   # path suffix -> how many times to answer 404 first
        self.calls = []

    def __call__(self, path, method="GET", body=None, token=None, response_headers=None):
        assert token == "user-token"
        self.calls.append((method, path, body))
        for suffix, times in self.fail.items():
            if path.endswith(suffix) and method == "POST" and times:
                self.fail[suffix] = times - 1
                error = github_pr.AnalysisError("GitHub HTTP 404. Not Found")
                error.status = 404
                raise error
        if path == "user":
            if response_headers is not None and self.scopes is not None:
                response_headers["x-oauth-scopes"] = self.scopes
            return {"login": "amy", "avatar_url": "", "html_url": ""}, ""
        if path == "repos/o/r":
            return {"permissions": {"push": self.can_push},
                    "owner": {"type": "Organization" if self.org else "User"}}, ""
        if path == "repos/o/r/forks":
            return {"full_name": "amy-dev/r", "owner": {"login": "amy-dev"}}, ""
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
    target = "o/r" if can_push else "amy-dev/r"
    tree_call = next(c for c in fake.calls if c[1] == f"repos/{target}/git/trees")
    assert tree_call[2]["base_tree"] == "tree0"
    assert tree_call[2]["tree"] == [{"path": "app.py", "mode": "100644", "type": "blob", "content": "new"}]
    commit_call = next(c for c in fake.calls if c[1] == f"repos/{target}/git/commits" and c[0] == "POST")
    assert commit_call[2]["parents"] == ["abc1234def"]
    pr_call = next(c for c in fake.calls if c[1] == "repos/o/r/pulls")
    assert pr_call[2]["base"] == "main"
    # The head names the fork's owner, which needn't match the login.
    assert pr_call[2]["head"] == (result["branch"] if can_push else f"amy-dev:{result['branch']}")
    assert any(c[1] == "repos/o/r/forks" for c in fake.calls) is (not can_push)


def test_missing_permission_is_caught_before_writing(monkeypatch):
    fake = FakeGitHub(True, scopes="read:user")
    monkeypatch.setattr(github_pr, "github_request", fake)
    with pytest.raises(github_pr.PullRequestError, match="public_repo permission"):
        github_pr.open_pull_request("user-token", proposal_with({"findings": []}), {"app.py": "new"}, "m", "T", "B")
    assert not any(method == "POST" for method, _, _ in fake.calls)


def test_new_fork_gets_time_to_accept_writes(monkeypatch):
    fake = FakeGitHub(False, fail={"/git/trees": 2})
    monkeypatch.setattr(github_pr, "github_request", fake)
    monkeypatch.setattr(github_pr.time, "sleep", lambda s: None)
    result = github_pr.open_pull_request("user-token", proposal_with({"findings": []}), {"app.py": "new"}, "m", "T", "B")
    assert result["number"] == 7
    assert sum(1 for m, path, _ in fake.calls if path.endswith("/git/trees")) == 3


def test_write_404_names_the_step_and_what_to_do(monkeypatch):
    fake = FakeGitHub(True, org=True, fail={"/git/trees": 99})
    monkeypatch.setattr(github_pr, "github_request", fake)
    with pytest.raises(github_pr.PullRequestError) as caught:
        github_pr.open_pull_request("user-token", proposal_with({"findings": []}), {"app.py": "new"}, "m", "T", "B")
    message = str(caught.value)
    assert "while saving the changed files" in message
    assert "Third-party access" in message and "Check that it is public" not in message
    # Your own repository isn't a new fork: no waiting and retrying.
    assert sum(1 for m, path, _ in fake.calls if path.endswith("/git/trees")) == 1


def test_pull_requests_turned_off_stops_before_forking(monkeypatch):
    fake = FakeGitHub(False)
    real = fake.__call__

    def no_prs(path, **kwargs):
        data, link = real(path, **kwargs)
        return ({**data, "has_pull_requests": False} if path == "repos/o/r" else data), link

    monkeypatch.setattr(github_pr, "github_request", no_prs)
    with pytest.raises(github_pr.PullRequestError, match="doesn't accept pull requests"):
        github_pr.open_pull_request("user-token", proposal_with({"findings": []}), {"app.py": "new"}, "m", "T", "B")
    assert not any(method == "POST" for method, _, _ in fake.calls)   # no fork, no branch


def test_patch_applies_with_git(tmp_path):
    import shutil
    import subprocess
    contents = {"app.py": SOURCE, "lib/no_newline.py": "a = 1\nb = 2"}
    proposal = proposal_with({"findings": [
        {"file": "app.py", "line": 2, "severity": "high", "category": "bug", "title": "Zero division",
         "edits": [{"search": "    return a / b", "replace": "    return a / b if b else 0"}]},
        {"file": "lib/no_newline.py", "line": 2, "severity": "low", "category": "quality", "title": "Name",
         "edits": [{"search": "b = 2", "replace": "b = 3"}]},
    ]}, contents)
    changes, applied, _ = fixer.build_changes(proposal, ["F1", "F2"])
    patch = fixer.make_patch(proposal, changes)
    assert patch.startswith("# Fixes suggested by Repo Analyser for o/r")
    assert "diff --git a/app.py b/app.py" in patch and "\\ No newline at end of file" in patch
    if not shutil.which("git"):
        pytest.skip("git is not installed")
    for path, text in contents.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text)
    (tmp_path / "fixes.patch").write_text(patch)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "apply", "fixes.patch"], cwd=tmp_path, check=True)
    assert (tmp_path / "app.py").read_text() == changes["app.py"]
    assert (tmp_path / "lib/no_newline.py").read_text() == "a = 1\nb = 3"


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
