import pytest

from streamduck.config import system_language
from streamduck.languages import LANGUAGES, UNCLEAR, translated_from
from streamduck.translation import TranslationError, Translator, target_language


@pytest.fixture(autouse=True)
def german(monkeypatch):
    monkeypatch.setenv("STREAMDUCK_TRANSLATE_TO", "de")


@pytest.fixture
def translator(tmp_path):
    item = Translator(tmp_path / "deepl.json")
    item.save_key("secret-key")
    item.calls = []
    item.detected = "EN"

    async def fake(method, path, key, body=None):
        item.calls.append(body["text"])
        item.context = body.get("context")
        return {
            "translations": [
                {"detected_source_language": item.detected, "text": f"de {text}"}
                for text in body["text"]
            ]
        }

    item._request = fake
    return item


@pytest.mark.parametrize(
    ("chosen", "desktop", "target"),
    [
        ("fr", "tr_TR.UTF-8", "FR"),
        ("", "tr_TR.UTF-8", "TR"),
        ("", "en_GB.UTF-8", "EN-US"),
        ("pt-pt", "", "PT-PT"),
        ("", "C.UTF-8", "EN-US"),
        ("", "", "EN-US"),
    ],
)
def test_target_is_the_chosen_or_the_desktop_language(monkeypatch, chosen, desktop, target):
    monkeypatch.setenv("STREAMDUCK_TRANSLATE_TO", chosen)
    monkeypatch.setenv("LANG", desktop)
    assert target_language() == target
    assert len(system_language()) == 2


def test_each_target_language_has_its_own_cache(translator, tmp_path, monkeypatch):
    song = tmp_path / "song.json"
    german = {translator.cache(song), translator.cache(song, "align")}
    monkeypatch.setenv("STREAMDUCK_TRANSLATE_TO", "fr")
    french = Translator(tmp_path / "deepl.json")
    assert len(german | {french.cache(song), french.cache(song, "align")}) == 4


def test_key_stays_in_a_file_only_the_user_can_read(tmp_path):
    path = tmp_path / "deepl.json"
    assert Translator(path).key == ""
    Translator(path).save_key("x")
    assert Translator(path).key == "x"
    assert path.stat().st_mode & 0o777 == 0o600


async def test_repeated_line_is_sent_once_and_stored(translator, tmp_path):
    lines = ["hello", "", "hello", "♪", "world"]
    result = await translator.translate(lines, tmp_path / "a.json")
    assert result == {"hello": "de hello", "world": "de world"}
    assert translator.context == "\n".join(lines)
    sent = list(translator.calls)
    assert await translator.translate(lines, tmp_path / "a.json") == result
    assert translator.calls == sent == [["hello", "world"], ["hello", "world"]]


async def test_long_lyrics_are_sent_in_batches_of_fifty(translator, tmp_path):
    result = await translator.translate([f"line {n}" for n in range(120)], tmp_path / "a.json")
    assert [len(call) for call in translator.calls] == [3, 50, 50, 20]
    assert len(result) == 120


async def test_song_already_in_the_target_language_sends_only_a_sample(translator, tmp_path):
    translator.detected = "DE"
    lines = [f"Zeile {n}" for n in range(10)]
    for _ in range(2):
        assert await translator.translate(lines, tmp_path / "a.json") == {}
    assert [len(call) for call in translator.calls] == [3]


async def test_missing_key_is_explained_and_stored_lines_still_show(translator, tmp_path):
    cache = tmp_path / "a.json"
    await translator.translate(["hello"], cache)
    sent = len(translator.calls)
    translator.save_key("")
    assert await translator.translate(["hello", "world"], cache) == {"hello": "de hello"}
    with pytest.raises(TranslationError, match="No DeepL key"):
        await translator.translate(["hello"], tmp_path / "b.json")
    assert len(translator.calls) == sent


async def test_translation_endpoint(client, local, paired, services):
    path = "/api/lyrics/translation"
    assert (await client.get(path, headers=local)).status == 401
    data = await (await client.get(path, headers=paired)).json()
    assert data == {
        "title": "Song",
        "translations": {"Song": "Lied"},
        "words": {"Song": [0]},
        "source": "Translated from English",
    }

    async def broken(lines, cache):
        raise TranslationError("The free monthly DeepL limit is used up.")

    services.translator.translate = broken
    response = await client.get(path, headers=paired)
    assert response.status == 502
    assert await response.text() == "The free monthly DeepL limit is used up."


async def test_word_matches_are_requested_once(tmp_path):
    translator = Translator(tmp_path / "deepl.json")
    translator.save_key("key")
    bodies = []

    async def fake_request(method, path, key, body=None):
        bodies.append(body)
        return {"translations": [{"text": '<w i="0">blaue</w> <w i="1">Ferne</w>'}]}

    translator._request = fake_request
    cache = tmp_path / "s.align.json"
    for _ in range(2):
        words = await translator.align({"blue yonder": "Blaue Ferne"}, cache)
        assert words == {"blue yonder": [0, 1]}
    assert len(bodies) == 1
    assert bodies[0]["tag_handling"] == "xml"


@pytest.mark.parametrize(("detected", "source"), [("EN", "EN"), ("DE", None)])
async def test_word_is_translated_in_the_language_of_the_song(
    translator, tmp_path, detected, source
):
    """DeepL misjudges the language of a single word: "me" was taken for Maori, "in" for Slovene."""
    sent = []

    async def fake(method, path, key, body=None):
        sent.append((body["text"], body.get("source_lang")))
        found = [{"detected_source_language": detected, "text": f"de {x}"} for x in body["text"]]
        return {"translations": found}

    translator._request = fake
    lines = ["In me", "They told me of the sea"]
    found = await translator.define("me", "In me", lines, tmp_path / "a.json")
    assert found == ("de me", "de In me")
    # The longest line reveals the language of a short one. The target language is left to DeepL.
    assert sent == [(["They told me of the sea"], None), (["me"], source), (["In me"], source)]


async def test_mixed_language_song_uses_the_line_of_the_word(translator, tmp_path):
    line = "Los barcos que vuelven al puerto"
    await translator.define("que", line, [line, "x" * 80], tmp_path / "a.json")
    assert translator.calls[0] == [line]


def fake_languages(*codes):
    sent = []

    async def fake(method, path, key, body=None):
        sent.append(body["text"])
        return {"translations": [{"detected_source_language": code} for code in codes]}

    return fake, sent


async def test_song_language_is_asked_once_from_the_longest_lines(translator, tmp_path):
    # Lines already in the target language are not what the song was translated from.
    translator._request, sent = fake_languages("ES", "EN", "ES", "DE", "DE")
    lines = [f"{'la ' * n}{n}" for n in range(1, 9)]
    for _ in range(2):
        assert await translator.language(lines, tmp_path / "a.json") == "ES"
    assert sent == [lines[:2:-1]]


async def test_language_is_unclear_when_the_lines_disagree(translator, tmp_path):
    """DeepL took the lines of a Ladino song for four different languages."""
    translator._request, _ = fake_languages("LMO", "OC", "ES", "LMO", "ID")
    lines = [f"line {n}" for n in range(5)]
    assert await translator.language(lines, tmp_path / "a.json") == UNCLEAR


async def test_language_is_not_asked_without_lines_or_a_key(translator, tmp_path):
    assert await translator.language([], tmp_path / "a.json") == ""
    translator.save_key("")
    assert await translator.language(["hello"], tmp_path / "a.json") == ""
    assert translator.calls == []


async def test_translation_still_arrives_when_the_language_is_not_found(client, paired, services):
    async def broken(lines, cache):
        raise TranslationError("DeepL is busy, try again shortly.")

    services.translator.language = broken
    response = await client.get("/api/lyrics/translation", headers=paired)
    data = await response.json()
    assert (response.status, data["source"]) == (200, "")
    assert data["translations"] == {"Song": "Lied"}


@pytest.mark.parametrize(
    ("code", "text"),
    [
        ("ES", "Translated from Spanish"),
        (UNCLEAR, "Language unclear"),
        ("", ""),
        ("XX", ""),
    ],
)
def test_language_label(code, text):
    assert translated_from(code) == text


def test_longest_language_label_fits_on_the_player():
    assert max(map(len, LANGUAGES.values())) <= len("Kurmanji Kurdish")
