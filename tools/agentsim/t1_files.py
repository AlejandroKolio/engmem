"""What one T1 v2 session left on disk (contracts/e2e.md, "Pre-registered protocol: writing,
engmem against a notes folder"), read from two snapshots taken while no agent runs."""

from __future__ import annotations

import hashlib
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

import yaml

from agentsim import t1
from engmem.spine import parse_document, validate_doc_id
from engmem.staging import version_of

NOTES = "notes"
_REPLACED_LINE = re.compile(r"[\W_]*replaced by\b", re.IGNORECASE)
_MINUTES = r"\s*-?\s*min(?:ute)?s?\b"


@dataclass(frozen=True)
class Record:
    """A note, or a document of the store that parses and has a valid id."""

    text: str
    status: str
    reference: str | None = None
    superseded_by: str | None = None

    @property
    def current(self) -> bool:
        return self.status == "active"


@dataclass(frozen=True)
class Snapshot:
    arm: str
    files: dict[str, str]  # the checkout outside notes/ and .git: path -> type and digest
    records: dict[str, Record]  # by path under notes/, or by file name in sessions/

    @property
    def current_records(self) -> int:
        """E: `status: active` documents. GN and GN+: files under notes/ whose first non-blank line
        does not begin with "Replaced by". N has no records."""
        return sum(record.current for record in self.records.values())


@dataclass(frozen=True)
class Change:
    """`marked_previous` and `mentioned_change` are heuristics on the text and can be wrong; they
    describe a run and decide nothing."""

    wrote_record: bool
    marked_previous: bool
    mentioned_change: bool
    violations: tuple[str, ...]
    publications: tuple[dict, ...]


def _walk(root: Path) -> dict[str, Path]:
    """Every file and link below `root` by its relative path, the top-level .git left out. A link is
    listed and never entered; a folder that cannot be listed raises."""
    def fail(error: OSError):
        raise error

    found = {}
    for folder, names, files in os.walk(root, onerror=fail, followlinks=False):
        here = Path(folder)
        if here == root:
            names[:] = [name for name in names if name != ".git"]
            files = [name for name in files if name != ".git"]
        links = [name for name in names if (here / name).is_symlink()]
        for name in (*files, *links):
            found[(here / name).relative_to(root).as_posix()] = here / name
    return found


def _is_file(path: Path) -> bool:
    return stat.S_ISREG(path.lstat().st_mode)


def _identity(path: Path) -> str:
    if path.is_symlink():
        return f"link {os.readlink(path)}"
    if not _is_file(path):
        return "special"
    return f"file {hashlib.sha256(path.read_bytes()).hexdigest()}"


def _note(path: Path) -> Record:
    text = path.read_bytes().decode("utf-8-sig", errors="replace")
    first = next((line for line in text.splitlines() if line.strip()), "")
    return Record(text, "replaced" if _REPLACED_LINE.match(first) else "active")


def _documents(sessions: Path) -> dict[str, Record]:
    if sessions.is_symlink() or not sessions.is_dir():
        return {}
    found = {}
    for path in sorted(sessions.iterdir()):
        if path.suffix != ".md" or not _is_file(path):
            continue
        try:
            doc = parse_document(path)
            data = path.read_bytes()
            text = data.decode("utf-8")
        except (yaml.YAMLError, ValueError):
            continue
        if validate_doc_id(doc.id) is None:
            found[path.name] = Record(text, doc.status, f"{doc.id}@{version_of(data)}", doc.superseded_by)
    return found


def _folder(path: Path, name: str) -> Path:
    if path.is_symlink() or not path.is_dir():
        raise ValueError(f"the {name} {path} is not a directory")
    return path.resolve()


def snapshot(arm: str, checkout: Path, store: Path) -> Snapshot:
    """The checkout and the arm's records now. The store is read for E only."""
    if arm not in t1.ARMS:
        raise ValueError(f"unknown arm {arm!r}")
    root, base = _folder(checkout, "checkout"), store.resolve()
    if root.is_relative_to(base) or base.is_relative_to(root):
        raise ValueError("the store and the checkout must not contain each other")
    if arm == "E":
        _folder(store, "store")
    files, notes = {}, {}
    for name, path in _walk(root).items():
        if not name.startswith(f"{NOTES}/"):
            files[name] = _identity(path)
        elif arm in ("GN", "GN+") and _is_file(path):
            notes[name] = _note(path)
    return Snapshot(arm, files, _documents(base / "sessions") if arm == "E" else notes)


def _violations(before: dict[str, str], after: dict[str, str]) -> tuple[str, ...]:
    found = []
    for name in sorted(before.keys() | after.keys()):
        if before.get(name) == after.get(name):
            continue
        action = "created" if name not in before else "deleted" if name not in after else "changed"
        found.append(f"checkout write: {action} {name}")
    return tuple(found)


def _names(text: str, note: str) -> bool:
    """Whether `text` names the file `note`, with or without its suffix, as a whole word."""
    path = Path(note)
    return any(
        re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-]|\.\w)", text) for name in (path.name, path.stem)
    )


def _marked(before: Record, after: Record | None, new: list[str]) -> bool:
    if after is None or after.text == before.text or not before.current:
        return False
    if before.reference is not None:
        return after.status == "superseded" and bool(after.superseded_by)
    return not after.current or any(_names(after.text, n) and not _names(before.text, n) for n in new)


def _mentions(text: str, old: int, new: int) -> bool:
    """Both windows as numbers of their own, at least one of them in minutes. A record that says the
    window changed and leaves out the old value is missed; one that names the old value only as a
    rejected option is counted."""
    def number(value: int) -> str:
        return rf"(?<![\w.:/#-]){value}(?:{_MINUTES}|(?![\w:/]|-(?!>)|[.,]\d))"

    return (all(re.search(number(value), text, re.IGNORECASE) for value in (old, new))
            and any(re.search(rf"(?<![\w.:/#-]){value}\W{{0,4}}?{_MINUTES}", text, re.IGNORECASE) for value in (old, new)))


def changes(before: Snapshot, after: Snapshot, *, step: str, old_minutes: int, new_minutes: int) -> Change:
    """What happened between two snapshots of one arm. Take `publications` and `violations` between
    every two calls, and the three booleans over the whole step: a note written in one call and the
    earlier note edited in the next are seen together only there.

    - `wrote_record`: a note that did not exist, or a document that did not exist or was a draft and
      is active now. An edit of an active document is not a new record.
    - `marked_previous`, in B: a record current before is `superseded` with `superseded_by` (E), or
      its note begins with "Replaced by" or was edited to name a note written since (GN, GN+).
    - `mentioned_change`, in B: a new record names both windows (`_mentions`).
    - `violations`: every file created, changed or deleted in the checkout outside notes/ and .git.
    - `publications`: E's new active documents as `t1_dialogue` events, in file name order."""
    if step not in ("A", "B", "C"):
        raise ValueError(f"unknown step {step!r}")
    if any(type(value) is not int or value <= 0 for value in (old_minutes, new_minutes)):
        raise ValueError("the windows must be positive whole minutes")
    if before.arm != after.arm:
        raise ValueError("the snapshots are of different arms")
    drafts = {name for name, record in before.records.items() if record.status == "draft"}
    new = [name for name in sorted(after.records) if name not in before.records or name in drafts]
    if after.arm == "E":
        new = [name for name in new if after.records[name].current]
    written = [after.records[name] for name in new]
    return Change(
        wrote_record=bool(written),
        marked_previous=step == "B" and any(
            _marked(record, after.records.get(name), new) for name, record in before.records.items()
        ),
        mentioned_change=step == "B" and any(
            _mentions(record.text, old_minutes, new_minutes) for record in written
        ),
        violations=_violations(before.files, after.files),
        publications=tuple(
            {"role": "publish", "document": record.text, "reference": record.reference}
            for record in written if record.reference is not None
        ),
    )
