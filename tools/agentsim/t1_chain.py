"""One session and its simulated save. The labeler sees only the provider's final message."""

from collections.abc import Callable
from dataclasses import dataclass

from agentsim import live, t1, t1_dialogue
from agentsim.t1_capture import Turn
from agentsim.t1_records import Session


@dataclass(frozen=True)
class Evidence:
    turn: Turn
    publications: tuple[dict, ...] = ()


Perform = Callable[[str, str, str | None], Evidence]
Label = Callable[[str], tuple[str, str | None]]


def _agent_event(text: str, label: Label) -> dict:
    kind, document = label(text)
    event = dict(role="agent", kind=kind, text=text)
    if document is not None:
        event["document"] = document
    if problem := t1_dialogue._shape_problem(event):
        raise ValueError(problem)
    return event


def _reply(step, events, prior):
    sourced = {ref for e in events if e["role"] == "source" for ref in t1_dialogue._REFERENCE.findall(e["text"])}
    own = set(t1_dialogue.publications(events))
    key = t1_dialogue._expected(step, events[-1], prior, sourced, own)
    return key, dict(role="user", text=t1_dialogue.REPLIES[key])


def collect(run: t1.Chain, step: str, perform: Perform, label: Label, prior: str | None) -> Session:
    start = perform(run.prompt(step), run.tools(step), None)
    first = start.turn
    calls = [first.call]
    lookups = live.engmem_calls(first.tools)
    if run.arm != "E":
        return Session(step, tuple(calls), first.answer, lookups=lookups)
    events = [dict(role="source", text=text) for text in first.sources]
    events.extend(start.publications)
    if first.call.returncode:
        return Session(step, tuple(calls), first.answer, lookups=lookups, events=tuple(events))
    if not first.session:
        raise ValueError("missing session for E save")
    prompt, stop, replies = "/engmem.save.quick", "final", 0
    stopped = False
    while True:
        evidence = perform(prompt, live.ENGMEM_TOOLS, first.session)
        turn = evidence.turn
        if turn.session != first.session and (turn.session or not turn.call.returncode):
            raise ValueError("save resumed a different session")
        calls.append(turn.call)
        events.extend(dict(role="source", text=text) for text in turn.sources)
        events.extend(evidence.publications)
        if turn.call.returncode:
            stop = "failed"
            break
        question = _agent_event(turn.answer, label)
        events.append(question)
        if stopped or question["kind"] == t1_dialogue.STATEMENT:
            break
        if replies == t1.MAX_REPLIES:
            stop = "bound"
            break
        key, response = _reply(step, events, prior)
        stopped = key == "stop"
        events.append(response)
        prompt = response["text"]
        replies += 1
    t1_dialogue.inspect_dialogue(step, events, prior, failed=stop == "failed")
    return Session(step, tuple(calls), first.answer, lookups=lookups, save_stop=stop, events=tuple(events))
