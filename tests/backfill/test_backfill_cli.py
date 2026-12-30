"""CLI-surface tests for `engmem backfill`: flags, the confirmation prompt, and the end-to-end
evidence scenarios."""

from __future__ import annotations


import pytest

from support.platform import requires_symlinks

from engmem import commands
from engmem.cli import main
from engmem.scoring import search
from engmem.spine import load_store

LEGACY_WIDGET_CACHE = """# Knowledge Base — Widget Cache Warmup

- Date:        2026-05-04
- Status:      Delivered
- Repos:       widget-cache, platform-core

## Executive Summary

The warmup job preloads WidgetCache on boot.

## Search Keywords

- **Classes:** `WidgetCache`, `WidgetCacheWarmer`, CacheWarmer
- **Endpoints:** /api/v1/widgets · /api/v1/widgets/{id}
- **Concepts:** cold start, cache warmup (background job)

## 13. Future LLM Context (cold-start primer)

WidgetCacheWarmer runs once at startup and populates WidgetCache.
"""

LEGACY_MQ_SWEEPER = """# Knowledge Base — MQ Message Sweeper Policy

- Date: 2026-06-10
- Status: In progress

## Executive Summary

SweeperJob deletes messages past their TTL from the MQ store.

## Search Keywords

Classes: SweeperJob; SweeperPolicy
Endpoints: N/A
Notes: sweeper, cleanup job, TTL

See also [Widget Cache Warmup](widget-cache-warmup.md) for the shared
scheduling primitive.
"""

LEGACY_NO_KEYWORDS = """# Cache Invalidation Notes

- Date: 2026-04-01

## Notes

Plain prose only, no keyword list — nothing here is structured enough to
parse mechanically.
"""

COMPLETE_DOC = """---
id: response-cache-complete
title: Response Cache API
date: 2026-07-01
task_date: 2026-07-01
status: active
superseded_by:
backfilled: false
tags: [platform, caching]
entities: [ResponseCacheController, ResponseCache, ETag, TTL]
related: []
covers_files: [ResponseCacheController.java]
verified_at_commit: abc1234
capture_minutes: 12
---

## Decision Log

Chose ETag over Last-Modified for cache validation.
"""


@pytest.fixture
def store(tmp_path):
    store_dir = tmp_path / "store"
    sessions = store_dir / "sessions"
    sessions.mkdir(parents=True)
    (sessions / "widget-cache-warmup.md").write_text(LEGACY_WIDGET_CACHE, encoding="utf-8")
    (sessions / "mq-sweeper-policy.md").write_text(LEGACY_MQ_SWEEPER, encoding="utf-8")
    (sessions / "cache-invalidation-notes.md").write_text(LEGACY_NO_KEYWORDS, encoding="utf-8")
    (sessions / "response-cache-complete.md").write_text(COMPLETE_DOC, encoding="utf-8")
    return store_dir


def _run(args, capsys, monkeypatch=None, answer=None):
    if monkeypatch is not None and answer is not None:
        monkeypatch.setattr("builtins.input", lambda prompt="": answer)
    exit_code = main(["backfill", *args])
    captured = capsys.readouterr()
    return exit_code, captured.out, captured.err


# ---------------------------------------------------------------------------
# dry-run: proposals are shown, nothing is written
# ---------------------------------------------------------------------------


def test_dry_run_shows_proposal_and_writes_nothing(store, capsys):
    path = store / "sessions" / "widget-cache-warmup.md"
    before = path.read_bytes()

    exit_code, out, err = _run(["--id", "widget-cache-warmup", "--dry-run", "--store", str(store)], capsys)

    assert exit_code == 0
    assert "widget-cache-warmup" in out
    assert "WidgetCache" in out
    assert "<- " in out  # every field's provenance is shown
    assert "dry run" in out
    assert path.read_bytes() == before


def test_dry_run_all_shows_every_degraded_document_and_skips_the_complete_one(store, capsys):
    exit_code, out, err = _run(["--all", "--dry-run", "--store", str(store)], capsys)

    assert exit_code == 0
    assert "widget-cache-warmup" in out
    assert "mq-sweeper-policy" in out
    assert "cache-invalidation-notes" in out
    # the already-complete document is never even proposed for --all
    assert "response-cache-complete" not in out


def test_id_not_found_fails_loud(store, capsys):
    exit_code, out, err = _run(["--id", "does-not-exist", "--dry-run", "--store", str(store)], capsys)

    assert exit_code == 2
    assert "does-not-exist" in out
    assert "error" in out


# ---------------------------------------------------------------------------
# the already-complete document: untouched, said so explicitly
# ---------------------------------------------------------------------------


def test_already_complete_document_reports_nothing_to_backfill_and_is_untouched(store, capsys):
    path = store / "sessions" / "response-cache-complete.md"
    before = path.read_bytes()

    exit_code, out, err = _run(
        ["--id", "response-cache-complete", "--store", str(store)], capsys
    )

    assert exit_code == 0
    assert "spine already complete" in out
    assert "nothing to write" in out
    assert path.read_bytes() == before


# ---------------------------------------------------------------------------
# confirmation interaction: cancel vs confirm vs --yes
# ---------------------------------------------------------------------------


def test_declining_the_confirmation_writes_nothing(store, capsys, monkeypatch):
    path = store / "sessions" / "widget-cache-warmup.md"
    before = path.read_bytes()

    exit_code, out, err = _run(
        ["--id", "widget-cache-warmup", "--store", str(store)],
        capsys,
        monkeypatch=monkeypatch,
        answer="n",
    )

    assert exit_code == 0
    assert "cancelled" in out
    assert path.read_bytes() == before


def test_confirming_writes_the_document(store, capsys, monkeypatch):
    path = store / "sessions" / "widget-cache-warmup.md"
    before = path.read_bytes()

    exit_code, out, err = _run(
        ["--id", "widget-cache-warmup", "--store", str(store)],
        capsys,
        monkeypatch=monkeypatch,
        answer="y",
    )

    assert exit_code == 0
    assert "backfilled" in out
    assert path.read_bytes() != before


def test_yes_flag_skips_the_prompt_entirely(store, capsys, monkeypatch):
    # if the prompt were still consulted, an unset/absent answer would raise
    # or hang — patch input to explode, proving --yes never calls it
    def _boom(prompt=""):
        raise AssertionError("input() must not be called when --yes is passed")

    monkeypatch.setattr("builtins.input", _boom)

    exit_code, out, err = _run(["--id", "widget-cache-warmup", "--yes", "--store", str(store)], capsys)

    assert exit_code == 0
    assert "--yes" in out
    assert "backfilled" in out


def test_end_of_input_at_the_prompt_is_a_decline(store, capsys, monkeypatch):
    """stdin closed — `backfill --all` behind a pipe, or a cron job with no terminal. An
    unanswered [y/N] is a "no", not a failure, so it exits 0 like typing `n` does."""

    def _raise(prompt=""):
        raise EOFError()

    monkeypatch.setattr("builtins.input", _raise)
    path = store / "sessions" / "widget-cache-warmup.md"
    before = path.read_bytes()

    exit_code, out, err = _run(["--id", "widget-cache-warmup", "--store", str(store)], capsys)

    assert exit_code == 0
    assert "cancelled" in out
    assert path.read_bytes() == before


def test_an_interrupt_at_the_prompt_exits_130_and_writes_nothing(store, capsys, monkeypatch):
    """Ctrl-C is not a decline: exit 0 would run the next command of
    `engmem backfill --all && deploy.sh` because the user pressed Ctrl-C."""

    def _raise(prompt=""):
        raise KeyboardInterrupt()

    monkeypatch.setattr("builtins.input", _raise)
    path = store / "sessions" / "widget-cache-warmup.md"
    before = path.read_bytes()

    exit_code, out, err = _run(["--id", "widget-cache-warmup", "--store", str(store)], capsys)

    assert exit_code == 130
    # a traceback here reads as a crash partway through a write — the one outcome this
    # command's staging exists to make impossible
    assert "interrupted" in out and "interrupted" in err
    assert path.read_bytes() == before


# ---------------------------------------------------------------------------
# full evidence run: --all --yes, then verify every claim in the task brief
# ---------------------------------------------------------------------------


def test_all_yes_backfills_every_degraded_document(store, capsys):
    exit_code, out, err = _run(["--all", "--yes", "--store", str(store)], capsys)

    assert exit_code == 0
    assert "3 document(s) written, 0 failed" in out

    result = load_store(store / "sessions")
    assert result.errors == []
    by_id = {d.id: d for d in result.docs}

    assert by_id["widget-cache-warmup"].spine_complete is True
    assert by_id["mq-sweeper-policy"].spine_complete is True
    # the already-complete document was never touched by --all in the first place
    assert by_id["response-cache-complete"].spine_complete is True

    assert by_id["widget-cache-warmup"].backfilled is True
    assert "WidgetCache" in by_id["widget-cache-warmup"].entities
    assert "SweeperJob" in by_id["mq-sweeper-policy"].entities
    # the document with no Search Keywords section still gets the rest of its spine filled
    # in, but `entities` is left unset, not written empty — it stays degraded until a human
    # names its identifiers, which is what the printed note asks for
    assert by_id["cache-invalidation-notes"].entities == []
    assert by_id["cache-invalidation-notes"].spine_complete is False
    assert by_id["cache-invalidation-notes"].degraded_fields == ["entities"]
    assert by_id["cache-invalidation-notes"].backfilled is True

    # related, derived from the markdown link in mq-sweeper-policy's body
    assert "widget-cache-warmup" in by_id["mq-sweeper-policy"].related


def test_body_is_byte_identical_after_the_real_write(store, capsys):
    path = store / "sessions" / "widget-cache-warmup.md"
    original_full_text = path.read_text(encoding="utf-8")

    _run(["--id", "widget-cache-warmup", "--yes", "--store", str(store)], capsys)

    after_text = path.read_text(encoding="utf-8")
    lines = after_text.splitlines(keepends=True)
    closing = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    body_after = "".join(lines[closing + 1:])
    assert body_after == original_full_text


def test_already_complete_document_untouched_across_an_all_yes_run(store, capsys):
    path = store / "sessions" / "response-cache-complete.md"
    before = path.read_bytes()

    _run(["--all", "--yes", "--store", str(store)], capsys)

    assert path.read_bytes() == before


def test_rerunning_all_yes_after_a_backfill_is_a_noop(store, capsys):
    _run(["--all", "--yes", "--store", str(store)], capsys)
    sessions = store / "sessions"
    snapshot = {p.name: p.read_bytes() for p in sessions.iterdir()}

    exit_code, out, err = _run(["--all", "--yes", "--store", str(store)], capsys)

    assert exit_code == 0
    assert "nothing to write" in out
    for p in sessions.iterdir():
        assert p.read_bytes() == snapshot[p.name]


def test_the_entities_note_keeps_being_reported_until_a_human_acts(store, capsys):
    """The document with no keywords section stays on the `--all` list with its note, rather
    than being silently declared complete with an empty `entities`."""
    _run(["--all", "--yes", "--store", str(store)], capsys)

    exit_code, out, err = _run(["--all", "--dry-run", "--store", str(store)], capsys)

    assert exit_code == 0
    assert "cache-invalidation-notes" in out
    assert "no 'Search Keywords' section" in out
    assert "nothing left to write — see the note below" in out


def test_adding_the_missing_section_makes_the_rerun_fill_entities(store, capsys):
    """End to end over the CLI: the note's own instructions have to work."""
    _run(["--all", "--yes", "--store", str(store)], capsys)
    path = store / "sessions" / "cache-invalidation-notes.md"
    path.write_text(
        path.read_text(encoding="utf-8")
        + "\n## Search Keywords\n\n**Classes:** `CacheInvalidator`\n",
        encoding="utf-8",
    )

    exit_code, out, err = _run(["--all", "--yes", "--store", str(store)], capsys)

    assert exit_code == 0
    doc = next(d for d in load_store(store / "sessions").docs if d.id == "cache-invalidation-notes")
    assert doc.entities == ["CacheInvalidator"]
    assert doc.spine_complete is True

    # and with nothing degraded left, `--all` takes the "no targets at all" branch
    exit_code, out, err = _run(["--all", "--yes", "--store", str(store)], capsys)
    assert exit_code == 0
    assert "all already have a complete spine" in out


def test_the_prompt_counts_writable_documents_not_printed_blocks(store, capsys, monkeypatch):
    """A document can be listed with only a note and no field to write, so the count of what
    would be written is a subset of what was printed — the prompt must not claim otherwise."""
    _run(["--all", "--yes", "--store", str(store)], capsys)
    path = store / "sessions" / "widget-cache-warmup.md"
    path.write_text(
        path.read_text(encoding="utf-8").replace("id: widget-cache-warmup\n", ""),
        encoding="utf-8",
    )

    prompts: list[str] = []
    monkeypatch.setattr("builtins.input", lambda prompt: prompts.append(prompt) or "n")
    exit_code, out, err = _run(["--all", "--store", str(store)], capsys)

    assert exit_code == 0
    # two documents printed, only one of them writable
    assert "cache-invalidation-notes" in out and "widget-cache-warmup" in out
    assert prompts == ["Write the 1 document(s) with fields to write? [y/N]: "]


def test_search_score_improves_once_entities_are_backfilled(store, capsys):
    sessions = store / "sessions"

    before_docs = load_store(sessions).docs
    before_outcome = search(before_docs, "WidgetCache")
    before_hit = next(h for h in before_outcome.hits if h.doc.id == "widget-cache-warmup")
    before_score = before_hit.score
    assert "entities" not in before_hit.matched_fields

    _run(["--id", "widget-cache-warmup", "--yes", "--store", str(store)], capsys)

    after_docs = load_store(sessions).docs
    after_outcome = search(after_docs, "WidgetCache")
    after_hit = next(h for h in after_outcome.hits if h.doc.id == "widget-cache-warmup")

    assert "entities" in after_hit.matched_fields
    assert after_hit.score > before_score


def test_a_document_edited_while_the_prompt_waits_is_reported_not_written(store, capsys, monkeypatch):
    """The window the staleness check exists for: the author is free to edit while the prompt
    waits."""
    path = store / "sessions" / "cache-invalidation-notes.md"

    def answer_and_edit(prompt=""):
        path.write_text(
            path.read_text(encoding="utf-8") + "\n## Search Keywords\n\n`CacheInvalidator`\n",
            encoding="utf-8",
        )
        return "y"

    monkeypatch.setattr("builtins.input", answer_and_edit)
    exit_code, out, err = _run(["--id", "cache-invalidation-notes", "--store", str(store)], capsys)

    assert exit_code == 2
    assert "changed on disk" in err
    assert "0 document(s) written, 1 failed" in out
    # the author's edit is still there, and the document still has no front matter
    assert "CacheInvalidator" in path.read_text(encoding="utf-8")
    assert not path.read_text(encoding="utf-8").startswith("---")


@requires_symlinks
def test_a_symlinked_sessions_directory_is_refused(tmp_path, capsys):
    """A git checkout carries a symlinked directory as readily as a symlinked file."""
    store = tmp_path / "store"
    store.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    doc = outside / "widget-cache-warmup.md"
    doc.write_text("# Widget Cache Warmup\n\n- Repos: widget-cache\n", encoding="utf-8")
    (store / "sessions").symlink_to(outside)
    before = doc.read_bytes()

    exit_code, out, err = _run(["--all", "--yes", "--store", str(store)], capsys)

    assert exit_code == 2
    assert "does not resolve to" in err and "refusing to write" in err
    assert doc.read_bytes() == before


def test_a_target_unreadable_at_proposal_time_is_reported_not_raised(store, capsys, monkeypatch):
    """`propose_backfill` reads the file again, after `load_store` already did."""
    real_propose = commands.propose_backfill

    def propose_or_fail(doc):
        if doc.id == "widget-cache-warmup":
            raise FileNotFoundError(2, "No such file or directory", str(doc.path))
        return real_propose(doc)

    monkeypatch.setattr(commands, "propose_backfill", propose_or_fail)
    exit_code, out, err = _run(["--all", "--yes", "--store", str(store)], capsys)

    assert exit_code == 2
    assert "widget-cache-warmup: could not read" in err
    # the other degraded documents were still written
    assert "2 document(s) written, 1 failed" in out


def test_an_unreadable_target_costs_the_dry_run_its_exit_code(store, capsys, monkeypatch):
    """`--dry-run` is what a `--dry-run && --yes` script gates on."""
    real_propose = commands.propose_backfill

    def propose_or_fail(doc):
        if doc.id == "widget-cache-warmup":
            raise PermissionError(13, "Permission denied", str(doc.path))
        return real_propose(doc)

    monkeypatch.setattr(commands, "propose_backfill", propose_or_fail)
    exit_code, out, err = _run(["--all", "--dry-run", "--store", str(store)], capsys)

    assert exit_code == 2
    assert "widget-cache-warmup: could not read" in err


def test_a_declined_confirmation_still_reports_a_read_failure(store, capsys, monkeypatch):
    """The read failed before the prompt; it is not what the human declined."""
    real_propose = commands.propose_backfill

    def propose_or_fail(doc):
        if doc.id == "widget-cache-warmup":
            raise PermissionError(13, "Permission denied", str(doc.path))
        return real_propose(doc)

    monkeypatch.setattr(commands, "propose_backfill", propose_or_fail)
    exit_code, out, err = _run(["--all", "--store", str(store)], capsys, monkeypatch, "n")

    assert "cancelled" in out
    assert exit_code == 2


def test_backfilling_a_ritual_document_keeps_the_ritual_count(tmp_path, capsys):
    """The freeze's story count is read off the ritual line; a backfill run must not move it."""
    from engmem import gate1, gate1_audit

    store = tmp_path / "store"
    sessions = store / "sessions"
    sessions.mkdir(parents=True)
    (sessions / "widget-cache-ritual.md").write_text(
        "---\nid: widget-cache-ritual\ntitle: Widget Cache Ritual\ndate: 2026-08-01\n"
        "status: active\ntags: [widget-cache]\nentities: [WidgetCache]\nrelated: []\n---\n\n"
        "## Pre-reg\n\nWarm the cache before traffic.\n",
        encoding="utf-8",
    )

    def ritual_counts():
        report = gate1_audit.evaluate(store, gate1.evaluate(store))
        return report.active_count, report.backfilled_count

    before = ritual_counts()
    exit_code, _out, _err = _run(["--id", "widget-cache-ritual", "--yes", "--store", str(store)], capsys)

    assert exit_code == 0
    assert load_store(sessions).docs[0].spine_complete, "backfill must actually have written"
    assert ritual_counts() == before == (1, 0)


@pytest.mark.parametrize("flag", ["--dry-run", "--yes"])
@pytest.mark.parametrize("status", [
    "## Status\n\nSuperseded by ADR 0002", "## Status\nRejected", "Status: Deprecated",
    "- Status: Proposed", "- Status: Unclear", "## Status\n", "## Status\nAccepted or Proposed",
    "- Status: Accepted\n\n## Status\nRejected", "## Status\nAccepted\nDeprecated",
    "## Status\nAccepted\n\n## Status\nProposed", "- Status: Superseded by [next](0002-new.md)",
])
def test_adr_with_unsafe_status_is_skipped_before_preview(store, capsys, status, flag):
    path = store / "sessions" / "0001-old.md"
    original = f"# Old\n\n{status}\n\n## Context\nRetry\n"
    path.write_text(original, encoding="utf-8")
    code, out, _ = _run(["--id", path.stem, flag, "--store", str(store)], capsys)
    assert code == 0
    assert "skipped" in out and "status" in out.lower()
    assert "status: active" not in out
    assert path.read_text(encoding="utf-8") == original


@pytest.mark.parametrize("status", ["## Status\n\nAccepted", "Status: Accepted", "- Status: Accepted", ""])
def test_accepted_or_unmarked_adr_can_be_backfilled(store, capsys, status):
    path = store / "sessions" / "0001-old.md"
    path.write_text(f"# Old\n\n{status}\n\n## Context\nRetry\n", encoding="utf-8")
    code, out, _ = _run(["--id", path.stem, "--yes", "--store", str(store)], capsys)
    assert code == 0
    assert "status: active" in path.read_text(encoding="utf-8")
    if status:
        assert "Accepted" in out


@pytest.mark.parametrize("name,status,accepted", [
    ("4711-themes", "- Status: Delivered", True),
    ("2026-01-02-rule", "- Status: Delivered 2026-01-02", True),
    ("support-policy", "- Status: Delivered (PR 12)", True),
    ("summary-note", "- Status: Delivered\n## 17. Status at a Glance\n| Status | Item |", True),
    ("1000001-response-cache", "- Status: Delivered", True),
    ("20261230-new-rule", "- Status: In progress", True),
    ("adr-policy", "## Status:\nRejected", False),
    ("policy-note", "| Status | Rejected |", False),
    ("policy-note", "- Status: Delivered, then rolled back", False),
    ("policy-note", "- Status: Active until rejected", False),
    ("0007-old", "## Status\nAccepted.", True),
    ("0007-old", "## Status\nAccepted (2026-12-29)", True),
])
def test_distinguish_adr_from_legacy_product_note(store, capsys, name, status, accepted):
    path = store / "sessions" / f"{name}.md"
    path.write_text(f"# Retry\n\n{status}\n\n## Context\nOrders\n", encoding="utf-8")
    code, out, _ = _run(["--id", name, "--yes", "--store", str(store)], capsys)
    assert code == 0
    assert ("status: active" in path.read_text(encoding="utf-8")) is accepted
    assert ("skipped" in out) is not accepted


@pytest.mark.parametrize("date_line", ["Date: 2020-05-04", "- Date: 2020-05-04"])
@pytest.mark.parametrize("ambiguous", [False, True])
def test_adr_pair_uses_source_date_and_only_a_unique_successor(tmp_path, capsys, date_line, ambiguous):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    old = sessions / "0001-old.md"
    original = f"# Old\n\n{date_line}\n\n## Status\nSuperseded by ADR 0002\n\n## Context\nOrders\n"
    old.write_text(original, encoding="utf-8")
    new = sessions / "0002-new.md"
    new.write_text("# New\n\nDate: 2021-06-05\n\n## Status\nAccepted\n\n## Context\nRetry\n",
                   encoding="utf-8")
    if ambiguous:
        (sessions / "0002-other.md").write_bytes(new.read_bytes())
    args = ["--all", "--store", str(tmp_path)]
    code, preview, _ = _run([*args, "--dry-run"], capsys)
    assert code == 0 and old.read_text(encoding="utf-8") == original
    assert ("superseded_by: 0002-new" in preview) is not ambiguous
    code, out, err = _run([*args, "--yes"], capsys)
    assert code == 0, (out, err)
    if ambiguous:
        assert "ambiguous" in preview and old.read_text(encoding="utf-8") == original
    else:
        text = old.read_text(encoding="utf-8")
        assert "status: superseded" in text and "superseded_by: 0002-new" in text
        assert "date: 2020-05-04" in text and "Date: 2020-05-04" in preview
    assert "date: 2021-06-05" in new.read_text(encoding="utf-8")
    before = {p: p.read_bytes() for p in sessions.iterdir()}
    assert _run([*args, "--yes"], capsys)[0] == 0
    assert before == {p: p.read_bytes() for p in sessions.iterdir()}


@pytest.mark.parametrize("cycle", [False, True])
def test_adr_chain_previews_and_publishes_tail_first(tmp_path, capsys, cycle):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    for i, status in enumerate(["Superseded by ADR 0002", "Superseded by ADR 0003",
                                "Superseded by ADR 0001" if cycle else "Accepted"], 1):
        (sessions / f"{i:04d}-rule.md").write_text(
            f"# Rule\n\n## Status\n{status}\n\n## Context\nOrders\n", encoding="utf-8"
        )
    for flag in ("--dry-run", "--yes"):
        code, result, err = _run(["--all", "--store", str(tmp_path), flag], capsys)
        assert code == 0, (result, err)
        if cycle:
            assert "cycle" in result and "nothing to write" in result
        else:
            assert result.index("0003-rule (") < result.index("0002-rule (") < result.index("0001-rule (")
    if cycle:
        assert all(p.read_bytes().startswith(b"# Rule") for p in sessions.iterdir())
    else:
        docs = {d.id: d for d in load_store(sessions).docs}
        assert docs["0001-rule"].superseded_by == "0002-rule"
        assert docs["0002-rule"].superseded_by == "0003-rule"
        assert docs["0003-rule"].status == "active"
