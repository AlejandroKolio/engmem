import json

import pytest

from agentsim import live, t1_capture
from agentsim.sandbox import Completed

pytestmark = pytest.mark.e2e


def stream(*items, code=0):
    return Completed("\n".join(json.dumps(item) for item in items), "", code, 0.1)


INIT = dict(type="system", model=live.DEFAULT_MODEL, session_id="session-1")
END = dict(type="result", result="ANSWER: ok", session_id="session-1", usage={"input_tokens": 2}, total_cost_usd=.19)


def test_one_turn_keeps_cost_and_only_the_read_tool_as_a_source():
    calls = [
        dict(type="tool_use", id="a", name="Bash", input={"command": "engmem read note-one"}),
        dict(type="tool_use", id="b", name="Read", input={"file_path": "README.md"}),
    ]
    outputs = [
        dict(type="tool_result", tool_use_id="b", content="wrong"),
        dict(type="tool_result", tool_use_id="a", content=[dict(type="text", text="cite as: note-one@0123456789abcdef")]),
    ]
    turn = t1_capture.parse(stream(INIT, dict(type="assistant", message=dict(content=calls)),
                                   dict(type="user", message=dict(content=outputs)), END))
    assert turn.session == "session-1"
    assert turn.answer == END["result"]
    assert turn.call.usage["total_cost_usd"] == .19
    assert turn.call.returncode == 0
    assert turn.sources == ("cite as: note-one@0123456789abcdef",)
    assert live.engmem_calls(turn.tools) == 1


@pytest.mark.parametrize("bad", [dict(END, is_error=True), dict(END, subtype="error_max_turns"), dict(END, result="")])
def test_failure_never_invents_a_final_message(bad):
    turn = t1_capture.parse(stream(INIT, bad))
    assert turn.call.returncode != 0 and not turn.answer
    assert turn.call.usage["total_cost_usd"] == .19


def test_partial_timeout_preserves_billing_and_rejects_answer():
    turn = t1_capture.parse(stream(INIT, END, code=124))
    assert turn.call.returncode == 124 and not turn.answer
    assert turn.call.usage["total_cost_usd"] == .19


@pytest.mark.parametrize("items", [(dict(INIT, model="other"), END), (INIT, dict(END, session_id="other")),
                                   (INIT, dict(INIT, model="other"), END), (END,)])
def test_wrong_or_inconsistent_identity_fails_closed(items):
    with pytest.raises(ValueError):
        t1_capture.parse(stream(*items))


def test_a_failed_call_without_output_retains_its_failure():
    turn = t1_capture.parse(stream(code=124))
    assert turn.call.returncode == 124 and turn.call.usage == {}
