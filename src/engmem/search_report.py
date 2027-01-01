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
    Ranked,
    RoleHit,
    _escape_controls,
    render_no_match,
    render_ranked,
    render_ranked_role,
    render_scoreboard,
    scope_line,
    select_role_hits,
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
from engmem.spine import (
    STRAY_UNEXAMINED,
    STRAY_UNLISTED,
    UNCONFIRMED,
    Doc,
    LoadResult,
    Problem,
    SharedId,
    validate_doc_id,
)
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


_DRAFT_LABEL = "an unpublished draft"


def _draft_copies_message(shared: SharedId) -> str:
    published = [_escape_controls(d.path.name) for d in shared.docs if d.status != "draft"]
    hidden = len(shared.paths) - len(published)
    if not published:
        return f"duplicate id in {hidden} {'identical ' if shared.identical else ''}unpublished copies"
    label = "an unpublished copy" if hidden == 1 else f"{hidden} unpublished copies"
    return f"duplicate id {shared.doc_id!r} in {' and '.join([*published, label])}"


def conceal_drafts(shown: LoadResult, scope: Scope | None) -> LoadResult:
    """`search_diagnostics`' result for a read-only server: no line names a loaded draft or a
    draft sharing its id with another file."""
    groups = {s.doc_id: s for s in shown.shared_ids if any(d.status == "draft" for d in s.docs)}
    drafts = {doc.path for doc in shown.docs if doc.status == "draft"}
    errors = shown.errors
    # a strict scope has already made every load error generic
    if scope is None or not scope.strict_repo:
        errors = [
            replace(p, message=_draft_copies_message(groups[p.doc_id]))
            if p.category == "conflict" and p.doc_id in groups else p
            for p in errors
        ]
    warnings = []
    for problem in shown.warnings:
        if problem.path in drafts:
            if problem.category == "identical_copies":
                message = _draft_copies_message(groups[problem.doc_id])
            else:
                empty = problem.category == "empty_entities"
                message = f"{_DRAFT_LABEL}: {'entities is empty' if empty else 'document warning'}"
            # the summary of empty entities takes its example from the path
            problem = replace(problem, path=Path(_DRAFT_LABEL), message=message)
        warnings.append(problem)
    return replace(shown, errors=errors, warnings=warnings)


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
    selection: Ranked
    outcome: SearchOutcome
    role_hits: list[RoleHit] | None
    n_searched: int

    @property
    def text(self) -> str:
        return self.selection.text


def render_result(
    docs: list[Doc],
    query: str,
    role: str | None,
    scope: Scope | None = None,
    checkout: SessionCheckout | None = None,
    *, exact: bool = False, show_query_terms: bool = True, name_drafts: bool = True,
) -> RenderedResult:
    """The ranked result for one query, before any store note. Its one I/O is `checkout`'s git
    lookup, made only when a shown record has an anchor to compare (contracts/provenance.md)."""
    if role is not None:
        outcome, role_map = search_with_role_sections(docs, query, scope, exact=exact)
    else:
        outcome = search(docs, query, scope, exact=exact)
    n_searched = outcome.n_searched
    lead = scope_line(scope, n_searched) if scope is not None else None
    role_hits = None
    if role is not None:
        selected = select_role_hits(outcome, role_map, role)
        role_hits, _ = selected
        ranked = render_ranked_role(
            selected, role, lead, checkout, n_matches=len(outcome.hits),
            strict_scope=outcome.strict_scope, show_query_terms=show_query_terms,
        )
    elif outcome.hits or outcome.superseded_notes:
        ranked = render_ranked(
            outcome, docs, lead, checkout, show_query_terms=show_query_terms, name_drafts=name_drafts,
        )
    else:
        ranked = Ranked(render_no_match(lead))
    return RenderedResult(ranked, outcome, role_hits, n_searched)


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


def _shared_id_note(shared: SharedId, scope: Scope | None, *, name_drafts: bool) -> str | None:
    """Names the files stating one id; under a strict scope, only those the scope admits, and
    without `name_drafts` no draft. None when that leaves no file to name."""
    doc_id = _escape_controls(shared.doc_id)
    if shared.identical:
        names = ", ".join(_escape_controls(path.name) for path in shared.paths)
        return f"note: {doc_id} has identical copies ({names}) -- keep one"
    admitted = link_documents(list(shared.docs), scope)
    named = [doc for doc in admitted if name_drafts or doc.status != "draft"]
    if not named:
        return None
    names = ", ".join(_escape_controls(doc.path.name) for doc in named)
    hidden = ", and an unpublished copy" if len(named) < len(admitted) else ""
    if len(admitted) < len(shared.docs):
        hidden += ", and a copy outside this scope"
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
    # a redirect that ends at a conflicting id would otherwise read as a missing successor; only
    # a superseded record passes the redirect on, so no other record's link counts
    lasts = [
        note.onward[-1] if note.onward else note.successor or note.doc
        for note in rendered.selection.redirects
    ] if not strict else []
    ends = {doc.superseded_by for doc in lasts if doc.status == "superseded"}
    shown = {doc.id for doc in rendered.selection.citable}
    notes = [
        note for shared in loaded.shared_ids
        if shared.doc_id in (shown if shared.identical else matched | ends)
        and (note := _shared_id_note(shared, scope, name_drafts=name_drafts))
    ]
    named = [doc for doc in unconfirmed if doc.id in matched]
    return notes + ([_unconfirmed_note(named)] if named else [])


def _state_notes(loaded: LoadResult, rendered: RenderedResult, *, name_drafts: bool) -> list[str]:
    scope = rendered.outcome.strict_scope
    shown = rendered.selection.citable
    ids = {doc.id for doc in shown}
    ids.update(rendered.selection.surfaced)
    notes = unfinished_notes(loaded, ids, scope=scope, name_drafts=name_drafts)
    for doc in shown:
        notes += decisions_note(doc, name_successors=scope is None)
    return notes


def stray_note(count: int) -> str:
    return (
        f"({count} markdown file(s) sit outside the searched set — only "
        f"sessions/*.md is read, not the store root and not subdirectories. "
        f"They may hold the answer.)"
    )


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


MAX_EXTRA_BYTES = 4224
_FIXED_BYTES = 320
_SCAN_BYTES = 256
_INTEGRITY_BYTES = 1152
_CITATION_BYTES = 1024
_WRITE_BYTES = 512
_DRAFT_BYTES = 320
_DIAGNOSTIC_BYTES = MAX_EXTRA_BYTES - (
    _FIXED_BYTES + _SCAN_BYTES + _INTEGRITY_BYTES + _CITATION_BYTES + _WRITE_BYTES + _DRAFT_BYTES
)
_CITE_PREFIX = "cite as (Reuse Log prior-doc): "
_READ_MORE = "Narrow the search or use `engmem read <id>` (MCP: engmem_read)."


def _fit_count(sizes: list[int], budget: int, overflow: str) -> int:
    size = sum(sizes)
    if size <= budget:
        return len(sizes)
    size += len(overflow.encode()) + 1
    end = len(sizes)
    while end and size > budget:
        end -= 1
        size -= sizes[end]
    return end


def _bounded(lines: list[str], budget: int, overflow: str) -> list[str]:
    """Keep whole lines, counting the newline each adds to the response."""
    end = _fit_count([len(line.encode()) + 1 for line in lines], budget, overflow)
    return lines if end == len(lines) else [*lines[:end], overflow]


def _omitted_strays(errors: list[str]) -> str:
    """The overflow line for a stray scan: what failed, without the paths that did not fit."""
    causes = [
        cause for cause in (STRAY_UNLISTED, STRAY_UNEXAMINED)
        if any(error.startswith(cause) for error in errors)
    ]
    named = ", ".join(causes) or "incomplete stray scan"
    return f"warning: {named}, details omitted. Check store access and retry."


def _scan_notes(problems: list[str], scan_errors: list[str]) -> list[str]:
    """An unlistable store must not crowd out the stray scan's own cause, so that is reserved."""
    strays = [f"warning: {error}" for error in scan_errors]
    omitted = _omitted_strays(scan_errors)
    reserved = min(sum(len(line.encode()) + 1 for line in strays), len(omitted.encode()) + 1)
    lines = _bounded(
        problems, _SCAN_BYTES - reserved,
        "error: document count unknown, not zero. Check sessions/ access and retry.",
    )
    used = sum(len(line.encode()) + 1 for line in lines)
    return lines + _bounded(strays, _SCAN_BYTES - used, omitted)


def _cite_line(references: list[str]) -> list[str]:
    return [_CITE_PREFIX + ", ".join(references)] if references else []


def _search_citations(store: Path, shown: list[Doc]) -> tuple[list[str], list[_Gap]]:
    """Reserve space for complete references before retaining any bytes."""
    note = "note: further versions omitted and not retained. " + _READ_MORE
    sizes = [len(f"{doc.id}{VERSION_SEPARATOR}{doc.source_version}, ".encode()) for doc in shown]
    budget = _CITATION_BYTES - len(_CITE_PREFIX.encode()) - 1 + len(", ")
    end = _fit_count(sizes, budget, note)
    references, gaps = _retain_shown(store, shown[:end])
    return _cite_line(references) + ([note] if end < len(shown) else []), gaps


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
    before = _scan_notes(before, stray_scan_errors)

    # a new lookup per search: an MCP server outlives a checkout's HEAD moving
    rendered = render_result(
        loaded.docs, query, role, scope, SessionCheckout(),
        exact=exact, show_query_terms=finding is None, name_drafts=name_drafts,
    )
    before.append(rendered.text)
    if rendered.selection.trimmed:
        before.append(
            _READ_MORE if retain_versions else "Narrow the query or search by full ID with engmem_search."
        )
    diagnostics = []
    omitted = (
        "warning: incomplete results, diagnostics omitted. "
        "Narrow the search or use CLI --all-warnings for load warnings."
    )
    failed = [p for p in loaded.errors if p.category != "conflict"]
    if failed:
        names = ""
        if name_drafts and not (scope and scope.strict_repo):
            names = " (" + _escape_controls(", ".join([p.path.name for p in failed[:3]])) + ")"
        warning = f"warning: incomplete results, {len(failed)} document(s) could not be loaded"
        if len((warning + names + omitted).encode()) + 2 > _DIAGNOSTIC_BYTES:
            names = ""
        diagnostics.append(warning + names)
    diagnostics += withheld_notes(loaded, query, scope, rendered, exact=exact, name_drafts=name_drafts)
    if not rendered.selection.surfaced and strays:
        diagnostics.append(stray_note(len(strays)))
    before += _bounded(diagnostics, _DIAGNOSTIC_BYTES, omitted)
    before += _bounded(
        _state_notes(loaded, rendered, name_drafts=name_drafts), _INTEGRITY_BYTES,
        "warning: integrity details omitted. Current status unconfirmed. Run `engmem doctor --integrity`.",
    )
    gaps: list[_Gap] = []
    if retain_versions:
        citations, gaps = _search_citations(store, rendered.selection.citable)
        before += citations
    after: list[str] = []
    drafts = (
        matching_drafts(loaded.docs, query, scope, exclude=session_id, published=rendered.outcome, exact=exact)
        if name_drafts
        else []
    )
    if drafts:
        after += _bounded(
            [drafts_note(drafts)], _DRAFT_BYTES,
            "unsaved drafts also match: IDs omitted. Narrow the search.",
        )
    after.append(render_scoreboard(loaded.docs, failed=loaded.n_failed))

    if finding:
        return _assemble(before, after, gaps, [f"warning: {finding.warning}"])

    telemetry_path = store / "telemetry.jsonl"
    context_bytes = len(rendered.text.encode("utf-8"))
    scope_record = scope_row(scope, rendered.n_searched)
    if role is not None:
        assert rendered.role_hits is not None
        telemetry_error = log_role_search(
            telemetry_path, query=query, role=role, n_docs=len(loaded.docs),
            role_hits=rendered.role_hits, selection=rendered.selection,
            session_id=session_id, channel=channel,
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
    if sum(len(line.encode()) + 1 for line in versions + notes) > _WRITE_BYTES:
        failed = ", ".join(r for r in _RECORD_ORDER if any(g.record == r for g in gaps))
        versions = []
        notes = [f"warning: {failed} not fully recorded, details omitted. Check store access and retry."]
    return "\n".join(before + versions + after + notes + trailer)
