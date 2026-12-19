import os
import subprocess
import sys
from pathlib import Path

import pytest

from support.platform import requires_posix_modes, requires_symlinks

NOTE = """## Task
Repair the lantern timer

## Progress
Смена дня проверена. A manual reset did not help.

## Tests
test_midnight failed

## Next step
Check the timezone boundary.
"""


def git(root, *args):
    return subprocess.check_output(
        ["git", "-c", "user.name=Demo", "-c", "user.email=demo@example.org", *args],
        cwd=root,
    ).decode().strip()


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    root = tmp_path / "lantern"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "core.autocrlf", "false")
    (root / "clock").write_bytes(b"one")
    (root / ".gitignore").write_bytes(b"ignored\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "start")
    return root


def cli(root, *args, note="", error=False, store=None):
    store = store or root.parent / "memory"
    result = subprocess.run(
        [sys.executable, "-m", "engmem.cli", *args, "--store", str(store)],
        cwd=root, input=note.encode(), capture_output=True, timeout=20,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
    )
    out = result.stdout.decode().replace("\r\n", "\n")
    assert result.returncode == (2 if error else 0), (out, result.stderr)
    if error:
        assert "error:" in out and "Traceback" not in result.stderr.decode()
    return out


def test_new_agent_can_continue_without_a_decision_or_a_draft(project):
    saved = cli(project, "checkpoint", "timer", note=NOTE)
    listing = cli(project, "checkpoints")
    assert "timer" in saved and "Repair the lantern timer" in listing
    subdir = project / "src"
    subdir.mkdir()
    (project / "ignored").write_bytes(b"noise")
    resumed = cli(subdir, "resume", store=project.parent / "memory")
    assert "unchanged" in resumed and NOTE in resumed
    assert git(project, "rev-parse", "HEAD") in resumed
    assert git(project, "branch", "--show-current") in resumed
    assert not (project.parent / "memory" / "sessions").exists()


def test_versions_latest_selection_and_unknown_id(project):
    cli(project, "checkpoint", "timer", note=NOTE)
    cli(project, "checkpoint", "timer", note=NOTE.replace("Repair", "Retest"))
    saved = cli(project, "checkpoint", note=NOTE.replace("Repair", "Ship"))
    latest = cli(project, "resume")
    assert "Ship the lantern" in latest
    assert saved.split()[1] in latest
    assert "Retest the lantern" in cli(project, "resume", "timer")
    assert len(list((project.parent / "memory/checkpoints").glob("*.md"))) == 3
    assert "no checkpoint" in cli(project, "resume", "other", error=True)


@pytest.mark.parametrize("kind", ["unstaged", "untracked", "staged", "deleted"])
def test_snapshot_detects_dirty_to_dirty_and_never_copies_source(project, kind):
    path = project / ("new file" if kind == "untracked" else "clock")
    if kind == "deleted":
        path.unlink()
    else:
        path.write_bytes(b"SECRET_12")
    if kind == "staged":
        git(project, "add", "clock")
    cli(project, "checkpoint", note=NOTE)
    same = cli(project, "resume")
    assert "unchanged" in same and kind in same and path.name in same
    assert b"SECRET_12" not in next((project.parent / "memory/checkpoints").glob("*.md")).read_bytes()
    if kind == "staged":
        git(project, "reset", "-q", "HEAD", "clock")
    else:
        path.write_bytes(b"SECRET_34")
    assert "re-check" in cli(project, "resume")


def test_branch_head_unborn_and_repo_isolation(project, tmp_path):
    other = tmp_path / "other" / project.name
    other.mkdir(parents=True)
    git(other, "init", "-q")
    store = tmp_path / "memory"
    cli(project, "checkpoint", "timer", note=NOTE)
    assert "no checkpoint" in cli(other, "resume", "timer", store=store, error=True)
    cli(other, "checkpoint", "timer", note=NOTE, store=store)
    assert "unborn" in cli(other, "resume", store=store)
    git(project, "checkout", "-qb", "next")
    assert "re-check" in cli(project, "resume")
    git(project, "commit", "--allow-empty", "-qm", "progress")
    git(project, "checkout", "-q", "--detach")
    changed = cli(project, "resume")
    assert "detached" in changed and git(project, "rev-parse", "HEAD") in changed


@pytest.mark.parametrize(("task", "body"), [
    ("../escape", NOTE), ("bad\nname", NOTE), ("timer", "## Task\nDoing"),
    ("timer", NOTE + "a" * 32768), ("timer", "## Task\n## Next step\nNext"),
], ids=["path", "control", "missing-next", "oversize", "empty-task"])
def test_bad_input_never_publishes(project, task, body):
    cli(project, "checkpoint", task, note=body, error=True)
    assert not (project.parent / "memory/checkpoints").exists()


def test_corrupt_newest_never_falls_back_to_old_work(project):
    cli(project, "checkpoint", "timer", note=NOTE)
    cli(project, "checkpoint", "timer", note=NOTE)
    newest = sorted((project.parent / "memory/checkpoints").glob("*.md"))[-1]
    newest.write_bytes(b"broken")
    assert "Repair" not in cli(project, "resume", error=True)


@requires_symlinks
def test_refuse_store_links_and_store_in_project(project, tmp_path):
    store = tmp_path / "memory"
    store.mkdir()
    (store / "checkpoints").symlink_to(project, target_is_directory=True)
    cli(project, "checkpoint", note=NOTE, error=True)
    cli(project, "checkpoint", note=NOTE, store=project / "notes", error=True)
    assert not list(project.glob("*.md")) and not (project / "notes").exists()


@requires_posix_modes
def test_no_filter_or_monitor_or_fifo_and_safe_paths(project):
    (project / "pipe").write_bytes(b"regular")
    git(project, "add", "pipe")
    (project / "pipe").unlink()
    git(project, "config", "filter.test.clean", "touch CLEAN; cat")
    git(project, "config", "core.fsmonitor", "touch MONITOR; exit 1")
    (project / ".gitattributes").write_bytes(b"clock filter=test\n")
    (project / "clock").write_bytes(b"edited")
    (project / "a\tb\nc").write_bytes(b"ok")
    os.mkfifo(project / "pipe")
    cli(project, "checkpoint", note=NOTE)
    result = cli(project, "resume")
    assert "incomplete" in result and "unchanged" not in result
    assert "a\tb\nc" not in result and "a\\t" in result.replace("\\x09", "\\t")
    assert not (project / "CLEAN").exists() and not (project / "MONITOR").exists()


def test_note_at_input_limit_round_trips_without_final_newline(project):
    note = NOTE + "a" * (32768 - len(NOTE.encode()))
    cli(project, "checkpoint", note=note)
    assert note in cli(project, "resume")


def test_checkpoint_directory_cannot_be_the_worktree(project):
    root = project.rename(project.parent / "checkpoints")
    cli(root, "checkpoint", note=NOTE, store=root.parent, error=True)
    assert not list(root.glob("*.md"))


@requires_symlinks
def test_symlink_component_cannot_import_work_and_partial_save_never_matches(project):
    folder = project / "source"
    folder.mkdir()
    (folder / "test").write_bytes(b"sample")
    git(project, "add", "source/test")
    outside = folder.rename(project.parent / "outside")
    folder.symlink_to(outside, target_is_directory=True)
    cli(project, "checkpoint", note=NOTE)
    folder.unlink()
    outside.rename(folder)
    resumed = cli(project, "resume")
    assert "incomplete" in resumed and "unchanged" not in resumed and NOTE in resumed


@requires_posix_modes
@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root can read private files")
def test_git_listing_warning_is_not_a_complete_scan(project):
    folder = project / "private"
    folder.mkdir()
    (folder / "file").write_bytes(b"source")
    cli(project, "checkpoint", note=NOTE)
    folder.chmod(0)
    try:
        result = cli(project, "resume")
        assert "incomplete" in result and "unchanged" not in result
    finally:
        folder.chmod(0o700)


def test_listing_identifies_broken_task_and_keeps_other_tasks(project):
    cli(project, "checkpoint", "ok", note=NOTE)
    cli(project, "checkpoint", "broken", note=NOTE)
    next((project.parent / "memory/checkpoints").glob("*-broken.md")).write_bytes(b"corrupt")
    listing = cli(project, "checkpoints", error=True)
    assert "broken" in listing and "ok " in listing and "Repair" in listing
    assert "Repair" in cli(project, "resume", "ok")


def test_replacement_project_at_same_path_does_not_inherit_checkpoints(project):
    cli(project, "checkpoint", "timer", note=NOTE)
    project.rename(project.parent / "original")
    project.mkdir()
    git(project, "init", "-q")
    assert "no checkpoint" in cli(project, "resume", error=True)
    assert "Repair" not in cli(project, "checkpoints")


def test_resume_hint_keeps_store_choice(project, monkeypatch):
    store = project.parent / "separate store"
    monkeypatch.setenv("ENGMEM_HOME", str(project.parent / "memory"))
    cli(project, "checkpoint", "timer", note=NOTE)
    saved = cli(project, "checkpoint", "timer", note=NOTE.replace("Repair", "Retest"), store=store)
    assert "--store" in saved and str(store.resolve()) in saved
    assert "Retest" in cli(project, "resume", "timer", store=store)


def test_repeated_edits_identify_the_file_and_show_a_truncated_title(project):
    note = NOTE.replace("Repair the lantern timer", "L" * 155)
    (project / "test_timer.py").write_bytes(b"early")
    (project / "other").write_bytes(b"noise")
    cli(project, "checkpoint", note=note)
    (project / "test_timer.py").write_bytes(b"later")
    resumed = cli(project, "resume")
    assert "changed again: untracked test_timer.py" in resumed
    assert "changed again: untracked other" not in resumed
    assert resumed.splitlines()[0].endswith("…") and note in resumed
