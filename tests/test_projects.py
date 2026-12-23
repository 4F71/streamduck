import asyncio
import json
import os

import pytest

from streamduck import __main__ as cli
from streamduck import projects
from streamduck.apps import LaunchError
from streamduck.git_local import LocalGit
from streamduck.layout import TOOLS
from streamduck.projects import ProjectError, Projects, python_version

HOME = "/api/projects"


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "repos"
    for name in ("apple", "pear", ".hidden"):
        (root / name).mkdir(parents=True)
    (root / "note.txt").write_text("file")
    (root / "shortcut").symlink_to(tmp_path)
    return root


@pytest.fixture
def store(tmp_path, root):
    return Projects(tmp_path / "projects.json", root)


@pytest.fixture
def launched(monkeypatch):
    commands = []

    async def run(name, *command):
        commands.append((name, command))

    monkeypatch.setattr(projects, "run_detached", run)
    monkeypatch.setattr(projects.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(projects, "claude_folders", set)
    return commands


def test_only_folders_in_the_workspace_can_be_chosen(store, root):
    assert store.folders() == ["apple", "pear"]
    assert store.chosen() == []
    store.toggle(["apple", "../..", "shortcut", ".hidden"])
    assert store.chosen() == ["apple"]
    store.toggle(["apple", "pear"])
    assert store.chosen() == ["pear"]


def test_deleted_or_hand_written_folder_is_not_opened(store, tmp_path, root):
    names = ["apple", "..", "/etc", "shortcut", 5, None]
    (tmp_path / "projects.json").write_text(json.dumps(names))
    assert store.chosen() == ["apple"]
    for name in ("..", "/etc", "shortcut", "pear", ""):
        with pytest.raises(ProjectError):
            store.path(name)
    (root / "apple").rmdir()
    assert store.chosen() == []


def test_missing_workspace_gives_empty_list(tmp_path):
    assert Projects(tmp_path / "p.json", tmp_path / "missing").folders() == []


@pytest.mark.parametrize(
    ("folder", "text", "expected"),
    [
        (".venv", "home = /usr/bin\nversion_info = 3.14.4\n", "3.14.4"),
        ("venv", "version = 3.12.3\n", "3.12.3"),
        (".venv", "home = /usr/bin\n", ""),
        ("other", "version = 3.12.3\n", ""),
    ],
)
def test_python_version_of_environment_is_read(tmp_path, folder, text, expected):
    (tmp_path / folder).mkdir()
    (tmp_path / folder / "pyvenv.cfg").write_text(text)
    assert python_version(tmp_path) == expected


async def test_claude_in_a_subfolder_counts_for_the_project(store, root, monkeypatch):
    store.toggle(["apple", "pear"])
    monkeypatch.setattr(projects, "claude_folders", lambda: {root / "apple" / "src"})
    items = await store.read(LocalGit(root))
    assert [(item["name"], item["claude"], item["branch"]) for item in items] == [
        ("apple", True, ""),
        ("pear", False, ""),
    ]


@pytest.mark.parametrize(
    ("action", "command"),
    [
        ("code", ("/bin/code", "{path}")),
        ("terminal", ("/bin/ptyxis", "--new-window", "-d", "{path}")),
        ("claude", ("/bin/ptyxis", "-d", "{path}", "--", "/bin/claude")),
    ],
)
async def test_action_runs_fixed_command_in_chosen_folder(store, root, launched, action, command):
    store.toggle(["apple"])
    await store.open("apple", action)
    expected = tuple(part.format(path=root / "apple") for part in command)
    assert launched[0][1][-len(expected) :] == expected


async def test_program_that_is_not_installed_is_reported(store, launched, monkeypatch):
    store.toggle(["apple"])
    monkeypatch.setattr(projects.shutil, "which", lambda name: None)
    with pytest.raises(ProjectError, match="not installed"):
        await store.open("apple", "code")
    assert launched == []


async def test_phone_opens_chosen_folder_and_it_is_logged(client, paired, services, launched):
    services.projects.toggle(["apple"])
    listed = await (await client.get(HOME, headers=paired)).json()
    assert [item["name"] for item in listed["items"]] == ["apple"]
    response = await client.post(f"{HOME}/apple/code", headers=paired, json={})
    assert await response.json() == {"message": "apple: VS Code opened"}
    assert services.journal.entries()[-1]["title"] == "apple: VS Code opened"
    assert len(launched) == 1


@pytest.mark.parametrize(
    "path", ["pear/code", "apple/rm", "%2E%2E/code", "..%2Fapple/code", "apple/code%20."]
)
async def test_unchosen_folder_and_unknown_action_do_nothing(
    client, paired, services, launched, path
):
    services.projects.toggle(["apple"])
    response = await client.post(f"{HOME}/{path}", headers=paired, json={})
    assert response.status == 404
    assert launched == []


async def test_failed_open_is_logged_as_error(client, paired, services, monkeypatch):
    async def fail(name, *command):
        raise LaunchError(f"Could not open {name}.")

    services.projects.toggle(["apple"])
    monkeypatch.setattr(projects, "run_detached", fail)
    monkeypatch.setattr(projects.shutil, "which", lambda name: f"/bin/{name}")
    response = await client.post(f"{HOME}/apple/terminal", headers=paired, json={})
    assert response.status == 502
    assert services.journal.entries()[-1]["ok"] is False


async def test_unpaired_device_cannot_list_or_open_projects(client, local, paired):
    assert (await client.get(HOME, headers=local)).status == 401
    assert (await client.post(f"{HOME}/apple/code", headers=local, json={})).status == 401
    foreign = {**paired, "Origin": "https://evil.example"}
    assert (await client.post(f"{HOME}/apple/code", headers=foreign, json={})).status == 403


def test_folders_are_chosen_by_number_on_the_computer(store, monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda _: "2 9 x")
    with pytest.raises(SystemExit):
        cli.edit_projects(store)
    assert store.chosen() == []
    monkeypatch.setattr("builtins.input", lambda _: "2, 1")
    cli.edit_projects(store)
    assert store.chosen() == ["apple", "pear"]
    monkeypatch.setattr("builtins.input", lambda _: "1")
    cli.edit_projects(store)
    assert store.chosen() == ["pear"]
    assert "2. pear - selected" in capsys.readouterr().out


def test_projects_can_be_added_to_the_home_screen():
    assert TOOLS["development"] == "Projects"


def test_folders_of_running_claude_sessions_are_found(monkeypatch, tmp_path):
    class Process:
        def __init__(self, name, cwd):
            self.info = {"name": name, "cwd": cwd}

    found = [Process("claude", str(tmp_path)), Process("claude", None), Process("zsh", "/")]
    monkeypatch.setattr(projects.psutil, "process_iter", lambda fields: found)
    assert projects.claude_folders() == {tmp_path}


def test_symlinked_or_piped_environment_file_is_not_read(tmp_path):
    (tmp_path / ".venv").mkdir()
    secret = tmp_path / "secret"
    secret.write_text("version = 9.9.9\n")
    config = tmp_path / ".venv" / "pyvenv.cfg"
    config.symlink_to(secret)
    assert python_version(tmp_path) == ""
    config.unlink()
    os.mkfifo(config)
    assert python_version(tmp_path) == ""


async def test_repeated_tap_does_not_open_a_second_window(store, launched):
    store.toggle(["apple", "pear"])
    first, second = await asyncio.gather(
        store.open("apple", "terminal"), store.open("apple", "terminal")
    )
    assert first == second == "apple: Terminal opened"
    assert len(launched) == 1
    await store.open("pear", "terminal")
    assert len(launched) == 2


async def test_failed_open_can_be_retried_at_once(store, launched, monkeypatch):
    store.toggle(["apple"])
    working = projects.run_detached

    async def fail(name, *command):
        raise LaunchError("failed")

    monkeypatch.setattr(projects, "run_detached", fail)
    with pytest.raises(LaunchError):
        await store.open("apple", "code")
    monkeypatch.setattr(projects, "run_detached", working)
    await store.open("apple", "code")
    assert len(launched) == 1
