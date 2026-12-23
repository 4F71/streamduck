import time
from datetime import UTC, datetime

import pytest

from streamduck.github import BRANCH, GitHub, GitHubError, to_check_notices, to_detail


@pytest.fixture
def github(monkeypatch):
    calls = []
    client = GitHub()
    client._known = frozenset({"owner/repo"})

    async def request(method, path, body=None):
        calls.append((method, path, body))
        if path.endswith("/issues"):
            return {"number": 7}
        if "/git/ref/" in path:
            return {"object": {"sha": "abc"}}
        return {"default_branch": "main"}

    async def overview():
        return {}

    monkeypatch.setattr(client, "_request", request)
    monkeypatch.setattr(client, "overview", overview)
    client.calls = calls
    return client


async def test_repositories_of_others_are_refused(github):
    for work in (
        github.merge("other/repo", 1),
        github.create_issue("other/repo", "x", ""),
        github.page("other/repo", ""),
        github.detail("other/repo"),
    ):
        with pytest.raises(GitHubError):
            await work
    assert github.calls == []


async def test_allowed_actions_reach_the_right_endpoint(github):
    assert await github.create_issue("owner/repo", "Title", "") == "Issue #7 created"
    await github.merge("owner/repo", 3)
    await github.close_pull("owner/repo", 4)
    await github.create_branch("owner/repo", "feat/x")
    assert ("PUT", "/repos/owner/repo/pulls/3/merge", {}) in github.calls
    assert ("PATCH", "/repos/owner/repo/pulls/4", {"state": "closed"}) in github.calls
    assert github.calls[-1][2] == {"ref": "refs/heads/feat/x", "sha": "abc"}


@pytest.mark.parametrize("name", ["-x", "a..b", "a b", "a/", "../x", "a//b", "a.", ""])
def test_invalid_branch_name_is_rejected(name):
    assert not BRANCH.fullmatch(name)


async def test_only_known_pages_can_be_opened(github):
    assert await github.page("owner/repo", "pull/3") == "https://github.com/owner/repo/pull/3"
    for page in ("settings", "tree/../..", "https://evil.example", "pull/3?x=1"):
        with pytest.raises(GitHubError):
            await github.page("owner/repo", page)


def test_empty_repository_is_read():
    empty = {"nodes": []}
    detail = to_detail(
        {
            "nameWithOwner": "o/r",
            "defaultBranchRef": None,
            "refs": empty,
            "issues": empty,
            "pullRequests": empty,
        },
        [],
    )
    assert detail["commits"] == []
    assert detail["default"] == ""


def test_only_recent_actions_results_are_kept():
    def item(kind, updated):
        return {
            "id": "1",
            "updated_at": updated,
            "subject": {"type": kind, "title": "CI failed"},
            "repository": {"name": "r"},
        }

    fresh = datetime.now(UTC).isoformat()
    items = [
        item("CheckSuite", fresh),
        item("Issue", fresh),
        item("CheckSuite", "2020-01-01T00:00:00Z"),
    ]
    assert len(to_check_notices(items, time.time())) == 1
