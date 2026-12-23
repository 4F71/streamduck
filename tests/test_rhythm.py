"""Rhythm: sound level, choosing Spotify's stream, and when measuring stops."""

import asyncio
import json
import math
import os
import sys
from array import array

import pytest

import streamduck.rhythm as rhythm_module
from streamduck.hub import LIVE_BACKLOG, Hub
from streamduck.rhythm import (
    FRAME_SAMPLES,
    FRAMES_PER_SECOND,
    RATE,
    Beat,
    Meter,
    Rhythm,
    spotify_stream,
)


def node(name="spotify", state="running", media_class="Stream/Output/Audio", serial=7):
    props = {"node.name": name, "media.class": media_class, "object.serial": serial}
    return {"info": {"state": state, "props": props}}


def tone(hertz, volume, start=0):
    steps = range(start, start + FRAME_SAMPLES)
    return array(
        "h", (int(volume * math.sin(2 * math.pi * hertz * i / RATE)) for i in steps)
    ).tobytes()


def test_only_the_running_spotify_stream_is_chosen():
    others = [{}, {"info": None}, node("firefox"), node(state="idle", serial=5)]
    microphone = node(media_class="Audio/Source", serial=6)

    assert spotify_stream([*others, microphone, node()]) == "7"
    assert spotify_stream([*others, microphone]) is None


def test_silence_stays_at_zero():
    meter = Meter()

    assert [meter.push(bytes(FRAME_SAMPLES * 2)) for _ in range(5)] == [[0.0, 0.0]] * 5


def test_beat_rises_at_once_and_fades_slowly():
    beat = Beat()
    for _ in range(40):
        quiet = beat.push(1000)

    hit = beat.push(9000)
    after = [beat.push(9000) for _ in range(12)]

    assert quiet == 0
    assert hit > 0.9
    assert 0.5 < after[0] < hit  # The beat fades even while the sound stays loud.
    assert after[-1] < 0.1


def test_every_kick_is_shown_on_time():
    meter = Meter()
    every = FRAMES_PER_SECOND // 2  # 120 beats per minute.
    shown = []
    for index in range(every * 12):
        volume = 9000 if index % every == 0 else 1500
        bass, _ = meter.push(tone(60, volume, index * FRAME_SAMPLES))
        shown.append(bass)

    hits = [i for i in range(1, len(shown)) if shown[i] > shown[i - 1] + 0.3]

    assert hits == list(range(every, every * 12, every))


def mix(*sounds):
    return array(
        "h", map(sum, zip(*(array("h", sound) for sound in sounds), strict=True))
    ).tobytes()


def test_cymbal_moves_only_the_full_level():
    meter = Meter()
    bassline = tone(75, 3000)
    for _ in range(60):
        meter.push(bassline)

    bass, full = meter.push(mix(bassline, tone(800, 12000)))

    assert full > 0.9
    assert bass < 0.2


def test_kick_moves_the_bass_level():
    meter = Meter()
    for _ in range(60):
        meter.push(tone(75, 1000))

    assert meter.push(tone(75, 9000))[0] > 0.9


@pytest.fixture
def tools(tmp_path, monkeypatch):
    """Scripts standing in for the PipeWire tools; pw-record logs the options it gets."""

    def install(streams, record="exec cat /dev/zero"):
        (tmp_path / "dump.json").write_text(json.dumps(streams))
        scripts = {
            "pw-dump": f'touch "{tmp_path}/searched"; cat "{tmp_path}/dump.json"',
            "pw-record": f'echo "$@ buffer=$_STDBUF_O" >> "{tmp_path}/args"; {record}',
        }
        for name, body in scripts.items():
            path = tmp_path / name
            path.write_text(f"#!/bin/sh\n{body}\n")
            path.chmod(0o755)
        monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
        return tmp_path / "args"

    return install


async def test_measures_while_playing_and_never_falls_back_to_microphone(tools):
    args = tools([node()])
    rhythm, got = Rhythm(), asyncio.Queue()
    task = asyncio.create_task(rhythm.run(got.put_nowait))
    rhythm.follow({"playing": True})

    assert await asyncio.wait_for(got.get(), 5) == [0.0, 0.0]
    rhythm.follow({"playing": False})
    await asyncio.sleep(0.1)
    while not got.empty():
        got.get_nowait()
    await asyncio.sleep(0.1)

    assert got.empty()
    assert "--target 7" in args.read_text()
    assert "node.dont-fallback = true" in args.read_text()
    assert "buffer=0" in args.read_text()  # Otherwise frames arrive once a second.
    task.cancel()


async def test_small_pieces_are_read_together(tools, monkeypatch):
    """Waking up for every piece used many times more CPU than the measuring itself."""
    # 200 pieces per second. Late pieces are written together, so machine load cannot slow it.
    pieces = (
        "import os,time; start=time.monotonic(); sent=0\n"
        "while True:\n"
        "    due=int((time.monotonic()-start)*200); os.write(1,bytes(20*(due-sent))); sent=due\n"
        "    time.sleep(0.005)"
    )
    tools([node()], f"exec '{sys.executable}' -c '{pieces}'")
    reads, real_read = [], os.read
    monkeypatch.setattr(
        rhythm_module.os, "read", lambda *args: reads.append(args) or real_read(*args)
    )
    rhythm, got = Rhythm(), asyncio.Queue()
    task = asyncio.create_task(rhythm.run(got.put_nowait))
    rhythm.follow({"playing": True})
    for _ in range(8):
        await asyncio.wait_for(got.get(), 5)
    task.cancel()

    assert 0 < len(reads) <= 40  # Eight frames come from 80 pieces; allow half as many wake-ups.


@pytest.mark.parametrize("record", ["exit 0", "exec sleep 60"])
async def test_lost_stream_is_searched_again(tools, monkeypatch, record):
    args = tools([node()], record)
    monkeypatch.setattr(rhythm_module, "STALL_SECONDS", 0.5)
    monkeypatch.setattr(rhythm_module, "RETRY_SECONDS", 0.01)
    rhythm = Rhythm()
    task = asyncio.create_task(rhythm.run(lambda beat: None))
    rhythm.follow({"playing": True})
    async with asyncio.timeout(5):
        while not args.exists() or args.read_text().count("--target") < 2:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
    assert not task.done()
    task.cancel()


async def test_nothing_is_recorded_when_spotify_has_no_stream(tools):
    args = tools([node("firefox")])
    rhythm = Rhythm()
    task = asyncio.create_task(rhythm.run(lambda beat: None))
    rhythm.follow({"playing": True})
    async with asyncio.timeout(5):
        while not args.with_name("searched").exists():  # noqa: ASYNC110
            await asyncio.sleep(0.01)
    await asyncio.sleep(0.2)

    assert not task.done()
    assert not args.exists()
    task.cancel()


async def test_stuck_search_is_given_up(tools, monkeypatch):
    args = tools([node()])
    args.with_name("pw-dump").write_text("#!/bin/sh\nexec sleep 60\n")
    monkeypatch.setattr(rhythm_module, "STALL_SECONDS", 0.1)

    assert await asyncio.wait_for(rhythm_module._find_stream(), 2) is None


async def test_missing_pipewire_only_turns_the_rhythm_off(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    rhythm = Rhythm()
    rhythm.follow({"playing": True})

    await asyncio.wait_for(rhythm.run(lambda beat: None), 2)


async def test_slow_screen_skips_live_data():
    hub = Hub({})
    async with hub.subscribe() as queue:
        for index in range(LIVE_BACKLOG + 5):
            hub.send("beat", index)

        assert queue.qsize() == LIVE_BACKLOG


async def test_worker_runs_only_while_a_screen_is_connected():
    events = []

    async def work():
        events.append("start")
        try:
            await asyncio.sleep(60)
        finally:
            events.append("stop")

    hub = Hub({}, workers=(work,))
    assert events == []
    async with hub.subscribe():
        await asyncio.sleep(0.01)
        assert events == ["start"]
    await asyncio.sleep(0.01)

    assert events == ["start", "stop"]
