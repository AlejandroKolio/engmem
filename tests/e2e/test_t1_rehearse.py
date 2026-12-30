import json
import subprocess
from pathlib import Path

import pytest

from agentsim import t1_rehearse

pytestmark = pytest.mark.e2e


def test_rehearsal_never_executes_an_agent_and_leaves_no_fake_pilot(monkeypatch, capsys, tmp_path):
    invoked = []
    real = subprocess.run

    def checked(argv, **kwargs):
        name = Path(argv[0]).stem
        assert name in {"git", "engmem"}
        invoked.append(name)
        return real(argv, **kwargs)

    monkeypatch.setattr(subprocess, "run", checked)
    monkeypatch.chdir(tmp_path)
    t1_rehearse.main()
    summary = json.loads(capsys.readouterr().out)
    assert summary["mode"] == "synthetic"
    assert summary["chains"] == 8 and summary["sessions"] == 17 and summary["saves"] == 5
    assert summary["provider_calls"] == 0
    assert summary["unique_homes"] == 8
    assert summary["read_checks"] == 2
    assert "engmem" in invoked
    assert not list(tmp_path.iterdir())
