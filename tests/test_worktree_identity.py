"""B16: every worktree of one local repository is that repository, each with its own HEAD."""

import json

import pytest

from support.docs import write_file
from support.git import git as _git, requires_git
from support.search import run_search

from engmem.cli import main
from engmem.provenance import find_checkout

pytestmark = [requires_git, pytest.mark.usefixtures("hermetic_git")]


def _commit(folder):
    _git(folder, "commit", "--allow-empty", "-q", "-m", "change")
    return _git(folder, "rev-parse", "HEAD")


def _repository(path, *options):
    path.mkdir(parents=True)
    _git(path, "init", "-q", *options)
    return _commit(path)


@pytest.fixture
def orders(tmp_path):
    root = tmp_path / "work" / "orders"
    head = _repository(root)
    fix = tmp_path / "work" / "orders-fix"
    _git(root, "worktree", "add", "-q", "-b", "fix", str(fix))
    return root, head, fix, _commit(fix)


@pytest.fixture
def store(tmp_path):
    (tmp_path / "store" / "sessions").mkdir(parents=True)
    return tmp_path / "store"


def _note(store, name, *, repo="orders", anchor=None, status="active"):
    verified = f"verified_at: {{{repo}: {anchor}}}\n" if anchor else ""
    write_file(store / "sessions", f"{name}.md", (
        f"---\nid: {name}\ntitle: {name}\ndate: 2026-12-30\nstatus: {status}\n"
        f"entities: [Settings]\nrepos: [{repo}]\n{verified}---\n\n## Decision Log\n\nRead once.\n"
    ))


def test_a_linked_worktree_takes_the_repository_name_and_its_own_head(orders):
    root, head, fix, fix_head = orders
    assert head != fix_head
    main_checkout, linked = find_checkout(root), find_checkout(fix)
    assert (main_checkout.name, main_checkout.head) == ("orders", head)
    assert (linked.name, linked.head) == ("orders", fix_head)
    assert linked.path.endswith("orders-fix") and linked.folder == "orders-fix"


def test_a_subdirectory_of_a_worktree_is_the_same_repository(orders):
    _, _, fix, fix_head = orders
    (fix / "src" / "deep").mkdir(parents=True)
    found = find_checkout(fix / "src" / "deep")
    assert (found.name, found.head) == ("orders", fix_head)


def test_each_worktree_compares_its_own_head(orders, store, monkeypatch, capsys):
    root, head, fix, fix_head = orders
    _note(store, "20261230-settings", anchor=fix_head)
    monkeypatch.chdir(fix)
    assert "same commit as HEAD" in run_search(store, "Settings", capsys=capsys)[1]
    monkeypatch.chdir(root)
    out = run_search(store, "Settings", capsys=capsys)[1]
    assert f"HEAD is now {head[:7]}" in out and "same commit as HEAD" not in out


def test_drafts_of_the_repository_are_found_from_either_folder(orders, store, monkeypatch, capsys):
    root, _, fix, _ = orders
    _note(store, "20261230-shared", status="draft")
    _note(store, "20261229-earlier", repo="orders-fix", status="draft")
    monkeypatch.chdir(fix)
    assert main(["draft", "status", "--store", str(store)]) == 0
    out = capsys.readouterr().out
    assert "20261230-shared" in out and "20261229-earlier" in out
    monkeypatch.chdir(root)
    assert main(["draft", "status", "--store", str(store)]) == 0
    out = capsys.readouterr().out
    assert "20261230-shared" in out and "20261229-earlier" not in out


def test_the_session_hook_uses_the_repository_name(orders, store, monkeypatch, capsys):
    import datetime

    _, _, fix, _ = orders
    today = datetime.date.today().isoformat()
    write_file(store / "sessions", "20261230-shared.md", (
        f"---\nid: 20261230-shared\ntitle: S\ndate: {today}\nstatus: draft\nrepos: [orders]\n---\n"
    ))
    monkeypatch.chdir(fix)
    assert main(["draft", "status", "--hook", "--store", str(store)]) == 0
    assert "20261230-shared" in json.loads(capsys.readouterr().out)["systemMessage"]


def test_a_clone_is_named_by_its_own_folder(orders, tmp_path):
    root, head, _, _ = orders
    clone = tmp_path / "work" / "orders-copy"
    _git(root, "clone", "-q", str(root), str(clone))
    found = find_checkout(clone)
    assert (found.name, found.head) == ("orders-copy", head)


def test_a_worktree_of_a_bare_repository_keeps_its_folder_name(orders, tmp_path):
    root, _, _, _ = orders
    bare = tmp_path / "work" / "source.git"
    _git(root, "clone", "-q", "--bare", str(root), str(bare))
    folder = tmp_path / "work" / "payments"
    _git(bare, "worktree", "add", "-q", "-b", "pay", str(folder))
    assert find_checkout(folder).name == "payments"


def test_a_separate_git_directory_keeps_the_folder_name(tmp_path):
    folder = tmp_path / "work" / "ledger"
    (tmp_path / "gitdirs").mkdir()
    _repository(folder, f"--separate-git-dir={tmp_path / 'gitdirs' / 'ledger-data'}")
    assert (folder / ".git").is_file()
    assert find_checkout(folder).name == "ledger"


@pytest.mark.parametrize("name", ["worktrees", "orders/.git-tools"])
def test_an_ordinary_checkout_is_never_taken_for_a_linked_one(tmp_path, name):
    folder = tmp_path / name
    head = _repository(folder)
    found = find_checkout(folder)
    assert (found.name, found.head) == (folder.name, head)


def test_a_worktree_without_a_commit_still_names_the_repository(orders):
    root, _, fix, _ = orders
    _git(fix, "checkout", "-q", "--orphan", "empty")
    found = find_checkout(fix)
    assert found.name == "orders" and found.head is None
    assert "has no commit at HEAD yet" in found.reason


def test_a_worktree_folder_name_verifies_nothing(orders, store, monkeypatch, capsys):
    """An equal name says which record to compare, not that the source is trusted."""
    _, _, _, fix_head = orders
    _note(store, "20261230-settings", repo="orders-fix", anchor=fix_head)
    monkeypatch.chdir(orders[2])
    out = run_search(store, "Settings", capsys=capsys)[1]
    assert "same commit as HEAD" not in out and "no checkout of it here" in out
