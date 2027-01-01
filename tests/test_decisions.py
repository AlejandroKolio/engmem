import pytest

from support.docs import write_file

from engmem.cli import main
from engmem.staging import version_of


@pytest.fixture
def store(tmp_path):
    (tmp_path / "sessions").mkdir()
    return tmp_path


def _write(store, name, decisions, status="active", extra=""):
    return write_file(
        store / "sessions", f"{name}.md",
        f"---\nid: {name}\nstatus: {status}\n{extra}decisions: {decisions}\n---\n\nBeacon tuning.\n",
    )


UNCONFIRMED = "[active, not confirmed as current]"


def _history(store, capsys, name, expected=0, *flags):
    code = main(["history", *flags, name, "--store", str(store)])
    out, err = capsys.readouterr()
    assert code == expected, (out, err)
    errors = [line for line in out.splitlines() if line.startswith("error:")]
    assert errors == err.splitlines() and bool(errors) == bool(expected)
    if expected:
        assert not any(row.split(" ", 1)[1].startswith("[active]") for row in _rows(out))
    return out


def _document(store, capsys, name, expected=0):
    return _history(store, capsys, name, expected, "--document")


def _rows(out):
    return [line for line in out.splitlines() if not line.startswith("error:")]


def _note(store, name, status="active", extra="", body="Beacon tuning."):
    return write_file(
        store / "sessions", f"{name}.md", f"---\nid: {name}\nstatus: {status}\n{extra}---\n\n{body}\n"
    )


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
def test_bad_entry_leaves_other_decisions_unconfirmed(store, capsys, value):
    _write(store, "doc-valid", "[{id: plan-good, status: active}]")
    _write(store, "doc-broken", value)
    out = _history(store, capsys, "plan-good", 1)
    assert "doc-broken" in out and "incomplete history" in out
    rows = _rows(out)
    if "duplicate decision id plan-good" in out:
        assert rows == []
    else:
        assert len(rows) == 1 and rows[0].startswith(f"plan-good {UNCONFIRMED} | sessions/doc-valid.md")
    assert "doc-broken" in _doctor(store, capsys, 1)


def test_cycle_across_documents_is_reported_without_a_partial_history(store, capsys):
    _write(store, "doc-left", "[{id: plan-first, status: superseded, superseded_by: plan-second}]")
    _write(store, "doc-right", "[{id: plan-second, status: superseded, superseded_by: plan-first}]")
    out = _history(store, capsys, "plan-second", 1)
    assert "cycle" in out.lower() and _rows(out) == []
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
    assert _rows(_history(store, capsys, "plan-first", 1)) == []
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


def test_unrelated_broken_file_keeps_the_verifiable_fragment(store, capsys):
    _write(store, "doc-a", """
  - {id: plan-a, status: superseded, superseded_by: plan-b}
  - {id: plan-b, status: active}""")
    (store / "sessions" / "broken.md").write_bytes(b"\xff")
    for name in ("plan-a", "plan-b"):
        out = _history(store, capsys, name, 1)
        rows = _rows(out)
        assert rows[0].startswith("plan-a [superseded] -> plan-b | sessions/doc-a.md")
        assert rows[1].startswith(f"plan-b {UNCONFIRMED} | sessions/doc-a.md") and len(rows) == 2
        assert "error: broken.md: cannot read or parse document" in out
        assert "error: incomplete history" in out
    out = _history(store, capsys, "plan-gone", 1)
    assert "broken.md" in out and "not found in the readable documents: plan-gone" in out


def test_a_gap_ends_the_fragment_at_the_last_verified_decision(store, capsys):
    _write(store, "doc-a", """
  - {id: plan-a, status: superseded, superseded_by: plan-b}
  - {id: plan-b, status: superseded, superseded_by: plan-gone}""")
    out = _history(store, capsys, "plan-a", 1)
    assert [row.split(" |")[0] for row in _rows(out)] == [
        "plan-a [superseded] -> plan-b", "plan-b [superseded] -> plan-gone"]
    assert "missing successor plan-gone" in out


@pytest.mark.parametrize("files", [
    {"doc-b": "[{id: plan-b, status: superseded, superseded_by: plan-c}]",
     "doc-c": "[{id: plan-b, status: superseded, superseded_by: plan-d}]",
     "doc-d": "[{id: plan-c, status: active}, {id: plan-d, status: active}]"},
    {"doc-b": "[{id: plan-b, status: superseded, superseded_by: plan-c}]",
     "doc-c": "[{id: plan-c, status: superseded, superseded_by: plan-b}]"},
    {"doc-b": "[{id: plan-b, status: active}, {id: plan-bad, status: unknown}]"},
], ids=["duplicate", "cycle", "invalid-list"])
def test_no_path_is_chosen_through_an_ambiguous_decision(store, capsys, files):
    _write(store, "doc-a", "[{id: plan-a, status: superseded, superseded_by: plan-b}]")
    for name, decisions in files.items():
        _write(store, name, decisions)
    assert [row.split(" |")[0] for row in _rows(_history(store, capsys, "plan-a", 1))] == [
        "plan-a [superseded] -> plan-b"]
    assert _rows(_history(store, capsys, "plan-b", 1)) == []


def test_each_kind_of_id_points_to_the_command_for_the_other(store, capsys):
    _write(store, "order-note", "[{id: order-rule, status: active}]")
    out = _history(store, capsys, "order-note", 1)
    assert "decision not found: order-note" in out
    assert "engmem history --document order-note" in out
    assert _document(store, capsys, "order-note") == "order-note [active] | sessions/order-note.md\n"
    out = _document(store, capsys, "order-rule", 1)
    assert "document not found: order-rule" in out and "`engmem history order-rule`" in out
    for flags in ((), ("--document",)):
        out = _history(store, capsys, "order-gone", 1, *flags)
        assert "not found: order-gone" in out and "engmem history" not in out


def test_document_history_from_any_record_shows_the_finished_chain(store, capsys):
    _note(store, "note-a", "superseded", "superseded_by: note-c\n")
    _note(store, "note-b", "superseded", "superseded_by: note-c\n")
    _note(store, "note-c", "superseded", "superseded_by: note-d\n")
    _note(store, "note-d", extra=f"supersedes: note-c@{'0' * 16}\n")
    _note(store, "note-other")
    before = {p: p.read_bytes() for p in store.rglob("*") if p.is_file()}
    for name in ("note-a", "note-b", "note-c", "note-d"):
        assert _document(store, capsys, name).splitlines() == [
            "note-a [superseded] -> note-c | sessions/note-a.md",
            "note-b [superseded] -> note-c | sessions/note-b.md",
            "note-c [superseded] -> note-d | sessions/note-c.md",
            "note-d [active] | sessions/note-d.md",
        ]
    assert {p: p.read_bytes() for p in store.rglob("*") if p.is_file()} == before


def test_pending_document_replacement_confirms_neither_side(store, capsys):
    version = version_of(_note(store, "note-b", extra=f"supersedes: note-a@{'0' * 16}\n").read_bytes())
    _note(store, "note-a", "superseded", "superseded_by: note-b\n")
    _note(store, "note-c", extra=f"supersedes: note-b@{version}\n")
    problem = "error: replacement not finished: note-b -> note-c (pending replacement)"
    chain = [
        "note-a [superseded] -> note-b | sessions/note-a.md",
        f"note-b {UNCONFIRMED} | sessions/note-b.md",
    ]
    for name, rows in (("note-a", chain), ("note-b", chain),
                       ("note-c", [f"note-c {UNCONFIRMED} | sessions/note-c.md"])):
        out = _document(store, capsys, name, 1)
        assert _rows(out) == rows and problem in out and "incomplete history" in out


def test_two_document_replacements_are_named_without_choosing_one(store, capsys):
    version = version_of(_note(store, "note-a").read_bytes())
    for name in ("note-b", "note-c"):
        _note(store, name, extra=f"supersedes: note-a@{version}\n")
    out = _document(store, capsys, "note-a", 1)
    assert _rows(out) == [f"note-a {UNCONFIRMED} | sessions/note-a.md"]
    assert "note-a -> note-b (competing" in out and "note-a -> note-c (competing" in out


def test_a_second_claim_on_a_replaced_document_leaves_its_successor_unconfirmed(store, capsys):
    _note(store, "note-a", "superseded", "superseded_by: note-b\n")
    _note(store, "note-b")
    _note(store, "note-c", extra=f"supersedes: note-a@{'0' * 16}\n")
    out = _document(store, capsys, "note-b", 1)
    assert _rows(out)[-1] == f"note-b {UNCONFIRMED} | sessions/note-b.md"
    assert "note-a -> note-c (conflict with existing replacement)" in out


@pytest.mark.parametrize("case, reason", [
    ("gap", "note-a -> note-b (missing or invalid successor)"),
    ("cycle", "superseded_by cycle: note-b -> note-c -> note-b"),
    ("conflicting-copies", "duplicate id 'note-b'"),
    ("draft", "note-a -> note-b (unpublished successor (draft))"),
])
def test_document_history_stops_before_an_unusable_successor(store, capsys, case, reason):
    _note(store, "note-a", "superseded", "superseded_by: note-b\n")
    if case == "cycle":
        _note(store, "note-b", "superseded", "superseded_by: note-c\n")
        _note(store, "note-c", "superseded", "superseded_by: note-b\n")
    if case == "conflicting-copies":
        text = _note(store, "note-b").read_text(encoding="utf-8")
        write_file(store / "sessions", "copy.md", text + "Another rule.\n")
    if case == "draft":
        _note(store, "note-b", "draft")
    out = _document(store, capsys, "note-a", 1)
    assert _rows(out) == ["note-a [superseded] -> note-b | sessions/note-a.md"]
    assert reason in out
    if case in ("cycle", "conflicting-copies"):
        assert _rows(_document(store, capsys, "note-b", 1)) == []


def test_document_history_with_an_unrelated_broken_file(store, capsys):
    _note(store, "note-a", "superseded", "superseded_by: note-b\n")
    _note(store, "note-b")
    (store / "sessions" / "broken.md").write_bytes(b"\xff")
    out = _document(store, capsys, "note-a", 1)
    assert _rows(out) == [
        "note-a [superseded] -> note-b | sessions/note-a.md",
        f"note-b {UNCONFIRMED} | sessions/note-b.md",
    ]
    assert "broken.md: cannot read or parse document" in out and "incomplete history" in out


@pytest.mark.parametrize("fields, body, reason", [
    ("id: note-a", "Beacon.", "missing explicit status"),
    ("status: active", "Beacon.", "missing explicit id"),
    ("id: note-a\nstatus: active", "", "empty body"),
    ("id: note-a\nstatus: superseded", "Beacon.", "superseded without a superseded_by id"),
])
def test_an_incomplete_document_record_is_not_confirmed(store, capsys, fields, body, reason):
    write_file(store / "sessions", "note-a.md", f"---\n{fields}\n---\n\n{body}\n")
    out = _document(store, capsys, "note-a", 1)
    assert len(_rows(out)) == 1 and f"note-a: {reason}" in out


def test_a_draft_document_is_shown_as_a_draft(store, capsys):
    _note(store, "note-a", "draft", body="")
    assert _document(store, capsys, "note-a") == "note-a [draft] | sessions/note-a.md\n"


def test_unrelated_replacement_problems_do_not_touch_a_document(store, capsys):
    _note(store, "note-a")
    _note(store, "note-b", "superseded", "superseded_by: note-gone\n")
    assert _document(store, capsys, "note-a") == "note-a [active] | sessions/note-a.md\n"


def _rule_note(store, name, rule, status="active", extra=""):
    return version_of(_write(store, name, f"[{{id: {rule}, status: active}}]", status, extra).read_bytes())


def test_decision_is_unconfirmed_while_its_document_is_being_replaced(store, capsys):
    version = _rule_note(store, "note-a", "rule-a")
    version_b = _rule_note(store, "note-b", "rule-b", extra=f"supersedes: note-a@{version}\n")
    _rule_note(store, "note-x", "rule-x")
    for name, source in (("rule-a", "note-a"), ("rule-b", "note-b")):
        out = _history(store, capsys, name, 1)
        rows = _rows(out)
        assert len(rows) == 1 and rows[0].startswith(f"{name} {UNCONFIRMED} | sessions/{source}.md")
        assert "replacement not finished: note-a -> note-b (pending replacement)" in out
        assert "incomplete history" in out
    _history(store, capsys, "rule-x")

    assert main(["supersede", "note-a", "--by", "note-b", "--expected-version", version,
                 "--store", str(store)]) == 0
    capsys.readouterr()
    for name in ("rule-a", "rule-b"):
        assert len(_history(store, capsys, name).splitlines()) == 1

    intent = f"supersedes: note-b@{version_b}\n"
    _note(store, "note-c", "draft", intent, body="")
    for name in ("rule-a", "rule-b"):
        assert _history(store, capsys, name).startswith(f"{name} [active]")
    assert "note-b -> note-c" in _document(store, capsys, "note-c", 1)

    _rule_note(store, "note-c", "rule-c", extra=intent)
    for name in ("rule-a", "rule-b", "rule-c"):
        out = _history(store, capsys, name, 1)
        assert "note-b -> note-c (pending replacement)" in out
        assert [row.split()[0] for row in _rows(out)] == [name]
    _history(store, capsys, "rule-x")


def test_every_source_document_of_a_decision_chain_is_checked(store, capsys):
    _write(store, "note-a", "[{id: rule-a, status: superseded, superseded_by: rule-b}]")
    version = _rule_note(store, "note-b", "rule-b")
    _note(store, "note-c", extra=f"supersedes: note-b@{version}\n")
    out = _history(store, capsys, "rule-a", 1)
    assert [row.split(" |")[0] for row in _rows(out)] == [
        "rule-a [superseded] -> rule-b", f"rule-b {UNCONFIRMED}"]
    assert out.count("note-b -> note-c (pending replacement)") == 1


FIRST = """
  - {id: rule-start, status: superseded, superseded_by: rule-a}
  - {id: rule-a, status: superseded, superseded_by: rule-b}"""
BAD = "{id: rule-bad, status: invalid}"
REPEATED = "{id: rule-a, status: superseded, superseded_by: rule-c}"


@pytest.mark.parametrize("fields, decisions", [
    ("id: {name}", f"[{BAD}, {REPEATED}]"),
    ("id: {name}", f"[{REPEATED}, {BAD}]"),
    ("id: {name}", "[{id: rule-a, id: rule-z, status: active}]"),
    ("id: {name}", f"[{REPEATED}]\ndecisions: []"),
    ("id: another-note", f"[{REPEATED}]"),
], ids=["after-error", "before-error", "repeated-key", "repeated-list", "bad-metadata"])
@pytest.mark.parametrize("name", ["doc-two", "aaa-two"])
def test_a_repeated_id_in_an_invalid_record_stops_the_chain(store, capsys, name, fields, decisions):
    _write(store, "doc-first", FIRST + """
  - {id: rule-b, status: active}
  - {id: rule-c, status: active}""")
    write_file(
        store / "sessions", f"{name}.md",
        f"---\n{fields.format(name=name)}\nstatus: active\ndecisions: {decisions}\n---\n\nBeacon.\n",
    )
    out = _history(store, capsys, "rule-start", 1)
    assert [row.split(" |")[0] for row in _rows(out)] == ["rule-start [superseded] -> rule-a"]
    assert f"{name}.md" in out
    assert _rows(_history(store, capsys, "rule-a", 1)) == []


def test_a_repeated_id_in_conflicting_copies_stops_the_chain(store, capsys):
    _write(store, "doc-first", FIRST + "\n  - {id: rule-b, status: active}")
    path = _write(store, "doc-two", f"[{REPEATED}]")
    write_file(store / "sessions", "copy.md", path.read_text(encoding="utf-8") + "More.\n")
    out = _history(store, capsys, "rule-start", 1)
    assert [row.split()[0] for row in _rows(out)] == ["rule-start"]
    assert _rows(_history(store, capsys, "rule-a", 1)) == []


@pytest.mark.parametrize("entries", [f"[{BAD}, {REPEATED}]", f"[{REPEATED}, {BAD}]"])
def test_an_id_from_an_invalid_list_is_not_reported_as_missing(store, capsys, entries):
    _write(store, "doc-two", entries)
    out = _history(store, capsys, "rule-a", 1)
    assert "incomplete history of rule-a" in out and "not found" not in out and _rows(out) == []


@pytest.mark.parametrize("swap", [False, True])
def test_a_repeated_id_does_not_make_its_neighbour_cyclic(store, capsys, swap):
    _write(store, "doc-first", FIRST)
    entries = ["{id: rule-b, status: superseded, superseded_by: rule-a}", "{id: rule-b, status: active}"]
    _write(store, "doc-two", f"[{', '.join(entries[::-1] if swap else entries)}]")
    for name in ("rule-start", "rule-a"):
        out = _history(store, capsys, name, 1)
        assert [row.split(" |")[0] for row in _rows(out)] == [
            "rule-start [superseded] -> rule-a", "rule-a [superseded] -> rule-b"]
        assert "duplicate decision id rule-b" in out
    assert _rows(_history(store, capsys, "rule-b", 1)) == []


_CLAIM = "status: superseded, superseded_by: rule-c"
_MERGED = f"decisions: [{{<<: {{id: rule-a}}, {_CLAIM}}}]"


def _competing(store, capsys, fields):
    _write(store, "doc-first", FIRST + """
  - {id: rule-b, status: active}
  - {id: rule-c, status: active}
  - {id: rule-free, status: active}""")
    write_file(store / "sessions", "doc-two.md", f"---\nid: doc-two\n{fields}\n---\n\nSecret text.\n")
    return [
        [row.split(" |")[0] for row in _rows(_history(store, capsys, name, 1))]
        for name in ("rule-start", "rule-a", "rule-free")
    ]


@pytest.mark.parametrize("fields", [
    "status: active\ndecisions:\n  id: rule-a\n  status: superseded\n  superseded_by: rule-c",
    f"status: active\n{_MERGED}\ndecisions: []",
    f"status: active\ndecisions: []\n{_MERGED}",
    f"status: active\n<<: {{decisions: [{{id: rule-a, {_CLAIM}}}]}}",
    f"status: active\ndecisions: {{rule-a: {{{_CLAIM}}}}}",
    f"status: active\ndecisions: [[{{id: rule-a, {_CLAIM}}}]]",
    f"status: active\nstatus: draft\ndecisions: [{{id: rule-a, {_CLAIM}}}]",
    f"status: draft\nstatus: active\ndecisions: [{{id: rule-a, {_CLAIM}}}]",
], ids=["no-dash", "merge-first", "merge-last", "merged-field", "keyed-by-id", "nested-list",
        "draft-last", "active-last"])
def test_a_competing_entry_stops_the_chain_however_it_is_malformed(store, capsys, fields):
    assert _competing(store, capsys, fields) == [
        ["rule-start [superseded] -> rule-a"], [], [f"rule-free {UNCONFIRMED}"]]


def test_only_declared_ids_of_an_invalid_list_stop_the_chain(store, capsys):
    start, direct, free = _competing(store, capsys, (
        "status: active\ndecisions:\n"
        "  - &loop [*loop]\n"
        "  - {id: rule-z, status: superseded, superseded_by: rule-a, info: {id: rule-a}}"))
    assert start == direct and len(start) == 3
    assert free == [f"rule-free {UNCONFIRMED}"]


@pytest.mark.parametrize("valid", [True, False])
def test_a_draft_never_makes_a_published_decision_ambiguous(store, capsys, valid):
    _write(store, "doc-first", FIRST + "\n  - {id: rule-b, status: active}")
    extra = "" if valid else "superseded_by: bad\n"
    _write(store, "doc-two", f"[{{id: rule-a, {_CLAIM}, reason: Hidden}}]", "draft", extra)
    out = _history(store, capsys, "rule-a", 0 if valid else 1)
    assert [row.split()[0] for row in _rows(out)] == ["rule-start", "rule-a", "rule-b"]
    assert "Hidden" not in out and "rule-c" not in out
