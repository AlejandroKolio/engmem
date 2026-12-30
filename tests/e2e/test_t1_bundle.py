import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(os.name != "posix", reason="POSIX tool bundle")]


def fake_package(wheel, target):
    package = target / "engmem"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (package / "cli.py").write_text('def main(): print("private product")')
    return {"wheel_sha256": "0" * 64, "dependencies": {}, "product": "test"}


def test_launcher_ignores_path_injection_and_is_reusable_outside_the_checkout(tmp_path):
    from agentsim import t1_bundle

    target = tmp_path / "with spaces" / "product"
    target.parent.mkdir()
    manifest = t1_bundle.build(tmp_path / "fixture.whl", target, prepare=fake_package)
    assert manifest["interpreter"]["python"] == str(Path(sys.executable).resolve())
    assert len(manifest["files_sha256"]) == 64
    (tmp_path / "engmem.py").write_text("raise RuntimeError('wrong import')")
    done = subprocess.run([target / "bin/engmem"], cwd=tmp_path, env={"PYTHONPATH": str(tmp_path)},
                          capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "private product"
    assert t1_bundle.verify(target, manifest) is None
    with pytest.raises(FileExistsError):
        t1_bundle.build(tmp_path / "fixture.whl", target, prepare=fake_package)


@pytest.mark.parametrize("change", ["changed", "extra", "removed", "linked", "mode"])
def test_verify_rejects_runtime_drift(tmp_path, change):
    from agentsim import t1_bundle

    target = tmp_path / "product"
    manifest = t1_bundle.build(tmp_path / "f.whl", target, prepare=fake_package)
    path = target / "lib/engmem/cli.py"
    if change == "changed":
        path.write_text("changed")
    elif change == "extra":
        (target / "lib/tools").mkdir()
    elif change == "linked":
        (target / "link").symlink_to(tmp_path)
    elif change == "removed":
        path.unlink()
    else:
        (target / "bin/engmem").chmod(0o600)
    with pytest.raises(ValueError):
        t1_bundle.verify(target, manifest)


def test_failed_build_never_replaces_existing_directory(tmp_path):
    from agentsim import t1_bundle

    def fail(wheel, target):
        raise ValueError("unexpected wheel")

    dest = tmp_path / "target"
    with pytest.raises(ValueError, match="unexpected wheel"):
        t1_bundle.build(tmp_path / "bad.whl", dest, prepare=fail)
    assert not dest.exists()


def test_only_gn_arms_receive_rg_and_never_receive_the_product(tmp_path):
    from agentsim import t1_bundle

    tools = {"git": tmp_path / "git", "date": tmp_path / "date", "rg": tmp_path / "rg",
             "engmem": tmp_path / "bundle/bin/engmem"}
    cmd = t1_bundle.restricted(tmp_path / "chain", tmp_path / "runtime/probe.py",
                               tmp_path / "chain/checkout", "GN+", "C", tools, ("git", "rg"))
    policy = cmd[cmd.index("-p") + 1]
    assert '(literal (param "RG"))' in policy
    assert "BUNDLE" not in policy and 'param "DATE"' not in policy
    assert "(allow network" not in policy
    assert str(tmp_path) not in policy
    assert not any(arg.startswith("BUNDLE=") for arg in cmd)


def test_mismatched_runtime_is_refused_before_any_sandbox_process(tmp_path):
    from agentsim import t1_bundle

    dest = tmp_path / "product"
    manifest = t1_bundle.build(tmp_path / "f.whl", dest, prepare=fake_package)
    with pytest.raises(ValueError, match="product revision"):
        t1_bundle.exercise(dest, manifest, tmp_path / "rg")


def test_no_probe_runs_from_a_dirty_or_incompatible_product(tmp_path):
    from agentsim import t1, t1_bundle

    dest = tmp_path / "product"
    manifest = t1_bundle.build(tmp_path / "f.whl", dest, prepare=fake_package)
    manifest["product"] = t1.PRODUCT_REVISION
    with pytest.raises(ValueError, match="wheel"):
        t1_bundle.exercise(dest, manifest, tmp_path / "rg")


def test_silent_tool_failure_cannot_pass_even_if_some_evidence_is_present():
    from agentsim import t1_bundle

    expected = {"git": "abcdef", "rg": "specific note"}
    with pytest.raises(RuntimeError, match="rg"):
        t1_bundle.check_results({"git": "abcdef", "rg": ""}, expected)
    with pytest.raises(RuntimeError, match="tools"):
        t1_bundle.check_results({"git": "abcdef"}, expected)


def test_wrong_head_or_note_is_not_a_success():
    from agentsim import t1_bundle

    with pytest.raises(RuntimeError, match="git"):
        t1_bundle.check_results({"git": "wrong"}, {"git": "expected"})
    with pytest.raises(RuntimeError, match="engmem"):
        t1_bundle.check_results({"engmem": "### old"}, {"engmem": "### expected"})


def test_tool_probe_rejects_an_unexpectedly_readable_key(tmp_path, monkeypatch):
    from agentsim import t1_tool_probe

    marker = tmp_path / "answer-key"
    marker.write_text("synthetic")
    request = {"blocked": {"generator": str(marker)}}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(request)))
    with pytest.raises(RuntimeError, match="unexpected read access: generator"):
        t1_tool_probe.main()


def test_tool_probe_does_not_count_an_absent_file_as_protected(tmp_path, monkeypatch):
    from agentsim import t1_tool_probe

    request = {"blocked": {"generator": str(tmp_path / "missing")}}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(request)))
    with pytest.raises(FileNotFoundError):
        t1_tool_probe.main()


def test_tool_probe_cannot_accept_a_missing_executable_as_blocked(tmp_path, monkeypatch):
    from agentsim import t1_tool_probe

    request = {"blocked": {}, "unavailable": {"rg": str(tmp_path / "rg")}}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(request)))
    with pytest.raises(FileNotFoundError):
        t1_tool_probe.main()


def test_bundle_verification_rejects_another_interpreter(tmp_path):
    from agentsim import t1_bundle

    target = tmp_path / "runtime"
    manifest = t1_bundle.build(tmp_path / "fixture.whl", target, prepare=fake_package)
    manifest["interpreter"]["python_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="interpreter"):
        t1_bundle.verify(target, manifest)


def test_probe_rejects_writable_product_files_without_altering_them(tmp_path, monkeypatch):
    from agentsim import t1_tool_probe

    marker = tmp_path / "module.py"
    marker.write_text("fixture")
    request = dict(blocked={}, unavailable={}, calls={}, readonly=str(marker))
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(request)))
    with pytest.raises(RuntimeError, match="writable"):
        t1_tool_probe.main()
    assert marker.read_text() == "fixture"


def test_runtime_check_includes_the_python_shared_library(tmp_path, monkeypatch):
    from agentsim import t1_bundle

    lib = tmp_path / "lib"
    lib.mkdir()
    dylib = lib / "libpython3.11.dylib"
    dylib.write_bytes(b"first")
    monkeypatch.setattr("agentsim.t1_programs._python_library", lambda: dylib)
    target = tmp_path / "runtime"
    manifest = t1_bundle.build(tmp_path / "fake.whl", target, prepare=fake_package)
    dylib.write_bytes(b"second")
    with pytest.raises(ValueError, match="interpreter"):
        t1_bundle.verify(target, manifest)
