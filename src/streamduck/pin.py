"""Optional PIN, so that someone who picks up the phone cannot change things on GitHub."""

import hashlib
import hmac
import secrets
import time
from pathlib import Path

from streamduck.store import read_json, write_private

PIN_FILE = "pin.json"
UNLOCK_SECONDS = 10 * 60
MAX_ATTEMPTS = 5
LOCK_SECONDS = 5 * 60


def _digest(pin: str, salt: str) -> str:
    return hashlib.scrypt(pin.encode(), salt=salt.encode(), n=2**14, r=8, p=1).hex()


def is_pin(value: object) -> bool:
    return isinstance(value, str) and 4 <= len(value) <= 8 and value.isascii() and value.isdigit()


class PinLock:
    """The right PIN unlocks a device for ten minutes. Five wrong ones block everyone for five."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._unlocked: dict[str, float] = {}
        self._tries = 0
        self._locked_until = 0.0

    @property
    def is_set(self) -> bool:
        return self._path.exists()

    def save(self, pin: str) -> None:
        salt = secrets.token_hex(16)
        write_private(self._path, {"salt": salt, "hash": _digest(pin, salt)})

    def remove(self) -> None:
        self._path.unlink(missing_ok=True)

    def is_open(self, device: str) -> bool:
        return not self.is_set or time.monotonic() < self._unlocked.get(device, 0.0)

    @property
    def is_waiting(self) -> bool:
        return time.monotonic() < self._locked_until

    def unlock(self, device: str, pin: str) -> bool:
        stored = read_json(self._path)
        if self.is_waiting or not isinstance(stored, dict):
            return False
        if not hmac.compare_digest(_digest(pin, stored["salt"]), stored["hash"]):
            self._tries += 1
            if self._tries >= MAX_ATTEMPTS:
                self._tries, self._locked_until = 0, time.monotonic() + LOCK_SECONDS
            return False
        self._tries = 0
        self._unlocked = {**self._unlocked, device: time.monotonic() + UNLOCK_SECONDS}
        return True
