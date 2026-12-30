"""Translate one provider transcript into measured T1 evidence."""

from dataclasses import dataclass

from agentsim import live
from agentsim.sandbox import Completed
from agentsim.t1_records import Call


@dataclass(frozen=True)
class Turn:
    session: str | None
    call: Call
    answer: str
    tools: tuple[dict, ...]
    sources: tuple[str, ...]


def _sources(events):
    lookups = set()
    for event in events:
        for block in (event.get("message") or {}).get("content") or []:
            if not isinstance(block, dict):
                continue
            if event.get("type") == "assistant" and block.get("type") == "tool_use":
                if block.get("id") and live.engmem_calls([block]):
                    lookups.add(block["id"])
            if event.get("type") != "user" or block.get("type") != "tool_result" or block.get("is_error"):
                continue
            if block.get("tool_use_id") not in lookups:
                continue
            content = block.get("content")
            if isinstance(content, str):
                yield content
            elif isinstance(content, list):
                yield from (part["text"] for part in content if isinstance(part, dict)
                            and part.get("type") == "text" and isinstance(part.get("text"), str))


def parse(done: Completed) -> Turn:
    events = live._json_objects(done.stdout)
    sessions = {event["session_id"] for event in events if event.get("session_id")}
    models = {event["model"] for event in events if event.get("type") == "system" and event.get("model")}
    if len(sessions) > 1 or models - {live.DEFAULT_MODEL}:
        raise ValueError("unexpected T1 session or model")
    answer = live.claude_final_text(done.stdout) if not done.returncode else ""
    if answer and (not models or not sessions):
        raise ValueError("missing session or model in completed call")
    code = done.returncode or (0 if answer.strip() else 1)
    call = Call(live.claude_model(done.stdout), code, live.claude_usage(done.stdout))
    return Turn(live.claude_session(done.stdout), call, answer if not code else "",
                tuple(live.claude_tool_calls(done.stdout)), tuple(_sources(events)))
