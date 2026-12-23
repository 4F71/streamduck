"""Command line entry point."""

import argparse
import asyncio
import getpass
import logging
import os
import sys
from datetime import datetime

from aiohttp import web

from streamduck.apps import APPS, WORKSPACE
from streamduck.auth import CODE_TTL_SECONDS, Auth
from streamduck.catalog import EXTRA_FILE, Catalog, installed
from streamduck.config import HOST, Config, ConfigError, load_config
from streamduck.pin import PIN_FILE, PinLock, is_pin
from streamduck.projects import PROJECTS_FILE, Projects
from streamduck.server import create_app
from streamduck.services import Services
from streamduck.translation import DEEPL_FILE, TranslationError, Translator


def serve(config: Config, auth: Auth) -> None:
    logging.basicConfig(level=logging.WARNING)
    app = create_app(config, auth, Services(config.state_dir))
    web.run_app(app, host=HOST, port=config.port, access_log=None)


def set_deepl_key(translator: Translator) -> None:
    """Ask for the key without echoing it; save it only if DeepL accepts it."""
    key = getpass.getpass("DeepL API key (hidden while typing): ").strip()
    if not key:
        sys.exit("No key entered.")
    try:
        used, limit = asyncio.run(translator.usage(key))
    except TranslationError as error:
        sys.exit(f"Not saved: {error}")
    translator.save_key(key)
    print(f"Key saved. {used:,} of {limit:,} characters used this month.")


def set_pin(lock: PinLock) -> None:
    pin = getpass.getpass("New PIN, 4-8 digits (leave empty to remove it): ").strip()
    if not pin:
        lock.remove()
        print("PIN removed.")
    elif not is_pin(pin):
        sys.exit("Not saved: the PIN must be 4-8 digits.")
    elif getpass.getpass("Repeat the PIN: ").strip() != pin:
        sys.exit("Not saved: the PINs do not match.")
    else:
        lock.save(pin)
        print("PIN saved. It will be asked before any change on GitHub.")


def list_devices(auth: Auth) -> None:
    for device in auth.devices():
        seen = datetime.fromtimestamp(device["seen"]).astimezone()
        print(f"{device['name'] or 'Unnamed device'} (last seen {seen:%Y-%m-%d %H:%M})")
    print(f"{len(auth.devices())} device(s) paired.")


def edit_programs(catalog: Catalog) -> None:
    """Add a program to the ones the phone can pick, or remove one added earlier."""
    extras = catalog.extras()
    print("Added programs:", ", ".join(extras.values()) or "none")
    query = input("Name of the program to add or remove: ").strip().lower()
    names = {**installed(), **extras}
    found = [(key, name) for key, name in names.items() if query and query in name.lower()]
    if not found:
        sys.exit("No program found with that name.")
    for number, (key, name) in enumerate(found, 1):
        print(f"{number}. {name} ({key}){' - added, select to remove' if key in extras else ''}")
    choice = input("Number: ").strip()
    if not choice.isdecimal() or not 1 <= int(choice) <= len(found):
        sys.exit("Nothing changed.")
    key, name = found[int(choice) - 1]
    if key in extras:
        catalog.remove(key)
        print(f"{name} removed.")
        return
    if any(app.desktop_id == key for app in APPS.values()):
        sys.exit(f"{name} is already on the list.")
    try:
        catalog.add(key, name)
    except ValueError as error:
        sys.exit(str(error))
    print(f"{name} added. Long-press the home screen on the phone to place it.")


def edit_projects(projects: Projects) -> None:
    """Choose the folders shown on the Projects screen."""
    folders, chosen = projects.folders(), projects.chosen()
    if not folders:
        sys.exit("No projects found in the workspace folder.")
    for number, name in enumerate(folders, 1):
        print(f"{number}. {name}{' - selected' if name in chosen else ''}")
    answer = input("Numbers to add or remove (for example: 3 7 12): ")
    numbers = answer.replace(",", " ").split()
    if not numbers or not all(
        item.isdecimal() and 1 <= int(item) <= len(folders) for item in numbers
    ):
        sys.exit("Nothing changed.")
    projects.toggle([folders[int(item) - 1] for item in numbers])
    print("On the Projects screen:", ", ".join(projects.chosen()) or "none")


def main() -> None:
    parser = argparse.ArgumentParser(prog="streamduck", description="Phone control panel")
    parser.add_argument(
        "command",
        nargs="?",
        default="serve",
        choices=("serve", "pair", "revoke", "devices", "pin", "programs", "projects", "deepl"),
        help="serve: start the server, pair: create a pairing code, "
        "revoke: remove every paired phone, "
        "devices: list paired devices, pin: set a PIN for GitHub changes, "
        "programs: choose which programs the phone can use, "
        "projects: choose the folders shown on the Projects screen, "
        "deepl: save the key for lyrics translation",
    )
    command = parser.parse_args().command
    try:
        config = load_config(os.environ)
    except ConfigError as error:
        sys.exit(f"Configuration error: {error}")
    auth = Auth(config.state_dir)
    if command == "pair":
        print(f"Pairing code: {auth.create_code()} (valid for {CODE_TTL_SECONDS} seconds)")
    elif command == "revoke":
        auth.revoke_all()
        print("Every phone has been unpaired.")
    elif command == "devices":
        list_devices(auth)
    elif command == "pin":
        set_pin(PinLock(config.state_dir / PIN_FILE))
    elif command == "programs":
        edit_programs(Catalog(config.state_dir / EXTRA_FILE))
    elif command == "projects":
        edit_projects(Projects(config.state_dir / PROJECTS_FILE, WORKSPACE))
    elif command == "deepl":
        set_deepl_key(Translator(config.state_dir / DEEPL_FILE))
    else:
        serve(config, auth)


if __name__ == "__main__":
    main()
