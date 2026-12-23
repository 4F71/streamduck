"""Collects state and sends it to connected screens. Measures nothing when there are none."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

log = logging.getLogger(__name__)

QUEUE_SIZE = 20
LIVE_BACKLOG = 3  # A screen this many messages behind skips live data.


def encode(event: str, data: object) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()


class Hub:
    """`sources`: event name -> (reader, interval in seconds).

    `workers`: jobs that run while a screen is connected and push live data with `send`.
    """

    def __init__(
        self,
        sources: dict[str, tuple[Callable[[], Awaitable[object]], float]],
        workers: tuple[Callable[[], Awaitable[None]], ...] = (),
    ) -> None:
        self._sources = sources
        self._workers = workers
        self._latest: dict[str, bytes] = {}
        self._queues: set[asyncio.Queue[bytes]] = set()
        self._tasks: list[asyncio.Task] = []
        self._wake = {name: asyncio.Event() for name in sources}

    def refresh(self, name: str) -> None:
        """Read this source again without waiting for its interval."""
        self._wake[name].set()

    @asynccontextmanager
    async def subscribe(self) -> AsyncIterator[asyncio.Queue[bytes]]:
        queue: asyncio.Queue[bytes] = asyncio.Queue(QUEUE_SIZE)
        for message in self._latest.values():
            queue.put_nowait(message)
        self._queues.add(queue)
        if not self._tasks:
            self._tasks = [
                *(asyncio.create_task(self._poll(name)) for name in self._sources),
                *(asyncio.create_task(self._work(worker)) for worker in self._workers),
            ]
        try:
            yield queue
        finally:
            self._queues.discard(queue)
            if not self._queues:
                self._stop()

    def _stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        self._tasks = []
        self._latest = {}

    async def _work(self, worker: Callable[[], Awaitable[None]]) -> None:
        try:
            await worker()
        except Exception:
            log.exception("Background task stopped")

    def send(self, name: str, data: object) -> None:
        """Send live data: it is not kept, and screens that lag behind do not get it."""
        message = encode(name, data)
        for queue in self._queues:
            if queue.qsize() < LIVE_BACKLOG:
                queue.put_nowait(message)

    async def _poll(self, name: str) -> None:
        read, interval = self._sources[name]
        wake = self._wake[name]
        while True:
            wake.clear()
            try:
                self._publish(name, encode(name, await read()))
            except Exception:
                log.exception("could not read %s", name)
                self._publish(name, encode(name, {"state": "error"}))
            try:
                await asyncio.wait_for(wake.wait(), interval)
            except TimeoutError:
                continue

    def _publish(self, name: str, message: bytes) -> None:
        self._latest = {**self._latest, name: message}
        for queue in self._queues:
            if queue.full():
                queue.get_nowait()  # A slow screen loses the oldest message, not the newest.
            queue.put_nowait(message)
