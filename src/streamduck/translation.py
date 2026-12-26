"""Lyrics translation with the free DeepL API. Only lyrics are sent."""

import os
from collections import Counter
from pathlib import Path

import aiohttp

from streamduck.alignment import align, mark
from streamduck.config import system_language
from streamduck.languages import UNCLEAR
from streamduck.store import read_json, write_private

API = "https://api-free.deepl.com/v2"
TIMEOUT = aiohttp.ClientTimeout(total=20)
# DeepL wants a region for these two target languages.
REGIONS = {"EN": "EN-US", "PT": "PT-BR"}
DEEPL_FILE = "deepl.json"
MAX_CONTEXT = 6000
CLEAR_LENGTH = 20  # DeepL reliably detects the language of a line this long.
BATCH = 50  # DeepL accepts at most 50 texts per request.
SAMPLE_LINES = 3  # The longest lines are enough to tell if a song needs no translation.
LANGUAGE_LINES = 5  # The language of a song is what most of its longest lines look like.
ERRORS = {
    403: "The DeepL key is invalid.",
    429: "DeepL is busy, try again shortly.",
    456: "The free monthly DeepL limit is used up.",
}


class TranslationError(RuntimeError):
    """A translation error that is safe to show to the user."""


def target_language() -> str:
    """DeepL code of the language lyrics are translated into; the desktop language by default."""
    code = (os.environ.get("STREAMDUCK_TRANSLATE_TO") or system_language()).upper()
    return REGIONS.get(code, code)


class Translator:
    def __init__(self, key_path: Path) -> None:
        self._key_path = key_path
        self._target = target_language()

    def cache(self, path: Path, kind: str = "lines") -> Path:
        """Each target language keeps its own file, so changing the language never mixes them."""
        return path.with_suffix(f".{self._target.lower()}.{kind}.json")

    @property
    def key(self) -> str:
        data = read_json(self._key_path)
        return data.get("key", "") if isinstance(data, dict) else ""

    def save_key(self, key: str) -> None:
        write_private(self._key_path, {"key": key})

    async def _request(self, method: str, path: str, key: str, body: dict | None = None) -> dict:
        headers = {"Authorization": f"DeepL-Auth-Key {key}", "User-Agent": "local-panel"}
        try:
            async with (
                aiohttp.ClientSession(timeout=TIMEOUT, headers=headers) as session,
                session.request(method, API + path, json=body) as response,
            ):
                if response.status != 200:
                    raise TranslationError(ERRORS.get(response.status, "DeepL did not respond."))
                return await response.json()
        except (aiohttp.ClientError, TimeoutError, ValueError) as error:
            raise TranslationError("Could not reach DeepL.") from error

    async def usage(self, key: str) -> tuple[int, int]:
        """Verify the key and return the used and total character counts."""
        data = await self._request("GET", "/usage", key)
        return data["character_count"], data["character_limit"]

    async def _send(
        self, key: str, texts: list[str], context: list[str], **options: str
    ) -> dict[str, str]:
        # A line on its own can be misread. Context is not translated or counted in the quota.
        common = {
            "target_lang": self._target,
            "context": "\n".join(context)[:MAX_CONTEXT],
            **options,
        }
        found: dict[str, str] = {}
        for start in range(0, len(texts), BATCH):
            batch = texts[start : start + BATCH]
            data = await self._request("POST", "/translate", key, {"text": batch, **common})
            pairs = zip(batch, data["translations"], strict=True)
            found |= {text: item["text"] for text, item in pairs}
        return found

    async def translate(self, lines: list[str], cache: Path) -> dict[str, str]:
        """Map each line to its translation. A line is sent only once and cached on disk."""
        stored = read_json(cache)
        stored = stored if isinstance(stored, dict) else {}
        known = {text: item for text, item in stored.items() if text != item}
        texts = list(dict.fromkeys(line for line in lines if any(map(str.isalpha, line))))
        texts = [text for text in texts if text not in stored]
        if not texts:
            return known
        if not (key := self.key):
            if known:
                return known
            raise TranslationError("No DeepL key is saved.")
        if await self._is_target(key, texts):
            found = {text: text for text in texts}
        else:
            found = await self._send(key, texts, lines)
        # Lines that need no translation are stored too, or they would be sent every time.
        write_private(cache, {**stored, **found})
        return {**known, **{text: item for text, item in found.items() if text != item}}

    async def _languages(self, key: str, texts: list[str]) -> list[str]:
        body = {"text": texts, "target_lang": self._target}
        data = await self._request("POST", "/translate", key, body)
        return [item["detected_source_language"] for item in data["translations"]]

    async def _is_target(self, key: str, texts: list[str]) -> bool:
        """Only a few lines of a song that needs no translation are sent out."""
        sample = sorted(texts, key=len, reverse=True)[:SAMPLE_LINES]
        return set(await self._languages(key, sample)) == {self._target[:2]}

    async def language(self, lines: list[str], cache: Path) -> str:
        """Language code of the translated lines, or empty if unknown. Asked once per song."""
        stored = read_json(cache)
        if isinstance(stored, dict) and stored.get("language"):
            return stored["language"]
        if not lines or not (key := self.key):
            return ""
        sample = sorted(lines, key=len, reverse=True)[:LANGUAGE_LINES]
        codes = await self._languages(key, sample)
        found = Counter(code for code in codes if code != self._target[:2])
        if not found:
            return ""
        language, votes = found.most_common(1)[0]
        if votes * 2 <= found.total():
            language = UNCLEAR
        write_private(cache, {"language": language})
        return language

    async def define(
        self, word: str, line: str, context: list[str], cache: Path
    ) -> tuple[str, str]:
        """Meaning of the word in this line, and the line's translation (sent only if uncached)."""
        if not (key := self.key):
            raise TranslationError("No DeepL key is saved.")
        # DeepL misjudges the language of a single word ("in" -> Slovene) but not of a long line.
        sample = line if len(line) >= CLEAR_LENGTH else max([line, *context], key=len)
        [language] = await self._languages(key, [sample])
        options = {} if language == self._target[:2] else {"source_lang": language}
        meaning = (await self._send(key, [word], [line], **options))[word]
        stored = read_json(cache)
        if isinstance(stored, dict) and line in stored:
            return meaning, stored[line]
        return meaning, (await self._send(key, [line], context, **options))[line]

    async def align(self, translations: dict[str, str], cache: Path) -> dict[str, list[int]]:
        """Map each line to its words' positions in the translation. Cached on disk."""
        stored = read_json(cache)
        stored = stored if isinstance(stored, dict) else {}
        texts = [text for text in translations if text not in stored]
        if texts and (key := self.key):
            marked = {text: mark(text) for text in texts}
            glosses = await self._send(key, list(marked.values()), texts, tag_handling="xml")
            fresh = {text: align(text, translations[text], glosses[marked[text]]) for text in texts}
            stored = {**stored, **fresh}
            write_private(cache, stored)
        return {text: stored[text] for text in translations if text in stored}
