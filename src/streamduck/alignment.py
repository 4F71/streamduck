"""Matches each word of a lyric line to its counterpart in the translation.

DeepL returns no word alignment, and marking up the words makes its translation worse.
So the marked-up translation is never shown; it only supplies the word stems to look
for in the clean one.
"""

import re
from html import escape, unescape

NONE = -1
MIN_STEM = 3
WORD_TAG = re.compile(r'<w i="(\d+)">(.*?)</w>', re.DOTALL)


def mark(line: str) -> str:
    words = enumerate(line.split())
    return " ".join(f'<w i="{index}">{escape(word)}</w>' for index, word in words)


def _plain(word: str) -> str:
    # Dotted and dotless Turkish i count as the same letter.
    lowered = word.replace("İ", "i").lower().replace("ı", "i")
    return "".join(filter(str.isalpha, lowered))


def _score(first: str, second: str) -> int:
    """Length of the shared stem, so different endings still match; unrelated words get 0."""
    if first == second:
        return 100 if first else 0
    pairs = zip(first, second, strict=False)
    common = next((i for i, (a, b) in enumerate(pairs) if a != b), min(len(first), len(second)))
    return common if common >= MIN_STEM and common * 2 >= min(len(first), len(second)) else 0


def align(line: str, translation: str, marked: str) -> list[int]:
    """Index of the translated word for each source word, or -1 if there is no match."""
    count = len(line.split())
    targets = [_plain(word) for word in translation.split()]
    result = [NONE] * count
    for number, gloss in WORD_TAG.findall(marked):
        source = int(number)
        if source >= count:
            continue
        expected = source / count * len(targets)
        ranked = [
            (_score(_plain(word), target), -abs(index - expected), index)
            for word in unescape(gloss).split()
            for index, target in enumerate(targets)
        ]
        score, _, index = max(ranked, default=(0, 0, NONE))
        result[source] = index if score else NONE
    return result
