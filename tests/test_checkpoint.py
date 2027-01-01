import os
import subprocess
import sys
from pathlib import Path

import pytest

from support.platform import requires_permission_enforcement, requires_posix_modes, requires_symlinks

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


def _run_cli(root, *args, note="", store=None):
    store = store or root.parent / "memory"
    return subprocess.run(
        [sys.executable, "-m", "engmem.cli", *args, "--store", str(store)],
        cwd=root, input=note.encode(), capture_output=True, timeout=20,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
    )


def cli(root, *args, note="", error=False, store=None):
    result = _run_cli(root, *args, note=note, store=store)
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


def test_capture_is_manual_by_default_and_suggestions_never_publish(project):
    store = project.parent / "memory"
    assert "capture: manual" in cli(project, "capture", "show")
    assert cli(project, "capture", "event", "decision", "--note-stdin", note=NOTE) == ""
    cli(project, "capture", "set", "suggest")
    for event in ("decision", "bug-fix", "task-complete"):
        assert "engmem.save" in cli(project, "capture", "event", event)
    assert cli(project, "capture", "event", "commit") == ""
    assert not store.exists()


def test_capture_tracks_unfinished_work_across_agents_and_respects_mode_changes(project):
    store = project.parent / "memory"
    cli(project, "capture", "set", "auto-checkpoint")
    assert "--note-stdin" in cli(project, "capture", "event", "commit", error=True)
    assert "Next step" in cli(project, "capture", "event", "commit", "--note-stdin",
                              note="## Task\nTest", error=True)
    assert not store.exists()
    saved = cli(project, "capture", "event", "commit", "--note-stdin", note=NOTE)
    task = saved.split()[1]
    for event in ("decision", "bug-fix", "context-low", "session-end"):
        update = NOTE.replace("Repair", event)
        saved = cli(project, "capture", "event", event, task, "--revision", revision(saved),
                    "--note-stdin", note=update)
        assert f"saved {task} " in saved
    assert update in cli(project, "resume", task)
    assert "stays open" in cli(project, "capture", "event", "task-complete", task, "--note-stdin", note=NOTE)
    assert update in cli(project, "resume", task)
    cli(project, "capture", "set", "manual")
    assert cli(project, "capture", "event", "commit", task, "--note-stdin", note=NOTE) == ""
    assert len(list((store / "checkpoints").glob("*.md"))) == 5
    assert not (store / "sessions").exists()


def test_capture_does_not_follow_the_agent_to_a_different_store(project):
    cli(project, "capture", "set", "auto-checkpoint")
    other = project.parent / "personal"
    assert "capture: manual" in cli(project, "capture", "show", store=other)
    assert cli(project, "capture", "event", "context-low", "--note-stdin",
               store=other, note=NOTE) == ""
    assert not other.exists()
    assert "auto-checkpoint" in cli(project, "capture", "show")


def test_capture_rejects_a_switch_between_two_enabled_workspaces(project):
    from engmem.cli import main
    from engmem.capture import _setting

    store = project.parent / "memory"
    other = project.parent / "study"
    first = cli(project, "capture", "set", "auto-checkpoint")
    cli(project, "capture", "set", "auto-checkpoint", store=other)
    key = first.split("store-key: ")[1].splitlines()[0]
    assert "changed" in cli(project, "capture", "event", "commit", "--expected-store", key,
                            "--note-stdin", store=other, note=NOTE, error=True)
    assert not other.exists()
    _setting(store.resolve()).write_bytes(b"automatic\n")
    assert main(["capture", "show", "--store", str(store)]) == 2


def test_suggest_names_each_clients_save_command(project):
    out = cli(project, "capture", "set", "suggest")
    assert all(name in out for name in ("/engmem.save", "$engmem-save", "/engmem-save", "skill engmem-save"))


def test_implicit_workspace_requires_the_original_key_before_reading_stdin(project, monkeypatch, capsys):
    from support.docs import piped_stdin
    from engmem.cli import main

    monkeypatch.chdir(project)
    for name in ("work", "study"):
        store = project.parent / name
        assert main(["workspace", "create", name, "--store", str(store)]) == 0
        assert main(["workspace", "use", name]) == 0
        assert main(["capture", "set", "auto-checkpoint"]) == 0
    capsys.readouterr()
    assert main(["capture", "show"]) == 0
    key = capsys.readouterr().out.split("store-key: ")[1].splitlines()[0]
    event = ["capture", "event", "commit", "lantern", "--note-stdin"]
    stream = piped_stdin(NOTE)
    monkeypatch.setattr(sys, "stdin", stream)
    assert main(event) == 2
    assert stream.tell() == 0
    pinned = [*event, "--expected-store", key]
    assert main(pinned) == 0
    assert main(["resume", "lantern"]) == 0
    assert NOTE in capsys.readouterr().out
    assert main(["workspace", "use", "work"]) == 0
    stream.seek(0)
    assert main(pinned) == 2
    assert stream.tell() == 0
    assert not (project.parent / "work/checkpoints").exists()


def revision(output):
    return output.split("revision: ")[1].splitlines()[0]


def assert_check_instructions(text):
    instructions = " ".join(text.split())
    findings, _, checks = instructions.rpartition("## Findings")[2].partition("## Checks")
    assert "one-off check missing from tests" in findings and "inherited" in findings
    assert "exact safe input" in findings and "observed outcome" in findings
    assert "original source on every update" in findings
    assert "changed" in findings and "uncertain" in findings
    assert "recheck until rerun" in findings
    assert "only checks run in this session" in checks


def test_auto_capture_preserves_inherited_checks_as_findings(project):
    cli(project, "capture", "set", "auto-checkpoint")
    assert_check_instructions(cli(project, "capture", "show"))


@pytest.mark.parametrize("agent", ["claude", "codex"])
@pytest.mark.parametrize("command", ["checkpoint", "resume"])
def test_installed_handoff_preserves_inherited_checks_as_findings(env, store, agent, command):
    from engmem.cli import main

    home, _ = env
    assert main(["install", "--agent", agent, "--store", str(store)]) == 0
    if agent == "claude":
        path = home / ".claude" / "commands" / f"engmem.{command}.md"
    else:
        path = home / ".agents" / "skills" / f"engmem-{command}" / "SKILL.md"
    assert_check_instructions(path.read_text(encoding="utf-8"))


def test_findings_cannot_silently_disappear_at_the_next_handoff(project):
    cli(project, "capture", "set", "auto-checkpoint")
    note = NOTE + "\n## Findings\nUse UTC because 02:00 repeats. Source: timer_test.py\n"
    saved = cli(project, "checkpoint", "timer", note=note)
    for update in (NOTE, NOTE + "\n## Findings\n   \n"):
        out = cli(project, "capture", "event", "commit", "timer", "--note-stdin",
                  "--revision", revision(saved), note=update, error=True)
        assert "Findings" in out and "02:00" not in out
    assert "Findings" in cli(project, "checkpoint", "timer", note=NOTE, error=True)
    assert note in cli(project, "resume", "timer")
    updated = note.replace("Repair", "Retest")
    cli(project, "capture", "event", "commit", "timer", "--note-stdin",
        "--revision", revision(saved), note=updated)
    assert updated in cli(project, "resume")
    assert not (project.parent / "memory/sessions").exists()


def test_completed_selection_does_not_fall_back_to_other_open_task(project):
    credit = cli(project, "checkpoint", "credit", note=NOTE + "\nCREDIT_BODY\n")
    badge = cli(project, "checkpoint", "badge", note=NOTE + "\nBADGE_BODY\n")
    listing = cli(project, "checkpoints")
    assert {line.split()[0] for line in listing.splitlines()} == {"credit", "badge"}
    assert "CREDIT_BODY" not in listing and "BADGE_BODY" not in listing

    cli(project, "checkpoint", "credit", "--complete", revision(credit))
    selected = cli(project, "resume", "credit")
    assert selected.startswith("[completed] credit ")
    assert len(selected.splitlines()) == 1
    assert "revision:" not in selected
    assert "CREDIT_BODY" not in selected and "BADGE_BODY" not in selected

    latest = cli(project, "resume")
    assert latest.startswith("badge ") and revision(latest) == revision(badge)
    assert "BADGE_BODY" in latest


def test_completion_is_versioned_idempotent_and_does_not_revive_older_work(project):
    cli(project, "checkpoint", "other", note=NOTE.replace("Repair", "Ship"))
    old = revision(cli(project, "checkpoint", "timer", note=NOTE))
    saved = cli(project, "checkpoint", "timer", note=NOTE + "\n## Findings\nUse UTC\n")
    current = revision(saved)
    assert current != old and revision(cli(project, "resume")) == current
    assert "revision" in cli(project, "checkpoint", "timer", "--complete", old, error=True)
    assert "task" in cli(project, "checkpoint", "--complete", current, error=True)
    assert "Use UTC" in cli(project, "resume")
    for _ in range(2):
        assert "completed timer" in cli(project, "checkpoint", "timer", "--complete", current)
    assert "Ship" in cli(project, "resume")
    closed = cli(project, "resume", "timer")
    assert "completed" in closed and "Next step" not in closed
    listing = cli(project, "checkpoints")
    assert "completed" in listing and listing.count("timer ") == 1
    assert len(list((project.parent / "memory/checkpoints").glob("*.md"))) == 3
    cli(project, "checkpoint", "timer", "--reopen", current, note=NOTE.replace("Repair", "Reopen"))
    assert "Reopen" in cli(project, "resume")


def test_capture_closes_only_the_version_the_agent_saw_in_the_same_enabled_store(project):
    auto = cli(project, "capture", "set", "auto-checkpoint")
    assert "## Findings" in auto and "--revision" in auto
    key = auto.split("store-key: ")[1].splitlines()[0]
    saved = cli(project, "capture", "event", "decision", "timer", "--note-stdin", note=NOTE)
    event = ["capture", "event", "task-complete", "timer", "--revision", revision(saved)]
    assert "expected-store" in cli(project, *event, error=True)
    assert "changed" in cli(project, *event, "--expected-store", "another", error=True)
    assert "revision" in cli(project, "capture", "event", "task-complete", "timer")
    for mode in ("manual", "suggest"):
        cli(project, "capture", "set", mode)
        cli(project, *event, "--expected-store", key)
        assert NOTE in cli(project, "resume")
    cli(project, "capture", "set", "auto-checkpoint")
    out = cli(project, *event, "--expected-store", key)
    assert "completed timer" in out and "confirmation" in out
    assert "no checkpoint" in cli(project, "resume", error=True)
    assert not (project.parent / "memory/sessions").exists()


def test_malformed_completion_never_hides_the_current_task(project):
    cli(project, "checkpoint", "timer", note=NOTE)
    path = next((project.parent / "memory/checkpoints").glob("*.md"))
    path.with_suffix(".done").write_bytes(b"corrupt")
    assert "completion" in cli(project, "resume", error=True)


@requires_symlinks
def test_completion_never_follows_a_link(project):
    saved = cli(project, "checkpoint", "timer", note=NOTE)
    path = next((project.parent / "memory/checkpoints").glob("*.md"))
    target = project / "untouched"
    path.with_suffix(".done").symlink_to(target)
    cli(project, "checkpoint", "timer", "--complete", revision(saved), error=True)
    cli(project, "resume", error=True)
    assert not target.exists()


def test_late_agent_cannot_replace_newer_progress_or_reopen_completed_work(project):
    setup = cli(project, "capture", "set", "auto-checkpoint")
    key = setup.split("store-key: ")[1].splitlines()[0]
    event = ["capture", "event", "session-end", "timer", "--note-stdin", "--expected-store", key]
    old = revision(cli(project, *event, note=NOTE))
    new = revision(cli(project, "checkpoint", "timer", note=NOTE.replace("Repair", "Retest")))
    for args in ([], ["--revision", old]):
        assert "revision" in cli(project, *event, *args, note=NOTE, error=True)
    assert "Retest" in cli(project, "resume")
    cli(project, "checkpoint", "timer", "--complete", new)
    for args in ([], ["--revision", old], ["--revision", new]):
        cli(project, *event, *args, note=NOTE, error=True)
    assert "no checkpoint" in cli(project, "resume", error=True)
    assert len(list((project.parent / "memory/checkpoints").glob("*.md"))) == 2


def test_findings_in_earlier_sections_with_spaces_survive_update(project):
    cli(project, "checkpoint", "timer", note=NOTE + "\n## Findings  \nUTC\n## Findings\n")
    assert "Findings" in cli(project, "checkpoint", "timer", note=NOTE, error=True)


@pytest.mark.skipif(os.name != "posix", reason="POSIX read-only sandbox")
def test_read_checkpoint_without_temporary_files(project, monkeypatch, capsys):
    import tempfile

    from engmem.cli import main

    def denied(*args, **kwargs):
        raise PermissionError("no writable temporary directory")

    cli(project, "checkpoint", "timer", note=NOTE)
    folder = project / "src"
    folder.mkdir()
    monkeypatch.chdir(folder)
    monkeypatch.setattr(tempfile, "TemporaryFile", denied)
    store = ["--store", str(project.parent / "memory")]
    assert main(["checkpoints", *store]) == 0
    assert "Repair the lantern timer" in capsys.readouterr().out
    assert main(["resume", "timer", *store]) == 0
    original = capsys.readouterr().out
    assert NOTE in original and "worktree unchanged" in original
    (project / "clock").write_bytes(b"two")
    assert main(["resume", *store]) == 0
    updated = capsys.readouterr().out
    assert NOTE in updated and "worktree changed" in updated and "clock" in updated


@pytest.mark.skipif(os.name != "posix", reason="POSIX Git pipes")
@pytest.mark.parametrize(("script", "message"), [
    ("import os; os.write(2, b'x' * 200000); print('ok')", "reported a warning"),
    ("import os; os.write(1, b'x' * 200000)", "exceeded the listing limit"),
    ("import time; time.sleep(10)", "timed out"),
])
def test_bounded_git_reads(tmp_path, monkeypatch, script, message):
    from engmem import worktree

    executable = tmp_path / "git"
    executable.write_text(f"#!/bin/sh\nexec '{sys.executable}' -c \"{script}\"\n")
    executable.chmod(0o700)
    monkeypatch.setattr(worktree, "on_path", lambda name: str(executable))
    monkeypatch.setattr(worktree, "MAX_LISTING", 65536)
    monkeypatch.setattr(worktree, "GIT_LOOKUP_SECONDS", 2)
    with pytest.raises(ValueError, match=message):
        worktree._git(tmp_path, "ls-files")


def _probe(project, store, monkeypatch, capsys, *args):
    from engmem.cli import main

    monkeypatch.chdir(project)
    code = main(["doctor", "--checkpoint", "--store", str(store), *args])
    return code, capsys.readouterr().out


@pytest.mark.parametrize("existing", [True, False])
def test_checkpoint_probe_leaves_store_unchanged(project, monkeypatch, capsys, existing):
    store = project.parent / "memory"
    store.mkdir()
    if existing:
        cli(project, "checkpoint", "timer", note=NOTE)
    (store / ".checkpoint-other.write-lock").mkdir()
    before = {p: p.read_bytes() if p.is_file() else None for p in store.rglob("*")}
    code, out = _probe(project, store, monkeypatch, capsys)
    assert code == 0 and "ok: checkpoint write" in out and str(store) in out
    assert {p: p.read_bytes() if p.is_file() else None for p in store.rglob("*")} == before


@requires_permission_enforcement
@pytest.mark.parametrize("blocked,stage", [("", "lock"), ("checkpoints", "write")])
def test_checkpoint_probe_reports_denied_step(project, monkeypatch, capsys, blocked, stage):
    store = project.parent / "memory"
    (store / "sessions").mkdir(parents=True)
    (store / "checkpoints").mkdir()
    denied = store / blocked
    denied.chmod(0o555)
    try:
        code, out = _probe(project, store, monkeypatch, capsys)
    finally:
        denied.chmod(0o755)
    assert code == 1 and f"error: checkpoint {stage}" in out and str(denied) in out
    assert "ok:" not in out
    assert set(store.rglob("*")) == {store / "sessions", store / "checkpoints"}


@requires_symlinks
def test_checkpoint_probe_refuses_links(project, monkeypatch, capsys):
    store = project.parent / "memory"
    store.mkdir()
    other = project.parent / "other"
    other.mkdir()
    (store / "checkpoints").symlink_to(other, target_is_directory=True)
    code, out = _probe(project, store, monkeypatch, capsys)
    assert code == 1 and "error: checkpoint write" in out
    assert list(store.iterdir()) == [store / "checkpoints"] and not list(other.iterdir())


def test_checkpoint_probe_does_not_initialize_stores(project, monkeypatch, capsys):
    for store in (project / "memory", project.parent / "missing"):
        code, out = _probe(project, store, monkeypatch, capsys)
        assert code == 1 and "error:" in out and not store.exists()


@pytest.mark.parametrize("args", [["--agent", "codex"], ["--integrity"], ["--local"], ["--check-runtime", "abc"]])
def test_checkpoint_probe_rejects_mixed_modes(project, monkeypatch, capsys, args):
    code, out = _probe(project, project, monkeypatch, capsys, *args)
    assert code == 2 and "--checkpoint" in out


def test_checkpoint_probe_cleans_up_on_sync_failure(project, monkeypatch, capsys):
    store = project.parent / "memory"
    store.mkdir()

    def fail_sync(fd):
        raise OSError("sync failed")

    monkeypatch.setattr(os, "fsync", fail_sync)
    code, out = _probe(project, store, monkeypatch, capsys)
    assert code == 1 and "sync failed" in out
    assert not list(store.iterdir())


def test_checkpoint_probe_does_not_remove_an_existing_target(project, monkeypatch, capsys):
    from engmem import checkpoints

    token = checkpoints.uuid4()
    monkeypatch.setattr(checkpoints, "uuid4", lambda: token)
    store = project.parent / "memory"
    folder = store / "checkpoints"
    folder.mkdir(parents=True)
    target = folder / f".engmem-doctor-{token.hex}.tmp"
    target.write_bytes(b"existing")
    code, out = _probe(project, store, monkeypatch, capsys)
    assert code == 1 and "error: checkpoint write" in out
    assert list(folder.iterdir()) == [target] and target.read_bytes() == b"existing"


def test_checkpoint_probe_names_a_file_it_cannot_remove(project, monkeypatch, capsys):
    store = project.parent / "memory"
    store.mkdir()
    unlink = os.unlink

    def deny_cleanup(path, **kwargs):
        if Path(path).name.startswith(".engmem-doctor-"):
            raise PermissionError("cannot clean up " + str(path))
        return unlink(path, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "unlink", deny_cleanup)
        code, out = _probe(project, store, monkeypatch, capsys)
    [left] = (store / "checkpoints").iterdir()
    assert code == 1 and "cannot clean up" in out and left.name in out


def test_checkpoint_probe_detects_fallback_lock_cleanup_failure(project, monkeypatch, capsys):
    import errno

    store = project.parent / "memory"
    store.mkdir()
    rmdir = os.rmdir

    def no_links(*args, **kwargs):
        raise OSError(errno.EPERM, "no hard links")

    def deny_lock_removal(path, **kwargs):
        if str(path).endswith(".create-lock"):
            raise PermissionError("lock remains")
        return rmdir(path, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "supports_dir_fd", set())
        patch.setattr(os, "link", no_links)
        patch.setattr(os, "rmdir", deny_lock_removal)
        code, out = _probe(project, store, monkeypatch, capsys)
    [left] = (store / "checkpoints").iterdir()
    assert left.name.endswith(".create-lock")
    assert code == 1 and "error: checkpoint write" in out and left.name in out


@pytest.fixture
def held(project):
    """Creates the lock directory a save of `task` in this worktree would take."""
    from engmem.worktree import worktree_scope

    store = project.parent / "memory"
    store.mkdir()
    scope = worktree_scope(project.resolve())

    def make(task):
        lock = store / f".checkpoint-{scope}-{task}.write-lock"
        lock.mkdir()
        return lock

    return make


def test_probe_warns_about_the_lock_a_real_save_holds(project, monkeypatch, capsys):
    from engmem import staging, worktree

    store = project.parent / "memory"
    store.mkdir()
    ok = _probe(project, store, monkeypatch, capsys)
    assert ok[0] == 0 and len(ok[1].splitlines()) == 1

    with staging.document_lock(store / f"checkpoint-{worktree.worktree_scope(project.resolve())}-timer"):
        [lock] = store.glob(".checkpoint-*")
        code, out = _probe(project, store, monkeypatch, capsys)

        assert code == 0 and lock.is_dir()
    ready, warning, name = out.splitlines()
    assert [ready] == ok[1].splitlines()
    assert warning.startswith("warning: checkpoint locks: 1 ") and str(store) in warning
    assert "may be running" in warning and "only if no engmem process is running" in warning
    assert name.strip() == lock.name
    assert not any(word in out for word in ("abandoned", "stale", "orphan"))
    assert _probe(project, store, monkeypatch, capsys) == ok


def test_probe_is_silent_about_locks_outside_this_worktree(project, held, monkeypatch, capsys):
    own = held("timer")
    scope = own.name.split("-")[1]
    foreign = [
        own.name.replace(scope, "0" * 24).replace("timer", "foreign"),
        own.name.replace(scope, scope + "0").replace("timer", "foreign"),
        f".checkpoint-{scope}-.write-lock", f".checkpoint-{scope}-Foreign.write-lock",
        f".checkpoint-{scope}-foreign.write-lock.bak", f"x.checkpoint-{scope}-foreign.write-lock",
        f".checkpoint-{scope}-{'f' * 65}.write-lock", ".checkpoint-foreign.write-lock",
        ".checkpoint-doctor-foreign.write-lock", f".checkpoint-{scope}-foreign.create-lock",
    ]
    for name in foreign:
        (own.parent / name).mkdir()

    code, out = _probe(project, own.parent, monkeypatch, capsys)

    ready, warning, name = out.splitlines()
    assert code == 0 and ready.startswith("ok: ") and "locks: 1 " in warning
    assert name == f"  {own.name}"
    assert not any(other in out for other in foreign)
    own.rmdir()
    assert len(_probe(project, own.parent, monkeypatch, capsys)[1].splitlines()) == 1


@pytest.mark.skipif(os.name != "posix", reason="POSIX names")
def test_probe_never_echoes_a_crafted_name(project, held, monkeypatch, capsys):
    own = held("timer")
    for tail in ("a\nok: forged", "a\x1b[31m", "a\n"):
        own.with_name(own.name.replace("timer", tail)).mkdir()
    code, out = _probe(project, own.parent, monkeypatch, capsys)
    assert code == 0 and "locks: 1 " in out and "forged" not in out and "\x1b" not in out
    assert len(out.splitlines()) == 3


@pytest.mark.skipif(os.name != "posix", reason="POSIX names")
def test_probe_escapes_the_store_path_in_the_warning(project, monkeypatch, capsys, held):
    lock = held("timer")
    store = project.parent / "me\nmory"
    lock.parent.rename(store)
    code, out = _probe(project, store, monkeypatch, capsys)
    assert code == 0 and "locks: 1 " in out and len(out.splitlines()) == 3


def test_probe_looks_for_locks_in_the_store_it_checked(project, held, monkeypatch, capsys):
    from engmem import checkpoints

    checked = held("timer").parent
    other = project.parent / "other"
    other.mkdir()
    (other / next(checked.iterdir()).name.replace("timer", "elsewhere")).mkdir()
    answers = iter([checked])
    monkeypatch.setattr(checkpoints, "resolve_store", lambda explicit: next(answers, other))

    code, out = _probe(project, checked, monkeypatch, capsys)

    ready, warning, name = out.splitlines()
    assert code == 0 and str(checked) in ready and f"in {checked} " in warning
    assert name.endswith("-timer.write-lock")


def test_probe_bounds_the_lock_list(project, held, monkeypatch, capsys):
    locks = [held(f"task-{number:02}").name for number in range(12)]
    code, out = _probe(project, project.parent / "memory", monkeypatch, capsys)
    lines = [line.strip() for line in out.splitlines()[1:]]
    assert code == 0 and "locks: 12 " in lines[0]
    assert lines[1:-1] == locks[:10] and lines[-1] == "2 more not shown"
    for name in locks[10:]:
        (project.parent / "memory" / name).rmdir()
    _, out = _probe(project, project.parent / "memory", monkeypatch, capsys)
    assert [line.strip() for line in out.splitlines()[2:]] == locks[:10]


def test_probe_removes_and_enters_nothing_it_reports(project, held, monkeypatch, capsys):
    held("empty")
    (held("filled") / "note").write_bytes(b"mine")
    blocking = held("file")
    blocking.rmdir()
    blocking.write_bytes(b"not a directory")
    store = blocking.parent
    before = {p: p.read_bytes() if p.is_file() else None for p in store.rglob("*")}
    code, out = _probe(project, store, monkeypatch, capsys)
    names = sorted(path.name for path in store.iterdir())
    assert code == 0 and "locks: 3 " in out
    assert out.splitlines()[2:] == [f"  {name}" for name in names]
    assert {p: p.read_bytes() if p.is_file() else None for p in store.rglob("*")} == before


def test_probe_still_succeeds_when_the_store_root_cannot_be_listed(project, held, monkeypatch, capsys):
    from engmem import confined

    store = held("timer").parent.resolve()
    list_names = confined.list_names

    def deny_root(path, depth):
        if path == store:
            raise PermissionError(13, "Permission denied", str(path))
        return list_names(path, depth)

    monkeypatch.setattr(confined, "list_names", deny_root)
    code, out = _probe(project, store, monkeypatch, capsys)
    assert code == 0 and out.startswith("ok: checkpoint write")
    assert "warning: checkpoint locks: not checked" in out and "timer" not in out


def test_a_failed_probe_reports_its_error_alone(project, held, monkeypatch, capsys):
    store = held("timer").parent
    (store / "checkpoints").write_bytes(b"in the way")
    code, out = _probe(project, store, monkeypatch, capsys)
    assert code == 1 and out.startswith("error: checkpoint") and "locks:" not in out


def test_ids_only_keeps_selection_private_and_default_listing_intact(project):
    assert cli(project, "checkpoints", "--ids-only") == "no checkpoints in this worktree\n"
    saved = cli(project, "checkpoint", "first", note=NOTE)
    cli(project, "checkpoint", "second", note=NOTE.replace("Repair", "Review"))
    cli(project, "checkpoint", "second", note=NOTE.replace("Repair", "Replace"))
    assert cli(project, "checkpoints", "--ids-only") == "second\nfirst\n"
    assert "Replace the lantern timer" in cli(project, "checkpoints")
    revision = saved.split("revision: ")[1].splitlines()[0]
    cli(project, "checkpoint", "first", "--complete", revision)
    assert cli(project, "checkpoints", "--ids-only") == "second\n[completed] first\n"
    assert "Replace the lantern timer" in cli(project, "resume", "second")


def test_ids_only_still_rejects_a_broken_record_without_exposing_other_titles(project):
    cli(project, "checkpoint", "ok", note=NOTE)
    cli(project, "checkpoint", "broken", note=NOTE)
    next((project.parent / "memory/checkpoints").glob("*-broken.md")).write_bytes(b"corrupt")
    out = cli(project, "checkpoints", "--ids-only", error=True)
    assert "ok" in out.splitlines() and "broken" in out
    assert "lantern" not in out and "manual reset" not in out


def test_macos_lists_with_selected_git_and_keeps_real_warnings(tmp_path, monkeypatch):
    from engmem import worktree

    executable = tmp_path / "Developer Tools" / "git"
    executable.parent.mkdir()
    executable.touch(mode=0o700)
    lookups, commands = [], []

    def resolve(command, **kwargs):
        lookups.append(command)
        assert kwargs["cwd"] == "/" and kwargs["timeout"] == worktree.GIT_LOOKUP_SECONDS
        return subprocess.CompletedProcess(command, 0, stdout=os.fsencode(executable) + b"\n")

    def capture(command, directory):
        commands.append(command[0])
        return 0, b"", command[-1] == "--exclude-standard"

    monkeypatch.setattr(worktree.sys, "platform", "darwin")
    monkeypatch.setattr(worktree, "on_path", lambda name: "/usr/bin/git")
    monkeypatch.setattr(subprocess, "run", resolve)
    monkeypatch.setattr(worktree, "_pipe_output", capture)
    monkeypatch.setattr(worktree, "_file_output", capture)
    with pytest.raises(ValueError, match="ls-files reported a warning"):
        worktree._scan(tmp_path, "main", "abc")
    assert lookups == [["/usr/bin/xcrun", "--find", "git"]]
    assert commands == [str(executable)] * 3


@pytest.mark.parametrize("outcome", ["timeout", "missing", "error", "relative", "empty", "wrong", "nul"])
def test_macos_git_resolution_falls_back_to_launcher(tmp_path, monkeypatch, outcome):
    from engmem import worktree

    def resolve(command, **kwargs):
        if outcome == "timeout":
            raise subprocess.TimeoutExpired(command, 1)
        if outcome == "missing":
            raise FileNotFoundError
        output = {"relative": b"tools/git", "empty": b"", "nul": b"/bad\0/git",
                  "wrong": os.fsencode(sys.executable)}.get(outcome, b"/missing/git")
        return subprocess.CompletedProcess(command, int(outcome == "error"), stdout=output)

    monkeypatch.setattr(worktree.sys, "platform", "darwin")
    monkeypatch.setattr(worktree, "on_path", lambda name: "/usr/bin/git")
    monkeypatch.setattr(subprocess, "run", resolve)
    assert worktree._listing_git() == "/usr/bin/git"


@pytest.mark.parametrize(("platform", "git_path"), [
    ("darwin", "/opt/homebrew/bin/git"), ("linux", "/usr/bin/git"), ("darwin", None),
])
def test_listing_respects_git_on_path(monkeypatch, platform, git_path):
    from engmem import worktree

    monkeypatch.setattr(worktree.sys, "platform", platform)
    monkeypatch.setattr(worktree, "on_path", lambda name: git_path)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("unexpected xcrun"))
    assert worktree._listing_git() == git_path


def test_latest_is_a_task_id_and_bare_resume_selects_the_newest(project):
    cli(project, "checkpoint", "latest", note=NOTE)
    cli(project, "checkpoint", "other", note=NOTE.replace("Repair", "Review"))
    assert "Repair the lantern timer" in cli(project, "resume", "latest")
    assert "Review the lantern timer" in cli(project, "resume")


def _closed(project, task="timer"):
    saved = revision(cli(project, "checkpoint", task, note=NOTE))
    cli(project, "checkpoint", task, "--complete", saved)
    return saved


def _files(project):
    folder = project.parent / "memory/checkpoints"
    return {path.name: path.read_bytes() for path in folder.iterdir()}


def test_a_late_manual_save_does_not_reopen_a_completed_task(project):
    _closed(project)
    before = _files(project)

    out = cli(project, "checkpoint", "timer", note=NOTE, error=True)

    assert "timer is completed" in out and "--reopen" in out and "engmem resume timer" in out
    assert _files(project) == before
    assert cli(project, "checkpoints", "--ids-only") == "[completed] timer\n"


def test_reopening_names_the_current_revision_and_saves_the_next_one(project):
    closed = _closed(project)
    shown = cli(project, "resume", "timer").split()
    assert shown == ["[completed]", "timer", closed]
    assert cli(project, "checkpoints").split() == shown

    reopened = revision(cli(project, "checkpoint", "timer", "--reopen", shown[2],
                            note=NOTE.replace("Repair", "Extend")))

    assert reopened > closed
    resumed = cli(project, "resume", "timer")
    assert revision(resumed) == reopened and "Extend" in resumed
    names = [path.name for path in (project.parent / "memory/checkpoints").glob("*.md")]
    assert len(names) == 2 and any(closed in name for name in names)
    cli(project, "checkpoint", "timer", "--complete", reopened)
    assert "revision" in cli(project, "checkpoint", "timer", "--reopen", closed, note=NOTE, error=True)
    assert cli(project, "checkpoints", "--ids-only") == "[completed] timer\n"


@pytest.mark.parametrize("args, reason", [
    pytest.param(["timer", "--reopen", ""], "revision", id="empty"),
    pytest.param(["timer", "--reopen", "20260101T000000000000Z-aabbccddeeff"], "revision", id="other"),
    pytest.param(["--reopen", "CURRENT"], "task id", id="no-task"),
    pytest.param(["absent", "--reopen", "CURRENT"], "no checkpoint", id="unknown-task"),
    pytest.param(["timer", "--reopen", "CURRENT", "--complete", "CURRENT"], "not allowed", id="both"),
])
def test_a_wrong_reopening_changes_nothing(project, args, reason):
    current = _closed(project)
    before = _files(project)

    out = cli(project, "checkpoint", *[a.replace("CURRENT", current) for a in args],
              note=NOTE, error=True)

    assert reason in out
    assert _files(project) == before


def test_of_several_agents_reopening_one_revision_exactly_one_succeeds(project):
    from concurrent.futures import ThreadPoolExecutor

    current = _closed(project)

    def reopen(_):
        return _run_cli(project, "checkpoint", "timer", "--reopen", current, note=NOTE)

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(reopen, range(4)))

    assert sorted(result.returncode for result in results) == [0, 2, 2, 2], results
    saved = [result.stdout.decode() for result in results if result.returncode == 0]
    for result in results:
        output = (result.stdout + result.stderr).decode()
        assert "Traceback" not in output
        assert result.returncode == 0 or "checkpoint revision changed" in output
    assert revision(cli(project, "resume", "timer")) == revision(saved[0])
    assert len(list((project.parent / "memory/checkpoints").glob("*.md"))) == 2


def test_an_open_task_is_not_reopened(project):
    current = revision(cli(project, "checkpoint", "timer", note=NOTE))
    before = _files(project)

    assert "timer is open" in cli(project, "checkpoint", "timer", "--reopen", current, note=NOTE, error=True)

    assert _files(project) == before


def test_automatic_capture_still_cannot_reopen(project):
    key = cli(project, "capture", "set", "auto-checkpoint").split("store-key: ")[1].splitlines()[0]
    current = _closed(project)
    before = _files(project)

    out = cli(project, "capture", "event", "commit", "timer", "--note-stdin", "--revision", current,
              "--expected-store", key, note=NOTE, error=True)

    assert "automatic capture cannot reopen a completed task" in out
    assert _files(project) == before


@pytest.fixture
def at(project, monkeypatch, capsys):
    """Runs one command in this process with the wall clock set to `now`."""
    from datetime import datetime, timezone

    from engmem import checkpoints
    from engmem.cli import main
    from support.docs import piped_stdin

    monkeypatch.chdir(project)

    def run(now, *args, note=NOTE, code=0):
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 1, 1, *now, tzinfo=timezone.utc)

        monkeypatch.setattr(checkpoints, "datetime", Clock)
        monkeypatch.setattr(sys, "stdin", piped_stdin(note))
        capsys.readouterr()
        assert main([*args, "--store", str(project.parent / "memory")]) == code
        return capsys.readouterr().out

    return run


def test_a_save_after_the_clock_went_back_is_still_the_latest(at):
    first = revision(at((12, 5), "checkpoint", "timer"))
    out = at((12, 4), "checkpoint", "timer", note=NOTE.replace("Repair", "Retest"))

    assert revision(out) > first
    assert "note: the system clock is behind" in out
    assert "Retest" in at((12, 4), "resume", "timer")
    assert "note:" not in at((12, 6), "checkpoint", "timer")


def test_the_clock_going_back_cannot_undo_a_reopening_or_a_completion(at):
    first = revision(at((12, 5), "checkpoint", "timer"))
    at((12, 5), "checkpoint", "timer", "--complete", first)
    second = revision(at((11, 0), "checkpoint", "timer", "--reopen", first))
    assert revision(at((11, 0), "resume", "timer")) == second
    at((10, 0), "checkpoint", "timer", "--complete", second)
    assert at((10, 0), "resume", "timer").split() == ["[completed]", "timer", second]


def test_a_bare_resume_after_the_clock_went_back_opens_the_task_saved_last(at):
    at((12, 5), "checkpoint", "timer")
    at((12, 4), "checkpoint", "other", note=NOTE.replace("Repair", "Review"))

    assert "Review the lantern timer" in at((12, 4), "resume")


def test_two_saves_in_one_tick_keep_their_order(at):
    outputs = [at((12, 5), "checkpoint", "timer") for _ in range(6)]
    seen = [revision(out) for out in outputs]

    assert not any("note:" in out for out in outputs)
    assert seen == sorted(seen) and len({value.split("-")[0] for value in seen}) == 6


@pytest.mark.parametrize("stamp", ["99991231T235959999999Z", "20261399T000000000000Z"])
def test_a_stamp_nothing_can_follow_is_refused_and_named(at, project, stamp):
    current = revision(at((12, 5), "checkpoint", "timer"))
    folder = project.parent / "memory/checkpoints"
    (path,) = folder.glob("*.md")
    path.rename(folder / path.name.replace(current.split("-")[0], stamp))

    out = at((12, 6), "checkpoint", "other", code=2)

    assert "error:" in out and stamp in out
    assert len(list(folder.iterdir())) == 1


def test_a_lock_left_by_a_killed_save_is_named_with_what_to_do(at, project, monkeypatch):
    from engmem import staging

    monkeypatch.setattr(staging, "_LOCK_WAIT_SECONDS", 0.05)
    at((12, 5), "checkpoint", "timer")
    store = project.parent / "memory"
    before = _files(project)
    (path,) = (store / "checkpoints").glob("*.md")
    lock = store / f".checkpoint-{path.name.split('-')[0]}-timer.write-lock"
    lock.mkdir()

    for args in (["checkpoint", "timer"], ["checkpoint", "timer", "--complete", "any"]):
        out = at((12, 6), *args, code=2)
        assert str(lock) in out and "if no engmem process is running" in out
    assert _files(project) == before and lock.is_dir()
    at((12, 6), "checkpoint", "other")
    lock.rmdir()
    at((12, 6), "checkpoint", "timer")


def test_handoff_carries_a_verifiable_store_key_without_changing_the_title(project):
    key = cli(project, "capture", "show").split("store-key: ")[1].splitlines()[0]
    marker = f"store-key: {key}"
    note = NOTE.replace("## Progress", f"{marker}\n\n## Progress")
    cli(project, "checkpoint", "timer", note=note)
    listing = cli(project, "checkpoints")
    assert "Repair the lantern timer" in listing and key not in listing
    resumed = cli(project, "resume", "timer")
    assert resumed.splitlines().count(marker) == 1
    assert marker in cli(project, "capture", "show")
    assert marker not in cli(project, "capture", "show", store=project.parent / "other")
