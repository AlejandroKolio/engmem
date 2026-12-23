import json
from datetime import datetime, timezone
from unittest.mock import Mock

import pytest

from support import fs
from support.docs import fixture_docs
from support.platform import requires_permission_enforcement

import engmem.telemetry as telemetry
from engmem import __version__
from engmem.output import SCOPE_NAME_DISPLAY_MAX, RoleHit
from engmem.scoring import Scope, search, search_with_role_sections
from engmem.spine import load_store
from engmem.telemetry import (
    QUERY_RECORD_MAX,
    SCOPE_NAMES_RECORD_MAX,
    estimate_tokens,
    log_role_search,
    log_search,
    read_session_rows,
    scope_row,
    summarize,
)


def test_log_search_appends_one_json_line_with_expected_schema(tmp_path):
    jsonl_path = tmp_path / "telemetry.jsonl"
    docs = fixture_docs()
    outcome = search(docs, "1000001")

    error = log_search(jsonl_path, query="1000001", n_docs=len(docs), outcome=outcome)

    assert error is None, "a successful write reports no failure reason"
    lines = jsonl_path.read_text().strip().splitlines()
    assert len(lines) == 1

    record = json.loads(lines[0])
    assert record["query"] == "1000001"
    assert record["n_docs"] == len(docs)
    assert record["result"] == "hit"
    assert isinstance(record["hits"], list)
    assert record["hits"][0]["id"] == "1000001-response-cache"
    assert "score" in record["hits"][0]
    assert "ts" in record


@pytest.mark.parametrize(
    "query, expected_result, expect_empty_hits",
    [
        pytest.param("nonexistent-term-xyz", "miss", True, id="miss"),
        pytest.param("MQ", "ambiguous", False, id="ambiguous"),
    ],
)
def test_log_search_records_the_result_label(tmp_path, query, expected_result, expect_empty_hits):
    jsonl_path = tmp_path / "telemetry.jsonl"
    docs = fixture_docs()
    outcome = search(docs, query)

    log_search(jsonl_path, query=query, n_docs=len(docs), outcome=outcome)

    record = json.loads(jsonl_path.read_text().strip())
    assert record["result"] == expected_result
    if expect_empty_hits:
        assert record["hits"] == []


def test_log_search_counts_superseded_redirect_as_hit(tmp_path):
    """A surfaced redirect did return prior context, so logging it as a miss would understate
    hit rate at Gate 1."""
    doc_dir = tmp_path / "sessions"
    doc_dir.mkdir()
    (doc_dir / "old-doc.md").write_text("""---
id: old-doc
title: Old Doc
date: 2026-05-01
task_date: 2026-05-01
status: superseded
superseded_by: new-doc
backfilled: false
tags: []
entities: [UniqueThing]
related: []
covers_files: []
verified_at_commit: abc
capture_minutes: 1
---

## Cold-start primer

Old.
""")

    docs = load_store(doc_dir).docs
    outcome = search(docs, "UniqueThing")
    assert outcome.hits == []
    assert outcome.superseded_notes

    jsonl_path = tmp_path / "telemetry.jsonl"
    log_search(jsonl_path, query="UniqueThing", n_docs=len(docs), outcome=outcome)

    record = json.loads(jsonl_path.read_text().strip())
    assert record["result"] == "hit"


def test_log_search_appends_without_truncating_prior_lines(tmp_path):
    jsonl_path = tmp_path / "telemetry.jsonl"
    docs = fixture_docs()
    outcome = search(docs, "1000001")

    log_search(jsonl_path, query="1000001", n_docs=len(docs), outcome=outcome)
    log_search(jsonl_path, query="1000001", n_docs=len(docs), outcome=outcome)

    lines = jsonl_path.read_text().strip().splitlines()
    assert len(lines) == 2


def test_log_search_reports_failure_instead_of_raising_when_path_is_a_directory(tmp_path):
    """A write failure must come back as a value, not abort a search that already printed a
    correct answer."""
    jsonl_path = tmp_path / "telemetry.jsonl"
    jsonl_path.mkdir()
    docs = fixture_docs()
    outcome = search(docs, "1000001")

    error = log_search(jsonl_path, query="1000001", n_docs=len(docs), outcome=outcome)

    assert isinstance(error, OSError) and str(error), "must return the failure, not None"


# ---------------------------------------------------------------------------
# session_id + surfaced — the Gate 1 join key and its scope
# ---------------------------------------------------------------------------


LOG_SEARCH_PASSTHROUGH_CASES = [
    # session_id: an unattributed row and a row written before the field existed must stay
    # distinguishable at review time, so absence is an explicit null, not an omitted key
    pytest.param(
        {"session_id": "20260823-cache-ttl"},
        "session_id",
        "20260823-cache-ttl",
        id="session-id-given",
    ),
    pytest.param({}, "session_id", None, id="session-id-defaults-to-explicit-null"),
    # channel: which surface ran the search (CLI process vs MCP tool call)
    pytest.param({"channel": "mcp"}, "channel", "mcp", id="channel-given"),
    pytest.param({}, "channel", "cli", id="channel-defaults-to-cli"),
    # context_bytes: the exact UTF-8 byte count of the document-derived render the caller
    # actually receives (`render_search_results`/`render_role_search_results`/`render_no_match`'s
    # own return value), NOT the scoreboard bookkeeping line, NOT the stray-markdown-files
    # discoverability note, and NOT the telemetry failure note itself
    pytest.param({"context_bytes": 321}, "context_bytes", 321, id="context-bytes-given"),
    pytest.param({}, "context_bytes", 0, id="context-bytes-defaults-to-zero"),
]


@pytest.mark.parametrize(("kwargs", "field", "expected"), LOG_SEARCH_PASSTHROUGH_CASES)
def test_log_search_records_the_field_it_was_given(tmp_path, kwargs, field, expected):
    """Each of these is written on every row, present even when it defaults — a backward-compatible
    caller that passes none of them must still produce a row the reader can total."""
    jsonl_path = tmp_path / "telemetry.jsonl"
    docs = fixture_docs()
    outcome = search(docs, "1000001")

    log_search(jsonl_path, query="1000001", n_docs=len(docs), outcome=outcome, **kwargs)

    record = json.loads(jsonl_path.read_text().strip())
    assert field in record, "the field is written even when absent, never omitted"
    assert record[field] == expected


def test_surfaced_lists_the_documents_the_reader_was_actually_shown(tmp_path):
    jsonl_path = tmp_path / "telemetry.jsonl"
    docs = fixture_docs()
    outcome = search(docs, "1000001")

    log_search(jsonl_path, query="1000001", n_docs=len(docs), outcome=outcome)

    record = json.loads(jsonl_path.read_text().strip())
    assert record["surfaced"] == [h.doc.id for h in outcome.hits[:3]]
    assert len(record["surfaced"]) <= 3


def test_surfaced_includes_a_superseded_redirect_and_its_successor(tmp_path):
    """A redirect target reaches the agent without ever being a hit, so omitting it would make
    honest reuse look fabricated."""
    docs = fixture_docs()
    outcome = search(docs, "MazeRenderer")
    assert outcome.superseded_notes, "fixture must produce a redirect"

    jsonl_path = tmp_path / "telemetry.jsonl"
    log_search(jsonl_path, query="MazeRenderer", n_docs=len(docs), outcome=outcome)

    record = json.loads(jsonl_path.read_text().strip())
    note = outcome.superseded_notes[0]
    assert note.doc.id in record["surfaced"]
    assert note.successor.id in record["surfaced"]
    assert len(record["surfaced"]) == len(set(record["surfaced"])), "no duplicate ids"


# ---------------------------------------------------------------------------
# `log_role_search` — telemetry for role-addressed retrieval (`search --role`, the MCP
# `engmem_search_by_role` tool).
# ---------------------------------------------------------------------------


def test_log_role_search_records_the_role_and_the_role_filtered_surfaced_set(tmp_path):
    jsonl_path = tmp_path / "telemetry.jsonl"
    docs = fixture_docs()
    outcome, role_map = search_with_role_sections(docs, "1000001")
    section = role_map["1000001-response-cache"]["decisions"]
    doc = next(d for d in docs if d.id == "1000001-response-cache")
    role_hits = [RoleHit(doc=doc, score=9.9, section=section)]

    error = log_role_search(
        jsonl_path,
        query="1000001",
        role="decisions",
        n_docs=len(docs),
        role_hits=role_hits,
    )

    assert error is None
    record = json.loads(jsonl_path.read_text().strip())
    assert record["role"] == "decisions"
    assert record["query"] == "1000001"
    assert record["surfaced"] == ["1000001-response-cache"]
    assert record["hits"] == [{"id": "1000001-response-cache", "score": 9.9}]
    assert record["result"] == "hit"
    assert "session_id" in record and record["session_id"] is None


def test_log_role_search_records_miss_when_no_document_carried_the_role(tmp_path):
    jsonl_path = tmp_path / "telemetry.jsonl"

    error = log_role_search(
        jsonl_path, query="1000001", role="graph", n_docs=9, role_hits=[]
    )

    assert error is None
    record = json.loads(jsonl_path.read_text().strip())
    assert record["result"] == "miss"
    assert record["surfaced"] == []


LOG_ROLE_SEARCH_PASSTHROUGH_CASES = [
    pytest.param(
        {"session_id": "20260823-cache-ttl"},
        "session_id",
        "20260823-cache-ttl",
        id="session-id",
    ),
    pytest.param({"channel": "mcp"}, "channel", "mcp", id="channel"),
    pytest.param({}, "channel", "cli", id="channel-defaults-to-cli"),
    pytest.param({"context_bytes": 55}, "context_bytes", 55, id="context-bytes"),
    pytest.param({}, "context_bytes", 0, id="context-bytes-defaults-to-zero"),
]


@pytest.mark.parametrize(("kwargs", "field", "expected"), LOG_ROLE_SEARCH_PASSTHROUGH_CASES)
def test_log_role_search_records_the_field_it_was_given(tmp_path, kwargs, field, expected):
    """The role reader joins on the same fields the word-ranking one does, so a role search must
    carry them too, defaults included — the table is deliberately symmetrical with
    `LOG_SEARCH_PASSTHROUGH_CASES`, so the two writers cannot drift apart."""
    jsonl_path = tmp_path / "telemetry.jsonl"

    log_role_search(
        jsonl_path, query="1000001", role="decisions", n_docs=9, role_hits=[], **kwargs
    )

    record = json.loads(jsonl_path.read_text().strip())
    assert field in record, "the field is written even when absent, never omitted"
    assert record[field] == expected


def test_log_role_search_reports_failure_instead_of_raising(tmp_path):
    jsonl_path = tmp_path / "telemetry.jsonl"
    jsonl_path.mkdir()

    error = log_role_search(
        jsonl_path, query="1000001", role="decisions", n_docs=9, role_hits=[]
    )

    assert isinstance(error, OSError) and str(error)


# ---------------------------------------------------------------------------
# `context_tokens_estimate` — an ESTIMATE, not a measurement (exact tokenisation needs the calling
# model's own tokeniser, which would be a network call this codebase never makes).
# ---------------------------------------------------------------------------


TOKEN_ESTIMATE_CASES = [
    pytest.param({"context_bytes": 700}, 700, id="given"),
    pytest.param({}, 0, id="defaults-to-zero-bytes"),
]


@pytest.mark.parametrize(("context_bytes_kwargs", "expected_bytes"), TOKEN_ESTIMATE_CASES)
def test_log_search_records_a_token_estimate_derived_from_context_bytes(
    tmp_path, context_bytes_kwargs, expected_bytes
):
    jsonl_path = tmp_path / "telemetry.jsonl"
    docs = fixture_docs()
    outcome = search(docs, "1000001")

    log_search(
        jsonl_path, query="1000001", n_docs=len(docs), outcome=outcome, **context_bytes_kwargs
    )

    record = json.loads(jsonl_path.read_text().strip())
    assert record["context_tokens_estimate"] == estimate_tokens(expected_bytes)
    assert (record["context_tokens_estimate"] > 0) == (expected_bytes > 0), (
        "a nonzero render must estimate at least one token, and an empty one exactly zero"
    )


ESTIMATE_TOKENS_CASES = [
    pytest.param(0, lambda tokens: tokens == 0, id="zero-bytes-is-zero-tokens"),
    # ceil, not floor: any nonzero byte count estimates at least one token
    pytest.param(1, lambda tokens: tokens == 1, id="one-byte-rounds-up"),
    pytest.param(
        -5, lambda tokens: tokens == 0, id="a-negative-byte-count-is-never-negative-tokens"
    ),
    # this corpus tokenises denser than the ~4-characters-per-token prose rule, so the ratio
    # must estimate more, not fewer
    pytest.param(1000, lambda tokens: tokens > 1000 // 4, id="denser-than-the-prose-rule"),
]


@pytest.mark.parametrize(("byte_count", "holds"), ESTIMATE_TOKENS_CASES)
def test_estimate_tokens(byte_count, holds):
    tokens = estimate_tokens(byte_count)

    assert holds(tokens), f"estimate_tokens({byte_count}) == {tokens}"


# ---------------------------------------------------------------------------
# `summarize` — the reading surface's data source: aggregate totals, split by channel, from a
# `telemetry.jsonl` file.
# ---------------------------------------------------------------------------


def test_summarize_missing_file_reports_zero_rows(tmp_path):
    result = summarize(tmp_path / "telemetry.jsonl")

    assert result.total == 0
    assert result.by_channel == []


def test_summarize_splits_totals_by_channel(tmp_path):
    jsonl_path = tmp_path / "telemetry.jsonl"
    docs = fixture_docs()
    log_search(
        jsonl_path, query="1000001", n_docs=len(docs), outcome=search(docs, "1000001"),
        channel="cli", context_bytes=100,
    )
    log_search(
        jsonl_path, query="1000001", n_docs=len(docs), outcome=search(docs, "1000001"),
        channel="mcp", context_bytes=200,
    )
    log_search(
        jsonl_path, query="nonexistent-term-xyz", n_docs=len(docs),
        outcome=search(docs, "nonexistent-term-xyz"), channel="mcp", context_bytes=10,
    )

    result = summarize(jsonl_path)

    assert result.total == 3
    by_name = {c.channel: c for c in result.by_channel}
    assert by_name["cli"].total == 1
    assert by_name["cli"].hits == 1
    assert by_name["cli"].context_bytes == 100
    assert by_name["mcp"].total == 2
    assert by_name["mcp"].hits == 1
    assert by_name["mcp"].misses == 1
    assert by_name["mcp"].context_bytes == 210
    assert result.overall.total == 3
    assert result.overall.hits == 2
    assert result.overall.misses == 1
    assert result.overall.context_bytes == 310


MALFORMED_ROW_CASES = [
    # not JSON at all: a half-written append, or a line another tool put there
    pytest.param("not valid json at all", id="not-json"),
    # a field of the wrong type: `int()` raised out of `summarize` and the CLI reported the
    # whole *file* as unreadable, on the strength of one row
    pytest.param('{"result": "hit", "channel": "cli", "context_bytes": "oops"}', id="text-count"),
    pytest.param('{"result": "hit", "channel": "cli", "context_bytes": [1, 2]}', id="list-count"),
    pytest.param('{"result": "hit", "channel": "cli", "context_bytes": Infinity}', id="infinite"),
    # valid JSON that is not an object: `.get` raised AttributeError, out of every handler
    pytest.param("123", id="bare-number"),
    pytest.param("[1, 2]", id="bare-list"),
    pytest.param("null", id="bare-null"),
    # a non-string channel made the by-channel sort compare an int with a str
    pytest.param('{"result": "hit", "channel": 123}', id="non-string-channel"),
]


@pytest.mark.parametrize("malformed_line", MALFORMED_ROW_CASES)
def test_summarize_counts_a_malformed_row_as_unreadable_and_keeps_the_rest(
    tmp_path, malformed_line
):
    """One truncated or half-written append must not cost the reader the whole history, and must
    never raise out of the reader."""
    jsonl_path = tmp_path / "telemetry.jsonl"
    docs = fixture_docs()
    log_search(
        jsonl_path, query="1000001", n_docs=len(docs), outcome=search(docs, "1000001"),
        channel="cli", context_bytes=100,
    )
    with open(jsonl_path, "a", encoding="utf-8") as f:
        f.write(malformed_line + "\n")

    result = summarize(jsonl_path)

    assert result.unreadable == 1
    assert result.total == 1, "the good row is still totalled"
    assert result.overall.context_bytes == 100, "no partial count from the bad row"
    assert {c.channel for c in result.by_channel} == {"cli"}


def test_summarize_treats_a_missing_channel_field_as_unknown(tmp_path):
    """A row written before this field existed must stay visible rather than vanish or crash the
    reader."""
    jsonl_path = tmp_path / "telemetry.jsonl"
    with open(jsonl_path, "w", encoding="utf-8") as f:
        f.write(json.dumps({"query": "x", "result": "hit"}) + "\n")

    result = summarize(jsonl_path)

    assert result.total == 1
    by_name = {c.channel: c for c in result.by_channel}
    assert by_name["unknown"].total == 1


# ---------------------------------------------------------------------------
# `read_session_rows` -- a second reader over the same file, for the field `_Row`/`summarize`
# never carry: `session_id`. gate1_audit.py's completeness join, not `engmem telemetry`'s output
# (which stays exactly what `summarize()` already produced -- see contracts/gate1.md).
# ---------------------------------------------------------------------------


def test_read_session_rows_missing_file_reads_as_zero_rows(tmp_path):
    assert read_session_rows(tmp_path / "telemetry.jsonl") == []


def test_read_session_rows_reads_a_row_with_a_session_id(tmp_path):
    jsonl_path = tmp_path / "telemetry.jsonl"
    docs = fixture_docs()
    log_search(
        jsonl_path, query="1000001", n_docs=len(docs), outcome=search(docs, "1000001"),
        session_id="20260823-cache-ttl",
    )

    rows = read_session_rows(jsonl_path)

    assert len(rows) == 1
    assert rows[0].session_id == "20260823-cache-ttl"
    assert rows[0].ts is not None


UNUSABLE_SESSION_ID_CASES = [
    pytest.param(None, id="explicit-null"),
    pytest.param("", id="blank"),
    pytest.param("   ", id="whitespace-only"),
    # a wrong JSON type must not crash the reader -- one row's defect, not the file's
    pytest.param(12345, id="non-string"),
]


@pytest.mark.parametrize("session_id", UNUSABLE_SESSION_ID_CASES)
def test_read_session_rows_skips_a_row_with_no_usable_session_id(tmp_path, session_id):
    """Blank/whitespace-only mirrors `log_search`'s own write-side rule: absent, not a value."""
    jsonl_path = tmp_path / "telemetry.jsonl"
    with open(jsonl_path, "w", encoding="utf-8") as f:
        f.write(
            json.dumps({"session_id": session_id, "ts": "2026-08-15T12:00:00+00:00"}) + "\n"
        )

    assert read_session_rows(jsonl_path) == []


@pytest.mark.parametrize("malformed_line", MALFORMED_ROW_CASES)
def test_read_session_rows_skips_malformed_lines_without_raising(tmp_path, malformed_line):
    jsonl_path = tmp_path / "telemetry.jsonl"
    docs = fixture_docs()
    log_search(
        jsonl_path, query="1000001", n_docs=len(docs), outcome=search(docs, "1000001"),
        session_id="good-session",
    )
    with open(jsonl_path, "a", encoding="utf-8") as f:
        f.write(malformed_line + "\n")

    rows = read_session_rows(jsonl_path)

    assert len(rows) == 1, "the one good row is still read"
    assert rows[0].session_id == "good-session"


def test_read_session_rows_ts_is_none_when_missing_or_unparseable(tmp_path):
    jsonl_path = tmp_path / "telemetry.jsonl"
    with open(jsonl_path, "w", encoding="utf-8") as f:
        f.write(json.dumps({"session_id": "a"}) + "\n")
        f.write(json.dumps({"session_id": "b", "ts": "not-a-timestamp"}) + "\n")

    rows = read_session_rows(jsonl_path)

    assert {r.session_id: r.ts for r in rows} == {"a": None, "b": None}


def test_read_session_rows_normalizes_a_naive_ts_to_utc(tmp_path):
    """Every row this project writes calls `datetime.now(timezone.utc).isoformat()`; a naive
    value predates that convention and is read as UTC rather than left incomparable against an
    aware `--since` bound."""
    jsonl_path = tmp_path / "telemetry.jsonl"
    with open(jsonl_path, "w", encoding="utf-8") as f:
        f.write(json.dumps({"session_id": "a", "ts": "2026-08-15T12:00:00"}) + "\n")

    row = read_session_rows(jsonl_path)[0]

    assert row.ts is not None
    assert row.ts.tzinfo is not None
    assert row.ts.utcoffset() == timezone.utc.utcoffset(None)


@requires_permission_enforcement
def test_read_session_rows_raises_on_a_file_that_cannot_be_read(tmp_path):
    """Matches `summarize()`'s own distinction: missing is zero rows, unreadable is not."""
    jsonl_path = tmp_path / "telemetry.jsonl"
    jsonl_path.write_text('{"session_id": "a"}\n', encoding="utf-8")
    with fs.without_access(jsonl_path, restore_mode=0o644):
        with pytest.raises(OSError):
            read_session_rows(jsonl_path)


# ---------------------------------------------------------------------------
# One call cannot write an unbounded row: `query` and the scope's names are capped, and a capped
# row says so (ENGMEM-SPEC.md §5, search step 6c).
# ---------------------------------------------------------------------------


class _FixedClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def _write(jsonl_path, *, role=None, query="nothing-matches-xyz", names=("svc-a", "svc-b"),
           session_id="sess-1"):
    scope = scope_row(Scope(repos=tuple(names)), 3) if names else None
    common = dict(query=query, n_docs=7, session_id=session_id, channel="mcp",
                  context_bytes=42, scope=scope)
    if role is None:
        docs = fixture_docs()
        log_search(jsonl_path, outcome=search(docs, query), **common)
    else:
        log_role_search(jsonl_path, role=role, role_hits=[], **common)
    return jsonl_path.read_text(encoding="utf-8")


ORDINARY_ROWS = [
    pytest.param(None, (
        '{"ts": "2026-01-02T03:04:05+00:00", "engmem_version": "' + __version__ + '", '
        '"query": "nothing-matches-xyz", '
        '"session_id": "sess-1", "channel": "mcp", "n_docs": 7, "hits": [], "surfaced": [], '
        '"result": "miss", "context_bytes": 42, "context_tokens_estimate": 12, '
        '"scope": {"repos": ["svc-a", "svc-b"], "n_searched": 3}}\n'
    ), id="search"),
    pytest.param("decisions", (
        '{"ts": "2026-01-02T03:04:05+00:00", "engmem_version": "' + __version__ + '", '
        '"query": "nothing-matches-xyz", '
        '"role": "decisions", "session_id": "sess-1", "channel": "mcp", "n_docs": 7, '
        '"hits": [], "surfaced": [], "result": "miss", "context_bytes": 42, '
        '"context_tokens_estimate": 12, "scope": {"repos": ["svc-a", "svc-b"], '
        '"n_searched": 3}}\n'
    ), id="role"),
]


@pytest.mark.parametrize("role, expected", ORDINARY_ROWS)
def test_an_ordinary_row_is_written_byte_for_byte_as_before_the_caps(
    tmp_path, monkeypatch, role, expected
):
    monkeypatch.setattr(telemetry, "datetime", _FixedClock)

    assert _write(tmp_path / "t.jsonl", role=role) == expected


@pytest.mark.parametrize("role", [None, "decisions"])
def test_a_row_exactly_at_every_cap_is_recorded_whole(tmp_path, role):
    query = "q" * QUERY_RECORD_MAX
    names = [f"{n:02d}" + "r" * (SCOPE_NAME_DISPLAY_MAX - 2) for n in range(SCOPE_NAMES_RECORD_MAX)]

    record = json.loads(_write(tmp_path / "t.jsonl", role=role, query=query, names=names))

    assert record["query"] == query
    assert record["scope"] == {"repos": names, "n_searched": 3}
    assert "query_truncated" not in record


@pytest.mark.parametrize("role", [None, "decisions"])
def test_a_query_past_the_cap_is_cut_and_marked(tmp_path, role):
    query = "q" * (QUERY_RECORD_MAX - 1) + "XYZ"

    record = json.loads(_write(tmp_path / "t.jsonl", role=role, query=query))

    assert record["query"] == query[:QUERY_RECORD_MAX]
    assert record["query_truncated"] is True
    keys = list(record)
    assert keys[keys.index("query") + 1] == "query_truncated", "the mark sits next to the field"


@pytest.mark.parametrize("names, recorded", [
    pytest.param([f"name-{n}" for n in range(SCOPE_NAMES_RECORD_MAX + 7)],
                 [f"name-{n}" for n in range(SCOPE_NAMES_RECORD_MAX)], id="too-many-names"),
    pytest.param(["svc-a", "x" * (SCOPE_NAME_DISPLAY_MAX + 1)],
                 ["svc-a", "x" * SCOPE_NAME_DISPLAY_MAX], id="one-name-too-long"),
])
def test_scope_names_past_the_caps_are_cut_and_counted(names, recorded):
    row = scope_row(Scope(repos=tuple(names)), 3)

    assert row == {"repos": recorded, "n_searched": 3, "repos_truncated": True,
                   "repos_total": len(names)}


def test_a_capped_row_still_reads_everywhere(tmp_path):
    jsonl_path = tmp_path / "t.jsonl"
    names = [f"name-{n}" for n in range(SCOPE_NAMES_RECORD_MAX * 4)]
    _write(jsonl_path, query="q" * (QUERY_RECORD_MAX * 5), names=names, session_id="sess-9")
    _write(jsonl_path)

    summary = summarize(jsonl_path)
    assert (summary.total, summary.unreadable, summary.overall.context_bytes) == (2, 0, 84)
    assert [row.session_id for row in read_session_rows(jsonl_path)] == ["sess-9", "sess-1"]
    first = json.loads(jsonl_path.read_text(encoding="utf-8").splitlines()[0])
    assert (first["session_id"], first["context_bytes"]) == ("sess-9", 42)


@pytest.mark.parametrize("role", [None, "decisions"])
def test_search_writers_return_the_original_io_error(tmp_path, monkeypatch, role):
    denied = PermissionError(13, "Permission denied")
    append = Mock(side_effect=denied)
    monkeypatch.setattr(telemetry.confined, "append_line", append)
    path = tmp_path / "telemetry.jsonl"
    docs = fixture_docs()
    common = dict(query="1000001", n_docs=len(docs), exact=True)
    if role is None:
        error = log_search(path, outcome=search(docs, "1000001", exact=True), **common)
    else:
        error = log_role_search(path, role=role, role_hits=[], **common)
    assert error is denied
    assert append.call_count == 1
    assert json.loads(append.call_args.args[2])["exact"] is True
