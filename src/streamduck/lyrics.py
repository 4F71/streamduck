"""Lyrics from LRCLIB. Only the title, artist, album and duration are sent."""

import hashlib
import json
import math
import re
from collections import OrderedDict
from pathlib import Path

import aiohttp
import yaml

from streamduck.store import read_json, write_private

API = "https://lrclib.net/api"
TIMEOUT = aiohttp.ClientTimeout(total=12)
HEADERS = {"User-Agent": "local-panel"}
MAX_DURATION_GAP = 3  # Seconds. Lyrics of a different recording would drift.
MAX_WORD_GAP = 1.5  # Word timing is stricter; a different recording shows at once.
MAX_MISSES = 200
SECONDS_PER_LETTER = 0.1
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_LINES = 1000
MAX_WORDS = 200  # Per line.
VERSION = 3  # Bump when the stored format changes, so old files are fetched again.
STAMP = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")


class LyricsError(RuntimeError):
    """Could not reach the lyrics service."""


def parse_synced(text: str) -> list[dict]:
    lines = []
    for line in text.splitlines():
        content = STAMP.sub("", line).strip()
        lines += [
            {"time": int(minutes) * 60 + float(seconds), "text": content}
            for minutes, seconds in STAMP.findall(line)
        ]
    return sorted(lines, key=lambda item: item["time"])


def _text(value: object) -> str:
    """Accept plain text only; YAML aliases can expand into nested structures."""
    if not isinstance(value, str):
        raise TypeError("expected text")
    return value


def _seconds(milliseconds: str) -> float:
    value = float(milliseconds) / 1000
    if not math.isfinite(value):  # NaN would produce JSON the phone cannot parse.
        raise ValueError("invalid time")
    return value


def parse_words(text: str) -> list[dict]:
    """LRCLIB's word-timed format (YAML). Returns an empty list if malformed."""
    # The base loader keeps every value as text, so a lyric like "no" does not become False.
    loader = getattr(yaml, "CBaseLoader", yaml.BaseLoader)
    try:
        data = yaml.load(text, Loader=loader)  # noqa: S506
        return [
            {
                "time": _seconds(line["start_ms"]),
                "text": _text(line["text"]).strip(),
                "words": [
                    {"time": _seconds(word["start_ms"]), "text": _text(word["text"])}
                    for word in (line.get("words") or [])[:MAX_WORDS]
                ],
            }
            for line in data["lines"][:MAX_LINES]
        ]
    except yaml.YAMLError, AttributeError, KeyError, TypeError, ValueError, RecursionError:
        return []


def estimate_words(lines: list[dict], length: float) -> list[dict]:
    """Estimate missing word times from the letter counts."""
    ends = [line["time"] for line in lines[1:]] + [max(length, lines[-1]["time"])] if lines else []
    result = []
    for line, end in zip(lines, ends, strict=True):
        parts = line["text"].split()
        if line.get("words") or not parts:
            result.append({**line, "words": line.get("words") or []})
            continue
        letters = sum(len(part) + 1 for part in parts)
        # Do not stretch a line across a long pause that follows it.
        span = min(end - line["time"], letters * SECONDS_PER_LETTER)
        words, passed = [], 0
        for part in parts:
            start = line["time"] + span * passed / letters
            words.append({"time": round(start, 2), "text": f"{part} "})
            passed += len(part) + 1
        result.append({**line, "words": words})
    return result


def to_lyrics(data: dict | None, length: float = 0) -> dict:
    data = data or {}
    exact = parse_words(data.get("lyricsfile") or "") if data.get("hasWordSync") else []
    lines = exact or parse_synced(data.get("syncedLyrics") or "")
    return {
        "version": VERSION,
        "instrumental": bool(data.get("instrumental")),
        "exact": any(line["words"] for line in exact),
        "lines": estimate_words(lines, length),
        "plain": (data.get("plainLyrics") or "").splitlines(),
    }


def pick(results: list[dict], length: float) -> dict | None:
    """Among results of matching length, prefer word timing, then line timing."""

    def gap(item: dict) -> float:
        return abs((item.get("duration") or 0) - length)

    def rank(item: dict) -> tuple:
        has_words = bool(item.get("hasWordSync")) and gap(item) <= MAX_WORD_GAP
        return (not has_words, not item.get("syncedLyrics"), gap(item))

    return min((item for item in results if gap(item) <= MAX_DURATION_GAP), key=rank, default=None)


class Lyrics:
    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._misses: OrderedDict[str, None] = OrderedDict()

    async def _get(self, path: str, parameters: dict) -> object | None:
        try:
            async with (
                aiohttp.ClientSession(timeout=TIMEOUT, headers=HEADERS) as session,
                session.get(API + path, params=parameters) as response,
            ):
                if response.status == 404:
                    return None
                if response.status != 200:
                    raise LyricsError("The lyrics service did not respond.")
                body = bytearray()
                async for chunk in response.content.iter_chunked(64 * 1024):
                    body += chunk
                    if len(body) > MAX_RESPONSE_BYTES:
                        raise LyricsError("The lyrics response is too large.")
                return json.loads(body)
        except (aiohttp.ClientError, TimeoutError, ValueError) as error:
            raise LyricsError("Could not reach the lyrics service.") from error

    async def _fetch(self, song: dict) -> dict | None:
        artist = song["artist"].split(", ")[0]
        query = {"track_name": song["title"], "artist_name": artist}
        exact = {**query, "album_name": song["album"], "duration": str(round(song["length"]))}
        found = await self._get("/get", exact)
        if found and (found.get("hasWordSync") or found.get("instrumental")):
            return found
        try:
            others = await self._get("/search", query) or []
        except LyricsError:
            if not found:
                raise
            others = []
        return pick([*([found] if found else []), *others], song["length"]) or found

    def path(self, song: dict) -> Path:
        parts = [song["title"], song["artist"], song["album"], str(round(song["length"]))]
        return self._folder / f"{hashlib.sha256('\n'.join(parts).encode()).hexdigest()}.json"

    async def read(self, song: dict) -> dict:
        path = self.path(song)
        key = path.name
        stored = read_json(path)
        if isinstance(stored, dict) and stored.get("version") == VERSION:
            return stored
        if key in self._misses:
            return to_lyrics(None)
        found = await self._fetch(song)
        lyrics = to_lyrics(found, song["length"])
        if found:
            write_private(path, lyrics)
        else:
            self._misses[key] = None
            if len(self._misses) > MAX_MISSES:
                self._misses.popitem(last=False)
        return lyrics
