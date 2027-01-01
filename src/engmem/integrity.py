"""Read-only checks of published replacement chains and unfinished save operations."""

from __future__ import annotations

import argparse
import os
import shlex
from collections.abc import Iterator
from pathlib import Path

import yaml

from engmem import confined
from engmem.drafts import WriteRefused
from engmem.decisions import active_state
from engmem.links import parse_links
from engmem.output import _escape_controls
from engmem.publication_graph import (
    Record, Scan, cycles as _cycles, decision_history, document_history, forward_problems,
    intent_cycles, pending_replacements, scan_graph,
)
from engmem.runtime import fail, resolve_store
from engmem.mcp_documents import replacement_text
from engmem.spine import validate_doc_id
from engmem.staging import version_of


def _broken_links(records: dict[str, Record]) -> Iterator[str]:
    edges = {}
    for name, record in records.items():
        target = record.links.successor
        if not target:
            if record.links.status == "superseded":
                yield f"{name}: superseded without a superseded_by id"
            continue
        edges[name] = target
        for problem in forward_problems(name, record, records):
            yield f"{name}: {problem.reason}"
    for cycle in _cycles(edges):
        yield "superseded_by cycle: " + " -> ".join(cycle)


def _retry_hint(old: str, new: str, version: str, store: Path) -> str:
    try:
        data = confined.read_bytes(store / "sessions" / f"{old}.md", confined.SESSION_DEPTH)
        if version_of(data) != version:
            return ", predecessor changed during the check"
        patched = replacement_text(data.decode("utf-8-sig"), old, new)
        fields = parse_links(patched, old)
        if fields.status != "superseded" or fields.successor != new:
            return ", check the earlier front matter before retrying"
    except (OSError, ValueError, yaml.YAMLError, WriteRefused):
        return ", check the earlier front matter before retrying"
    path = str(store)
    if not path.isprintable():
        return ""
    if os.name == "nt":
        if any(c in path for c in "‘’‚‛"):
            return ""
        quoted = "'" + path.replace("'", "''") + "'"
    else:
        quoted = shlex.quote(path)
    return f": engmem supersede {old} --by {new} --expected-version {version} --store {quoted}"


def _pending(records: dict[str, Record], store: Path, blocked: set[str]) -> Iterator[str]:
    yield from intent_cycles(records)
    for pending in pending_replacements(records):
        pair = f"{pending.old} -> {pending.new}"
        if not pending.retryable:
            yield f"{pair}: {pending.reason}"
            continue
        prior = records[pending.old]
        hint = "review both documents before retrying"
        if blocked.isdisjoint((pending.old, pending.new, prior.links.predecessor)):
            hint += _retry_hint(pending.old, pending.new, prior.version, store)
        yield f"{pair}: {pending.reason}, {hint}"


def _document_row(name: str, record: Record, confirmed: bool) -> str:
    links = record.links
    state = active_state(confirmed) if links.status == "active" else f"[{links.status or 'unknown'}]"
    successor = f" -> {links.successor}" if links.successor else ""
    return f"{name} {state}{successor} | sessions/{name}.md"


def _not_found(name: str, scan: Scan, document: bool) -> str:
    decisions = scan.decisions.keys() | scan.ambiguous
    kind, other, known, command = (
        ("document", "decision", decisions, "engmem history") if document
        else ("decision", "document", scan.records, "engmem history --document")
    )
    where = " in the readable documents" if scan.errors else ""
    hint = f" -- this is a {other} id, run `{command} {name}`" if name in known else ""
    return f"{kind} not found{where}: {name}{hint}"


def cmd_history(args: argparse.Namespace) -> int:
    name = args.history_id
    if validate_doc_id(name):
        fail(f"invalid {'document' if args.document else 'decision'} id")
        return 1
    scan = scan_graph(resolve_store(args.store))
    problems = list(scan.errors)
    rows = []
    known = scan.records if args.document else scan.decisions.keys() | scan.ambiguous
    if name not in known:
        problems.append(_not_found(name, scan, args.document))
    else:
        if args.document:
            names, unfinished = document_history(scan.records, [name])
            problems.extend(unfinished)
            rows = [_document_row(n, scan.records[n], not problems) for n in names]
        else:
            decisions = decision_history(scan, name)
            sources = [d.filename.removesuffix(".md") for d in decisions]
            problems.extend(document_history(scan.records, sources)[1])
            rows = [d.render(confirmed=not problems) for d in decisions]
        if problems:
            problems.append(
                f"incomplete history of {name}, its current state is not confirmed. "
                "Run `engmem doctor --integrity` and review the reported files"
            )
    for problem in problems:
        fail(_escape_controls(problem))
    for row in rows:
        print(row)
    return 1 if problems else 0


def integrity_errors(store: Path) -> list[str]:
    sessions = store / "sessions"
    scan = scan_graph(store)
    records, blocked = scan.records, scan.blocked
    errors = scan.errors + scan.identical_copies
    try:
        names = confined.list_names(sessions, confined.SESSIONS_DEPTH)
    except OSError:
        return [*errors, "cannot inspect sessions/ for locks"]
    for name in sorted(names):
        if name == ".publication-graph.write-lock" or (
            name.startswith(".") and name.endswith((".md.write-lock", ".md.create-lock"))
        ):
            blocked.add(name[1:].rsplit(".md.", 1)[0])
            errors.append(
                f"sessions/{name}: active or interrupted write, remove this empty lock "
                "directory only after confirming no engmem writer is running"
            )
    errors.extend(_broken_links(records))
    errors.extend(_pending(records, store, blocked))
    return errors
