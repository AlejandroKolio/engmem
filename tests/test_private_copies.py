import os
import stat
from pathlib import Path

import pytest

from engmem import cache, confined, doctor
from test_managed_writes import ACTIVE, DOC_ID, DRAFT, _cli, _version_in


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")
@pytest.mark.parametrize("mask", [0o022, 0o077])
def test_save_search_and_read_keep_copies_private(tmp_path, capsys, monkeypatch, mask):
    store = tmp_path / "store"
    (store / "sessions").mkdir(parents=True)
    root = tmp_path / "cache"
    modes = []
    replace = Path.replace

    def observe(path, target):
        if path.parent == root:
            modes.append(stat.S_IMODE(path.stat().st_mode))
        return replace(path, target)

    monkeypatch.setattr(Path, "replace", observe)
    previous = os.umask(mask)
    try:
        with cache.using_cache_root(root):
            code, out = _cli(capsys, monkeypatch, store, DRAFT, "draft", "create", DOC_ID)
            assert code == 0, out
            code, out = _cli(capsys, monkeypatch, store, ACTIVE, "draft", "complete", DOC_ID,
                             "--expected-version", _version_in(out))
            assert code == 0, out
            for op, value in [("search", "Orders"), ("read", DOC_ID)]:
                code, out = _cli(capsys, monkeypatch, store, None, op, value, "--session", DOC_ID)
                assert code == 0, out
            cache.store(store / "sessions" / f"{DOC_ID}.md", "updated", {})
    finally:
        os.umask(previous)
    assert len(modes) >= 2 and set(modes) == {0o600}
    assert (store / "telemetry.jsonl").exists() and (store / "cost.jsonl").exists()
    assert (store / "versions" / DOC_ID).is_dir()
    for path in [root, *root.iterdir(), *store.rglob("*")]:
        if path != store / "sessions":
            assert stat.S_IMODE(path.stat().st_mode) == (0o700 if path.is_dir() else 0o600), path


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")
def test_warn_without_reading_or_changing_old_permissions(tmp_path):
    root = tmp_path / "cache"
    root.mkdir(mode=0o700)
    paths = [root / "private-name.json", tmp_path / "telemetry.jsonl"]
    for path in paths:
        path.write_text("private-body", encoding="utf-8")
        path.chmod(0o644)
    with cache.using_cache_root(root):
        findings = doctor._private_copy_findings(tmp_path)
    assert findings and all(item.status == doctor.Status.WARNING for item in findings)
    assert "private-" not in str(findings)
    assert "cache" in str(findings) and "telemetry" in str(findings)
    assert all(stat.S_IMODE(path.stat().st_mode) == 0o644 for path in paths)


@pytest.mark.skipif(os.name != "nt", reason="Windows append fallback and inherited ACLs")
def test_windows_private_copy_round_trip(tmp_path):
    with cache.using_cache_root(tmp_path / "cache"):
        cache.store(tmp_path / "note.md", "key", {"answer": 1})
        assert cache.load(tmp_path / "note.md", "key") == {"answer": 1}
        confined.append_line(tmp_path / "cost.jsonl", confined.LOG_DEPTH, b"{}")
        assert (tmp_path / "cost.jsonl").read_bytes() == b"{}\n"
        assert not doctor._private_copy_findings(tmp_path)
