from __future__ import annotations

import json
from unittest.mock import patch

import pytest
from support import rpc
from support.docs import ACTIVE_CONTENT, write_file

from engmem import commands, spine
from engmem.cli import main
from engmem.staging import version_of

DOC = "20260101-widget-cache"
SESSION = "20260102-task"
ROLES = ["primer", "decisions"]


@pytest.fixture
def store(tmp_path):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    write_file(sessions, f"{DOC}.md", ACTIVE_CONTENT)
    return tmp_path


def _read(store, capsys, channel, roles, reference=DOC):
    if channel == "cli":
        flags = [arg for role in roles for arg in ("--role", role)]
        code = main(["read", reference, *flags, "--session", SESSION, "--store", str(store)])
        out, err = capsys.readouterr()
        assert code in (0, 2)
        return code == 0, out.removesuffix("\n"), err
    result, error = rpc.call(store, name="engmem_read", arguments={
        "id": reference, "roles": roles, "session_id": SESSION,
    })
    return not error, rpc.text(result), capsys.readouterr().err


@pytest.mark.parametrize("channel", ["cli", "mcp"])
def test_one_pass_one_version_one_delivery(store, capsys, channel):
    for i in range(500):
        write_file(store / "sessions", f"{i:04}-item.md",
                   f"---\nid: {i:04}-item\nentities: []\n---\n\nUnrelated.\n")
    with patch.object(spine, "_read_and_parse", wraps=spine._read_and_parse) as parse:
        ok, text, err = _read(store, capsys, channel, ROLES)
    assert ok and parse.call_count == 501
    assert "entities is empty in 500 files" in err and len(err.encode()) < 128
    assert text.count("document: ") == text.count("cite as") == 1
    assert text.index("## Cold-start primer") < text.index("## Decision Log")
    assert text.count("section role: ") == 2
    assert "## Landmines" not in text and "## Pre-reg" not in text
    assert f"{DOC}@{version_of(ACTIVE_CONTENT.encode())}" in text
    assert "unattributed" not in text
    row = json.loads((store / "cost.jsonl").read_text())
    assert (row["op"], row["doc_id"], row["role"]) == ("read", DOC, "primer,decisions")
    assert (row["session_id"], row["channel"], row["bytes"]) == (SESSION, channel, len(text.encode()))


@pytest.mark.parametrize("channel", ["cli", "mcp"])
def test_target_and_other_diagnostics_survive_grouping(store, capsys, channel):
    sessions = store / "sessions"
    (sessions / f"{DOC}.md").rename(sessions / "target.md")
    data = ACTIVE_CONTENT.replace("[WidgetCache, CacheWarmer]", "[]")
    write_file(sessions, "target.md", data)
    for name in ("alpha", "beta"):
        write_file(sessions, f"{name}.md", f"---\nid: {name}\nentities: []\n---\n\nOther.")
    (sessions / "broken.md").write_bytes(b"\xff")
    ok, _, err = _read(store, capsys, channel, ["primer"], f"{DOC}@{version_of(data.encode())}")
    assert ok and "entities is empty in 2 files" in err
    assert "target.md: entities is empty" in err and "does not match filename" in err
    assert "broken.md:" in err
    ok, text, err = _read(store, capsys, channel, ROLES, "broken")
    assert not ok and "broken.md:" in text and "broken.md:" in err
    assert len((store / "cost.jsonl").read_text().splitlines()) == 1


@pytest.mark.parametrize("channel", ["cli", "mcp"])
def test_partial_roles_from_one_retained_copy(store, capsys, channel):
    ok, original, _ = _read(store, capsys, channel, ROLES)
    reference = f"{DOC}@{version_of(ACTIVE_CONTENT.encode())}"
    assert ok and reference in original
    write_file(store / "sessions", f"{DOC}.md", ACTIVE_CONTENT.replace("CacheWarmer", "Replacement")
               + "\n## Production Considerations\n\nNew settings.\n")
    ok, text, _ = _read(store, capsys, channel, ["decisions", "production", "primer"], reference)
    assert ok and "as cited" in text and reference in text and "Replacement" not in text
    assert text.index("Chose CacheWarmer") < text.index("WidgetCache serves cached")
    assert "has no production section" in text and "New settings" not in text
    rows = (store / "cost.jsonl").read_text().splitlines()
    assert len(rows) == 2
    partial = json.loads(rows[-1])
    assert partial["role"] == "decisions,production,primer"
    assert partial["bytes"] == len(text.encode())


@pytest.mark.parametrize("channel", ["cli", "mcp"])
def test_no_requested_section_refuses_without_delivery(store, capsys, channel):
    ok, text, _ = _read(store, capsys, channel, ["production", "testing"])
    assert not ok and "production" in text and "testing" in text
    assert not (store / "cost.jsonl").exists() and not (store / "versions").exists()


@pytest.mark.parametrize("args", [
    {"roles": value} for value in (None, [], "primer", {}, [None], [True], [["primer"]],
                                  [""], ["primer", "bad"], ["primer", "primer"])
] + [{"role": role, "roles": roles} for role in ("primer", None) for roles in (ROLES, None)])
def test_bad_role_lists_are_protocol_faults(store, args):
    msg = rpc.tools_call_msg(1, name="engmem_read", arguments={"id": DOC, **args})
    _, replies, _ = rpc.run(store, msg)
    assert replies[0]["error"]["code"] == rpc.INVALID_PARAMS
    assert not (store / "cost.jsonl").exists() and not (store / "versions").exists()


@pytest.mark.parametrize("first", ["bad", "primer"])
def test_bad_cli_role_or_duplicate_is_not_overwritten(store, capsys, first):
    ok, text, err = _read(store, capsys, "cli", [first, "primer"])
    assert not ok and first in text and first in err
    assert not (store / "cost.jsonl").exists() and not (store / "versions").exists()


def test_cli_read_can_expand_only_stderr(store, capsys):
    for name in ("alpha", "beta"):
        write_file(store / "sessions", f"{name}.md", f"---\nid: {name}\nentities: []\n---\n\nOther.")
    args = ["read", DOC, "--store", str(store)]
    assert main(args) == 0
    out, err = capsys.readouterr()
    assert "entities is empty in 2 files" in err
    assert main([*args, "--all-warnings"]) == 0
    assert capsys.readouterr() == (
        out, "warning: alpha.md: entities is empty\nwarning: beta.md: entities is empty\n",
    )


def test_read_only_rejects_batch_without_side_effects(store):
    msg = rpc.tools_call_msg(1, name="engmem_read", arguments={"id": DOC, "roles": ROLES})
    _, replies, _ = rpc.run(store, msg, read_only=True)
    assert replies[0]["error"]["code"] == rpc.INVALID_PARAMS
    assert "--read-only" in replies[0]["error"]["message"]
    assert not (store / "cost.jsonl").exists() and not (store / "versions").exists()


@pytest.mark.parametrize("session", [{}, {"session_id": None}, {"session_id": SESSION}])
def test_legacy_null_role_delivers_and_counts_the_whole_document(store, session):
    args = {"id": DOC, **session}
    expected, error = rpc.call(store, name="engmem_read", arguments=args)
    assert not error
    result, error = rpc.call(store, name="engmem_read", arguments={**args, "role": None})
    assert not error and rpc.text(result) == rpc.text(expected)
    assert "## Pre-reg" in rpc.text(result) and "## Landmines" in rpc.text(result)
    rows = (store / "cost.jsonl").read_text().splitlines()
    assert len(rows) == 2
    for line in rows:
        row = json.loads(line)
        assert row["role"] is None and row["session_id"] == session.get("session_id")
        assert row["bytes"] == len(rpc.text(expected).encode())


def test_single_role_array_and_legacy_role_deliver_the_same_text(store):
    def read(**selection):
        result, error = rpc.call(store, name="engmem_read", arguments={"id": DOC, **selection})
        assert not error
        return rpc.text(result)

    assert read(role="primer") == read(roles=["primer"])
    rows = (store / "cost.jsonl").read_text().splitlines()
    assert [json.loads(row)["role"] for row in rows] == ["primer", "primer"]


def test_cited_roles_cannot_come_from_a_different_loaded_version(store, capsys, monkeypatch):
    ok, _, _ = _read(store, capsys, "cli", ROLES)
    assert ok
    reference = f"{DOC}@{version_of(ACTIVE_CONTENT.encode())}"
    path = store / "sessions" / f"{DOC}.md"
    path.write_bytes(ACTIVE_CONTENT.replace("CacheWarmer", "Replacement").encode())

    def load_then_restore(sessions):
        loaded = spine.load_store(sessions)
        path.write_bytes(ACTIVE_CONTENT.encode())
        return loaded

    monkeypatch.setattr(commands, "load_store", load_then_restore)
    ok, text, _ = _read(store, capsys, "cli", ROLES, reference)
    assert ok and reference in text and "Replacement" not in text
    assert "Chose CacheWarmer" in text and "behind CacheWarmer" in text
