from pathlib import Path

import pytest

from support import rpc
from support.docs import write_file
from support.search import run_search

from engmem.cli import main
from engmem.search_report import warning_messages
from engmem.spine import Problem, load_store


def _write(sessions: Path, doc_id: str, text: str, entities: str, status: str = "active"):
    write_file(sessions, f"{doc_id}.md", (
        f"---\nid: {doc_id}\ntitle: {doc_id}\ndate: 2026-01-01\ntask_date: 2026-01-01\n"
        f"status: {status}\nsuperseded_by:\nbackfilled: false\ntags: []\nentities: {entities}\n"
        f"related: []\ncovers_files: []\n---\n\n## Decision Log\n\n{text}\n"
    ))


def _populate(store: Path, count: int) -> Path:
    sessions = store / "sessions"
    sessions.mkdir()
    _write(sessions, "2701-hit", "Settings v1.", "[Settings]")
    for index in range(count):
        _write(sessions, f"{5000 + index}-item", "Unrelated.", "[]")
    return sessions


def test_two_warnings(tmp_path, capsys):
    _populate(tmp_path, 2)
    code, out, err = run_search(tmp_path, "Settings", capsys=capsys)
    assert code == 0
    assert "### 2701-hit" in out
    assert err == "warning: entities is empty in 2 files (e.g. 5000-item.md). Use --all-warnings.\n"


@pytest.mark.parametrize(("count", "expected"), [
    (0, ""),
    (1, "warning: 5000-item.md: entities is empty\n"),
])
def test_at_most_one_warning(tmp_path, capsys, count, expected):
    _populate(tmp_path, count)
    code, out, err = run_search(tmp_path, "Settings", capsys=capsys)
    assert code == 0
    assert "### 2701-hit" in out
    assert err == expected


def _mixed_store(store: Path) -> Path:
    sessions = _populate(store, 100)
    (sessions / "4000-unreadable.md").mkdir()
    _write(sessions, "5050-other", "Unrelated.", "[Other]", "unexpected")
    return sessions


STATUS = (
    "5050-other.md: status is not a recognized value ('unexpected') — not confirmed as active, "
    "so not ranked or citable"
)


def test_summary_keeps_load_error_and_other_warning_in_order(tmp_path, capsys):
    sessions = _mixed_store(tmp_path)
    code, out, err = run_search(tmp_path, "Settings", capsys=capsys)
    assert code == 0
    assert "### 2701-hit" in out
    assert "1 failed to load" in out
    error, summary, status = err.splitlines()
    assert error.startswith("error: 4000-unreadable.md:")
    assert summary == "warning: entities is empty in 100 files (e.g. 5000-item.md). Use --all-warnings."
    assert status == f"warning: {STATUS}"
    assert len(load_store(sessions).warnings) == 101


def test_summary_uses_category_and_escapes_only_the_basename():
    warnings = [
        Problem(Path("other.md"), "other.md: unrelated entities is empty text"),
        Problem(Path("sessions/a\n\x1b.md"), "first", category="empty_entities"),
        Problem(Path("sessions/b.md"), "second", category="empty_entities"),
    ]
    assert list(warning_messages(warnings, "cli")) == [
        "other.md: unrelated entities is empty text",
        r"entities is empty in 2 files (e.g. a\n\x1b.md). Use --all-warnings.",
    ]
    assert list(warning_messages(warnings, None)) == [warning.message for warning in warnings]


def test_roles_and_all_warnings_keep_details_in_order(tmp_path, capsys):
    _mixed_store(tmp_path)
    assert main(["roles", "--store", str(tmp_path)]) == 0
    original = capsys.readouterr().err
    code, out, err = run_search(tmp_path, "Settings", capsys=capsys)
    detailed = run_search(tmp_path, "Settings", "--all-warnings", capsys=capsys)
    lines = [f"warning: {i}-item.md: entities is empty" for i in range(5000, 5100)]
    lines.insert(51, f"warning: {STATUS}")
    assert original == "\n".join([err.splitlines()[0], *lines]) + "\n"
    assert code == 0
    assert detailed == (0, out, original)


@pytest.mark.parametrize("options", [
    ["--all-repos"], ["--repo", "other"], ["--unscoped"], ["--exact"],
    ["--role", "decisions"], ["--exact", "--role", "decisions", "--all-repos"],
])
def test_all_warnings_is_independent_of_scope_and_ranking(tmp_path, capsys, options):
    _populate(tmp_path, 2)
    code, out, err = run_search(tmp_path, "Settings", *options, capsys=capsys)
    assert code == 0
    assert "entities is empty in 2 files" in err
    assert run_search(tmp_path, "Settings", *options, "--all-warnings", capsys=capsys) == (
        0, out, "warning: 5000-item.md: entities is empty\nwarning: 5001-item.md: entities is empty\n"
    )


def test_semantic_still_refuses_incomplete_store(tmp_path, capsys):
    sessions = _populate(tmp_path, 2)
    (sessions / "4000-invalid.md").write_bytes(b"\xff")
    write_file(sessions, "6000-blank.md", "---\nid: 6000-blank\nentities: [Other]\n---\n")
    args = ("Settings", "--semantic", "model")
    code, out, err = run_search(tmp_path, *args, capsys=capsys)
    assert code == 2
    assert "requires a complete store scan" in out
    assert err.startswith("error: 4000-invalid.md:")
    assert "entities is empty in 2 files" in err
    assert "warning: 6000-blank.md: document is empty" in err
    code, detailed_out, details = run_search(tmp_path, *args, "--all-warnings", capsys=capsys)
    assert (code, detailed_out) == (2, out)
    assert "5000-item.md: entities is empty" in details


@pytest.mark.parametrize("alias", ["--a", "--al", "--all", "--all-"])
def test_all_repos_abbreviations_keep_scope_rules(tmp_path, capsys, alias):
    _populate(tmp_path, 2)
    expected = run_search(tmp_path, "Settings", "--all-repos", capsys=capsys)
    assert "scope: all repositories" in expected[1]
    assert run_search(tmp_path, "Settings", alias, capsys=capsys) == expected
    assert run_search(tmp_path, "Settings", alias, "--all-repos", capsys=capsys) == expected
    with pytest.raises(SystemExit) as exc:
        run_search(tmp_path, "Settings", alias, "--unscoped", capsys=capsys)
    assert exc.value.code == 2


def test_help_advertises_full_options_only(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["search", "--help"])
    assert exc.value.code == 0
    help_text = capsys.readouterr().out
    assert "--all-warnings" in help_text
    assert "show every load warning on stderr" in " ".join(help_text.split())
    assert "--all-repos" in help_text
    assert not {"--a", "--al", "--all", "--all-"} & set(help_text.replace(",", "").split())


@pytest.mark.parametrize("read_only", [False, True])
def test_mcp_summarizes_each_search_separately(tmp_path, capsys, read_only):
    _mixed_store(tmp_path)
    code, frames, raw = rpc.run(
        tmp_path,
        rpc.tools_call_msg(1, arguments={"query": "Settings"}),
        rpc.role_tools_call_msg(2, query="Settings", role="decisions"),
        read_only=read_only,
    )
    assert code == 0
    assert [frame["id"] for frame in frames] == [1, 2]
    assert "entities is empty" not in raw
    for frame in frames:
        assert frame["jsonrpc"] == "2.0"
        assert not frame["result"].get("isError")
        text = rpc.text(frame["result"])
        assert "2701-hit" in text
        assert "1 failed to load" in text
        assert ("2701-hit@" in text) == (not read_only)
    assert "role: decisions" in rpc.text(frames[1]["result"])
    assert len(rpc.telemetry_lines(tmp_path)) == 2
    if read_only:
        assert {p.name for p in tmp_path.iterdir()} == {"sessions", "telemetry.jsonl"}
    else:
        assert (tmp_path / "cost.jsonl").is_file()
        assert (tmp_path / "versions").is_dir()
    captured = capsys.readouterr()
    assert captured.out == ""
    lines = captured.err.splitlines()
    assert lines[0].startswith("engmem-mcp: 4000-unreadable.md:")
    assert lines == [
        lines[0],
        "engmem-mcp: entities is empty in 100 files (e.g. 5000-item.md). Use CLI --all-warnings.",
        f"engmem-mcp: {STATUS}",
    ] * 2


def test_mcp_record_baseline_keeps_details(tmp_path, capsys):
    _populate(tmp_path, 2)
    result, is_error = rpc.call(
        tmp_path, name="engmem_record_baseline", arguments={"session_id": "missing", "tokens": 1}
    )
    assert is_error
    assert "no document with id 'missing'" in rpc.text(result)
    assert capsys.readouterr().err == (
        "engmem-mcp: 5000-item.md: entities is empty\n"
        "engmem-mcp: 5001-item.md: entities is empty\n"
    )
