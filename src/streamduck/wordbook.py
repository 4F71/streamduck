"""Words saved from lyrics, reviewed with spaced repetition."""

import asyncio
import secrets
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from streamduck.store import read_list, write_private

DAY = 24 * 3600
# A known word comes back later each time, an unknown one after ten minutes.
INTERVALS = (1 * DAY, 3 * DAY, 7 * DAY, 16 * DAY, 35 * DAY, 90 * DAY)
RETRY_SECONDS = 10 * 60
MAX_ITEMS = 2000

# (word, line) -> (meaning, translation of the line)
Define = Callable[[str, str], Awaitable[tuple[str, str]]]


class WordError(RuntimeError):
    """An error that is safe to show to the user."""


def clean(word: str) -> str:
    """Strip punctuation around the word but keep it inside, as in "don't"."""
    letters = [index for index, char in enumerate(word) if char.isalpha()]
    return word[letters[0] : letters[-1] + 1].lower() if letters else ""


class Wordbook:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = asyncio.Lock()

    def items(self) -> list[dict]:
        """Newest first; `due` tells whether the card should be asked now."""
        now = time.time()
        return [{**item, "due": item["due"] <= now} for item in reversed(read_list(self._path))]

    async def add(self, word: str, line: str, song: dict, define: Define) -> dict:
        """Save a word. One already in the book is not translated again."""
        async with self._lock:  # A double tap must not send the same word twice.
            stored = read_list(self._path)
            text = clean(word)
            if found := next((item for item in stored if item["word"] == text), None):
                return found
            if len(stored) >= MAX_ITEMS:
                raise WordError("The word book is full, remove a few words first.")
            meaning, translation = await define(text, line)
            if not meaning or clean(meaning) == text:
                raise WordError("No translation found for this word.")
            now = time.time()
            item = {
                "id": secrets.token_hex(6),
                "word": text,
                "meaning": meaning,
                "line": line,
                "translation": translation,
                "song": song["title"],
                "artist": song["artist"],
                "added": now,
                "box": 0,
                "due": now,
            }
            write_private(self._path, [*read_list(self._path), item])
            return item

    def review(self, item_id: str, *, is_known: bool) -> bool:
        stored = read_list(self._path)
        found = next((item for item in stored if item["id"] == item_id), None)
        if found is None:
            return False
        wait = INTERVALS[min(found["box"], len(INTERVALS) - 1)] if is_known else RETRY_SECONDS
        box = found["box"] + 1 if is_known else 0
        updated = {**found, "box": box, "due": time.time() + wait}
        write_private(self._path, [updated if item is found else item for item in stored])
        return True

    def remove(self, item_id: str) -> bool:
        stored = read_list(self._path)
        rest = [item for item in stored if item["id"] != item_id]
        if len(rest) == len(stored):
            return False
        write_private(self._path, rest)
        return True
