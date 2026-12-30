"""Records one JSONL row per search and summarizes them for Gate 1 review."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from engmem import __version__, confined
from engmem.output import SCOPE_NAME_DISPLAY_MAX, Selection, _selected, only_weak_shown, surfaced_ids
from engmem.scoring import Scope, SearchOutcome


def _result_label(outcome: SearchOutcome) -> str:
    if outcome.ambiguous:
        return "ambiguous"
    # a superseded redirect surfaced prior context too, so it counts as a hit
    if outcome.hits or outcome.superseded_notes:
        return "hit"
    return "miss"


DEFAULT_CHANNEL = "cli"

# bytes/token used by estimate_tokens(); see ENGMEM-SPEC.md §5 point 6a for calibration
BYTES_PER_TOKEN_ESTIMATE = 3.5


def estimate_tokens(byte_count: int) -> int:
    # ceil, not floor: a nonzero byte count must never round down to a zero-token estimate
    if byte_count <= 0:
        return 0
    return math.ceil(byte_count / BYTES_PER_TOKEN_ESTIMATE)


# the scope's names are capped, and a capped row says so; `session_id` is kept whole as the
# attribution key (ENGMEM-SPEC.md §5, 6c)
SCOPE_NAMES_RECORD_MAX = 50
SCOPE_NAME_RECORD_MAX = SCOPE_NAME_DISPLAY_MAX


def _named_ids(query: str, shown: Iterable[str], *, truncated: bool = False) -> list[str]:
    """The `shown` ids that `query` holds whole: a longer id that starts or ends with one is not
    it. All the row keeps of what was typed (contracts/output.md, "The row never holds the
    typed text")."""
    text = query.casefold()
    end = r"(?=[^a-z0-9-])" if truncated else r"(?![a-z0-9-])"
    return [
        doc_id for doc_id in shown
        if re.search(rf"(?<![a-z0-9-]){re.escape(doc_id.casefold())}{end}", text)
    ]


def _weak_only_field(weak_only: bool) -> dict:
    """`weak_only` only when true, so an ordinary row keeps the keys of one before US-14; its
    `context_bytes` still grows when a weak candidate is shown (contracts/output.md)."""
    return {"weak_only": True} if weak_only else {}


def _repos_fields(names: tuple[str, ...], n_searched: int) -> dict:
    """The names as recorded, plus `repos_truncated` and `repos_total` only when any was cut or
    dropped."""
    recorded = [name[:SCOPE_NAME_RECORD_MAX] for name in names[:SCOPE_NAMES_RECORD_MAX]]
    fields = {"repos": recorded, "n_searched": n_searched}
    if recorded != list(names):
        fields.update(repos_truncated=True, repos_total=len(names))
    return fields


def scope_row(scope: Scope | None, n_searched: int) -> dict | None:
    """The row's `scope`: `None` for the whole store searched without a flag (ENGMEM-SPEC.md
    §5, 6b)."""
    if scope is None:
        return None
    if scope.unscoped:
        return {"unscoped": True, "n_searched": n_searched}
    if scope.all_repos:
        return {"all_repos": True, "n_searched": n_searched}
    fields = _repos_fields(scope.repos, n_searched)
    if scope.strict_repo:
        fields["strict_repo"] = True
    return fields


UNATTRIBUTED_CLI_NOTE = "note: unattributed search — pass --session <draft-id>"
UNATTRIBUTED_MCP_NOTE = "note: unattributed search — pass session_id <draft-id>"


def log_search(
    jsonl_path: Path,
    *,
    query: str,
    n_docs: int,
    outcome: SearchOutcome,
    selection: Selection | None = None,
    session_id: str | None = None,
    channel: str = DEFAULT_CHANNEL,
    context_bytes: int = 0,
    scope: dict | None = None,
    exact: bool = False,
) -> OSError | None:
    """Appends one JSON line, returning the failure rather than raising."""
    if selection is None:
        selection = _selected(outcome)
    record = _search_record(exact, session_id, channel, n_docs)
    surfaced = surfaced_ids(outcome, selection=selection)
    record.update({
        "hits": [{"id": h.doc.id, "score": h.score} for h in outcome.hits],
        "surfaced": surfaced,
        "named": _named_ids(query, surfaced),
        "result": _result_label(outcome),
        **_weak_only_field(only_weak_shown(selection)),
    })
    return _append_search(jsonl_path, record, context_bytes, scope)


def log_role_search(
    jsonl_path: Path,
    *,
    query: str,
    role: str,
    n_docs: int,
    role_hits: list,
    session_id: str | None = None,
    channel: str = DEFAULT_CHANNEL,
    context_bytes: int = 0,
    scope: dict | None = None,
    exact: bool = False,
) -> OSError | None:
    """`log_search` for a role search, reporting role-filtered hits rather than the word ranking."""
    record = _search_record(exact, session_id, channel, n_docs, role)
    surfaced = [rh.doc.id for rh in role_hits]
    record.update({
        "hits": [{"id": rh.doc.id, "score": rh.score} for rh in role_hits],
        "surfaced": surfaced,
        "named": _named_ids(query, surfaced),
        "result": "hit" if role_hits else "miss",
        **_weak_only_field(bool(role_hits) and all(rh.weak for rh in role_hits)),
    })
    return _append_search(jsonl_path, record, context_bytes, scope)


def _search_record(
    exact: bool, session_id: str | None, channel: str, n_docs: int,
    role: str | None = None,
) -> dict:
    return {
        "ts": datetime.now(timezone.utc).isoformat(),
        "engmem_version": __version__,
        **({"exact": True} if exact else {}),
        **({"role": role} if role is not None else {}),
        "session_id": session_id,
        "channel": channel,
        "n_docs": n_docs,
    }


def _append_search(
    jsonl_path: Path, record: dict, context_bytes: int, scope: dict | None
) -> OSError | None:
    record["context_bytes"] = context_bytes
    record["context_tokens_estimate"] = estimate_tokens(context_bytes)
    record["scope"] = scope
    try:
        jsonl_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        confined.append_line(jsonl_path, confined.LOG_DEPTH, json.dumps(record).encode("utf-8"))
    except OSError as exc:
        return exc
    return None


@dataclass
class ChannelTotals:
    channel: str
    total: int = 0
    hits: int = 0
    misses: int = 0
    ambiguous: int = 0
    # hits whose row says only weak candidates were shown; inside `hits`, not beside it
    weak_only: int = 0
    context_bytes: int = 0
    context_tokens_estimate: int = 0


@dataclass
class TelemetrySummary:
    total: int
    unreadable: int
    by_channel: list[ChannelTotals] = field(default_factory=list)
    overall: ChannelTotals = field(default_factory=lambda: ChannelTotals(channel="overall"))


@dataclass(frozen=True)
class _Row:
    """One log line reduced to the fields the summary totals, each already the right type."""

    channel: str
    result: object
    context_bytes: int
    context_tokens_estimate: int
    weak_only: bool


def _load_json_object(line: str) -> dict | None:
    """One line, decoded and shape-checked — shared by `_read_row` and `read_session_rows`,
    the two readers over the same file (contracts/gate1.md, "A second reader, not a wider
    `_Row`"). `None` covers both a decode failure and valid JSON that is not an object."""
    try:
        record = json.loads(line)
    except (ValueError, RecursionError):
        # `JSONDecodeError` is only the commonest of these: a number with more digits than
        # CPython will convert raises a plain `ValueError`, and deep nesting a `RecursionError`,
        # both from inside the decoder — one row's defect either way, not the file's
        return None
    if not isinstance(record, dict):
        # valid JSON, but `123` / `[1, 2]` / `null` is not a telemetry row
        return None
    return record


def _read_row(line: str) -> _Row | None:
    """The row this line contributes, or `None` when its shape is not one this reader can total —
    every rejection here is counted as `unreadable`, never raised at the caller."""
    record = _load_json_object(line)
    if record is None:
        return None
    # "unknown", not the pre-channel default "cli" — a guess would misattribute it
    channel = record.get("channel") or "unknown"
    if not isinstance(channel, str):
        return None  # a bucket key of another type makes the by-channel sort unorderable
    try:
        context_bytes = int(record.get("context_bytes") or 0)
        context_tokens_estimate = int(record.get("context_tokens_estimate") or 0)
    except (TypeError, ValueError, OverflowError):
        # a string, a list, `Infinity`: one row's bad field, not the file's
        return None
    # `is True`: a row predating the field, or carrying any other value, is not weak-only
    weak_only = record.get("weak_only") is True
    return _Row(channel, record.get("result"), context_bytes, context_tokens_estimate, weak_only)


def _accumulate(bucket: ChannelTotals, row: _Row) -> None:
    bucket.total += 1
    if row.result == "hit":
        bucket.hits += 1
        bucket.weak_only += row.weak_only
    elif row.result == "ambiguous":
        bucket.ambiguous += 1
    else:
        bucket.misses += 1  # covers "miss" and any value from a row shape this reader predates
    bucket.context_bytes += row.context_bytes
    bucket.context_tokens_estimate += row.context_tokens_estimate


def summarize(jsonl_path: Path) -> TelemetrySummary:
    """A missing file reads as zero rows and any line this reader cannot total counts as
    `unreadable`; a file it cannot read (`OSError`) or decode (`UnicodeDecodeError`) raises."""
    overall = ChannelTotals(channel="overall")
    by_channel: dict[str, ChannelTotals] = {}
    unreadable = 0
    for raw_line in confined.read_log_lines(jsonl_path, confined.LOG_DEPTH):
        line = raw_line.strip()
        if not line:
            continue
        row = _read_row(line)
        if row is None:
            unreadable += 1
            continue
        bucket = by_channel.setdefault(row.channel, ChannelTotals(channel=row.channel))
        _accumulate(bucket, row)
        _accumulate(overall, row)

    return TelemetrySummary(
        total=overall.total,
        unreadable=unreadable,
        by_channel=sorted(by_channel.values(), key=lambda c: c.channel),
        overall=overall,
    )


# ---------------------------------------------------------------------------
# `read_session_rows` — a second reader over the same file `summarize()` reads. `_Row` was
# never widened to carry `session_id` (it totals channel/result/context only), so `summarize()`
# structurally cannot answer a per-session question. Rather than grow `_Row` and risk changing
# what `summarize()` totals or how `engmem telemetry` reads, this is an independent, additive
# reader for the one field it never touched — see contracts/gate1.md, "A second reader, not
# a wider `_Row`," for why a second reader and not a wider `_Row`.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SessionRow:
    """One telemetry row reduced to the fields `gate1_audit.py` joins on."""

    session_id: str
    # `None` when the row has no `ts`, or one this reader cannot parse — excluded from any
    # `--since` window rather than guessed into it (see `gate1_audit._parse_since`)
    ts: datetime | None
    # what the row's search showed, for the usefulness summary's finds (US-15)
    surfaced: tuple[str, ...] = ()
    weak_only: bool = False
    # the shown records its query named by id, for the handoff walkthrough (US-18)
    named: tuple[str, ...] = ()


def _parse_ts(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    # every row this project writes calls `datetime.now(timezone.utc).isoformat()`, always
    # offset-aware; a naive value here predates that convention or was hand-written for a test —
    # read as UTC rather than left incomparable against an aware `--since` bound
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def read_session_rows(jsonl_path: Path) -> list[SessionRow]:
    """Every row naming a non-blank `session_id`, for the Gate 1 audit's completeness join. A
    missing file reads as zero rows and a row this reader cannot use is silently skipped —
    matching `summarize()`'s tolerance for a bad row; a file that cannot be read or decoded
    raises, also matching `summarize()` — both readers make the same distinction on the same
    file. Blank/whitespace-only mirrors `log_search`'s own write-side rule: absent, not a value."""
    rows: list[SessionRow] = []
    for raw_line in confined.read_log_lines(jsonl_path, confined.LOG_DEPTH):
        line = raw_line.strip()
        if not line:
            continue
        record = _load_json_object(line)
        if record is None:
            continue
        session_id = record.get("session_id")
        if not isinstance(session_id, str):
            continue
        session_id = session_id.strip()
        if not session_id:
            continue
        rows.append(SessionRow(
            session_id=session_id,
            ts=_parse_ts(record.get("ts")),
            surfaced=_shown_ids(record),
            weak_only=record.get("weak_only") is True,
            named=_shown_and_named(record),
        ))
    return rows


def _shown_ids(record: dict) -> tuple[str, ...]:
    """`surfaced`, what the reader was shown; never `hits`, the ranking, which can name documents
    that were not shown. An id that is not a non-blank string is dropped, never coerced."""
    return _ids(record.get("surfaced"))


def _shown_and_named(record: dict) -> tuple[str, ...]:
    """`named`, or for a row written before that field, what its `query` names. Never an id the
    search did not show; a row with neither field names nothing."""
    shown = _shown_ids(record)
    if "named" in record:
        named = _ids(record["named"])
        return tuple(doc_id for doc_id in shown if doc_id in named)
    query = record.get("query")
    if not isinstance(query, str):
        return ()
    return tuple(_named_ids(query, shown, truncated=record.get("query_truncated") is True))


def _ids(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(c.strip() for c in value if isinstance(c, str) and c.strip())
