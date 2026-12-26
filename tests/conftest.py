from pathlib import Path

import pytest

from streamduck.activity import Journal
from streamduck.apps import AppSwitch
from streamduck.auth import COOKIE_NAME, Auth
from streamduck.catalog import Catalog
from streamduck.config import Config
from streamduck.github import GitHub
from streamduck.hub import Hub
from streamduck.layout import Layout
from streamduck.media import MediaError
from streamduck.notices import NoticeCenter
from streamduck.pin import PinLock
from streamduck.projects import Projects
from streamduck.server import create_app
from streamduck.wordbook import Wordbook


class FakeMedia:
    def __init__(self):
        self.calls = []
        self.fails = False
        self.picture = None

    async def command(self, name):
        if self.fails:
            raise MediaError("closed")
        self.calls.append(name)

    async def set_volume(self, volume):
        self.calls.append(volume)

    async def art(self):
        return self.picture

    async def read(self):
        return {"state": "ready", "title": "Song", "artist": "A", "album": "B", "length": 100}


class FakeLyrics:
    async def read(self, song):
        return {"instrumental": False, "lines": [], "plain": [song["title"]]}

    def path(self, song):
        return Path("song.json")


class FakeTranslator:
    def __init__(self):
        self.defined = []

    def cache(self, path, kind="lines"):
        return path.with_suffix(f".{kind}.json")

    async def translate(self, lines, cache):
        return {line: "Lied" for line in lines}

    async def define(self, word, line, context, cache):
        self.defined.append(word)
        return "Lied", "Liedzeile"

    async def align(self, translations, cache):
        return {line: [0] for line in translations}

    async def language(self, lines, cache):
        return "EN"


class FakeGit:
    error = None

    async def run(self, repository, action, data):
        if self.error:
            raise self.error
        return f"{action} done"

    async def summary(self, path):
        return {"branch": "main", "changes": 0, "ahead": 0}


class FakeServices:
    def __init__(self, state_dir):
        self.journal = Journal(state_dir / "activity.json")
        self.notices = NoticeCenter(state_dir / "notices.json")
        self.git = FakeGit()
        self.catalog = Catalog(state_dir / "programs.json")
        self.layout = Layout(state_dir / "layout.json", self.catalog)
        root = state_dir / "projects"
        for name in ("apple", "pear"):
            (root / name).mkdir(parents=True, exist_ok=True)
        self.projects = Projects(state_dir / "projects.json", root)
        self.words = Wordbook(state_dir / "words.json")
        self.pin = PinLock(state_dir / "pin.json")
        self.lyrics = FakeLyrics()
        self.translator = FakeTranslator()
        self.github = GitHub()
        self.github._known = frozenset({"owner/repo"})
        self.apps = AppSwitch()
        self.media = FakeMedia()
        self.reads = 0
        self.hub = Hub(
            {
                "system": (self._read, 0.05),
                "notices": (self._read_notices, 60),
                "extras": (self._read_notices, 60),
                "apps": (self._read_notices, 60),
                "github": (self._read_notices, 60),
            }
        )

    async def _read_notices(self):
        return self.notices.state()

    async def _read(self):
        self.reads += 1
        return {"count": self.reads}

    async def activity(self):
        return self.journal.entries()

    async def start(self):
        pass

    async def stop(self):
        pass


@pytest.fixture
def config(tmp_path):
    return Config(heartbeat_seconds=0.05, state_dir=tmp_path)


@pytest.fixture
def auth(config):
    return Auth(config.state_dir)


@pytest.fixture
def services(config):
    return FakeServices(config.state_dir)


@pytest.fixture
async def client(aiohttp_client, config, auth, services):
    return await aiohttp_client(create_app(config, auth, services))


@pytest.fixture
def local(config):
    host = f"localhost:{config.port}"
    return {"Host": host, "Origin": f"http://{host}"}


@pytest.fixture
def paired(local, auth):
    return {**local, "Cookie": f"{COOKIE_NAME}={auth.redeem(auth.create_code())}"}
