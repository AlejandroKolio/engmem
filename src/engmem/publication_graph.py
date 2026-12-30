"""Publication graph shared by managed writes and integrity checks."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from engmem import confined
from engmem.decisions import Decision, parse_decisions
from engmem.links import Links, parse_metadata
from engmem.output import _escape_controls
from engmem.spine import DOC_ID_RE, load_store
from engmem.staging import version_of


@dataclass(frozen=True)
class Record:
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


def cycles(edges: dict[str, str]) -> Iterator[list[str]]:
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


@dataclass(frozen=True)
class Pending:
    """A `supersedes` claim its predecessor does not confirm. `kind` names no other record."""

    old: str
    new: str
    kind: str
    detail: str = ""
    retryable: bool = False

    @property
    def reason(self) -> str:
        return self.detail or self.kind


def _unfinished(records: dict[str, Record]) -> dict[str, str]:
    return {
        name: old for name, r in records.items() if (old := r.links.predecessor)
        and (old not in records or not records[old].links.explicit_id
             or records[old].links.status != "superseded" or records[old].links.successor != name)
    }


def intent_cycles(records: dict[str, Record]) -> Iterator[str]:
    pending = _unfinished(records)
    intents = {name: r.links.predecessor for name, r in records.items() if r.links.predecessor}
    for cycle in cycles(intents):
        if any(name in pending for name in cycle):
            yield "supersedes cycle: " + " -> ".join(cycle)


def pending_replacements(records: dict[str, Record]) -> Iterator[Pending]:
    pending = _unfinished(records)
    claims = Counter(r.links.predecessor for r in records.values() if r.links.predecessor)
    targets = {r.links.successor for r in records.values()}
    for name, old in pending.items():
        record = records[name]
        prior = records.get(old)
        if not prior:
            yield Pending(old, name, "missing or invalid predecessor")
        elif prior.links.successor or prior.links.status == "superseded":
            kind = "conflict with existing replacement"
            yield Pending(old, name, kind, f"{kind} {prior.links.successor}")
        elif name in targets:
            yield Pending(old, name, "conflict with another predecessor")
        elif not DOC_ID_RE.fullmatch(name):
            yield Pending(old, name, "invalid replacement id")
        elif claims[old] > 1:
            yield Pending(old, name, "competing replacements, review before proceeding")
        elif reason := prior.publication_error() or record.publication_error():
            yield Pending(
                old, name, f"incomplete replacement ({reason}), check publication first"
            )
        elif record.links.status != "active" or record.links.successor:
            yield Pending(old, name, "conflict, replacement is no longer active")
        elif old in pending:
            yield Pending(
                old, name, "an earlier replacement is unfinished",
                f"finish {pending[old]} -> {old} first",
            )
        elif prior.version != record.links.version:
            yield Pending(
                old, name, "stale predecessor version, read and review both documents again"
            )
        else:
            yield Pending(old, name, "pending replacement", retryable=True)


@dataclass
class Scan:
    records: dict[str, Record]
    decisions: dict[str, Decision]
    errors: list[str]
    blocked: set[str]
    # copies of one record leave no link ambiguous, so only `doctor --integrity` reports them
    identical_copies: list[str] = field(default_factory=list)


def check_proposed_decisions(store: Path, proposed: tuple[Decision, ...]) -> None:
    scan = scan_graph(store, proposed)
    if scan.errors:
        raise ValueError(_escape_controls(scan.errors[0]))


def scan_graph(store: Path, proposed: tuple[Decision, ...] = ()) -> Scan:
    records = {}
    decisions = {}
    sessions = store / "sessions"
    result = load_store(sessions)
    if result.scan_error:
        return Scan({}, {}, [result.scan_error.message], set())
    errors = [
        f"{problem.path.name}: cannot read or parse document"
        if problem.message.startswith(f"{problem.path.name}: ") else problem.message
        for problem in result.errors
    ]
    for doc in result.docs:
        try:
            data = confined.read_bytes(doc.path, confined.SESSION_DEPTH)
            links, raw, node, body = parse_metadata(data.decode("utf-8-sig"), doc.path.stem)
            records[doc.id] = Record(links, version_of(data), bool(body.strip()))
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
    for decision in proposed:
        if prior := decisions.get(decision.id):
            errors.append(f"duplicate decision id {decision.id} in {prior.filename}")
        else:
            decisions[decision.id] = decision
    edges = {d.id: d.successor for d in decisions.values() if d.successor}
    for name, target in edges.items():
        if target not in decisions:
            errors.append(f"{decisions[name].filename}: decision {name} has missing successor {target}")
    for cycle in cycles(edges):
        errors.append(f"{decisions[cycle[0]].filename}: decision cycle: " + " -> ".join(cycle))
    copies = [p.message for p in result.warnings if p.category == "identical_copies"]
    return Scan(records, decisions, errors, result.duplicate_ids.copy(), copies)
