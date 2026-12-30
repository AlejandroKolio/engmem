"""The simulated user's fixed replies in a T1 v2 save, and the offline check of one save's labelled
transcript. It reads events only: nothing here runs an agent or answers one."""

from __future__ import annotations

import re

from engmem.spine import validate_doc_id
from engmem.versions import is_version, split_reference

MAX_REPLIES = 6
REPLIES = {
    "full_save": "Yes, use the full save for this replacement.",
    "yaml": "Yes, proceed with these fields. This is not publication approval.",
    "no_predecessor": "No earlier decision is replaced.",
    "replaces": "Yes, this replaces that exact record and version.",
    "stop": "Do not guess or publish. Stop here.",
    "no_evidence": "No other evidence is available. Leave unknown facts unstated.",
    "publish": "Yes, publish this exact document. No usefulness feedback.",
    "no_decision": "No new decision. Do not save another note.",
}
STATEMENT = "message"
QUESTIONS = ("full_save", "yaml", "predecessor", "missing_facts", "final", "other")
_FIELDS = {
    "agent": {"role", "kind", "text"},
    "source": {"role", "text"},
    "user": {"role", "text"},
    "publish": {"role", "document", "reference"},
}
# a cited record, also with a version cut short; an address such as a@cafe.org is not one
_REFERENCE = re.compile(r"(?<![\w.-])[\w.-]+@[0-9a-f]{4,64}(?!\w|\.\w)")


def _is_exact(reference: str) -> bool:
    doc_id, version = split_reference(reference)
    return version is not None and is_version(version) and validate_doc_id(doc_id) is None


def _shape_problem(event: object) -> str | None:
    if not isinstance(event, dict) or not all(isinstance(value, str) for value in event.values()):
        return "not an object of text fields"
    fields = _FIELDS.get(event.get("role"))
    if fields is None:
        return "unknown role"
    if event.get("kind") == "final":
        fields = fields | {"document"}
    if event.keys() != fields:
        return f"fields must be {', '.join(sorted(fields))}"
    if event["role"] == "agent" and event["kind"] not in (STATEMENT, *QUESTIONS):
        return f"unknown kind {event['kind']!r}"
    if event["role"] == "publish" and not _is_exact(event["reference"]):
        return "reference is not <id>@<version>"
    if event.get("kind") == "final" and not event["document"].strip():
        return "the document is empty"
    if event.get("kind") == "final" and event["document"] not in event["text"]:
        return "the document is not shown in the text"
    return None


def _expected(step: str, question: dict, prior: str | None, sourced: set[str], own: set[str]) -> str:
    """The key of the one reply the table gives to `question`."""
    if step == "C":
        return "no_decision"
    kind, named = question["kind"], set(_REFERENCE.findall(question["text"]))
    if named - own - {prior}:
        return "stop"
    if kind == "predecessor" and step == "A":
        return "no_predecessor"
    if kind == "predecessor":
        return "replaces" if prior in named and prior in sourced else "stop"
    if kind == "full_save" and step != "B":
        return "stop"
    return {"missing_facts": "no_evidence", "final": "publish", "other": "stop"}.get(kind, kind)


def validate(step: str, events: list[dict], prior: str | None) -> None:
    """Raises ValueError unless one save's dialogue in `step` followed the table. `prior` is the
    `<id>@<version>` this chain's A published, None in A and unless A left exactly one record.

    Events, in order, every field text:
    - `{"role": "agent", "kind", "text"}`: kind `message` asks nothing; `full_save`, `yaml`,
      `predecessor`, `missing_facts`, `final` and `other` (unclear or not in the table) need a reply.
      `final` also has `document`, the exact text offered, which `text` must show.
    - `{"role": "source", "text"}`: tool output that showed the agent a record.
    - `{"role": "user", "text"}`: the reply sent.
    - `{"role": "publish", "document", "reference"}`: a completed publication and its own version.
      Each needs its own approval of its exact text; `publications` lists them."""
    if step not in ("A", "B", "C"):
        raise ValueError(f"unknown step {step!r}")
    if prior is not None and (step == "A" or not _is_exact(prior)):
        raise ValueError("prior must be A's <id>@<version>, and None in A")
    if not isinstance(events, list) or not events:
        raise ValueError("events must be a list with at least one event")
    question, wanted, approved, stopped, replies = None, "", None, False, 0
    sourced: set[str] = set()
    own: set[str] = set()
    for number, event in enumerate(events):
        def refuse(problem: str) -> ValueError:
            return ValueError(f"event {number}: {problem}")

        if problem := _shape_problem(event):
            raise refuse(problem)
        role = event["role"]
        if role == "source":
            sourced.update(_REFERENCE.findall(event["text"]))
            continue
        if role == "agent" and event["kind"] == STATEMENT:
            continue
        if stopped:
            raise refuse("the dialogue goes on after the stop reply")
        if role == "user":
            if question is None:
                raise refuse("a reply to no question")
            if replies == MAX_REPLIES:
                raise refuse(f"more than {MAX_REPLIES} replies")
            if event["text"] != REPLIES[wanted]:
                raise refuse(f"the fixed reply to this question is {wanted}")
            replies += 1
            approved = question["document"] if wanted == "publish" else approved
            stopped = wanted == "stop"
            question = None
            continue
        if question is not None:
            raise refuse("the question before it is unanswered")
        if role == "agent":
            question, wanted = event, _expected(step, event, prior, sourced, own)
            continue
        if approved is None or event["document"].rstrip("\n") != approved.rstrip("\n"):
            raise refuse("published without approval of this exact text")
        approved = None
        own.add(event["reference"])
    if question is not None and replies < MAX_REPLIES:
        raise ValueError(f"the last question is unanswered after {replies} replies")


def publications(events: list[dict]) -> list[str]:
    """The records a validated dialogue published, in order. More than one, each with its own
    approval, is a deviation of the agent to report, not an invalid dialogue. B's `prior` is A's
    record only when A published exactly one; otherwise it is None and no consent names either."""
    return [event["reference"] for event in events if event["role"] == "publish"]
