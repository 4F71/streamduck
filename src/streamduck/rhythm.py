"""Measures how loud Spotify's output is, so the glow can follow the beat.

No audio is recorded or kept: each frame is reduced to two numbers and dropped.
"""

import asyncio
import json
import logging
import math
import os
import time
from array import array
from collections.abc import Callable

log = logging.getLogger(__name__)

RATE = 2000  # Enough for bass and body; a higher rate only wastes CPU.
FRAMES_PER_SECOND = 20
FRAME_SAMPLES = RATE // FRAMES_PER_SECOND
FRAME_BYTES = FRAME_SAMPLES * 2
BYTES_PER_SECOND = RATE * 2
READ_BYTES = 65536  # The most a pipe can hold.
READ_MARGIN = 0.004  # Slack, so we do not wake up just before a frame is full.
BASS_HZ = 120
SMOOTHING = 1 - math.exp(-2 * math.pi * BASS_HZ / RATE)
SILENCE = 40  # Anything below this counts as silence in 16-bit samples.
PEAK_FALL = 0.99  # Adapts to the song's peak and sharpest beat within seconds.
MIN_RISE = 0.2  # A rise below this share of the peak is not a full beat.
IGNORED_RISE = 0.15  # Small changes must not make the glow flicker.
RELEASE = 0.8  # A beat rises at once and fades slowly.
STALL_SECONDS = 3
RETRY_SECONDS = 2
# Without this, pw-record buffers a second of audio at a time and the glow lags behind.
UNBUFFERED = ("stdbuf", "-o0")
# Never connect to anything but Spotify's stream: the default source is the microphone.
NODE_PROPERTIES = (
    "{ node.name = streamduck-rhythm media.class = Stream/Input/Audio/Internal "
    "node.dont-fallback = true node.dont-reconnect = true node.dont-move = true }"
)


class Beat:
    """Close to 1 when the sound suddenly gets louder; sustained loudness is not a beat."""

    def __init__(self) -> None:
        self._recent: tuple[float, ...] = ()
        self._peak = 0.0
        self._sharpest = 0.0
        self._level = 0.0

    def push(self, energy: float) -> float:
        rise = max(0.0, energy - max(self._recent)) if self._recent else 0.0
        self._recent = (*self._recent, energy)[-2:]
        self._peak = max(energy, self._peak * PEAK_FALL)
        self._sharpest = max(rise, self._sharpest * PEAK_FALL)
        now = 0.0
        if self._peak >= SILENCE:
            now = rise / max(self._sharpest, self._peak * MIN_RISE)
        self._level = max(now if now > IGNORED_RISE else 0.0, self._level * RELEASE)
        return round(self._level, 2)


class Meter:
    """Turns raw audio into a [bass beat, overall beat] pair."""

    def __init__(self) -> None:
        self._low = (0.0, 0.0)
        self._bass = Beat()
        self._full = Beat()

    def push(self, frame: bytes) -> list[float]:
        samples = array("h", frame)
        first, second = self._low
        bass = full = 0.0
        for sample in samples:
            first += (sample - first) * SMOOTHING
            second += (first - second) * SMOOTHING
            bass += second * second
            full += sample * sample
        self._low = (first, second)
        count = len(samples)
        return [self._bass.push(math.sqrt(bass / count)), self._full.push(math.sqrt(full / count))]


def spotify_stream(objects: list[dict]) -> str | None:
    """Serial number of Spotify's running audio stream, or None."""
    for item in objects:
        info = item.get("info") or {}
        props = info.get("props") or {}
        is_output = props.get("media.class") == "Stream/Output/Audio"
        if is_output and props.get("node.name") == "spotify" and info.get("state") == "running":
            return str(props["object.serial"])
    return None


async def _end(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        process.kill()
    await process.wait()


async def _find_stream() -> str | None:
    process = await asyncio.create_subprocess_exec(
        "pw-dump", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
    )
    try:
        output, _ = await asyncio.wait_for(process.communicate(), STALL_SECONDS)
        return spotify_stream(json.loads(output))
    except TimeoutError, ValueError:
        return None
    finally:
        await _end(process)


class Rhythm:
    def __init__(self) -> None:
        self._playing = asyncio.Event()

    def follow(self, media: dict) -> None:
        """Measure only while Spotify is playing."""
        if media.get("playing"):
            self._playing.set()
        else:
            self._playing.clear()

    async def run(self, send: Callable[[list[float]], None]) -> None:
        while True:
            await self._playing.wait()
            try:
                await self._measure(send)
            except FileNotFoundError:
                log.warning("PipeWire tools are missing; the glow will not follow the beat.")
                return
            await asyncio.sleep(RETRY_SECONDS)

    async def _measure(self, send: Callable[[list[float]], None]) -> None:
        serial = await _find_stream()
        if serial is None:
            return
        source, target = os.pipe()
        os.set_blocking(source, False)
        try:
            process = await self._record(serial, target)
            try:
                await self._read(source, send)
            finally:
                await _end(process)
        finally:
            os.close(source)

    async def _record(self, serial: str, target: int) -> asyncio.subprocess.Process:
        try:
            return await asyncio.create_subprocess_exec(
                *UNBUFFERED,
                "pw-record",
                *("--target", serial, "--rate", str(RATE), "--channels", "1", "--format", "s16"),
                *("--latency", "10ms", "--raw", "-P", NODE_PROPERTIES, "-"),
                stdout=target,
                stderr=asyncio.subprocess.DEVNULL,
            )
        finally:
            os.close(target)  # Leave pw-record as the only writer, so the reader sees it exit.

    async def _read(self, source: int, send: Callable[[list[float]], None]) -> None:
        """Audio arrives in small pieces; sleep until a frame is full instead of waking for each."""
        meter, pending, heard = Meter(), b"", time.monotonic()
        while self._playing.is_set():
            missing = FRAME_BYTES - len(pending)
            await asyncio.sleep(missing / BYTES_PER_SECOND + READ_MARGIN)
            try:
                data = os.read(source, READ_BYTES)
            except BlockingIOError:
                if time.monotonic() - heard > STALL_SECONDS:
                    return
                continue
            if not data:
                return  # The stream closed or changed; search for it again.
            heard, pending = time.monotonic(), pending + data
            while len(pending) >= FRAME_BYTES:
                send(meter.push(pending[:FRAME_BYTES]))
                pending = pending[FRAME_BYTES:]
