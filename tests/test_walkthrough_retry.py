import os
from pathlib import Path
import tempfile

import pytest

from engmem import cache, cli, retry_demo
from engmem.shell import shell_argument


def test_retry_can_run_twice_without_a_personal_store_or_cache(tmp_path, monkeypatch, capsys):
    store = tmp_path / "personal"
    personal_cache = tmp_path / "cache"
    cached = personal_cache / "engmem" / "existing.json"
    cached.parent.mkdir(parents=True)
    cached.write_bytes(b"{}")
    monkeypatch.setenv("ENGMEM_HOME", str(store))
    monkeypatch.setenv("XDG_CACHE_HOME", str(personal_cache))

    for _ in range(2):
        assert cli.main(["walkthrough", "retry"]) == 0
        out, err = capsys.readouterr()
        assert not err
        search, read = out.split("> engmem read order-retries --role decisions")
        assert search.startswith('> engmem search "order request_id"')
        assert "order-attempts: superseded by order-retries" in search
        assert "Reuse one request_id per order, including retries." in read
        assert "cite as (Reuse Log prior-doc): order-retries@" in read
        assert "Generate a new request_id" not in out
        note = Path(search.split("path: ")[1].splitlines()[0])
        assert f"--store {shell_argument(str(note.parents[1]))}" in search
        assert f"--store {shell_argument(str(note.parents[1]))}" in read
        assert "temporary store and cache" in out and "removed on exit" in out
        assert "engmem walkthrough retry" in out
        assert not note.parents[2].exists()
        assert os.environ["XDG_CACHE_HOME"] == str(personal_cache)
        assert list(cached.parent.iterdir()) == [cached]
        assert cached.read_bytes() == b"{}"
        assert not store.exists()


@pytest.mark.parametrize("configured", [True, False])
@pytest.mark.parametrize("failure, commands", [("search", ["search"]), ("read", ["search", "read"])])
def test_retry_propagates_failures_and_cleans_up(monkeypatch, configured, failure, commands):
    if not configured:
        monkeypatch.delenv("XDG_CACHE_HOME")
    before = os.environ.get("XDG_CACHE_HOME")
    original_cache = cache.cache_root()
    calls = []
    stores = []

    def run(args, *, required_ids=None):
        command = args.command
        store = Path(args.store)
        assert (store / "sessions" / "order-retries.md").is_file()
        assert cache.cache_root().parent == store.parent
        assert os.environ.get("XDG_CACHE_HOME") == before
        stores.append(store)
        calls.append(command)
        return 7 if command == failure else 0

    monkeypatch.setattr(cli, "cmd_search", run)
    monkeypatch.setattr(cli, "cmd_read", run)
    assert cli.main(["walkthrough", "retry"]) == 7
    assert calls == commands
    assert len(set(stores)) == 1
    assert not stores[0].parent.exists()
    assert cache.cache_root() == original_cache
    assert os.environ.get("XDG_CACHE_HOME") == before


def test_retry_reports_io_errors(monkeypatch, capsys):
    def denied(*args, **kwargs):
        raise PermissionError("cannot create temporary directory")

    monkeypatch.setattr(tempfile, "mkdtemp", denied)
    assert cli.main(["walkthrough", "retry"]) == 2
    for stream in capsys.readouterr():
        assert "walkthrough retry" in stream
        assert "cannot create temporary directory" in stream
        assert "Traceback" not in stream


@pytest.mark.parametrize("args, expected", [
    (["retry", "--verify"], ["retry", "--verify"]),
    (["retry", "--dir", "demo"], ["retry", "--dir"]),
    (["retry", "--dir="], ["retry", "--dir"]),
    (["retry", "--dir", "demo", "--verify"], ["retry", "--dir", "--verify"]),
    (["codex"], ["codex", "--dir"]),
    (["codex", "--dir="], ["codex", "--dir"]),
    (["handoff", "--verify"], ["handoff", "--dir"]),
    (["unknown"], ["unknown", "codex", "handoff", "retry"]),
])
def test_invalid_walkthroughs_fail_before_setup(args, expected, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tempfile, "mkdtemp", lambda **kwargs: pytest.fail("unexpected setup"))
    assert cli.main(["walkthrough", *args]) == 2
    for stream in capsys.readouterr():
        assert all(word in stream for word in expected)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("original", [
    pytest.param("---\nid: [broken\n---\n", id="malformed"),
    pytest.param(retry_demo.ORIGINAL.replace("id: order-attempts", "id: other-attempts"), id="wrong-id"),
])
def test_retry_stops_if_the_superseded_decision_cannot_be_loaded(original, monkeypatch, capsys):
    monkeypatch.setattr(retry_demo, "ORIGINAL", original)
    assert cli.main(["walkthrough", "retry"]) == 2
    out, err = capsys.readouterr()
    assert "order-attempts.md" in err
    assert "error:" in out
    assert "> engmem read" not in out
    assert "OrderBook.place_order" not in out
