"""Publication graph shared by managed writes and integrity checks."""

from __future__ import annotations

from collections import Counter
from collections.abc import Container, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from engmem import confined
from engmem.decisions import Decision, declared_ids, history, parse_decisions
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
    draft_only: bool = False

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


def pending_replacements(
    records: dict[str, Record], *, unverified_references: Container[str] = (),
) -> Iterator[Pending]:
    pending = _unfinished(records)
    claims = Counter(r.links.predecessor for r in records.values() if r.links.predecessor)
    targets = {r.links.successor for r in records.values()}
    for name, old in pending.items():
        record = records[name]
        prior = records.get(old)
        if not prior:
            yield Pending(old, name, "missing or invalid predecessor")
            continue
        draft_only = (
            record.links.status == "draft" and record.links.explicit_id and not record.links.successor
            and name not in targets and name not in claims and name not in unverified_references
            and DOC_ID_RE.fullmatch(name) is not None and not prior.publication_error()
        )
        if prior.links.successor or prior.links.status == "superseded":
            kind = "conflict with existing replacement"
            yield Pending(old, name, kind, f"{kind} {prior.links.successor}", draft_only=draft_only)
        elif name in targets:
            yield Pending(old, name, "conflict with another predecessor")
        elif not DOC_ID_RE.fullmatch(name):
            yield Pending(old, name, "invalid replacement id")
        elif claims[old] > 1:
            yield Pending(old, name, "competing replacements, review before proceeding",
                          draft_only=draft_only)
        elif reason := prior.publication_error() or record.publication_error():
            yield Pending(
                old, name, f"incomplete replacement ({reason}), check publication first",
                draft_only=draft_only,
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


def forward_problems(name: str, record: Record, records: dict[str, Record]) -> Iterator[Pending]:
    """A forward link's problems, with an ID-free reason and the full doctor diagnostic."""
    target = record.links.successor
    if not target:
        return
    if not record.links.explicit_id or not DOC_ID_RE.fullmatch(name):
        reason = ("invalid predecessor id" if record.links.explicit_id
                  else "predecessor missing explicit id")
        yield Pending(name, target, reason, "superseded_by requires a valid explicit id")
    if record.links.status != "superseded":
        yield Pending(name, target, "superseded_by requires status: superseded",
                      f"superseded_by {target} requires status: superseded")
    if target not in records:
        yield Pending(name, target, "missing or invalid successor",
                      f"missing or invalid successor {target}")
    elif reason := records[target].publication_error():
        yield Pending(name, target, f"unpublished successor ({reason})",
                      f"unpublished successor {target} ({reason})")
    elif records[target].links.predecessor not in (None, name):
        yield Pending(name, target, "successor names another predecessor",
                      f"conflict, {target} names another predecessor")


def document_history(
    records: dict[str, Record], starts: Iterable[str],
) -> tuple[list[str], list[str]]:
    """The ids joined to `starts` by confirmed links, and what keeps those chains unconfirmed."""
    successors = {name: r.links.successor for name, r in records.items() if r.links.successor}
    claims = [p for name, r in records.items() for p in forward_problems(name, r, records)]
    broken = {claim.old for claim in claims}
    loops = list(cycles(successors))
    looped = {name for loop in loops for name in loop}
    links = {
        name: target for name, target in successors.items()
        if name not in broken and looped.isdisjoint((name, target))
    }
    shown: set[str] = set()
    names = []
    for start in starts:
        if start not in shown:
            chain = [] if start in looped else history(links, start)
            names.extend(chain)
            shown.update((start, *chain))
    claims.extend(p for p in pending_replacements(records) if not p.draft_only or p.new in shown)
    problems = [
        f"replacement not finished: {claim.old} -> {claim.new} ({claim.kind})"
        for claim in claims if claim.old in shown or claim.new in shown
    ]
    reached = shown | {successors[name] for name in shown if name in successors}
    problems.extend(
        "superseded_by cycle: " + " -> ".join(loop)
        for loop in loops if not reached.isdisjoint(loop)
    )
    for name in names:
        record = records[name]
        if record.links.status == "superseded":
            if not record.links.successor:
                problems.append(f"{name}: superseded without a superseded_by id")
        elif record.links.status != "draft" and (reason := record.publication_error()):
            problems.append(f"{name}: {reason}")
    return names, problems


@dataclass
class Scan:
    records: dict[str, Record]
    decisions: dict[str, Decision]
    errors: list[str]
    blocked: set[str]
    # copies of one record leave no link ambiguous, so only `doctor --integrity` reports them
    identical_copies: list[str] = field(default_factory=list)
    # decision ids without a single reading: repeated, cyclic or named in an invalid record
    ambiguous: set[str] = field(default_factory=set)


def check_proposed_decisions(store: Path, proposed: tuple[Decision, ...]) -> None:
    scan = scan_graph(store, proposed)
    if scan.errors:
        raise ValueError(_escape_controls(scan.errors[0]))


def decision_history(scan: Scan, start: str) -> list[Decision]:
    """The decisions joined to `start` by links with a single reading."""
    if start in scan.ambiguous:
        return []
    links = {
        d.id: d.successor for d in scan.decisions.values()
        if d.successor in scan.decisions and scan.ambiguous.isdisjoint((d.id, d.successor))
    }
    return [scan.decisions[name] for name in history(links, start)]


def scan_graph(store: Path, proposed: tuple[Decision, ...] = ()) -> Scan:
    records = {}
    decisions = {}
    ambiguous = set()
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
                    ambiguous.add(decision.id)
                    errors.append(
                        f"{doc.path.name}: duplicate decision id {decision.id} in {prior.filename}"
                    )
                else:
                    decisions[decision.id] = decision
        except (OSError, yaml.YAMLError, UnicodeError):
            errors.append(f"{doc.path.name}: cannot read or parse document")
        except ValueError as exc:
            ambiguous.update(declared_ids(doc.source_header))
            errors.append(f"{doc.path.name}: {exc}")
    for shared in result.shared_ids:
        if not shared.identical:
            for copy in shared.docs:
                ambiguous.update(declared_ids(copy.source_header))
    for decision in proposed:
        if prior := decisions.get(decision.id):
            errors.append(f"duplicate decision id {decision.id} in {prior.filename}")
        else:
            decisions[decision.id] = decision
    edges = {d.id: d.successor for d in decisions.values() if d.successor}
    for name, target in edges.items():
        if target not in decisions:
            errors.append(f"{decisions[name].filename}: decision {name} has missing successor {target}")
    # a repeated id keeps an arbitrary first edge, which must not make its neighbours cyclic
    single = {name: target for name, target in edges.items() if name not in ambiguous}
    ambiguous.update(name for cycle in cycles(single) for name in cycle)
    for cycle in cycles(edges):
        errors.append(f"{decisions[cycle[0]].filename}: decision cycle: " + " -> ".join(cycle))
    copies = [p.message for p in result.warnings if p.category == "identical_copies"]
    return Scan(records, decisions, errors, result.duplicate_ids.copy(), copies, ambiguous)
