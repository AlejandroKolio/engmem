import json
from collections import Counter

import pytest

from agentsim import corpus, live, t1

pytestmark = pytest.mark.e2e


def test_private_plan_is_reproducible_unique_and_balanced():
    cases = t1.cases()
    assert cases == t1.cases()
    assert Counter(c.family for c in cases) == {"find": 40, "replace": 40}
    for values in ([c.component for c in cases], [c.initial.header for c in cases],
                   [c.initial.table for c in cases], [c.id for c in cases]):
        assert len(set(values)) == 80
    for case in cases:
        assert case.initial.minutes in corpus.HANDOFF_MINUTES
        assert case.current.minutes in corpus.HANDOFF_MINUTES
        if case.family == "replace":
            assert abs(case.initial.minutes - case.current.minutes) >= 10
        else:
            assert case.current == case.initial


@pytest.mark.parametrize("stage,chains,sessions,saves", [("pilot", 8, 17, 5), ("confirmatory", 320, 680, 200)])
def test_randomised_blocks(stage, chains, sessions, saves):
    runs = t1.plan(stage)
    assert runs == t1.plan(stage)
    assert len(runs) == len({(r.case.id, r.arm) for r in runs}) == chains
    assert sum(len(r.steps) for r in runs) == sessions
    assert sum(len(r.steps) for r in runs if r.arm == "E") == saves
    for offset in range(0, len(runs), 4):
        block = runs[offset:offset+4]
        assert len({r.case.id for r in block}) == 1
        assert {r.arm for r in block} == {"GN+", "GN", "E", "N"}
        if stage == "pilot":
            assert block[0].case.id.endswith("-01")


def test_only_the_writer_gets_the_key_and_b_gets_no_old_value():
    for run in t1.plan("confirmatory"):
        case = run.case
        assert run.steps == ("C" if run.arm == "N" else "AC" if case.family == "find" else "ABC")
        for step in run.steps:
            prompt = run.prompt(step)
            assert case.component in prompt
            assert (case.initial.header in prompt) == (step == "A")
            assert (case.initial.table in prompt) == (step == "A")
            assert (f"{case.initial.minutes} minutes" in prompt) == (step == "A")
            if step == "B":
                assert f"{case.current.minutes} minutes" in prompt and "replace" in prompt.lower()
            if step == "C":
                assert str(case.current.minutes) not in prompt
                assert prompt.endswith(live.ANSWER_SUFFIX)
                assert "Write" not in run.tools(step) and "Edit" not in run.tools(step)
            if run.arm == "GN+":
                assert t1.GUIDANCE in prompt
                if step != "C":
                    assert "Write(./notes/**)" in run.tools(step) and "Edit(./notes/**)" in run.tools(step)
        if run.arm == "N":
            with pytest.raises(ValueError):
                run.prompt("A")


def test_guidance_is_verbatim():
    contract = (live.REPO_ROOT / "docs/design/contracts/e2e.md").read_text(encoding="utf-8")
    assert t1.GUIDANCE in " ".join(contract.split())


def test_no_results_or_answer_keys_in_public_summary(monkeypatch, capsys):
    monkeypatch.setattr("subprocess.Popen", lambda *a, **k: pytest.fail("offline"))
    t1.main()
    summary = json.loads(capsys.readouterr().out)
    assert summary["confirmatory"]["sessions"] == 680
    assert summary["pilot"]["chains"] == 8
    assert summary["confirmatory"]["max_replies"] == 1200
    assert t1.cases()[0].initial.header not in str(summary)
    assert len(summary["plan_sha256"]) == 64
    with pytest.raises(ValueError):
        t1.plan("unknown")
