"""GitHub data and allowed actions. The token comes from `gh` and never reaches the phone."""

import asyncio
import re
import time
from datetime import datetime

import aiohttp

from streamduck.contributions import day_counts, past_query, to_stats

API = "https://api.github.com"
TIMEOUT = aiohttp.ClientTimeout(total=15)
TOKEN_TIMEOUT_SECONDS = 5
CHECK_SECONDS = 24 * 3600
HISTORY_SECONDS = 24 * 3600
BRANCH = re.compile(r"(?!.*(?:\.\.|//|@\{))[A-Za-z0-9][A-Za-z0-9._/-]{0,99}(?<![./])")
PAGE = re.compile(
    r"(?:(?:pull|issues|actions/runs)/\d+|commit/[0-9a-f]{40}|tree/[A-Za-z0-9._/-]+)?"
)

OVERVIEW = """{ viewer {
  contributionsCollection { contributionYears contributionCalendar { weeks { contributionDays {
    date contributionCount contributionLevel } } } }
  repositories(first: 100, ownerAffiliations: OWNER,
  orderBy: {field: PUSHED_AT, direction: DESC}) { nodes {
    nameWithOwner name description isPrivate isArchived pushedAt
    issues(states: OPEN) { totalCount } 
    pullRequests(states: OPEN, first: 10) { totalCount nodes { number title isDraft } }
    defaultBranchRef { target { ... on Commit {
      messageHeadline statusCheckRollup { state } } } } } } } }"""

DETAIL = """query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) {
  id nameWithOwner
  defaultBranchRef { name target { ... on Commit { oid history(first: 30) { nodes {
    oid messageHeadline committedDate author { name } statusCheckRollup { state } } } } } }
  refs(refPrefix: "refs/heads/", first: 50) { nodes {
    name target { ... on Commit { messageHeadline committedDate } } } }
  issues(states: OPEN, first: 30, orderBy: {field: UPDATED_AT, direction: DESC}) { nodes {
    number title updatedAt author { login } } }
  pullRequests(states: OPEN, first: 30, orderBy: {field: UPDATED_AT, direction: DESC}) { nodes {
    number title updatedAt isDraft mergeable headRefName baseRefName
    commits(last: 1) { nodes { commit { statusCheckRollup { state } } } } } } } }"""


class GitHubError(RuntimeError):
    """A GitHub error that is safe to show to the user."""


async def read_token() -> str:
    try:
        process = await asyncio.create_subprocess_exec(
            "gh", "auth", "token",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )  # fmt: skip
        output, _ = await asyncio.wait_for(process.communicate(), TOKEN_TIMEOUT_SECONDS)
    except (OSError, TimeoutError) as error:
        raise GitHubError("Could not read the GitHub session.") from error
    token = output.decode().strip()
    if not token:
        raise GitHubError("Not signed in to GitHub. Run `gh auth login` on the computer.")
    return token


def _check(commit: dict | None) -> str:
    return ((commit or {}).get("statusCheckRollup") or {}).get("state") or ""


def to_repository(node: dict) -> dict:
    commit = (node["defaultBranchRef"] or {}).get("target") or {}
    return {
        "id": node["nameWithOwner"],
        "name": node["name"],
        "description": node["description"] or "",
        "private": node["isPrivate"],
        "archived": node["isArchived"],
        "pushed": node["pushedAt"],
        "issues": node["issues"]["totalCount"],
        "pulls": node["pullRequests"]["totalCount"],
        "openPulls": [
            {"number": item["number"], "title": item["title"], "draft": item["isDraft"]}
            for item in node["pullRequests"]["nodes"]
        ],
        "commit": commit.get("messageHeadline") or "",
        "check": _check(commit),
    }


def to_detail(node: dict, runs: list[dict]) -> dict:
    default = node["defaultBranchRef"] or {}
    history = ((default.get("target") or {}).get("history") or {}).get("nodes") or []
    return {
        "id": node["nameWithOwner"],
        "default": default.get("name") or "",
        "commits": [
            {
                "sha": item["oid"],
                "title": item["messageHeadline"],
                "author": (item["author"] or {}).get("name") or "",
                "time": item["committedDate"],
                "check": _check(item),
            }
            for item in history
        ],
        "branches": [
            {
                "name": item["name"],
                "title": (item["target"] or {}).get("messageHeadline") or "",
                "time": (item["target"] or {}).get("committedDate"),
            }
            for item in node["refs"]["nodes"]
        ],
        "issues": [
            {
                "number": item["number"],
                "title": item["title"],
                "author": (item["author"] or {}).get("login") or "",
                "time": item["updatedAt"],
            }
            for item in node["issues"]["nodes"]
        ],
        "pulls": [
            {
                "number": item["number"],
                "title": item["title"],
                "draft": item["isDraft"],
                "mergeable": item["mergeable"],
                "head": item["headRefName"],
                "base": item["baseRefName"],
                "time": item["updatedAt"],
                "check": _check((item["commits"]["nodes"] or [{}])[0].get("commit")),
            }
            for item in node["pullRequests"]["nodes"]
        ],
        "runs": [
            {
                "id": run["id"],
                "title": run["display_title"],
                "name": run["name"] or "",
                "branch": run["head_branch"] or "",
                "status": run["status"],
                "conclusion": run["conclusion"] or "",
                "time": run["updated_at"],
            }
            for run in runs
        ],
    }


def to_check_notices(notifications: list[dict], now: float) -> list[dict]:
    """Actions results from the last day."""
    checks = [
        {
            "id": item["id"],
            "time": datetime.fromisoformat(item["updated_at"]).timestamp(),
            "title": item["subject"]["title"],
            "repository": item["repository"]["name"],
        }
        for item in notifications
        if item["subject"]["type"] == "CheckSuite"
    ]
    return [check for check in checks if now - check["time"] < CHECK_SECONDS]


class GitHub:
    def __init__(self, token=read_token) -> None:
        self._read_token = token
        self._token = ""
        self._known: frozenset[str] = frozenset()
        self._past: tuple[float, dict[str, int]] | None = None

    async def _request(self, method: str, path: str, body: dict | None = None) -> object:
        self._token = self._token or await self._read_token()
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "local-panel",
        }
        try:
            async with (
                aiohttp.ClientSession(timeout=TIMEOUT, headers=headers) as session,
                session.request(method, API + path, json=body) as response,
            ):
                data = await response.json() if response.content_type.endswith("json") else {}
                status = response.status
        except (aiohttp.ClientError, TimeoutError, ValueError) as error:
            raise GitHubError("Could not reach GitHub.") from error
        if status == 401:
            self._token = ""
        if status >= 400:
            message = data.get("message") if isinstance(data, dict) else ""
            raise GitHubError(f"GitHub refused: {message or status}")
        return data

    async def _query(self, query: str, variables: dict | None = None) -> dict:
        data = await self._request(
            "POST", "/graphql", {"query": query, "variables": variables or {}}
        )
        if not data.get("data") or None in data["data"].values():
            errors = data.get("errors") or [{}]
            raise GitHubError(
                errors[0].get("message") or "Could not read the response from GitHub."
            )
        return data["data"]

    async def _past_counts(self, years: list[int]) -> dict[str, int]:
        """Daily contributions of all years. The past does not change, so read it once a day."""
        now = time.monotonic()
        if self._past and now - self._past[0] < HISTORY_SECONDS:
            return self._past[1]
        if not years:
            return {}
        collections = (await self._query(past_query(years)))["viewer"].values()
        counts: dict[str, int] = {}
        for item in collections:
            counts = {**counts, **day_counts(item["contributionCalendar"])}
        self._past = (now, counts)
        return counts

    async def overview(self) -> dict:
        data, notifications = await asyncio.gather(
            self._query(OVERVIEW), self._request("GET", "/notifications?per_page=30")
        )
        repositories = [
            to_repository(node) for node in data["viewer"]["repositories"]["nodes"] if node
        ]
        self._known = frozenset(item["id"] for item in repositories)
        contributions = data["viewer"]["contributionsCollection"]
        past = await self._past_counts(contributions["contributionYears"])
        return {
            "repositories": repositories,
            "stats": to_stats(past, contributions["contributionCalendar"]),
            "checks": to_check_notices(notifications, time.time()),
        }

    async def require_known(self, repository: str) -> None:
        """Only the user's own repositories can be acted on."""
        if repository not in self._known:
            await self.overview()
        if repository not in self._known:
            raise GitHubError("This repository is not on your list.")

    async def detail(self, repository: str) -> dict:
        await self.require_known(repository)
        owner, name = repository.split("/")
        data, runs = await asyncio.gather(
            self._query(DETAIL, {"owner": owner, "name": name}),
            self._request("GET", f"/repos/{repository}/actions/runs?per_page=20"),
        )
        return to_detail(data["repository"], runs["workflow_runs"])

    async def create_issue(self, repository: str, title: str, body: str) -> str:
        await self.require_known(repository)
        data = await self._request(
            "POST", f"/repos/{repository}/issues", {"title": title, "body": body}
        )
        return f"Issue #{data['number']} created"

    async def merge(self, repository: str, number: int) -> str:
        await self.require_known(repository)
        await self._request("PUT", f"/repos/{repository}/pulls/{number}/merge", {})
        return f"PR #{number} merged"

    async def close_pull(self, repository: str, number: int) -> str:
        await self.require_known(repository)
        await self._request("PATCH", f"/repos/{repository}/pulls/{number}", {"state": "closed"})
        return f"PR #{number} closed"

    async def create_branch(self, repository: str, name: str) -> str:
        await self.require_known(repository)
        if not BRANCH.fullmatch(name):
            raise GitHubError("Invalid branch name.")
        info = await self._request("GET", f"/repos/{repository}")
        head = await self._request(
            "GET", f"/repos/{repository}/git/ref/heads/{info['default_branch']}"
        )
        reference = {"ref": f"refs/heads/{name}", "sha": head["object"]["sha"]}
        await self._request("POST", f"/repos/{repository}/git/refs", reference)
        return f"{name} created"

    async def page(self, repository: str, path: str) -> str:
        """Build the URL to open on the computer; the client never supplies a full one."""
        await self.require_known(repository)
        if not PAGE.fullmatch(path) or ".." in path:
            raise GitHubError("Invalid page address.")
        return f"https://github.com/{repository}/{path}"
