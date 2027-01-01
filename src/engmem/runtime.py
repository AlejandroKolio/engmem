"""Shared ground for CLI entry points: store location and failure reporting."""

from __future__ import annotations

import enum
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from engmem.settings import (
    StoreSettingError,
    configured as _configured,
    expand_home,
    saved_store,
    store_setting_file,
    write_setting,
)


class StoreSource(enum.StrEnum):
    FLAG = "--store"
    WORKSPACE = "workspace"
    ENV = "ENGMEM_HOME"
    SAVED = "saved choice"
    DEFAULT = "default"


@dataclass(frozen=True)
class StoreChoice:
    path: Path
    source: StoreSource
    workspace: str | None = None


def default_store() -> Path:
    return _absolute(expand_home(Path("~")) / "Developer" / "engmem")


def _absolute(path: Path) -> Path:
    # Path.absolute() gained the branch below only in Python 3.13 (bpo-89812); before that, a
    # Windows drive-relative path such as "C:notes" comes back unchanged — still relative —
    # whenever the process's cwd sits on a different drive, because the pre-3.13 join reparses
    # `[cwd] + parts` from scratch and lets the bare drive-letter part re-anchor the result.
    # Hand-ported so every supported interpreter behaves the same way. See contracts/runtime.md.
    if path.is_absolute():
        return path
    cwd = os.path.abspath(path.drive) if path.drive else os.getcwd()
    return path.__class__(cwd) / path


def save_store(store: Path) -> Path:
    """Writes `store` as the saved choice and returns the file written."""
    return write_setting(store_setting_file(), str(store))


def store_path_of(value: str | None) -> Path | None:
    """What a `--store`/`ENGMEM_HOME` value names: None when blank, `~` expanded, not yet made
    absolute — the one rule `engmem mcp` and `engmem store show` must both apply."""
    configured = _configured(value)
    return None if configured is None else expand_home(Path(configured))


def locate_store(explicit: str | None) -> StoreChoice:
    """An explicit path wins, then workspaces, then the legacy store settings."""
    path = store_path_of(explicit)
    if path is not None:
        return StoreChoice(_absolute(path), StoreSource.FLAG)
    from engmem.workspaces import select

    selected = select()
    if selected:
        env = Path(os.environ.get("ENGMEM_HOME", ""))
        if env.is_absolute() and env.name == "store" and os.path.exists(env.parent / ".engmem-walkthrough"):
            raise StoreSettingError("walkthrough environment conflicts with workspace routing — "
                                    "start a new walkthrough with isolated settings")
        name, store = selected
        return StoreChoice(store, StoreSource.WORKSPACE, name)
    path = store_path_of(os.environ.get("ENGMEM_HOME"))
    if path is not None:
        return StoreChoice(_absolute(path), StoreSource.ENV)
    saved = saved_store()
    if saved is not None:
        return StoreChoice(saved, StoreSource.SAVED)
    return StoreChoice(default_store(), StoreSource.DEFAULT)


def source_description(choice: StoreChoice) -> str:
    """Where `choice` came from, naming the setting file for the two answers it decides."""
    if choice.workspace:
        return f"workspace {choice.workspace}"
    setting = store_setting_file()
    if choice.source is StoreSource.SAVED:
        return f"saved choice ({setting})"
    if choice.source is StoreSource.DEFAULT:
        return f"default (no saved choice in {setting})"
    return str(choice.source)


def resolve_store(explicit: str | None) -> Path:
    return locate_store(explicit).path


def force_utf8_streams() -> None:
    """Locators carry `§`, which cp437 and cp866 cannot encode; the tools print them too."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


def fail(message: str) -> None:
    # Both streams: the consuming agent reads stdout and never stderr (ENGMEM-SPEC.md §5,
    # §10 principle VIII), so a failure named on stderr alone is a swallowed error.
    print(f"error: {message}", file=sys.stderr)
    print(f"error: {message}")
