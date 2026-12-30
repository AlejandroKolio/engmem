import json

import pytest

from agentsim import t1, t1_launch
from test_t1_runner import answer

pytestmark = pytest.mark.e2e


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    binary = tmp_path / "dummy"
    binary.write_text("fixture only")
    binary.chmod(0o700)
    monkeypatch.setattr(t1_launch, "revision", lambda: "a" * 40)
    monkeypatch.setattr(t1_launch, "Operator", lambda *_: Dummy())
    return binary


class Dummy:
    def label(self, text):
        return "message", None

    def correct_label(self, text, reason):
        pytest.fail(reason)


def put(path, data):
    path.write_text(json.dumps(data))
    return str(path)


def config(binary):
    settings = t1_launch.template(binary)
    settings["limits"].update(cutoff="2026-12-30", budget_usd=50, judging_usd=1, per_call_usd=.1)
    return settings


def fake_transport(monkeypatch):
    seen = []

    def fixture(box, checkout, req):
        seen.append(req)
        lookup = dict(type="tool_use", id="lookup", name="Bash", input={"command": "engmem read note-one"})
        return answer(req.resume or str(len(seen)), "ANSWER: unknown", .02 if req.resume else .01, tools=[lookup])

    monkeypatch.setattr(t1_launch.t1_process, "make_transport", lambda _: fixture)
    return seen


def test_check_prints_no_implied_spending_permission(isolated, capsys, monkeypatch):
    seen = fake_transport(monkeypatch)
    t1_launch.main(["check", "--isolator", str(isolated)])
    data = json.loads(capsys.readouterr().out)
    assert data["harness"] == "a" * 40 and data["limits"]["budget_usd"] is None
    assert data["limits"]["product"] == t1.PRODUCT_REVISION
    assert data["limits"]["cutoff"] is None and not seen


@pytest.mark.parametrize("bad", ["execute", "digest", "budget", "revision", "path", "plan", "pilot", "unknown"])
def test_invalid_or_incomplete_registration_never_spends(isolated, tmp_path, monkeypatch, bad):
    seen = fake_transport(monkeypatch)
    data = config(isolated)
    if bad == "digest":
        isolated.write_text("changed")
    if bad == "budget":
        data["limits"]["budget_usd"] = None
    if bad == "revision":
        data["harness"] = "b" * 40
    if bad == "path":
        data["isolator"] = "relative"
    if bad == "plan":
        data["limits"]["plan_sha256"] = "other"
    if bad == "unknown":
        data["extra"] = "ignored?"
    out = tmp_path / "out"
    argv = ["confirmatory" if bad == "pilot" else "pilot", "--registration", put(tmp_path / "config", data),
            "--out", str(out)]
    with pytest.raises(SystemExit) as exc:
        t1_launch.main(argv + ([] if bad == "execute" else ["--execute"]))
    assert exc.value.code == 2 and not seen and not out.exists()


def test_only_verified_completed_pilot_can_feed_main(isolated, tmp_path, monkeypatch, capsys):
    seen = fake_transport(monkeypatch)
    data = config(isolated)
    root = tmp_path / "pilot"
    path = put(tmp_path / "config", data)
    t1_launch.main(["pilot", "--registration", path, "--out", str(root), "--execute"])
    assert len(seen) == 22
    assert json.loads(capsys.readouterr().out)["within_budget"]
    assert t1_launch.pilot_evidence(root, data)["stage"] == "pilot"
    with pytest.raises(ValueError):
        t1_launch.pilot_evidence(root, dict(data, harness="other"))
    with pytest.raises(ValueError):
        t1_launch.pilot_evidence(root, dict(data, limits=dict(data["limits"], budget_usd=200)))
    (root / "0001" / "chain.json").write_text("{}")
    with pytest.raises(ValueError, match="receipt"):
        t1_launch.pilot_evidence(root, data)
    assert len(seen) == 22


def test_execute_must_be_spelled_in_full(isolated, tmp_path, monkeypatch):
    seen = fake_transport(monkeypatch)
    with pytest.raises(SystemExit):
        t1_launch.main(["pilot", "--registration", put(tmp_path / "cfg", config(isolated)),
                        "--out", str(tmp_path / "out"), "--exe"])
    assert not seen


@pytest.mark.parametrize("changed", ["diff", "status", "install"])
def test_revision_rejects_non_frozen_inputs(monkeypatch, tmp_path, changed):
    monkeypatch.setattr(t1_launch, "ENGMEM_BIN", tmp_path / "bin")
    t1_launch.ENGMEM_BIN.touch()
    package = tmp_path if changed == "install" else t1_launch.REPO_ROOT / "src/engmem"
    monkeypatch.setattr(t1_launch.engmem, "__file__", str(package / "__init__.py"))
    monkeypatch.setattr(t1_launch.subprocess, "check_output",
                        lambda cmd, **kw: "changed" if cmd[1] == changed else "")
    with pytest.raises(ValueError):
        t1_launch.revision()
