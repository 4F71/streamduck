"""Minimize the active window of a program: `minimizer.py <program> [title]`.

Runs as a separate process on the system python3. Wayland does not let a program manage
another one's windows, so this presses the window's own minimize button through the
accessibility interface (AT-SPI). Exits with 0 if it minimized the window, and with 1 if the
active window belongs to another program or does not have the given title.
"""

import sys

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib  # noqa: E402

# The button name follows the desktop language; add yours if minimizing does nothing.
MINIMIZE = ("Minimize", "Simge durumuna küçült")
MAX_DEPTH = 25


def children(node) -> list:
    return [child for i in range(node.get_child_count()) if (child := node.get_child_at_index(i))]


def find_button(node, depth: int = 0):
    if node.get_role() == Atspi.Role.PUSH_BUTTON and node.get_name() in MINIMIZE:
        return node
    if depth >= MAX_DEPTH:
        return None
    return next(
        (found for child in children(node) if (found := find_button(child, depth + 1))), None
    )


def main(program: str, title: str | None = None) -> bool:
    for app in children(Atspi.get_desktop(0)):
        if app.get_name() != program:
            continue
        for window in children(app):
            is_active = window.get_state_set().contains(Atspi.StateType.ACTIVE)
            if is_active and title in (None, window.get_name()):
                button = find_button(window)
                return button is not None and button.do_action(0)
    return False


if __name__ == "__main__":
    try:
        sys.exit(0 if main(*sys.argv[1:3]) else 1)
    except GLib.Error:
        sys.exit(1)
