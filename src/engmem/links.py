"""Strict replacement fields for writers and diagnostics, independent of search defaults."""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from pathlib import Path

import yaml

from engmem import confined
from engmem.spine import (
    Doc, compose_yaml, load_store, load_yaml, split_front_matter, validate_doc_id,
)
from engmem.versions import is_version, split_reference


@dataclass(frozen=True)
class Links:
    status: str | None
    successor: str | None
    predecessor: str | None
    version: str | None
    explicit_id: bool


def parse_links(text: str, doc_id: str) -> Links:
    return parse_metadata(text, doc_id)[0]


def parse_metadata(text: str, doc_id: str) -> tuple[Links, dict, yaml.Node | None, str]:
    front, body = split_front_matter(text.removeprefix("\ufeff"))
    node = compose_yaml(front)
    raw = load_yaml(front) or {}
    if not isinstance(raw, dict):
        raise ValueError("front matter is not a mapping")
    if isinstance(node, yaml.MappingNode):
        seen = set()
        for key, _ in node.value:
            if key.tag == "tag:yaml.org,2002:merge":
                raise ValueError("cannot verify replacement fields inherited through a YAML merge")
            if not isinstance(key, yaml.ScalarNode) or key.value not in {
                "id", "status", "superseded_by", "supersedes"
            }:
                continue
            if key.value in seen:
                raise ValueError(f"more than one '{key.value}:' line")
            seen.add(key.value)

    explicit_id = raw.get("id") is not None
    if explicit_id and str(raw["id"]) != doc_id:
        raise ValueError(f"id does not match {doc_id!r}")
    status = raw.get("status")
    if status is not None:
        status = str(status).strip().casefold()
        if status not in {"active", "draft", "superseded"}:
            raise ValueError("invalid status")
    successor = raw.get("superseded_by")
    if isinstance(successor, datetime.date):
        successor = str(successor)
    if successor is not None and validate_doc_id(successor):
        raise ValueError("invalid superseded_by id")
    predecessor = version = None
    intent = raw.get("supersedes")
    if intent is not None:
        if not isinstance(intent, str):
            raise ValueError("supersedes must be an id@version")
        predecessor, version = split_reference(intent)
        if validate_doc_id(predecessor) or not version or not is_version(version):
            raise ValueError("supersedes must be an id@version")
        if predecessor == doc_id:
            raise ValueError("supersedes cannot name the document itself")
    return Links(status, successor, predecessor, version, explicit_id), raw, node, body


def published_successor(old_path: Path, successor_id: str, *, replay: bool = False) -> Doc:
    if validate_doc_id(successor_id) or old_path.stem == successor_id:
        raise ValueError("superseded_by must name a different valid document")
    store = load_store(old_path.parent)
    by_id = {doc.id: doc for doc in store.docs}

    def unique(doc_id: str) -> Doc:
        if doc_id in store.duplicate_ids:
            raise ValueError(f"duplicate id {doc_id!r}")
        doc = by_id.get(doc_id)
        if not doc or doc.path.name != f"{doc_id}.md":
            raise ValueError(f"sessions/{doc_id}.md is missing, unreadable or has a different id")
        return doc

    def read_links(doc: Doc) -> Links:
        try:
            return parse_links(confined.read_utf8(doc.path, confined.SESSION_DEPTH), doc.id)
        except (OSError, yaml.YAMLError, ValueError) as exc:
            raise ValueError(f"cannot verify replacement fields for {doc.id!r}: {exc}") from exc

    old = unique(old_path.stem)
    predecessor = read_links(old).predecessor
    if predecessor:
        prior = read_links(unique(predecessor))
        if not prior.explicit_id or prior.status != "superseded" or prior.successor != old.id:
            raise ValueError(f"finish the pending replacement of {predecessor!r} by {old.id!r} first")
    previous = old.id
    seen = {previous}
    while successor_id not in seen:
        seen.add(successor_id)
        doc = unique(successor_id)
        fields = read_links(doc)
        if not fields.explicit_id or not doc.body.strip():
            raise ValueError(f"successor {doc.id!r} needs an explicit id and a non-empty body")
        if fields.predecessor and fields.predecessor != previous:
            raise ValueError(f"successor {doc.id!r} declares a different predecessor")
        if fields.status == doc.status == "active" and not fields.successor:
            return doc
        if not replay or fields.status != "superseded" or not fields.successor:
            raise ValueError(f"publish {doc.id!r} first with status: active and no superseded_by")
        previous, successor_id = doc.id, fields.successor
    raise ValueError("cycle in superseded_by chain")
