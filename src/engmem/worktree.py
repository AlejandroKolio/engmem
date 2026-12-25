"""Read-only, raw worktree comparison for a local handoff."""

from __future__ import annotations

import hashlib
import os
import selectors
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from engmem import confined
from engmem.executables import on_path
from engmem.output import _escape_controls
from engmem.provenance import GIT_LOOKUP_SECONDS, _git_env

MAX_LISTING = 8 * 1024 * 1024
MAX_FILE = 16 * 1024 * 1024
MAX_TOTAL = 256 * 1024 * 1024
MAX_CHANGES = 100


@dataclass(frozen=True)
class Snapshot:
    branch: str
    head: str
    digest: str
    changes: list[str]
    incomplete: str = ""
    fingerprints: dict[str, str] = field(default_factory=dict)


def _pipe_output(command: list[str], directory: Path) -> tuple[int, bytes, bool]:
    with selectors.DefaultSelector() as streams, subprocess.Popen(
        command, cwd=directory, env=_git_env(), stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    ) as process:
        try:
            deadline = time.monotonic() + GIT_LOOKUP_SECONDS
            streams.register(process.stdout, selectors.EVENT_READ)
            streams.register(process.stderr, selectors.EVENT_READ)
            output = bytearray()
            warned = False
            while streams.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not (ready := streams.select(remaining)):
                    raise subprocess.TimeoutExpired(command, GIT_LOOKUP_SECONDS)
                for key, _ in ready:
                    chunk = os.read(key.fd, 65536)
                    if not chunk:
                        streams.unregister(key.fileobj)
                    elif key.fileobj is process.stderr:
                        warned = True
                    elif len(output) + len(chunk) > MAX_LISTING:
                        raise OverflowError
                    else:
                        output.extend(chunk)
            code = process.wait(timeout=max(0, deadline - time.monotonic()))
            return code, bytes(output), warned
        finally:
            if process.poll() is None:
                process.kill()


def _file_output(command: list[str], directory: Path) -> tuple[int, bytes, bool]:
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        result = subprocess.run(
            command, cwd=directory, env=_git_env(), timeout=GIT_LOOKUP_SECONDS,
            stdout=output, stderr=errors, stdin=subprocess.DEVNULL,
        )
        output.seek(0)
        data = output.read(MAX_LISTING + 1)
        if len(data) > MAX_LISTING:
            raise OverflowError
        return result.returncode, data, bool(errors.tell())


def _listing_git() -> str | None:
    """Keep macOS launcher cache diagnostics separate from Git's listing warnings."""
    git = on_path("git")
    if sys.platform != "darwin" or git != "/usr/bin/git":
        return git
    try:
        lookup = subprocess.run(
            ["/usr/bin/xcrun", "--find", "git"], cwd="/", env=_git_env(),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=GIT_LOOKUP_SECONDS,
        )
        path = os.fsdecode(lookup.stdout.removesuffix(b"\n"))
        if lookup.returncode or not os.path.isabs(path) or os.path.basename(path) != "git":
            return git
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return git


def _git(directory: Path, *args: str, optional: bool = False, executable: str | None = None) -> bytes:
    git = executable or on_path("git")
    if not git:
        raise ValueError("git is not on PATH")
    command = [git, "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false", *args]
    capture = _pipe_output if os.name == "posix" else _file_output
    try:
        code, data, warned = capture(command, directory)
    except OverflowError:
        raise ValueError(f"git {args[0]} exceeded the listing limit") from None
    except subprocess.TimeoutExpired:
        raise ValueError(f"git {args[0]} timed out") from None
    if optional and code == 1:
        return b""
    if code:
        raise ValueError(f"git {args[0]} failed in this worktree")
    if warned and args[0] in {"ls-files", "ls-tree"}:
        raise ValueError(f"git {args[0]} reported a warning, listing may be incomplete")
    return data


def worktree_root() -> Path:
    raw = _git(Path.cwd(), "rev-parse", "--show-toplevel").removesuffix(b"\n")
    root = Path(os.fsdecode(raw))
    if not root.is_absolute():
        raise ValueError("run in a Git worktree")
    return root.resolve(strict=True)


def worktree_scope(root: Path) -> str:
    raw = _git(root, "rev-parse", "--absolute-git-dir").removesuffix(b"\n")
    git_dir = Path(os.fsdecode(raw))
    if not git_dir.is_absolute():
        raise ValueError("cannot identify the Git directory")
    physical = git_dir.resolve(strict=True)
    identity = physical.stat()
    location = os.fsencode(os.path.normcase(root)) + b"\0" + os.fsencode(os.path.normcase(physical))
    key = location + f"\0{identity.st_dev}:{identity.st_ino}".encode()
    return hashlib.sha256(key).hexdigest()[:24]


def _identity(root: Path) -> tuple[str, str]:
    branch = _git(root, "symbolic-ref", "-q", "HEAD", optional=True).strip().decode()
    head = _git(root, "rev-parse", "--verify", "--quiet", "HEAD", optional=True).strip().decode()
    if not head:
        if not branch.startswith("refs/heads/") or _git(root, "for-each-ref", branch):
            raise ValueError("cannot verify HEAD")
    return branch.removeprefix("refs/heads/") or "(detached)", head or "(unborn)"


def _records(data: bytes):
    for line in data.split(b"\0"):
        if line:
            fields, path = line.split(b"\t", 1)
            yield path, fields.split()


def _blob(data: bytes, oid: bytes) -> bytes:
    digest = hashlib.new("sha1" if len(oid) == 40 else "sha256", usedforsecurity=False)
    digest.update(f"blob {len(data)}\0".encode())
    digest.update(data)
    return digest.hexdigest().encode()


def _scan(root: Path, branch: str, head: str) -> Snapshot:
    git = _listing_git()
    tree = _git(root, "ls-tree", "-r", "-z", head, executable=git) if head != "(unborn)" else b""
    committed = {path: (mode, oid) for path, (mode, _, oid) in _records(tree)}
    index = _git(root, "ls-files", "-z", "--stage", executable=git)
    others = _git(root, "ls-files", "-z", "--others", "--exclude-standard", executable=git)
    tracked = {}
    changed = []
    fingerprints = {}
    digest = hashlib.sha256(index)
    remaining = MAX_TOTAL
    incomplete = ""

    def mark(state: str, name: bytes, version: bytes = b"") -> None:
        if len(changed) < MAX_CHANGES:
            shown = _escape_controls(name.decode("utf-8", "backslashreplace"))
            label = f"{state} {shown[:240]}" + ("…" if len(shown) > 240 else "")
            changed.append(label)
            if version and len(shown) <= 240:
                fingerprints[label] = hashlib.sha256(name + b"\0" + version).hexdigest()
        elif len(changed) == MAX_CHANGES:
            changed.append("further changes omitted")

    for name, (mode, oid, stage) in _records(index):
        if stage != b"0":
            incomplete = "unmerged index"
        if committed.get(name) != (mode, oid):
            mark("staged", name, mode + oid)
        tracked[name] = (mode, oid)
    for name in sorted(committed.keys() - tracked.keys()):
        mark("staged deletion", name)
    untracked = [name for name in others.split(b"\0") if name]
    for name in [*tracked, *untracked]:
        mode, oid = tracked.get(name, (None, None))
        relative = Path(os.fsdecode(name))
        if relative.anchor or ".." in relative.parts or not relative.parts:
            raise ValueError("invalid worktree path")
        digest.update(name + b"\0")
        path = root / relative
        if mode == b"160000" or name.endswith(b"/"):
            incomplete = "submodule or nested repository"
            mark("unchecked", name)
            continue
        if remaining <= 0:
            incomplete = "total read limit"
            break
        limit = min(MAX_FILE, remaining)
        try:
            data = confined.read_bytes(path, len(relative.parts), limit=limit + 1)
            executable = bool(path.lstat().st_mode & 0o100)
        except FileNotFoundError:
            digest.update(b"D")
            mark("deleted", name)
            if not oid:
                incomplete = "untracked path disappeared"
            continue
        except OSError:
            incomplete = "link, special or unreadable file"
            mark("unchecked", name)
            continue
        remaining -= len(data)
        if len(data) > limit:
            incomplete = "file or total read limit"
            mark("unchecked", name)
            continue
        version = (b"X" if executable else b"F") + hashlib.sha256(data).digest()
        digest.update(version)
        if not oid:
            mark("untracked", name, version)
        elif _blob(data, oid) != oid or (
            os.name != "nt" and executable != (mode == b"100755")
        ):
            mark("unstaged (raw)", name, version)
    if _identity(root) != (branch, head):
        incomplete = "HEAD moved during scan"
    return Snapshot(branch, head, digest.hexdigest(), changed, incomplete, fingerprints)


def snapshot(root: Path) -> Snapshot:
    branch = head = "(unknown)"
    try:
        branch, head = _identity(root)
        return _scan(root, branch, head)
    except (ValueError, OSError) as exc:
        return Snapshot(branch, head, "", [], str(exc))
