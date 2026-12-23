import json
import os
from pathlib import Path

import pytest

from engmem.cli import main
from support.platform import requires_symlinks


@pytest.fixture
def root(home):
    return home / ".agents" / "skills"


def install(agent="skills"):
    return main(["install", "--agent", agent])


def uninstall(agent="skills"):
    return main(["uninstall", "--agent", agent])


def copies(root):
    return {path.parent.name: path.read_bytes() for path in root.glob("*/SKILL.md")}


def owners(root):
    return json.loads((root / ".engmem-owners.json").read_bytes())["owners"]


def test_skills_alone_writes_five_skills_without_client_configuration(root, home, capsys):
    for option in ("--hooks", "--local"):
        assert main(["install", "--agent", "skills", option]) == 2
    assert not root.exists()
    assert install() == install() == 0
    assert owners(root) == ["skills"]
    assert set(copies(root)) == {
        "engmem", "engmem-save", "engmem-save-quick", "engmem-checkpoint", "engmem-resume"
    }
    assert not (home / ".codex").exists()
    assert uninstall("codex") == 0
    assert len(copies(root)) == 5
    assert uninstall("claude") == 0
    assert "files for skills are present" in capsys.readouterr().out
    assert main(["mode", "set", "research"]) == 0
    out = capsys.readouterr().out
    assert "install --agent skills" in out and "codex" not in out
    assert uninstall() == uninstall() == 0
    assert not copies(root)


@pytest.mark.parametrize("first,second", [("skills", "codex"), ("codex", "skills")])
@pytest.mark.parametrize("remove_first", ["codex", "skills"])
def test_shared_skills_stay_until_the_last_owner_leaves(root, home, capsys, first, second, remove_first):
    assert install(first) == 0
    original = copies(root)
    assert install(second) == 0
    assert copies(root) == original
    assert sorted(owners(root)) == [f"codex:{(home / '.codex').resolve()}", "skills"]
    assert main(["mode", "set", "research"]) == 0
    assert capsys.readouterr().out.count("copies were installed for the other mode") == 1
    remaining = first if remove_first == second else second
    assert uninstall(remove_first) == uninstall(remove_first) == 0
    assert copies(root) == original
    assert uninstall(remaining) == 0
    assert not copies(root) and not (root / ".engmem-owners.json").exists()


def test_legacy_codex_and_two_profiles_share_one_copy(root, tmp_path, monkeypatch):
    assert install("codex") == 0
    original = copies(root)
    (root / ".engmem-owners.json").unlink()
    assert install() == 0
    with monkeypatch.context() as profile:
        profile.setenv("CODEX_HOME", str(tmp_path / "other"))
        assert install("codex") == install("codex") == 0
        assert len(owners(root)) == 3
        assert uninstall("codex") == 0
    assert uninstall() == 0
    assert copies(root) == original
    assert uninstall("codex") == 0
    assert not copies(root)


def test_codex_config_refusal_does_not_claim_existing_skills(root, home):
    assert install() == 0
    (home / ".codex").mkdir()
    (home / ".codex/config.toml").write_text("[broken", encoding="utf-8")
    assert install("codex") == 2
    assert owners(root) == ["skills"]
    assert uninstall() == 0
    assert not copies(root)


def test_last_uninstall_preserves_edits_and_mismatched_stamps(root):
    assert install() == 0
    changed = root / "engmem/SKILL.md"
    foreign = root / "engmem-save/SKILL.md"
    changed.write_bytes(changed.read_bytes() + b"mine")
    foreign.write_bytes((root / "engmem-resume/SKILL.md").read_bytes())
    pending = changed.with_name("SKILL.md.engmem-new")
    pending.write_bytes(foreign.read_bytes())
    before = [p.read_bytes() for p in (changed, foreign, pending)]
    assert install() == 2
    assert uninstall() == 0
    assert [p.read_bytes() for p in (changed, foreign, pending)] == before
    assert not foreign.with_name("SKILL.md.engmem-new").exists()


@pytest.mark.parametrize("pending", [False, True])
def test_removal_failure_keeps_receipt_for_retry(root, monkeypatch, pending):
    assert install() == 0
    target = root / "engmem/SKILL.md"
    if pending:
        target = target.rename(target.with_name("SKILL.md.engmem-new"))
    unlink = Path.unlink

    def refuse(path, **kwargs):
        if path == target:
            raise PermissionError("locked")
        return unlink(path, **kwargs)

    with monkeypatch.context() as locked:
        locked.setattr(Path, "unlink", refuse)
        assert uninstall() == 2
        assert owners(root) == ["skills"]
    assert uninstall() == 0
    assert not target.exists()


@pytest.mark.parametrize("invalid", [
    b"{", b'{"owners":["other"]}', b'{"owners":["skills","skills"]}',
    b'{"owners":["other"],"owners":["skills"]}',
])
def test_invalid_receipt_stops_install_and_uninstall(root, invalid):
    assert install("codex") == 0
    receipt = root / ".engmem-owners.json"
    receipt.write_bytes(invalid)
    before = copies(root)
    assert install() == uninstall("codex") == 2
    assert receipt.read_bytes() == invalid
    assert copies(root) == before


def test_wrong_codex_profile_cannot_remove_another_profiles_skills(root, tmp_path, monkeypatch):
    assert install("codex") == 0
    before = copies(root)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "other"))
    assert uninstall("codex") == 0
    assert copies(root) == before


@requires_symlinks
@pytest.mark.parametrize("relative", [
    ".engmem-owners.json", "engmem", "engmem/SKILL.md", "engmem/SKILL.md.engmem-new"
])
def test_shared_paths_do_not_follow_links(root, tmp_path, relative):
    assert install() == 0
    link = root / relative
    if relative.endswith(".engmem-new"):
        link.write_bytes((root / "engmem/SKILL.md").read_bytes())
    target = link.rename(tmp_path / "other")
    link.symlink_to(target, target_is_directory=target.is_dir())
    assert install() == uninstall() == 2
    assert link.is_symlink() and target.exists()


def test_unrelated_profile_cannot_adopt_legacy_files(root, tmp_path, monkeypatch, capsys):
    assert install("codex") == 0
    original = copies(root)
    (root / ".engmem-owners.json").unlink()
    second = tmp_path / "other"
    with monkeypatch.context() as profile:
        profile.setenv("CODEX_HOME", str(second))
        for action in (uninstall, install):
            assert action("codex") == 2
            assert "CODEX_HOME" in capsys.readouterr().out
            assert not second.exists()
            assert copies(root) == original
    assert install("codex") == 0
    with monkeypatch.context() as profile:
        profile.setenv("CODEX_HOME", str(second))
        assert install("codex") == uninstall("codex") == 0
    assert copies(root) == original
    assert uninstall("codex") == 0
    assert not copies(root)


@requires_symlinks
@pytest.mark.parametrize("filename", ["SKILL.md", "SKILL.md.engmem-new"])
def test_links_are_reported_before_codex_configuration(root, home, tmp_path, shell_path, filename):
    assert install() == 0
    link = root / "engmem" / filename
    target = tmp_path / "my-skill"
    if link.exists():
        link.rename(target)
    link.symlink_to(target)
    assert main(["doctor", "--agent", "skills"]) == 1
    assert install("codex") == 2
    assert not (home / ".codex").exists()


def test_mode_switch_names_the_original_profile(root, tmp_path, monkeypatch, capsys):
    assert install("codex") == 0
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "other"))
    capsys.readouterr()
    assert main(["mode", "set", "research"]) == 0
    out = capsys.readouterr().out
    assert "install --agent codex" in out and "CODEX_HOME" in out


def test_same_profile_under_another_spelling_has_one_owner(root, tmp_path, monkeypatch):
    first, second = tmp_path / "Profile", tmp_path / "profile"
    monkeypatch.setenv("CODEX_HOME", str(first))
    assert install("codex") == 0
    monkeypatch.setenv("CODEX_HOME", str(second))
    assert install("codex") == 0
    assert len(owners(root)) == (1 if first.samefile(second) else 2)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFOs on this platform")
def test_shared_commands_refuse_fifo(root, shell_path):
    assert install() == 0
    target = root / "engmem" / "SKILL.md"
    target.unlink()
    os.mkfifo(target)
    assert main(["doctor", "--agent", "skills"]) == 1
    assert main(["mode", "set", "research"]) == 0
    assert install("codex") == 2


def test_occupied_skill_directory_stops_before_new_codex_setup(root, home):
    assert install() == 0
    directory = root / "engmem-resume"
    (directory / "SKILL.md").unlink()
    directory.rmdir()
    directory.write_bytes(b"personal")
    assert install("codex") == 2
    assert directory.read_bytes() == b"personal"
    assert owners(root) == ["skills"]
    assert not (home / ".codex").exists()


def test_shared_lock_covers_initial_store_creation(root, tmp_path, monkeypatch):
    from engmem import shared_skills, staging

    monkeypatch.setattr(staging, "_LOCK_WAIT_SECONDS", 0)
    store = tmp_path / "memory"
    with shared_skills.installation_lock():
        for agent in ("skills", "codex"):
            assert main(["install", "--agent", agent, "--store", str(store)]) == 2
            assert not store.exists() and not root.exists()
