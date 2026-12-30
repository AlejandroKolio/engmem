"""B14: a query that is a record's whole id leads with that record, at any store size."""

import pytest

from support.docs import write_file
from support.search import run_search

from engmem.output import _selected
from engmem.scoring import Scope, search
from engmem.spine import load_store
from engmem.staging import version_of

TARGET = "1000001-response-cache"


@pytest.fixture
def sessions(tmp_path):
    folder = tmp_path / "sessions"
    folder.mkdir()
    return folder


def _write(root, name, body="Nothing to see.", *, doc_id=None, status="active", extra="",
           repo="harbor", title=None, entity="Lantern", date="2026-01-01"):
    doc_id = doc_id or name
    return write_file(root, f"{name}.md", (
        f"---\nid: {doc_id}\ntitle: {title or name}\nstatus: {status}\nrepos: [{repo}]\n"
        f"date: {date}\ntask_date: {date}\nentities: [{entity}]\n{extra}---\n\n"
        f"## Decision Log\n\n{body}\n"
    ))


def _distract(root, count):
    for index in range(count):
        body = f"Short note {index}." if index else f"{TARGET} {TARGET}"
        _write(root, f"{2000000 + index}-other-note", body, title=f"Other {index}",
               entity=f"Thing{index}")


def _shown(outcome):
    return [entry.hit.doc.id for entry in _selected(outcome)[0]]


@pytest.mark.parametrize("count", [20, 150, 400])
@pytest.mark.parametrize("exact", [False, True])
def test_the_whole_id_leads_among_notes_that_quote_it(tmp_path, count, exact):
    _write(tmp_path, TARGET, title="Lamp", entity="Lamp")
    _distract(tmp_path, count)
    docs = load_store(tmp_path).docs
    for query in (TARGET, f"  {TARGET.upper()} "):
        outcome = search(docs, query, exact=exact)
        assert _shown(outcome)[0] == TARGET and not outcome.hits[0].weak


@pytest.mark.parametrize("count", [20, 150, 400])
def test_a_replaced_id_leads_to_its_confirmed_successor(tmp_path, count):
    _write(tmp_path, TARGET, status="superseded", extra="superseded_by: 1000002-lamp-rule\n")
    _write(tmp_path, "1000002-lamp-rule", title="Lamp", entity="Lamp")
    _distract(tmp_path, count)
    outcome = search(load_store(tmp_path).docs, TARGET)
    assert _shown(outcome)[0] == "1000002-lamp-rule"
    assert TARGET in [note.doc.id for note in _selected(outcome)[1]]


@pytest.mark.parametrize("successor", ["draft", "actve", "missing", "other-predecessor", "outside"])
def test_an_unconfirmed_successor_is_never_promoted(tmp_path, successor):
    new = "1000002-lamp-rule"
    _write(tmp_path, TARGET, status="superseded", extra=f"superseded_by: {new}\n")
    if successor in ("draft", "actve"):
        _write(tmp_path, new, status=successor, title="Lamp", entity="Lamp")
    if successor == "other-predecessor":
        _write(tmp_path, new, title="Lamp", entity="Lamp",
               extra="supersedes: 1000009-moon@0123456789abcdef\n")
    if successor == "outside":
        _write(tmp_path, new, title="Lamp", entity="Lamp", repo="beacon")
    _distract(tmp_path, 20)
    outcome = search(load_store(tmp_path).docs, TARGET, Scope(repos=("harbor",)))
    assert new not in _shown(outcome)
    assert TARGET in [note.doc.id for note in _selected(outcome)[1]]


def test_a_strict_scope_never_names_the_outside_successor(tmp_path, sessions, capsys):
    _write(sessions, TARGET, status="superseded", extra="superseded_by: 1000002-lamp-rule\n")
    _write(sessions, "1000002-lamp-rule", repo="beacon")
    _distract(sessions, 20)
    code, out, _ = run_search(
        tmp_path, TARGET, "--repo", "harbor", "--strict-repo", capsys=capsys)
    assert code == 0
    assert f"{TARGET}: superseded (successor unavailable)" in out and "lamp-rule" not in out


def test_a_conflicting_id_is_not_promoted(tmp_path, sessions, capsys):
    _write(sessions, TARGET, "One.")
    _write(sessions, "copy", "Two.", doc_id=TARGET)
    _distract(sessions, 20)
    code, out, _ = run_search(tmp_path, TARGET, capsys=capsys)
    assert code == 0
    assert f"conflict: different files share the id {TARGET}" in out
    assert f"### {TARGET}" not in out


def test_a_pending_replacement_keeps_its_warning(tmp_path, sessions, capsys):
    old = _write(sessions, TARGET, title="Lamp")
    _write(sessions, "1000002-lamp-rule", title="Lamp two",
           extra=f"supersedes: {TARGET}@{version_of(old.read_bytes())}\n")
    _distract(sessions, 150)
    code, out, _ = run_search(tmp_path, TARGET, capsys=capsys)
    assert code == 0
    assert out.index(f"### {TARGET}") == out.index("###")
    assert f"replacement not finished: {TARGET} -> 1000002-lamp-rule" in out


def test_a_newer_near_duplicate_does_not_hide_the_named_record(tmp_path):
    _write(tmp_path, TARGET, title="Lamp", entity="Lamp")
    _write(tmp_path, "1000005-lamp-again", f"After {TARGET}.", title="Lamp", entity="Lamp",
           date="2026-03-01")
    shown = _shown(search(load_store(tmp_path).docs, TARGET))
    assert shown == [TARGET, "1000005-lamp-again"]


@pytest.mark.parametrize("query", ["response cache", "1000001", f"{TARGET} lantern"])
def test_free_text_keeps_the_ordinary_ranking(tmp_path, query, monkeypatch):
    from engmem import scoring

    _write(tmp_path, TARGET, title="Lamp", entity="Lamp")
    _distract(tmp_path, 150)
    docs = load_store(tmp_path).docs
    now = search(docs, query)
    monkeypatch.setattr(scoring, "_lead_with_named", lambda outcome, *_: outcome)
    before = search(docs, query)
    assert [(h.doc.id, h.score) for h in now.hits] == [(h.doc.id, h.score) for h in before.hits]


def test_a_successor_without_a_body_is_not_promoted(tmp_path, sessions, capsys):
    new = "1000002-lamp-rule"
    _write(sessions, TARGET, status="superseded", extra=f"superseded_by: {new}\n")
    write_file(sessions, f"{new}.md", f"---\nid: {new}\ntitle: Lamp\nstatus: active\n---\n")
    assert new not in _shown(search(load_store(sessions).docs, TARGET))
    from engmem.cli import main

    assert main(["read", TARGET, "--store", str(tmp_path)]) == 0
    assert f"no current record: successor {new} has no body" in capsys.readouterr().out


def test_a_rival_claim_on_a_replaced_id_is_still_named(tmp_path, sessions, capsys):
    old = _write(sessions, TARGET, title="Lamp")
    claim = f"supersedes: {TARGET}@{version_of(old.read_bytes())}\n"
    _write(sessions, TARGET, status="superseded", extra="superseded_by: 1000002-lamp-rule\n")
    _write(sessions, "1000002-lamp-rule", title="Lamp two", extra=claim)
    _write(sessions, "1000003-moon-rule", title="Moon", extra=claim)
    _distract(sessions, 150)
    code, out, _ = run_search(tmp_path, TARGET, capsys=capsys)
    assert code == 0
    assert out.index("### 1000002-lamp-rule") == out.index("###")
    assert f"replacement not finished: {TARGET} -> 1000003-moon-rule" in out


def test_a_pending_claim_on_the_successor_is_named_beside_it(tmp_path, sessions, capsys):
    _write(sessions, TARGET, status="superseded", extra="superseded_by: 1000002-lamp-rule\n")
    new = _write(sessions, "1000002-lamp-rule", title="Lamp two")
    _write(sessions, "1000003-moon-rule", title="Moon",
           extra=f"supersedes: 1000002-lamp-rule@{version_of(new.read_bytes())}\n")
    code, out, _ = run_search(tmp_path, TARGET, capsys=capsys)
    assert code == 0
    assert "replacement not finished: 1000002-lamp-rule -> 1000003-moon-rule" in out
