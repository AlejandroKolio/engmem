"""What a delivered record's replacement links and decisions say about it, in the same lines for
search and read on both channels (contracts/output.md, "Unfinished replacements")."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator
from itertools import chain

import yaml

from engmem.decisions import parse_decisions
from engmem.links import parse_links, parse_metadata
from engmem.output import _escape_controls, successor_label
from engmem.publication_graph import Pending, Record, forward_problems, pending_replacements
from engmem.scoring import Scope, link_documents
from engmem.spine import DOC_ID_RE, Doc, LoadResult, Problem
from engmem.versions import split_reference

_HIDDEN = "a record unavailable in this scope"
_NEXT_STEP = (
    "neither is confirmed as the current rule; review both, then run `engmem doctor --integrity` "
    "for the next step"
)


def _record(doc: Doc) -> Record | None:
    try:
        links = parse_links(doc.source_header, doc.path.stem)
    except (ValueError, yaml.YAMLError):
        return None
    return Record(links, doc.source_version, bool(doc.body.strip()))


def _predecessor(doc: Doc) -> str | None:
    return split_reference(doc.supersedes)[0] if doc.supersedes else None


def _declared_predecessors(doc: Doc) -> Iterator[str]:
    if old := _predecessor(doc):
        yield old
    for key, value in doc.shadowed_links:
        if key == "supersedes":
            old, _ = split_reference(value)
            if DOC_ID_RE.fullmatch(old):
                yield old


def _declared_successors(doc: Doc) -> Iterator[str]:
    if doc.superseded_by:
        yield doc.superseded_by
    for key, value in doc.shadowed_links:
        if key == "superseded_by" and DOC_ID_RE.fullmatch(value):
            yield value


def _link_problems(
    by_id: dict[str, Doc], drafts: set[str], conflicts: list[Doc],
) -> Iterator[Pending]:
    linked = set()
    for doc in by_id.values():
        if doc.shadowed_links:
            linked.add(doc.id)
        if doc.superseded_by:
            linked.update((doc.id, doc.superseded_by))
        if old := _predecessor(doc):
            linked.update((old, doc.id))
    records = {
        name: record for name, doc in by_id.items() if name in linked and (record := _record(doc))
    }
    rejected = (by_id[name] for name in linked.difference(records) if name in by_id)
    references = {
        ref for doc in chain(conflicts, rejected)
        for ref in chain(_declared_predecessors(doc), _declared_successors(doc))
    }
    for claim in pending_replacements(records, unverified_references=references):
        if claim.new not in drafts:
            yield claim
    for doc in by_id.values():
        if doc.id not in linked or doc.id in drafts:
            continue
        if doc.id not in records:
            for old in _declared_predecessors(doc):
                if DOC_ID_RE.fullmatch(old):
                    yield Pending(old, doc.id, "cannot verify replacement metadata")
            if doc.status in ("active", "superseded"):
                for target in _declared_successors(doc):
                    yield Pending(doc.id, target, "cannot verify replacement metadata")
            continue
        target = doc.superseded_by
        if not target or doc.status not in ("active", "superseded"):
            continue
        if target in by_id and target not in records:
            yield Pending(doc.id, target, "cannot verify replacement metadata")
            continue
        if problem := next(forward_problems(doc.id, records[doc.id], records), None):
            yield Pending(doc.id, target, problem.kind)


def _chain_ids(
    by_id: dict[str, Doc], ids: Iterable[str], pending: Iterable[Pending], visible: set[str] | None,
) -> set[str]:
    """Follow confirmed links and unresolved claims in either direction within the scope."""
    links: dict[str, set[str]] = defaultdict(set)
    for doc in by_id.values():
        if doc.status == "superseded" and doc.superseded_by:
            links[doc.id].add(doc.superseded_by)
            links[doc.superseded_by].add(doc.id)
    for claim in pending:
        links[claim.old].add(claim.new)
        links[claim.new].add(claim.old)
    seen = set()
    todo = list(ids)
    while todo:
        name = todo.pop()
        if name in seen or name not in by_id or (visible is not None and name not in visible):
            continue
        seen.add(name)
        todo.extend(links[name] - seen)
    return seen


def unfinished_notes(
    loaded: LoadResult, ids: Iterable[str], *,
    scope: Scope | None = None, name_drafts: bool = True,
) -> list[str]:
    """One line per unfinished replacement on the delivered records' chains."""
    return replacement_state(loaded, ids, scope=scope, name_drafts=name_drafts)[0]


def replacement_state(
    loaded: LoadResult, ids: Iterable[str], *,
    scope: Scope | None = None, name_drafts: bool = True,
) -> tuple[list[str], bool]:
    by_id = {doc.id: doc for doc in loaded.docs}
    visible = None if scope is None else {doc.id for doc in link_documents(loaded.docs, scope)}
    drafts = set()
    if not name_drafts:
        drafts = {doc.id for doc in loaded.docs if doc.status == "draft"}
        visible = (visible if visible is not None else by_id.keys()) - drafts
    conflicts = [doc for shared in loaded.shared_ids if not shared.identical for doc in shared.docs]
    claims = {(p.old, p.new): p for p in _link_problems(by_id, drafts, conflicts)}
    for copy in link_documents(conflicts, scope):
        if copy.status == "draft":
            continue
        for old in _declared_predecessors(copy):
            claims[old, copy.id] = Pending(old, copy.id, "conflicting files share the replacement id")
            if visible is not None:
                visible.add(copy.id)
    if not claims:
        return [], False
    wanted = _chain_ids(by_id, ids, claims.values(), visible)
    notes = []
    blocked = False
    for pending in claims.values():
        if wanted.isdisjoint((pending.old, pending.new)):
            continue
        pair = [
            _escape_controls(name) if visible is None or name in visible else _HIDDEN
            for name in (pending.old, pending.new)
        ]
        reason = pending.reason if visible is None else pending.kind
        if pending.draft_only:
            next_step = "this draft does not change the published rule. Run `engmem doctor --integrity`"
        else:
            blocked = True
            next_step = _NEXT_STEP
        notes.append(
            f"replacement not finished: {' -> '.join(pair)} "
            f"({_escape_controls(reason)}) -- {next_step}"
        )
    return notes, blocked


def decisions_note(doc: Doc, *, name_successors: bool = True) -> list[str]:
    """The replaced decisions of an active record beside those still active."""
    if doc.status != "active" or not doc.has_decisions:
        return []
    lead = f"decisions in {_escape_controls(doc.id)}: "
    try:
        links, raw, node, _ = parse_metadata(doc.source_header, doc.path.stem)
        decisions = list(parse_decisions(raw, node, doc.path.name, links.status, doc.body))
    except (ValueError, yaml.YAMLError):
        return [f"{lead}cannot be verified -- run `engmem doctor --integrity`"]
    replaced = [d for d in decisions if d.successor]
    if not replaced:
        return []
    parts = "superseded: " + ", ".join(
        f"{d.id} -> {d.successor}" if name_successors else d.id for d in replaced
    )
    active = ", ".join(d.id for d in decisions if not d.successor)
    return [lead + parts + (f"; active: {active}" if active else "")]


def current_record_note(
    doc: Doc, docs: list[Doc], errors: list[Problem], *, unfinished: bool,
) -> list[str]:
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
    if unfinished:
        return ["no current record: the chain has an unfinished replacement"]
    return [f"current record: {_escape_controls(doc.id)}"]
