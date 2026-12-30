"""Read-only checks of published replacement chains and unfinished save operations."""

from __future__ import annotations

import argparse
import os
import shlex
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import yaml

from engmem import confined
from engmem.drafts import WriteRefused
from engmem.decisions import Decision, history, parse_decisions
from engmem.links import Links, parse_links, parse_metadata
from engmem.output import _escape_controls
from engmem.runtime import fail, resolve_store
from engmem.mcp_documents import replacement_text
from engmem.spine import DOC_ID_RE, load_store, validate_doc_id
from engmem.staging import version_of


@dataclass(frozen=True)
class _Record:
    links: Links
    version: str
    has_body: bool

    def publication_error(self) -> str | None:
        if not self.links.explicit_id:
            return "missing explicit id"
        if self.links.status not in {"active", "superseded"}:
            return self.links.status or "missing explicit status"
        if not self.has_body:
            return "empty body"
        return None


def _cycles(edges: dict[str, str]) -> Iterator[list[str]]:
    seen = set()
    for start in edges:
        path: dict[str, int] = {}
        node = start
        while node in edges and node not in seen:
            path[node] = len(path)
            seen.add(node)
            node = edges[node]
        if node in path:
            yield list(path)[path[node]:] + [node]


def _broken_links(records: dict[str, _Record]) -> Iterator[str]:
    edges = {}
    for name, record in records.items():
        target = record.links.successor
        if not target:
            if record.links.status == "superseded":
                yield f"{name}: superseded without a superseded_by id"
            continue
        edges[name] = target
        if not record.links.explicit_id or not DOC_ID_RE.fullmatch(name):
            yield f"{name}: superseded_by requires a valid explicit id"
        if record.links.status != "superseded":
            yield f"{name}: superseded_by {target} requires status: superseded"
        if target not in records:
            yield f"{name}: missing or invalid successor {target}"
        elif reason := records[target].publication_error():
            yield f"{name}: unpublished successor {target} ({reason})"
        elif records[target].links.predecessor not in (None, name):
            yield f"{name}: conflict, {target} names another predecessor"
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


def _pending(records: dict[str, _Record], store: Path, blocked: set[str]) -> Iterator[str]:
    intents = {name: r.links.predecessor for name, r in records.items() if r.links.predecessor}
    pending = {
        name: old for name, old in intents.items()
        if old not in records or not records[old].links.explicit_id
        or records[old].links.status != "superseded" or records[old].links.successor != name
    }
    for cycle in _cycles(intents):
        if any(name in pending for name in cycle):
            yield "supersedes cycle: " + " -> ".join(cycle)
    claims = Counter(intents.values())
    targets = {r.links.successor for r in records.values()}
    for name, old in pending.items():
        record = records[name]
        prior = records.get(old)
        pair = f"{old} -> {name}"
        if not prior:
            yield f"{pair}: missing or invalid predecessor"
        elif prior.links.successor or prior.links.status == "superseded":
            yield f"{pair}: conflict with existing replacement {prior.links.successor}"
        elif name in targets:
            yield f"{pair}: conflict with another predecessor"
        elif not DOC_ID_RE.fullmatch(name):
            yield f"{pair}: invalid replacement id"
        elif claims[old] > 1:
            yield f"{pair}: competing replacements, review before proceeding"
        elif reason := prior.publication_error() or record.publication_error():
            yield f"{pair}: incomplete replacement ({reason}), check publication first"
        elif record.links.status != "active" or record.links.successor:
            yield f"{pair}: conflict, replacement is no longer active"
        elif old in pending:
            yield f"{pair}: finish {pending[old]} -> {old} first"
        elif prior.version != record.links.version:
            yield f"{pair}: stale predecessor version, read and review both documents again"
        else:
            hint = "review both documents before retrying"
            if blocked.isdisjoint((old, name, prior.links.predecessor)):
                hint += _retry_hint(old, name, prior.version, store)
            yield f"{pair}: pending replacement, {hint}"


@dataclass
class _Scan:
    records: dict[str, _Record]
    decisions: dict[str, Decision]
    errors: list[str]
    blocked: set[str]


def _scan(store: Path) -> _Scan:
    records = {}
    decisions = {}
    sessions = store / "sessions"
    result = load_store(sessions)
    if result.scan_error:
        return _Scan({}, {}, [result.scan_error.message], set())
    errors = [
        f"{problem.path.name}: cannot read or parse document"
        if problem.message.startswith(f"{problem.path.name}: ") else problem.message
        for problem in result.errors
    ]
    errors += [p.message for p in result.warnings if p.category == "identical_copies"]
    for doc in result.docs:
        try:
            data = confined.read_bytes(doc.path, confined.SESSION_DEPTH)
            links, raw, node, body = parse_metadata(data.decode("utf-8-sig"), doc.path.stem)
            records[doc.id] = _Record(links, version_of(data), bool(body.strip()))
            for decision in parse_decisions(raw, node, doc.path.name, links.status, body):
                if prior := decisions.get(decision.id):
                    errors.append(
                        f"{doc.path.name}: duplicate decision id {decision.id} in {prior.filename}"
                    )
                else:
                    decisions[decision.id] = decision
        except (OSError, yaml.YAMLError, UnicodeError):
            errors.append(f"{doc.path.name}: cannot read or parse document")
        except ValueError as exc:
            errors.append(f"{doc.path.name}: {exc}")
    edges = {d.id: d.successor for d in decisions.values() if d.successor}
    for name, target in edges.items():
        if target not in decisions:
            errors.append(f"{decisions[name].filename}: decision {name} has missing successor {target}")
    for cycle in _cycles(edges):
        errors.append(f"{decisions[cycle[0]].filename}: decision cycle: " + " -> ".join(cycle))
    return _Scan(records, decisions, errors, result.duplicate_ids.copy())


def cmd_history(args: argparse.Namespace) -> int:
    if validate_doc_id(args.decision_id):
        fail("invalid decision id")
        return 1
    scan = _scan(resolve_store(args.store))
    decisions = scan.decisions
    if scan.errors:
        for error in scan.errors:
            fail(_escape_controls(error))
        return 1
    if args.decision_id not in decisions:
        fail(f"decision not found: {args.decision_id}")
        return 1
    for decision in history(decisions, args.decision_id):
        print(decision.render())
    return 0


def integrity_errors(store: Path) -> list[str]:
    sessions = store / "sessions"
    scan = _scan(store)
    records, errors, blocked = scan.records, scan.errors, scan.blocked
    try:
        names = confined.list_names(sessions, confined.SESSIONS_DEPTH)
    except OSError:
        return [*errors, "cannot inspect sessions/ for locks"]
    for name in sorted(names):
        if name.startswith(".") and name.endswith((".md.write-lock", ".md.create-lock")):
            blocked.add(name[1:].rsplit(".md.", 1)[0])
            errors.append(
                f"sessions/{name}: active or interrupted write, remove this empty lock "
                "directory only after confirming no engmem writer is running"
            )
    errors.extend(_broken_links(records))
    errors.extend(_pending(records, store, blocked))
    return errors
