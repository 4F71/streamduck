"""Programs the phone can open and close. Built-in ones live here, added ones in catalog.py."""

import asyncio
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import psutil

LAUNCH_TIMEOUT_SECONDS = 10
QUIT_TIMEOUT_SECONDS = 6
QUIT_POLL_SECONDS = 0.2
STARTUP_SECONDS = 15  # A slow starter counts as open for this long.
DOUBLE_TAP_SECONDS = 2
LAUNCH_POLL_SECONDS = 0.2
LAUNCH_POLLS = 30  # Wait up to 6 s for the process to show up.
TRAY_READY_SECONDS = 1.5  # A fresh process ignores a second request before this.
MINIMIZER = ("/usr/bin/python3", str(Path(__file__).with_name("minimizer.py")))
X11_WINDOW = ("/usr/bin/python3", str(Path(__file__).with_name("x11_window.py")))
X11_SHOWN, X11_HIDDEN = 0, 3  # Exit codes of x11_window.py.
HELPER_TIMEOUT_SECONDS = 3
X11_SHOW_TIMEOUT_SECONDS = 9  # Includes waiting for a new window.
OPENER = ("/usr/bin/python3", str(Path(__file__).with_name("opener.py")))
# Folder that holds the repositories; can only be changed on the computer.
WORKSPACE = Path(os.environ.get("STREAMDUCK_WORKSPACE") or "~/Projects").expanduser()


@dataclass(frozen=True, slots=True)
class App:
    name: str
    desktop_id: str
    # Executable of the main process or a `python3 -m` module. If empty, the app is only opened.
    process: str = ""
    # If set, a tap never quits the app; it shows or minimizes the X11 window with this WM_CLASS.
    window_class: str = ""
    # The app may be set to start hidden in the tray; a second launch request shows its window.
    starts_in_tray: bool = False
    # Useful even without a window. A tap only shows the window; quitting needs confirmation.
    stays_in_tray: bool = False


# These five are examples; edit the list to suit your desktop.
# An app without a process can be opened from the panel but not closed.
APPS = {
    "firefox": App("Firefox", "firefox_firefox"),
    "text-editor": App("Text Editor", "org.gnome.TextEditor"),
    "keepassxc": App(
        "KeePassXC",
        "org.keepassxc.KeePassXC",
        "/usr/bin/keepassxc",
        starts_in_tray=True,
        stays_in_tray=True,
    ),
    "geary": App("Geary", "org.gnome.Geary", "/usr/bin/geary"),
    "calculator": App("Calculator", "org.gnome.Calculator", "/usr/bin/gnome-calculator"),
}

TERMINAL = App("Terminal", "org.gnome.Ptyxis")
# App name in the accessibility tree, plus the window title where needed.
WORKSPACE_WINDOW = ("org.gnome.Nautilus", WORKSPACE.name)
TERMINAL_WINDOW = ("ptyxis",)


class LaunchError(RuntimeError):
    """The program could not be opened."""


async def launch(app: App) -> None:
    await run_detached(app.name, *OPENER, "app", app.desktop_id)


async def _has_started(app: App) -> bool:
    for _ in range(LAUNCH_POLLS):
        if await asyncio.to_thread(find_processes, app):
            return True
        await asyncio.sleep(LAUNCH_POLL_SECONDS)
    return False


async def open_app(app: App) -> bool:
    """Open the app or bring it to front. Return False if its process never showed up."""
    if not app.process:  # The process of a user-added program is unknown.
        await launch(app)
        return True
    was_running = bool(await asyncio.to_thread(find_processes, app))
    await launch(app)
    if not await _has_started(app):
        return False
    if app.starts_in_tray and not was_running:
        await asyncio.sleep(TRAY_READY_SECONDS)
        await launch(app)
    return True


def opened_message(app: App, is_open: bool) -> str:
    return f"{app.name} opened" if is_open else f"{app.name} did not start, check the computer"


async def toggle_workspace() -> str:
    """Minimize the folder if it is in front, otherwise show it. Never closes the window."""
    if await minimize(*WORKSPACE_WINDOW):
        return "Folder minimized"
    await open_uri("Folder", WORKSPACE.as_uri())
    return "Folder opened"


async def toggle_terminal() -> str:
    """Minimize the terminal if it is in front, otherwise show it, opening one if needed."""
    if await minimize(*TERMINAL_WINDOW):
        return "Terminal minimized"
    await launch(TERMINAL)
    return "Terminal brought to front"


async def minimize(*window: str) -> bool:
    return await run_helper(HELPER_TIMEOUT_SECONDS, *MINIMIZER, *window) == 0


async def toggle_window(app: App) -> str:
    """Minimize the window if it is in front, otherwise show it; launch the app if it has none."""
    code = await run_helper(HELPER_TIMEOUT_SECONDS, *X11_WINDOW, "toggle", app.window_class)
    if code == X11_HIDDEN:
        return f"{app.name} minimized"
    if code != X11_SHOWN:
        await launch(app)
        code = await run_helper(X11_SHOW_TIMEOUT_SECONDS, *X11_WINDOW, "show", app.window_class)
    return opened_message(app, code == X11_SHOWN)


async def run_helper(seconds: float, *command: str) -> int | None:
    """Exit code of a helper script, or None on timeout."""
    process = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )  # fmt: skip
    try:
        return await asyncio.wait_for(process.wait(), seconds)
    except TimeoutError:
        process.kill()
        await process.wait()
        return None


async def open_uri(name: str, uri: str) -> None:
    await run_detached(name, *OPENER, "uri", uri)


async def run_detached(name: str, *command: str) -> None:
    """Run the command in its own systemd scope so the program outlives this service."""
    process = await asyncio.create_subprocess_exec(
        "systemd-run", "--user", "--scope", "--quiet", "--collect",
        "--expand-environment=no",  # Keep a `$` in a folder name literal.
        *command,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )  # fmt: skip
    try:
        code = await asyncio.wait_for(process.wait(), LAUNCH_TIMEOUT_SECONDS)
    except TimeoutError:
        return  # It may be running in the foreground; killing it would close the program.
    if code != 0:
        raise LaunchError(f"Could not open {name}.")


def _path(process: psutil.Process) -> str:
    """Path of the executable. `process.exe()` took five times as long."""
    try:
        return os.readlink(f"/proc/{process.pid}/exe").removesuffix(" (deleted)")
    except PermissionError:
        pass  # Another user's process, or a program that protects itself, like KeePassXC.
    except OSError:
        return ""
    try:
        return "".join(process.cmdline()[:1])
    except psutil.Error:
        return ""


def _matches(process: psutil.Process, path: str, target: str) -> bool:
    is_python = path.rpartition("/")[2].startswith("python")
    if not is_python and not path.endswith(target):
        return False
    try:
        arguments = process.cmdline()
        if is_python and arguments[1:3] != ["-m", target]:
            return False
        # Electron helper processes run the same executable with `--type=`.
        if any(argument.startswith("--type=") for argument in arguments):
            return False
        return process.uids().real == os.getuid()
    except psutil.Error:
        return False  # The process has exited or cannot be read.


def find_processes(app: App) -> list[psutil.Process]:
    return [item for item in psutil.process_iter() if _matches(item, _path(item), app.process)]


def running_apps() -> list[str]:
    found = [(item, _path(item)) for item in psutil.process_iter()]
    return [
        name
        for name, app in APPS.items()
        if app.process and any(_matches(item, path, app.process) for item, path in found)
    ]


async def quit_app(app: App) -> bool:
    return await stop_processes(lambda: find_processes(app), QUIT_TIMEOUT_SECONDS)


async def stop_processes(find: Callable[[], list[psutil.Process]], seconds: float) -> bool:
    """Ask the processes to exit, never kill them. Return True once they are gone."""
    for process in await asyncio.to_thread(find):
        try:
            process.terminate()
        except psutil.NoSuchProcess:
            continue
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not await asyncio.to_thread(find):
            return True
        await asyncio.sleep(QUIT_POLL_SECONDS)
    return False


class AppSwitch:
    """The first tap opens an app or brings it to front, the second one closes it.

    Only apps opened from the panel are closed; being open is not enough. A tap never closes
    an app that stays in the tray; the list on the system screen does, after a confirmation.
    """

    def __init__(
        self,
        on_change: Callable[[], None] = lambda: None,
        record: Callable[..., None] = lambda *_, **__: None,
    ) -> None:
        self._record = record
        self._seen: set[str] | None = None
        self._opened: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._on_change = on_change

    async def running(self) -> list[str]:
        """Running apps. Also clears the opened-from-panel mark of those closed by hand."""
        running = await asyncio.to_thread(running_apps)
        self._record_changes(set(running))
        now = time.monotonic()
        self._opened = {
            name: opened_at
            for name, opened_at in self._opened.items()
            if name in running or now - opened_at < STARTUP_SECONDS
        }
        return running

    def _record_changes(self, running: set[str]) -> None:
        """Record apps opened or closed outside the panel as well."""
        before, self._seen = self._seen, running
        if before is None:
            return
        for name in sorted(running - before):
            self._record("app", f"{APPS[name].name} opened")
        for name in sorted(before - running):
            self._record("app", f"{APPS[name].name} closed")

    async def toggle(self, name: str, app: App) -> str:
        """Open or close the app and return the message to show on the phone."""
        async with self._locks.setdefault(name, asyncio.Lock()):
            if time.monotonic() - self._opened.get(name, float("-inf")) < DOUBLE_TAP_SECONDS:
                return f"{app.name} opened"  # A double tap must not close it again.
            is_closable = name in self._opened and not app.stays_in_tray
            try:
                if is_closable and await asyncio.to_thread(find_processes, app):
                    return await self._close(name, app)
                if app.window_class:
                    return await toggle_window(app)
                is_open = await open_app(app)
                if is_open and app.process:  # Without a known process it cannot be closed.
                    self._opened[name] = time.monotonic()
                return opened_message(app, is_open)
            finally:
                self._on_change()

    async def _close(self, name: str, app: App) -> str:
        if not await quit_app(app):
            self._record("app", f"{app.name} did not close", ok=False)
            return f"{app.name} did not close, it may be waiting for confirmation on the computer"
        self._opened.pop(name, None)
        return f"{app.name} closed"
