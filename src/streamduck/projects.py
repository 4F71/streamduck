"""Projects on the development screen: their status and a fixed set of ways to open them.

Folders are only chosen on the computer, with `streamduck projects`. The phone opens a chosen
folder; it cannot add to the list or send commands.
"""

import asyncio
import re
import shutil
import time
from pathlib import Path

import psutil

from streamduck.apps import OPENER, TERMINAL, LaunchError, open_uri, run_detached
from streamduck.store import read_list, write_private

PROJECTS_FILE = "projects.json"
ENVIRONMENTS = (".venv", "venv")
CONFIG_LIMIT = 4096
REPEAT_SECONDS = 3  # A repeated tap within this time opens no second window.
# uv writes `version_info`, the venv module writes `version`.
VERSION = re.compile(r"^version(?:_info)?\s*=\s*(\d+(?:\.\d+)*)", re.MULTILINE)
EDITOR_ID = "code_code"
ACTIONS = {
    "code": "VS Code",
    "terminal": "Terminal",
    "claude": "Claude Code",
    "folder": "Folder",
}


class ProjectError(LaunchError):
    """A project error that can be shown to the user."""


def python_version(path: Path) -> str:
    """Python version of the project's virtual environment, or an empty string."""
    for name in ENVIRONMENTS:
        config = path / name / "pyvenv.cfg"
        if config.is_symlink() or not config.is_file():
            continue  # A symlink or named pipe from a repository could hang the service.
        try:
            with config.open(errors="replace") as file:
                text = file.read(CONFIG_LIMIT)
        except OSError:
            continue
        if match := VERSION.search(text):
            return match[1]
    return ""


def claude_folders() -> set[Path]:
    """Folders with an open Claude Code session."""
    processes = psutil.process_iter(["name", "cwd"])
    found = [item.info["cwd"] for item in processes if item.info["name"] == "claude"]
    return {Path(folder) for folder in found if folder}


def _program(command: str, name: str) -> str:
    path = shutil.which(command)
    if path is None:
        raise ProjectError(f"{name} is not installed on this computer.")
    return path


class Projects:
    def __init__(self, path: Path, root: Path) -> None:
        self._path = path
        self._root = root
        self._opened: dict[tuple[str, str], float] = {}
        self._lock = asyncio.Lock()

    def folders(self) -> list[str]:
        """Folders that can be chosen: those directly inside the workspace."""
        try:
            items = list(self._root.iterdir())
        except OSError:
            return []
        return sorted(
            (
                item.name
                for item in items
                if item.is_dir() and not item.is_symlink() and not item.name.startswith(".")
            ),
            key=str.casefold,
        )

    def chosen(self) -> list[str]:
        stored = read_list(self._path)
        return [name for name in self.folders() if name in stored]

    def toggle(self, names: list[str]) -> None:
        """Add the names that are not chosen yet and remove those that are."""
        chosen = set(self.chosen()) ^ (set(names) & set(self.folders()))
        write_private(self._path, sorted(chosen))

    def path(self, name: str) -> Path:
        if name not in self.chosen():
            raise ProjectError("This folder is not on the list.")
        return self._root / name

    async def read(self, git) -> list[dict]:
        names = await asyncio.to_thread(self.chosen)
        if not names:
            return []
        paths = [self._root / name for name in names]
        sessions = await asyncio.to_thread(claude_folders)
        versions = await asyncio.to_thread(lambda: [python_version(path) for path in paths])
        states = await asyncio.gather(*(git.summary(path) for path in paths))
        return [
            {
                "name": path.name,
                "python": version,
                "claude": any(folder.is_relative_to(path) for folder in sessions),
                **state,
            }
            for path, version, state in zip(paths, versions, states, strict=True)
        ]

    async def open(self, name: str, action: str) -> str:
        """Open the folder with one of the fixed actions and return the message for the phone."""
        path, title = self.path(name), ACTIONS[action]
        async with self._lock:
            opened_at = self._opened.get((name, action), float("-inf"))
            if time.monotonic() - opened_at >= REPEAT_SECONDS:
                await self._start(path, title, action)
                self._opened[name, action] = time.monotonic()
        return f"{name}: {title} opened"

    async def _start(self, path: Path, title: str, action: str) -> None:
        match action:
            case "code":
                await self._run(title, EDITOR_ID, _program("code", title), str(path))
            case "terminal":
                terminal = _program("ptyxis", title)
                await self._run(
                    title, TERMINAL.desktop_id, terminal, "--new-window", "-d", str(path)
                )
            case "claude":
                terminal, claude = _program("ptyxis", "Terminal"), _program("claude", title)
                await self._run(title, TERMINAL.desktop_id, terminal, "-d", str(path), "--", claude)
            case "folder":
                await open_uri(title, path.as_uri())

    @staticmethod
    async def _run(title: str, desktop_id: str, *command: str) -> None:
        await run_detached(title, *OPENER, "run", desktop_id, *command)
