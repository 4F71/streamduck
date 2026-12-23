"""Home screen layout: order of shortcuts and programs, and whether the cards are mirrored."""

from pathlib import Path

from streamduck.apps import APPS
from streamduck.catalog import Catalog
from streamduck.store import read_json, write_private

SLOTS = {"tools": 5, "apps": 5}
TOOLS = {
    "github": "GitHub",
    "workspace": "Folder",
    "activity": "Activity",
    "notices": "Alerts",
    "terminal": "Terminal",
    "words": "Words",
    "development": "Projects",
}


def pick(wanted: object, known: list[str], count: int) -> list[str]:
    """The first `count` known items; empty slots are filled in the default order."""
    chosen = [item for item in wanted if item in known] if isinstance(wanted, list) else []
    return list(dict.fromkeys([*chosen, *known]))[:count]


class Layout:
    def __init__(self, path: Path, catalog: Catalog) -> None:
        self._path = path
        self._catalog = catalog

    def read(self) -> dict:
        stored = read_json(self._path)
        stored = stored if isinstance(stored, dict) else {}
        apps = self._catalog.apps()
        return {
            "tools": pick(stored.get("tools"), list(TOOLS), SLOTS["tools"]),
            "apps": pick(stored.get("apps"), list(apps), SLOTS["apps"]),
            "mirrored": stored.get("mirrored") is True,
            "all_tools": [{"id": key, "name": name} for key, name in TOOLS.items()],
            "all_apps": [
                {"id": key, "name": app.name, "extra": key not in APPS} for key, app in apps.items()
            ],
        }

    def save(self, data: dict) -> bool:
        """Save the layout only if it is complete and every item is known."""
        known = {"tools": set(TOOLS), "apps": set(self._catalog.apps())}
        for group, allowed in known.items():
            items = data.get(group)
            if not isinstance(items, list) or len(items) != SLOTS[group]:
                return False
            if not all(isinstance(item, str) and item in allowed for item in items):
                return False
            if len(set(items)) != SLOTS[group]:
                return False
        if not isinstance(data.get("mirrored"), bool):
            return False
        write_private(self._path, {key: data[key] for key in ("tools", "apps", "mirrored")})
        return True
