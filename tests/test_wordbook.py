import pytest

from streamduck import wordbook as module
from streamduck.translation import Translator
from streamduck.wordbook import INTERVALS, RETRY_SECONDS, Wordbook, WordError, clean

SONG = {"title": "S", "artist": "A"}


async def define(word, line):
    return "Schrei", "Ich schreie"


@pytest.fixture
def book(tmp_path):
    return Wordbook(tmp_path / "words.json")


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    fake = type("Clock", (), {"time": staticmethod(lambda: now[0])})
    monkeypatch.setattr(module, "time", fake)
    return now


@pytest.mark.parametrize(
    ("raw", "word"), [("Scream, ", "scream"), ("(don't)", "don't"), ("♪", ""), ("'Cause", "cause")]
)
def test_punctuation_around_a_word_is_stripped(raw, word):
    assert clean(raw) == word


async def test_same_word_is_not_translated_twice(book):
    calls = []

    async def counted(word, line):
        calls.append(word)
        return await define(word, line)

    first = await book.add("Scream!", "I Scream!", SONG, counted)
    assert await book.add("scream", "A scream", SONG, counted) == first
    assert calls == ["scream"]
    assert len(book.items()) == 1


async def test_word_without_a_translation_is_not_saved(book):
    async def same(word, line):
        return "Radio", line

    with pytest.raises(WordError):
        await book.add("radio", "radio", SONG, same)
    assert book.items() == []


async def test_known_word_is_asked_less_and_less_often(book, clock):
    item = await book.add("scream", "scream", SONG, define)
    assert book.items()[0]["due"]
    for wait in (*INTERVALS, INTERVALS[-1]):
        assert book.review(item["id"], is_known=True)
        clock[0] += wait - 1
        assert not book.items()[0]["due"]
        clock[0] += 1
        assert book.items()[0]["due"]
    book.review(item["id"], is_known=False)
    clock[0] += RETRY_SECONDS
    assert book.items()[0]["due"]
    assert book.items()[0]["box"] == 0


async def test_endpoints_save_review_and_remove_a_word(client, paired, services):
    body = {"word": "Song", "line": "Song"}
    response = await client.post("/api/words", headers=paired, json=body)
    assert response.status == 200
    item = (await response.json())["item"]
    assert (item["meaning"], item["song"]) == ("Lied", "Song")
    path = f"/api/words/{item['id']}"
    known = await client.post(f"{path}/known", headers=paired)
    assert not (await known.json())["items"][0]["due"]
    assert (await client.post(f"{path}/remove", headers=paired)).status == 200
    assert (await client.post(f"{path}/remove", headers=paired)).status == 404


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"word": "secret", "line": "some other text"}, 409),
        ({"word": "missing", "line": "Song"}, 409),
        ({"word": "♪", "line": "Song"}, 400),
        ({"word": 5, "line": "Song"}, 400),
    ],
)
async def test_only_lyrics_of_the_current_song_are_translated(
    client, paired, services, body, status
):
    assert (await client.post("/api/words", headers=paired, json=body)).status == status
    assert services.translator.defined == []


async def test_translated_line_is_not_sent_again(tmp_path, monkeypatch):
    monkeypatch.setenv("STREAMDUCK_TRANSLATE_TO", "de")
    translator = Translator(tmp_path / "deepl.json")
    translator.save_key("k")
    sent = []

    async def send(key, texts, context, **_):
        sent.extend(texts)
        return {text: f"de {text}" for text in texts}

    async def languages(key, texts):
        return {"EN"}

    monkeypatch.setattr(translator, "_send", send)
    monkeypatch.setattr(translator, "_languages", languages)
    cache = translator.cache(tmp_path / "song.json")
    assert await translator.define("blue", "blue sky", [], cache) == ("de blue", "de blue sky")
    cache.write_text('{"blue sky": "blauer Himmel"}')
    assert await translator.define("blue", "blue sky", [], cache) == ("de blue", "blauer Himmel")
    assert sent == ["blue", "blue sky", "blue"]
