import asyncio

import pytest
from dbus_fast import Variant

from streamduck import apps, docker, media, system
from streamduck.gpu import Gpu, find_nvidia, parse
from streamduck.hub import Hub

ACTIVE = {"state": "active", "usage": 1.0, "temp": 40.0, "used": 10.0, "total": 8188.0}


def gpu_device(root, status):
    device = root / "0000:01:00.0"
    (device / "power").mkdir(parents=True, exist_ok=True)
    (device / "vendor").write_text("0x10de\n")
    (device / "class").write_text("0x030000\n")
    (device / "power/runtime_status").write_text(status)
    return device


async def test_sleeping_gpu_is_not_woken(tmp_path):
    async def query():
        raise AssertionError("nvidia-smi should not run")

    device = gpu_device(tmp_path, "suspended\n")
    assert find_nvidia(tmp_path) == device
    assert await Gpu(device, query).read() == {"state": "asleep"}


async def test_queries_pause_so_idle_gpu_can_sleep(tmp_path):
    calls = []

    async def query():
        calls.append(1)
        return ACTIVE

    gpu = Gpu(gpu_device(tmp_path, "active\n"), query, clock=lambda: 100.0)
    for _ in range(5):
        assert await gpu.read() == ACTIVE
    assert len(calls) == 2


async def test_missing_and_unreadable_gpu_are_reported(tmp_path):
    async def query():
        return None

    assert await Gpu(None).read() == {"state": "missing"}
    assert await Gpu(gpu_device(tmp_path, "active"), query).read() == {"state": "unknown"}


def test_gpu_line_is_parsed():
    assert parse("1, 40, 10, 8188") == ACTIVE
    assert parse("[N/A], 40, 10, 8188") is None


def test_system_reading_is_consistent():
    data = system.System().read()
    ram = data["ram"]
    assert ram["used"] + ram["cache"] + ram["free"] == ram["total"]
    assert data["cpu"]["cores"]
    assert 0 < len(system.top_programs()) <= system.TOP_COUNT


@pytest.mark.parametrize(
    ("exe", "name"),
    [
        ("/usr/share/code/code", "VS Code"),
        ("/home/a/sample/node_modules/electron/dist/electron", "sample"),
        ("/home/a/.local/share/claude/versions/2.1", "Claude Code"),
        ("/usr/bin/other (deleted)", "other"),
    ],
)
def test_program_gets_a_readable_name(exe, name):
    assert system.program_name(exe) == name


def fake_process(proc, pid, parent, exe, pages, *arguments):
    folder = proc / str(pid)
    folder.mkdir()
    (folder / "exe").symlink_to(exe)
    (folder / "statm").write_text(f"0 {pages} 0 0 0 0 0")
    (folder / "stat").write_text(f"{pid} (name (x) y) S {parent} 0 0")
    (folder / "cmdline").write_text("\0".join([exe, *arguments, ""]))


def test_web_process_memory_counts_toward_its_program(tmp_path):
    fake_process(tmp_path, 10, 1, "/usr/bin/epiphany", 1)
    fake_process(tmp_path, 11, 10, "/usr/bin/bwrap", 2)
    fake_process(tmp_path, 12, 11, "/usr/lib/webkitgtk-6.0/WebKitWebProcess", 4)
    fake_process(tmp_path, 20, 1, "/usr/bin/python3.14", 8)
    fake_process(tmp_path, 21, 20, "/usr/lib/webkit2gtk-4.1/WebKitNetworkProcess", 16)
    fake_process(tmp_path, 30, 1, "/usr/bin/python3.14", 32, "-m", "other")
    fake_process(tmp_path, 40, 99, "/usr/lib/webkitgtk-6.0/WebKitWebProcess", 64)
    sizes = system.program_sizes(tmp_path)
    assert {name: size // system.PAGE_SIZE for name, size in sizes.items()} == {
        "GNOME Web": 7,
        "python3.14": 56,
        "WebKitWebProcess": 64,
    }


def test_missing_temperature_sensor_gives_none(tmp_path):
    assert system.read_temperature(system.find_cpu_sensor(tmp_path)) is None


def test_spotify_metadata_is_converted():
    state = media.to_state(
        {
            "PlaybackStatus": "Playing",
            "Volume": 0.5,
            "Position": 2_000_000,
            "Metadata": {
                "xesam:title": Variant("s", "Song"),
                "xesam:artist": Variant("as", ["A", "B"]),
                "mpris:length": Variant("t", 180_000_000),
            },
        }
    )
    assert state["playing"] and state["artist"] == "A, B"
    assert (state["length"], state["position"], state["art"]) == (180, 2, "")


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("https://i.scdn.co/image/abc", True),
        ("http://i.scdn.co/image/abc", False),
        ("https://i.scdn.co@127.0.0.1/", False),
        ("file:///etc/passwd", False),
    ],
)
def test_cover_is_only_fetched_from_spotify(url, allowed):
    assert media.is_allowed_art(url) is allowed


async def test_media_without_connection_reports_error():
    assert await media.Media().read() == {"state": "error"}


async def test_failing_source_does_not_stop_the_stream():
    calls = []

    async def read():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("broken sensor")
        return {"ok": True}

    async with asyncio.timeout(2), Hub({"x": (read, 0.01)}).subscribe() as queue:
        assert b'"error"' in await queue.get()
        assert b'"ok": true' in await queue.get()


async def test_slow_client_gets_the_latest_reading():
    count = 0

    async def read():
        nonlocal count
        count += 1
        return count

    async with Hub({"x": (read, 0)}).subscribe() as queue:
        await asyncio.sleep(0.1)
        assert queue.full()
        assert queue.get_nowait() != b"event: x\ndata: 1\n\n"


async def test_docker_not_running_gives_none(monkeypatch):
    monkeypatch.setattr(docker, "SOCKET", "/missing.sock")
    assert await docker.read_docker() is None


def test_docker_lists_only_running_containers():
    ports = [
        {"IP": "0.0.0.0", "PrivatePort": 80, "PublicPort": 8080, "Type": "tcp"},  # noqa: S104
        {"IP": "::", "PrivatePort": 80, "PublicPort": 8080, "Type": "tcp"},
        {"PrivatePort": 53, "Type": "udp"},
    ]
    containers = [
        {"Names": ["/web"], "State": "running", "Status": "Up 2 hours (healthy)", "Ports": ports},
        {"Names": ["/db"], "State": "exited", "Status": "Exited (0)", "Ports": []},
        {"Names": ["/app"], "State": "running", "Status": "Up 5 minutes"},
    ]
    assert docker.summarize(containers) == {
        "running": 2,
        "total": 3,
        "containers": [
            {"name": "app", "status": "Up 5 minutes", "ports": ""},
            {"name": "web", "status": "Up 2 hours (healthy)", "ports": "53/udp, 8080→80"},
        ],
    }


@pytest.mark.parametrize(("code", "fails"), [(0, False), (1, True)])
async def test_launch_result_is_reported(monkeypatch, code, fails):
    seen = []

    class Process:
        async def wait(self):
            return code

    async def fake_exec(*arguments, **_):
        seen.extend(arguments)
        return Process()

    monkeypatch.setattr(apps.asyncio, "create_subprocess_exec", fake_exec)
    if fails:
        with pytest.raises(apps.LaunchError):
            await apps.launch(apps.APPS["geary"])
    else:
        await apps.launch(apps.APPS["geary"])
    assert seen[-2:] == ["app", "org.gnome.Geary"]


async def test_cover_arriving_in_chunks_is_read_fully():
    class Stream:
        async def iter_any(self):
            for chunk in (b"abc", b"def"):
                yield chunk

    assert await media.read_limited(Stream(), 6) == b"abcdef"
    assert await media.read_limited(Stream(), 5) is None
