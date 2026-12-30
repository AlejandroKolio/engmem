"""Publication graph shared by managed writes and integrity checks."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import yaml

from engmem import confined
from engmem.decisions import Decision, parse_decisions
from engmem.links import Links, parse_metadata
from engmem.output import _escape_controls
from engmem.spine import load_store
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


@dataclass
class Scan:
    records: dict[str, Record]
    decisions: dict[str, Decision]
    errors: list[str]
    blocked: set[str]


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
    errors += [p.message for p in result.warnings if p.category == "identical_copies"]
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
    return Scan(records, decisions, errors, result.duplicate_ids.copy())
