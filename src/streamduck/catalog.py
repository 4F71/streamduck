"""Programs the phone can choose from: five built-in ones and those added on the computer.

Programs are only added on the computer, with `streamduck programs`. The phone picks from this
list; it cannot add to it or send commands.
"""

import configparser
import os
import re
from pathlib import Path

from streamduck.apps import APPS, App
from streamduck.config import system_language
from streamduck.store import read_list, write_private

EXTRA_FILE = "programs.json"
MAX_EXTRA = 20
DESKTOP_ID = re.compile(r"[A-Za-z0-9][\w.@-]*")
SNAP_FOLDER = "/var/lib/snapd/desktop"


def desktop_folders() -> list[Path]:
    home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    shared = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    roots = dict.fromkeys([home, *shared.split(":"), SNAP_FOLDER])
    return [Path(root) / "applications" for root in roots if root]


def _read_name(path: Path) -> str | None:
    """Name of a program shown in the menu, or None if the entry is hidden or broken."""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read_string(path.read_text(encoding="utf-8"))
        entry = parser["Desktop Entry"]
    except OSError, UnicodeDecodeError, configparser.Error, KeyError:
        return None
    is_hidden = "true" in (entry.get("NoDisplay", ""), entry.get("Hidden", ""))
    if is_hidden or entry.get("Type") != "Application":
        return None
    return entry.get(f"Name[{system_language()}]") or entry.get("Name")


def installed(folders: list[Path] | None = None) -> dict[str, str]:
    """Installed programs: desktop ID -> name."""
    found: dict[str, str] = {}
    for folder in folders if folders is not None else desktop_folders():
        for path in sorted(folder.glob("*.desktop")):
            if path.stem in found or not DESKTOP_ID.fullmatch(path.stem):
                continue
            if name := _read_name(path):
                found[path.stem] = name
    return found


class Catalog:
    def __init__(self, path: Path) -> None:
        self._path = path

    def extras(self) -> dict[str, str]:
        items = read_list(self._path)
        return {item["id"]: item["name"] for item in items if DESKTOP_ID.fullmatch(item["id"])}

    def _save(self, extras: dict[str, str]) -> None:
        write_private(self._path, [{"id": key, "name": name} for key, name in extras.items()])

    def add(self, desktop_id: str, name: str) -> None:
        extras = {**self.extras(), desktop_id: name}
        if len(extras) > MAX_EXTRA:
            raise ValueError(f"You can add up to {MAX_EXTRA} programs.")
        self._save(extras)

    def remove(self, desktop_id: str) -> None:
        self._save({key: name for key, name in self.extras().items() if key != desktop_id})

    def apps(self) -> dict[str, App]:
        """The process of an added program is unknown, so the panel opens it but never closes it."""
        extras = {key: App(name, key) for key, name in self.extras().items() if key not in APPS}
        return {**APPS, **extras}
