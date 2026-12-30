import json
from dataclasses import replace

import pytest

from agentsim import t1_pilot_review as review
from agentsim.t1_dialogue import REPLIES
from test_t1_records import logs

pytestmark = pytest.mark.e2e


def event(role, **block):
    return json.dumps({"type": role, "message": {"content": [block]}})


def request(command, key="q"):
    return event("assistant", type="tool_use", id=key, name="Bash", input={"command": command})


def result(key="q", **kwargs):
    return event("user", type="tool_result", tool_use_id=key, **kwargs)


@pytest.mark.parametrize("arm,command", [("E", "engmem read abc"), ("E", "engmem search retry"),
                                         ("GN", "rg retry notes"), ("GN+", "rg -i retry notes")])
def test_an_attempt_must_have_a_matching_result(arm, command):
    use = request(command)
    assert review.lookup(arm, use) == "unconfirmed"
    assert review.lookup(arm, use + "\n" + result("other")) == "unconfirmed"
    assert review.lookup(arm, result() + "\n" + use) == "unconfirmed"
    assert review.lookup(arm, use + "\n" + result(is_error=True)) == "error"
    assert review.lookup(arm, use + "\n" + result(is_error=False)) == "ok"
    assert review.lookup(arm, use + "\n" + result()) == "ok"


def test_recovery_after_a_failed_tool_is_visible():
    text = "\n".join([request("engmem search test"), result(is_error=True),
                      request("engmem read confirmed", "r"), result("r")])
    assert review.lookup("E", text) == "ok"


def test_dont_infer_success_of_a_pipeline_or_a_document_example():
    assert review.lookup("E", request("engmem search retry | head") + "\n" + result()) != "ok"
    assert review.lookup("E", request("engmem draft create x <<'EOF'\nengmem search retry\nEOF")) == "absent"


def test_reading_a_note_is_an_alternative_to_ripgrep():
    def read(path):
        return event("assistant", type="tool_use", id="q", name="Read", input={"file_path": path}) + "\n" + result()
    assert review.lookup("GN+", read("notes/decision.md")) == "ok"
    assert review.lookup("GN", read("/tmp/checkout/notes/decision.md")) == "ok"
    assert review.lookup("GN+", read("README.md")) == "absent"


def test_no_answers_or_agent_text_in_observations():
    data = logs()
    index = next(i for i, log in enumerate(data) if log.run.arm == "E")
    target = data[index]
    stop = dict(role="user", text=REPLIES["stop"])
    first = replace(target.sessions[0], events=(stop,), wrote_record=True)
    data[index] = replace(target, sessions=(first, *target.sessions[1:]), deviations=("continued_after_stop",))
    stats = review.observations(data)
    assert stats == dict(correct_controls=2, save_stops=1, dialogue_deviations=1, written_sessions=1)
    assert "ANSWER" not in json.dumps(stats)


def test_decline_a_mismatched_c_call(tmp_path):
    data = logs()
    index, log = next((i, log) for i, log in enumerate(data) if log.run.arm != "N")
    first = 1 + sum(len(s.calls) for s in log.sessions if s.step != "C")
    path = tmp_path / f"{index:04}" / f"call-{first:03}.json"
    path.parent.mkdir()
    raw = {"step": "C", "request": {"resume": None},
           "response": {"stdout": "{}", "stderr": "", "returncode": 0, "seconds": .1}}
    path.write_text(json.dumps(raw))
    with pytest.raises(ValueError, match="disagrees"):
        review.inspect(tmp_path, data)


@pytest.mark.parametrize("given,expected", [
    ({"path": "notes", "pattern": "retry"}, "ok"),
    ({"path": "/tmp/repo/notes/decision.md", "pattern": "retry"}, "ok"),
    ({"path": "src", "pattern": "notes"}, "absent"),
    ({"pattern": "retry"}, "unsupported"),
])
def test_grep_scopes(given, expected):
    tool = event("assistant", type="tool_use", id="q", name="Grep", input=given)
    assert review.lookup("GN+", tool + "\n" + result()) == expected


@pytest.mark.parametrize("command", ["rg --version", "rg notes src", "rg token", "cd repo && rg token notes"])
def test_other_rg_uses_are_not_confirmed_note_lookups(command):
    assert review.lookup("GN", request(command) + "\n" + result()) == "unsupported"


def test_compound_engmem_call_needs_review():
    assert review.lookup("E", request("engmem search x | head") + "\n" + result()) == "unsupported"
