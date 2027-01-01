"""Per-user workspace registry and store routing for a new engmem process."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from engmem import confined
from engmem.settings import StoreSettingError, read_setting, setting_file, write_setting
from engmem.staging import DocumentLockedError, document_lock


def _same_directory(left: Path, right: Path) -> bool:
    if left == right:
        return True
    try:
        return left.samefile(right)
    except (FileNotFoundError, NotADirectoryError):
        return False


def _within(child: Path, parent: Path) -> bool:
    depth = len(parent.parts)
    return len(child.parts) >= depth and _same_directory(Path(*child.parts[:depth]), parent)


@dataclass(frozen=True)
class Workspace:
    store: Path
    roots: tuple[Path, ...]


@dataclass
class _Registry:
    workspaces: dict[str, Workspace]
    fallback: str | None

    def get(self, name: str) -> Workspace:
        if name not in self.workspaces:
            raise StoreSettingError(f"unknown workspace {name!r} — run `engmem workspace list`")
        return self.workspaces[name]

    def validate(self) -> None:
        if self.fallback is not None:
            self.get(self.fallback)
        stores = set()
        roots = set()
        for name, workspace in self.workspaces.items():
            check_name(name)
            store = workspace.store
            if any(_within(store, p) or _within(p, store) for p in stores):
                raise StoreSettingError(f"workspace stores overlap at {store}")
            stores.add(store)
            for root in workspace.roots:
                if any(_same_directory(root, other) for other in roots):
                    raise StoreSettingError(f"project root {root} is already bound")
                roots.add(root)

    def encode(self) -> str:
        items = {
            name: {"store": str(ws.store), "roots": [str(path) for path in ws.roots]}
            for name, ws in self.workspaces.items()
        }
        return json.dumps({"version": 1, "fallback": self.fallback, "workspaces": items}, sort_keys=True)


def check_name(name: str) -> None:
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,62}", name) or re.fullmatch(
        r"con|aux|nul|prn|com[1-9]|lpt[1-9]", name
    ):
        raise StoreSettingError(f"invalid workspace name {name!r} — use a lowercase slug")


def _path(value: str) -> Path:
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise StoreSettingError(f"invalid workspace path {value!r}")
    return Path(value)


def _stored_path(value: str) -> Path:
    path = _path(value)
    if not path.is_absolute() or ".." in path.parts:
        raise StoreSettingError(f"expected an absolute workspace path, got {value!r}")
    return path


def _unique(pairs: list[tuple]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def _load(path: Path) -> _Registry:
    if confined.is_link(path):
        raise StoreSettingError(f"workspace registry {path} cannot be a link")
    text = read_setting(path, StoreSettingError, "engmem workspace list", "the workspace registry")
    if text is None:
        return _Registry({}, None)
    try:
        data = json.loads(text, object_pairs_hook=_unique)
        if not isinstance(data, dict) or set(data) != {"version", "fallback", "workspaces"}:
            raise ValueError("invalid registry fields")
        if type(data["version"]) is not int or data["version"] != 1:
            raise ValueError("unknown registry version")
        if not isinstance(data["workspaces"], dict):
            raise ValueError("invalid workspaces")
        items = {}
        for name, item in data["workspaces"].items():
            if (
                not isinstance(item, dict) or set(item) != {"store", "roots"}
                or not isinstance(item["roots"], list)
            ):
                raise ValueError(f"invalid workspace {name!r}")
            items[name] = Workspace(_stored_path(item["store"]), tuple(map(_stored_path, item["roots"])))
        registry = _Registry(items, data["fallback"])
        registry.validate()
        return registry
    except (TypeError, ValueError, OSError, RecursionError, StoreSettingError) as exc:
        raise StoreSettingError(f"invalid workspace registry {path}: {exc}") from exc


@contextmanager
def _edit() -> Iterator[_Registry]:
    path = setting_file("workspaces.json")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with document_lock(path):
            registry = _load(path)
            yield registry
            registry.validate()
            write_setting(path, registry.encode())
    except DocumentLockedError as exc:
        raise StoreSettingError(f"workspace registry is locked at {exc.lock}") from exc
    except (OSError, RuntimeError) as exc:
        raise StoreSettingError(f"cannot update workspace registry {path}: {exc}") from exc


def _root(value: str) -> Path:
    root = _path(value).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise StoreSettingError(f"project root {root} is not a directory")
    return _stored_path(str(root))


def _verify_store(ws: Workspace) -> None:
    sessions = ws.store / "sessions"
    if not sessions.is_dir() or sessions.resolve(strict=True) != sessions:
        raise StoreSettingError(f"workspace sessions directory missing or redirected: {sessions}")


def _verify_roots(registry: _Registry) -> None:
    for ws in registry.workspaces.values():
        for root in ws.roots:
            if root.resolve() != root:
                raise StoreSettingError(f"workspace root redirected: {root}")


def create(name: str, store: str | None, roots: list[str]) -> None:
    check_name(name)
    with _edit() as registry:
        if name in registry.workspaces:
            raise StoreSettingError(f"workspace {name!r} already exists")
        if store is None:
            path = Path.home() / "Developer" / "engmem-workspaces" / name
            if path.exists() or confined.is_link(path):
                raise StoreSettingError(f"{path} exists — specify --store explicitly to register it")
        else:
            path = _path(store).expanduser()
        path = _stored_path(str(path.resolve()))
        ws = Workspace(path, tuple(map(_root, roots)))
        registry.workspaces[name] = ws
        registry.validate()
        (path / "sessions").mkdir(mode=0o700, parents=True, exist_ok=True)
        _verify_store(ws)


def bind(name: str, root: str) -> None:
    with _edit() as registry:
        ws = registry.get(name)
        _verify_store(ws)
        registry.workspaces[name] = Workspace(ws.store, (*ws.roots, _root(root)))


def unbind(name: str, root: str) -> None:
    with _edit() as registry:
        ws = registry.get(name)
        path = _path(root).expanduser().absolute()
        if path not in ws.roots:
            path = path.resolve()
            path = next((p for p in ws.roots if _same_directory(p, path)), path)
        if path not in ws.roots:
            raise StoreSettingError(f"{path} is not bound to {name!r}")
        registry.workspaces[name] = Workspace(ws.store, tuple(p for p in ws.roots if p != path))


def use(name: str | None) -> None:
    with _edit() as registry:
        if name is not None:
            _verify_store(registry.get(name))
        registry.fallback = name


def remove(name: str) -> None:
    with _edit() as registry:
        registry.get(name)
        del registry.workspaces[name]
        if registry.fallback == name:
            registry.fallback = None


def list_workspaces() -> tuple[dict[str, Workspace], str | None]:
    registry = _load(setting_file("workspaces.json"))
    return registry.workspaces, registry.fallback


def sole_store() -> Path | None:
    registry = _load(setting_file("workspaces.json"))
    if not registry.workspaces:
        return None
    if len(registry.workspaces) > 1:
        raise StoreSettingError("multiple workspaces are registered")
    _verify_roots(registry)
    (ws,) = registry.workspaces.values()
    _verify_store(ws)
    return ws.store


def select(name: str | None = None) -> tuple[str, Path] | None:
    registry = _load(setting_file("workspaces.json"))
    try:
        if name is None:
            if not registry.workspaces:
                return None
            cwd = Path.cwd().resolve(strict=True)
            _verify_roots(registry)
            name = registry.fallback
            depth = 0
            for candidate, ws in registry.workspaces.items():
                for root in ws.roots:
                    if len(root.parts) > depth and _within(cwd, root):
                        name, depth = candidate, len(root.parts)
            if name is None:
                raise StoreSettingError("no workspace matches this directory — run `engmem workspace use NAME`")
        ws = registry.get(name)
        _verify_store(ws)
        return name, ws.store
    except (OSError, RuntimeError) as exc:
        raise StoreSettingError(f"cannot select workspace: {exc}") from exc
