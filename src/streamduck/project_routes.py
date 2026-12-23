"""Routes for the Projects screen."""

from aiohttp import web

from streamduck.apps import LaunchError
from streamduck.projects import ACTIONS


class ProjectRoutes:
    def __init__(self, services) -> None:
        self._services = services

    def register(self, router: web.UrlDispatcher) -> None:
        router.add_get("/api/projects", self.items)
        router.add_post("/api/projects/{name}/{action}", self.open)

    async def items(self, _: web.Request) -> web.Response:
        services = self._services
        return web.json_response({"items": await services.projects.read(services.git)})

    async def open(self, request: web.Request) -> web.Response:
        name, action = request.match_info["name"], request.match_info["action"]
        services = self._services
        if action not in ACTIONS or name not in services.projects.chosen():
            raise web.HTTPNotFound(text="This folder or action is not on the list.")
        try:
            message = await services.projects.open(name, action)
        except (LaunchError, OSError) as error:
            text = str(error) if isinstance(error, LaunchError) else "Could not run the command."
            services.journal.add("app", f"{name}: could not open {ACTIONS[action]}", text, ok=False)
            raise web.HTTPBadGateway(text=text) from error
        services.journal.add("app", message)
        return web.json_response({"message": message})
