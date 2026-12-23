"""Routes for GitHub and local git."""

from collections.abc import Awaitable

from aiohttp import web

from streamduck.apps import LaunchError, open_uri
from streamduck.auth import COOKIE_NAME
from streamduck.git_local import GitError
from streamduck.github import GitHubError
from streamduck.notices import Alert
from streamduck.requests import read_object

MAX_TITLE = 200
MAX_TEXT = 8000
LOCAL_ACTIONS = frozenset({"stage", "unstage", "commit", "push", "pull", "switch"})
NOTIFIED = frozenset({"push", "pull", "merge"})  # Slow actions whose result is worth a notice.
# These change what the repository list shows, so it is refreshed right away.
LISTED = frozenset({"commit", "push", "pull", "switch", "issue", "merge", "close", "branch"})
# Changes that leave the computer; these ask for the PIN if one is set.
GUARDED = frozenset({"push", "issue", "merge", "close", "branch"})
REPOSITORY = r"/{owner:[\w.-]+}/{name:[\w.-]+}"


def _text(data: dict, key: str, limit: int, *, required: bool = True) -> str:
    value = data.get(key, "")
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise web.HTTPBadRequest(text="Missing or too long text.")
    return value.strip()


def _number(data: dict) -> int:
    value = data.get("number")
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise web.HTTPBadRequest(text="Invalid number.")
    return value


class PinRequired(web.HTTPClientError):
    """The panel asks for the PIN when it sees this status code."""

    status_code = 423


class WorkspaceRoutes:
    def __init__(self, services) -> None:
        self._services = services

    def register(self, router: web.UrlDispatcher) -> None:
        router.add_get(f"/api/github{REPOSITORY}", self.detail)
        router.add_post(f"/api/github{REPOSITORY}/{{action}}", self.change)
        router.add_get(f"/api/git{REPOSITORY}", self.status)
        router.add_post(f"/api/git{REPOSITORY}/{{action}}", self.run_git)

    def _require_pin(self, request: web.Request, action: str) -> None:
        is_open = self._services.pin.is_open(request.cookies.get(COOKIE_NAME, ""))
        if action in GUARDED and not is_open:
            raise PinRequired(text="PIN required.")

    @staticmethod
    def _repository(request: web.Request) -> str:
        return f"{request.match_info['owner']}/{request.match_info['name']}"

    async def _read(self, work: Awaitable[dict]) -> web.Response:
        try:
            return web.json_response(await work)
        except (GitHubError, GitError) as error:
            raise web.HTTPBadGateway(text=str(error)) from error

    async def _do(self, title: str, action: str, work: Awaitable[str]) -> web.Response:
        """Run the action and record the result in the history and, if needed, as a notice."""
        services = self._services
        try:
            message = await work
        except (GitHubError, GitError, LaunchError, OSError) as error:
            text = str(error) if not isinstance(error, OSError) else "Could not run the command."
            services.journal.add("command", title, text, ok=False)
            services.notices.push(Alert("", f"{title} failed", text, "warning", "activity"))
            services.hub.refresh("notices")
            raise web.HTTPBadGateway(text=text) from error
        services.journal.add("command", title, message)
        if action in LISTED:
            services.hub.refresh("github")
        if action in NOTIFIED:
            services.notices.push(Alert("", title, message, "info", "activity"))
            services.hub.refresh("notices")
        return web.json_response({"message": message})

    async def detail(self, request: web.Request) -> web.Response:
        return await self._read(self._services.github.detail(self._repository(request)))

    async def status(self, request: web.Request) -> web.Response:
        return await self._read(self._git_status(self._repository(request)))

    async def _git_status(self, repository: str) -> dict:
        await self._services.github.require_known(repository)
        return await self._services.git.status(repository)

    async def _run_git(self, repository: str, action: str, data: dict) -> str:
        await self._services.github.require_known(repository)
        return await self._services.git.run(repository, action, data)

    async def run_git(self, request: web.Request) -> web.Response:
        action, repository = request.match_info["action"], self._repository(request)
        if action not in LOCAL_ACTIONS:
            raise web.HTTPNotFound(text="Unknown git action.")
        self._require_pin(request, action)
        work = self._run_git(repository, action, await read_object(request))
        return await self._do(f"{repository.split('/')[1]}: git {action}", action, work)

    async def change(self, request: web.Request) -> web.Response:
        action, repository = request.match_info["action"], self._repository(request)
        self._require_pin(request, action)
        data, github = await read_object(request), self._services.github
        name = repository.split("/")[1]
        match action:
            case "issue":
                title = _text(data, "title", MAX_TITLE)
                text = _text(data, "body", MAX_TEXT, required=False)
                work = github.create_issue(repository, title, text)
            case "merge":
                work = github.merge(repository, _number(data))
            case "close":
                work = github.close_pull(repository, _number(data))
            case "branch":
                work = github.create_branch(repository, _text(data, "name", 100))
            case "open":
                work = self._open(repository, _text(data, "page", 200, required=False))
            case _:
                raise web.HTTPNotFound(text="Unknown GitHub action.")
        return await self._do(f"{name}: GitHub {action}", action, work)

    async def _open(self, repository: str, page: str) -> str:
        await open_uri("the browser", await self._services.github.page(repository, page))
        return "Opened on the computer"
