"""B03: an unfinished replacement and a replaced decision are named where a record is delivered."""

import os

import pytest

from support import rpc
from support.docs import write_file
from support.search import run_search

from engmem.cache import KeptByPath
from engmem.cli import main
from engmem.record_state import decisions_note, unfinished_notes
from engmem.spine import load_store
from engmem.staging import version_of
from engmem.versions import retained_path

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


def _supersede(store, capsys, old, new):
    assert main([
        "supersede", old.stem, "--by", new.stem, "--expected-version",
        version_of(old.read_bytes()), "--store", str(store),
    ]) == 0
    capsys.readouterr()


def _integrity(store, capsys, expected=1):
    assert main(["doctor", "--integrity", "--store", str(store)]) == expected
    return capsys.readouterr().out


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
@pytest.mark.parametrize(("problem", "doctor_reason"), [
    ("renamed", "other.md: id does not match 'other'"),
    ("duplicate-target", "plan-b.md: more than one 'status:' line"),
    ("list", "plan-b.md: supersedes must be an id@version"),
    ("duplicate-source", "plan-a.md: more than one 'status:' line"),
])
def test_strict_metadata_on_forward_links(store, capsys, channel, problem, doctor_reason):
    a = _write(store, "plan-a", "superseded", "superseded_by: plan-b\n")
    b = _write(store, "plan-b")
    if problem == "renamed":
        b.rename(b.with_name("other.md"))
    elif problem == "list":
        _write(store, "plan-b", extra="supersedes: [plan-a]\n")
    else:
        path = a if problem == "duplicate-source" else b
        path.write_bytes(path.read_bytes().replace(b"status:", b"status: draft\nstatus:"))
    assert doctor_reason in _integrity(store, capsys)
    old = _read(store, channel, capsys, "plan-a")
    assert "no current record:" in old and "\ncurrent record:" not in old
    line, = _unfinished(old)
    assert "plan-a -> plan-b (cannot verify replacement metadata)" in line
    assert "engmem doctor --integrity" in line
    for text in (
        _read(store, channel, capsys, "plan-b"),
        _search(store, channel, capsys, "plan-a"),
        _search(store, channel, capsys, "plan-b"),
    ):
        assert _unfinished(text) == [line]


@both_channels
def test_strict_metadata_checks_a_middle_record_without_exposing_it(store, capsys, channel):
    a = _write(store, "plan-a", "superseded", "superseded_by: private-middle\n")
    b = _write(store, "private-middle", "superseded", "superseded_by: plan-c\n", repo="billing")
    _write(store, "plan-c")
    b.write_bytes(b.read_bytes().split(b"## Decision Log")[0])
    assert "unpublished successor private-middle (empty body)" in _integrity(store, capsys)
    for name in (a.stem, b.stem, "plan-c"):
        read = _read(store, channel, capsys, name)
        line, = _unfinished(read)
        assert "unpublished successor (empty body)" in line and "\ncurrent record:" not in read
        assert _unfinished(_search(store, channel, capsys, name)) == [line]
    scoped = _search(store, channel, capsys, a.stem, repo="orders", strict_repo=True)
    assert "private-middle" not in scoped and "successor unavailable" in scoped


@both_channels
def test_unlinked_legacy_metadata_remains_readable(store, capsys, channel):
    path = _write(store, "legacy-plan", extra="status: active\n", body="Keep this legacy rule.")
    path.rename(path.with_name("other.md"))
    for text in (
        _read(store, channel, capsys, "legacy-plan"),
        _search(store, channel, capsys, "legacy-plan"),
    ):
        assert "Keep this legacy rule." in text
        assert not _unfinished(text) and "current record:" not in text


def test_link_checks_use_the_loaded_snapshot_and_original_bytes(store):
    a = _write(store, "plan-a", "superseded", "superseded_by: plan-b\n")
    b = _write(store, "plan-b", extra=DECISIONS)
    original = b"\xef\xbb\xbf" + b.read_bytes()
    b.write_bytes(original.replace(b"\n", b"\r\n", 1))
    _write(store, "plan-c", extra=_intent(b))
    kept = KeptByPath()
    loaded = load_store(a.parent, kept)
    stat = b.stat()
    b.write_bytes(original.replace(b"\n", b"\r", 1).replace(b"\n", b"\r\n", 1))
    os.utime(b, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    changed = load_store(a.parent, kept)
    a.parent.rename(store / "offline")
    line, = unfinished_notes(loaded, [a.stem])
    assert "plan-b -> plan-c (pending replacement)" in line
    stale, = unfinished_notes(changed, [a.stem])
    assert "plan-b -> plan-c (stale predecessor version" in stale
    decision, = decisions_note(next(doc for doc in loaded.docs if doc.id == b.stem))
    assert "beacon-retry -> beacon-retry-v2" in decision


@both_channels
@pytest.mark.parametrize(("problem", "doctor_reason", "warning"), [
    ("outgoing", "superseded_by plan-c requires status: superseded", "requires status: superseded"),
    ("source", "superseded_by requires a valid explicit id", "missing explicit id"),
    ("id", "missing explicit id", "missing explicit id"),
    ("status", "missing explicit status", "missing explicit status"),
    ("reverse", "supersedes must be an id@version", "cannot verify replacement metadata"),
    ("version", "supersedes must be an id@version", "cannot verify replacement metadata"),
    ("unknown", "invalid status", "cannot verify replacement metadata"),
])
def test_invalid_replacement_metadata_blocks_current_from_either_end(
    store, capsys, channel, problem, doctor_reason, warning,
):
    a = _write(store, "plan-a", "superseded", "superseded_by: plan-b\n")
    b = _write(store, "plan-b")
    if problem == "outgoing":
        _write(store, "plan-b", extra="superseded_by: plan-c\n")
        _write(store, "plan-c")
    elif problem == "source":
        a.write_bytes(a.read_bytes().replace(b"id: plan-a\n", b""))
    elif problem in ("id", "status"):
        field = "id: plan-b\n" if problem == "id" else "status: active\n"
        b.write_bytes(b.read_bytes().replace(field.encode(), b""))
    elif problem == "reverse":
        _write(store, "plan-b", extra="supersedes: plan-a\n")
    elif problem == "version":
        _write(store, "plan-c", extra="supersedes: plan-b\n")
    else:
        _write(store, "plan-c", "weird", _intent(b))
    diagnosis = _integrity(store, capsys)
    assert doctor_reason in diagnosis and "engmem supersede" not in diagnosis
    old = _read(store, channel, capsys, a.stem)
    assert "no current record:" in old and "\ncurrent record:" not in old
    line, = _unfinished(old)
    assert warning in line and "plan-b" in line and "engmem doctor --integrity" in line
    for text in (
        _read(store, channel, capsys, b.stem),
        _search(store, channel, capsys, a.stem),
        _search(store, channel, capsys, b.stem),
    ):
        assert _unfinished(text) == [line]


def test_unverifiable_claim_respects_draft_and_scope_boundaries(store, capsys):
    _write(store, "plan-a", "superseded", "superseded_by: plan-b\n")
    _write(store, "plan-b")
    _write(store, "outside-rule", extra="supersedes: plan-b\n", repo="billing")
    _write(store, "hidden-rule", "draft", "supersedes: plan-b\n", body="Hidden text.", repo="billing")
    scoped = _search(store, "cli", capsys, "plan-a", repo="orders", strict_repo=True)
    assert "outside-rule" not in scoped and "hidden-rule" not in scoped
    assert len(_unfinished(scoped)) == 2
    _, frames, raw = rpc.run(
        store, rpc.tools_call_msg(1, arguments={"query": "plan-a"}), read_only=True
    )
    assert "hidden-rule" not in raw and "Hidden text." not in raw
    line, = _unfinished(rpc.result_text(frames))
    assert "plan-b -> outside-rule (cannot verify replacement metadata)" in line


def test_read_only_warnings_hide_missing_predecessors_and_ids_in_reasons(store):
    _write(store, "plan-b", "superseded", "superseded_by: plan-c\n")
    _write(store, "plan-c")
    _write(store, "plan-d", extra="supersedes: plan-b@0123456789abcdef\n")
    _write(store, "plan-n", extra="supersedes: plan-gone@0123456789abcdef\n")
    _, frames, _ = rpc.run(
        store, rpc.tools_call_msg(1, arguments={"query": "beacon"}), read_only=True
    )
    warnings = "\n".join(_unfinished(rpc.result_text(frames)))
    assert "plan-b -> plan-d (conflict with existing replacement)" in warnings
    assert "a record unavailable in this scope -> plan-n (missing or invalid predecessor)" in warnings
    assert "plan-c" not in warnings and "plan-gone" not in warnings


@both_channels
def test_conflicting_claimants_block_current_without_selecting_a_copy(store, capsys, channel):
    a = _write(store, "plan-a", "superseded", "superseded_by: plan-b\n")
    b = _write(store, "plan-b")
    c = _write(store, "rival-rule", extra=_intent(b), body="First proposal.")
    copy = write_file(c.parent, "alternative.md", c.read_text())
    line, = _unfinished(_read(store, channel, capsys, a.stem))
    assert "plan-b -> rival-rule (pending replacement)" in line
    copy.write_bytes(c.read_bytes().replace(b"First", b"Second"))
    diagnosis = _integrity(store, capsys)
    assert "duplicate id 'rival-rule'" in diagnosis and "engmem supersede" not in diagnosis
    for path in (a, b):
        read = _read(store, channel, capsys, path.stem)
        search = _search(store, channel, capsys, path.stem)
        assert "\ncurrent record:" not in read + search
        if path == a:
            assert "no current record:" in read
        line, = _unfinished(read)
        assert _unfinished(search) == [line]
        assert "plan-b -> rival-rule (conflicting files share the replacement id)" in line
        assert "engmem doctor --integrity" in line
        for value in ("proposal.", "rival-rule@", "### rival-rule"):
            assert value not in read + search
    assert not (store / "versions" / "rival-rule").exists()


@pytest.mark.parametrize("variant", ["draft", "other-repo", "visible"])
def test_conflicting_claims_are_filtered_per_copy_before_following_links(store, variant):
    _write(store, "first-rule", "superseded", "superseded_by: second-step\n")
    b = _write(store, "second-step")
    other = _write(store, "different-source")
    c = _write(store, "rival-rule", extra=_intent(other))
    copy = c.read_text().replace(_intent(other), _intent(b))
    if variant == "draft":
        copy = copy.replace("status: active", "status: draft")
    if variant == "other-repo":
        copy = copy.replace("repos: [orders]", "repos: [billing]")
    write_file(c.parent, "private-copy.md", copy)
    scope = {"repo": "orders", "strict_repo": True} if variant == "other-repo" else {}
    _, frames, raw = rpc.run(store, *(
        rpc.tools_call_msg(i, arguments={"query": name, "exact": True, **scope})
        for i, name in enumerate(("first-rule", other.stem), 1)
    ), read_only=True)
    assert "private-copy" not in raw
    first = _unfinished(rpc.text(frames[0]["result"]))
    if variant == "visible":
        line, = first
        assert "second-step -> rival-rule (conflicting files" in line
    else:
        assert not first
    line, = _unfinished(rpc.text(frames[1]["result"]))
    assert "different-source -> rival-rule (conflicting files" in line


@both_channels
def test_interrupted_second_replacement_from_every_record_and_citation(store, capsys, channel):
    a = _write(store, "plan-a", body="Original interval.")
    b = _write(store, "plan-b", extra=_intent(a), body="Intermediate interval.")
    original = a.read_bytes()
    reference = f"plan-a@{version_of(original)}"
    assert reference in _read(store, channel, capsys, a.stem)
    _supersede(store, capsys, a, b)
    c = _write(store, "plan-c", "draft", "mode: daily\n", body="Final interval.")
    result, error = rpc.call(store, name="engmem_complete_draft", arguments={
        "id": c.stem, "expected_version": version_of(c.read_bytes()),
        "content": c.read_text().replace("status: draft", "status: active\n" + _intent(b)),
    })
    assert not error, result
    before = {path: path.read_bytes() for path in (a, b, c)}
    version = version_of(before[b])
    diagnosis = _integrity(store, capsys)
    assert "plan-b -> plan-c: pending replacement" in diagnosis
    assert f"engmem supersede plan-b --by plan-c --expected-version {version}" in diagnosis
    cited = _read(store, channel, capsys, reference)
    assert "no current record:" in cited and "\ncurrent record:" not in cited
    assert reference in cited and "Original interval." in cited
    line, = _unfinished(cited)
    assert "plan-b -> plan-c (pending replacement)" in line and "neither is confirmed" in line
    for path in (a, b, c):
        read = _read(store, channel, capsys, path.stem)
        search = _search(store, channel, capsys, path.stem)
        assert _unfinished(read) == _unfinished(search) == [line]
        assert "\ncurrent record:" not in read + search
        assert f"{path.stem}@{version_of(before[path])}" in read
    assert before == {path: path.read_bytes() for path in before}
    _supersede(store, capsys, b, c)
    assert "0 error(s)" in _integrity(store, capsys, expected=0)
    for name in (a.stem, b.stem, c.stem, reference):
        read = _read(store, channel, capsys, name)
        if name != c.stem:
            assert "\ncurrent record: plan-c\n" in read
        assert not _unfinished(read)
    for path in (a, b, c):
        search = _search(store, channel, capsys, path.stem)
        assert "Final interval." in search and not _unfinished(search)
    assert retained_path(store, a.stem, version_of(original)).read_bytes() == original
    assert retained_path(store, b.stem, version).read_bytes() == before[b]
    assert c.read_bytes() == before[c]


@pytest.mark.parametrize("case", ["stale", "competing", "conflict"])
def test_unresolved_claims_on_a_chain_have_no_winner(store, capsys, case):
    a = _write(store, "first-rule")
    b = _write(store, "second-step", extra=_intent(a))
    _supersede(store, capsys, a, b)
    c = _write(store, "third-choice", extra=_intent(b))
    chain = [a, b, c]
    if case == "stale":
        b.write_bytes(b.read_bytes() + b"Changed.\n")
    else:
        chain.append(_write(store, "fourth-option", extra=_intent(b)))
        if case == "conflict":
            _supersede(store, capsys, b, c)
    diagnosis = _integrity(store, capsys)
    assert case in diagnosis and "engmem supersede" not in diagnosis
    for path in chain:
        read = _read(store, "cli", capsys, path.stem)
        search = _search(store, "cli", capsys, path.stem)
        lines = _unfinished(read)
        assert lines == _unfinished(search)
        assert len(lines) == (2 if case == "competing" else 1)
        assert all(case in line and "second-step -> " in line for line in lines)
        assert "\ncurrent record:" not in read + search
    other = _write(store, "unrelated-record")
    latest = _write(store, "unrelated-latest", extra=_intent(other))
    _supersede(store, capsys, other, latest)
    text = _read(store, "cli", capsys, other.stem)
    assert "\ncurrent record: unrelated-latest\n" in text and not _unfinished(text)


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
@pytest.mark.parametrize("stale", [False, True])
def test_isolated_draft_keeps_the_published_chain_current(store, capsys, channel, stale):
    a = _write(store, "plan-a")
    if stale:
        draft = _write(store, "plan-x", "draft", _intent(a), repo="billing")
        a.write_bytes(a.read_bytes() + b"Changed.\n")
    b = _write(store, "plan-b", extra=_intent(a))
    _supersede(store, capsys, a, b)
    if not stale:
        draft = _write(store, "plan-c", "draft", _intent(b), repo="billing")
    before = {path: path.read_bytes() for path in (a, b, draft)}
    pair = f"{a.stem if stale else b.stem} -> {draft.stem}"
    assert pair in _integrity(store, capsys)
    read = _read(store, channel, capsys, a.stem)
    search = _search(store, channel, capsys, a.stem)
    assert "\ncurrent record: plan-b\n" in read and "no current record:" not in read
    assert "### plan-b" in search
    line, = _unfinished(read)
    assert pair in line and "draft" in line and "engmem doctor --integrity" in line
    assert _unfinished(search) == _unfinished(_read(store, channel, capsys, b.stem)) == [line]
    scoped = _search(store, channel, capsys, a.stem, repo="orders", strict_repo=True)
    assert draft.stem not in scoped and "a record unavailable in this scope" in scoped
    assert "neither is confirmed" not in read + search + scoped
    _, frames, raw = rpc.run(
        store, rpc.tools_call_msg(1, arguments={"query": a.stem}), read_only=True
    )
    assert draft.stem not in raw and not _unfinished(rpc.result_text(frames))
    for path in (a, b):
        assert main(["history", "--document", path.stem, "--store", str(store)]) == 0
        assert capsys.readouterr().out.splitlines() == [
            "plan-a [superseded] -> plan-b | sessions/plan-a.md",
            "plan-b [active] | sessions/plan-b.md",
        ]
    assert before == {path: path.read_bytes() for path in before}


@both_channels
@pytest.mark.parametrize("claim", ["published", "competing", "descendant"])
def test_published_claim_blocks_the_chain_even_with_a_draft(store, capsys, channel, claim):
    a = _write(store, "plan-a")
    b = _write(store, "plan-b", extra=_intent(a))
    _supersede(store, capsys, a, b)
    c = _write(store, "plan-c", "active" if claim == "published" else "draft", _intent(b))
    if claim != "published":
        _write(store, "plan-d", extra=_intent(c if claim == "descendant" else b))
    read = _read(store, channel, capsys, a.stem)
    search = _search(store, channel, capsys, a.stem)
    assert "no current record:" in read and "\ncurrent record:" not in read
    assert "neither is confirmed" in read and _unfinished(read) == _unfinished(search)
    assert main(["history", "--document", a.stem, "--store", str(store)]) == 1
    assert "plan-b [active, not confirmed as current]" in capsys.readouterr().out


@both_channels
@pytest.mark.parametrize("direction", ["supersedes", "superseded_by"])
@pytest.mark.parametrize("problem", [
    "conflict", "duplicate-status", "unknown-status", "first", "last", "empty", "conflict-empty",
])
def test_unverified_links_to_a_draft_block_confirmation_across_scopes(
    store, capsys, channel, direction, problem,
):
    a = _write(store, "plan-a")
    b = _write(store, "plan-b", extra=_intent(a))
    _supersede(store, capsys, a, b)
    draft = _write(store, "private-draft", "draft", _intent(b), repo="billing")
    status = "active" if direction == "supersedes" else "superseded"
    link = _intent(draft) if direction == "supersedes" else f"superseded_by: {draft.stem}\n"
    if problem == "duplicate-status":
        link += f"status: {status}\n"
    if problem == "unknown-status":
        status = "unknown"
    if problem in ("first", "last"):
        other_link = f"{direction}: other\n"
        link = link + other_link if problem == "first" else other_link + link
    if problem in ("empty", "conflict-empty"):
        link += f"{direction}:\n"
    other = _write(store, "private-other", status, link, repo="billing")
    if problem in ("conflict", "conflict-empty"):
        write_file(other.parent, "alternative.md", other.read_text().replace(link, ""))

    assert main(["history", "--document", a.stem, "--store", str(store)]) == 1
    history = capsys.readouterr()
    assert "plan-b [active, not confirmed as current]" in history.out
    if problem in ("first", "last", "empty"):
        assert f"more than one '{direction}:' line" in history.err
    read = _read(store, channel, capsys, a.stem)
    search = _search(store, channel, capsys, b.stem)
    assert "no current record:" in read and "\ncurrent record:" not in read
    for text in (read, search):
        assert any("plan-b -> private-draft" in line and "neither is confirmed" in line
                   for line in _unfinished(text))
        assert "does not change the published rule" not in text
    capsys.readouterr()
    if channel == "cli":
        code, scoped, err = run_search(store, b.stem, "--repo", "orders", "--strict-repo", capsys=capsys)
        assert code == 0
    else:
        scoped = _search(store, channel, capsys, b.stem, repo="orders", strict_repo=True)
        err = capsys.readouterr().err
    line, = _unfinished(scoped)
    assert "plan-b -> a record unavailable in this scope" in line and "neither is confirmed" in line
    assert all(name not in scoped + err for name in (draft.stem, other.stem, "alternative.md"))


@pytest.mark.parametrize(("link", "pair", "conflict"), [
    ("supersedes: plan-b@0123456789abcdef\nsupersedes:\n", "plan-b -> plan-d", False),
    ("superseded_by: plan-b\nsuperseded_by:\n", "plan-d -> plan-b", False),
    ("supersedes: plan-b@0123456789abcdef\nsupersedes: []\n", "plan-b -> plan-d", True),
])
def test_repeated_direct_links_remain_unverified(store, capsys, link, pair, conflict):
    a = _write(store, "plan-a", "superseded", "superseded_by: plan-b\n")
    _write(store, "plan-b")
    d = _write(store, "plan-d", extra=link)
    if conflict:
        write_file(d.parent, "alternative.md", d.read_text().replace(link, ""))
    read = _read(store, "cli", capsys, a.stem)
    assert "no current record:" in read and "\ncurrent record:" not in read
    line, = _unfinished(read)
    reason = ("conflicting files share the replacement id" if conflict
              else "cannot verify replacement metadata")
    assert f"{pair} ({reason})" in line


def test_only_top_level_scalar_links_can_disqualify_an_isolated_draft(store, capsys):
    a = _write(store, "plan-a")
    b = _write(store, "plan-b", extra=_intent(a))
    _supersede(store, capsys, a, b)
    draft = _write(store, "plan-c", "draft", _intent(b))
    _write(store, "plan-d", extra=(
        "related: [plan-c]\n"
        "<<: {superseded_by: plan-c}\n"
        "decisions: [{id: rule-one, superseded_by: plan-c}]\n"
        f"notes: |\n  {_intent(draft)}"
        "superseded_by: [plan-c]\nsuperseded_by:\n"
        "supersedes: plan-c-extra@0123456789abcdef\nsupersedes:\n"
    ), body="superseded_by: plan-c\n" + _intent(draft))
    read = _read(store, "cli", capsys, a.stem)
    assert "\ncurrent record: plan-b\n" in read
    line, = _unfinished(read)
    assert "plan-b -> plan-c" in line and "does not change the published rule" in line


@pytest.mark.parametrize("link", [
    "superseded_by: plan-x\n",
    '"superseded_by": "plan-x"\nsuperseded_by:\n',
    'supersedes: "plan-x@0123456789abcdef"\nsupersedes: []\n',
])
def test_unverified_links_only_block_the_draft_the_loaded_snapshot_names(store, link):
    a = _write(store, "plan-a")
    b = _write(store, "plan-b")
    _write(store, "plan-x", "draft", _intent(a))
    _write(store, "plan-y", "draft", _intent(b))
    d = _write(store, "plan-d", "superseded", link)
    write_file(d.parent, "alternative.md", d.read_text() + "Different.\n")
    loaded = load_store(a.parent)
    a.parent.rename(store / "offline")
    blocked, *claims = unfinished_notes(loaded, [a.stem])
    isolated, = unfinished_notes(loaded, [b.stem])
    assert "plan-a -> plan-x" in blocked and "neither is confirmed" in blocked
    if link.startswith("supersedes:"):
        claim, = claims
        assert "plan-x -> plan-d (conflicting files share the replacement id)" in claim
    else:
        assert not claims
    assert "plan-b -> plan-y" in isolated and "does not change the published rule" in isolated


def test_published_link_to_a_stale_draft_blocks_document_history(store, capsys):
    a = _write(store, "plan-a")
    _write(store, "plan-x", "draft", _intent(a))
    a.write_bytes(a.read_bytes() + b"Changed.\n")
    b = _write(store, "plan-b", extra=_intent(a))
    _supersede(store, capsys, a, b)
    _write(store, "plan-d", "superseded", "superseded_by: plan-x\n")
    assert main(["history", "--document", a.stem, "--store", str(store)]) == 1
    out = capsys.readouterr().out
    assert "plan-a -> plan-x" in out and "plan-b [active, not confirmed as current]" in out


def test_chain_warnings_respect_draft_and_scope_boundaries(store, capsys):
    a = _write(store, "plan-a")
    b = _write(store, "plan-b", extra=_intent(a))
    _supersede(store, capsys, a, b)
    draft = _write(store, "private-claim", "draft", _intent(b), body="Hidden text.", repo="billing")
    _write(store, "published-plan", extra=_intent(draft), repo="billing")
    read = _read(store, "cli", capsys, a.stem)
    assert "plan-b -> private-claim" in read and "\ncurrent record:" not in read
    scoped = _search(store, "cli", capsys, a.stem, repo="orders", strict_repo=True)
    line, = _unfinished(scoped)
    assert "plan-b -> a record unavailable in this scope" in line
    assert "private-claim" not in scoped and "published-plan" not in scoped
    _, frames, raw = rpc.run(store, *(
        rpc.tools_call_msg(i, arguments={"query": name, "exact": True})
        for i, name in enumerate(("plan-a", "published-plan"), 1)
    ), read_only=True)
    assert "private-claim" not in raw and "Hidden text." not in raw
    assert not _unfinished(rpc.text(frames[0]["result"]))
    assert "a record unavailable in this scope -> published-plan" in rpc.text(frames[1]["result"])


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
    b = _write(store, "plan-b", "superseded", "superseded_by: plan-c\n")
    _write(store, "plan-c")
    assert "current record: plan-c" in _read(store, "cli", capsys, "plan-a")
    _write(store, "plan-c", "superseded", "superseded_by: plan-a\n")
    assert "superseded_by cycle" in _integrity(store, capsys)
    for name in ("plan-a", "plan-b", "plan-c"):
        for text in (_read(store, "cli", capsys, name), _search(store, "cli", capsys, name)):
            assert "loops back" in text and "\ncurrent record:" not in text
    _write(store, "plan-d", extra=_intent(b))
    text = _read(store, "cli", capsys, "plan-a")
    assert "loops back" in text and "\ncurrent record:" not in text
    line, = _unfinished(text)
    assert "plan-b -> plan-d (conflict with existing replacement plan-c)" in line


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
