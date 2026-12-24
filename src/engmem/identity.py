from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

from engmem import __version__, confined

NONCE_PATTERN = "^[A-Za-z0-9_][A-Za-z0-9_-]{0,63}$"


def store_key(resolved: Path) -> str:
    return hashlib.sha256(os.fsencode(os.path.normcase(resolved))).hexdigest()


def build_id(root: Path = Path(__file__).parent) -> str | None:
    result = hashlib.sha256()
    try:
        for folder, suffix in ((".", ".py"), ("templates", ".md"), ("templates/handoff", ".md")):
            directory = root / folder
            depth = len(directory.relative_to(root).parts) + 1
            for name in sorted(confined.list_names(directory, depth)):
                if not name.endswith(suffix):
                    continue
                data = confined.read_bytes(directory / name, depth + 1)
                result.update(os.fsencode(f"{folder}/{name}\0"))
                result.update(hashlib.sha256(data.replace(b"\r\n", b"\n")).digest())
    except OSError:
        return None
    return result.hexdigest()[:16]


def runtime_info(store: Path, build: str | None, nonce: str) -> dict[str, str | None]:
    try:
        key = store_key(store.resolve())
    except (OSError, RuntimeError):
        key = None
    return {"version": __version__, "build": build, "store_key": key, "nonce": nonce}


def valid_nonce(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(NONCE_PATTERN, value) is not None


def valid_reply(reply: object) -> bool:
    if not isinstance(reply, dict) or reply.keys() != {"nonce", "version", "build", "store_key"}:
        return False
    if not valid_nonce(reply["nonce"]):
        return False
    if not isinstance(reply["version"], str) or not reply["version"].strip():
        return False
    for field, pattern in (("build", "[0-9a-f]{16}"), ("store_key", "[0-9a-f]{64}")):
        value = reply[field]
        if value is not None and (not isinstance(value, str) or not re.fullmatch(pattern, value)):
            return False
    return True
