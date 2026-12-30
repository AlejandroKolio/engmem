import json
import signal
import sys
from decimal import Decimal

import pytest

from agentsim import t1, t1_launch
from test_t1_runner import answer

pytestmark = pytest.mark.e2e


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(t1_launch.t1_runtime, "required", lambda: False)
    binary = tmp_path / "dummy"
    binary.write_text("fixture only")
    binary.chmod(0o700)
    monkeypatch.setattr(t1_launch, "revision", lambda: "a" * 40)
    monkeypatch.setattr(t1_launch, "Operator", lambda *_: Dummy())
    monkeypatch.setattr(t1_launch, "_ledger", lambda: tmp_path / "ledger", raising=False)
    for stream in (sys.stdin, sys.stderr):
        monkeypatch.setattr(stream, "isatty", lambda: True)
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


def test_only_verified_completed_pilot_can_feed_main(capsys, isolated, tmp_path, monkeypatch):
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
    seen = fake_transport(monkeypatch)
    data = config(isolated)
    root = tmp_path / "pilot"
    path = put(tmp_path / "config", data)
    t1_launch.main(["pilot", "--registration", path, "--out", str(root), "--execute"])
    assert len(seen) == 22
    summary = json.loads(capsys.readouterr().out)
    assert summary["within_budget"]
    review = summary["review"]
    assert review["c_lookups"] == {"E": {"unconfirmed": 2}, "GN": {"absent": 2}, "GN+": {"absent": 2}}
    assert review["billing"]["calls"] == 22
    assert review["billing"]["suspect_resumes"] == 5
    assert review["correct_controls"] == 0
    assert "ANSWER" not in json.dumps(review)
    t1_launch.main(["review", str(root)])
    assert json.loads(capsys.readouterr().out) == review
    assert len(seen) == 22
    assert t1_launch.pilot_evidence(root, data)["stage"] == "pilot"
    with pytest.raises(ValueError):
        t1_launch.pilot_evidence(root, dict(data, harness="other"))
    with pytest.raises(ValueError):
        t1_launch.pilot_evidence(root, dict(data, limits=dict(data["limits"], budget_usd=200)))
    accounting = root / "accounting.json"
    initial = json.loads(accounting.read_bytes())
    for wrong in ("49", "0", "NaN", None, True):
        put(accounting, dict(initial, remaining=wrong))
        with pytest.raises(ValueError, match="balance"):
            t1_launch.pilot_evidence(root, data)
    put(accounting, initial)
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


def pilot_args(directory, data, name="run"):
    return ["pilot", "--registration", put(directory / (name + ".json"), data),
            "--out", str(directory / name), "--execute"]


@pytest.mark.parametrize("stream", ["stdin", "stderr"])
def test_operator_requires_a_terminal_before_first_call(isolated, tmp_path, monkeypatch, stream):
    seen = fake_transport(monkeypatch)
    monkeypatch.setattr(getattr(sys, stream), "isatty", lambda: False)
    with pytest.raises(SystemExit):
        t1_launch.main(pilot_args(tmp_path, config(isolated)))
    assert not seen and not (tmp_path / "run").exists()


def test_single_attempt_even_after_interruption_or_registration_copy(isolated, tmp_path, monkeypatch):
    seen = fake_transport(monkeypatch)
    data = config(isolated)
    t1_launch.main(pilot_args(tmp_path, data))
    assert len(seen) == 22
    data["limits"]["budget_usd"] = 50.0
    with pytest.raises(SystemExit):
        t1_launch.main(pilot_args(tmp_path, data, "another"))
    assert len(seen) == 22
    assert not (tmp_path / "another" / "accounting.json").exists()

    def cancel(*args):
        raise RuntimeError("cancelled")

    monkeypatch.setattr(Dummy, "label", cancel)
    for name in ("main1", "main2"):
        args = pilot_args(tmp_path, data, name)
        with pytest.raises(SystemExit):
            t1_launch.main(["confirmatory", *args[1:], "--pilot", str(tmp_path / "run")])
        if name == "main1":
            spent = len(seen)
            assert spent > 22
            account = json.loads((tmp_path / name / "accounting.json").read_bytes())
            assert account["stop"] and float(account["remaining"]) < 48.78
        else:
            assert not (tmp_path / name / "accounting.json").exists()
        assert len(seen) == spent


@pytest.mark.parametrize("after", [1, 22])
def test_registration_checked_between_chains_and_before_ready(isolated, tmp_path, monkeypatch, after):
    seen = fake_transport(monkeypatch)
    original = t1_launch.t1_process.make_transport(isolated)

    def changes(box, checkout, req):
        result = original(box, checkout, req)
        if len(seen) == after:
            isolated.write_text("changed")
        return result

    monkeypatch.setattr(t1_launch.t1_process, "make_transport", lambda _: changes)
    with pytest.raises(SystemExit):
        t1_launch.main(pilot_args(tmp_path, config(isolated)))
    root = tmp_path / "run"
    assert (root / "interrupted.json").exists() and not (root / "ready.json").exists()
    assert len(seen) < 22 if after == 1 else len(seen) == 22
    assert json.loads((root / "accounting.json").read_bytes())["stop"]


@pytest.mark.skipif(sys.platform not in ("linux", "darwin"), reason="POSIX transport")
@pytest.mark.parametrize("name", ["SIGTERM", "SIGHUP", "SIGINT"])
def test_shutdown_records_interruption_and_restores_handlers(isolated, tmp_path, monkeypatch, name):
    number = getattr(signal, name)
    previous = signal.getsignal(number)
    calls = []

    def interrupted(*args):
        calls.append(1)
        handler = signal.getsignal(number)
        assert callable(handler) and handler is not previous
        signal.raise_signal(number)
        pytest.fail("the controller did not stop")

    monkeypatch.setattr(t1_launch.t1_process, "make_transport", lambda _: interrupted)
    with pytest.raises(SystemExit):
        t1_launch.main(pilot_args(tmp_path, config(isolated)))
    assert signal.getsignal(number) is previous
    out = tmp_path / "run"
    assert calls == [1] and not (out / "ready.json").exists()
    interruption = json.loads((out / "interrupted.json").read_bytes())
    assert interruption["completed"] == 0 and interruption["reason"] == name
    account = json.loads((out / "accounting.json").read_bytes())
    assert account["stop"] == "no confirmed bill for previous call"
    assert account["unpriced_calls"] == 1
    assert Decimal(account["remaining"]) == Decimal("48.90")


def test_review_failure_cannot_suppress_pilot_costs_or_print_private_data(isolated, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
    seen = fake_transport(monkeypatch)

    def fail(*args):
        raise ValueError("private content")

    monkeypatch.setattr(t1_launch.t1_pilot_review, "inspect", fail)
    t1_launch.main(pilot_args(tmp_path, config(isolated)))
    summary = json.loads(capsys.readouterr().out)
    assert len(seen) == 22 and summary["within_budget"] and summary["pilot_usd"] > 0
    assert summary["review_error"] and "review" not in summary
    assert "private content" not in str(summary)
