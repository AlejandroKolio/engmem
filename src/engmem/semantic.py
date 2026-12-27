"""One disposable snapshot per store. Only live Markdown selects entries for ranking."""

from __future__ import annotations

import hashlib
import math
import os
import struct
import tempfile
from pathlib import Path

from engmem import cache, confined, sensitive
from engmem.e5 import MODEL, TOKENIZER, Encoder, SemanticError, Vector
from engmem.output import scope_line
from engmem.scoring import Scope, ranking_corpus
from engmem.search_report import check_scope
from engmem.spine import Doc, validate_doc_id

_FORMAT = f"e5-v1/{MODEL}/{TOKENIZER}"
_ROW = struct.Struct("<32s384d")
_LIMIT = 64 * 1024**2
Index = dict[bytes, list[Vector]]


def _load(path: Path) -> Index:
    try:
        data = confined.read_bytes(path, 3, limit=_LIMIT + 1)
    except OSError:
        return {}
    rows = memoryview(data)[32:]
    if len(data) > _LIMIT or len(rows) % _ROW.size or hashlib.sha256(rows).digest() != data[:32]:
        return {}
    index: Index = {}
    for key, *vector in _ROW.iter_unpack(rows):
        if not math.isclose(math.hypot(*vector), 1, abs_tol=1e-5):
            return {}
        index.setdefault(key, []).append(tuple(vector))
    return index


def _save(path: Path, index: Index) -> bool:
    if 32 + _ROW.size * sum(map(len, index.values())) > _LIMIT:
        return False
    try:
        root = path.parent.parent
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name == "nt":
            confined.list_names(root, 1)
        with confined.directory(root, 1):
            path.parent.mkdir(mode=0o700, exist_ok=True)
        if os.name == "nt":
            confined.list_names(path.parent, 2)
        with confined.directory(path.parent, 2), tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            with tempfile.NamedTemporaryFile(dir=tmp, delete=False) as stream:
                temporary = Path(stream.name)
                digest = hashlib.sha256()
                stream.write(bytes(32))
                for key, vectors in index.items():
                    for vector in vectors:
                        row = _ROW.pack(key, *vector)
                        digest.update(row)
                        stream.write(row)
                stream.seek(0)
                stream.write(digest.digest())
            temporary.replace(path)
    except OSError:
        return False
    return True


def search(store: Path, docs: list[Doc], scope: Scope | None, query: str, directory: Path) -> str:
    scope_finding = check_scope(scope)
    finding = scope_finding or sensitive.check(query=query)
    active = [doc for doc in ranking_corpus(docs, scope) if doc.status == "active"]
    if any(validate_doc_id(doc.id) for doc in active):
        raise SemanticError("invalid document id in active records")
    encoder = Encoder(directory)
    target = encoder.query(query)
    store_key = hashlib.sha256(os.fsencode(store.resolve())).hexdigest()
    path = cache.cache_root() / "semantic" / f"{store_key}.vectors"
    previous = _load(path)
    current: Index = {}
    scores = []
    for doc in active:
        text = "\n".join([doc.title, *doc.aliases, *doc.tags, *doc.entities, doc.body]).strip() or doc.id
        key = hashlib.sha256(f"{_FORMAT}\0{text}".encode()).digest()
        vectors = current.get(key) or previous.get(key) or list(encoder.passages(text))
        current[key] = vectors
        if vectors:
            score = max(sum(a * b for a, b in zip(target, v, strict=True)) for v in vectors)
            scores.append((-score, doc.id))

    lines = []
    if scope:
        lines.append(scope_line(scope, len(active), hide_names=scope_finding is not None))
    lines.append("Semantic candidates (cosine similarity, verify with engmem read):")
    lines.extend(f"{doc_id}  {-score:.4f}" for score, doc_id in sorted(scores)[:3])
    if not scores:
        lines.append("none found")
    if current.keys() != previous.keys() and not _save(path, current):
        lines.append("warning: could not persist semantic index; results computed locally")
    if finding:
        lines.append(f"warning: {finding.warning}")
    return "\n".join(lines)
