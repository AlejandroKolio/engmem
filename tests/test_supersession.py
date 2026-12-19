import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from support.docs import ACTIVE_CONTENT, DRAFT_CONTENT, write_file
from support.platform import requires_symlinks

from engmem import drafts, mcp_documents
from engmem.cli import main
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
