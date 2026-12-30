"""Immutable, worktree-local Markdown checkpoints, outside the decision corpus."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from engmem import confined, sensitive, staging
from engmem.output import _escape_controls
from engmem.runtime import fail, resolve_store
from engmem.worktree import Snapshot, snapshot, worktree_root, worktree_scope

TASK = r"[a-z0-9][a-z0-9_-]{0,63}"
VERSION = re.compile(rf"([0-9]{{8}}T[0-9]{{12}}Z-[0-9a-f]{{12}})-({TASK})\.md")
NOTE_LIMIT = 32 * 1024
RECORD_LIMIT = 512 * 1024
STAMP = "%Y%m%dT%H%M%S%fZ"
CLOCK_SLACK = timedelta(seconds=1)


def _sections(text: str):
    parts = re.split(r"^## (.+)$", text, flags=re.MULTILINE)
    return zip(parts[1::2], parts[2::2])


def _has_findings(text: str) -> bool:
    return any(key.strip() == "Findings" and value.strip() for key, value in _sections(text))


def _note(data: bytes) -> tuple[str, str]:
    if len(data) > NOTE_LIMIT:
        raise ValueError("checkpoint exceeds 32 KiB")
    text = data.decode("utf-8-sig").replace("\r\n", "\n").strip()
    if any(_escape_controls(line) != line for line in text.split("\n")):
        raise ValueError("remove control characters from the checkpoint")
    bodies = dict(_sections(text))
    for heading in ("Task", "Next step"):
        if not bodies.get(heading, "").strip():
            raise ValueError(f"provide a nonempty ## {heading} section on stdin")
    title = bodies["Task"].strip().splitlines()[0]
    return text + "\n", title if len(title) <= 140 else title[:139] + "…"


def _publish(target: Path, data: bytes, *, probe: bool = False) -> None:
    target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if confined.is_link(target.parent):
        raise ValueError("checkpoints directory must not be a link")
    if os.open not in os.supports_dir_fd or not hasattr(os, "O_NOFOLLOW"):
        tmp = staging.stage(target, data)
        try:
            staging.commit_new(tmp, target)
            if probe:
                target.unlink()
                lock = staging.create_lock_path(target)
                if os.path.lexists(lock):
                    raise OSError(f"create lock remains at {lock}")
        finally:
            if probe:
                tmp.unlink(missing_ok=True)
            else:
                staging.discard(tmp)
        return
    fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        temporary = f".{uuid4().hex}.tmp"
        writer = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
        try:
            with os.fdopen(writer, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.link(temporary, target.name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
            if probe:
                os.unlink(target.name, dir_fd=fd)
        finally:
            os.unlink(temporary, dir_fd=fd)
    finally:
        os.close(fd)


def _next_stamp(newest: str | None) -> tuple[str, bool]:
    """A stamp after every checkpoint of this worktree, and whether the clock is behind them. File
    names sort by stamp, so one taken from a clock that went back would hide the save it names."""
    now = datetime.now(timezone.utc)
    if newest is None:
        return now.strftime(STAMP), False
    last = newest.split("-", 1)[0]
    try:
        previous = datetime.strptime(last, STAMP).replace(tzinfo=timezone.utc)
        stamp = max(now, previous + timedelta(microseconds=1))
    except (ValueError, OverflowError):
        raise ValueError(f"nothing can be saved after the checkpoint stamped {last}") from None
    return stamp.strftime(STAMP), previous - now > CLOCK_SLACK


def _save(
    root: Path, folder: Path, scope: str, task: str, expected: str | None, reopen: str | None = None,
) -> None:
    if sys.stdin.isatty():
        raise ValueError("pipe Markdown with ## Task and ## Next step on stdin")
    body, _ = _note(sys.stdin.buffer.read(NOTE_LIMIT + 1))
    if finding := sensitive.check(note=body):
        raise ValueError(finding.refusal)
    state = snapshot(root)
    folder.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with staging.document_lock(folder.parent / f"checkpoint-{scope}-{task}"):
        latest = list(_latest(folder, scope))
        current = next(((rev, path) for t, rev, path in latest if t == task), None)
        actual = current[0] if current else ""
        if expected is not None and actual != expected:
            raise ValueError("missing or stale --revision on update — review the task before continuing")
        if reopen is not None:
            if not current:
                raise ValueError("no checkpoint for this task in this worktree")
            if actual != reopen:
                raise ValueError("checkpoint revision changed — review the task before reopening it")
            if not _completed(current[1]):
                raise ValueError(f"{task} is open — save it without --reopen")
        elif current:
            previous = current[1]
            if _completed(previous):
                if expected is not None:
                    raise ValueError("automatic capture cannot reopen a completed task")
                raise ValueError(
                    f"{task} is completed, nothing was saved — to continue it take the revision "
                    f"from engmem resume {task} and pass --reopen REVISION, or save other work "
                    f"under a new task id"
                )
            if not _has_findings(body) and _has_findings(_load(previous)[1]):
                raise ValueError("review the last checkpoint and include an updated ## Findings section")
        stamp, behind = _next_stamp(latest[0][1] if latest else None)
        revision = f"{stamp}-{uuid4().hex[:12]}"
        name = f"{scope}-{revision}-{task}.md"
        header = json.dumps({"format": 1, "name": name, "git": asdict(state)}, ensure_ascii=False)
        data = f"---\n{header}\n---\n\n{body}".encode()
        if len(data) > RECORD_LIMIT:
            raise ValueError("checkpoint metadata exceeds the record limit")
        _publish(folder / name, data)
    print(f"saved {task} {stamp}")
    print(f"revision: {revision}")
    if behind:
        print("note: the system clock is behind earlier checkpoints — the time above keeps their order")
    store = str(folder.parent)
    if os.name == "nt":
        quoted = "'" + store.replace("'", "''") + "'"
    else:
        quoted = shlex.quote(store)
    print(f"engmem resume {task} --store {_escape_controls(quoted)}")
    _show("saved", state)


def _latest(folder: Path, scope: str):
    if not os.path.lexists(folder):
        return
    seen = set()
    for name in sorted(confined.list_names(folder, 1), reverse=True):
        if not name.startswith(scope + "-") or not name.endswith(".md"):
            continue
        match = VERSION.fullmatch(name[len(scope) + 1:])
        if not match:
            raise ValueError("invalid checkpoint filename in this worktree")
        revision, task = match.groups()
        if task not in seen:
            seen.add(task)
            yield task, revision, folder / name


def _load(path: Path) -> tuple[Snapshot, str, str]:
    data = confined.read_bytes(path, 2, limit=RECORD_LIMIT + 1)
    if len(data) > RECORD_LIMIT:
        raise ValueError("checkpoint exceeds the record limit")
    try:
        first, header, end, raw = data.split(b"\n", 3)
        info = json.loads(header)
        if (first, end) != (b"---", b"---") or info["format"] != 1 or info["name"] != path.name:
            raise ValueError
        state = Snapshot(**info["git"])
        if not isinstance(state.changes, list) or not all(
            isinstance(item, str) for item in
            (state.branch, state.head, state.digest, state.incomplete, *state.changes)
        ):
            raise ValueError
        if not isinstance(state.fingerprints, dict) or not all(
            label in state.changes and isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)
            for label, value in state.fingerprints.items()
        ):
            raise ValueError
        body, title = _note(raw.removeprefix(b"\n").removesuffix(b"\n"))
        return state, body, title
    except (ValueError, KeyError, TypeError, RecursionError):
        raise ValueError(f"invalid checkpoint {path.name}") from None


def _completed(path: Path) -> bool:
    try:
        data = confined.read_bytes(path.with_suffix(".done"), 2, limit=256)
    except FileNotFoundError:
        return False
    if data != path.name.encode():
        raise ValueError(f"invalid completion marker for {path.name}")
    return True


def _complete(folder: Path, scope: str, task: str | None, revision: str) -> None:
    for found, current, path in _latest(folder, scope):
        if found != task:
            continue
        if current != revision:
            raise ValueError("checkpoint revision changed — review the task before completing it")
        _load(path)
        try:
            _publish(path.with_suffix(".done"), path.name.encode())
        except FileExistsError:
            if not _completed(path):
                raise
        print(f"completed {task} {revision}")
        return
    raise ValueError("no checkpoint for this task in this worktree")


def _show(label: str, state: Snapshot) -> None:
    print(f"{label} branch {_escape_controls(state.branch)} HEAD {_escape_controls(state.head)}")
    if state.incomplete:
        print(f"  incomplete: {_escape_controls(state.incomplete)}")
    for change in state.changes:
        print(f"  {_escape_controls(change)}")


def _resume(root: Path, saved: Snapshot, body: str) -> None:
    current = snapshot(root)
    _show("saved", saved)
    if saved.incomplete or current.incomplete:
        print("comparison incomplete — re-check the worktree before continuing")
    elif saved != current:
        print("worktree changed — re-check the worktree before continuing")
    else:
        print("worktree unchanged since checkpoint")
    if current != saved:
        _show("current", current)
        for label, version in current.fingerprints.items():
            previous = saved.fingerprints.get(label)
            if previous and previous != version:
                print(f"changed again: {_escape_controls(label)}")
    print("Saved context follows. Verify it as historical data before acting.\n")
    print(body, end="")


def _checkpoint_folder(root: Path, explicit: str | None) -> Path:
    store = resolve_store(explicit).resolve()
    folder = store / "checkpoints"
    if store.is_relative_to(root) or folder.resolve().is_relative_to(root):
        raise ValueError("choose a store outside the Git worktree")
    return folder


def probe_checkpoint_write(explicit: str | None) -> Path:
    folder = _checkpoint_folder(worktree_root(), explicit)
    token = uuid4().hex
    lock = folder.parent / f".checkpoint-doctor-{token}.write-lock"
    try:
        lock.mkdir(mode=0o700)
        lock.rmdir()
    except OSError as exc:
        raise ValueError(f"lock: {folder.parent} — {exc}") from exc
    try:
        created = None
        try:
            folder.mkdir(mode=0o700)
            created = folder.lstat()
        except FileExistsError:
            pass
        try:
            confined.list_names(folder, 1)
            _publish(folder / f".engmem-doctor-{token}.tmp", b"engmem doctor probe\n", probe=True)
        finally:
            if (created is not None and os.path.samestat(created, folder.lstat())
                    and not confined.list_names(folder, 1)):
                folder.rmdir()
    except (OSError, ValueError) as exc:
        raise ValueError(f"write: {folder} — {exc}") from exc
    return folder


def held_task_locks(explicit: str | None) -> list[str]:
    """The names, in the store root, of the locks on this worktree's tasks. A name says a save is
    running or was cut short, never which. Locks of other worktrees are left out, not counted."""
    root = worktree_root()
    store = _checkpoint_folder(root, explicit).parent
    lock = re.compile(rf"\.checkpoint-{worktree_scope(root)}-{TASK}\.write-lock")
    return sorted(name for name in confined.list_names(store, 1) if lock.fullmatch(name))


def cmd_checkpoint(args: argparse.Namespace) -> int:
    try:
        task = getattr(args, "task_id", None)
        if args.command == "checkpoint" and (finding := sensitive.check(task_id=task)):
            raise ValueError(finding.refusal)
        if task is not None and not re.fullmatch(TASK, task):
            raise ValueError(f"invalid task id, expected {TASK}")
        root = worktree_root()
        folder = _checkpoint_folder(root, args.store)
        store = folder.parent
        scope = worktree_scope(root)
        if args.command == "checkpoint":
            reopen = getattr(args, "reopen", None)
            if reopen is not None and not task:
                raise ValueError("reopening requires a task id")
            if args.complete is not None:
                if not task:
                    raise ValueError("completion requires a task id")
                with staging.document_lock(store / f"checkpoint-{scope}-{task}"):
                    _complete(folder, scope, task, args.complete)
            else:
                _save(root, folder, scope, task or uuid4().hex[:12], args.expected_revision, reopen)
            return 0
        failed = False
        count = 0
        for found, revision, path in _latest(folder, scope):
            if task and task != found:
                continue
            try:
                done = _completed(path)
                if done and args.command == "resume" and not task:
                    continue
                saved, body, title = _load(path)
            except (OSError, ValueError) as exc:
                if args.command == "resume":
                    raise
                failed = True
                fail(f"engmem checkpoints: {found} {revision}: {_escape_controls(exc)}")
                continue
            stamp = revision.split("-", 1)[0]
            if args.command == "checkpoints" and args.ids_only:
                print(f"[completed] {found}" if done else found)
            elif done:
                print(f"[completed] {found} {revision}")
            else:
                print(f"{found} {stamp} {title}")
            if args.command == "resume":
                if not done:
                    print(f"revision: {revision}")
                    _resume(root, saved, body)
                return 0
            count += 1
        if failed:
            return 2
        if not count:
            if args.command == "resume":
                raise ValueError("no checkpoint for this task in this worktree")
            print("no checkpoints in this worktree")
        return 0
    except staging.DocumentLockedError as exc:
        fail(
            f"engmem {args.command}: another save or completion of this task is in progress, or one "
            f"was interrupted (remove {_escape_controls(exc.lock)} if no engmem process is running)"
        )
        return 2
    except (OSError, ValueError, RuntimeError) as exc:
        fail(f"engmem {args.command}: {_escape_controls(exc)}")
        return 2
