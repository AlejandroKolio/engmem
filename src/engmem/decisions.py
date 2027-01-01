"""Decision metadata and deterministic traversal of replacement histories."""

from __future__ import annotations

import datetime
from collections import defaultdict, deque
from collections.abc import Iterator
from dataclasses import dataclass

import yaml

from engmem.output import _escape_controls
from engmem.spine import compose_yaml, split_front_matter, validate_doc_id


def active_state(confirmed: bool) -> str:
    return "[active]" if confirmed else "[active, not confirmed as current]"


@dataclass(frozen=True)
class Decision:
    id: str
    successor: str | None
    changed_at: str
    reason: str
    filename: str
    document_status: str

    def render(self, *, confirmed: bool = True) -> str:
        state = f"[superseded] -> {self.successor}" if self.successor else active_state(confirmed)
        return (
            f"{self.id} {state} | sessions/{self.filename} [{self.document_status}]"
            f" | changed_at: {self.changed_at} | reason: {_escape_controls(self.reason)}"
        )


def _decision(item: dict, filename: str, status: str) -> Decision:
    if item.keys() - {"id", "status", "superseded_by", "changed_at", "reason"}:
        raise ValueError("unknown decision field")
    if validate_doc_id(item.get("id")):
        raise ValueError("invalid decision id")
    successor = item.get("superseded_by")
    if item.get("status") == "superseded":
        if validate_doc_id(successor):
            raise ValueError("superseded decision requires a valid superseded_by id")
    elif item.get("status") != "active" or "superseded_by" in item:
        raise ValueError("expected status active without superseded_by or superseded with it")
    date = "unknown"
    if "changed_at" in item:
        value = item["changed_at"]
        if not isinstance(value, (str, datetime.date)):
            raise ValueError("changed_at must be YYYY-MM-DD")
        date = str(value)
        try:
            if datetime.date.fromisoformat(date).isoformat() != date:
                raise ValueError
        except ValueError:
            raise ValueError("changed_at must be YYYY-MM-DD") from None
    reason = item.get("reason", "unknown")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("reason must be nonempty text")
    reason.encode("utf-8")
    return Decision(item["id"], successor, date, reason, filename, status)


def parse_decisions(
    raw: dict, node: yaml.Node | None, filename: str, status: str | None, body: str
) -> Iterator[Decision]:
    if "decisions" not in raw or status == "draft":
        return
    if not isinstance(node, yaml.MappingNode):
        raise ValueError("expected a front matter mapping")
    fields = [v for k, v in node.value if k.value == "decisions"]
    if len(fields) != 1:
        raise ValueError("duplicate or inherited decisions field")
    entries = raw["decisions"]
    if not isinstance(entries, list) or not isinstance(fields[0], yaml.SequenceNode):
        raise ValueError("decisions must be a list")
    if not entries:
        return
    if validate_doc_id(raw.get("id")) or status not in ("active", "superseded") or not body.strip():
        raise ValueError("decisions require a published document with id, status and body")
    for index, (item, mapping) in enumerate(zip(entries, fields[0].value, strict=True)):
        try:
            if not isinstance(item, dict) or not isinstance(mapping, yaml.MappingNode):
                raise ValueError("expected a mapping")
            keys = [key.value for key, _ in mapping.value]
            if any(not isinstance(k, str) or k == "<<" for k in keys) or len(set(keys)) != len(keys):
                raise ValueError("duplicate or merged decision field")
            yield _decision(item, filename, status)
        except ValueError as exc:
            raise ValueError(f"decisions[{index}]: {exc}") from exc


def _leaves(node: yaml.Node) -> Iterator[yaml.Node]:
    """The scalars and mappings of possibly nested lists, which an alias can make recursive."""
    todo, seen = [node], set()
    while todo:
        node = todo.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, yaml.SequenceNode):
            todo.extend(node.value)
        else:
            yield node


def _fields(node: yaml.Node | None) -> list[tuple[yaml.Node, yaml.Node]]:
    """Every key and value, repeated and merged ones included."""
    if not isinstance(node, yaml.MappingNode):
        return []
    yaml.constructor.SafeConstructor().flatten_mapping(node)
    return node.value


def declared_ids(header: str) -> set[str]:
    """The decision ids an invalid record declares, however malformed its `decisions` field is.
    They only mark ids as ambiguous. Only a record whose every status is `draft` declares none."""
    fields = _fields(compose_yaml(split_front_matter(header)[0]))
    statuses = [value.value for key, value in fields if key.value == "status"]
    if statuses and all(isinstance(s, str) and s.strip().casefold() == "draft" for s in statuses):
        return set()
    found = set()
    for field in (value for key, value in fields if key.value == "decisions"):
        for key, value in (pair for entry in _leaves(field) for pair in _fields(entry)):
            if key.value == "id":
                found.update(n.value for n in _leaves(value) if isinstance(n, yaml.ScalarNode))
            elif not validate_doc_id(key.value):
                found.add(key.value)
    return found


def history(successors: dict[str, str], start: str) -> list[str]:
    """Every id connected to `start`, predecessors first. The links must not form a cycle."""
    predecessors = defaultdict(list)
    for name, successor in successors.items():
        predecessors[successor].append(name)
    current = start
    while current in successors:
        current = successors[current]
    pending = deque([current])
    ordered = []
    while pending:
        name = pending.popleft()
        ordered.append(name)
        pending.extend(sorted(predecessors[name], reverse=True))
    return ordered[::-1]
