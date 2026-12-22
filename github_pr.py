"""GitHub sign-in (OAuth) and opening a pull request from the signed-in user's account.

Everything goes through GitHub's REST API, so no git clone is needed:
fork if needed -> create a tree and commit -> create a branch -> open the pull request.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import config
from errors import AnalysisError
from github_api import github_request

# public_repo: create forks, branches, commits and pull requests on public repositories.
OAUTH_SCOPE = "public_repo"
FORK_WAIT_SECONDS = 40


def setting(name: str) -> str:
    return config.get(name)


def oauth_configured() -> bool:
    return bool(setting("GITHUB_CLIENT_ID") and setting("GITHUB_CLIENT_SECRET"))


def authorize_url(state: str, redirect_uri: str) -> str:
    return config.get("GITHUB_URL").rstrip("/") + "/login/oauth/authorize?" + urlencode({
        "client_id": setting("GITHUB_CLIENT_ID"),
        "redirect_uri": redirect_uri,
        "scope": OAUTH_SCOPE,
        "state": state,
        "allow_signup": "true",
    })


def exchange_code(code: str, redirect_uri: str) -> str:
    """Swap the one-time code from GitHub's redirect for an access token."""
    data = urlencode({
        "client_id": setting("GITHUB_CLIENT_ID"),
        "client_secret": setting("GITHUB_CLIENT_SECRET"),
        "code": code,
        "redirect_uri": redirect_uri,
    }).encode()
    request = Request(config.get("GITHUB_URL").rstrip("/") + "/login/oauth/access_token", data=data, method="POST",
                      headers={"Accept": "application/json", "User-Agent": "python-repository-analyser"})
    try:
        with urlopen(request, timeout=20) as response:
            payload = json.load(response)
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
        raise AnalysisError("Could not finish signing in with GitHub. Try again.") from exc
    token = payload.get("access_token")
    if not token:
        raise AnalysisError("GitHub sign-in was not completed. Try again.")
    return token


def get_user(token: str, scopes: list | None = None) -> dict:
    """The signed-in user. Pass a list as `scopes` to receive the token's OAuth scopes."""
    headers: dict = {}
    user, _ = github_request("user", token=token, response_headers=headers)
    if scopes is not None and "x-oauth-scopes" in headers:
        scopes.extend(s.strip() for s in headers["x-oauth-scopes"].split(",") if s.strip())
    return {"login": user.get("login"), "name": user.get("name") or "",
            "avatar_url": user.get("avatar_url"), "url": user.get("html_url")}


class PullRequestError(AnalysisError):
    """A step of opening the pull request failed; the message says which and what to do."""


def _step(label: str, advice_404: str, call):
    """Run one GitHub call of the flow, naming the step and the likely fix if it fails."""
    try:
        return call()
    except PullRequestError:
        raise
    except AnalysisError as exc:
        status = getattr(exc, "status", None)
        detail = str(exc)
        if status == 404:
            detail = advice_404
        elif status == 403:
            detail = ("GitHub refused access. If this repository belongs to an organisation, an owner may need "
                      "to approve Repo Analyser under the organisation's Settings → Third-party access. " + detail)
        error = PullRequestError(f"Couldn't open the pull request: GitHub said “not found” while {label}. {detail}"
                                 if status == 404 else f"Couldn't open the pull request while {label}. {detail}")
        error.status = status
        raise error from exc


def _when_fork_is_ready(forked: bool, call):
    """A just-created fork can be read before it accepts writes: retry those for a while."""
    if not forked:
        return call()
    deadline = time.monotonic() + FORK_WAIT_SECONDS
    while True:
        try:
            return call()
        except AnalysisError as exc:
            if getattr(exc, "status", None) not in (404, 409) or time.monotonic() > deadline:
                raise
            time.sleep(2)


def _wait_for_fork(full_name: str, token: str) -> None:
    deadline = time.monotonic() + FORK_WAIT_SECONDS
    while True:
        try:
            github_request(f"repos/{full_name}/commits?per_page=1", token=token)
            return
        except AnalysisError as exc:
            if time.monotonic() > deadline:
                raise AnalysisError("GitHub is still creating your fork. Wait a minute and try again.") from exc
            time.sleep(2)


def _create_branch(target: str, branch: str, commit_sha: str, token: str) -> str:
    for attempt in range(5):
        name = branch if attempt == 0 else f"{branch}-{attempt + 1}"
        try:
            github_request(f"repos/{target}/git/refs", method="POST", token=token,
                           body={"ref": f"refs/heads/{name}", "sha": commit_sha})
            return name
        except AnalysisError as exc:
            if getattr(exc, "status", None) != 422:  # 422: the branch name is taken
                raise
    raise AnalysisError("Could not create a branch name. Try again.")


def open_pull_request(token: str, proposal: dict, changes: dict, commit_message: str,
                      title: str, body: str) -> dict:
    """Commit `changes` on a new branch and open a pull request against the repository."""
    if not changes:
        raise AnalysisError("No changes to commit.")
    repo, base_branch, base_sha = proposal["repository"], proposal["branch"], proposal["base_sha"]
    scopes: list = []
    user = get_user(token, scopes)
    login = user["login"]
    # GitHub answers "not found" to writes the token isn't allowed to make, so check up front.
    if scopes and not {"public_repo", "repo"} & set(scopes):
        raise PullRequestError("Your GitHub sign-in isn't allowed to create pull requests (it's missing the "
                               "public_repo permission). Sign out, sign in again and approve the access.")

    info, _ = _step("reading the repository", f"Check that {repo} still exists and is public.",
                    lambda: github_request(f"repos/{repo}", token=token))
    if info.get("has_pull_requests") is False:
        raise PullRequestError(
            f"{repo} doesn't accept pull requests on GitHub: its maintainers turned them off. "
            "Download the fixes as a patch instead and send them the way the project asks.")
    can_push = bool((info.get("permissions") or {}).get("push"))
    in_org = (info.get("owner") or {}).get("type") == "Organization"
    write_404 = (f"Your sign-in can read {repo} but GitHub didn't let it write there. "
                 + ("An owner of the organisation may need to approve Repo Analyser under Settings → "
                    "Third-party access. " if in_org else "")
                 + "Try signing out and in again.")

    target, forked = repo, False
    if not can_push:
        fork, _ = _step("creating your fork", f"GitHub wouldn't fork {repo}: forking may be turned off for it.",
                        lambda: github_request(f"repos/{repo}/forks", method="POST", token=token,
                                               body={"default_branch_only": True}))
        target, forked = fork["full_name"], True
        login = (fork.get("owner") or {}).get("login") or login
        write_404 = (f"Your new fork {target} wasn't ready for changes yet. Wait a minute and try again; "
                     "your selection is kept.")
        _wait_for_fork(target, token)
        try:  # make sure the fork has the commit we built the fixes on
            github_request(f"repos/{target}/merge-upstream", method="POST", token=token,
                           body={"branch": base_branch})
        except AnalysisError:
            pass

    ready = lambda call: _when_fork_is_ready(forked, call)  # noqa: E731
    base_commit, _ = _step(
        "finding the commit the fixes were made on",
        f"The commit {base_sha[:7]} isn't in {target} any more: the branch may have been force-pushed. "
        "Run Fix with AI again.",
        lambda: ready(lambda: github_request(f"repos/{target}/git/commits/{base_sha}", token=token)))
    tree, _ = _step("saving the changed files", write_404, lambda: ready(lambda: github_request(
        f"repos/{target}/git/trees", method="POST", token=token, body={
            "base_tree": base_commit["tree"]["sha"],
            "tree": [{"path": path, "mode": proposal["modes"].get(path, "100644"),
                      "type": "blob", "content": content} for path, content in sorted(changes.items())],
        })))
    commit, _ = _step("creating the commit", write_404, lambda: ready(lambda: github_request(
        f"repos/{target}/git/commits", method="POST", token=token, body={
            "message": commit_message, "tree": tree["sha"], "parents": [base_sha],
        })))

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    branch = _step("creating the branch", write_404,
                   lambda: ready(lambda: _create_branch(target, f"repo-analyser/fixes-{stamp}", commit["sha"], token)))

    pr, _ = _step(
        "opening the pull request",
        f"GitHub couldn't open a pull request on {repo}"
        + (f" from {login}:{branch}" if forked else "") + ". Pull requests may be turned off for it.",
        lambda: github_request(f"repos/{repo}/pulls", method="POST", token=token, body={
            "title": title, "body": body, "base": base_branch,
            "head": f"{login}:{branch}" if forked else branch,
            "maintainer_can_modify": True,
        }))
    return {"url": pr["html_url"], "number": pr["number"], "branch": branch,
            "head_repository": target, "forked": forked, "commit": commit["sha"]}
