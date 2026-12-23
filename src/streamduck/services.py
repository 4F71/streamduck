"""Connects the real data sources to the hub."""

import asyncio
import logging
from pathlib import Path

from dbus_fast.errors import DBusError

from streamduck.activity import Journal, docker_entries, git_entries, merge
from streamduck.apps import WORKSPACE, AppSwitch
from streamduck.catalog import EXTRA_FILE, Catalog
from streamduck.docker import read_docker
from streamduck.git_local import LocalGit
from streamduck.github import GitHub, GitHubError
from streamduck.gpu import Gpu, find_nvidia
from streamduck.hub import Hub
from streamduck.layout import Layout
from streamduck.lyrics import Lyrics
from streamduck.media import Media
from streamduck.notices import (
    Alert,
    NoticeCenter,
    docker_alerts,
    github_alerts,
    system_alerts,
)
from streamduck.pin import PIN_FILE, PinLock
from streamduck.programs import with_quit, with_tray
from streamduck.projects import PROJECTS_FILE, Projects
from streamduck.rhythm import Rhythm
from streamduck.system import System, top_programs
from streamduck.translation import DEEPL_FILE, Translator
from streamduck.wordbook import Wordbook

log = logging.getLogger(__name__)

SYSTEM_SECONDS = 2
SLOW_SECONDS = 10
APPS_SECONDS = 5
GITHUB_SECONDS = 120
MEDIA_SECONDS = 15  # Changes arrive as D-Bus signals; this is only a fallback.


class Services:
    def __init__(self, state_dir: Path) -> None:
        self.journal = Journal(state_dir / "activity.json")
        self.notices = NoticeCenter(state_dir / "notices.json")
        self._last_system: dict | None = None
        self.github = GitHub()
        self.lyrics = Lyrics(state_dir / "lyrics")
        self.translator = Translator(state_dir / DEEPL_FILE)
        self.words = Wordbook(state_dir / "words.json")
        self.catalog = Catalog(state_dir / EXTRA_FILE)
        self.layout = Layout(state_dir / "layout.json", self.catalog)
        self.git = LocalGit(WORKSPACE)
        self.projects = Projects(state_dir / PROJECTS_FILE, WORKSPACE)
        self.pin = PinLock(state_dir / PIN_FILE)
        self._checks: list[Alert] = []
        self.media = Media()
        self._rhythm = Rhythm()
        self._system = System()
        self._gpu = Gpu(find_nvidia())
        self.hub = Hub(
            {
                "system": (self._read_system, SYSTEM_SECONDS),
                "extras": (self._read_extras, SLOW_SECONDS),
                "media": (self._read_media, MEDIA_SECONDS),
                "apps": (self._read_apps, APPS_SECONDS),
                "github": (self._read_github, GITHUB_SECONDS),
                "notices": (self._read_notices, SLOW_SECONDS),
            },
            workers=(lambda: self._rhythm.run(lambda beat: self.hub.send("beat", beat)),),
        )
        self.apps = AppSwitch(lambda: self.hub.refresh("apps"), self.journal.add)

    async def start(self) -> None:
        try:
            await self.media.connect(lambda: self.hub.refresh("media"))
        except (OSError, DBusError) as error:
            log.warning("Could not connect to D-Bus, media is off: %s", error)

    async def stop(self) -> None:
        await self.media.close()

    async def _read_system(self) -> dict:
        self._last_system = await asyncio.to_thread(self._system.read)
        return {**self._last_system, "gpu": await self._gpu.read()}

    async def _read_media(self) -> dict:
        media = await self.media.read()
        self._rhythm.follow(media)
        return media

    async def _read_apps(self) -> dict:
        return {"running": await self.apps.running()}

    async def _read_github(self) -> dict:
        try:
            overview = await self.github.overview()
        except GitHubError as error:
            return {"state": "failed", "message": str(error)}
        self._checks = github_alerts(overview["checks"])
        self.hub.refresh("notices")
        pending = await self.git.pending()
        repositories = [
            {**item, "local": item["id"].lower() in pending, **pending.get(item["id"].lower(), {})}
            for item in overview["repositories"]
        ]
        return {"state": "ready", "repositories": repositories, "stats": overview["stats"]}

    async def _read_notices(self) -> dict:
        alerts = [*self._checks, *docker_alerts(await docker_entries())]
        if self._last_system:
            alerts += system_alerts(self._last_system, self.notices.active)
        if await read_docker() is None:
            alerts.append(Alert("docker", "Docker is not responding", "", "warning", "system"))
        self.notices.update(alerts)
        return self.notices.state()

    async def activity(self) -> list[dict]:
        docker, git = await asyncio.gather(
            docker_entries(), asyncio.to_thread(git_entries, WORKSPACE)
        )
        return merge(self.journal.entries(), docker, git)

    async def _read_extras(self) -> dict:
        top = with_quit(await asyncio.to_thread(lambda: with_tray(top_programs())))
        return {"docker": await read_docker(), "top": top}
