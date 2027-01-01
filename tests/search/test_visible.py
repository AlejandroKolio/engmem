import json
import re

import pytest

from engmem.cli import main
from engmem.output import TRIM_MARKER
from engmem.search_report import compose
from engmem.spine import load_store
from support import rpc
from support.docs import ACTIVE_CONTENT, write_file
from support.search import run_search


def _write(sessions, name, content=ACTIVE_CONTENT):
    return write_file(sessions, f"{name}.md", content.replace("20260101-widget-cache", name))


def _response(store, capsys, channel, query, *, exact=False, role=None, session="test-session"):
    if channel == "cli":
        args = ["--session", session]
        if exact:
            args.append("--exact")
        if role:
            args.extend(["--role", role])
        code, out, _ = run_search(store, query, *args, capsys=capsys)
        assert code == 0
        return out.removesuffix("\n")
    args = {"query": query, "session_id": session, "exact": exact}
    if role:
        args["role"] = role
    name = "engmem_search_by_role" if role else "engmem_search"
    result, error = rpc.call(store, name=name, arguments=args)
    assert not error
    return rpc.text(result)


def _check_delivery(store, text):
    row, = rpc.telemetry_lines(store)
    assert json.loads((store / "cost.jsonl").read_bytes())["bytes"] == len(text.encode())
    assert row["context_bytes"] <= 3968
    ranked = text.encode()[:row["context_bytes"]].decode()
    assert text[len(ranked)] == "\n"
    headers = re.findall(r"^### (\S+) ", ranked, re.M)
    refs = re.findall(r"([a-z0-9-]+)@([0-9a-f]{16})\b", text)
    assert [key for key, _ in refs] == headers
    assert {(p.parent.name, p.stem) for p in (store / "versions").rglob("*.md")} == set(refs)
    assert len(text.encode()) - row["context_bytes"] <= 4224
    return row, ranked, headers


@pytest.mark.parametrize("count,channel,exact", [
    (3, "cli", False), (20, "mcp", True), (100, "cli", False), (250, "mcp", False),
])
def test_only_visible_redirects_are_finds_and_only_blocks_are_cited(
    tmp_path, capsys, count, channel, exact
):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    _write(sessions, "test-session", ACTIVE_CONTENT.replace("status: active", "status: draft"))
    legacy = ACTIVE_CONTENT.replace("WidgetCache", "Xyloquant").replace("status: active", "status: superseded")
    for index in range(count):
        old, new = f"widget-cache-legacy-{index:04}", f"widget-cache-current-{index:04}"
        _write(sessions, old, legacy.replace("superseded_by:", f"superseded_by: {new}"))
        _write(sessions, new)

    text = _response(tmp_path, capsys, channel, "Xyloquant", exact=exact)
    row, ranked, headers = _check_delivery(tmp_path, text)
    pairs = re.findall(r"^(\S+): superseded by (\S+)$", ranked, re.M)
    assert row["surfaced"] == [key for pair in pairs for key in pair]
    assert headers == [new for _, new in pairs][:len(headers)]
    assert headers and len(headers) <= len(pairs) <= len(headers) + 1
    if count == 3:
        assert len(headers) == count and TRIM_MARKER not in ranked
    else:
        assert len(headers) < count and TRIM_MARKER in ranked and "engmem read <id>" in text
    if count == 100:
        def record(key):
            return main(["feedback", "record", "test-session", key, "helped", "--store", str(tmp_path)])

        hidden = "widget-cache-legacy-0099"
        assert hidden not in text and record(hidden) != 0
        assert not (tmp_path / "feedback.jsonl").exists()
        visible = pairs[0][0]
        assert record(visible) == 0
        assert json.loads((tmp_path / "feedback.jsonl").read_bytes())["doc_id"] == visible
        assert hidden in _response(tmp_path, capsys, channel, hidden, exact=True)


@pytest.mark.parametrize("channel,role", [("cli", None), ("mcp", "decisions")])
def test_a_clipped_related_path_and_later_candidates_are_not_shown(tmp_path, capsys, channel, role):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    _write(sessions, "related-only")
    for index in range(3):
        content = ACTIVE_CONTENT.replace("WidgetCache", "Xyloquant").replace("rollout", f"rollout {index}")
        content = content.replace("related: []", "related: [related-only]")
        content = content.replace("verified_at_commit:", f"repos: [{'界' * 1600}]\nverified_at_commit:")
        _write(sessions, f"visible-{index}", content)
    text = _response(tmp_path, capsys, channel, "Xyloquant", role=role, exact=True)
    row, ranked, headers = _check_delivery(tmp_path, text)
    assert TRIM_MARKER in ranked and "related:" not in ranked
    assert len(headers) == 1 and row["surfaced"] == headers
    assert "related-only" not in text and "界" not in text


def test_overflow_preserves_integrity_citations_and_sensitive_warning(tmp_path):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    _write(sessions, "target-note")
    for index in range(40):
        content = ACTIVE_CONTENT.replace("WidgetCache", "OtherTopic").replace(
            "superseded_by:", "supersedes: target-note@0000000000000000"
        )
        _write(sessions, f"replacement-{index}", content)
    loaded = load_store(sessions)
    text = compose(tmp_path, loaded, [], ["界" * 3000] * 5, "WidgetCache", None,
                   "password=LanternProbe731", "cli")
    assert "replacement not finished: target-note -> replacement-" in text
    assert "engmem doctor --integrity" in text and "omitted" in text
    assert "warning: sensitive input" in text and "LanternProbe731" not in text
    assert "target-note@" in text and "docs: 41" in text and "界" not in text
    assert len(text.encode()) <= 8192
    assert not (tmp_path / "telemetry.jsonl").exists()
    assert not (tmp_path / "cost.jsonl").exists()


def test_oversized_first_redirect_cannot_leave_a_partial_id_or_a_find(tmp_path, capsys):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    legacy = ACTIVE_CONTENT.replace("status: active", "status: superseded")
    _write(sessions, "old-note", legacy.replace("superseded_by:", "superseded_by: new-" + "界" * 1800))
    text = _response(tmp_path, capsys, "cli", "old-note")
    row, ranked, headers = _check_delivery(tmp_path, text)
    assert ranked == TRIM_MARKER and headers == []
    assert row["surfaced"] == row["named"] == [] and row["result"] == "miss"


def test_reference_budget_skips_whole_keys_before_writing_copies(tmp_path, capsys):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    for i in range(3):
        related = [f"target-{i}-{j}-" + "x" * 140 for j in range(3)]
        for j, key in enumerate(related):
            write_file(sessions, f"note-{i}-{j}.md", ACTIVE_CONTENT.replace("20260101-widget-cache", key))
        content = ACTIVE_CONTENT.replace("WidgetCache", "Xyloquant").replace("rollout", f"rollout {i}")
        _write(sessions, f"match-{i}", content.replace("related: []", f"related: [{', '.join(related)}]"))
    text = _response(tmp_path, capsys, "mcp", "Xyloquant", exact=True)
    row, = rpc.telemetry_lines(tmp_path)
    ranked = text.encode()[:row["context_bytes"]].decode()
    assert "versions omitted" in text and "engmem read <id>" in text
    line, = [line for line in text.splitlines() if line.startswith("cite as")]
    assert len(line.encode()) < 1024
    refs = line.split(": ", 1)[1].split(", ")
    assert len(refs) < ranked.count("target-") + len(row["surfaced"])
    assert all(re.fullmatch(r"[a-z0-9-]+@[0-9a-f]{16}", ref) for ref in refs)
    assert set(refs) == {f"{p.parent.name}@{p.stem}" for p in (tmp_path / "versions").rglob("*.md")}
    assert all(key.split("@")[0] in ranked for key in refs)
    assert row["surfaced"] == re.findall(r"^### (\S+) ", ranked, re.M)
    assert set(row["surfaced"]) <= {ref.split("@")[0] for ref in refs}


@pytest.mark.parametrize("read_only", [False, True])
def test_visible_redirect_without_a_successor_block_is_a_find_only(tmp_path, read_only):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    old = "legacy-" + "x" * 3897
    content = ACTIVE_CONTENT.replace("WidgetCache", "Xyloquant").replace("20260101-widget-cache", old)
    content = content.replace("status: active", "status: superseded")
    write_file(sessions, "old-note.md", content.replace("superseded_by:", "superseded_by: new-note"))
    _write(sessions, "new-note")
    message = rpc.tools_call_msg(1, arguments={"query": "Xyloquant", "exact": True})
    code, replies, _ = rpc.run(tmp_path, message, read_only=read_only)
    text = rpc.result_text(replies)
    assert code == 0 and text.startswith(f"{old}: superseded by new-note\n{TRIM_MARKER}")
    assert "### " not in text and "cite as" not in text
    assert not (tmp_path / "versions").exists()
    row, = rpc.telemetry_lines(tmp_path)
    assert row["surfaced"] == [old, "new-note"]
    if read_only:
        assert "engmem_read" not in text and "full ID" in text
        assert not (tmp_path / "cost.jsonl").exists()
