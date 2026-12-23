"""Allowed git actions on local repositories. No force push, reset or delete."""

import asyncio
import os
import re
from pathlib import Path

from streamduck.github import BRANCH

COMMAND_TIMEOUT_SECONDS = 90
STOP_TIMEOUT_SECONDS = 5
MAX_PARALLEL = 4
MAX_MESSAGE = 2000
REMOTE = re.compile(r"github\.com[:/](?P<id>[^/\s]+/[^/\s]+?)(?:\.git)?/?\s*$", re.IGNORECASE)
CREDENTIALS = re.compile(r"(https?://)[^@/\s]+@")
SECRET_FILE = re.compile(
    r"(^|/)(\.env(\.(?!example$|sample$|template$)[^/]*)?|[^/]+\.env|\.envrc|\.npmrc|\.pypirc"
    r"|\.netrc|_netrc|\.git-credentials|\.htpasswd|\.pgpass|\.my\.cnf|\.vault-token|kubeconfig"
    r"|\.(aws|ssh|kube|docker|gnupg)/.+|service[-_]?account[^/]*\.json|client_secret[^/]*\.json"
    r"|id_(rsa|dsa|ed25519|ecdsa)|credentials(\.[^/]+)?|secrets?\.[^/]+|token\.json"
    r"|[^/]*\.(pem|key|p12|pfx|ppk|jks|keystore|kdbx|ovpn|sqlite3?))$",
    re.IGNORECASE,
)


BEHIND = ("(fetch first)", "(non-fast-forward)")
REASONS = ("remote: error:", "fatal:", "!", "error:")  # Most helpful prefix first.
MAX_ERROR = 300


class GitError(RuntimeError):
    """A git error that is safe to show to the user."""


def explain(text: str) -> str:
    """Pick the reason out of git's output; the last line is often only a hint."""
    if any(mark in text for mark in BEHIND):
        return "GitHub has commits this computer does not. Pull first."
    lines = [line.strip().replace("\t", " ") for line in text.splitlines() if line.strip()]
    for reason in REASONS:
        for line in lines:
            if line.startswith(reason):
                return line[:MAX_ERROR]
    return lines[-1][:MAX_ERROR] if lines else "git reported an error."


def find_clones(root: Path) -> dict[str, Path]:
    """Map lowercase GitHub names to local folders."""
    clones = {}
    for config in sorted(root.glob("*/.git/config")):
        section = ""
        for line in config.read_text(errors="replace").splitlines():
            line = line.strip()
            if line.startswith("["):
                section = line
            elif section == '[remote "origin"]' and line.startswith("url"):
                if match := REMOTE.search(line):
                    clones.setdefault(match["id"].lower(), config.parent.parent)
    return clones


def is_secret(path: str) -> bool:
    return SECRET_FILE.search(path) is not None


def parse_status(output: str) -> dict:
    """Parse the output of `git status --porcelain=v2 --branch -z`."""
    status = {"branch": "", "upstream": "", "ahead": 0, "behind": 0, "files": []}
    parts = iter(output.split("\0"))
    for part in parts:
        if part.startswith("# branch.head "):
            status["branch"] = part[14:]
        elif part.startswith("# branch.upstream "):
            status["upstream"] = part[18:]
        elif part.startswith("# branch.ab "):
            ahead, behind = part[12:].split()
            status["ahead"], status["behind"] = int(ahead), -int(behind)
        elif part.startswith("? "):
            status["files"].append(_file(part[2:], "?", "?"))
        elif part.startswith("1 "):
            status["files"].append(_file(part.split(" ", 8)[8], part[2], part[3]))
        elif part.startswith("2 "):
            status["files"].append(_file(part.split(" ", 9)[9], part[2], part[3]))
            next(parts, None)  # The old name of a renamed file.
        elif part.startswith("u "):
            status["files"].append({**_file(part.split(" ", 10)[10], "U", "U"), "conflict": True})
    return status


def _file(path: str, index: str, tree: str) -> dict:
    return {
        "path": path,
        "staged": index not in ".?U",
        "changed": tree != ".",
        "new": index == "?",
        "conflict": False,
        "secret": is_secret(path),
    }


class LocalGit:
    def __init__(self, root: Path) -> None:
        self._root = root
        self._limit = asyncio.Semaphore(MAX_PARALLEL)
        self._locks: dict[Path, asyncio.Lock] = {}

    def clones(self) -> dict[str, Path]:
        return find_clones(self._root)

    def _path(self, repository: str) -> Path:
        path = self.clones().get(repository.lower())
        if path is None:
            raise GitError("This repository is not on the computer.")
        return path

    async def _git(self, path: Path, *arguments: str) -> str:
        environment = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C.UTF-8"}
        process = await asyncio.create_subprocess_exec(
            "git", "-c", "core.fsmonitor=false", "-C", str(path), *arguments, env=environment,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )  # fmt: skip
        try:
            output, errors = await asyncio.wait_for(process.communicate(), COMMAND_TIMEOUT_SECONDS)
        except TimeoutError as error:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), STOP_TIMEOUT_SECONDS)
            except TimeoutError:
                process.kill()
                await process.wait()
            raise GitError("git did not respond and was stopped.") from error
        if process.returncode != 0:
            text = (output + b"\n" + errors).decode(errors="replace")
            raise GitError(explain(CREDENTIALS.sub(r"\1", text)))
        return output.decode(errors="replace")

    async def _status(self, path: Path) -> dict:
        return parse_status(
            await self._git(
                path,
                "--no-optional-locks",
                "status",
                "--porcelain=v2",
                "--branch",
                "-z",
                "--untracked-files=all",
            )
        )

    async def status(self, repository: str) -> dict:
        path = self._path(repository)
        branches = await self._git(path, "for-each-ref", "--format=%(refname:short)", "refs/heads")
        return {
            **await self._status(path),
            "folder": path.name,
            "branches": branches.split(),
        }

    async def summary(self, path: Path) -> dict:
        """Branch and pending work of a folder; empty values if it is not a repository."""
        try:
            if not (path / ".git").exists():  # Otherwise git searches the parent folders.
                raise GitError("Not a git repository.")
            async with self._limit:
                status = await self._status(path)
        except GitError:
            return {"changes": 0, "ahead": 0, "branch": ""}
        return {
            "changes": len(status["files"]),
            "ahead": status["ahead"],
            "branch": status["branch"],
        }

    async def pending(self) -> dict[str, dict]:
        """Branch, pending changes and unpushed commits of every local repository."""
        clones = self.clones()
        states = await asyncio.gather(*(self.summary(path) for path in clones.values()))
        return dict(zip(clones, states, strict=True))

    async def run(self, repository: str, action: str, data: dict) -> str:
        actions = {
            "stage": self._stage,
            "unstage": self._unstage,
            "commit": self._commit,
            "push": self._push,
            "pull": self._pull,
            "switch": self._switch,
        }
        if action not in actions:
            raise GitError("Unknown git action.")
        path = self._path(repository)
        async with self._locks.setdefault(path, asyncio.Lock()):
            return await actions[action](path, data)

    async def _pick(self, path: Path, data: dict, key: str) -> list[dict]:
        """Accept only files that git lists right now."""
        files = [item for item in (await self._status(path))["files"] if item[key]]
        wanted = data.get("path")
        return [item for item in files if wanted is None or item["path"] == wanted]

    async def _stage(self, path: Path, data: dict) -> str:
        files = await self._pick(path, data, "changed")
        safe = [item["path"] for item in files if not item["secret"]]
        skipped = len(files) - len(safe)
        if not safe:
            raise GitError("Secret files cannot be staged." if skipped else "Nothing to stage.")
        await self._git(path, "--literal-pathspecs", "add", "--", *safe)
        return f"{len(safe)} file(s) staged" + (
            f", {skipped} secret file(s) skipped" if skipped else ""
        )

    async def _unstage(self, path: Path, data: dict) -> str:
        files = [item["path"] for item in await self._pick(path, data, "staged")]
        if not files:
            raise GitError("Nothing to unstage.")
        await self._git(path, "--literal-pathspecs", "restore", "--staged", "--", *files)
        return f"{len(files)} file(s) unstaged"

    async def _commit(self, path: Path, data: dict) -> str:
        message = data.get("message")
        if not isinstance(message, str) or not message.strip() or len(message) > MAX_MESSAGE:
            raise GitError("A commit message is required.")
        files = (await self._status(path))["files"]
        if not any(item["staged"] for item in files):
            raise GitError("Stage some files first.")
        if any(item["staged"] and item["secret"] for item in files):
            raise GitError("A secret file is staged; nothing was committed.")
        await self._git(path, "commit", "-m", message.strip())
        return "Committed"

    async def _push(self, path: Path, _: dict) -> str:
        status = await self._status(path)
        if status["branch"] == "(detached)":
            raise GitError("You are not on a branch.")
        target = () if status["upstream"] else ("--set-upstream", "origin", status["branch"])
        output = await self._git(path, "push", "--porcelain", *target)
        refs = [line for line in output.splitlines() if "\t" in line]
        if refs and all(line.startswith("=") for line in refs):
            return "Nothing to push"
        return f"{status['branch']} pushed"

    async def _pull(self, path: Path, _: dict) -> str:
        before = await self._git(path, "rev-parse", "HEAD")
        await self._git(path, "pull", "--ff-only")
        is_same = before == await self._git(path, "rev-parse", "HEAD")
        return "Already up to date" if is_same else "New commits pulled"

    async def _switch(self, path: Path, data: dict) -> str:
        name = data.get("branch")
        if not isinstance(name, str) or not BRANCH.fullmatch(name):
            raise GitError("Invalid branch name.")
        places = (f"refs/heads/{name}", f"refs/remotes/origin/{name}")
        if not await self._git(path, "for-each-ref", *places):
            await self._git(path, "fetch", "origin")  # The branch may exist only on GitHub.
        await self._git(path, "switch", name)
        return f"Switched to {name}"
