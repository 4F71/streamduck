import pytest

from streamduck.lyrics import (
    Lyrics,
    LyricsError,
    estimate_words,
    parse_synced,
    parse_words,
    pick,
    to_lyrics,
)

SONG = {"title": "Name", "artist": "First, Second", "album": "Album", "length": 200.4}


def test_timestamps_are_sorted():
    lines = parse_synced("[00:12.50] verse\n[00:01.00][01:00.00] chorus\n[ar: x]\n[00:20.00]")
    assert [(line["time"], line["text"]) for line in lines] == [
        (1.0, "chorus"),
        (12.5, "verse"),
        (20.0, ""),
        (60.0, "chorus"),
    ]


def test_result_with_a_different_duration_is_not_picked():
    far = {"duration": 240, "syncedLyrics": "x"}
    plain = {"duration": 200, "plainLyrics": "x"}
    synced = {"duration": 202, "syncedLyrics": "x"}
    assert pick([far, plain, synced], 200) is synced
    assert pick([far], 200) is None


async def test_found_lyrics_are_stored_and_not_requested_again(tmp_path):
    lyrics, calls = Lyrics(tmp_path), []

    async def fake_get(path, parameters):
        calls.append(parameters)
        return {"syncedLyrics": "[00:01.00] hello", "duration": 200} if path == "/get" else []

    lyrics._get = fake_get
    assert (await lyrics.read(SONG))["lines"][0]["text"] == "hello"
    assert await Lyrics(tmp_path).read(SONG) == await lyrics.read(SONG)
    assert calls == [
        {"track_name": "Name", "artist_name": "First", "album_name": "Album", "duration": "200"},
        {"track_name": "Name", "artist_name": "First"},
    ]


async def test_missing_lyrics_are_not_requested_again(tmp_path):
    lyrics, calls = Lyrics(tmp_path), []

    async def fake_get(path, parameters):
        calls.append(path)

    lyrics._get = fake_get
    assert await lyrics.read(SONG) == to_lyrics(None)
    await lyrics.read(SONG)
    assert calls == ["/get", "/search"]


async def test_lyrics_endpoint_needs_pairing_and_reports_errors(client, local, paired, services):
    assert (await client.get("/api/lyrics", headers=local)).status == 401
    response = await client.get("/api/lyrics", headers=paired)
    assert (await response.json())["title"] == "Song"

    async def broken(song):
        raise LyricsError("Could not reach the lyrics service.")

    services.lyrics.read = broken
    assert (await client.get("/api/lyrics", headers=paired)).status == 502


WORDS = """lines:
- text: Hello you
  start_ms: 1000
  end_ms: 3000
  words:
  - text: 'Hello '
    start_ms: 1000
  - text: 'yes'
    start_ms: 1800
"""


def test_exact_word_times_are_read():
    lyrics = to_lyrics({"hasWordSync": True, "lyricsfile": WORDS, "syncedLyrics": "[00:09.00] x"})
    assert lyrics["exact"]
    assert [word["time"] for word in lyrics["lines"][0]["words"]] == [1.0, 1.8]


@pytest.mark.parametrize(
    "text", ["", "a: [", "lines: 3", "lines:\n- text: x", "!!python/object:x.y {}"]
)
def test_malformed_word_file_falls_back_to_line_times(text):
    assert parse_words(text) == []
    lyrics = to_lyrics({"hasWordSync": True, "lyricsfile": text, "syncedLyrics": "[00:09.00] x"})
    assert not lyrics["exact"]
    assert lyrics["lines"][0]["time"] == 9.0


def test_estimated_times_stay_ordered_and_within_the_line():
    lines = [
        {"time": 1.0, "text": "a longer line"},
        {"time": 2.0, "text": ""},
        {"time": 50, "text": "end"},
    ]
    first, empty, last = estimate_words(lines, 60)
    times = [word["time"] for word in first["words"]]
    assert times == sorted(times)
    assert times[0] == 1.0
    assert times[-1] < 2.0
    assert empty["words"] == []
    assert last["words"][0]["time"] == 50
    assert estimate_words([], 60) == []


def test_word_timed_result_is_picked_only_if_its_duration_is_very_close():
    line = {"duration": 200, "syncedLyrics": "x"}
    near = {"duration": 201, "syncedLyrics": "x", "hasWordSync": True}
    assert pick([line, near], 200) is near
    assert pick([line, {**near, "duration": 203}], 200) is line


async def test_lyrics_stored_in_an_old_format_are_fetched_again(tmp_path):
    lyrics = Lyrics(tmp_path)
    lyrics.path(SONG).write_text('{"lines": [], "plain": []}')

    async def fake_get(path, parameters):
        return {"syncedLyrics": "[00:01.00] hello"} if path == "/get" else []

    lyrics._get = fake_get
    assert (await lyrics.read(SONG))["lines"][0]["text"] == "hello"
