import pytest

from streamduck import apps, server
from streamduck.apps import LaunchError
from streamduck.git_local import GitError

GIT = "/api/git/owner/repo"
GITHUB = "/api/github/owner/repo"


@pytest.mark.parametrize(
    "path",
    [
        f"{GIT}/push",
        f"{GITHUB}/merge",
        "/api/workspace",
        "/api/terminal",
        "/api/notices/clear",
        "/api/apps/geary",
    ],
)
async def test_unpaired_or_foreign_request_cannot_act(client, local, paired, path):
    assert (await client.post(path, headers=local, json={})).status == 401
    foreign = {**paired, "Origin": "https://evil.example"}
    assert (await client.post(path, headers=foreign, json={})).status == 403


@pytest.mark.parametrize("path", [GIT, GITHUB, "/api/activity"])
async def test_unpaired_device_cannot_read_repositories(client, local, path):
    assert (await client.get(path, headers=local)).status == 401


async def test_git_result_goes_to_history_and_notices(client, paired, services):
    response = await client.post(f"{GIT}/push", headers=paired, json={})
    assert await response.json() == {"message": "push done"}
    assert services.journal.entries()[-1]["title"] == "repo: git push"
    assert services.notices.state()["items"][0]["level"] == "info"


@pytest.mark.parametrize(("action", "is_refreshed"), [("commit", True), ("stage", False)])
async def test_repository_list_refreshes_only_when_it_changes(
    client, paired, services, monkeypatch, action, is_refreshed
):
    refreshed = []
    monkeypatch.setattr(services.hub, "refresh", refreshed.append)
    await client.post(f"{GIT}/{action}", headers=paired, json={})
    assert ("github" in refreshed) is is_refreshed


async def test_failed_action_is_reported_with_its_reason(client, paired, services):
    services.git.error = GitError("Remote rejected the pull")
    response = await client.post(f"{GIT}/pull", headers=paired, json={})
    assert response.status == 502
    assert await response.text() == "Remote rejected the pull"
    assert services.journal.entries()[-1]["ok"] is False
    assert services.notices.state()["items"][0]["level"] == "warning"


@pytest.mark.parametrize("action", ["reset", "clean", "push --force"])
async def test_unlisted_git_action_is_not_found(client, paired, action):
    assert (await client.post(f"{GIT}/{action}", headers=paired, json={})).status == 404


@pytest.mark.parametrize(
    ("action", "data"),
    [
        ("merge", {}),
        ("merge", {"number": True}),
        ("merge", {"number": "3"}),
        ("close", {"number": 0}),
        ("issue", {"title": ""}),
        ("issue", {"title": "x" * 201}),
        ("branch", []),
    ],
)
async def test_malformed_github_request_is_rejected(client, paired, action, data):
    response = await client.post(f"{GITHUB}/{action}", headers=paired, json=data)
    assert response.status == 400


async def test_workspace_opens_and_failure_is_reported(client, paired, services, monkeypatch):
    async def opened():
        return "Folder opened"

    async def failed():
        raise LaunchError("x")

    monkeypatch.setattr(server, "toggle_workspace", opened)
    assert (await client.post("/api/workspace", headers=paired)).status == 200
    monkeypatch.setattr(server, "toggle_workspace", failed)
    assert (await client.post("/api/workspace", headers=paired)).status == 502
    assert [item["ok"] for item in services.journal.entries()] == [True, False]


async def test_notices_can_be_read_and_cleared(client, paired, services):
    await client.post(f"{GIT}/push", headers=paired, json={})
    await client.post("/api/notices/read", headers=paired)
    assert services.notices.state()["unread"] == 0
    await client.post("/api/notices/clear", headers=paired)
    assert services.notices.state()["items"] == []


@pytest.mark.parametrize("minimized", [True, False])
async def test_workspace_is_minimized_in_front_and_opened_otherwise(monkeypatch, minimized):
    opened = []

    async def fake_minimize(*window):
        assert window == ("org.gnome.Nautilus", apps.WORKSPACE.name)
        return minimized

    async def fake_open(name, uri):
        opened.append(uri)

    monkeypatch.setattr(apps, "minimize", fake_minimize)
    monkeypatch.setattr(apps, "open_uri", fake_open)
    message = await apps.toggle_workspace()
    assert message == ("Folder minimized" if minimized else "Folder opened")
    assert len(opened) == (0 if minimized else 1)


@pytest.mark.parametrize(
    ("is_front", "message", "launches"),
    [(False, "Terminal brought to front", ["org.gnome.Ptyxis"]), (True, "Terminal minimized", [])],
)
async def test_terminal_is_minimized_in_front_and_raised_otherwise(
    client, paired, services, monkeypatch, is_front, message, launches
):
    launched = []

    async def fake_minimize(*window):
        assert window == ("ptyxis",)
        return is_front

    async def launch(app):
        launched.append(app.desktop_id)

    monkeypatch.setattr(apps, "minimize", fake_minimize)
    monkeypatch.setattr(apps, "launch", launch)
    response = await client.post("/api/terminal", headers=paired)
    assert await response.json() == {"message": message}
    assert launched == launches
    assert services.journal.entries()[-1]["title"] == message


async def test_terminal_launch_failure_is_reported(client, paired, services, monkeypatch):
    async def fail(app):
        raise LaunchError("missing")

    async def not_front(*window):
        return False

    monkeypatch.setattr(apps, "minimize", not_front)
    monkeypatch.setattr(apps, "launch", fail)
    response = await client.post("/api/terminal", headers=paired)
    assert (response.status, await response.text()) == (502, "Could not open the terminal.")
    assert services.journal.entries()[-1]["ok"] is False
