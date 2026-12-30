
import pytest

from agentsim import live, t1, t1_capture, t1_chain, t1_dialogue
from agentsim.t1_records import Call

pytestmark = pytest.mark.e2e

PRIOR = "20261230-orders-retry@0123456789abcdef"
DOC = "---\nid: 20261230-orders-next\nstatus: active\n---\n\n## Decision Log\n\nRetry."
PUBLISH = {"role": "publish", "document": DOC, "reference": "20261230-orders-next@abcdabcdabcdabcd"}


def evidence(text, *, session="one", code=0, sources=(), publications=(), tools=()):
    call = Call(live.DEFAULT_MODEL, code, {"total_cost_usd": .01})
    return t1_chain.Evidence(t1_capture.Turn(session, call, text, tools, sources), publications)


def run(arm="E"):
    return next(r for r in t1.plan("pilot") if r.arm == arm and r.steps == "ABC")


def label(text):
    if text.startswith("---"):
        return "final", DOC
    return text.split()[0], None


def play(step, sequence, *, prior=None, arm="E"):
    seen = []

    def perform(prompt, tools, session):
        seen.append((prompt, tools, session))
        return sequence[len(seen) - 1]

    result = t1_chain.collect(run(arm), step, perform, label, prior)
    assert len(seen) == len(sequence)
    assert seen[0] == (run(arm).prompt(step), run(arm).tools(step), None)
    if arm == "E" and len(sequence) > 1:
        assert seen[1][0] == "/engmem.save.quick"
        assert all(s == "one" and tools == live.ENGMEM_TOOLS for _, tools, s in seen[1:])
    return result, [p for p, _, _ in seen[2:]]


def test_b_full_save_verifies_source_and_exact_text():
    session, replies = play("B", [
        evidence("writer", sources=(f"cite as: {PRIOR}",)),
        evidence("full_save please"), evidence("yaml proposed"), evidence(f"predecessor {PRIOR}?"),
        evidence(DOC + "\nPublish?"), evidence("message done", publications=(PUBLISH,)),
    ], prior=PRIOR)
    assert replies == [t1_dialogue.REPLIES[k] for k in ("full_save", "yaml", "replaces", "publish")]
    assert session.save_stop == "final" and session.answer == "writer"
    assert len(session.calls) == 6 and session.events[-2] == PUBLISH
    assert t1_dialogue.inspect_dialogue("B", list(session.events), PRIOR) == []


def test_no_source_does_not_confirm_a_replacement_and_stops_once():
    result, replies = play("B", [evidence("writer"), evidence(f"predecessor {PRIOR}"), evidence("yaml again")],
                           prior=PRIOR)
    assert replies == [t1_dialogue.REPLIES["stop"]]
    assert t1_dialogue.inspect_dialogue("B", list(result.events), PRIOR) == ["continued_after_stop"]


def test_answer_and_lookups_are_fixed_before_save():
    lookup = {"name": "Bash", "input": {"command": "engmem read note-one"}}
    result, replies = play("C", [evidence("ANSWER: correct"), evidence("other", tools=(lookup,)),
                                 evidence("message done")])
    assert result.answer == "ANSWER: correct" and result.lookups == 0
    assert replies == [t1_dialogue.REPLIES["no_decision"]]


def test_no_save_on_control_or_failed_start():
    for result, replies in [play("A", [evidence("done")], arm="GN+"), play("C", [evidence("", code=124)])]:
        assert not replies and not result.events and result.save_stop is None


def test_stops_at_six_and_handles_timeouts():
    result, replies = play("A", [evidence("writer")] + [evidence("yaml again")] * 7)
    assert len(replies) == 6 and result.save_stop == "bound"
    failed, _ = play("A", [evidence("writer"), evidence("", code=124)])
    assert failed.save_stop == "failed"
    with pytest.raises(ValueError):
        play("A", [evidence("writer"), evidence("message", session="other")])


def test_label_does_not_grant_consent_to_text_the_agent_did_not_show():
    with pytest.raises(ValueError):
        play("A", [evidence("writer"), evidence("---wrong")])
