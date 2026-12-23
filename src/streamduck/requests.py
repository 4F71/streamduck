"""Request helpers shared by the routes."""

import json

from aiohttp import web


async def read_object(request: web.Request) -> dict:
    try:
        data = await request.json()
    except json.JSONDecodeError, UnicodeDecodeError:
        data = None
    if not isinstance(data, dict):
        raise web.HTTPBadRequest(text="Invalid request.")
    return data


async def read_song(services) -> dict:
    """Return the current song. Song details are never taken from the client."""
    song = await services.media.read()
    if song["state"] != "ready" or not song["title"]:
        raise web.HTTPNotFound(text="Nothing is playing.")
    return song
