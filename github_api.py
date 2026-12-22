"""GitHub's REST API: repository facts, the file tree, file excerpts and the paged lists
(open issues, open pull requests, workflows and contributors).
"""
from __future__ import annotations

import base64
import json
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import PurePosixPath
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

import config
from errors import AnalysisError

MAX_SAMPLE_BYTES = 100_000
PARALLEL_REQUESTS = 4   # GitHub requests made at the same time; GitHub asks clients to keep this low
EXCERPT_CHARS = 2200

SOURCE_EXTENSIONS = {
    ".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".kt",
    ".php", ".rb", ".cs", ".dart", ".swift", ".c", ".cpp",
}
MANIFEST_NAMES = {
    "package.json", "pyproject.toml", "requirements.txt", "go.mod", "Cargo.toml",
    "pom.xml", "build.gradle", "build.gradle.kts", "Gemfile", "composer.json",
    "pubspec.yaml",
}
ENTRY_STEMS = {"main", "app", "index", "server"}
SKIP_DIRS = re.compile(r"(^|/)(vendor|dist|build|node_modules|generated)/|\.min\.")
TEST_PATTERN = re.compile(r"(^|/)(tests?|__tests__|spec)/|[._](test|spec)\.|(^|/)test_|Test\.\w+$")
CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def repository_name(value: str) -> str:
    """Accept owner/repo or an HTTPS GitHub repository URL; return owner/repo."""
    value = (value or "").strip().rstrip("/").removesuffix(".git")
    for prefix in ("https://github.com/", "http://github.com/", "github.com/"):
        value = value.removeprefix(prefix)
    if not re.fullmatch(r"[\w-]+/[\w.-]+", value, re.ASCII) or value.split("/")[1] in (".", ".."):
        raise AnalysisError("Use owner/repo or https://github.com/owner/repo")
    return value


def github_request(path: str, *, method: str = "GET", body=None,
                   token: str | None = None, response_headers: dict | None = None) -> tuple[object, str]:
    """Call the GitHub API (path relative to api.github.com). Returns (json, Link header).

    Reads use the server's GITHUB_TOKEN. Writes pass the signed-in user's token.
    Pass a dict as `response_headers` to receive the response's headers (lower-case names).
    """
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "python-repository-analyser",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    auth = token if token is not None else config.get("GITHUB_TOKEN")
    if auth:
        headers["Authorization"] = f"Bearer {auth}"
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    api = config.get("GITHUB_API_URL").rstrip("/") + "/"
    request = Request(api + path, data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=30) as response:
            if response_headers is not None:
                response_headers.update({k.lower(): v for k, v in response.headers.items()})
            raw = response.read()
            return (json.loads(raw) if raw else []), response.headers.get("Link", "")
    except HTTPError as exc:
        reason = {
            401: "GitHub rejected the token. Sign in again.",
            403: "Access denied or GitHub API rate limit reached. Try again later.",
            404: "Repository, branch or file not found. Check that it is public.",
            409: "Repository may be empty.",
            422: "GitHub rejected the request.",
            429: "GitHub API rate limit reached. Try again later.",
        }.get(exc.code, "GitHub request failed.")
        if method != "GET" or exc.code == 422:
            try:
                message = json.loads(exc.read() or b"{}").get("message")
            except (ValueError, AttributeError, OSError):
                message = None
            if message:
                reason += f" GitHub said: {CONTROL_CHARS.sub('', str(message))[:200]}"
        error = AnalysisError(f"GitHub HTTP {exc.code}. {reason}")
        error.status = exc.code
        raise error from exc
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        raise AnalysisError("Could not reach GitHub. Try again shortly.") from exc


def github_get(path: str):
    """GET repos/<path>."""
    return github_request("repos/" + path)[0]


def fetch_repository_info(repo: str) -> dict:
    data = github_get(repo)
    if data.get("private") is not False:
        raise AnalysisError("Only public repositories are supported.")
    return {
        "repository": data["full_name"],
        "url": data.get("html_url"),
        "description": (data.get("description") or "")[:500],
        "branch": data["default_branch"],
        "primary_language": data.get("language"),
        "stars": data.get("stargazers_count"),
        "forks": data.get("forks_count"),
        "open_issues": data.get("open_issues_count"),
        "last_push_utc": data.get("pushed_at"),
        "archived": data.get("archived"),
        "license": (data.get("license") or {}).get("name"),
        # Maintainers can turn these off, e.g. when GitHub is only a mirror of their own tracker.
        "pull_requests_enabled": data.get("has_pull_requests") is not False,
        "issues_enabled": data.get("has_issues") is not False,
    }


def inspect_tree(repo: str, branch: str) -> tuple[dict, dict]:
    tree = github_get(f"{repo}/git/trees/{quote(branch, safe='')}?recursive=1")
    files = {
        item["path"]: item
        for item in tree.get("tree", [])
        if item.get("type") == "blob" and item.get("mode") != "120000"
    }
    groups = defaultdict(list)
    for path, item in files.items():
        if item.get("size", 0) > 0:
            groups[item["sha"]].append(path)
    duplicates = [paths for paths in groups.values() if len(paths) > 1]

    tests = [p for p in files if TEST_PATTERN.search(p)]
    readmes = [p for p in files if re.fullmatch(r"readme(?:\.\w+)?", p, re.I)]
    workflows = [p for p in files if re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", p)]
    manifests = [p for p in files if PurePosixPath(p).name in MANIFEST_NAMES]
    extensions = Counter(PurePosixPath(p).suffix for p in files if PurePosixPath(p).suffix)

    facts = {
        "tree_sha": tree.get("sha"),
        "partial_tree": bool(tree.get("truncated", False)),
        "files_seen": len(files),
        "top_level_entries": sorted({p.split("/")[0] for p in files})[:35],
        "common_extensions": dict(extensions.most_common(10)),
        "root_readmes": readmes[:3],
        "possible_test_files": len(tests),
        "test_examples": tests[:5],
        "workflow_examples": workflows[:5],
        "manifest_examples": manifests[:10],
        "identical_file_groups": len(duplicates),
        "identical_file_examples": [g[:3] for g in duplicates[:3]],
    }
    return facts, files


def read_samples(repo: str, files: dict, facts: dict) -> tuple[dict, list]:
    """Fetch the README, package.json and a few likely entry-point source files."""
    candidates = [*facts["root_readmes"][:1], "package.json"]
    source = [
        p for p in files
        if PurePosixPath(p).suffix in SOURCE_EXTENSIONS and not SKIP_DIRS.search(p)
    ]
    source.sort(key=lambda p: (PurePosixPath(p).stem.lower() not in ENTRY_STEMS, len(p), p))
    candidates += [p for p in source if files[p].get("size", 0) <= MAX_SAMPLE_BYTES][:3]

    candidates = list(dict.fromkeys(p for p in candidates if p in files))
    wanted = [p for p in candidates if files[p].get("size", 0) <= MAX_SAMPLE_BYTES]
    warnings = [f"Skipped large file {p}" for p in candidates if p not in wanted]

    def fetch(path):   # the files are fetched at the same time, which is several times faster
        try:
            return github_get(f"{repo}/git/blobs/{files[path]['sha']}")
        except AnalysisError as exc:
            return exc

    with ThreadPoolExecutor(max_workers=PARALLEL_REQUESTS) as pool:
        blobs = list(pool.map(fetch, wanted))

    samples = {}
    for path, blob in zip(wanted, blobs):
        try:
            if isinstance(blob, AnalysisError):
                raise ValueError(str(blob))
            content = base64.b64decode(blob["content"]).decode("utf-8")
            if path == "package.json":
                package = json.loads(content)
                if not isinstance(package, dict):
                    raise ValueError("Invalid manifest")
                for key in ("dependencies", "devDependencies", "scripts"):
                    if isinstance(package.get(key), dict):
                        facts[key] = sorted(package[key])[:40]
            else:
                samples[path] = content[:EXCERPT_CHARS]
        except (ValueError, KeyError, TypeError, UnicodeDecodeError):
            warnings.append(f"Could not read {path}")
    return samples, warnings


LIST_KINDS = ("issues", "pull_requests", "workflows", "contributors")
PER_PAGE = {"issues": 10, "pull_requests": 10, "workflows": 10, "contributors": 12}
MAX_PAGE = 100


def _activity_item(item: dict, is_pr: bool) -> dict:
    """Keep only what the page shows. Titles come from strangers, so they stay plain text."""
    entry = {
        "number": item.get("number"),
        "title": CONTROL_CHARS.sub("", str(item.get("title") or ""))[:200],
        "author": (item.get("user") or {}).get("login"),
        "created_utc": item.get("created_at"),
        "updated_utc": item.get("updated_at"),
        "labels": [str(label.get("name"))[:40] for label in item.get("labels") or []
                   if isinstance(label, dict)][:5],
        "url": item.get("html_url"),
    }
    if is_pr:
        entry["draft"] = bool(item.get("draft"))
        entry["base"] = (item.get("base") or {}).get("ref")
        entry["head"] = (item.get("head") or {}).get("label")
    else:
        entry["comments"] = item.get("comments", 0)
    return entry


def _last_page(link: str):
    match = re.search(r'[?&]page=(\d+)[^>]*>;\s*rel="last"', link or "")
    return int(match.group(1)) if match else None


def _page_result(kind: str, items: list, page: int, link: str = "", total=None) -> dict:
    per_page = PER_PAGE[kind]
    if total is not None:
        total_pages = max(1, -(-min(total, 1000) // per_page))
        has_next = page < total_pages
    else:
        has_next = 'rel="next"' in (link or "")
        last = _last_page(link)
        total_pages = last if last else (page if not has_next else None)
    if total_pages:
        total_pages = min(total_pages, MAX_PAGE)  # the API serves at most MAX_PAGE pages
        has_next = has_next and page < total_pages
    return {"kind": kind, "items": items, "page": page, "per_page": per_page,
            "total": total, "total_pages": total_pages, "has_next": has_next}


def _workflow_entry(wf: dict, run) -> dict:
    return {
        "name": CONTROL_CHARS.sub("", str(wf.get("name") or wf.get("path") or ""))[:120],
        "path": wf.get("path"),
        "state": wf.get("state"),
        "url": wf.get("html_url"),
        "latest_run": None if not run else {
            "status": run.get("status"),
            "conclusion": run.get("conclusion"),
            "event": run.get("event"),
            "branch": run.get("head_branch"),
            "created_utc": run.get("created_at"),
            "url": run.get("html_url"),
        },
    }


def _contributor_entry(item: dict) -> dict:
    return {
        "login": str(item["login"])[:60],
        "avatar_url": item.get("avatar_url"),
        "url": item.get("html_url"),
        "commits": item.get("contributions", 0),
        "bot": item.get("type") == "Bot" or str(item["login"]).endswith("[bot]"),
    }


def list_page(repo: str, kind: str, page: int = 1) -> dict:
    """One page of open issues, open pull requests, workflows or contributors."""
    if kind not in LIST_KINDS:
        raise AnalysisError("Unknown list.")
    page = max(1, min(int(page), MAX_PAGE))
    per = PER_PAGE[kind]
    paging = f"per_page={per}&page={page}"

    if kind == "issues":
        # The search API counts issues without pull requests, so pages are full and totals exact.
        query = quote(f"repo:{repo} is:issue is:open", safe="")
        try:
            data, _ = github_request(f"search/issues?q={query}&sort=updated&order=desc&{paging}")
            items = [_activity_item(i, False) for i in data.get("items", []) if isinstance(i, dict)]
            return _page_result(kind, items, page, total=int(data.get("total_count", 0)))
        except (AnalysisError, AttributeError):
            # Search has its own, lower rate limit. Fall back to the issues list, which
            # mixes in pull requests, so a page may hold fewer than PER_PAGE issues.
            data, link = github_request(
                f"repos/{repo}/issues?state=open&sort=updated&direction=desc&{paging}")
            items = [_activity_item(i, False) for i in data
                     if isinstance(i, dict) and "pull_request" not in i]
            return _page_result(kind, items, page, link)

    if kind == "pull_requests":
        data, link = github_request(
            f"repos/{repo}/pulls?state=open&sort=updated&direction=desc&{paging}")
        items = [_activity_item(i, True) for i in data if isinstance(i, dict)]
        return _page_result(kind, items, page, link)

    if kind == "contributors":
        data, link = github_request(f"repos/{repo}/contributors?{paging}")
        items = [_contributor_entry(i) for i in (data if isinstance(data, list) else [])
                 if isinstance(i, dict) and i.get("login")]
        return _page_result(kind, items, page, link)

    # workflows
    data, _ = github_request(f"repos/{repo}/actions/workflows?{paging}")
    workflows = data.get("workflows") or [] if isinstance(data, dict) else []
    latest = {}
    if workflows:
        try:
            runs, _ = github_request(f"repos/{repo}/actions/runs?per_page=100")
            for run in runs.get("workflow_runs") or []:  # newest first
                latest.setdefault(run.get("workflow_id"), run)
        except (AnalysisError, AttributeError):
            pass
    items = [_workflow_entry(wf, latest.get(wf.get("id"))) for wf in workflows]
    return _page_result(kind, items, page, total=int(data.get("total_count", len(items))))


TURNED_OFF = {
    "issues": "Issues are turned off for this repository on GitHub. The project likely uses its own tracker.",
    "pull_requests": "Pull requests are turned off for this repository on GitHub. "
                     "Check the project's contributing guide for how it takes changes.",
}


def fetch_lists(repo: str, open_issues_and_prs=None, turned_off=()) -> tuple[dict, list]:
    """First page of every list. Failures become warnings, not errors.

    Kinds in `turned_off` (disabled by the maintainers) aren't requested: they say so instead.
    """
    def first_page(kind):
        try:
            return list_page(repo, kind, 1)
        except AnalysisError as exc:
            return exc

    wanted = [kind for kind in LIST_KINDS if kind not in turned_off]
    with ThreadPoolExecutor(max_workers=PARALLEL_REQUESTS) as pool:   # all four lists at once
        pages = dict(zip(wanted, pool.map(first_page, wanted)))

    lists, warnings = {}, []
    for kind in LIST_KINDS:
        page = pages.get(kind)
        if isinstance(page, dict):
            lists[kind] = page
            continue
        lists[kind] = _page_result(kind, [], 1, total=0)
        if kind in turned_off:
            lists[kind]["turned_off"] = TURNED_OFF[kind]
        else:
            lists[kind]["error"] = str(page)
            warnings.append(f"Could not list {kind.replace('_', ' ')}: {page}")
    # GitHub's open_issues_count covers issues and pull requests together.
    prs, issues = lists["pull_requests"], lists["issues"]
    if (prs["total"] is None and issues["total"] is not None
            and isinstance(open_issues_and_prs, int) and "error" not in prs):
        prs["total"] = max(open_issues_and_prs - issues["total"], len(prs["items"]))
        prs["total_pages"] = min(MAX_PAGE, max(1, -(-prs["total"] // prs["per_page"])))
    return lists, warnings
