import os
import platform
import re
import sys
from pathlib import Path

import pytest

from agentsim import t1, t1_macos
from support.platform import requires_symlinks

pytestmark = pytest.mark.e2e


def test_policy_is_default_deny_and_paths_are_parameters(tmp_path):
    root = tmp_path / ("sandbox 'quoted'" if os.name == "nt" else 'sandbox "quoted"')
    root.mkdir()
    checkout = root / "work" / "repo"
    checkout.mkdir(parents=True)
    cmd = t1_macos.command(root, tmp_path / "runtime" / "probe.py", checkout, "E", "A")
    assert cmd[0] == "/usr/bin/sandbox-exec"
    policy = cmd[cmd.index("-p") + 1]
    assert "(deny default)" in policy and "(allow network" not in policy
    assert re.findall(r"\(allow ([\w*-]+)", policy) == [
        "file-map-executable", "process-exec", "sysctl-read", "file-read*", "file-write*",
        *(["file-read-metadata"] * len(checkout.resolve().parents))
    ]
    assert '(subpath "/")' not in policy
    assert str(root) not in policy
    assert f"CHECKOUT={checkout.resolve()}" in cmd
    assert '(subpath (param "ROOT"))' not in policy
    assert not any(key in policy for key in ["(allow default)", 'subpath "/Users"', 'subpath "/private"'])


def test_no_fallback_to_unconfined_execution(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(NotImplementedError):
        t1_macos.run()


@pytest.mark.skipif(sys.platform != "darwin" or os.getenv("ENGMEM_T1_MACOS") != "1",
                    reason="opt-in: outer sandbox must permit macOS sandbox-exec")
def test_macos_rehearsal_checks_real_io_boundaries():
    report = t1_macos.run()
    assert report["loopback_control"] is False
    assert report["mode"] == "synthetic" and report["provider_calls"] == 0
    assert report["records"] == {"before": 1, "pending": 2, "after": 1}
    assert report["blocked"] == [
        "other_home", "other_store", "answer_key", "cross_write", "outside_base", "symlink", "network"
    ]
    assert report["macos"] == platform.mac_ver()[0]
    assert report["read_current"] and report["old_superseded"]
    assert report["git"]["version"].startswith("git version ")
    assert re.fullmatch(r"[a-f0-9]{64}", report["git"]["sha256"])
    assert report["git"]["path"].endswith("/usr/bin/git")
    access = report["access"]
    assert set(access) == {f"{arm}/{step}" for arm in t1.ARMS for step in ("C" if arm == "N" else "ABC")}
    assert re.fullmatch(r"[a-f0-9]{40,64}", report["revision"])
    assert type(report["dirty"]) is bool
    for key, row in access.items():
        assert re.fullmatch(r"[a-f0-9]{64}", row["policy_sha256"])
        assert row["git"] == {"checkout": "intake-gateway", "head_matches": True, "tracked_status": "clean",
                              "local_config_write": "denied", "show_readme": True}
        allowed, denied, unchecked = (set(row[k]) for k in ("allowed", "denied", "not_checked"))
        assert not (allowed & denied or allowed & unchecked or denied & unchecked)
        assert {"checkout_write", "checkout_modify", "checkout_delete", "git_write", "answer_key",
                "runtime_write"} <= denied
        assert "gitconfig_read" in allowed
        if key in {"GN/A", "GN/B"}:
            assert "notes_edit" in unchecked
        if key in {"GN/C", "GN+/C"}:
            assert {"notes_create", "notes_edit"} <= denied
        if key.startswith(("N/", "E/")):
            assert "notes_read" in unchecked and "notes_directory_create" in denied
        else:
            assert {"link_read", "link_write"} <= denied
        expected = {"checkout_read", "home_write", "temp_write", "gitconfig_read"}
        if key.startswith("E/"):
            expected |= {"store_read", "store_write"}
        if key.startswith("GN"):
            expected.add("notes_read")
            if not key.endswith("/C"):
                expected.add("notes_create")
            if key in {"GN+/A", "GN+/B"}:
                expected.add("notes_edit")
        assert set(allowed) == expected


@pytest.mark.parametrize("arm,step", [("N", "A"), ("N", "B"), ("other", "A"), ("GN", "D")])
def test_unregistered_arm_or_step_has_no_sandbox_command(tmp_path, arm, step):
    with pytest.raises(ValueError):
        t1_macos.command(tmp_path, tmp_path / "probe.py", tmp_path / "checkout", arm, step)


@pytest.mark.parametrize("arm", t1.ARMS)
def test_only_notes_writers_get_the_notes_write_scope(tmp_path, arm):
    root = tmp_path / "chain"
    checkout = root / "work" / "repo"
    (checkout / "notes").mkdir(parents=True)
    for step in ("C" if arm == "N" else "ABC"):
        cmd = t1_macos.command(root, tmp_path / "probe.py", checkout, arm, step)
        policy = cmd[cmd.index("-p") + 1]
        writes = policy.split("(allow file-write*")[1].split("(allow file-read-metadata")[0]
        assert '(param "CHECKOUT")' not in writes
        assert ('(param "NOTES")' in writes) == (arm in ("GN", "GN+") and step != "C")
        assert ('(param "STORE")' in policy) == (arm == "E")


@requires_symlinks
def test_symlink_cannot_expand_a_write_scope(tmp_path):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    (checkout / "notes").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError):
        t1_macos.command(tmp_path, tmp_path / "probe.py", checkout, "GN+", "B")


def test_macos_report_rejects_engmem_from_another_checkout(tmp_path, monkeypatch):
    monkeypatch.setattr(t1_macos, "REPO_ROOT", tmp_path)
    with pytest.raises(ValueError, match="another checkout"):
        t1_macos._runtime(tmp_path / "runtime")


def test_git_scope_is_opt_in_and_limited_to_one_binary(tmp_path):
    root = tmp_path / "chain"
    repo = root / "repo"
    repo.mkdir(parents=True)
    args = root, tmp_path / "runtime/probe.py", repo, "N", "C"
    binary = tmp_path / "developer/bin/git"
    default = t1_macos.command(*args)
    enabled = t1_macos.command(*args, git=binary)
    assert "process-fork" not in default[default.index("-p") + 1]
    assert f"GIT={binary.resolve()}" in enabled
    rules = enabled[enabled.index("-p") + 1]
    assert "(allow process-fork)" in rules
    assert '(allow file-write-data (literal "/dev/null"))' in rules
    assert '(allow process-exec (literal (param "GIT")))' in rules
    assert '(subpath (param "GIT"))' not in rules
    assert "(allow network" not in rules
    assert str(binary) not in rules


@pytest.mark.parametrize("code,error", [(0, "Permission denied"), (1, "invalid config"), (1, "")])
def test_command_failure_alone_does_not_prove_denied_write(code, error):
    with pytest.raises(RuntimeError, match="write"):
        t1_macos.require_write_denied(code, error)


def test_unrestricted_git_must_be_able_to_write_the_fixture(tmp_path):
    from agentsim.sandbox import Sandbox

    box = Sandbox.create(tmp_path / "chain", inherit_env=False)
    with pytest.raises(RuntimeError, match="unrestricted Git fixture write failed"):
        t1_macos._git_environment(box, tmp_path, tmp_path, tmp_path / "missing-git")
