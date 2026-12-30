import hashlib
import json
from decimal import Decimal
from pathlib import Path

import pytest

from agentsim import t1, t1_bundle, t1_launch
from test_t1_launch import config, fake_transport, isolated, pilot_args
from test_t1_runner import answer

pytestmark = pytest.mark.e2e


def _fixture_package(wheel, target):
    package = target / "engmem"
    package.mkdir(parents=True)
    (package / "cli.py").write_text("frozen package")
    return dict(product=t1.PRODUCT_REVISION, wheel_sha256=hashlib.sha256(wheel.read_bytes()).hexdigest())


@pytest.fixture
def local_runtime(tmp_path, monkeypatch):
    from agentsim import t1_runtime

    root = tmp_path / "local"
    root.mkdir()
    target = root / "bundle"
    wheel = root / "engmem.whl"
    wheel.write_text("test-only")
    paths = dict(target=target, wheel=wheel, engmem=target / "bin/engmem")
    for name in ("rg", "git", "date"):
        path = root / name
        path.write_text(name)
        path.chmod(0o700)
        paths[name] = path

    build = t1_bundle.build
    monkeypatch.setattr(t1_bundle, "build", lambda w, t: build(w, t, prepare=_fixture_package))
    monkeypatch.setattr(t1_runtime, "required", lambda: True)
    monkeypatch.setattr(t1_runtime, "system_tools", lambda: (paths["git"], paths["date"]))
    monkeypatch.setattr(t1_runtime, "validate_report", lambda report, rev: None)
    return dict(paths={name: str(path) for name, path in paths.items()}, macos=t1_runtime.platform.mac_ver()[0],
                runtime=t1_bundle.build(wheel, target),
                executable_sha256={k: t1_bundle._digest(paths[k]) for k in ("git", "date", "engmem", "rg")})


def test_mac_launch_requires_a_bound_runtime_even_if_check_is_allowed(isolated, tmp_path, monkeypatch):
    from agentsim import t1_runtime

    monkeypatch.setattr(t1_runtime, "required", lambda: True)
    seen = fake_transport(monkeypatch)
    data = config(isolated)
    assert data["runtime"] is None
    with pytest.raises(SystemExit):
        t1_launch.main(pilot_args(tmp_path, data))
    assert not seen and not (tmp_path / "ledger").exists()


@pytest.mark.parametrize("bad", ["wheel", "rg", "engmem", "git", "date", "prefix", "macos", "missing", "extra",
                                  "other-prefix", "relative", "forged-tree", "wrong-python", "nonexec"])
def test_changed_runtime_fails_before_claim_or_reservation(isolated, local_runtime, tmp_path, monkeypatch, bad):
    seen = fake_transport(monkeypatch)
    paths = local_runtime["paths"]
    if bad == "prefix" or bad == "forged-tree":
        target = Path(paths["target"])
        (target / "lib/engmem/cli.py").write_text("changed")
        if bad == "forged-tree":
            local_runtime["runtime"]["files_sha256"] = t1_bundle._tree(target)
    elif bad == "wrong-python":
        local_runtime["runtime"]["interpreter"]["python_sha256"] = "0"*64
    elif bad == "macos":
        local_runtime["macos"] = "other"
    elif bad == "missing":
        del paths["rg"]
    elif bad == "extra":
        paths["other"] = "ignored?"
    elif bad == "other-prefix":
        paths["engmem"] = paths["git"]
    elif bad == "relative":
        paths["target"] = "relative"
    elif bad == "nonexec":
        Path(paths["rg"]).chmod(0o600)
    else:
        Path(paths[bad]).write_text("drift")
    with pytest.raises(SystemExit):
        t1_launch.main(pilot_args(tmp_path, dict(config(isolated), runtime=local_runtime)))
    assert not seen and not (tmp_path / "ledger").exists() and not (tmp_path / "run").exists()


def test_runtime_check_embeds_the_report_without_starting_an_isolator(
        isolated, local_runtime, tmp_path, monkeypatch, capsys):
    seen = fake_transport(monkeypatch)
    report = tmp_path / "report.json"
    report.write_text(json.dumps(local_runtime))
    t1_launch.main(["check", "--runtime-report", str(report), "--isolator", str(isolated)])
    data = json.loads(capsys.readouterr().out)
    assert data["runtime"] == local_runtime
    assert data["limits"]["budget_usd"] is None and not seen
    assert not (tmp_path / "ledger").exists()


@pytest.mark.parametrize("changed", ["rg", "isolator"])
def test_drift_inside_chain_stops_before_another_reservation(isolated, local_runtime, tmp_path, monkeypatch, changed):
    sent = []

    def fixture(box, checkout, req):
        sent.append(req)
        (isolated if changed == "isolator" else Path(local_runtime["paths"]["rg"])).write_text("changed")
        return answer("first", "ANSWER: unknown", .01)

    monkeypatch.setattr(t1_launch.t1_process, "make_transport", lambda _: fixture)
    with pytest.raises(SystemExit):
        t1_launch.main(pilot_args(tmp_path, dict(config(isolated), runtime=local_runtime)))
    root = tmp_path / "run"
    account = json.loads((root / "accounting.json").read_text())
    assert len(sent) == 1 and account["unpriced_calls"] == 0
    assert Decimal(account["remaining"]) == Decimal("48.99")
    assert (root / "interrupted.json").exists() and not (root / "ready.json").exists()


def test_tool_paths_only_reach_the_condition_that_needs_them(isolated, local_runtime, tmp_path, monkeypatch):
    seen = []

    def fixture(box, checkout, req):
        bindings = json.loads(box.env["ENGMEM_T1_PROGRAMS"])
        expected = {name for name in ("git", "date", "rg", "engmem") if f"Bash({name}:*)" in req.tools}
        assert set(bindings) == expected
        for name in expected:
            assert bindings[name]["path"] == local_runtime["paths"][name]
            assert bindings[name]["sha256"] == local_runtime["executable_sha256"][name]
        if "engmem" in bindings:
            assert bindings["engmem"]["files_sha256"] == local_runtime["runtime"]["files_sha256"]
        else:
            assert local_runtime["paths"]["target"] not in str(box.env)
        seen.append(req)
        lookups = [dict(type="tool_use", id="lookup", name="Bash", input={"command": "engmem read note-one"})]
        return answer(req.resume or str(len(seen)), "ANSWER: unknown", .02 if req.resume else .01,
                      tools=lookups if "engmem" in bindings else [])

    monkeypatch.setattr(t1_launch.t1_process, "make_transport", lambda _: fixture)
    data = dict(config(isolated), runtime=local_runtime)
    t1_launch.main(pilot_args(tmp_path, data))
    assert len(seen) == 22
    with pytest.raises(ValueError, match="registration"):
        t1_launch.pilot_evidence(tmp_path / "run", dict(data, runtime=None))
    with pytest.raises(ValueError, match="already attempted"):
        t1_launch._claim("pilot", dict(data, runtime={"changed": True}), tmp_path / "second")


def test_duplicate_report_key_does_not_replace_a_binding(isolated, tmp_path):
    report = tmp_path / "report"
    report.write_text('{"paths": {"rg": "first", "rg": "second"}}')
    with pytest.raises(ValueError, match="duplicate key"):
        t1_launch._read(report)


def test_refuse_unregistered_shell_tools_before_launch(local_runtime, tmp_path):
    from agentsim import t1_runtime, t1_runner
    from agentsim.sandbox import Sandbox

    request = t1_runner.Request("probe", "Bash(git:*),Bash(other:*)", None)
    with pytest.raises(ValueError, match="unregistered"):
        t1_runtime.prepare(local_runtime, Sandbox(tmp_path), request)
