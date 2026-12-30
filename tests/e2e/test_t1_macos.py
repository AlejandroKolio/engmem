import os
import platform
import re
import sys
from pathlib import Path

import pytest

from agentsim import t1_macos

pytestmark = pytest.mark.e2e


def test_policy_is_default_deny_and_paths_are_parameters(tmp_path):
    root = tmp_path / 'sandbox "quoted"'
    root.mkdir()
    cmd = t1_macos.command(root, root / "probe.py")
    assert cmd[0] == "/usr/bin/sandbox-exec"
    policy = cmd[cmd.index("-p") + 1]
    assert "(deny default)" in policy and "(allow network" not in policy
    assert re.findall(r"\(allow ([\w*-]+)", policy) == [
        "file-map-executable", "process-exec", "sysctl-read", "file-read*", "file-write*",
        *(["file-read-metadata"] * len(root.resolve().parents))
    ]
    assert '(subpath "/")' not in policy
    assert str(root) not in policy
    assert f"ROOT={root.resolve()}" in cmd
    assert not any(key in policy for key in ["(allow default)", 'subpath "/Users"', 'subpath "/private"'])


def test_no_fallback_to_unconfined_execution(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(NotImplementedError):
        t1_macos.run()


@pytest.mark.skipif(sys.platform != "darwin" or os.getenv("ENGMEM_T1_MACOS") != "1",
                    reason="opt-in: outer sandbox must permit macOS sandbox-exec")
def test_macos_rehearsal_checks_real_io_boundaries():
    report = t1_macos.run()
    assert report["mode"] == "synthetic" and report["provider_calls"] == 0
    assert report["records"] == {"before": 1, "pending": 2, "after": 1}
    assert report["blocked"] == [
        "other_home", "other_store", "answer_key", "cross_write", "outside_base", "symlink", "network"
    ]
    assert report["macos"] == platform.mac_ver()[0]
    assert report["read_current"] and report["old_superseded"]
