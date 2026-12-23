"""Routes for the word book."""

from aiohttp import web

from streamduck.lyrics import LyricsError
from streamduck.requests import read_object, read_song
from streamduck.translation import TranslationError
from streamduck.wordbook import WordError, clean


class WordRoutes:
    def __init__(self, services) -> None:
        self._services = services

    def register(self, router: web.UrlDispatcher) -> None:
        router.add_get("/api/words", self.items)
        router.add_post("/api/words", self.add)
        router.add_post("/api/words/{id}/{action:known|again|remove}", self.change)

    async def items(self, _: web.Request) -> web.Response:
        return web.json_response({"items": self._services.words.items()})

    async def add(self, request: web.Request) -> web.Response:
        data, services = await read_object(request), self._services
        word, line = data.get("word"), data.get("line")
        if not isinstance(word, str) or not isinstance(line, str) or not clean(word):
            raise web.HTTPBadRequest(text="Invalid word.")
        song = await read_song(services)
        try:
            lyrics = await services.lyrics.read(song)
            texts = [item["text"] for item in lyrics["lines"]] or lyrics["plain"]
            # Only lyrics of the current song may be sent to the translation service.
            if line not in texts or clean(word) not in line.lower():
                raise web.HTTPConflict(text="The song changed, try again.")
            cache = services.translator.cache(services.lyrics.path(song))

            async def define(text: str, source: str) -> tuple[str, str]:
                return await services.translator.define(text, source, texts, cache)

            item = await services.words.add(word, line, song, define)
        except (LyricsError, TranslationError, WordError) as error:
            raise web.HTTPBadGateway(text=str(error)) from error
        return web.json_response({"item": item, "items": services.words.items()})

    async def change(self, request: web.Request) -> web.Response:
        words, item_id = self._services.words, request.match_info["id"]
        action = request.match_info["action"]
        if action == "remove":
            is_found = words.remove(item_id)
        else:
            is_found = words.review(item_id, is_known=action == "known")
        if not is_found:
            raise web.HTTPNotFound(text="This word is not in the word book.")
        return web.json_response({"items": words.items()})
