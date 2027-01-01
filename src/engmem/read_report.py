"""One document read, composed once for every channel that delivers it, with its delivery recorded
(US-16; contracts/output.md, "Observed cost")."""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

from engmem import confined, sensitive
from engmem.cost import OP_READ, record_delivery
from engmem.output import _escape_control_char, _escape_controls
from engmem.record_state import current_record_note, decisions_note, replacement_state
from engmem.search_report import Channel, cite_lines, unattributed_trailer
from engmem.sections import CANONICAL_ROLES, sections_for_role, split_sections
from engmem.spine import UNCONFIRMED, Doc, LoadResult, Problem, load_error_for
from engmem.staging import version_of
from engmem.versions import VERSION_SEPARATOR, retained_body, split_reference

DRAFT_NOTE = (
    "note: draft -- not reviewed at save, so not a recorded decision and no Reuse Log reference "
    "is offered; finish it with /engmem.save"
)
UNCONFIRMED_NOTE = (
    "note: this status is not draft, active or superseded, so the record may not be current and "
    "no Reuse Log reference is offered; correct its status before relying on it"
)
UNATTRIBUTED_READ_NOTES = {
    "cli": "note: unattributed read — pass --session <draft-id>",
    "mcp": "note: unattributed read — pass session_id <draft-id>",
}
# a line break and a tab are the document's own layout; every other control is escaped
_BODY_CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f  ]")


class ReadError(Exception):
    """A read refused: the message names why, and nothing was delivered or recorded."""


def _escape_body(text: str) -> str:
    return _BODY_CONTROL_RE.sub(_escape_control_char, text.replace("\r\n", "\n"))


def not_found_message(doc_id: str, errors: list[Problem]) -> str:
    """"No document", plus the load error that kept its file out, when one did (US-22)."""
    problem = load_error_for(errors, doc_id)
    if problem is not None and problem.category == "conflict":
        return (
            f"{_escape_controls(problem.message)} -- the files differ, so none is current; "
            "review them, keep one and read again"
        )
    message = f"no document with id '{_escape_controls(doc_id)}' in the store"
    if problem is not None:
        message += f" -- its file was not loaded: {_escape_controls(problem.message)}"
    return message


def _reference(docs: list[Doc], reference: str) -> tuple[str, str | None]:
    reference = reference.strip()
    if VERSION_SEPARATOR in reference and any(d.id == reference for d in docs):
        return reference, None
    return split_reference(reference)


def read_warnings(loaded: LoadResult, reference: str) -> list[Problem]:
    """Keep the requested file's own warning out of the empty-entities summary."""
    doc_id, _ = _reference(loaded.docs, reference)
    target = next((d.path for d in loaded.docs if d.id == doc_id), None)
    return [
        replace(w, category=None) if w.path == target and w.category == "empty_entities" else w
        for w in loaded.warnings
    ]


def _current_version(doc: Doc) -> str | None:
    try:
        return version_of(confined.read_bytes(doc.path, confined.SESSION_DEPTH))
    except OSError:
        return None


def _cited_body(store: Path, doc: Doc, version: str) -> str:
    body, problem = retained_body(store, doc.id, version)
    if body is None:
        safe_id = _escape_controls(doc.id)
        raise ReadError(
            f"'{safe_id}{VERSION_SEPARATOR}{_escape_controls(version)}' cannot be read: {problem} -- "
            f"read '{safe_id}' for the current text"
        )
    return body


def _cite(store: Path, doc: Doc, cited_version: str | None) -> list[str]:
    """The read's `cite as` line: the cited version as asked, its copy already retained, or the
    version just delivered (contracts/gate1.md, "Versioned citations")."""
    if cited_version is not None:
        reference = f"{_escape_controls(doc.id)}{VERSION_SEPARATOR}{cited_version}"
        return [f"cite as (Reuse Log prior-doc): {reference}"]
    # the version names the whole document's bytes, even for a role read: a quote from any
    # section is checked against that one retained copy
    return cite_lines(store, [doc])


def _header(doc: Doc) -> str:
    if doc.status == UNCONFIRMED:
        status = f"status: not confirmed, written as {_escape_controls(repr(doc.unknown_status))}"
        return f"document: {_escape_controls(doc.id)} -- {_escape_controls(doc.title)} ({status})"
    status = f"status: {_escape_controls(doc.status)}"
    if doc.status == "superseded" and doc.superseded_by:
        status += f", superseded by {_escape_controls(doc.superseded_by)}"
    return f"document: {_escape_controls(doc.id)} -- {_escape_controls(doc.title)} ({status})"


def validate_roles(roles: list[str]) -> None:
    seen = set()
    for role in roles:
        if not isinstance(role, str):
            raise ReadError("each role must be a string")
        if role not in CANONICAL_ROLES:
            raise ReadError(
                f"unknown role {role!r} -- valid roles: {', '.join(CANONICAL_ROLES)}"
            )
        if role in seen:
            raise ReadError(f"duplicate role {role!r} -- request each role once")
        seen.add(role)


def _role_text(doc: Doc, body: str, roles: list[str]) -> str:
    sections = split_sections(body)
    blocks = []
    missing = []
    for role in roles:
        selected = sections_for_role(sections, role)
        if not selected:
            message = f"'{_escape_controls(doc.id)}' has no {role} section"
            missing.append(message)
            blocks.append(f"note: {message}")
            continue
        text = "\n\n".join(f"{'#' * s.level} {s.heading}\n\n{s.body}" for s in selected)
        blocks.append(f"section role: {role}\n\n{text}")
    if len(missing) == len(roles):
        raise ReadError("\n".join(missing))
    return "\n\n".join(blocks)


def compose_read(
    store: Path,
    loaded: LoadResult,
    doc_id: str,
    roles: list[str],
    session_id: str | None,
    channel: Channel,
) -> str:
    """Deliver the requested text or raise ReadError. Record cost only for clean input."""
    finding = sensitive.check(reference=doc_id, session_id=session_id)
    try:
        requested, version = _reference(loaded.docs, doc_id)
        doc = next((d for d in loaded.docs if d.id == requested), None)
        if doc is None:
            raise ReadError(not_found_message(requested, loaded.errors))
        cited = version is not None and (
            version != doc.source_version or version != _current_version(doc)
        )
        body = _cited_body(store, doc, version) if cited else doc.body
        text = _role_text(doc, body, roles) if roles else "\n" + body.strip("\n")
    except ReadError:
        if not finding:
            raise
        raise ReadError(f"could not read the requested document\nwarning: {finding.warning}") from None
    lines = [_header(doc)]
    if cited:
        lines.append(
            f"note: this is version {version}, as cited; the document has changed since -- "
            f"read '{_escape_controls(doc.id)}' for the current text"
        )
    if doc.status == "draft":
        lines.append(DRAFT_NOTE)
    if doc.status == UNCONFIRMED:
        lines.append(UNCONFIRMED_NOTE)
    notes, blocked = replacement_state(loaded, [doc.id])
    lines += current_record_note(doc, loaded.docs, loaded.errors, unfinished=blocked)
    lines += notes
    if not cited:
        lines += decisions_note(doc)
    lines.append(_escape_body(text))
    if doc.status not in ("draft", UNCONFIRMED):
        lines += _cite(store, doc, version if cited else None)
    if finding:
        return "\n".join([*lines, f"warning: {finding.warning}"])
    trailer = unattributed_trailer(UNATTRIBUTED_READ_NOTES, channel, session_id)
    # the delivery is the whole text sent, so it is measured last, without only this note
    cost_error = record_delivery(
        store, op=OP_READ, session_id=session_id, channel=channel,
        byte_count=len("\n".join(lines + trailer).encode("utf-8")), doc_id=doc.id,
        role=",".join(roles) or None,
    )
    if cost_error is not None:
        lines.append(f"note: cost not recorded ({cost_error})")
    return "\n".join(lines + trailer)
