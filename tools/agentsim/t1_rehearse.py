"""Rehearse the pilot with local Git and EngMem. No model or retained pilot evidence."""

import json
import tempfile
from pathlib import Path

from agentsim import live, t1, t1_control, t1_offline, t1_records
from agentsim.sandbox import Completed


def main():
    homes = set()
    sessions = saves = checks = 0

    def fixture(box, checkout, request):
        nonlocal sessions, saves, checks
        homes.add(box.home)
        if request.resume:
            saves += 1
        else:
            sessions += 1
        events = [dict(type="system", session_id=request.resume or str(sessions), model=live.DEFAULT_MODEL)]
        if request.prompt.startswith("/engmem ") and request.prompt.endswith(live.ANSWER_SUFFIX):
            box.setup_engmem("search", "retry", cwd=checkout)
            lookup = dict(type="tool_use", id="lookup", name="Bash", input={"command": "engmem search retry"})
            events.append(dict(type="assistant", message=dict(content=[lookup])))
            checks += 1
        events.append(dict(type="result", result="No decision." if request.resume else "ANSWER: unknown",
                           total_cost_usd=.02 if request.resume else .01, usage={"input_tokens": 1}))
        return Completed("\n".join(map(json.dumps, events)), "", 0, 0)

    design = t1.summary()
    limits = t1_control.Limits("2026-12-30", 100, 1, .1, design["plan_sha256"], t1.PRODUCT_REVISION)
    with tempfile.TemporaryDirectory(prefix="t1-synthetic-") as root:
        path = t1_control.collect("pilot", Path(root) / "fixture", fixture, lambda _: ("message", None), limits)
        logs = t1_offline.decode(json.loads(path.read_bytes()), "pilot")
        t1_records.pilot(logs, budget=limits.budget_usd, judging=limits.judging_usd)
    if any(home.exists() for home in homes):
        raise RuntimeError("a synthetic environment was retained")
    print(json.dumps(dict(mode="synthetic", provider_calls=0, chains=len(logs), unique_homes=len(homes),
                          sessions=sessions, saves=saves, read_checks=checks, plan_sha256=design["plan_sha256"])))


if __name__ == "__main__":
    main()
