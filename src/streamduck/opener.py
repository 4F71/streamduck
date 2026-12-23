"""Open a program, address or command with its window in front.

Usage: `opener.py app|uri <value>` or `opener.py run <desktop id> <command...>`.

Runs as a separate process on the system python3 (python3-gi). GNOME does not raise a window
opened from the background; it shows a "ready" notification instead. Raising it takes a startup
ID with a valid timestamp, which an unfocused process on Wayland can only get through Xwayland.
"""

import os
import subprocess
import sys
import time

os.environ["GDK_BACKEND"] = "x11"

import gi

gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GioUnix, GLib  # noqa: E402

EARLY_EXIT_SECONDS = 1.5  # A command that has not failed by then counts as opened.


def make_context() -> Gdk.AppLaunchContext:
    Gdk.init([])
    context = Gdk.Display.get_default().get_app_launch_context()
    context.set_timestamp(time.monotonic_ns() // 1_000_000 & 0xFFFFFFFF)
    context.unsetenv("GDK_BACKEND")  # Let the program pick its own backend.
    return context


def run(desktop_id: str, *command: str) -> bool:
    """Run the command with a startup ID that brings its window to front."""
    context, app = make_context(), GioUnix.DesktopAppInfo.new(f"{desktop_id}.desktop")
    token = context.get_startup_notify_id(app, []) if app else None
    Gdk.Display.get_default().sync()
    environment = {key: value for key, value in os.environ.items() if key != "GDK_BACKEND"}
    if token:
        environment |= {"DESKTOP_STARTUP_ID": token, "XDG_ACTIVATION_TOKEN": token}
    process = subprocess.Popen(command, env=environment)  # noqa: S603 - fixed in projects.py
    try:
        return process.wait(EARLY_EXIT_SECONDS) == 0
    except subprocess.TimeoutExpired:
        return True


def main(kind: str, value: str) -> bool:
    context = make_context()
    loop = GLib.MainLoop()
    results = []

    # Wait for the reply: the request goes over D-Bus, and exiting early leaves the program
    # running without a window.
    def finish(source, result, complete) -> None:
        try:
            results.append(complete(result))
        except GLib.Error:
            results.append(False)
        loop.quit()

    if kind == "app":
        app = GioUnix.DesktopAppInfo.new(f"{value}.desktop")
        app.launch_uris_async([], context, None, finish, app.launch_uris_finish)
    else:
        complete = Gio.AppInfo.launch_default_for_uri_finish
        Gio.AppInfo.launch_default_for_uri_async(value, context, None, finish, complete)
    loop.run()
    return results[0]


if __name__ == "__main__":
    kind, *values = sys.argv[1:]
    sys.exit(0 if (run(*values) if kind == "run" else main(kind, *values)) else 1)
