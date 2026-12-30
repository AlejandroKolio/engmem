"""Private pilot diagnostics. Only counts leave the pilot archive."""

import json
from collections import Counter
from pathlib import Path

from agentsim import live, t1_billing, t1_capture, t1_dialogue, t1_records
from agentsim.sandbox import Completed


def _notes(value):
    path = Path(value)
    return "notes" in path.parts and ".." not in path.parts


def _lookup_tool(arm, block):
    given = block.get("input") or {}
    name = block.get("name")
    if arm in ("GN", "GN+") and name in ("Read", "Grep"):
        path = given.get("path" if name == "Grep" else "file_path")
        if not path:
            return "unsupported"
        return "lookup" if _notes(path) else "other"
    if name != "Bash":
        return "other"
    parts = live._segments(given.get("command") or "")
    if arm == "E":
        attempted = any(p[:2] in (["engmem", "search"], ["engmem", "read"]) for p in parts)
    else:
        attempted = any(p[0] == "rg" for p in parts)
    if not attempted:
        return "other"
    if len(parts) != 1 or (arm != "E" and not any(map(_notes, live._operands(parts[0])))):
        return "unsupported"
    return "lookup"


def lookup(arm, transcript):
    pending = set()
    failed = unsupported = False
    for event in live._json_objects(transcript):
        for block in (event.get("message") or {}).get("content") or []:
            if not isinstance(block, dict):
                continue
            if event.get("type") == "assistant" and block.get("type") == "tool_use":
                kind = _lookup_tool(arm, block)
                if kind == "lookup" and block.get("id"):
                    pending.add(block["id"])
                elif kind != "other":
                    unsupported = True
            if event.get("type") == "user" and block.get("type") == "tool_result":
                key = block.get("tool_use_id")
                if key in pending:
                    pending.remove(key)
                    if block.get("is_error", False) is False:
                        return "ok"
                    failed = True
    if failed:
        return "error"
    if pending:
        return "unconfirmed"
    return "unsupported" if unsupported else "absent"


def observations(logs):
    sessions = [session for log in logs for session in log.sessions]
    stop = dict(role="user", text=t1_dialogue.REPLIES["stop"])
    return dict(correct_controls=sum(t1_records.assess(log)["correct"] for log in logs if log.run.arm == "N"),
                save_stops=sum(stop in session.events for session in sessions),
                dialogue_deviations=sum(len(log.deviations) for log in logs),
                written_sessions=sum(session.wrote_record for session in sessions))


def inspect(directory: Path, logs: list[t1_records.ChainLog]):
    t1_records.check_order(logs, "pilot")
    attempts = {arm: Counter() for arm in ("E", "GN+", "GN")}
    for index, log in enumerate(logs):
        if log.run.arm not in attempts:
            continue
        first_c = 1 + sum(len(s.calls) for s in log.sessions if s.step != "C")
        path = directory / f"{index:04}" / f"call-{first_c:03}.json"
        data = json.loads(path.read_bytes())
        if data["step"] != "C" or data["request"]["resume"] is not None:
            raise ValueError("pilot archive does not identify the initial C call")
        done = Completed(**data["response"])
        turn = t1_capture.parse(done)
        session = log.sessions[-1]
        if (session.step != "C" or turn.call != session.calls[0] or turn.answer != session.answer
                or live.engmem_calls(turn.tools) != session.lookups):
            raise ValueError("pilot transcript disagrees with the initial C observation")
        attempts[log.run.arm][lookup(log.run.arm, done.stdout)] += 1
    return dict(c_lookups=attempts, billing=t1_billing.audit(logs), **observations(logs))
