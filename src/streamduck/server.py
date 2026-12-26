"""HTTP application: panel files, pairing, the event stream and the allowed actions."""

import asyncio
import re
import time
from collections.abc import Awaitable
from datetime import datetime
from pathlib import Path

from aiohttp import web

from streamduck.apps import (
    WORKSPACE,
    App,
    LaunchError,
    toggle_terminal,
    toggle_workspace,
)
from streamduck.auth import COOKIE_MAX_AGE, COOKIE_NAME, Auth, device_name
from streamduck.config import Config
from streamduck.hub import encode
from streamduck.languages import translated_from
from streamduck.lyrics import LyricsError
from streamduck.media import COMMANDS, MediaError
from streamduck.pin import is_pin
from streamduck.programs import QUITTABLE, quit_program
from streamduck.project_routes import ProjectRoutes
from streamduck.requests import read_object, read_song
from streamduck.services import Services
from streamduck.translation import TranslationError
from streamduck.word_routes import WordRoutes
from streamduck.workspace_routes import WorkspaceRoutes

WEB_DIR = Path(__file__).parent / "web"
CONFIG = web.AppKey("config", Config)
AUTH = web.AppKey("auth", Auth)
SERVICES = web.AppKey("services", Services)
STOPPING = web.AppKey("stopping", asyncio.Event)
MAX_BODY_BYTES = 32 * 1024
PAIRING_CHECK_SECONDS = 1  # Beats arrive 20 times a second; do not hit the disk for each.
# Reachable without pairing; none of these reveal the state of the computer.
PUBLIC_PATHS = frozenset({"/", "/api/health", "/api/pair"})

SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-cache",
}


@web.middleware
async def check_host(request: web.Request, handler) -> web.StreamResponse:
    """Reject unknown Host headers (protects against DNS rebinding)."""
    if request.host not in request.app[CONFIG].allowed_hosts:
        raise web.HTTPForbidden(
            text="Access from this address is not allowed. "
            "The address and port must match the server's."
        )
    return await handler(request)


def is_paired(request: web.Request) -> bool:
    return request.app[AUTH].is_valid(request.cookies.get(COOKIE_NAME))


@web.middleware
async def check_access(request: web.Request, handler) -> web.StreamResponse:
    """Accept writes only from our own page, and everything private only from paired devices."""
    if request.method == "POST" and request.headers.get("Origin") != f"http://{request.host}":
        raise web.HTTPForbidden(text="The request did not come from the panel.")
    is_public = request.path in PUBLIC_PATHS or request.path.startswith("/static/")
    if not is_public and not is_paired(request):
        raise web.HTTPUnauthorized(text="This device is not paired.")
    return await handler(request)


async def add_security_headers(_: web.Request, response: web.StreamResponse) -> None:
    response.headers.update(SECURITY_HEADERS)


async def index(_: web.Request) -> web.FileResponse:
    return web.FileResponse(WEB_DIR / "index.html")


async def health(_: web.Request) -> web.Response:
    return web.json_response({"status": "ok"})


async def session(_: web.Request) -> web.Response:
    """Return 200 for a paired device; the middleware answers 401 for the rest."""
    return web.json_response({"paired": True})


async def pair(request: web.Request) -> web.Response:
    code = (await read_object(request)).get("code")
    is_code = isinstance(code, str) and re.fullmatch(r"[0-9]{8}", code)
    name = device_name(request.headers.get("User-Agent", ""))
    token = request.app[AUTH].redeem(code, name) if is_code else None
    if token is None:
        raise web.HTTPForbidden(text="The code is wrong or has expired.")
    response = web.json_response({"paired": True})
    response.set_cookie(
        COOKIE_NAME, token, max_age=COOKIE_MAX_AGE, httponly=True, samesite="Strict"
    )
    return response


async def unlock(request: web.Request) -> web.Response:
    """With the right PIN, let this device make changes on GitHub for a short while."""
    pin, lock = (await read_object(request)).get("pin"), request.app[SERVICES].pin
    device = request.cookies[COOKIE_NAME]
    # Blocks the event loop on purpose: parallel guesses cannot get past the attempt limit.
    if not is_pin(pin) or not lock.unlock(device, pin):
        text = "Too many wrong attempts, wait five minutes." if lock.is_waiting else "Wrong PIN."
        raise web.HTTPForbidden(text=text)
    return web.json_response({"ok": True})


async def events(request: web.Request) -> web.StreamResponse:
    """Stream state changes and a regular heartbeat."""
    response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
    await response.prepare(request)
    stopping = request.app[STOPPING]
    interval = request.app[CONFIG].heartbeat_seconds
    next_check = 0.0
    try:
        async with request.app[SERVICES].hub.subscribe() as queue:
            while not stopping.is_set():
                if time.monotonic() >= next_check:
                    if not is_paired(request):
                        break
                    next_check = time.monotonic() + PAIRING_CHECK_SECONDS
                try:
                    message = await asyncio.wait_for(queue.get(), interval)
                except TimeoutError:
                    message = encode("heartbeat", {})
                await response.write(message)
    except ConnectionResetError:
        pass  # The phone disconnected, which is expected.
    return response


def _find_app(request: web.Request) -> App:
    """Only programs listed on the computer can be opened."""
    app = request.app[SERVICES].catalog.apps().get(request.match_info["name"])
    if app is None:
        raise web.HTTPNotFound(text="This program is not on the list.")
    return app


async def toggle_app(request: web.Request) -> web.Response:
    app = _find_app(request)
    try:
        message = await request.app[SERVICES].apps.toggle(request.match_info["name"], app)
    except (LaunchError, OSError) as error:
        raise web.HTTPBadGateway(text=f"Could not open {app.name}.") from error
    return web.json_response({"message": message})


async def local_time(_: web.Request) -> web.Response:
    """Return local time as milliseconds to be read as if they were UTC."""
    now = datetime.now().astimezone()
    return web.json_response(
        {"local": round((now.timestamp() + now.utcoffset().total_seconds()) * 1000)}
    )


async def lyrics(request: web.Request) -> web.Response:
    services = request.app[SERVICES]
    song = await read_song(services)
    try:
        found = await services.lyrics.read(song)
    except LyricsError as error:
        raise web.HTTPBadGateway(text=str(error)) from error
    return web.json_response({**found, "title": song["title"]})


async def _or_default[T](request: Awaitable[T], default: T) -> T:
    try:
        return await request
    except TranslationError:
        return default


async def lyrics_translation(request: web.Request) -> web.Response:
    services = request.app[SERVICES]
    song = await read_song(services)
    try:
        found = await services.lyrics.read(song)
        lines = [line["text"] for line in found["lines"]] or found["plain"]
        path = services.lyrics.path(song)
        translator = services.translator
        translations = await translator.translate(lines, translator.cache(path))
    except (LyricsError, TranslationError) as error:
        raise web.HTTPBadGateway(text=str(error)) from error
    # The translation is still good without these two; a failed one is retried next time.
    words, language = await asyncio.gather(
        _or_default(translator.align(translations, translator.cache(path, "align")), {}),
        _or_default(translator.language(list(translations), translator.cache(path, "source")), ""),
    )
    return web.json_response(
        {
            "title": song["title"],
            "translations": translations,
            "words": words,
            "source": translated_from(language),
        }
    )


async def close_program(request: web.Request) -> web.Response:
    name, services = request.match_info["name"], request.app[SERVICES]
    if name not in QUITTABLE:
        raise web.HTTPNotFound(text="This program cannot be closed from the panel.")
    try:
        message = await quit_program(name)
    except LaunchError as error:
        services.journal.add("command", f"{name}: close", str(error), ok=False)
        raise web.HTTPBadGateway(text=str(error)) from error
    services.journal.add("command", f"{name}: close", message)
    services.hub.refresh("extras")
    services.hub.refresh("apps")
    return web.json_response({"message": message})


async def show_workspace(request: web.Request) -> web.Response:
    journal = request.app[SERVICES].journal
    try:
        message = await toggle_workspace()
    except (LaunchError, OSError) as error:
        journal.add("app", f"Could not open the {WORKSPACE.name} folder", ok=False)
        raise web.HTTPBadGateway(text="Could not open the folder.") from error
    journal.add("app", f"{WORKSPACE.name}: {message}")
    return web.json_response({"message": message})


async def bring_terminal(request: web.Request) -> web.Response:
    journal = request.app[SERVICES].journal
    try:
        message = await toggle_terminal()
    except (LaunchError, OSError) as error:
        journal.add("app", "Could not open the terminal", ok=False)
        raise web.HTTPBadGateway(text="Could not open the terminal.") from error
    journal.add("app", message)
    return web.json_response({"message": message})


async def activity(request: web.Request) -> web.Response:
    return web.json_response({"items": await request.app[SERVICES].activity()})


async def update_notices(request: web.Request) -> web.Response:
    services = request.app[SERVICES]
    if request.match_info["action"] == "read":
        services.notices.mark_read()
    else:
        services.notices.clear()
    services.hub.refresh("notices")
    return web.json_response({"ok": True})


async def read_layout(request: web.Request) -> web.Response:
    return web.json_response(request.app[SERVICES].layout.read())


async def save_layout(request: web.Request) -> web.Response:
    layout = request.app[SERVICES].layout
    if not layout.save(await read_object(request)):
        raise web.HTTPBadRequest(text="Invalid layout.")
    return web.json_response(layout.read())


async def control_media(request: web.Request) -> web.Response:
    name = request.match_info["command"]
    media = request.app[SERVICES].media
    try:
        if name == "volume":
            await media.set_volume(_volume(await read_object(request)))
        elif name in COMMANDS:
            await media.command(name)
        else:
            raise web.HTTPNotFound(text="Unknown media command.")
    except MediaError as error:
        raise web.HTTPBadGateway(text="Spotify did not respond.") from error
    return web.json_response({"ok": True})


def _volume(data: dict) -> float:
    value = data.get("volume")
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 1:
        raise web.HTTPBadRequest(text="The volume must be between 0 and 1.")
    return float(value)


async def album_art(request: web.Request) -> web.Response:
    art = await request.app[SERVICES].media.art()
    if art is None:
        raise web.HTTPNotFound(text="No cover.")
    return web.Response(body=art[0], content_type=art[1])


async def _stop_streams(app: web.Application) -> None:
    app[STOPPING].set()


async def _run_services(app: web.Application):
    await app[SERVICES].start()
    yield
    await app[SERVICES].stop()


def create_app(config: Config, auth: Auth, services: Services) -> web.Application:
    app = web.Application(middlewares=[check_host, check_access], client_max_size=MAX_BODY_BYTES)
    app[CONFIG] = config
    app[AUTH] = auth
    app[SERVICES] = services
    app[STOPPING] = asyncio.Event()
    app.on_response_prepare.append(add_security_headers)
    app.on_shutdown.append(_stop_streams)
    app.cleanup_ctx.append(_run_services)
    app.router.add_get("/", index)
    app.router.add_get("/api/health", health)
    app.router.add_get("/api/session", session)
    app.router.add_post("/api/pair", pair)
    app.router.add_post("/api/pin", unlock)
    app.router.add_get("/events", events)
    app.router.add_post("/api/apps/{name}", toggle_app)
    app.router.add_post("/api/programs/{name}/quit", close_program)
    app.router.add_post("/api/workspace", show_workspace)
    app.router.add_post("/api/terminal", bring_terminal)
    app.router.add_get("/api/time", local_time)
    app.router.add_get("/api/lyrics", lyrics)
    app.router.add_get("/api/lyrics/translation", lyrics_translation)
    app.router.add_get("/api/activity", activity)
    app.router.add_post("/api/notices/{action:read|clear}", update_notices)
    app.router.add_get("/api/layout", read_layout)
    app.router.add_post("/api/layout", save_layout)
    app.router.add_post("/api/media/{command}", control_media)
    app.router.add_get("/api/art", album_art)
    WorkspaceRoutes(services).register(app.router)
    WordRoutes(services).register(app.router)
    ProjectRoutes(services).register(app.router)
    app.router.add_static("/static", WEB_DIR)
    return app
