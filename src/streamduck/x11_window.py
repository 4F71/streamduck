"""Bring an X11 window to front or minimize it: `x11_window.py toggle|show <WM_CLASS>`.

Runs as a separate process on the system python3. Electron apps expose no accessibility tree,
so `minimizer.py` cannot handle them, but they do use Xwayland windows. GNOME does not let an
Electron app raise itself when it is launched again; the window manager has to be asked directly.

Exit code: 0 brought to front, 3 minimized, 1 no such window.
"""

import os
import sys
import time

os.environ["GDK_BACKEND"] = "x11"

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Wnck", "3.0")
from gi.repository import Gdk, Wnck  # noqa: E402

SHOWN, MISSING, HIDDEN = 0, 1, 3
WAIT_SECONDS = 6  # For the window of a program that is still starting.
POLL_SECONDS = 0.2


def find(screen, wm_class: str):
    screen.force_update()
    windows = screen.get_windows()
    return next((item for item in windows if item.get_class_instance_name() == wm_class), None)


def main(action: str, wm_class: str) -> int:
    Gdk.init([])
    Wnck.set_client_type(Wnck.ClientType.PAGER)
    screen = Wnck.Screen.get_default()
    deadline = time.monotonic() + (WAIT_SECONDS if action == "show" else 0)
    while (window := find(screen, wm_class)) is None:
        if time.monotonic() >= deadline:
            return MISSING
        time.sleep(POLL_SECONDS)
    is_hiding = action == "toggle" and window.is_active()
    if is_hiding:
        window.minimize()
    else:
        window.activate(time.monotonic_ns() // 1_000_000 & 0xFFFFFFFF)
    Gdk.Display.get_default().sync()  # Do not exit before the request is sent.
    return HIDDEN if is_hiding else SHOWN


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
