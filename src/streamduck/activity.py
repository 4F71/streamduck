"""Activity history: panel actions, git reflogs and Docker events."""

import json
import re
import time
from pathlib import Path

import aiohttp

from streamduck.docker import SOCKET, TIMEOUT
from streamduck.store import read_list, write_private

MAX_ENTRIES = 300
MAX_SHOWN = 150
REFLOG_BYTES = 8192
REFLOG_LINES = 15
DOCKER_SECONDS = 24 * 3600
STOPPED_CODES = {"0", "137", "143"}  # Clean exit or a requested stop.
REFLOG = re.compile(r"> (?P<time>\d+) [+-]\d{4}\t(?P<what>[^:]*)(?:: (?P<detail>.*))?$")
GIT_NAMES = {
    "commit": "Commit",
    "pull": "Pull",
    "merge": "Merge",
    "checkout": "Switched branch",
    "rebase": "Rebase",
    "reset": "Reset",
    "clone": "Clone",
    "update by push": "Push",
}


def entry(category: str, title: str, detail: str = "", *, ok: bool = True, at=None) -> dict:
    return {
        "time": time.time() if at is None else at,
        "category": category,
        "title": title,
        "detail": detail,
        "ok": ok,
    }


class Journal:
    """Keeps the panel's own actions on disk."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._entries: list[dict] = read_list(path)

    def add(self, category: str, title: str, detail: str = "", *, ok: bool = True) -> None:
        self._entries = [*self._entries, entry(category, title, detail, ok=ok)][-MAX_ENTRIES:]
        write_private(self._path, self._entries)

    def entries(self) -> list[dict]:
        return self._entries


def _tail(path: Path) -> list[str]:
    try:
        with path.open("rb") as file:
            file.seek(max(0, path.stat().st_size - REFLOG_BYTES))
            return file.read().decode(errors="replace").splitlines()[-REFLOG_LINES:]
    except OSError:
        return []


def _git_entry(repository: str, line: str) -> dict | None:
    match = REFLOG.search(line)
    if match is None:
        return None
    name = GIT_NAMES.get(match["what"]) or GIT_NAMES.get(match["what"].split(" ")[0])
    if name is None:
        return None
    return entry("git", f"{repository}: {name}", match["detail"] or "", at=int(match["time"]))


def git_entries(root: Path) -> list[dict]:
    """Read the reflog files directly, without running git."""
    found = []
    for logs in root.glob("*/.git/logs"):
        repository = logs.parent.parent.name
        lines = _tail(logs / "HEAD")
        for path in (logs / "refs/remotes/origin").rglob("*"):
            if path.is_file():
                lines += [line for line in _tail(path) if line.endswith("\tupdate by push")]
        found += [item for line in lines if (item := _git_entry(repository, line))]
    return found


def docker_entry(event: dict) -> dict | None:
    attributes = event.get("Actor", {}).get("Attributes", {})
    name = attributes.get("name", "?")
    at = event.get("time", 0)
    match event.get("Action"):
        case "start":
            return entry("docker", f"{name} started", at=at)
        case "die":
            code = attributes.get("exitCode", "?")
            if code in STOPPED_CODES:
                return entry("docker", f"{name} stopped", at=at)
            return entry(
                "docker", f"{name} exited with an error", f"Exit code {code}", ok=False, at=at
            )
        case "destroy":
            return entry("docker", f"{name} removed", at=at)
    return None


async def docker_entries() -> list[dict]:
    now = int(time.time())
    parameters = {
        "since": str(now - DOCKER_SECONDS),
        "until": str(now),
        "filters": json.dumps({"type": ["container"], "event": ["start", "die", "destroy"]}),
    }
    try:
        async with (
            aiohttp.ClientSession(
                connector=aiohttp.UnixConnector(SOCKET), timeout=TIMEOUT
            ) as session,
            session.get("http://docker/events", params=parameters) as response,
        ):
            if response.status != 200:
                return []
            events = [json.loads(line) for line in (await response.text()).splitlines() if line]
    except aiohttp.ClientError, TimeoutError, ValueError:
        return []
    return [item for event in events if (item := docker_entry(event))]


def merge(*groups: list[dict]) -> list[dict]:
    """Newest entry first."""
    everything = [item for group in groups for item in group]
    return sorted(everything, key=lambda item: item["time"], reverse=True)[:MAX_SHOWN]
