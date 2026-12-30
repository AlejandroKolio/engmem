import json
from dataclasses import asdict

import pytest

from agentsim import t1, t1_offline
from test_t1_records import logs

pytestmark = pytest.mark.e2e


def batch(stage):
    rows = []
    for entry in logs(stage):
        row = asdict(entry)
        row.pop("run")
        rows.append(dict(row, arm=entry.run.arm, instance=entry.run.case.id))
    return dict(stage=stage, plan_sha256=t1.summary()["plan_sha256"], chains=rows)


def test_pilot_from_json_no_agent(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("subprocess.Popen", lambda *a, **k: pytest.fail("no external calls"))
    path = tmp_path / "pilot.json"
    path.write_text(json.dumps(batch("pilot")))
    t1_offline.main(["pilot", str(path), "--budget", "20", "--judging", "1"])
    result = json.loads(capsys.readouterr().out)
    assert result["within_budget"] and result["pilot_usd"] == pytest.approx(.32)


@pytest.mark.parametrize("problem", ["stage", "digest", "order", "flag", "usage", "missing", "extra", "type"])
def test_corrupt_batch_is_refused(problem):
    data = batch("pilot")
    first = data["chains"][0]
    if problem == "stage":
        data["stage"] = "confirmatory"
    elif problem == "digest":
        data["plan_sha256"] = "wrong"
    elif problem == "order":
        data["chains"].reverse()
    elif problem == "flag":
        first["refused"] = "false"
    elif problem == "usage":
        first["sessions"][0]["calls"][0]["usage"] = False
    elif problem == "missing":
        del first["sessions"][0]["memory_read"]
    elif problem == "extra":
        first["correct"] = True
    else:
        first["current_records"] = True
    with pytest.raises(ValueError):
        t1_offline.decode(data, "pilot")


def test_no_report_from_pilot_data(tmp_path):
    path = tmp_path / "pilot.json"
    path.write_text(json.dumps(batch("pilot")))
    with pytest.raises(SystemExit) as exc:
        t1_offline.main(["prepare", str(path), str(tmp_path / "blind")])
    assert exc.value.code == 2 and not (tmp_path / "blind").exists()
