"""The search log keeps what a search found and for which session, never what was typed (B20)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from support import rpc

from engmem import telemetry
from engmem.cli import main
from engmem.telemetry import read_session_rows

NOTE = "20260101-widget-cache"
LONGER = f"{NOTE}-old"
PHRASE = "WidgetCache acquisition-of-Northwind"
TYPED = ("Northwind", "acquisition", PHRASE)


def _note(store: Path, doc_id: str) -> None:
    (store / "sessions").mkdir(exist_ok=True)
    (store / "sessions" / f"{doc_id}.md").write_text(
        f"---\nid: {doc_id}\ntitle: Cache\ndate: 2026-01-01\nstatus: active\ntags: []\n"
        "entities: [WidgetCache]\nrelated: []\n---\n\n## Cold-start primer\n\nWidgetCache.\n\n"
        "## Decision Log\n\nDecision: WidgetCache evicts nightly.\n",
        encoding="utf-8",
    )


@pytest.fixture
def store(tmp_path):
    _note(tmp_path, NOTE)
    return tmp_path


def _search(store, channel, query, session=None, *, exact=False, role=None):
    if channel == "cli":
        flags = ["--exact"] * exact + (["--role", role] if role else [])
        flags += ["--session", session] if session else []
        assert main(["search", query, "--store", str(store), *flags]) == 0
        return
    args = {"query": query, **({"exact": True} if exact else {}), **({"role": role} if role else {}),
            **({"session_id": session} if session else {})}
    name = "engmem_search_by_role" if role else "engmem_search"
    result, is_error = rpc.call(store, name=name, arguments=args)
    assert not is_error, result


@pytest.mark.parametrize("role", [None, "decisions"])
@pytest.mark.parametrize("exact", [False, True])
@pytest.mark.parametrize("channel", ["cli", "mcp"])
def test_no_file_the_search_writes_holds_the_typed_phrase(store, channel, exact, role, capsys):
    before = set(store.rglob("*"))
    _search(store, channel, PHRASE, "20260202-task", exact=exact, role=role)

    written = [p for p in store.rglob("*") if p.is_file() and p not in before]
    assert store / "telemetry.jsonl" in written
    for path in written:
        text = path.read_text(encoding="utf-8")
        assert not [word for word in TYPED if word in text], path
    (row,) = rpc.telemetry_lines(store)
    assert "query" not in row and "query_truncated" not in row
    assert (row["session_id"], row["channel"]) == ("20260202-task", channel)
    assert row["result"] == ("miss" if exact else "hit")


@pytest.mark.parametrize("role", [None, "decisions"])
@pytest.mark.parametrize("channel", ["cli", "mcp"])
@pytest.mark.parametrize("query, named", [
    pytest.param(NOTE, [NOTE], id="id"),
    pytest.param(f"check {NOTE.upper()}, WidgetCache", [NOTE], id="amid-words"),
    pytest.param("x " * 1000 + f"WidgetCache {NOTE}", [NOTE], id="far-into-a-long-query"),
    pytest.param("WidgetCache", [], id="words-only"),
    pytest.param(f"WidgetCache {LONGER}", [], id="longer-id"),
    pytest.param(f"WidgetCache my-{NOTE}", [], id="longer-id-that-ends-with-it"),
    pytest.param("WidgetCache 20260303-absent", [], id="id-not-shown"),
])
def test_a_row_says_which_shown_records_the_query_named(store, channel, role, query, named, capsys):
    _search(store, channel, query, "20260202-task", role=role)

    (row,) = rpc.telemetry_lines(store)
    assert row["surfaced"] == [NOTE]
    assert row["named"] == named
    (session,) = read_session_rows(store / "telemetry.jsonl")
    assert session.named == tuple(named)


def test_only_the_named_one_of_several_shown_records_is_marked(store, capsys):
    _note(store, LONGER)
    _search(store, "cli", LONGER)

    (row,) = rpc.telemetry_lines(store)
    assert set(row["surfaced"]) == {NOTE, LONGER}
    assert row["named"] == [LONGER]


def test_an_older_row_is_left_as_it_was_and_still_read(store, capsys):
    log = store / "telemetry.jsonl"
    old = json.dumps({
        "ts": "2026-10-11T09:00:00+00:00", "query": f"check {NOTE}", "session_id": "20260202-task",
        "surfaced": [NOTE, "20260101-widget"],
    }) + "\n"
    log.write_text(old, encoding="utf-8")

    _search(store, "cli", PHRASE)

    assert log.read_text(encoding="utf-8").startswith(old)
    (row,) = read_session_rows(log)
    assert row.named == (NOTE,)


@pytest.mark.parametrize("fields, named", [
    pytest.param({"named": [NOTE, "20260303-absent"]}, (NOTE,), id="only-what-was-shown"),
    pytest.param({"query": NOTE, "query_truncated": True}, (), id="cut-at-id"),
    pytest.param({"query": NOTE + " ", "query_truncated": True}, (NOTE,), id="cut-after-space"),
    pytest.param({"query": f"{NOTE} {NOTE}", "query_truncated": True}, (NOTE,), id="earlier-whole-id"),
    pytest.param({}, (), id="no-evidence"),
    pytest.param({"named": NOTE}, (), id="not-a-list"),
    pytest.param({"named": [7, None]}, (), id="not-strings"),
    pytest.param({"named": [], "query": NOTE}, (), id="the-recorded-field-decides"),
    pytest.param({"query": 7}, (), id="query-of-another-type"),
])
def test_a_row_without_proof_names_nothing(tmp_path, fields, named):
    log = tmp_path / "telemetry.jsonl"
    log.write_text(json.dumps({"session_id": "s", "surfaced": [NOTE], **fields}) + "\n")

    (row,) = read_session_rows(log)
    assert row.named == named


@pytest.mark.parametrize("channel", ["cli", "mcp"])
def test_versions_are_kept_even_when_the_search_is_not_logged(store, channel, monkeypatch, capsys):
    monkeypatch.setattr(
        telemetry.confined, "append_line", lambda *a, **k: (_ for _ in ()).throw(OSError("full"))
    )
    _search(store, channel, PHRASE)

    assert not (store / "telemetry.jsonl").exists()
    (copy,) = (store / "versions" / NOTE).glob("*.md")
    assert copy.read_bytes() == (store / "sessions" / f"{NOTE}.md").read_bytes()
