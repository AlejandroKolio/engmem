"""Installs the frozen product into a private directory of its own, from the pinned wheel and the
locked runtime packages of this environment. No network, no installer, nothing of the checkout."""

import base64
import csv
import hashlib
import io
import os
import shutil
import stat
import sys
import sysconfig
import zipfile
from importlib import metadata
from pathlib import Path, PurePosixPath

from agentsim import t1

WHEEL_SHA256 = "31509b14d4bdab53eb58efecca9c16ea30503554fca16d0b5f513aa5173c656b"
INFO = "engmem-0.6.0.dist-info"
DEPENDENCIES = {
    "yaml": ("pyyaml", "6.0.3"),
    "markdown_it": ("markdown-it-py", "4.2.0"),
    "mdurl": ("mdurl", "0.1.2"),
}
_LEFT_BY_AN_INSTALLER = (".pth", ".pyc", "direct_url.json")


def _allowed(name: str, roots: tuple[str, ...]) -> bool:
    """A plain relative file name below one of `roots`, and nothing that runs or redirects imports."""
    parts = name.split("/")
    return (
        len(parts) > 1 and parts[0] in roots and not {"", ".", ".."} & {*parts}
        and "\\" not in name and ":" not in name and not name.endswith(_LEFT_BY_AN_INSTALLER)
    )


def _product(wheel: Path) -> dict[str, bytes]:
    data = wheel.read_bytes()
    if hashlib.sha256(data).hexdigest() != WHEEL_SHA256:
        raise ValueError("the wheel's SHA-256 differs from the pinned product")
    files, seen = {}, set()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for entry in archive.infolist():
            name, folded = entry.filename, entry.filename.casefold()
            if not _allowed(name, ("engmem", INFO)) or stat.S_ISLNK(entry.external_attr >> 16) or folded in seen:
                raise ValueError(f"unexpected wheel member: {name!r}")
            seen.add(folded)
            files[name] = archive.read(entry)
    if not {"engmem/__init__.py", f"{INFO}/METADATA"} <= files.keys():
        raise ValueError("incomplete wheel")
    return files


def _site() -> Path:
    if sys.prefix == sys.base_prefix:
        raise ValueError("run in the project's virtual environment")
    return Path(sysconfig.get_path("purelib"))


def _linked(site: Path, name: str) -> bool:
    path = PurePosixPath(name)
    return any((site / part).is_symlink() for part in (path, *path.parents[:-1]))


def _dependency(site: Path, package: str, name: str, version: str) -> dict[str, bytes]:
    """The package's files as its RECORD lists them, each checked against its digest there. Whatever
    else lies in the folder is left behind."""
    found = list(metadata.distributions(name=name, path=[str(site)]))
    if [each.version for each in found] != [version]:
        raise ValueError(f"{name} {version} must be installed exactly once")
    files = {}
    for path, digest, _ in csv.reader((found[0].read_text("RECORD") or "").splitlines()):
        if path.split("/")[0] != package or path.endswith(".pyc"):
            continue
        if not _allowed(path, (package,)) or _linked(site, path) or not (site / path).is_file():
            raise ValueError(f"unexpected file in {name}: {path!r}")
        data = (site / path).read_bytes()
        expected = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        if digest != f"sha256={expected}":
            raise ValueError(f"a file of {name} differs from its RECORD: {path!r}")
        files[path] = data
    if f"{package}/__init__.py" not in files:
        raise ValueError(f"{name} has no installed files on record")
    return files


def _write(target: Path, files: dict[str, bytes]) -> None:
    for name, data in files.items():
        path = target / name
        for parent in reversed(path.relative_to(target).parents[:-1]):
            (target / parent).mkdir(mode=0o700, exist_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(path, flags, 0o600), "wb") as out:
            out.write(data)


def prepare(wheel: Path, target: Path) -> dict:
    """Creates `target`, which must not exist, with `engmem`, its dist-info and the packages it imports.
    Everything is read and checked before the directory is made, and a failed write removes it. The
    owner can still write there: closing it is the caller's. `files` maps each file to its SHA-256."""
    files = _product(wheel)
    site = _site()
    for package, (name, version) in DEPENDENCIES.items():
        files |= _dependency(site, package, name, version)
    target.mkdir(mode=0o700)
    try:
        _write(target, files)
    except BaseException:
        shutil.rmtree(target)
        raise
    return dict(
        wheel_sha256=WHEEL_SHA256, product=t1.PRODUCT_REVISION, dependencies=dict(DEPENDENCIES.values()),
        python=sys.implementation.cache_tag,
        files={name: hashlib.sha256(data).hexdigest() for name, data in sorted(files.items())},
    )
