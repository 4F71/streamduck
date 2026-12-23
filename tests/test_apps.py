import os
import subprocess
import sys
from types import SimpleNamespace
from uuid import uuid4

import pytest

from streamduck import apps
from streamduck.apps import APPS, App, AppSwitch, find_processes, quit_app

# An Electron app that would lose work if closed, so it is minimized instead.
HIDDEN = App(
    "Example", "example", "/example/node_modules/electron/dist/electron", window_class="example"
)


class World:
    """Fakes which programs are open."""

    def __init__(self, monkeypatch):
        self.running = set()
        self.now = 100.0
        self.refuses = False
        self.starts = True
        self.events = []
        monkeypatch.setattr(apps, "find_processes", lambda app: [app] * (app.name in self.running))
        monkeypatch.setattr(
            apps, "running_apps", lambda: [k for k, app in APPS.items() if app.name in self.running]
        )
        monkeypatch.setattr(apps, "launch", self.launch)
        monkeypatch.setattr(apps, "quit_app", self.quit)

    async def launch(self, app):
        self.events.append(("open", app.name))
        if self.starts:
            self.running.add(app.name)

    async def quit(self, app):
        self.events.append(("quit", app.name))
        if not self.refuses:
            self.running.discard(app.name)
        return not self.refuses


@pytest.fixture
def world(monkeypatch):
    world = World(monkeypatch)
    clock = type("Clock", (), {"monotonic": staticmethod(lambda: world.now)})
    monkeypatch.setattr(apps, "time", clock)
    monkeypatch.setattr(apps, "LAUNCH_POLL_SECONDS", 0)
    monkeypatch.setattr(apps, "TRAY_READY_SECONDS", 0)
    return world


async def test_first_tap_opens_and_second_tap_closes(world):
    switch = AppSwitch()
    assert await switch.toggle("geary", APPS["geary"]) == "Geary opened"
    assert await switch.running() == ["geary"]
    world.now += 5
    assert await switch.toggle("geary", APPS["geary"]) == "Geary closed"
    assert await switch.running() == []


async def test_first_tap_does_not_close_app_running_in_background(world):
    world.running.add("KeePassXC")
    await AppSwitch().toggle("keepassxc", APPS["keepassxc"])
    assert world.events == [("open", "KeePassXC")]


async def test_second_launch_shows_window_of_app_started_in_tray(world):
    await AppSwitch().toggle("keepassxc", APPS["keepassxc"])
    assert world.events == [("open", "KeePassXC")] * 2


async def test_tap_shows_tray_app_and_never_closes_it(world):
    name, app = "keepassxc", APPS["keepassxc"]
    world.running.add(app.name)
    switch = AppSwitch()
    for _ in range(3):
        assert await switch.toggle(name, app) == f"{app.name} opened"
        world.now += 5
    assert world.events == [("open", app.name)] * 3


async def test_app_that_did_not_start_is_not_reported_open(world):
    world.starts = False
    switch = AppSwitch()
    assert await switch.toggle("geary", APPS["geary"]) == "Geary did not start, check the computer"
    # A failed start does not count toward a double tap; the next tap tries again.
    world.starts = True
    assert await switch.toggle("geary", APPS["geary"]) == "Geary opened"


async def test_double_tap_does_not_close_app_just_opened(world):
    switch = AppSwitch()
    await switch.toggle("calculator", APPS["calculator"])
    world.now += 0.5
    await switch.toggle("calculator", APPS["calculator"])
    assert world.events == [("open", "Calculator")]


async def test_app_closed_by_hand_reopens_on_next_tap(world):
    switch = AppSwitch()
    await switch.toggle("geary", APPS["geary"])
    world.running.clear()
    world.now += apps.STARTUP_SECONDS + 1
    assert await switch.running() == []
    await switch.toggle("geary", APPS["geary"])
    assert world.events == [("open", "Geary"), ("open", "Geary")]


async def test_app_that_refuses_to_close_stays_open_and_is_reported(world):
    switch = AppSwitch()
    await switch.toggle("geary", APPS["geary"])
    world.now += 5
    world.refuses = True
    assert "did not close" in await switch.toggle("geary", APPS["geary"])
    assert await switch.running() == ["geary"]


@pytest.mark.parametrize(
    ("code", "message", "is_launched"),
    [(0, "Example opened", False), (3, "Example minimized", False), (1, "Example opened", True)],
)
async def test_window_app_is_shown_or_minimized_but_not_closed(
    world, monkeypatch, code, message, is_launched
):
    calls = []

    async def helper(_seconds, *command):
        calls.append(command[-2])
        return 0 if command[-2] == "show" else code

    monkeypatch.setattr(apps, "run_helper", helper)
    assert await AppSwitch().toggle("example", HIDDEN) == message
    assert world.events == ([("open", "Example")] if is_launched else [])
    assert calls == (["toggle", "show"] if is_launched else ["toggle"])


async def test_window_app_without_window_is_not_reported_open(world, monkeypatch):
    async def helper(_seconds, *_command):
        return 1

    monkeypatch.setattr(apps, "run_helper", helper)
    message = await AppSwitch().toggle("example", HIDDEN)
    assert message == "Example did not start, check the computer"


@pytest.fixture
def child(tmp_path):
    # Processes are searched system-wide, so a fixed name would also match a parallel test run.
    module = f"sample_{uuid4().hex}"
    (tmp_path / f"{module}.py").write_text("import time\ntime.sleep(30)\n")
    process = subprocess.Popen([sys.executable, "-m", module], cwd=tmp_path)  # noqa: S603
    yield process
    process.kill()
    process.wait()


@pytest.mark.parametrize(("arguments", "is_found"), [([], True), (["--type=renderer"], False)])
def test_electron_app_is_matched_by_its_main_process(monkeypatch, arguments, is_found):
    exe = "/home/a/example/node_modules/electron/dist/electron"
    process = SimpleNamespace(
        uids=lambda: SimpleNamespace(real=os.getuid()),
        cmdline=lambda: [exe, *arguments],
        pid=1,
    )
    monkeypatch.setattr(apps.os, "readlink", lambda _path: exe)
    monkeypatch.setattr(apps.psutil, "process_iter", lambda *_args, **_kwargs: [process])
    assert find_processes(HIDDEN) == [process] * is_found


def test_details_of_unrelated_process_are_not_read(monkeypatch):
    """Reading the owner of every process took a third of the service's CPU time."""

    def fail():
        raise AssertionError("should not be read")

    process = SimpleNamespace(pid=1, uids=fail, cmdline=fail, exe=fail)
    monkeypatch.setattr(apps.os, "readlink", lambda _path: "/usr/bin/other")
    monkeypatch.setattr(apps.psutil, "process_iter", lambda *_args, **_kwargs: [process])
    assert apps.running_apps() == []


def test_app_with_hidden_path_is_matched_by_command_line(monkeypatch):
    """KeePassXC protects its memory, which hides its path even from its own user."""

    def hidden(_path):
        raise PermissionError

    process = SimpleNamespace(
        pid=1,
        uids=lambda: SimpleNamespace(real=os.getuid()),
        cmdline=lambda: ["/usr/bin/keepassxc"],
    )
    monkeypatch.setattr(apps.os, "readlink", hidden)
    monkeypatch.setattr(apps.psutil, "process_iter", lambda *_args, **_kwargs: [process])
    assert apps.running_apps() == ["keepassxc"]
    assert find_processes(APPS["keepassxc"]) == [process]


async def test_real_process_is_terminated_cleanly(child):
    app = App("Example", "example", child.args[-1])
    assert [process.pid for process in find_processes(app)] == [child.pid]
    # The child stays a zombie until the parent waits; its cmdline is empty, so it does not match.
    assert await quit_app(app)
    assert child.wait(1) == -15


def test_app_without_known_process_is_not_running(monkeypatch):
    process = SimpleNamespace(
        pid=1, uids=lambda: SimpleNamespace(real=os.getuid()), cmdline=lambda: ["/x"]
    )
    monkeypatch.setattr(apps.os, "readlink", lambda _path: "/x")
    monkeypatch.setattr(apps.psutil, "process_iter", lambda *_args, **_kwargs: [process])
    assert apps.running_apps() == []
