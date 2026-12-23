"""Service settings."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PORT = 8420
MIN_PORT = 1024
MAX_PORT = 65535
# Fixed, so the service cannot be exposed to the network. The phone uses `adb reverse`.
HOST = "127.0.0.1"
DEFAULT_STATE_DIR = Path.home() / ".local/state/streamduck"


def system_language() -> str:
    """Two-letter language of the desktop, such as `en`; English when it is not set."""
    code = os.environ.get("LANG", "")[:3].rstrip("_").lower()
    return code if len(code) == 2 and code.isalpha() else "en"


class ConfigError(ValueError):
    """Invalid setting."""


@dataclass(frozen=True, slots=True)
class Config:
    port: int = DEFAULT_PORT
    heartbeat_seconds: float = 5.0
    state_dir: Path = DEFAULT_STATE_DIR

    @property
    def allowed_hosts(self) -> frozenset[str]:
        return frozenset({f"localhost:{self.port}", f"127.0.0.1:{self.port}"})


def load_config(env: Mapping[str, str]) -> Config:
    raw = env.get("STREAMDUCK_PORT", str(DEFAULT_PORT))
    try:
        port = int(raw)
    except ValueError as error:
        raise ConfigError(f"STREAMDUCK_PORT must be a number: {raw!r}") from error
    if not MIN_PORT <= port <= MAX_PORT:
        raise ConfigError(f"STREAMDUCK_PORT must be between {MIN_PORT} and {MAX_PORT}: {port}")
    folder = env.get("STREAMDUCK_STATE_DIR")
    return Config(port=port, state_dir=Path(folder) if folder else DEFAULT_STATE_DIR)
