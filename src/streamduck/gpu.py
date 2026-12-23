"""NVIDIA GPU readings. Never wakes a sleeping GPU and lets an idle one fall asleep."""

import asyncio
import time
from pathlib import Path

PCI_DEVICES = Path("/sys/bus/pci/devices")
QUERY = "utilization.gpu,temperature.gpu,memory.used,memory.total"
QUERY_TIMEOUT_SECONDS = 5
IDLE_VRAM_MIB = 100
IDLE_SAMPLES = 2
IDLE_PAUSE_SECONDS = 30


def find_nvidia(root: Path = PCI_DEVICES) -> Path | None:
    for device in sorted(root.glob("*")):
        try:
            vendor = (device / "vendor").read_text().strip()
            kind = (device / "class").read_text().strip()
        except OSError:
            continue
        if vendor == "0x10de" and kind.startswith("0x03"):
            return device
    return None


def parse(line: str) -> dict | None:
    try:
        usage, temperature, used, total = (float(part) for part in line.split(","))
    except ValueError:
        return None
    return {"state": "active", "usage": usage, "temp": temperature, "used": used, "total": total}


async def query_nvidia_smi() -> dict | None:
    try:
        process = await asyncio.create_subprocess_exec(
            "nvidia-smi", f"--query-gpu={QUERY}", "--format=csv,noheader,nounits",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )  # fmt: skip
    except OSError:
        return None
    try:
        output, _ = await asyncio.wait_for(process.communicate(), QUERY_TIMEOUT_SECONDS)
    except TimeoutError:
        process.kill()
        await process.wait()
        return None
    lines = output.decode().splitlines()
    return parse(lines[0]) if lines else None


class Gpu:
    def __init__(self, device: Path | None, query=query_nvidia_smi, clock=time.monotonic) -> None:
        self._device = device
        self._query = query
        self._clock = clock
        self._last: dict | None = None
        self._idle_samples = 0
        self._paused_until = 0.0

    async def read(self) -> dict:
        if self._device is None:
            return {"state": "missing"}
        try:
            status = (self._device / "power/runtime_status").read_text().strip()
        except OSError:
            status = "unknown"
        if status == "suspended":
            self._last, self._idle_samples, self._paused_until = None, 0, 0.0
            return {"state": "asleep"}
        if self._clock() < self._paused_until:
            return self._last or {"state": "unknown"}
        self._last = await self._query()
        if self._last is None:
            return {"state": "unknown"}
        is_idle = self._last["used"] < IDLE_VRAM_MIB
        self._idle_samples = self._idle_samples + 1 if is_idle else 0
        if self._idle_samples >= IDLE_SAMPLES:
            self._paused_until = self._clock() + IDLE_PAUSE_SECONDS
        return self._last
