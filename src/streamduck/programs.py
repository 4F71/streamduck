"""Quit programs from the RAM list, after a confirmation. The list only changes here."""

import asyncio
import os

import psutil

from streamduck.apps import APPS, LaunchError, find_processes, stop_processes
from streamduck.system import program_name, program_sizes

GIB = 1024**3
QUIT_TIMEOUT_SECONDS = 12  # A browser takes a while to save its session.
# Name -> warning on the confirmation screen. Programs not listed here get no quit button.
QUITTABLE = {
    "Firefox": "Tabs can be restored, but unsent forms and active downloads are lost.",
    "Chrome": "Unsent forms and active downloads are lost.",
    "VS Code": "Its terminals and running Claude Code sessions close too.",
    "Spotify": "The music stops.",
    "Claude Desktop": "A response in progress is cut off.",
    "KeePassXC": "The password vault is locked.",
    "Geary": "Check for unfinished drafts first.",
}
# Tapping their tile does not quit these, so they stay listed even when they use little memory.
TRAY_APPS = {app.name: app for app in APPS.values() if app.stays_in_tray}


def private_bytes(roots: list[psutil.Process]) -> int:
    """Memory used by a program and its child processes, without shared pages."""
    total = 0
    for root in roots:
        try:
            family = [root, *root.children(recursive=True)]
        except psutil.Error:
            continue
        for process in family:
            try:
                memory = process.memory_info()
            except psutil.Error:
                continue
            total += memory.rss - memory.shared
    return total


def with_tray(programs: list[dict]) -> list[dict]:
    """Append running tray programs to the list."""
    listed = {program["name"] for program in programs}
    found = {name: find_processes(app) for name, app in TRAY_APPS.items() if name not in listed}
    extra = [
        {"name": name, "bytes": private_bytes(processes)}
        for name, processes in found.items()
        if processes
    ]
    return [*programs, *extra]


def with_quit(programs: list[dict]) -> list[dict]:
    return [{**program, "warning": QUITTABLE.get(program["name"])} for program in programs]


def _name(process: psutil.Process | None) -> str | None:
    try:
        if process is None or process.uids().real != os.getuid():
            return None
        return program_name(process.exe())
    except psutil.Error:
        return None


def find_roots(name: str) -> list[psutil.Process]:
    """Main processes of a program; they close their own children, such as tabs."""
    if name in TRAY_APPS:
        return find_processes(TRAY_APPS[name])
    found = []
    for process in psutil.process_iter():
        if _name(process) != name:
            continue
        try:
            parent = process.parent()
        except psutil.Error:
            continue
        if _name(parent) != name:
            found.append(process)
    return found


async def quit_program(name: str) -> str:
    roots = await asyncio.to_thread(find_roots, name)
    if not roots:
        raise LaunchError(f"{name} is already closed.")
    if name in TRAY_APPS:
        size = await asyncio.to_thread(private_bytes, roots)
    else:
        size = (await asyncio.to_thread(program_sizes))[name]
    if not await stop_processes(lambda: find_roots(name), QUIT_TIMEOUT_SECONDS):
        raise LaunchError(
            f"{name} did not close, it may be waiting for confirmation on the computer."
        )
    return f"{name} closed, about {size / GIB:.1f} GB freed"
