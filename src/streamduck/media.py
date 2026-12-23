"""Spotify control over MPRIS (D-Bus)."""

import asyncio
import logging
from collections.abc import Callable
from urllib.parse import urlsplit

import aiohttp
from dbus_fast import BusType, Message, MessageType, Variant
from dbus_fast.aio import MessageBus

CALL_TIMEOUT_SECONDS = 3

log = logging.getLogger(__name__)

SPOTIFY = "org.mpris.MediaPlayer2.spotify"
PATH = "/org/mpris/MediaPlayer2"
PLAYER = "org.mpris.MediaPlayer2.Player"
PROPERTIES = "org.freedesktop.DBus.Properties"
DBUS = "org.freedesktop.DBus"
COMMANDS = {"play_pause": "PlayPause", "next": "Next", "previous": "Previous"}
ART_HOST = "i.scdn.co"
ART_MAX_BYTES = 3_000_000
ART_TIMEOUT = aiohttp.ClientTimeout(total=8)


class MediaError(RuntimeError):
    """Spotify could not be reached."""


def _plain(value: object) -> object:
    return value.value if isinstance(value, Variant) else value


def to_state(properties: dict) -> dict:
    metadata = {key: _plain(item) for key, item in (properties.get("Metadata") or {}).items()}
    return {
        "state": "ready",
        "playing": properties.get("PlaybackStatus") == "Playing",
        "title": metadata.get("xesam:title") or "",
        "artist": ", ".join(metadata.get("xesam:artist") or []),
        "album": metadata.get("xesam:album") or "",
        "length": (metadata.get("mpris:length") or 0) / 1e6,
        "position": (properties.get("Position") or 0) / 1e6,
        "volume": properties.get("Volume"),
        "art": metadata.get("mpris:artUrl") or "",
    }


def is_allowed_art(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.netloc == ART_HOST


async def read_limited(stream: aiohttp.StreamReader, limit: int) -> bytes | None:
    """Read the whole body, or return None if it exceeds the limit."""
    data = b""
    async for chunk in stream.iter_any():
        data += chunk
        if len(data) > limit:
            return None
    return data


class Media:
    def __init__(self) -> None:
        self._bus: MessageBus | None = None
        self._art: tuple[str, bytes, str] | None = None

    async def connect(self, on_change: Callable[[], None]) -> None:
        self._bus = await MessageBus(bus_type=BusType.SESSION).connect()

        def handle(message: Message) -> None:
            if message.message_type is not MessageType.SIGNAL:
                return
            is_player = message.path == PATH and message.member in {"PropertiesChanged", "Seeked"}
            is_owner = message.member == "NameOwnerChanged" and message.body[0] == SPOTIFY
            if is_player or is_owner:
                on_change()

        self._bus.add_message_handler(handle)
        for rule in (
            f"type='signal',sender='{SPOTIFY}',path='{PATH}'",
            f"type='signal',sender='{DBUS}',member='NameOwnerChanged',arg0='{SPOTIFY}'",
        ):
            await self._call(DBUS, "/org/freedesktop/DBus", DBUS, "AddMatch", "s", [rule])

    async def close(self) -> None:
        if self._bus:
            self._bus.disconnect()

    async def _call(self, name, path, interface, member, signature="", body=()) -> list:
        if self._bus is None:
            raise MediaError("No D-Bus connection.")
        message = Message(
            destination=name,
            path=path,
            interface=interface,
            member=member,
            signature=signature,
            body=list(body),
        )
        try:
            reply = await asyncio.wait_for(self._bus.call(message), CALL_TIMEOUT_SECONDS)
        except TimeoutError as error:
            raise MediaError("No reply received.") from error
        if reply is None or reply.message_type is MessageType.ERROR:
            raise MediaError(reply.error_name if reply else "No reply.")
        return reply.body

    async def read(self) -> dict:
        try:
            owned = await self._call(
                DBUS, "/org/freedesktop/DBus", DBUS, "NameHasOwner", "s", [SPOTIFY]
            )
            if not owned[0]:
                return {"state": "closed"}
            body = await self._call(SPOTIFY, PATH, PROPERTIES, "GetAll", "s", [PLAYER])
        except MediaError as error:
            log.warning("Could not read Spotify: %s", error)
            return {"state": "error"}
        return to_state({key: _plain(item) for key, item in body[0].items()})

    async def command(self, name: str) -> None:
        await self._call(SPOTIFY, PATH, PLAYER, COMMANDS[name])

    async def set_volume(self, volume: float) -> None:
        body = [PLAYER, "Volume", Variant("d", volume)]
        await self._call(SPOTIFY, PATH, PROPERTIES, "Set", "ssv", body)

    async def art(self) -> tuple[bytes, str] | None:
        """Cover of the current song. The client never supplies the URL."""
        url = (await self.read()).get("art", "")
        if not is_allowed_art(url):
            return None
        if self._art and self._art[0] == url:
            return self._art[1:]
        try:
            async with (
                aiohttp.ClientSession(timeout=ART_TIMEOUT) as session,
                session.get(url, allow_redirects=False) as response,
            ):
                if response.status != 200 or not response.content_type.startswith("image/"):
                    return None
                data = await read_limited(response.content, ART_MAX_BYTES)
                if data is None:
                    return None
                self._art = (url, data, response.content_type)
        except aiohttp.ClientError, TimeoutError:
            return None
        return self._art[1:]
