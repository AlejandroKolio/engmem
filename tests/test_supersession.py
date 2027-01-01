import io
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path

import pytest

from support import rpc
from support.docs import ACTIVE_CONTENT, DRAFT_CONTENT, write_file
from support.platform import requires_symlinks

from engmem import drafts, mcp_documents, staging
from engmem.cli import main
from engmem.identity import store_key
from engmem.spine import load_store, parse_document
from engmem.staging import version_of

OLD = "record-old"
NEW = "record-new"
ACTIVE = f"---\nid: {NEW}\nstatus: active\n---\nKeep the lantern lit.\n"


@pytest.fixture
def old(tmp_path):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    return write_file(sessions, f"{OLD}.md", ACTIVE.replace(NEW, OLD))


def _mark(path, successor=NEW, version=None):
    return mcp_documents.handle_mark_superseded({
        "id": path.stem, "superseded_by": successor,
        "expected_version": version if version is not None else version_of(path.read_bytes()),
    }, path.parent.parent)


@pytest.mark.parametrize("record", [
    None,
    ACTIVE.replace("active", "draft"),
    ACTIVE.replace("active", "acive"),
    ACTIVE.replace("status: active", ""),
    ACTIVE.replace(f"id: {NEW}", ""),
    ACTIVE.replace(NEW, OLD),
    ACTIVE.replace("active", "draft\nstatus: active"),
    ACTIVE.replace("active", "active\nsuperseded_by: " + OLD),
    ACTIVE.replace("active", "superseded\nsuperseded_by: " + OLD),
    ACTIVE.replace("active", "active\nsupersedes: record-other@0123456789abcdef"),
    ACTIVE.replace("active", "["),
    ACTIVE.replace("Keep the lantern lit.", ""),
], ids=["absent", "draft", "typo", "no-status", "no-id", "wrong-id", "duplicate-status",
        "outgoing", "cycle", "other-predecessor", "malformed", "empty"])
def test_unpublished_ambiguous_or_conflicting_target_cannot_retire_a_record(old, record):
    if record:
        write_file(old.parent, f"{NEW}.md", record)
    before = old.read_bytes()
    text, error = _mark(old)
    assert error, text
    assert old.read_bytes() == before


@pytest.mark.parametrize("duplicate", [OLD, NEW])
def test_duplicate_ids_cannot_be_used_as_endpoints(old, duplicate):
    write_file(old.parent, f"{NEW}.md", ACTIVE)
    write_file(old.parent, "another-file.md", ACTIVE.replace(NEW, duplicate))
    assert _mark(old)[1]
    assert parse_document(old).status == "active"


@requires_symlinks
def test_linked_successor_refused(old):
    outside = write_file(old.parent.parent, "outside.md", ACTIVE)
    (old.parent / f"{NEW}.md").symlink_to(outside)
    assert _mark(old)[1]
    assert parse_document(old).status == "active"


def test_recheck_the_successor_after_staging(old, monkeypatch):
    new = write_file(old.parent, f"{NEW}.md", ACTIVE)
    original = drafts.stage_content

    def change(target, content):
        staged = original(target, content)
        new.write_bytes(ACTIVE.replace("active", "draft").encode())
        return staged

    monkeypatch.setattr(drafts, "stage_content", change)
    assert _mark(old)[1]
    assert parse_document(old).status == "active"


def test_exact_replay_after_a_further_replacement_does_not_rewrite(old, monkeypatch):
    new = write_file(old.parent, f"{NEW}.md", ACTIVE)
    latest = "record-latest"
    write_file(old.parent, f"{latest}.md", ACTIVE.replace(NEW, latest))
    version = version_of(old.read_bytes())
    assert not _mark(old)[1]
    monkeypatch.setattr(mcp_documents, "commit", lambda *_: pytest.fail("rewritten"))
    assert not _mark(old, version=version)[1]
    assert _mark(old, version="")[1]
    assert _mark(old, latest, version)[1]
    monkeypatch.undo()
    assert not _mark(new, latest)[1]
    assert not _mark(old, version=version)[1]
    assert parse_document(old).superseded_by == NEW
    assert _mark(new, OLD)[1]


def test_opposite_updates_do_not_create_a_cycle(old):
    new = write_file(old.parent, f"{NEW}.md", ACTIVE)
    barrier = threading.Barrier(2)

    def compete(first, second):
        version = version_of(first.read_bytes())
        barrier.wait(10)
        return _mark(first, second.stem, version)[1]

    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(compete, old, new)
        b = pool.submit(compete, new, old)
        assert sorted([a.result(timeout=10), b.result(timeout=10)]) == [False, True]
    assert sorted(d.status for d in load_store(old.parent).docs) == ["active", "superseded"]


@pytest.mark.parametrize("field", ["superseded_by: record-absent", "supersedes: record-old@bad"])
def test_cannot_smuggle_broken_links_into_a_draft_or_its_publication(old, field):
    store = old.parent.parent
    doc_id = "20260101-widget-cache"
    with pytest.raises(drafts.WriteRefused):
        drafts.create_draft(store, doc_id, DRAFT_CONTENT.replace("superseded_by:", field), drafts.CLI)
    drafts.create_draft(store, doc_id, DRAFT_CONTENT, drafts.CLI)
    path = old.parent / f"{doc_id}.md"
    version = version_of(path.read_bytes())
    with pytest.raises(drafts.WriteRefused):
        drafts.complete_draft(store, doc_id, ACTIVE_CONTENT.replace("superseded_by:", field),
                              version, drafts.CLI)
    assert parse_document(path).status == "draft"


def test_cli_checks_the_original_version_then_retries_safely(old, capsys):
    write_file(old.parent, f"{NEW}.md", ACTIVE)
    args = ["supersede", OLD, "--by", NEW, "--store", str(old.parent.parent), "--expected-version"]
    assert main(args + ["0000000000000000"]) == 2
    assert "changed since you read it" in capsys.readouterr().out
    version = version_of(old.read_bytes())
    assert main(args + [version]) == 0
    assert main(args + [version]) == 0
    assert parse_document(old).superseded_by == NEW


def test_complete_the_earlier_edge_before_moving_the_successor_again(old):
    version = version_of(old.read_bytes())
    new = write_file(old.parent, f"{NEW}.md", ACTIVE.replace(
        "status:", f'supersedes: "{OLD}@{version}"\nstatus:'
    ))
    latest = "record-latest"
    write_file(old.parent, f"{latest}.md", ACTIVE.replace(NEW, latest))
    assert _mark(new, latest)[1]
    assert not _mark(old)[1]
    assert not _mark(new, latest)[1]


def test_date_shaped_successor_is_replayable(old):
    date = "2026-01-03"
    write_file(old.parent, f"{date}.md", ACTIVE.replace(NEW, date))
    version = version_of(old.read_bytes())
    assert not _mark(old, date)[1]
    assert not _mark(old, date, version)[1]
    assert main(["doctor", "--integrity", "--store", str(old.parent.parent)]) == 0


_CRASH = """
import os, sys
from pathlib import Path
from engmem import drafts, mcp_documents
from engmem.staging import version_of

store, point, old, new, content = sys.argv[1:]
store = Path(store)
version = version_of((store / 'sessions' / f'{old}.md').read_bytes())
draft = store / 'sessions' / f'{new}.md'
replace = os.replace

def crash(source, target):
    phase = 'publish' if target == draft else 'retire'
    if point == 'before-' + phase:
        os._exit(47)
    replace(source, target)
    if point == 'after-' + phase:
        os._exit(47)

os.replace = crash
drafts.complete_draft(store, new, content, version_of(draft.read_bytes()), drafts.CLI)
mcp_documents.mark_superseded(store, old, new, version, drafts.CLI)
"""


@pytest.mark.parametrize(("point", "published"), [
    ("before-publish", {OLD}),
    ("after-publish", {OLD, NEW}),
    ("before-retire", {OLD, NEW}),
    ("after-retire", {NEW}),
])
def test_process_death_cannot_unpublish_both_decisions(old, point, published, capsys):
    store = old.parent.parent
    version = version_of(old.read_bytes())
    draft = DRAFT_CONTENT.replace("20260101-widget-cache", NEW)
    final = ACTIVE_CONTENT.replace("20260101-widget-cache", NEW).replace(
        "superseded_by:", f'supersedes: "{OLD}@{version}"'
    )
    drafts.create_draft(store, NEW, draft, drafts.CLI)
    result = subprocess.run(
        [sys.executable, "-c", _CRASH, str(store), point, OLD, NEW, final],
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
        timeout=30,
    )
    assert result.returncode == 47
    loaded = load_store(old.parent)
    assert not loaded.errors
    assert {doc.id for doc in loaded.docs if doc.status == "active"} == published
    check = ["doctor", "--integrity", "--store", str(store)]
    assert main(check) == 1
    assert "write-lock" in capsys.readouterr().out
    for lock in old.parent.glob(".*.md.write-lock"):
        lock.rmdir()
    if NEW not in published:
        path = old.parent / f"{NEW}.md"
        drafts.complete_draft(store, NEW, final, version_of(path.read_bytes()), drafts.CLI)
    if OLD in published:
        assert main(check) == 1
        assert f"engmem supersede {OLD} --by {NEW} --expected-version {version}" in capsys.readouterr().out
    assert not _mark(old, version=version)[1]
    assert main(check) == 0


def test_replay_does_not_confirm_a_link_from_an_implicit_id(old):
    write_file(old.parent, f"{NEW}.md", ACTIVE)
    old.write_bytes(f"---\nstatus: superseded\nsuperseded_by: {NEW}\n---\nOld.\n".encode())
    assert _mark(old)[1]


def test_supersession_preserves_delimiters_and_mixed_line_endings(old):
    write_file(old.parent, f"{NEW}.md", ACTIVE)
    original = b"---  \r\nid: record-old\nstatus: active\nsuperseded_by:\r\n --- \r\nOld.\r"
    old.write_bytes(original)
    assert not _mark(old)[1]
    expected = original.replace(b"active", b"superseded").replace(
        b"superseded_by:", b'superseded_by: "record-new"'
    )
    assert old.read_bytes() == expected


@pytest.mark.parametrize("invalid", ["!!bool random", "!!timestamp invalid", '!!float ""'])
def test_unrelated_broken_yaml_does_not_stop_recovery(old, invalid, capsys):
    write_file(old.parent, f"{NEW}.md", ACTIVE)
    write_file(old.parent, "broken-file.md", f"---\nstatus: {invalid}\n---\nPrivate note.\n")
    assert main(["doctor", "--integrity", "--store", str(old.parent.parent)]) == 1
    assert "broken-file" in capsys.readouterr().out
    assert not _mark(old)[1]


@requires_symlinks
@pytest.mark.parametrize("endpoint", [NEW, OLD])
def test_same_inode_via_a_link_is_not_the_verified_endpoint(old, endpoint, monkeypatch):
    from engmem import links

    new = write_file(old.parent, f"{NEW}.md", ACTIVE)
    path = old if endpoint == OLD else new
    moved = old.parent.parent / "moved.md"
    check = links.published_successor

    def swap(*args):
        doc = check(*args)
        path.rename(moved)
        path.symlink_to(moved)
        return doc

    monkeypatch.setattr(links, "published_successor", swap)
    assert _mark(old)[1]
    assert path.is_symlink()
    assert parse_document(moved if endpoint == OLD else old).status == "active"


LATER = "record-later"


def _replacement(doc_id, reference, status):
    front = f'---\nid: {doc_id}\nmode: daily\nstatus: {status}\nsupersedes: "{reference}"\n---\n'
    return front if status == "draft" else front + (
        "\n## Decision Log\n\n- Decision: Keep the lantern dark.\n- Reason: Oil ran out.\n- Source: #12\n"
    )


@pytest.fixture(params=["cli", "mcp"])
def write(request, old, monkeypatch, capsys):
    store = old.parent.parent

    def call(action, doc_id, content, version=None):
        if request.param == "mcp":
            arguments = {"id": doc_id, "content": content, "expected_store_key": store_key(store.resolve())}
            if version is not None:
                arguments["expected_version"] = version
            result, refused = rpc.call(store, name=f"engmem_{action}_draft", arguments=arguments)
            return rpc.text(result), refused
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(content.encode())))
        expected = [] if version is None else ["--expected-version", version]
        code = main(["draft", action, doc_id, *expected, "--store", str(store)])
        return capsys.readouterr().out, code != 0

    return call


def _files(sessions):
    return {path.name: path.read_bytes() for path in sessions.iterdir() if path.is_file()}


@pytest.mark.parametrize("prior", ["changed", "absent", "draft", "superseded", "already-replaced"])
def test_a_declared_replacement_is_checked_before_its_draft_exists(old, write, prior):
    reference = f"{OLD}@{version_of(old.read_bytes())}"
    if prior == "changed":
        old.write_bytes(old.read_bytes() + b"Trim the wick.\n")
    elif prior == "absent":
        old.unlink()
    elif prior == "already-replaced":
        write_file(old.parent, f"{NEW}.md", _replacement(NEW, reference, "active"))
    else:
        link = f"\nsuperseded_by: {NEW}" if prior == "superseded" else ""
        text = old.read_text(encoding="utf-8").replace("active", prior + link)
        reference = f"{OLD}@{version_of(write_file(old.parent, old.name, text).read_bytes())}"
    before = _files(old.parent)

    text, refused = write("create", LATER, _replacement(LATER, reference, "draft"))

    assert refused and "predecessor" in text, text
    assert _files(old.parent) == before


def test_one_replacement_survives_a_stale_version_and_an_interruption_with_the_same_pair(
    old, write, capsys,
):
    store, original = str(old.parent.parent), old.read_bytes()
    version = version_of(original)
    reference = f"{OLD}@{version}"
    text, refused = write("create", NEW, _replacement(NEW, reference, "draft"))
    assert not refused, text
    draft = (old.parent / f"{NEW}.md").read_bytes()
    final = _replacement(NEW, reference, "active")

    old.write_bytes(original + b"Trim the wick.\n")
    before = _files(old.parent)
    text, refused = write("complete", NEW, final, version_of(draft))
    assert refused and "predecessor changed" in text, text
    assert _files(old.parent) == before

    old.write_bytes(original)
    text, refused = write("complete", NEW, final, version_of(draft))
    assert not refused, text
    published = _files(old.parent)
    text, refused = write("create", LATER, _replacement(LATER, reference, "draft"))
    assert refused and "doctor --integrity" in text, text
    assert _files(old.parent) == published

    capsys.readouterr()
    assert main(["doctor", "--integrity", "--store", store]) == 1
    assert f"engmem supersede {OLD} --by {NEW} --expected-version {version}" in capsys.readouterr().out
    assert not _mark(old, version=version)[1]
    assert main(["doctor", "--integrity", "--store", store]) == 0
    capsys.readouterr()
    assert main(["read", OLD, "--store", store]) == 0
    assert f"current record: {NEW}" in capsys.readouterr().out
    assert set(_files(old.parent)) == {f"{OLD}.md", f"{NEW}.md"}


def test_a_replacement_draft_for_another_store_is_refused_before_it_exists(old):
    content = _replacement(NEW, f"{OLD}@{version_of(old.read_bytes())}", "draft")
    _, refused = rpc.call(old.parent.parent, name="engmem_create_draft", arguments={
        "id": NEW, "content": content, "expected_store_key": "0" * 64,
    })
    assert refused
    assert set(_files(old.parent)) == {f"{OLD}.md"}


def test_a_replacement_draft_waits_for_the_writer_of_its_predecessor(old, write, monkeypatch):
    monkeypatch.setattr(staging, "_LOCK_WAIT_SECONDS", 0.05)
    reference = f"{OLD}@{version_of(old.read_bytes())}"
    with staging.document_lock(old):
        before = _files(old.parent)
        text, refused = write("create", NEW, _replacement(NEW, reference, "draft"))
        assert refused and f"sessions/{OLD}.md is being written" in text, text
        assert _files(old.parent) == before
        plain = _replacement(LATER, reference, "draft").replace(f'supersedes: "{reference}"\n', "")
        text, refused = write("create", LATER, plain)
        assert not refused, text
    text, refused = write("create", NEW, _replacement(NEW, reference, "draft"))
    assert not refused, text


def test_no_engmem_writer_can_change_the_predecessor_before_the_draft_is_created(
    old, write, monkeypatch,
):
    monkeypatch.setattr(staging, "_LOCK_WAIT_SECONDS", 0.05)
    commit_new, attempts = drafts.commit_new, []

    def compete(source, target):
        with pytest.raises(staging.DocumentLockedError), staging.document_lock(old):
            pytest.fail("the predecessor was writable between its check and the create")
        attempts.append(target.name)
        commit_new(source, target)

    monkeypatch.setattr(drafts, "commit_new", compete)
    reference = f"{OLD}@{version_of(old.read_bytes())}"
    text, refused = write("create", NEW, _replacement(NEW, reference, "draft"))
    assert not refused, text
    assert attempts == [f"{NEW}.md"]
    assert set(_files(old.parent)) == {f"{OLD}.md", f"{NEW}.md"}


@pytest.fixture
def pinned(old, write):
    reference = f"{OLD}@{version_of(old.read_bytes())}"
    text, refused = write("create", NEW, _replacement(NEW, reference, "draft"))
    assert not refused, text
    return reference


def _without_link(content):
    return "".join(x for x in content.splitlines(keepends=True) if not x.startswith("supersedes:"))


@pytest.mark.parametrize("state", ["current", "stale", "locked"])
@pytest.mark.parametrize("change", ["dropped", "other-document", "other-version"])
def test_completion_keeps_the_replacement_its_draft_declared(
    old, write, pinned, monkeypatch, state, change,
):
    monkeypatch.setattr(staging, "_LOCK_WAIT_SECONDS", 0.05)
    other = write_file(old.parent, "record-other.md", ACTIVE.replace(NEW, "record-other"))
    if state == "stale" or change == "other-version":
        old.write_bytes(old.read_bytes() + b"Trim the wick.\n")
    final = {
        "dropped": _without_link(_replacement(NEW, pinned, "active")),
        "other-document": _replacement(
            NEW, f"record-other@{version_of(other.read_bytes())}", "active"),
        "other-version": _replacement(NEW, f"{OLD}@{version_of(old.read_bytes())}", "active"),
    }[change]
    before = _files(old.parent)
    version = version_of(before[f"{NEW}.md"])

    with staging.document_lock(old) if state == "locked" else nullcontext():
        text, refused = write("complete", NEW, final, version)

    assert refused, text
    if not (state == "locked" and change == "other-version"):
        assert "`supersedes`" in text and "new draft under another id" in text, text
    assert _files(old.parent) == before


@pytest.mark.parametrize("mode", ["daily", "research"])
def test_a_draft_without_a_link_can_first_declare_the_replacement_at_completion(old, write, mode):
    reference = f"{OLD}@{version_of(old.read_bytes())}"
    draft = _without_link(_replacement(NEW, reference, "draft")).replace("daily", mode)
    path = write_file(old.parent, f"{NEW}.md", draft)
    final = _replacement(NEW, reference, "active").replace("daily", mode)

    text, refused = write("complete", NEW, final, version_of(path.read_bytes()))

    assert not refused, text
    assert path.read_bytes() == final.encode()


def test_a_changed_predecessor_is_recovered_with_a_new_draft(old, write, pinned, capsys):
    store = str(old.parent.parent)
    old.write_bytes(old.read_bytes() + b"Trim the wick.\n")
    abandoned = old.parent / f"{NEW}.md"
    draft = abandoned.read_bytes()
    text, refused = write("complete", NEW, _replacement(NEW, pinned, "active"), version_of(draft))
    assert refused and "new draft under another id" in text, text

    current = version_of(old.read_bytes())
    for action, status in (("create", "draft"), ("complete", "active")):
        version = None if action == "create" else version_of((old.parent / f"{LATER}.md").read_bytes())
        content = _replacement(LATER, f"{OLD}@{current}", status)
        text, refused = write(action, LATER, content, version)
        assert not refused, text
    assert not _mark(old, LATER, current)[1]
    assert abandoned.read_bytes() == draft

    capsys.readouterr()
    assert main(["doctor", "--integrity", "--store", store]) == 1
    assert NEW in capsys.readouterr().out
    assert main(["history", "--document", OLD, "--store", store]) == 0
    assert f"{LATER} [active] | sessions/{LATER}.md" in capsys.readouterr().out
    assert abandoned.read_bytes() == draft
    abandoned.unlink()
    assert main(["doctor", "--integrity", "--store", store]) == 0


@pytest.mark.parametrize("action", ["create", "complete"])
@pytest.mark.parametrize("claim", ["active", "superseded", None])
def test_conflicting_copies_cannot_hide_a_published_successor(old, write, action, claim):
    reference = f"{OLD}@{version_of(old.read_bytes())}"
    content = _replacement(LATER, reference, "draft")
    version = None
    if action == "complete":
        text, refused = write("create", LATER, content)
        assert not refused, text
        version = version_of((old.parent / f"{LATER}.md").read_bytes())
        content = _replacement(LATER, reference, "active")
    copy = _replacement(NEW, reference, "active")
    copy = copy.replace("active", claim) if claim else _without_link(copy)
    write_file(old.parent, f"{NEW}.md", copy)
    write_file(old.parent, "hidden-copy.md", copy + "Private note.\n")
    before = _files(old.parent)

    text, refused = write(action, LATER, content, version)

    assert refused is (claim is not None), text
    if claim:
        assert _files(old.parent) == before
        assert all(private not in text for private in (NEW, "hidden-copy", "Private note"))
