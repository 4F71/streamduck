"""Notification center: reports each crossed threshold and event once."""

import time
from dataclasses import dataclass
from pathlib import Path

from streamduck.store import read_json, write_private

MAX_NOTICES = 100
EVENT_MEMORY_SECONDS = 48 * 3600
RAM_PERCENT = 90
DISK_PERCENT = 90
CPU_DEGREES = 90
# An alert clears only this far below its limit, so hovering around it does not spam notices.
MARGIN = 5


@dataclass(frozen=True, slots=True)
class Alert:
    """Reported once for as long as `key` stays the same."""

    key: str
    title: str
    detail: str = ""
    level: str = "warning"  # info / warning / critical
    target: str = ""
    at: float | None = None  # When the event happened; None means now.


def _percent(part: float, whole: float) -> float:
    return 100 * part / whole if whole else 0


def system_alerts(system: dict, active: set[str]) -> list[Alert]:
    ram = _percent(system["ram"]["used"], system["ram"]["total"])
    disk = system["disk"]
    disk_used = 100 - _percent(disk["free"], disk["total"])
    checks = (
        ("ram", ram, RAM_PERCENT, f"RAM {ram:.0f}% full", "critical"),
        ("disk", disk_used, DISK_PERCENT, f"Disk {disk_used:.0f}% full", "critical"),
        (
            "cpu-temp",
            system["cpu"]["temp"] or 0,
            CPU_DEGREES,
            f"CPU {system['cpu']['temp'] or 0:.0f}°",
            "critical",
        ),
    )
    return [
        Alert(key, title, "", level, "system")
        for key, value, limit, title, level in checks
        if value >= limit - (MARGIN if key in active else 0)
    ]


def docker_alerts(entries: list[dict]) -> list[Alert]:
    return [
        Alert(
            f"docker:{item['title']}:{item['time']}",
            item["title"],
            item["detail"],
            "warning",
            "activity",
            item["time"],
        )
        for item in entries
        if not item["ok"]
    ]


def github_alerts(checks: list[dict]) -> list[Alert]:
    """Alerts for GitHub Actions results."""
    return [
        Alert(
            f"check:{item['id']}:{item['time']}",
            f"Actions: {item['repository']}",
            item["title"],
            "warning" if "fail" in item["title"].lower() else "info",
            "github",
            item["time"],
        )
        for item in checks
    ]


class NoticeCenter:
    def __init__(self, path: Path) -> None:
        self._path = path
        stored = read_json(path)
        stored = stored if isinstance(stored, dict) else {}
        self._notices: list[dict] = stored.get("notices", [])
        active = stored.get("active")
        # Key -> event time, or None for ongoing conditions.
        self._active: dict[str, float | None] = active if isinstance(active, dict) else {}

    @property
    def active(self) -> set[str]:
        return set(self._active)

    def update(self, alerts: list[Alert]) -> None:
        """Add new alerts. One that cleared is reported again if it comes back."""
        now = time.time()
        # Remember seen events while their source is unreadable, or they would be reported twice.
        remembered = {
            key: at
            for key, at in self._active.items()
            if at is not None and now - at < EVENT_MEMORY_SECONDS
        }
        active = {**remembered, **{alert.key: alert.at for alert in alerts}}
        if active == self._active:
            return
        fresh = [alert for alert in alerts if alert.key not in self._active]
        self._active = active
        self._append(fresh)

    def push(self, alert: Alert) -> None:
        """Report a one-off event."""
        self._append([alert])

    def _append(self, alerts: list[Alert]) -> None:
        now = time.time()
        added = [
            {
                "time": now if alert.at is None else alert.at,
                "title": alert.title,
                "detail": alert.detail,
                "level": alert.level,
                "target": alert.target,
                "read": False,
            }
            for alert in alerts
        ]
        merged = sorted([*added, *self._notices], key=lambda item: item["time"], reverse=True)
        self._notices = merged[:MAX_NOTICES]
        self._save()

    def mark_read(self) -> None:
        self._notices = [{**notice, "read": True} for notice in self._notices]
        self._save()

    def clear(self) -> None:
        self._notices = []
        self._save()

    def _save(self) -> None:
        write_private(self._path, {"notices": self._notices, "active": self._active})

    def state(self) -> dict:
        unread = sum(not notice["read"] for notice in self._notices)
        return {"items": self._notices, "unread": unread}
