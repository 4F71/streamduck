"""Phone pairing: a one-time code and a token per device."""

import hashlib
import hmac
import re
import secrets
import time
from pathlib import Path

from streamduck.store import read_json, read_list, write_private

CODE_TTL_SECONDS = 120
MAX_ATTEMPTS = 5
COOKIE_NAME = "streamduck"
COOKIE_MAX_AGE = 365 * 24 * 3600
IDLE_SECONDS = 60 * 24 * 3600  # A device unseen for this long must pair again.
SEEN_STEP_SECONDS = 3600  # Avoids a disk write on every request.
MAX_DEVICES = 5


def device_name(user_agent: str) -> str:
    """Return a short name that is recognisable in the device list."""
    if found := re.search(r"Android [\d.]+; ([^;)]+)", user_agent):
        return found[1].split(" Build")[0][:40]
    return "Computer browser"


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class Auth:
    """Stores only hashes of the code and the tokens."""

    def __init__(self, state_dir: Path) -> None:
        self._code_path = state_dir / "pairing.json"
        self._devices_path = state_dir / "devices.json"

    def create_code(self) -> str:
        code = f"{secrets.randbelow(10**8):08d}"
        expires = time.time() + CODE_TTL_SECONDS
        write_private(self._code_path, {"code": _digest(code), "expires": expires, "tries": 0})
        return code

    def redeem(self, code: str, name: str = "") -> str | None:
        """Return a new token if the code is right. A code works only once."""
        pending = read_json(self._code_path)
        if not isinstance(pending, dict):
            return None
        if time.time() > pending["expires"] or pending["tries"] >= MAX_ATTEMPTS:
            self._code_path.unlink(missing_ok=True)
            return None
        if not hmac.compare_digest(_digest(code), pending["code"]):
            write_private(self._code_path, {**pending, "tries": pending["tries"] + 1})
            return None
        self._code_path.unlink(missing_ok=True)
        token = secrets.token_urlsafe(32)
        now = time.time()
        device = {"hash": _digest(token), "name": name, "created": now, "seen": now}
        recent = sorted(self.devices(), key=lambda item: item["seen"])[-(MAX_DEVICES - 1) :]
        write_private(self._devices_path, [*recent, device])
        return token

    def is_valid(self, token: str | None) -> bool:
        if not token:
            return False
        digest = _digest(token)
        devices = self.devices()
        found = next((d for d in devices if hmac.compare_digest(digest, d["hash"])), None)
        if found is None:
            return False
        now = time.time()
        if now - found["seen"] > SEEN_STEP_SECONDS:
            updated = [{**d, "seen": now} if d is found else d for d in devices]
            write_private(self._devices_path, updated)
        return True

    def revoke_all(self) -> None:
        self._devices_path.unlink(missing_ok=True)

    def devices(self) -> list[dict]:
        """Return devices that have not expired. Old entries without a date do not count."""
        oldest = time.time() - IDLE_SECONDS
        items = read_list(self._devices_path)
        return [item for item in items if isinstance(item, dict) and item["seen"] > oldest]
