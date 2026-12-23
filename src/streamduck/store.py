"""Small JSON files that only the user can read."""

import json
import os
from pathlib import Path


def write_private(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix(".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as file:
        json.dump(data, file, ensure_ascii=False)
    temporary.replace(path)


def read_json(path: Path) -> object | None:
    try:
        return json.loads(path.read_text())
    except OSError, ValueError:
        return None


def read_list(path: Path) -> list:
    data = read_json(path)
    return data if isinstance(data, list) else []
