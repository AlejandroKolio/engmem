"""B13: a compound name is found whole, and part of one is not taken for the name."""

import pytest

from support.docs import write_file
from support.search import cli_search, mcp_search, run_search

from engmem.scoring import Scope, search
from engmem.spine import load_store


def _write(root, name, body="Nothing to see.", *, title="Report", entity="Lantern", repo="harbor"):
    write_file(root, f"{name}.md", (
        f"---\nid: {name}\ntitle: {title}\nstatus: active\nrepos: [{repo}]\ndate: 2026-01-01\n"
        f"task_date: 2026-01-01\nentities: [{entity}]\n---\n\n## Decision Log\n\n{body}\n"
    ))


def _hits(root, query, scope=None, **options):
    return {h.doc.id: h for h in search(load_store(root).docs, query, scope, **options).hits}


@pytest.mark.parametrize("written", ["WidgetCache", "widget_cache"])
@pytest.mark.parametrize("asked", ["WidgetCache", "widget_cache"])
@pytest.mark.parametrize("extra", ["", " timeout", " eviction", " lantern"])
def test_a_name_in_every_note_is_still_found(tmp_path, written, asked, extra):
    for name in ("alpha-one", "beta-two"):
        _write(tmp_path, name, f"Use {written} here with a timeout.")
    hits = _hits(tmp_path, asked + extra)
    assert hits.keys() == {"alpha-one", "beta-two"}
    assert not any(hit.weak for hit in hits.values())


@pytest.mark.parametrize("query", ["here", "Cache", "Widget"])
def test_common_words_and_fragments_are_still_filtered(tmp_path, query):
    for name in ("alpha-one", "beta-two"):
        _write(tmp_path, name, "Use WidgetCache here.")
    assert not _hits(tmp_path, query)


def test_a_longer_name_does_not_carry_the_shorter_one(tmp_path):
    _write(tmp_path, "alpha-one", "Use WidgetCache here.")
    _write(tmp_path, "beta-two", "Use LongerWidgetCache here.")
    hits = _hits(tmp_path, "WidgetCache")
    assert hits.keys() == {"alpha-one"}


@pytest.mark.parametrize("query", [
    "InvoiceService", "InvoiceService timeout", "InvoiceService table", "invoice_service",
    "invoice_service table",
])
def test_part_of_a_name_or_its_acronym_is_only_a_weak_candidate(tmp_path, query):
    _write(tmp_path, "prose-note", "This is a table.")
    _write(tmp_path, "auth-note", "The service checks.", entity="AuthService")
    for index in range(4):
        _write(tmp_path, f"other-{index}")
    hits = _hits(tmp_path, query)
    assert "auth-note" in hits
    assert all(hit.weak for hit in hits.values())


@pytest.mark.parametrize("query", ["DbPool", "db_pool", "DbPool timeout", "db_pool timeout"])
def test_either_spelling_ranks_the_name_above_its_common_part(tmp_path, query):
    _write(tmp_path, "camel-note", "DbPool closes idle links.")
    _write(tmp_path, "snake-note", "db_pool closes idle links.")
    _write(tmp_path, "pool-note", "The pool timeout is nine.", title="Pool")
    for index in range(4):
        _write(tmp_path, f"other-{index}")
    hits = _hits(tmp_path, query)
    assert set(list(hits)[:2]) == {"camel-note", "snake-note"}
    assert not hits["camel-note"].weak and not hits["snake-note"].weak
    assert hits["pool-note"].weak


def test_separate_words_and_exact_mode_keep_their_rules(tmp_path):
    _write(tmp_path, "camel-note", "DbPool closes idle links.")
    _write(tmp_path, "snake-note", "db_pool closes idle links.")
    _write(tmp_path, "pool-note", "The pool is empty.")
    for index in range(4):
        _write(tmp_path, f"other-{index}")
    assert not _hits(tmp_path, "db pool")["pool-note"].weak
    assert _hits(tmp_path, "DbPool", exact=True).keys() == {"camel-note"}
    assert _hits(tmp_path, "db_pool", exact=True).keys() == {"snake-note"}


def test_scope_decides_which_notes_make_a_name_common(tmp_path):
    for name in ("alpha-one", "beta-two"):
        _write(tmp_path, name, "Use WidgetCache here.")
    _write(tmp_path, "far-note", "Use WidgetCache here.", repo="beacon")
    hits = _hits(tmp_path, "WidgetCache timeout", Scope(repos=("harbor",), strict_repo=True))
    assert hits.keys() == {"alpha-one", "beta-two"}


def test_the_weak_line_says_only_part_of_the_name_matched(tmp_path, capsys):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    _write(sessions, "auth-note", "The service checks.", entity="AuthService")
    for index in range(4):
        _write(sessions, f"other-{index}")
    code, out, _ = run_search(tmp_path, "InvoiceService", capsys=capsys)
    assert code == 0
    line, = [line for line in out.splitlines() if line.startswith("weak candidate")]
    assert "partial compound name" in line and "0 of 1" in line
    assert "invoiceservice" not in line.casefold()


@pytest.mark.parametrize("lookup", [cli_search, mcp_search])
def test_warning_cannot_supply_a_missing_identifier_to_a_reader(tmp_path, capsys, lookup):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    _write(sessions, "raster-workers", "Send data to RasterPool then to the store.", title="Worker count",
           entity="RasterPool")
    for index in range(6):
        _write(sessions, f"other-{index}", title="Other")
    out = lookup(tmp_path, "ReportStore connection pool size client", capsys)
    assert "raster-workers" in out and "[weak candidate]" in out
    line, = [line for line in out.splitlines() if line.startswith("weak candidate:")]
    assert "reportstore" not in line.casefold()
    assert "partial compound name" in line and "1 of 5" in line and "pool" in line


@pytest.mark.parametrize("query", ["InvoiceService", "invoice_service", "InvoiceService timeout"])
def test_parts_standing_apart_are_not_the_name(tmp_path, query):
    _write(tmp_path, "apart-note", "The invoice leaves before any other service starts.")
    _write(tmp_path, "split-note", "The service starts.", title="Invoice")
    for index in range(6):
        _write(tmp_path, f"other-{index}")
    hits = _hits(tmp_path, query)
    assert hits.keys() == {"apart-note", "split-note"}
    assert all(hit.weak for hit in hits.values())


@pytest.mark.parametrize("text", ["invoice service", "invoice-service", "Invoice  Service"])
def test_parts_written_side_by_side_count_as_one_matched_word(tmp_path, text):
    _write(tmp_path, "prose-note", f"The {text} is slow.")
    for index in range(4):
        _write(tmp_path, f"other-{index}")
    assert not _hits(tmp_path, "InvoiceService")["prose-note"].weak
    assert _hits(tmp_path, "InvoiceService timeout")["prose-note"].weak


@pytest.mark.parametrize("name", ["InvoiceService", "invoice_service"])
def test_a_whole_name_is_an_identifier_in_a_long_query(tmp_path, name):
    _write(tmp_path, "target-note", f"Restart {name} first.")
    _write(tmp_path, "part-note", "Restart the service first.")
    for index in range(4):
        _write(tmp_path, f"other-{index}")
    hits = _hits(tmp_path, f"{name} deadline budget quota ceiling")
    assert not hits["target-note"].weak
    assert hits["part-note"].weak
