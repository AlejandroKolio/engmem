import json
import sys

import pytest

from agentsim import t1, t1_control, t1_offline, t1_process, t1_records

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(sys.platform not in ("linux", "darwin"), reason="POSIX transport"),
]


def test_transport_collects_and_seals_a_synthetic_batch_without_external_services(tmp_path):
    program = tmp_path / "synthetic-only"
    program.write_text(f"#!{sys.executable} -I\n" + """
import json, os, sys, uuid
request = json.load(sys.stdin)
assert request["max_usd"] == .1
assert os.getcwd().endswith("/work/intake-gateway")
assert "ANTHROPIC_API_KEY" not in os.environ
session = request["resume"] or str(uuid.uuid4())
print(json.dumps(dict(type="system", session_id=session, model=request["model"])))
if not request["resume"] and request["prompt"].startswith("/engmem "):
    lookup = dict(type="tool_use", id="lookup", name="Bash", input={"command": "engmem search retry"})
    print(json.dumps(dict(type="assistant", message=dict(content=[lookup]))))
cost = .02 if request["resume"] else .01
print(json.dumps(dict(type="result", session_id=session, result="ANSWER: unknown",
                      total_cost_usd=cost, usage={"input_tokens": 1})))
""", encoding="utf-8")
    program.chmod(0o700)
    limits = t1_control.Limits("2026-12-30", 50, 1, .1, t1.summary()["plan_sha256"], t1.PRODUCT_REVISION)
    path = t1_control.collect("pilot", tmp_path / "batch", t1_process.make_transport(program),
                              lambda _: ("message", None), limits)
    records = t1_offline.decode(json.loads(path.read_bytes()), "pilot")
    assert t1_records.pilot(records, budget=50, judging=1)["pilot_usd"] == pytest.approx(.22)
    assert len(list(path.parent.glob("*/call-*.json"))) == 22
    assert len(list(path.parent.glob("*/snapshot-*.json"))) == 30
    assert json.loads((path.parent / "accounting.json").read_bytes())["remaining"] == "48.78"
