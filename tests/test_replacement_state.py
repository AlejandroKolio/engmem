"""B03: an unfinished replacement and a replaced decision are named where a record is delivered."""

import pytest

from support import rpc
from support.docs import write_file
from support.search import run_search

from engmem.cli import main
from engmem.staging import version_of

UNFINISHED = "replacement not finished: "
DECISIONS = (
    "decisions:\n- id: beacon-timeout\n  status: active\n"
    "- id: beacon-retry\n  status: superseded\n  superseded_by: beacon-retry-v2\n"
)


@pytest.fixture
def store(tmp_path):
    (tmp_path / "sessions").mkdir()
    return tmp_path


def _write(store, name, status="active", extra="", body="Change the beacon interval.", repo="orders"):
    return write_file(store / "sessions", f"{name}.md", (
        f"---\nid: {name}\ntitle: {name}\nstatus: {status}\nentities: [Beacon]\n"
        f"repos: [{repo}]\n{extra}---\n\n## Decision Log\n\n{body}\n"
    ))


def _intent(path):
    return f"supersedes: {path.stem}@{version_of(path.read_bytes())}\n"


def _search(store, channel, capsys, query="beacon", **scope):
    if channel == "mcp":
        result, is_error = rpc.call(store, name="engmem_search", arguments={"query": query, **scope})
        assert not is_error
        return rpc.text(result)
    args = ["--repo", scope["repo"], "--strict-repo"] if scope else []
    code, out, _ = run_search(store, query, *args, capsys=capsys)
    assert code == 0
    return out


def _read(store, channel, capsys, doc_id):
    if channel == "mcp":
        result, is_error = rpc.call(store, name="engmem_read", arguments={"id": doc_id})
        assert not is_error
        return rpc.text(result)
    assert main(["read", doc_id, "--store", str(store)]) == 0
    return capsys.readouterr().out


def _unfinished(text):
    return [line for line in text.splitlines() if line.startswith(UNFINISHED)]


both_channels = pytest.mark.parametrize("channel", ["cli", "mcp"])


@both_channels
def test_a_pending_pair_is_named_from_both_ends_without_a_write(store, capsys, channel):
    old = _write(store, "plan-a")
    new = _write(store, "plan-b", extra=_intent(old))
    before = [old.read_bytes(), new.read_bytes()]
    for text in (
        _search(store, channel, capsys),
        _read(store, channel, capsys, "plan-a"),
        _read(store, channel, capsys, "plan-b"),
    ):
        line, = _unfinished(text)
        assert "plan-a -> plan-b" in line
        assert "review both" in line and "engmem doctor --integrity" in line
    assert before == [old.read_bytes(), new.read_bytes()]


@both_channels
def test_a_finished_pair_leads_to_the_current_record_without_a_warning(store, capsys, channel):
    old = _write(store, "plan-a")
    intent = _intent(old)
    _write(store, "plan-a", "superseded", "superseded_by: plan-b\n")
    _write(store, "plan-b", extra=intent)
    out = _search(store, channel, capsys)
    assert "### plan-b" in out and "### plan-a" not in out and not _unfinished(out)
    text = _read(store, channel, capsys, "plan-a")
    assert "current record: plan-b" in text and not _unfinished(text)


def test_a_stale_version_is_named(store, capsys):
    old = _write(store, "plan-a")
    _write(store, "plan-b", extra=_intent(old))
    _write(store, "plan-a", body="Change the beacon interval again.")
    line, = _unfinished(_search(store, "cli", capsys))
    assert "stale predecessor version" in line


def test_two_claimants_are_both_named(store, capsys):
    old = _write(store, "plan-a")
    for name in ("plan-b", "plan-c"):
        _write(store, name, extra=_intent(old))
    lines = _unfinished(_read(store, "cli", capsys, "plan-a"))
    assert ["plan-b" in lines[0], "plan-c" in lines[1]] == [True, True]
    assert all("competing" in line for line in lines)


@pytest.mark.parametrize("read_only", [False, True])
def test_a_draft_replacement_is_named_only_where_drafts_are(store, read_only):
    old = _write(store, "plan-a")
    _write(store, "plan-b", "draft", _intent(old))
    _, frames, _ = rpc.run(
        store, rpc.tools_call_msg(1, arguments={"query": "beacon"}), read_only=read_only
    )
    text = rpc.text(frames[0]["result"])
    assert "### plan-a" in text
    if read_only:
        assert "plan-b" not in text
    else:
        assert "(draft)" in _unfinished(text)[0]


@both_channels
@pytest.mark.parametrize(("status", "expected"), [
    (None, "is not in the store"), ("draft", "is still a draft"),
    ("actve", "status is not confirmed"),
])
def test_read_does_not_call_an_unusable_successor_current(store, capsys, channel, status, expected):
    _write(store, "plan-a", "superseded", "superseded_by: plan-b\n")
    if status:
        _write(store, "plan-b", status)
    text = _read(store, channel, capsys, "plan-a")
    assert "no current record: " in text and "plan-b" in text and expected in text
    assert "\ncurrent record:" not in text


def test_read_follows_a_finished_chain_and_stops_at_a_loop(store, capsys):
    _write(store, "plan-a", "superseded", "superseded_by: plan-b\n")
    _write(store, "plan-b", "superseded", "superseded_by: plan-c\n")
    _write(store, "plan-c")
    assert "current record: plan-c" in _read(store, "cli", capsys, "plan-a")
    _write(store, "plan-c", "superseded", "superseded_by: plan-a\n")
    assert "loops back" in _read(store, "cli", capsys, "plan-a")


def test_read_names_a_successor_id_held_by_conflicting_files(store, capsys):
    _write(store, "plan-a", "superseded", "superseded_by: plan-b\n")
    other = _write(store, "plan-b")
    write_file(store / "sessions", "copy.md", other.read_text() + "\nMore.\n")
    assert "conflicting files" in _read(store, "cli", capsys, "plan-a")


@both_channels
def test_replaced_decisions_of_an_active_record_are_listed(store, capsys, channel):
    _write(store, "plan-a", extra=DECISIONS)
    for text in (_search(store, channel, capsys), _read(store, channel, capsys, "plan-a")):
        line, = [line for line in text.splitlines() if line.startswith("decisions in plan-a: ")]
        assert "superseded: beacon-retry -> beacon-retry-v2" in line
        assert "active: beacon-timeout" in line


def test_unreadable_decisions_are_not_silently_active(store, capsys):
    _write(store, "plan-a", extra="decisions:\n- id: beacon-retry\n  status: replaced\n")
    text = _read(store, "cli", capsys, "plan-a")
    assert "decisions in plan-a: cannot be verified" in text


def test_a_cited_version_does_not_get_the_current_decisions(store, capsys):
    _write(store, "plan-a")
    reference = _read(store, "cli", capsys, "plan-a").rsplit("prior-doc): ", 1)[1].split()[0]
    _write(store, "plan-a", extra=DECISIONS)
    assert "decisions in plan-a" not in _read(store, "cli", capsys, reference)


@both_channels
def test_a_strict_scope_hides_the_other_side(store, capsys, channel):
    old = _write(store, "plan-a", extra=DECISIONS)
    _write(store, "external-plan", extra=_intent(old), repo="billing")
    out = _search(store, channel, capsys, repo="orders", strict_repo=True)
    line, = _unfinished(out)
    assert "plan-a" in line
    assert "external-plan" not in out + capsys.readouterr().err
    assert "beacon-retry" in out and "beacon-retry-v2" not in out


def test_the_warning_survives_a_trimmed_result(store, capsys):
    old = _write(store, "plan-a", body="Beacon " + "interval " * 4000)
    _write(store, "plan-b", extra=_intent(old), body="Beacon " + "interval " * 4000)
    for index in range(12):
        _write(store, f"other-{index}", body="Beacon " + "delay " * 4000)
    assert _unfinished(_search(store, "cli", capsys, "beacon interval"))


@pytest.mark.parametrize(("status", "label"), [
    ("draft", "draft"), ("actve", "status not confirmed"),
])
def test_a_related_redirect_qualifies_an_unusable_successor(store, capsys, status, label):
    _write(store, "plan-z", extra="related: [plan-a]\n", body="Lantern colour.")
    _write(store, "plan-a", "superseded", "superseded_by: plan-b\n")
    _write(store, "plan-b", status)
    out = _search(store, "cli", capsys, "lantern")
    assert f"plan-a (superseded by plan-b, {label}" in out
