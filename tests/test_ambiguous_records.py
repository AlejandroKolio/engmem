"""B02: a record whose id or status cannot be trusted is named, never ranked or cited."""

from pathlib import Path

import pytest

from support import rpc
from support.docs import write_file
from support.search import run_search

from engmem.cli import main
from engmem.spine import load_store


def _note(
    sessions: Path, name: str, text: str, *, doc_id: str = "retry-policy",
    status: str | None = "active", repo: str = "orders", extra: str = "",
) -> Path:
    stated = "" if status is None else f"status: {status}\n"
    return write_file(sessions, f"{name}.md", (
        f"---\nid: {doc_id}\ntitle: {doc_id}\ndate: 2026-01-01\n{stated}{extra}"
        f"entities: [BeaconClient]\nrepos: [{repo}]\n---\n\n## Decision Log\n\n{text}\n"
    ))


@pytest.fixture
def sessions(tmp_path):
    folder = tmp_path / "sessions"
    folder.mkdir()
    return folder


def _search(store: Path, channel: str, capsys, query: str = "BeaconClient", **scope) -> str:
    if channel == "mcp":
        result, is_error = rpc.call(
            store, name="engmem_search", arguments={"query": query, **scope}
        )
        assert not is_error
        return rpc.text(result)
    args = ["--repo", scope["repo"]] if "repo" in scope else []
    args += ["--strict-repo"] if scope.get("strict_repo") else []
    code, out, _ = run_search(store, query, *args, capsys=capsys)
    assert code == 0
    return out


def _read(store: Path, channel: str, capsys, doc_id: str) -> tuple[str, bool]:
    if channel == "mcp":
        result, is_error = rpc.call(store, name="engmem_read", arguments={"id": doc_id})
        return rpc.text(result), is_error
    code = main(["read", doc_id, "--store", str(store)])
    assert code in (0, 2)
    return capsys.readouterr().out, code == 2


both_channels = pytest.mark.parametrize("channel", ["cli", "mcp"])


@both_channels
@pytest.mark.parametrize("names", [
    ("retry-policy", "retry-policy 2"), ("retry-policy 2", "retry-policy"), ("aaa", "zzz"),
])
def test_conflicting_copies_have_no_winner(tmp_path, sessions, capsys, channel, names):
    _note(sessions, names[0], "BeaconClient retries 5 times.")
    _note(sessions, names[1], "BeaconClient retries 99 times.")
    out = _search(tmp_path, channel, capsys)
    assert "###" not in out and "cite as" not in out
    assert "5 times" not in out and "99 times" not in out
    line, = [line for line in out.splitlines() if line.startswith("conflict:")]
    assert "retry-policy" in line and all(f"{name}.md" in line for name in names)
    assert not (tmp_path / "versions").exists()

    text, refused = _read(tmp_path, channel, capsys, "retry-policy")
    assert refused
    assert "times" not in text and "cite as" not in text
    assert all(f"{name}.md" in text for name in names)


def test_a_conflict_does_not_depend_on_file_names(sessions):
    first = _note(sessions, "aaa", "One.")
    second = _note(sessions, "zzz", "Two.")
    before = load_store(sessions)
    spare = sessions / "spare"
    first.rename(spare)
    second.rename(first)
    spare.rename(second)
    after = load_store(sessions)
    assert before.docs == after.docs == []
    assert before.duplicate_ids == after.duplicate_ids == {"retry-policy"}
    assert {p.message for p in before.errors} == {p.message for p in after.errors}


def test_a_version_reference_to_a_conflicting_id_is_refused(tmp_path, sessions, capsys):
    _note(sessions, "retry-policy", "One.")
    out, _ = _read(tmp_path, "cli", capsys, "retry-policy")
    reference = out.rsplit("prior-doc): ", 1)[1].split()[0]
    _note(sessions, "copy", "Two.")
    text, refused = _read(tmp_path, "cli", capsys, reference)
    assert refused and "copy.md" in text


def test_an_unrelated_query_does_not_mention_the_conflict(tmp_path, sessions, capsys):
    _note(sessions, "retry-policy", "One.")
    _note(sessions, "copy", "Two.")
    _note(sessions, "other-note", "LedgerWriter appends.", doc_id="other-note")
    out = _search(tmp_path, "cli", capsys, "LedgerWriter")
    assert "### other-note" in out and "conflict:" not in out


@both_channels
def test_a_redirect_to_a_conflicting_successor_names_the_conflict(
    tmp_path, sessions, capsys, channel
):
    _note(sessions, "old-rule", "LedgerWriter appends.", doc_id="old-rule",
          status="superseded", extra="superseded_by: retry-policy\n")
    _note(sessions, "retry-policy", "One.")
    _note(sessions, "copy", "Two.")
    out = _search(tmp_path, channel, capsys, "LedgerWriter")
    assert "conflict:" in out and "copy.md" in out and "cite as" not in out


@both_channels
@pytest.mark.parametrize("query", ["BeaconClient", "retry-policy"])
def test_superseded_copies_that_differ_name_the_conflict(
    tmp_path, sessions, capsys, channel, query
):
    _note(sessions, "retry-policy", "One.", status="superseded",
          extra="superseded_by: modern-plan\n")
    _note(sessions, "copy", "Two.", status="superseded", extra="superseded_by: latest-choice\n")
    for exact in (False, True):
        if channel == "mcp":
            out = _search(tmp_path, channel, capsys, query, exact=exact)
        else:
            code, out, _ = run_search(
                tmp_path, query, *(["--exact"] if exact else []), capsys=capsys
            )
            assert code == 0
        line, = [line for line in out.splitlines() if line.startswith("conflict:")]
        assert "retry-policy.md" in line and "copy.md" in line
        assert "modern-plan" not in out and "latest-choice" not in out and "cite as" not in out
    text, refused = _read(tmp_path, channel, capsys, "retry-policy")
    assert refused and "retry-policy.md" in text and "copy.md" in text
    assert "conflict:" not in _search(tmp_path, channel, capsys, "LedgerWriter")


@both_channels
def test_strict_scope_hides_superseded_copies_elsewhere(tmp_path, sessions, capsys, channel):
    _note(sessions, "retry-policy", "One.", status="superseded")
    _note(sessions, "external-secret", "Two.", status="superseded", repo="billing")
    out = _search(tmp_path, channel, capsys, repo="orders", strict_repo=True)
    assert "retry-policy.md, and a copy outside this scope" in out
    assert "external-secret" not in out
    elsewhere = _search(tmp_path, channel, capsys, repo="storefront", strict_repo=True)
    assert "conflict:" not in elsewhere and "retry-policy" not in elsewhere


@both_channels
def test_identical_copies_are_one_record_and_one_warning(tmp_path, sessions, capsys, channel):
    original = _note(sessions, "retry-policy", "BeaconClient retries 5 times.")
    for name in ("aaa.md", "retry-policy 2.md"):
        (sessions / name).write_bytes(original.read_bytes())
    loaded = load_store(sessions)
    doc, = loaded.docs
    assert doc.path.name == "retry-policy.md" and loaded.errors == []
    assert len([p for p in loaded.warnings if "identical" in p.message]) == 1

    out = _search(tmp_path, channel, capsys)
    assert out.count("### retry-policy") == 1 and "retry-policy@" in out
    assert out.count("identical copies") == 1 and "aaa.md" in out
    text, refused = _read(tmp_path, channel, capsys, "retry-policy")
    assert not refused and "5 times" in text


def test_copies_that_differ_only_in_line_endings_conflict(sessions):
    original = _note(sessions, "retry-policy", "One.")
    (sessions / "copy.md").write_bytes(original.read_bytes().replace(b"\n", b"\r\n"))
    assert load_store(sessions).docs == []


@both_channels
def test_strict_scope_hides_the_external_copy(tmp_path, sessions, capsys, channel):
    _note(sessions, "retry-policy", "BeaconClient retries 5 times.")
    _note(sessions, "external-secret", "BeaconClient retries 99 times.", repo="billing")
    out = _search(tmp_path, channel, capsys, repo="orders", strict_repo=True)
    captured = capsys.readouterr()
    assert "conflict:" in out and "retry-policy.md" in out
    assert "external-secret" not in out + captured.err and "billing" not in out
    assert "###" not in out and "cite as" not in out
    elsewhere = _search(tmp_path, channel, capsys, repo="storefront", strict_repo=True)
    assert "conflict:" not in elsewhere and "retry-policy" not in elsewhere


@both_channels
def test_an_unknown_status_is_named_and_not_ranked(tmp_path, sessions, capsys, channel):
    _note(sessions, "old-rule", "BeaconClient retries 99 times.", doc_id="old-rule",
          status="superceded", extra="superseded_by: new-rule\n")
    _note(sessions, "new-rule", "BeaconClient retries 5 times.", doc_id="new-rule")
    out = _search(tmp_path, channel, capsys)
    assert out.count("###") == 1 and "### new-rule" in out
    assert "old-rule@" not in out and "99 times" not in out
    line, = [line for line in out.splitlines() if line.startswith("status not confirmed")]
    assert "old-rule" in line and "superceded" in line and "new-rule" not in line

    text, refused = _read(tmp_path, channel, capsys, "old-rule")
    assert not refused and "99 times" in text
    assert "status: not confirmed" in text and "superceded" in text
    assert "cite as" not in text


@both_channels
def test_a_strict_search_names_only_its_own_unconfirmed_records(
    tmp_path, sessions, capsys, channel
):
    _note(sessions, "own-rule", "BeaconClient one.", doc_id="own-rule", status="actve")
    _note(sessions, "far-rule", "BeaconClient two.", doc_id="far-rule", status="actve",
          repo="billing")
    out = _search(tmp_path, channel, capsys, repo="orders", strict_repo=True)
    assert "own-rule" in out and "far-rule" not in out + capsys.readouterr().err


def test_an_absent_status_stays_active(tmp_path, sessions, capsys):
    _note(sessions, "retry-policy", "BeaconClient retries 5 times.", status=None)
    out = _search(tmp_path, "cli", capsys)
    assert "### retry-policy" in out and "retry-policy@" in out and "not confirmed" not in out


def test_a_redirect_does_not_present_an_unconfirmed_successor(tmp_path, sessions, capsys):
    _note(sessions, "old-rule", "LedgerWriter appends.", doc_id="old-rule",
          status="superseded", extra="superseded_by: new-rule\n")
    _note(sessions, "new-rule", "BeaconClient retries 5 times.", doc_id="new-rule",
          status="actve")
    out = _search(tmp_path, "cli", capsys, "LedgerWriter")
    assert "successor status not confirmed" in out
    assert "###" not in out and "cite as" not in out


def test_a_related_unconfirmed_record_is_labelled(tmp_path, sessions, capsys):
    _note(sessions, "new-rule", "LedgerWriter appends.", doc_id="new-rule",
          extra="related: [odd-rule]\n")
    _note(sessions, "odd-rule", "BeaconClient.", doc_id="odd-rule", status="actve")
    out = _search(tmp_path, "cli", capsys, "LedgerWriter")
    assert "odd-rule (status not confirmed" in out and "odd-rule@" not in out
