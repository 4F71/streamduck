import asyncio
import shutil
import subprocess
import sys
import threading
from uuid import uuid4

import psutil
import pytest

from streamduck import programs, server, system
from streamduck.apps import App, LaunchError


@pytest.fixture
def fake_program(tmp_path, monkeypatch):
    """A harmless copy of Python under its own name, so only this test process is targeted."""
    # Programs are searched system-wide, so a fixed name would also match a parallel test run.
    path = tmp_path / f"sample-{uuid4().hex}"
    shutil.copy("/usr/bin/python3", path)
    monkeypatch.setitem(system.NAMES, path.name, "Sample")
    process = subprocess.Popen(  # noqa: S603
        [path, "-I", "-S", "-c", "import time; print(1, flush=True); time.sleep(60)"],
        stdout=subprocess.PIPE,
    )
    process.stdout.readline()
    yield process
    process.kill()
    process.wait()


def test_only_allowed_programs_can_be_quit():
    listed = programs.with_quit([{"name": "Firefox", "bytes": 1}, {"name": "GNOME", "bytes": 1}])
    assert listed[0]["warning"]
    assert listed[1]["warning"] is None
    assert not {"GNOME", "Docker", "Claude Code"} & programs.QUITTABLE.keys()


def test_tray_program_is_listed_even_when_small(monkeypatch):
    sizes = {"KeePassXC": 5}
    monkeypatch.setattr(programs, "find_processes", lambda app: [app.name])
    monkeypatch.setattr(programs, "private_bytes", lambda found: sizes[found[0]])
    listed = programs.with_tray([{"name": "Firefox", "bytes": 9}])
    assert [item["name"] for item in listed] == ["Firefox", "KeePassXC"]
    assert listed[-1]["bytes"] == 5
    assert all(item["warning"] for item in programs.with_quit(listed))


def test_tray_program_that_is_not_running_is_not_listed(monkeypatch):
    monkeypatch.setattr(programs, "find_processes", lambda _app: [])
    assert programs.with_tray([]) == []


@pytest.fixture
def fake_tray(tmp_path, monkeypatch):
    """A tray program run with `python3 -m`, so its executable does not identify it."""
    module = f"sample_{uuid4().hex}"
    (tmp_path / f"{module}.py").write_text("import time\nprint(1, flush=True)\ntime.sleep(60)\n")
    app = App("Sample Tray", "sample", module, stays_in_tray=True)
    monkeypatch.setattr(programs, "TRAY_APPS", {app.name: app})
    process = subprocess.Popen(  # noqa: S603
        [sys.executable, "-m", module], cwd=tmp_path, stdout=subprocess.PIPE
    )
    process.stdout.readline()
    yield process
    process.kill()
    process.wait()


async def test_child_processes_count_toward_memory():
    code = "import subprocess, sys; subprocess.run([sys.executable, '-c', 'x=bytearray(60<<20);"
    code += "print(1, flush=True); input()'])"
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-c", code, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE
    )
    await process.stdout.readline()
    size = programs.private_bytes([psutil.Process(process.pid)])
    process.stdin.close()
    await process.wait()
    assert size > 60 << 20


async def test_tray_program_run_as_module_quits(fake_tray):
    assert programs.private_bytes(programs.find_roots("Sample Tray")) > 0
    threading.Thread(target=fake_tray.wait, daemon=True).start()
    assert (await programs.quit_program("Sample Tray")).startswith("Sample Tray closed")


async def test_program_quits_on_a_normal_request(fake_program):
    assert [item.pid for item in programs.find_roots("Sample")] == [fake_program.pid]
    # The process is a child of the test, so something has to wait on it or it stays a zombie.
    threading.Thread(target=fake_program.wait, daemon=True).start()
    assert (await programs.quit_program("Sample")).startswith("Sample closed")
    assert programs.find_roots("Sample") == []


async def test_quitting_a_closed_program_is_an_error():
    with pytest.raises(LaunchError, match="already closed"):
        await programs.quit_program("Missing")


def test_child_process_is_not_a_root(monkeypatch):
    class Fake:
        def __init__(self, parent=None):
            self._parent = parent

        def parent(self):
            return self._parent

    root = Fake()
    monkeypatch.setattr(programs, "_name", lambda item: item and "Firefox")
    monkeypatch.setattr(programs.psutil, "process_iter", lambda: [root, Fake(root)])
    assert programs.find_roots("Firefox") == [root]


async def test_quit_endpoint_checks_pairing_and_allowlist(
    client, local, paired, services, monkeypatch
):
    asked = []

    async def fake_quit(name):
        asked.append(name)
        return f"{name} closed"

    monkeypatch.setattr(server, "quit_program", fake_quit)
    path = "/api/programs/VS%20Code/quit"
    assert (await client.post(path, headers=local)).status == 401
    for name in ("GNOME", "Docker", "Claude%20Code", "..", "1"):
        response = await client.post(f"/api/programs/{name}/quit", headers=paired)
        assert response.status in {403, 404}
    assert asked == []
    assert (await client.post(path, headers=paired)).status == 200
    assert asked == ["VS Code"]
    assert services.journal.entries()[-1]["title"] == "VS Code: close"


async def test_program_that_does_not_close_is_logged_as_error(
    client, paired, services, monkeypatch
):
    async def fake_quit(name):
        raise LaunchError(f"{name} did not close")

    monkeypatch.setattr(server, "quit_program", fake_quit)
    response = await client.post("/api/programs/Firefox/quit", headers=paired)
    assert response.status == 502
    assert services.journal.entries()[-1]["ok"] is False
