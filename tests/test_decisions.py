import pytest

from support.docs import write_file

from engmem.cli import main


@pytest.fixture
def store(tmp_path):
    (tmp_path / "sessions").mkdir()
    return tmp_path


def _write(store, name, decisions, status="active", extra=""):
    return write_file(
        store / "sessions", f"{name}.md",
        f"---\nid: {name}\nstatus: {status}\n{extra}decisions: {decisions}\n---\n\nBeacon tuning.\n",
    )


def _history(store, capsys, name, expected=0):
    code = main(["history", name, "--store", str(store)])
    out, err = capsys.readouterr()
    assert code == expected, (out, err)
    if expected:
        assert out == err and out.startswith("error:")
        return err
    return out


def _doctor(store, capsys, expected):
    code = main(["doctor", "--integrity", "--store", str(store)])
    out = capsys.readouterr().out
    assert code == expected, out
    return out


def test_replacing_one_decision_keeps_its_sibling_active(store, capsys):
    _write(store, "doc-a", """
  - id: plan-a
    status: superseded
    superseded_by: plan-b
  - id: plan-sibling
    status: active""")
    _write(store, "doc-b", "[{id: plan-b, status: active}]")
    _doctor(store, capsys, 0)
    lines = _history(store, capsys, "plan-b").splitlines()
    assert lines == [
        "plan-a [superseded] -> plan-b | sessions/doc-a.md [active] | changed_at: unknown | reason: unknown",
        "plan-b [active] | sessions/doc-b.md [active] | changed_at: unknown | reason: unknown",
    ]
    peer = _history(store, capsys, "plan-sibling")
    assert peer.startswith("plan-sibling [active]") and len(peer.splitlines()) == 1


def test_history_from_any_node_includes_both_branches_and_their_successor(store, capsys):
    _write(store, "doc-old", """
  - {id: plan-first, status: superseded, superseded_by: plan-merged, changed_at: 2024-02-29, reason: Fewer pulses}
  - {id: plan-second, status: superseded, superseded_by: plan-merged, changed_at: '2024-03-01'}
  - {id: plan-independent, status: active}""", "superseded", "superseded_by: doc-new\n")
    _write(store, "doc-new", """
  - {id: plan-merged, status: superseded, superseded_by: plan-current}
  - {id: plan-current, status: active}""")
    _write(store, "doc-draft", "[{id: plan-current, status: active}]", "draft")
    write_file(store / "sessions", "legacy.md", "# Older document.\n")

    def snapshot():
        return {p: p.read_bytes() for p in store.rglob("*") if p.is_file()}

    before = snapshot()
    _doctor(store, capsys, 0)
    history = _history(store, capsys, "plan-first")
    for node in ("plan-second", "plan-merged", "plan-current"):
        assert _history(store, capsys, node) == history
    lines = history.splitlines()
    assert len(lines) == 4
    assert {line.split()[0] for line in lines[:2]} == {"plan-first", "plan-second"}
    assert lines[2].startswith("plan-merged [superseded] -> plan-current")
    assert lines[3].startswith("plan-current [active]")
    assert "changed_at: 2024-02-29 | reason: Fewer pulses" in history
    assert "changed_at: 2024-03-01" in history
    assert "plan-independent [active] | sessions/doc-old.md [superseded]" in _history(
        store, capsys, "plan-independent"
    )
    assert snapshot() == before


def test_history_does_not_resolve_a_document_id_or_another_store(store, capsys):
    _write(store, "doc-a", "[{id: plan-entry, status: active}]")
    other = store / "other"
    (other / "sessions").mkdir(parents=True)
    _write(other, "plan-entry", "[]")
    assert "plan-entry" in _history(other, capsys, "plan-entry", 1)


@pytest.mark.parametrize("value", [
    pytest.param("null", id="null"),
    pytest.param("{}", id="mapping"),
    pytest.param("[item]", id="scalar"),
    pytest.param("[{id: ../plan-x, status: active}]", id="invalid-id"),
    pytest.param("[{id: false, status: active}]", id="bool-id"),
    pytest.param("[{id: plan-x}]", id="missing-status"),
    pytest.param("[{id: plan-x, status: draft}]", id="invalid-status"),
    pytest.param("[{id: plan-x, status: active, why: typo}]", id="unknown-field"),
    pytest.param("[{id: plan-x, status: active, reason: '  '}]", id="blank-reason"),
    pytest.param("[{id: plan-x, status: active, reason: 15}]", id="numeric-reason"),
    pytest.param("[{id: plan-x, status: active, changed_at: '2023-02-29'}]", id="invalid-date"),
    pytest.param("[{id: plan-x, status: active, changed_at: '20240101'}]", id="compact-date"),
    pytest.param("[{id: plan-x, status: active, superseded_by: plan-good}]", id="active-edge"),
    pytest.param("[{id: plan-x, status: superseded}]", id="missing-edge"),
    pytest.param("[{id: plan-x, status: superseded, superseded_by: plan-gone}]", id="dangling"),
    pytest.param("[{id: plan-x, status: superseded, superseded_by: plan-x}]", id="self"),
    pytest.param("[{id: plan-good, status: active}]", id="duplicate-id"),
    pytest.param("[{id: plan-x, id: plan-y, status: active}]", id="duplicate-key"),
    pytest.param("[]\ndecisions: []", id="duplicate-list"),
    pytest.param("[{id: plan-x, status: active}, {id: plan-x, status: active}]", id="duplicate-local"),
])
def test_bad_entry_blocks_partial_results_in_both_commands(store, capsys, value):
    _write(store, "doc-valid", "[{id: plan-good, status: active}]")
    _write(store, "doc-broken", value)
    _history(store, capsys, "plan-good", 1)
    assert "doc-broken" in _doctor(store, capsys, 1)


def test_cycle_across_documents_is_reported_without_a_partial_history(store, capsys):
    _write(store, "doc-left", "[{id: plan-first, status: superseded, superseded_by: plan-second}]")
    _write(store, "doc-right", "[{id: plan-second, status: superseded, superseded_by: plan-first}]")
    assert "cycle" in _history(store, capsys, "plan-second", 1).lower()
    assert "cycle" in _doctor(store, capsys, 1).lower()


@pytest.mark.parametrize("fields, body", [
    ("status: active", "Beacon tuning."),
    ("id: doc-mismatch\nstatus: active", "Beacon tuning."),
    ("id: doc-a", "Beacon tuning."),
    ("id: doc-a\nstatus: active", ""),
])
def test_history_requires_a_published_source(store, capsys, fields, body):
    write_file(
        store / "sessions", "doc-a.md",
        f"---\n{fields}\ndecisions: [{{id: plan-first, status: active}}]\n---\n\n{body}\n",
    )
    _history(store, capsys, "plan-first", 1)
    assert "doc-a.md" in _doctor(store, capsys, 1)


def test_reason_cannot_forge_another_history_line_or_control_the_terminal(store, capsys):
    _write(store, "doc-a", r'[{id: plan-a, status: active, reason: "Beacon\nsecond\x1b[2J"}]')
    out = _history(store, capsys, "plan-a")
    assert len(out.splitlines()) == 1
    assert "Beacon" in out and "second" in out and "\x1b" not in out


def test_invalid_unicode_in_reason_is_rejected_before_rendering(store, capsys, monkeypatch):
    import yaml

    from engmem import spine

    monkeypatch.setattr(spine, "_YAML_LOADER", yaml.SafeLoader)
    _write(store, "doc-a", r"""
  - {id: plan-old, status: superseded, superseded_by: plan-new}
  - {id: plan-new, status: active, reason: "\uD800"}""")
    assert "doc-a.md" in _doctor(store, capsys, 1)
    assert "doc-a.md" in _history(store, capsys, "plan-old", 1)
