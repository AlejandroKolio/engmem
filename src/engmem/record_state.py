"""What a delivered record's replacement links and decisions say about it, in the same lines for
search and read on both channels (contracts/output.md, "Unfinished replacements")."""

from __future__ import annotations

from collections.abc import Iterable

import yaml

from engmem import confined
from engmem.decisions import parse_decisions
from engmem.links import parse_metadata
from engmem.output import _escape_controls, successor_label
from engmem.publication_graph import Pending, Record, pending_replacements
from engmem.spine import Doc, Problem
from engmem.staging import version_of
from engmem.versions import split_reference

_HIDDEN = "a record unavailable in this scope"
_NEXT_STEP = (
    "neither is confirmed as the current rule; review both, then run `engmem doctor --integrity` "
    "for the next step"
)


def _record(doc: Doc) -> Record | None:
    try:
        data = confined.read_bytes(doc.path, confined.SESSION_DEPTH)
        links, _, _, body = parse_metadata(data.decode("utf-8-sig"), doc.path.stem)
    except (OSError, ValueError, yaml.YAMLError):
        return None
    return Record(links, version_of(data), bool(body.strip()))


def _predecessor(doc: Doc) -> str | None:
    return split_reference(doc.supersedes)[0] if doc.supersedes else None


def _looks_unfinished(doc: Doc, by_id: dict[str, Doc]) -> bool:
    prior = by_id.get(_predecessor(doc) or "")
    return prior is None or prior.status != "superseded" or prior.superseded_by != doc.id


def _pending(docs: list[Doc]) -> list[Pending]:
    by_id = {doc.id: doc for doc in docs}
    claimants = [doc for doc in docs if doc.supersedes]
    # a finished pair is the usual case, and needs no file read again
    if not any(_looks_unfinished(doc, by_id) for doc in claimants):
        return []
    linked = {doc.id for doc in docs if doc.supersedes or doc.superseded_by}
    linked.update(filter(None, map(_predecessor, claimants)))
    records = {doc.id: _record(doc) for doc in docs if doc.id in linked}
    return list(pending_replacements({name: r for name, r in records.items() if r}))


def unfinished_notes(
    docs: list[Doc], ids: Iterable[str], *,
    visible: set[str] | None = None, name_drafts: bool = True,
) -> list[str]:
    """One line per unfinished replacement touching `ids`. `visible` limits the names shown to a
    strict scope's records; without `name_drafts` a draft's claim is left out."""
    wanted = set(ids)
    drafts = {doc.id for doc in docs if doc.status == "draft"}
    notes = []
    for pending in _pending(docs):
        if wanted.isdisjoint((pending.old, pending.new)):
            continue
        if not name_drafts and pending.new in drafts:
            continue
        pair = [
            _escape_controls(name) if visible is None or name in visible else _HIDDEN
            for name in (pending.old, pending.new)
        ]
        reason = pending.reason if visible is None else pending.kind
        notes.append(
            f"replacement not finished: {' -> '.join(pair)} "
            f"({_escape_controls(reason)}) -- {_NEXT_STEP}"
        )
    return notes


def decisions_note(doc: Doc, *, name_successors: bool = True) -> list[str]:
    """The replaced decisions of an active record beside those still active."""
    if doc.status != "active" or not doc.has_decisions:
        return []
    lead = f"decisions in {_escape_controls(doc.id)}: "
    try:
        text = confined.read_utf8(doc.path, confined.SESSION_DEPTH)
        links, raw, node, body = parse_metadata(text, doc.path.stem)
        decisions = list(parse_decisions(raw, node, doc.path.name, links.status, body))
    except (OSError, ValueError, yaml.YAMLError):
        return [f"{lead}cannot be verified -- run `engmem doctor --integrity`"]
    replaced = [d for d in decisions if d.successor]
    if not replaced:
        return []
    parts = "superseded: " + ", ".join(
        f"{d.id} -> {d.successor}" if name_successors else d.id for d in replaced
    )
    active = ", ".join(d.id for d in decisions if not d.successor)
    return [lead + parts + (f"; active: {active}" if active else "")]


def current_record_note(doc: Doc, docs: list[Doc], errors: list[Problem]) -> list[str]:
    """Where a superseded record's chain ends: a current record only when every link is finished."""
    if doc.status != "superseded":
        return []
    by_id = {d.id: d for d in docs}
    conflicting = {p.doc_id for p in errors if p.category == "conflict"}
    seen = {doc.id}
    while doc.status == "superseded":
        name = doc.superseded_by
        if not name:
            return [f"no current record: {_escape_controls(doc.id)} names no successor"]
        safe = _escape_controls(name)
        if name in seen:
            return [f"no current record: the chain loops back to {safe}"]
        if name in conflicting:
            return [f"no current record: successor {safe} is an id shared by conflicting files"]
        successor = by_id.get(name)
        if successor is None:
            return [f"no current record: successor {safe} is not in the store"]
        if successor.supersedes and _predecessor(successor) != doc.id:
            return [f"no current record: successor {safe} names a different predecessor"]
        seen.add(name)
        doc = successor
    if doc.status == "active" and not doc.body.strip():
        return [f"no current record: successor {_escape_controls(doc.id)} has no body"]
    label = successor_label(doc)
    if label:
        return [f"no current record: successor {_escape_controls(doc.id)} {label[1]}"]
    return [f"current record: {_escape_controls(doc.id)}"]
