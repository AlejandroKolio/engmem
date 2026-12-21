import pytest

from support import rpc
from support.docs import write_file

from engmem.cli import main


def _note(store, name, *, title="Beacon", status="active", repo="north",
          body="## Decision Log\n\nUse the calibrated clock.", extra=""):
    write_file(
        store / "sessions", f"{name}.md",
        f"---\nid: {name}\ntitle: {title}\nstatus: {status}\nrepos: [{repo}]\n"
        f"{extra}---\n\n{body}\n",
    )


@pytest.mark.parametrize("role", [False, True])
def test_word_forms_are_weak_scoped_and_excluded_from_exact_search(store, capsys, role):
    _note(store, "signal-one", title="Защита от повторной обработки")
    _note(store, "signal-two", title="Повторная обработка", repo="south")
    query = "повторная обработка"
    tool = "engmem_search_by_role" if role else "engmem_search"
    options = ["--role", "decisions"] if role else []
    args = {"query": query, "repo": "north"}
    if role:
        args["role"] = "decisions"

    for exact in (False, True):
        flags = ["--exact"] if exact else []
        assert main(["search", query, "--store", str(store), "--repo", "north",
                     *options, *flags]) == 0
        cli = capsys.readouterr().out
        result, error = rpc.call(store, name=tool, arguments={**args, "exact": exact})
        assert not error
        for output in (cli, rpc.text(result)):
            assert "signal-two" not in output
            assert ("signal-one" in output) == (not exact)
            assert ("weak candidate: word forms" in output) == (not exact)
            if not exact:
                assert "повторной обработки" in output
                if role:
                    assert "calibrated clock" in output
        rows = rpc.telemetry_lines(store)
        assert len(rows) == (4 if exact else 2)
        for row in rows[-2:]:
            assert row.get("weak_only", False) == (not exact)


@pytest.mark.parametrize("fields", [
    {"body": "## Retries\n\nUse a delay."},
    {"body": "## Decision Log\n\nLimit retries per day."},
    {"extra": "aliases: [retries]\n"},
], ids=["heading", "body", "alias"])
def test_english_word_forms_name_the_evidence(store, capsys, fields):
    _note(store, "signal-one", **fields)
    assert main(["search", "retry", "--store", str(store)]) == 0
    out = capsys.readouterr().out
    assert "signal-one" in out
    assert "weak candidate: word forms" in out
    assert "retries" in out.lower()


def test_role_projection_cannot_turn_a_literal_hit_into_a_word_form_lookup(store, capsys):
    _note(store, "signal-one", title="Retry", body="## Lessons Learned\n\nUse a delay.")
    _note(store, "signal-two", title="Retries")
    assert main(["search", "retry", "--role", "decisions", "--store", str(store)]) == 0
    out = capsys.readouterr().out
    assert "signal-two" not in out and "word forms" not in out


def test_word_forms_do_not_surface_drafts_or_retired_notes(store, capsys):
    _note(store, "signal-one", title="Retries", status="draft")
    _note(store, "signal-two", title="Retries", status="superseded",
          extra="superseded_by: signal-three\n")
    _note(store, "signal-three", title="Retries")
    assert main(["search", "retry", "--store", str(store)]) == 0
    out = capsys.readouterr().out
    assert "signal-one" not in out and "signal-two" not in out
    assert "signal-three" in out and "weak candidate: word forms" in out


def test_literal_redirect_prevents_word_form_lookup(store, capsys):
    _note(store, "signal-one", title="Retry", status="superseded",
          extra="superseded_by: signal-two\n")
    _note(store, "signal-two")
    _note(store, "signal-three", title="Retries")
    assert main(["search", "retry", "--store", str(store)]) == 0
    out = capsys.readouterr().out
    assert "signal-one" in out and "signal-two" in out
    assert "signal-three" not in out and "word forms" not in out
