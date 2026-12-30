"""One search result, composed once for every channel that shows it (contracts/output.md)."""

from __future__ import annotations

import errno
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from engmem import cache, sensitive
from engmem.cost import OP_SEARCH, record_delivery
from engmem.output import (
    RELATED_MAX,
    RoleHit,
    Selection,
    _selected,
    _escape_controls,
    older_ids,
    related_ids,
    render_no_match,
    render_role_search_results,
    render_scoreboard,
    render_search_results,
    scope_line,
    select_role_hits,
    surfaced_ids,
)
from engmem.provenance import SessionCheckout
from engmem.record_state import decisions_note, unfinished_notes
from engmem.scoring import (
    Scope,
    SearchOutcome,
    link_documents,
    matching_drafts,
    matching_withheld,
    search,
    search_with_role_sections,
)
from engmem.settings import Mode, ModeSettingError, effective_mode
from engmem.spine import UNCONFIRMED, Doc, LoadResult, Problem, SharedId, validate_doc_id
from engmem.telemetry import (
    UNATTRIBUTED_CLI_NOTE,
    UNATTRIBUTED_MCP_NOTE,
    log_role_search,
    log_search,
    scope_row,
)
from engmem.versions import VERSION_SEPARATOR, RetentionError, retain

Channel = Literal["cli", "mcp"]

_UNATTRIBUTED_NOTES = {"cli": UNATTRIBUTED_CLI_NOTE, "mcp": UNATTRIBUTED_MCP_NOTE}


def search_diagnostics(loaded: LoadResult, scope: Scope | None) -> LoadResult:
    if scope is None or not scope.strict_repo:
        return loaded
    paths = {d.path for d in link_documents(loaded.docs, scope)}
    warnings = []
    for problem in loaded.warnings:
        if problem.path not in paths:
            continue
        name = _escape_controls(problem.path.name)
        detail = "entities is empty" if problem.category == "empty_entities" else "document warning"
        warnings.append(replace(problem, message=f"{name}: {detail}"))
    errors = [replace(p, message="incomplete document load") for p in loaded.errors]
    scan = loaded.scan_error
    if scan is not None:
        scan = replace(scan, message="could not list sessions, document count unknown")
    return replace(loaded, warnings=warnings, errors=errors, scan_error=scan)


def stray_errors(errors: list[str], scope: Scope | None) -> list[str]:
    if scope is not None and scope.strict_repo and errors:
        return ["incomplete stray file scan"]
    return errors


def warning_messages(warnings: list[Problem], channel: Channel | None) -> Iterator[str]:
    count = sum(w.category == "empty_entities" for w in warnings) if channel else 0
    emitted = False
    for warning in warnings:
        if count < 2 or warning.category != "empty_entities":
            yield warning.message
        elif not emitted:
            example = _escape_controls(warning.path.name)
            flag = "CLI --all-warnings" if channel == "mcp" else "--all-warnings"
            yield f"entities is empty in {count} files (e.g. {example}). Use {flag}."
            emitted = True


def unattributed_trailer(
    notes: dict[str, str], channel: Channel, session_id: str | None
) -> list[str]:
    """The channel's unattributed note, left out when a session id was passed or the saved mode is
    daily; an unreadable mode keeps it (contracts/output.md, "One composed result")."""
    if session_id is not None:
        return []
    try:
        daily = effective_mode() == Mode.DAILY
    except ModeSettingError:
        daily = False
    return [] if daily else [notes[channel]]


@dataclass(frozen=True)
class RenderedResult:
    text: str  # exactly what `context_bytes` measures, and nothing else
    surfaced_anything: bool
    outcome: SearchOutcome
    role_hits: list[RoleHit] | None  # role search only
    n_searched: int  # the documents ranked: the store's published ones, or the scope's
    selection: Selection | None = None


def render_result(
    docs: list[Doc],
    query: str,
    role: str | None,
    scope: Scope | None = None,
    checkout: SessionCheckout | None = None,
    *, exact: bool = False, show_query_terms: bool = True,
) -> RenderedResult:
    """The ranked result for one query, before any store note. Its one I/O is `checkout`'s git
    lookup, made only when a shown record has an anchor to compare (contracts/provenance.md)."""
    if role is not None:
        outcome, role_map = search_with_role_sections(docs, query, scope, exact=exact)
    else:
        outcome = search(docs, query, scope, exact=exact)
    n_searched = outcome.n_searched
    lead = scope_line(scope, n_searched) if scope is not None else None
    if role is not None:
        selected = select_role_hits(outcome, role_map, role)
        role_hits, _ = selected
        text = render_role_search_results(
            outcome, role_map, role, lead, checkout,
            selected=selected, show_query_terms=show_query_terms,
        )
        return RenderedResult(text, bool(role_hits), outcome, role_hits, n_searched)

    surfaced = bool(outcome.hits or outcome.superseded_notes)
    selection = _selected(outcome)
    text = (
        render_search_results(
            outcome, docs, lead, checkout, selection=selection, show_query_terms=show_query_terms,
        )
        if surfaced else render_no_match(lead)
    )
    return RenderedResult(text, surfaced, outcome, None, n_searched, selection)


DRAFTS_NAMED_MAX = 5


def named_ids(docs: list[Doc], limit: int) -> str:
    valid = [doc.id for doc in docs if validate_doc_id(doc.id) is None]
    ids = ", ".join(valid[:limit])
    if len(valid) > limit:
        ids += f" +{len(valid) - limit} more"
    if invalid := len(docs) - len(valid):
        ids += f" ({invalid} invalid ID(s) hidden, check id fields in sessions/)"
    return ids.strip()


def drafts_note(drafts: list[Doc]) -> str:
    ids = named_ids(drafts, DRAFTS_NAMED_MAX)
    if all(validate_doc_id(d.id) for d in drafts):
        return f"unsaved drafts also match: {ids}"
    # one text on both channels: a search's result lines are the same on CLI and MCP (AC-09.4)
    return (
        f"unsaved drafts also match (not reviewed at save, not ranked, not citable): {ids} -- "
        "read one with `engmem read <id>` (MCP: engmem_read)"
    )


def _shared_id_note(shared: SharedId, scope: Scope | None) -> str:
    """Names the files stating one id; under a strict scope, only those the scope admits."""
    paths = shared.paths
    if not shared.identical:
        paths = tuple(doc.path for doc in link_documents(list(shared.docs), scope))
    names = ", ".join(_escape_controls(path.name) for path in paths)
    doc_id = _escape_controls(shared.doc_id)
    if shared.identical:
        return f"note: {doc_id} has identical copies ({names}) -- keep one"
    hidden = "" if len(paths) == len(shared.paths) else ", and a copy outside this scope"
    return (
        f"conflict: different files share the id {doc_id} ({names}{hidden}) -- none is ranked or "
        "citable; review them and keep one"
    )


def _unconfirmed_note(docs: list[Doc]) -> str:
    named = ", ".join(
        f"{_escape_controls(doc.id)} ({_escape_controls(repr(doc.unknown_status))})"
        for doc in docs[:DRAFTS_NAMED_MAX]
    )
    more = f" +{len(docs) - DRAFTS_NAMED_MAX} more" if len(docs) > DRAFTS_NAMED_MAX else ""
    return (
        f"status not confirmed (not ranked, not citable): {named}{more} -- "
        "read the record and correct its status"
    )


def withheld_notes(
    loaded: LoadResult, query: str, scope: Scope | None, rendered: RenderedResult,
    *, exact: bool, name_drafts: bool,
) -> list[str]:
    """One line per record this query concerns whose id or status leaves nothing current to rank
    (contracts/output.md, "Records without a winner")."""
    conflicts = [shared for shared in loaded.shared_ids if not shared.identical]
    unconfirmed = [doc for doc in loaded.docs if doc.status == UNCONFIRMED]
    withheld = unconfirmed + [
        doc for shared in conflicts for doc in shared.docs if name_drafts or doc.status != "draft"
    ]
    found = matching_withheld(
        withheld, loaded.docs, query, scope, rendered.outcome, exact=exact
    ) if withheld else []
    matched = {doc.id for doc in found}
    strict = scope is not None and scope.strict_repo
    # a redirect that ends at a conflicting id would otherwise read as a missing successor
    ends = {
        (note.onward[-1] if note.onward else note.successor or note.doc).superseded_by
        for note in rendered.outcome.superseded_notes
    } if not strict else set()
    shown = {doc.id for doc in _shown_docs(loaded.docs, rendered)}
    notes = [
        _shared_id_note(shared, scope) for shared in loaded.shared_ids
        if shared.doc_id in (shown if shared.identical else matched | ends)
    ]
    named = [doc for doc in unconfirmed if doc.id in matched]
    return notes + ([_unconfirmed_note(named)] if named else [])


def _state_notes(docs: list[Doc], rendered: RenderedResult, *, name_drafts: bool) -> list[str]:
    scope = rendered.outcome.strict_scope
    visible = None if scope is None else {doc.id for doc in link_documents(docs, scope)}
    shown = _shown_docs(docs, rendered)
    ids = {doc.id for doc in shown}
    if rendered.selection is not None:
        ids.update(surfaced_ids(rendered.outcome, selection=rendered.selection))
    notes = unfinished_notes(docs, ids, visible=visible, name_drafts=name_drafts)
    for doc in shown:
        notes += decisions_note(doc, name_successors=scope is None)
    return notes


def stray_note(count: int) -> str:
    return (
        f"({count} markdown file(s) sit outside the searched set — only "
        f"sessions/*.md is read, not the store root and not subdirectories. "
        f"They may hold the answer.)"
    )


def _related_paths_shown(doc: Doc, by_id: dict[str, Doc], strict: bool) -> list[str]:
    """The ids a hit block's `related:` line gives a path for, which `/engmem` loads next."""
    shown: list[str] = []
    for related_id in related_ids(doc, by_id, strict)[:RELATED_MAX]:
        related = by_id.get(related_id)
        if related is not None and related.status == "superseded":
            related = by_id.get(related.superseded_by or "")
        if related is not None:
            shown.append(related.id)
    return shown


def _shown_docs(docs: list[Doc], rendered: RenderedResult) -> list[Doc]:
    """The documents whose text this result showed or gave a path for, in render order: never a
    draft, a superseded note a redirect line only names, or a near-duplicate it hides."""
    scope = rendered.outcome.strict_scope
    by_id = {doc.id: doc for doc in link_documents(docs, scope)}
    if rendered.role_hits is not None:
        ids = [role_hit.doc.id for role_hit in rendered.role_hits]
    else:
        ids = []
        assert rendered.selection is not None
        older = older_ids(rendered.selection)
        for doc_id in surfaced_ids(rendered.outcome, selection=rendered.selection):
            if doc_id in older:
                continue
            ids.append(doc_id)
            doc = by_id.get(doc_id)
            if doc is not None and doc.status == "active":
                ids += _related_paths_shown(doc, by_id, scope is not None)
    unique = list(dict.fromkeys(ids))
    return [
        by_id[i] for i in unique
        if i in by_id and by_id[i].status not in ("draft", "superseded", UNCONFIRMED)
    ]


@dataclass(frozen=True)
class _Gap:
    """A record this search could not write, and the note naming it on its own."""

    record: str
    error: Exception
    note: str
    ids: tuple[str, ...] = ()


_RECORD_ORDER = ("telemetry", "cost", "versions")
# a sharing violation: another process holds the file open, not a store refusing writes
_WINDOWS_FILE_IN_USE = (32, 33)


def _not_writable(error: Exception) -> bool:
    if getattr(error, "winerror", None) in _WINDOWS_FILE_IN_USE:
        return False
    return isinstance(error, PermissionError) or (
        isinstance(error, OSError) and error.errno == errno.EROFS
    )


def _retain_shown(store: Path, shown: list[Doc]) -> tuple[list[str], list[_Gap]]:
    """Each shown document's `<id>@<version>`, retained under `versions/` first, and one gap per
    distinct cause naming every document it hit."""
    references: list[str] = []
    failures: dict[str, tuple[Exception, list[str]]] = {}
    for doc in shown:
        try:
            references.append(f"{doc.id}{VERSION_SEPARATOR}{retain(store, doc)}")
        except (RetentionError, OSError) as exc:
            failures.setdefault(str(exc), (exc, []))[1].append(repr(doc.id))
    gaps = [
        _Gap(
            "versions",
            exc,
            f"note: version of {', '.join(ids)} not retained ({cause}) — a quote from "
            f"{'them' if len(ids) > 1 else 'it'} can only be checked against the current text",
            tuple(ids),
        )
        for cause, (exc, ids) in failures.items()
    ]
    return references, gaps


def _cite_line(references: list[str]) -> list[str]:
    return ["cite as (Reuse Log prior-doc): " + ", ".join(references)] if references else []


def cite_lines(store: Path, shown: list[Doc]) -> list[str]:
    """The `<id>@<version>` a Reuse Log row cites each shown document by, each one retained under
    `versions/` first (US-13; contracts/gate1.md, "Versioned citations")."""
    references, gaps = _retain_shown(store, shown)
    return _cite_line(references) + [gap.note for gap in gaps]


def _unwritable_note(gaps: list[_Gap]) -> str | None:
    """One line for every record the store refused, when it refused more than one
    (contracts/output.md, "One note for an unwritable store")."""
    refused = [gap for gap in gaps if _not_writable(gap.error)]
    records = [record for record in _RECORD_ORDER if any(gap.record == record for gap in refused)]
    if len(records) < 2:
        return None
    ids = list(dict.fromkeys(i for gap in refused for i in gap.ids))
    names = [
        f"versions of {', '.join(ids)}" if record == "versions" else record for record in records
    ]
    quote = (
        f", so a quote from {'them' if len(ids) > 1 else 'it'} can only be checked against the "
        "current text"
        if ids
        else ""
    )
    return (
        f"note: the store refused writing — {', '.join(names[:-1])} and {names[-1]} were not "
        f"recorded{quote} ({refused[0].error})"
    )


def compose(
    store: Path,
    loaded: LoadResult,
    strays: list[Path],
    stray_scan_errors: list[str],
    query: str,
    role: str | None,
    session_id: str | None,
    channel: Channel,
    scope: Scope | None = None,
    retain_versions: bool = True,
    record_cost: bool = True,
    name_drafts: bool = True,
    *, exact: bool = False,
) -> str:
    """Compose the search response for either channel and log only checked, clean input."""
    scope_finding = scope.repo_finding if scope else None
    finding = scope_finding or sensitive.check(query=query, session_id=session_id)
    before: list[str] = []
    # "found nothing" and "could not look" must never read the same, on either channel
    if loaded.scan_error is not None:
        before.append(f"error: {loaded.scan_error.message}")
    elif not loaded.docs and not loaded.errors:
        cache.prune_orphans([], directory=store / "sessions")
    before += [f"warning: {scan_error}" for scan_error in stray_scan_errors]

    # a new lookup per search: an MCP server outlives a checkout's HEAD moving
    rendered = render_result(
        loaded.docs, query, role, scope, SessionCheckout(),
        exact=exact, show_query_terms=finding is None,
    )
    before.append(rendered.text)
    failed = [p for p in loaded.errors if p.category != "conflict"]
    if failed:
        names = ""
        if name_drafts and not (scope and scope.strict_repo):
            names = " (" + _escape_controls(", ".join([p.path.name for p in failed[:3]])) + ")"
        before.append(
            f"warning: incomplete results, {len(failed)} document(s) could not be loaded{names}"
        )
    before += withheld_notes(loaded, query, scope, rendered, exact=exact, name_drafts=name_drafts)
    before += _state_notes(loaded.docs, rendered, name_drafts=name_drafts)
    # store housekeeping, deliberately outside `rendered.text` and so outside `context_bytes`
    if not rendered.surfaced_anything and strays:
        before.append(stray_note(len(strays)))
    gaps: list[_Gap] = []
    if retain_versions:
        references, gaps = _retain_shown(store, _shown_docs(loaded.docs, rendered))
        before += _cite_line(references)
    after: list[str] = []
    drafts = (
        matching_drafts(loaded.docs, query, scope, exclude=session_id, published=rendered.outcome, exact=exact)
        if name_drafts
        else []
    )
    if drafts:
        after.append(drafts_note(drafts))
    after.append(render_scoreboard(loaded.docs, failed=loaded.n_failed))

    if finding:
        return _assemble(before, after, gaps, [f"warning: {finding.warning}"])

    telemetry_path = store / "telemetry.jsonl"
    context_bytes = len(rendered.text.encode("utf-8"))
    scope_record = scope_row(scope, rendered.n_searched)
    if role is not None:
        telemetry_error = log_role_search(
            telemetry_path, query=query, role=role, n_docs=len(loaded.docs),
            role_hits=rendered.role_hits, session_id=session_id, channel=channel,
            context_bytes=context_bytes, scope=scope_record, exact=exact,
        )
    else:
        telemetry_error = log_search(
            telemetry_path, query=query, n_docs=len(loaded.docs), outcome=rendered.outcome,
            selection=rendered.selection,
            session_id=session_id, channel=channel, context_bytes=context_bytes,
            scope=scope_record, exact=exact,
        )
    # the search itself succeeded: report the gap in the result rather than lose the result
    if telemetry_error is not None:
        gaps.append(_Gap(
            "telemetry", telemetry_error, f"note: telemetry not recorded ({telemetry_error})"
        ))
    trailer = unattributed_trailer(_UNATTRIBUTED_NOTES, channel, session_id)
    if record_cost:
        # the delivery is the whole text sent, so it is measured last, without only this note
        cost_error = record_delivery(
            store, op=OP_SEARCH, session_id=session_id, channel=channel,
            byte_count=len(_assemble(before, after, gaps, trailer).encode("utf-8")),
        )
        if cost_error is not None:
            gaps.append(_Gap("cost", cost_error, f"note: cost not recorded ({cost_error})"))
    return _assemble(before, after, gaps, trailer)


def _assemble(before: list[str], after: list[str], gaps: list[_Gap], trailer: list[str]) -> str:
    """Each gap's own note where it always stood, unless an unwritable store folds them into one."""
    folded = _unwritable_note(gaps)
    own = [gap for gap in gaps if folded is None or not _not_writable(gap.error)]
    versions = [gap.note for gap in own if gap.record == "versions"]
    records = [gap.note for gap in own if gap.record != "versions"]
    notes = ([folded] if folded else []) + records
    return "\n".join(before + versions + after + notes + trailer)
