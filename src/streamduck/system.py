"""CPU, memory, disk, network and the programs that use the most memory."""

import os
import time
from collections import Counter
from pathlib import Path

import psutil

TOP_COUNT = 10
STALE_SECONDS = 10  # Keep time with the screen off out of the averages.
PRIME_SECONDS = 0.1
PAGE_SIZE = os.sysconf("SC_PAGE_SIZE")
CPU_SENSORS = ("k10temp", "coretemp")
NAMES = {
    "firefox": "Firefox",
    "code": "VS Code",
    "spotify": "Spotify",
    "claude-desktop": "Claude Desktop",
    "gnome-shell": "GNOME",
    "keepassxc": "KeePassXC",
    "geary": "Geary",
    "chrome": "Chrome",
    "dockerd": "Docker",
    "epiphany": "GNOME Web",
}
# Processes that render or sandbox web pages; their memory counts toward the program that
# started them.
HELPERS = {"WebKitWebProcess", "WebKitNetworkProcess", "WebKitGPUProcess", "bwrap"}


def program_name(exe: str) -> str:
    path = Path(exe.removesuffix(" (deleted)"))
    if "/claude/versions/" in exe:
        return "Claude Code"
    if path.name == "electron" and "node_modules" in path.parts:
        folder = path.parts[path.parts.index("node_modules") - 1]
        return NAMES.get(folder, folder)
    return NAMES.get(path.name, path.name)


def _parent(process: Path) -> Path:
    # The name may contain spaces and brackets; the parent is the second field after the last ")".
    return process.parent / (process / "stat").read_text().rpartition(")")[2].split()[1]


def _owner_name(process: Path) -> str:
    exe = os.readlink(process / "exe")
    name = program_name(exe)
    if name in HELPERS:
        try:
            return _owner_name(_parent(process))
        except OSError:
            return name  # The program that started it has exited.
    return name


def program_sizes(proc: Path = Path("/proc")) -> Counter[str]:
    """Sum private pages only, so that shared memory is not counted twice."""
    totals: Counter[str] = Counter()
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            name = _owner_name(entry)
            _, resident, shared, *_ = (entry / "statm").read_text().split()
        except OSError, ValueError:
            continue  # The process has exited or belongs to another user.
        totals[name] += (int(resident) - int(shared)) * PAGE_SIZE
    return totals


def top_programs() -> list[dict]:
    return [{"name": name, "bytes": size} for name, size in program_sizes().most_common(TOP_COUNT)]


def find_cpu_sensor(root: Path = Path("/sys/class/hwmon")) -> Path | None:
    for device in sorted(root.glob("*")):
        try:
            if (device / "name").read_text().strip() in CPU_SENSORS:
                return device / "temp1_input"
        except OSError:
            continue
    return None


def read_temperature(sensor: Path | None) -> float | None:
    try:
        return int(sensor.read_text()) / 1000 if sensor else None
    except OSError, ValueError:
        return None


class System:
    def __init__(self) -> None:
        psutil.cpu_percent(percpu=True)
        self._sensor = find_cpu_sensor()
        self._net = (time.monotonic(), psutil.net_io_counters())

    def read(self) -> dict:
        if time.monotonic() - self._net[0] > STALE_SECONDS:
            psutil.cpu_percent(percpu=True)
            self._net = (time.monotonic(), psutil.net_io_counters())
            time.sleep(PRIME_SECONDS)
        cores = psutil.cpu_percent(percpu=True)
        memory, swap, disk = psutil.virtual_memory(), psutil.swap_memory(), psutil.disk_usage("/")
        return {
            "cpu": {
                "usage": sum(cores) / len(cores),
                "cores": cores,
                "temp": read_temperature(self._sensor),
            },
            "ram": {
                "total": memory.total,
                "used": memory.total - memory.available,
                "free": memory.free,
                "cache": memory.available - memory.free,
            },
            "swap": {"used": swap.used, "total": swap.total},
            "disk": {"free": disk.free, "total": disk.total},
            "net": self._net_rates(),
        }

    def _net_rates(self) -> dict:
        before, old = self._net
        now, new = time.monotonic(), psutil.net_io_counters()
        self._net = (now, new)
        seconds = max(now - before, 0.001)
        return {
            "down": max(0, new.bytes_recv - old.bytes_recv) / seconds,
            "up": max(0, new.bytes_sent - old.bytes_sent) / seconds,
        }
