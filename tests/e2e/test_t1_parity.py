from dataclasses import dataclass

import pytest

from agentsim import t1, t1_parity

pytestmark = pytest.mark.e2e

EXPECTED_TOOLS: dict[tuple[str, str], tuple[str, ...]] = {
    ("E", "A"): ("date", "engmem", "git"),
    ("E", "B"): ("date", "engmem", "git"),
    ("E", "C"): ("date", "engmem", "git"),
    ("GN+", "A"): ("date", "git", "rg"),
    ("GN+", "B"): ("date", "git", "rg"),
    ("GN+", "C"): ("git", "rg"),
    ("GN", "A"): ("date", "git", "rg"),
    ("GN", "B"): ("date", "git", "rg"),
    ("GN", "C"): ("git", "rg"),
    ("N", "C"): ("git",),
}


@dataclass(frozen=True)
class _StubChain:
    arm: str
    steps: str
    allowed_tools: str
    family: str = "replace"

    def tools(self, step: str) -> str:
        if step not in tuple(self.steps):
            raise ValueError(step)
        return self.allowed_tools


def test_required_tools_matches_contract_across_all_ten_pairs_offline(monkeypatch):
    for target in ("subprocess.Popen", "subprocess.run", "os.system", "shutil.which"):
        monkeypatch.setattr(target, lambda *a, **k: pytest.fail(f"unexpected call to {target}"))

    pilot_pairs = {(run.arm, step) for run in t1.plan("pilot") for step in run.steps}
    assert len(EXPECTED_TOOLS) == 10
    assert pilot_pairs == set(EXPECTED_TOOLS)

    for (arm, step), expected in EXPECTED_TOOLS.items():
        actual = t1_parity.required_tools(arm, step)
        assert type(actual) is tuple
        assert actual == expected
        assert list(actual) == sorted(actual)


@pytest.mark.parametrize(
    "arm,step",
    [
        ("N", "A"),
        ("N", "B"),
        ("G", "C"),
        ("G+", "C"),
        ("other", "A"),
        ("E", "D"),
        ("E", ""),
        ("", "C"),
        ("E", "AC"),
        ("GN", "ABC"),
        ("GN+", "a"),
        ("e", "A"),
        (None, "C"),
        ("E", None),
    ],
)
def test_unknown_or_disallowed_pair_raises_value_error(arm, step):
    with pytest.raises(ValueError):
        t1_parity.required_tools(arm, step)


def _pilot_only(runs):
    def fake_plan(stage: str):
        assert stage == "pilot"
        return runs

    return fake_plan


def test_missing_pair_in_pilot_plan_raises_value_error(monkeypatch):
    find_only = [run for run in t1.plan("pilot") if "B" not in tuple(run.steps)]
    monkeypatch.setattr(t1, "plan", _pilot_only(find_only))
    with pytest.raises(ValueError):
        t1_parity.required_tools("E", "B")


def test_reordered_bash_entries_still_return_alphabetical_names(monkeypatch):
    reordered = [_StubChain("E", "ABC", "Read,Bash(git:*),Grep,Bash(date:*),Glob,Bash(engmem:*)")]
    monkeypatch.setattr(t1, "plan", _pilot_only(reordered))
    assert t1_parity.required_tools("E", "A") == ("date", "engmem", "git")


@pytest.mark.parametrize(
    "arm,step,mutated_tools",
    [
        ("N", "C", "Read,Grep,Glob"),
        ("E", "A", "Bash(git:*),Bash(date:*),Read,Grep,Glob"),
        ("E", "C", "Bash(engmem:*),Bash(git:*),Read,Grep,Glob"),
        ("GN", "A", "Bash(rg:*),Bash(git:*),Read,Grep,Glob,Write(./notes/**)"),
        ("GN+", "B", "Bash(rg:*),Bash(git:*),Read,Grep,Glob,Write(./notes/**),Edit(./notes/**)"),
        ("GN", "C", "Bash(git:*),Read,Grep,Glob"),
        ("GN", "C", "Bash(rg:*),Bash(git:*),Bash(date:*),Read,Grep,Glob"),
        ("GN+", "C", "Bash(rg:*),Bash(git:*),Bash(date:*),Read,Grep,Glob"),
        ("N", "C", "Bash(git:*),Bash(date:*),Read,Grep,Glob"),
        ("N", "C", "Bash(git:*),Bash(rg:*),Read,Grep,Glob"),
        ("E", "B", "Bash(engmem:*),Bash(git:*),Bash(date:*),Bash(rg:*),Read,Grep,Glob"),
        (
            "GN+",
            "A",
            "Bash(engmem:*),Bash(rg:*),Bash(git:*),Bash(date:*),Read,Grep,Glob,Write(./notes/**),Edit(./notes/**)",
        ),
        ("E", "A", "Bash(engmem:*),Bash(git:*),Bash(date:*),Bash(python:*),Read,Grep,Glob"),
        ("N", "C", "Bash(git:*),Bash(git:*),Read,Grep,Glob"),
        ("N", "C", "Bash,Bash(git:*),Read,Grep,Glob"),
        ("N", "C", "Bash(*),Bash(git:*),Read,Grep,Glob"),
        ("N", "C", "Bash(git),Read,Grep,Glob"),
        ("N", "C", "Bash(git:status),Read,Grep,Glob"),
        ("N", "C", "Bash(/usr/bin/git:*),Read,Grep,Glob"),
        ("N", "C", "bash(git:*),Read,Grep,Glob"),
        ("N", "C", " Bash(git:*),Read,Grep,Glob"),
        ("N", "C", ""),
        ("N", "C", "Bash(git:*),"),
    ],
)
def test_missing_or_extra_or_malformed_bash_tool_raises_value_error(monkeypatch, arm, step, mutated_tools):
    baseline = t1.plan("pilot")
    patched = [
        _StubChain(run.arm, run.steps, mutated_tools if (run.arm == arm and step in tuple(run.steps)) else run.tools(step if step in tuple(run.steps) else "C"))
        for run in baseline
    ]
    monkeypatch.setattr(t1, "plan", _pilot_only(patched))
    with pytest.raises(ValueError):
        t1_parity.required_tools(arm, step)


@pytest.mark.parametrize("mutated_family", ["find", "replace"])
@pytest.mark.parametrize(
    "arm,step,mutated_tools",
    [
        ("E", "A", "Bash(engmem:*),Bash(git:*),Read,Grep,Glob"),
        ("GN+", "C", "Bash(rg:*),Bash(git:*),Bash(date:*),Read,Grep,Glob"),
        ("GN", "A", "Bash(rg:*),Bash(git:*),Bash(date:*),Bash(engmem:*),Read,Grep,Glob,Write(./notes/**)"),
        ("N", "C", "Bash(git:*),Bash(rg:*),Read,Grep,Glob"),
    ],
)
def test_disagreement_between_pilot_cases_raises_value_error(monkeypatch, mutated_family, arm, step, mutated_tools):
    baseline = t1.plan("pilot")
    patched = [
        _StubChain(
            run.arm,
            run.steps,
            mutated_tools if (run.arm == arm and run.case.family == mutated_family) else run.tools(step),
            family=run.case.family,
        )
        for run in baseline
        if step in tuple(run.steps)
    ]
    for ordering in (patched, list(reversed(patched))):
        monkeypatch.setattr(t1, "plan", _pilot_only(ordering))
        with pytest.raises(ValueError):
            t1_parity.required_tools(arm, step)
