import json
import subprocess

import pytest

from agentsim import live, t1, t1_dialogue, t1_offline, t1_records, t1_runner
from agentsim.sandbox import ENGMEM_BIN, SUBPROCESS_TIMEOUT, Completed
from engmem.staging import version_of

pytestmark = pytest.mark.e2e

FIRST = "20261230-orders-retry"
NEXT = "20261230-orders-window"


def doc(name, body, prior=""):
    extra = f"supersedes: {prior}\n" if prior else ""
    return (f"---\nid: {name}\ntitle: T\ndate: 2026-12-30\nstatus: active\nmode: daily\n{extra}---\n\n"
            f"## Decision Log\n\n{body}\n\n## Reuse Log\n\nPrior docs used: none.\n")


def label(text):
    if text.startswith("---"):
        return "final", text
    if text.startswith("Replace "):
        return "predecessor", None
    return "message", None


@pytest.mark.parametrize("interrupt", [False, True])
def test_real_cli_in_disposable_store_and_synthetic_provider(tmp_path, interrupt):
    run = next(r for r in t1.plan("pilot") if r.arm == "E" and r.steps == "ABC")
    first = doc(FIRST, f"Keep {run.case.initial.minutes} minutes.")
    old_version = version_of(first.encode())
    prior = f"{FIRST}@{old_version}"
    window = run.case.current.minutes
    second = doc(NEXT, f"From {run.case.initial.minutes} to {window} minutes.", prior)
    steps = iter("ABC")
    step = None

    def transport(box, checkout, req):
        nonlocal step
        events = []
        code = 0

        def command(*args, text=None):
            done = subprocess.run([ENGMEM_BIN, *args], cwd=checkout, env=box.env,
                                  input=text.encode("utf-8") if text is not None else b"",
                                  capture_output=True, timeout=SUBPROCESS_TIMEOUT)
            assert done.returncode == 0, (done.stderr, done.stdout)
            return done.stdout.decode("utf-8")

        if not req.resume:
            step = next(steps)
            assert req.prompt == run.prompt(step)
            reply = "Recorded decision."
            if step != "A":
                target = FIRST if step == "B" else NEXT
                output = command("read", target)
                if step == "B":
                    assert prior in output
                else:
                    assert f"to {window} minutes" in output
                    reply = f"ANSWER: {window} minutes"
                tool = dict(type="tool_use", name="Bash", id="read", input=dict(command=f"engmem read {target}"))
                result = dict(type="tool_result", tool_use_id="read", content=output)
                events.extend([dict(type="assistant", message=dict(content=[tool])),
                               dict(type="user", message=dict(content=[result]))])
        elif req.prompt == "/engmem.save.quick":
            reply = {"A": first, "B": f"Replace {prior}?", "C": "No decision."}[step]
        elif req.prompt == t1_dialogue.REPLIES["replaces"]:
            reply = second
        else:
            assert req.prompt == t1_dialogue.REPLIES["publish"]
            name, active = (FIRST, first) if step == "A" else (NEXT, second)
            draft = f"---\nid: {name}\nstatus: draft\nmode: daily\n---\n"
            command("draft", "create", name, text=draft)
            assert (box.sessions / f"{name}.md").read_bytes() == draft.encode("utf-8")
            command("draft", "complete", name, "--expected-version", version_of(draft.encode()), text=active)
            if step == "B":
                if interrupt:
                    code = 124
                else:
                    command("supersede", FIRST, "--by", NEXT, "--expected-version", old_version)
            reply = "Saved."
        events.insert(0, dict(type="system", model=live.DEFAULT_MODEL, session_id=step))
        events.append(dict(type="result", session_id=step, result=reply,
                           total_cost_usd=.02 if req.resume else .01, usage={"input_tokens": 1}))
        return Completed("\n".join(map(json.dumps, events)), "", code, 0.1)

    row = t1_runner.collect_chain(run, tmp_path / "private", transport, label)
    assert not row["violations"]
    assert row["current_records"] == (2 if interrupt else 1)
    sessions = tuple(t1_offline._session(s) for s in json.loads(json.dumps(row["sessions"])))
    a, b, c = sessions
    assert a.wrote_record and b.wrote_record and not c.wrote_record
    assert b.marked_previous is not interrupt and b.mentioned_change
    assert c.lookups == 1 and c.answer == f"ANSWER: {window} minutes"
    log = t1_records.ChainLog(run, sessions, (), False, row["current_records"])
    assert not t1_offline._dialogues(log)
    assert t1_records.assess(log)["failed"] is interrupt
