"""Renders search results, the scoreboard, telemetry summaries and backfill proposals."""

from __future__ import annotations

import datetime
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from engmem.provenance import (
    COMMIT_DISPLAY_CHARS,
    CoveredCheck,
    CoveredState,
    RepoSnapshot,
    SessionCheckout,
    SnapshotState,
    snapshots,
)
from engmem.scoring import (
    SHORT_WORD_MAX_CHARS,
    Hit,
    Scope,
    SearchOutcome,
    SectionHit,
    Strength,
    SupersededNote,
    link_documents,
    repo_key,
)
from engmem.sections import Section, split_sections
from engmem.spine import UNCONFIRMED, Doc, is_commit_id, linked_repos

if TYPE_CHECKING:
    from engmem.telemetry import ChannelTotals, TelemetrySummary
    from engmem.backfill import BackfillProposal

# 4 KB, not the old 2 KB: sized to also hold section locators, not just
# spine-field hits — ~1000 tokens against a 200K context window
MAX_OUTPUT_BYTES = 4096
TOP_N = 3
ROLE_TOP_N = TOP_N  # role-filtered search shows the same "top matches" cap
PRIMER_MAX_LINES = 2
PRIMER_MAX_CHARS = 240
RELATED_MAX = 3
OLDER_NAMED_MAX = 3
SCOREBOARD_RESERVE = 128
TRIM_MARKER = "[output trimmed to fit 4 KB]"
WEAK_TAG = "  [weak candidate]"
NO_RELIABLE_MATCH = "prior context: no reliable match — only weak candidates below"
SECTION_DISPLAY_MAX = 3  # sections named per hit; mirrors TOP_N's reasoning
SECTION_SNIPPET_MAX_CHARS = 140
SHOWN_BELOW = "(shown below)"
# the scope's names are typed by the caller; a miss is never trimmed, so its lead line must be
# short: each name is cut to the first cap, and the names listed stop at the second
SCOPE_NAME_DISPLAY_MAX = 120
SCOPE_NAMES_DISPLAY_MAX = 240
# a commit is shown to provenance.COMMIT_DISPLAY_CHARS; an anchor that is not one, to this cap
ANCHOR_DISPLAY_MAX = 40
# changed covered files named per repository, and each one's length, cut from the front
COVERED_DISPLAY_MAX = 3
COVERED_PATH_DISPLAY_MAX = 60

# a primer heading spelled in words the canonical alias table does not carry, e.g. the
# unhyphenated "Cold Start Primer"; every listed spelling arrives as `canonical == "primer"`
_PRIMER_PHRASE_RE = re.compile(r"\bcold[- ]start[- ]primer\b", re.IGNORECASE)
_SENTENCE_RE = re.compile(r"^.*?[.!?](?=\s|$)")

# every character a renderer or a terminal treats as more than one glyph: the C0 and C1
# ranges, DEL, and the Unicode line/paragraph separators
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


def _escape_control_char(match: re.Match[str]) -> str:
    char = match.group(0)
    if char == "\n":
        return "\\n"
    code = ord(char)
    return f"\\x{code:02x}" if code <= 0xFF else f"\\u{code:04x}"


def _escape_controls(value: object) -> str:
    # a control character in a path, an id or a body snippet reaches the agent's context and
    # the user's terminal verbatim: a line break forges a second "### " header (D2) and ESC
    # drives the terminal. Escape rather than strip, so tampering stays visible
    text = str(value).replace("\r\n", "\n")
    return _CONTROL_RE.sub(_escape_control_char, text)


def _primer_section(doc: Doc) -> Section | None:
    # sections.py owns "which heading is the primer": one parser for the alias table, for
    # fenced code samples that merely quote a heading, and for setext headings
    for section in split_sections(doc.body):
        if section.canonical == "primer" or _PRIMER_PHRASE_RE.search(section.heading):
            return section
    return None


def _primer_excerpt(doc: Doc, *, replacement: bool = False) -> str:
    section = _primer_section(doc)
    if replacement and section is None:
        section = next((s for s in split_sections(doc.body) if s.canonical == "decisions"), None)
    if section is None:
        return ""
    lines: list[str] = []
    for raw in section.body.splitlines():
        line = raw.strip()
        # a subheading ends the lead-in — and a rendered line starting with "### " is
        # indistinguishable from a hit header, which is the forgery D2 is about
        if line.startswith("#"):
            break
        if line:
            lines.append(line)
        if len(lines) == PRIMER_MAX_LINES:
            break
    excerpt = " ".join(lines)
    if len(excerpt) > PRIMER_MAX_CHARS:
        excerpt = excerpt[: PRIMER_MAX_CHARS - 1].rsplit(" ", 1)[0] + "…"
    return excerpt


def _section_snippet(section: Section) -> str:
    # heading or first sentence, capped: lets the agent judge relevance without opening the section
    text = " ".join(section.body.split())
    if not text:
        return section.heading
    match = _SENTENCE_RE.match(text)
    snippet = match.group(0) if match else text
    if len(snippet) > SECTION_SNIPPET_MAX_CHARS:
        snippet = snippet[: SECTION_SNIPPET_MAX_CHARS - 1].rsplit(" ", 1)[0] + "…"
    return snippet


def _opens_with(primer: str, snippet: str) -> bool:
    """The primer excerpt already opens with the snippet's whole text."""
    text = snippet.removesuffix("…")
    return bool(text) and " ".join(primer.split()).startswith(text)


def _primer_for(doc: Doc, section_hit: SectionHit, primer: str) -> str:
    """`primer` for the primer section's own line, and nothing for any other section."""
    own = _primer_section(doc)
    return primer if own is not None and own.locator == section_hit.section.locator else ""


def _section_line(section_hit: SectionHit, primer: str = "") -> str:
    section = section_hit.section
    size_kb = section.size_bytes / 1024
    locator = _escape_controls(section.locator)
    snippet = _section_snippet(section)
    shown = SHOWN_BELOW if _opens_with(primer, snippet) else _escape_controls(snippet)
    return f"  {locator}   {size_kb:.1f} KB   {shown}"


def _related_part(
    safe_rid: str, notes: list[str], target: Doc, doc: Doc, name_drafts: bool
) -> str:
    """`id (notes, path)`, without the path the block's own `path:` line already shows, or a
    draft's path unless `name_drafts`."""
    if target.path != doc.path and (name_drafts or target.status != "draft"):
        notes = [*notes, _escape_controls(target.path)]
    return f"{safe_rid} ({', '.join(notes)})" if notes else safe_rid


def successor_label(successor: Doc) -> tuple[str, str] | None:
    """The short note and the clause for a successor that is not a current record."""
    return {
        "draft": ("draft", "is still a draft"),
        UNCONFIRMED: ("status not confirmed", "status is not confirmed"),
        "superseded": ("itself superseded", "is itself superseded"),
    }.get(successor.status)


def related_ids(doc: Doc, by_id: dict[str, Doc], strict: bool) -> list[str]:
    if not strict:
        return doc.related
    return [key for key in doc.related if key in by_id]


def _related_line(
    doc: Doc, docs_by_id: dict[str, Doc], strict: bool = False, name_drafts: bool = True,
) -> tuple[str, tuple[Doc, ...]]:
    ids = related_ids(doc, docs_by_id, strict)
    if not ids:
        return "", ()
    parts = []
    paths = []
    for rid in ids[:RELATED_MAX]:
        related_doc = docs_by_id.get(rid)
        safe_rid = _escape_controls(rid)
        target = related_doc
        if related_doc is None:
            parts.append(f"{safe_rid} (not in store)")
        elif related_doc.status == "superseded":
            # the search redirects a superseded *hit* to its successor; a related edge
            # pointing at the same document must not quietly hand over its body instead
            target = successor = docs_by_id.get(related_doc.superseded_by)
            if successor is None:
                parts.append(f"{safe_rid} (superseded)")
            else:
                notes = [f"superseded by {_escape_controls(successor.id)}"]
                if label := successor_label(successor):
                    notes.append(label[0])
                parts.append(_related_part(safe_rid, notes, successor, doc, name_drafts))
        elif related_doc.status == "draft":
            parts.append(_related_part(safe_rid, ["draft"], related_doc, doc, name_drafts))
        elif related_doc.status == UNCONFIRMED:
            notes = ["status not confirmed"]
            parts.append(_related_part(safe_rid, notes, related_doc, doc, name_drafts))
        else:
            parts.append(_related_part(safe_rid, [], related_doc, doc, name_drafts))
        if target and target.status == "active" and target.path != doc.path:
            paths.append(target)
    if len(ids) > RELATED_MAX:
        parts.append(f"+{len(ids) - RELATED_MAX} more")
    return "related: " + ", ".join(parts), tuple(paths)


def _repos_line(doc: Doc, strict_scope: Scope | None = None) -> str:
    """Show every link as written (AC-09.2) unless strict search limits the visible links."""
    if doc.repos is None:
        return "repos: unreadable (see the load warning)"
    names = linked_repos(doc)
    if strict_scope is not None:
        names = [name for name in names if repo_key(name) in strict_scope.repo_keys]
    return "repos: " + (", ".join(_escape_controls(name) for name in names) or "none")


def _anchor_shown(anchor: str) -> str:
    if is_commit_id(anchor):
        return anchor.strip().casefold()[:COMMIT_DISPLAY_CHARS]
    shown = _escape_controls(anchor.strip())
    return shown if len(shown) <= ANCHOR_DISPLAY_MAX else shown[: ANCHOR_DISPLAY_MAX - 1] + "…"


def _repo_subject(snapshot: RepoSnapshot) -> str:
    subject = _escape_controls(snapshot.repo)
    return subject + (f" {_anchor_shown(snapshot.anchor)}" if snapshot.anchor else "")


def _snapshot_part(snapshot: RepoSnapshot, neighbours: tuple[RepoSnapshot, ...] = ()) -> str:
    """Says which commit matches which, and never that the text is true (AC-11.1);
    `neighbours` are repositories unknown for the same reason, named in the same part."""
    if snapshot.legacy:
        subject = "verified_at_commit"
        if snapshot.anchor:
            subject += f" {_anchor_shown(snapshot.anchor)}"
    elif not snapshot.repo:
        subject = "verified_at"
    else:
        subject = ", ".join(_repo_subject(each) for each in (snapshot, *neighbours))
    if snapshot.state is SnapshotState.MATCH:
        return f"{subject}: same commit as HEAD (local changes not checked)"
    if snapshot.state is SnapshotState.DIFFERS:
        current = (snapshot.current or "")[:COMMIT_DISPLAY_CHARS]
        return f"{subject}: HEAD is now {current}, {_covered_part(snapshot.covered)}"
    return f"{subject}: unknown, {_escape_controls(snapshot.reason)}"


def _covered_path_shown(path: str) -> str:
    shown = _escape_controls(path)
    if len(shown) <= COVERED_PATH_DISPLAY_MAX:
        return shown
    return "…" + shown[-(COVERED_PATH_DISPLAY_MAX - 1):]


def _covered_part(covered: CoveredCheck | None) -> str:
    """Whether the covered files changed between the two commits (US-12); a change asks for a
    review and never says the decision no longer holds."""
    if covered is None:
        return "re-check"
    if covered.state is CoveredState.UNCHANGED:
        return "covered files unchanged (local changes not checked)"
    if covered.state is CoveredState.UNKNOWN:
        return f"covered files not checked: {_escape_controls(covered.reason)}, re-check"
    named = [
        _covered_path_shown(change.path) + (" (deleted)" if change.deleted else "")
        for change in covered.changes[:COVERED_DISPLAY_MAX]
    ]
    more = len(covered.changes) - len(named)
    label = "covered file changed" if len(covered.changes) == 1 else "covered files changed"
    listed = ", ".join(named) + (f" and {more} more" if more else "")
    return f"{label}: {listed}, re-check"


def _snapshot_line(
    doc: Doc, checkout: SessionCheckout | None, strict_scope: Scope | None = None,
) -> str:
    """A part per repository or per run of neighbours unknown for one reason (AC-11.4); nothing
    for a record that names no repository and carries no anchor."""
    groups: list[list[RepoSnapshot]] = []
    for snapshot in snapshots(doc, checkout):
        if strict_scope is not None:
            if repo_key(snapshot.repo) not in strict_scope.repo_keys:
                continue
            if snapshot.state is SnapshotState.UNKNOWN:
                anchor = snapshot.anchor
                if not anchor or not is_commit_id(anchor):
                    anchor = None
                snapshot = replace(snapshot, anchor=anchor, reason="verification unavailable")
            if snapshot.covered and snapshot.covered.state is CoveredState.UNKNOWN:
                covered = replace(snapshot.covered, reason="verification unavailable")
                snapshot = replace(snapshot, covered=covered)
        if groups and _unknown_alike(groups[-1][0], snapshot):
            groups[-1].append(snapshot)
        else:
            groups.append([snapshot])
    parts = [_snapshot_part(first, tuple(rest)) for first, *rest in groups]
    return "snapshot: " + " | ".join(parts) if parts else ""


def _unknown_alike(first: RepoSnapshot, snapshot: RepoSnapshot) -> bool:
    """Two named repositories, both unknown for one reason: the reason is printed once."""
    named = bool(first.repo and snapshot.repo)
    return named and first.reason is not None and first.reason == snapshot.reason


def _scope_name(name: str) -> str:
    shown = _escape_controls(name)
    if len(shown) > SCOPE_NAME_DISPLAY_MAX:
        shown = shown[: SCOPE_NAME_DISPLAY_MAX - 1] + "…"
    return shown


def _scope_names(names: tuple[str, ...]) -> str:
    """The chosen names that fit `SCOPE_NAMES_DISPLAY_MAX`, the first always, then a count."""
    shown = [_scope_name(names[0])]
    width = len(shown[0])
    for name in names[1:]:
        display = _scope_name(name)
        if width + len(", ") + len(display) > SCOPE_NAMES_DISPLAY_MAX:
            break
        shown.append(display)
        width += len(", ") + len(display)
    rest = len(names) - len(shown)
    return ", ".join(shown) + (f" and {rest} more" if rest else "")


def scope_line(scope: Scope, n_searched: int) -> str:
    """The first line of a scoped result: a miss inside a scope is not a miss in the store."""
    if scope.unscoped:
        return f"scope: unscoped ({n_searched} document(s) linked to no repository searched)"
    if scope.all_repos:
        return (
            f"scope: all repositories ({n_searched} document(s) searched; the whole store, "
            f"records linked to no repository included)"
        )
    label = "repo" if len(scope.repos) == 1 else "repos"
    if scope.strict_repo:
        label = "strict " + label
    names = "[hidden]" if scope.repo_finding else _scope_names(scope.repos)
    return (
        f"scope: {label} {names} ({n_searched} linked document(s) "
        f"searched; records linked to no repository are left out)"
    )


def _with_snippets(block: str, hit: Hit) -> str:
    """`block` with each section line's own snippet in place of `(shown below)`."""
    primer = _primer_excerpt(hit.doc)
    shown = hit.section_hits[:SECTION_DISPLAY_MAX]
    own = {_section_line(h, _primer_for(hit.doc, h, primer)): _section_line(h) for h in shown}
    return "\n".join(own.get(line, line) for line in block.split("\n"))


@dataclass(frozen=True)
class _Block:
    text: str
    source: Hit | RoleHit | SupersededNote | Doc | None = None
    related: tuple[Doc, ...] = ()


@dataclass(frozen=True)
class Ranked:
    text: str
    surfaced: list[str] = field(default_factory=list)
    citable: list[Doc] = field(default_factory=list)
    redirects: list[SupersededNote] = field(default_factory=list)
    weak_only: bool = False
    trimmed: bool = False


def _partial_block(block: _Block, room: int) -> _Block | None:
    prefix = block.text.encode()[:room + 1].rpartition(b"\n")[0].decode()
    if not prefix:
        return None
    lines = prefix.split("\n")
    if isinstance(block.source, Hit) and lines[-1].startswith("  ") and any(
        line.endswith(SHOWN_BELOW) for line in lines
    ):
        restored = _with_snippets(prefix, block.source).encode()
        if len(restored) > room:
            restored = restored[:room + 1].rpartition(b"\n")[0]
        prefix = restored.decode()
    return _Block(prefix, block.source)


def _fit_blocks(blocks: Iterable[_Block], limit: int) -> tuple[list[_Block], bool]:
    kept: list[_Block] = []
    size = 0
    for block in blocks:
        size += len(block.text.encode()) + (2 if kept else 0)
        kept.append(block)
        if size > limit:
            break

    if size <= limit:
        return kept, False
    budget = limit - len(TRIM_MARKER.encode()) - 1
    while kept and size > budget:
        last = kept.pop()
        size -= len(last.text.encode())
        room = budget - size
        if room > 0 and (partial := _partial_block(last, room)):
            kept.append(partial)
            break
        size -= 2
    return kept, True


def _rendered(blocks: Iterable[_Block], footer: str = "") -> Ranked:
    ending = "\n\n" + footer if footer else ""
    limit = MAX_OUTPUT_BYTES - SCOREBOARD_RESERVE - len(ending.encode())
    kept, trimmed = _fit_blocks(blocks, limit)
    text = "\n\n".join(block.text for block in kept)
    if trimmed:
        text = (text + "\n" if text else "") + TRIM_MARKER
    ids = []
    citable: dict[str, Doc] = {}
    redirects = []
    weak = []
    for block in kept:
        source = block.source
        if source is None:
            continue
        if not isinstance(source, Doc):
            weak.append(source.weak)
        if isinstance(source, SupersededNote):
            redirects.append(source)
            for doc in (source.doc, source.successor, *source.onward):
                if doc is not None:
                    ids.append(doc.id)
            continue
        doc = source if isinstance(source, Doc) else source.doc
        ids.append(doc.id)
        if doc.status == "active":
            citable[doc.id] = doc
    for block in kept:
        for target in block.related:
            citable[target.id] = target
    return Ranked(
        text + ending, list(dict.fromkeys(ids)), list(citable.values()), redirects,
        weak_only=bool(weak) and all(weak), trimmed=trimmed,
    )


def _why_matched(hit) -> str:
    parts = [f"{field}={','.join(tokens)}" for field, tokens in hit.matched_fields.items()]
    return "; ".join(parts)


def _hit_block(
    doc: Doc,
    docs_by_id: dict[str, Doc],
    header: str,
    why: str = "",
    section_hits: list[SectionHit] | None = None,
    show_repos: bool = False,
    checkout: SessionCheckout | None = None,
    strength: Strength | None = None,
    strict_scope: Scope | None = None,
    replacement: bool = False,
    name_drafts: bool = True,
    *, source: Hit | None = None,
) -> _Block:
    lines = [header, f"path: {_escape_controls(doc.path)}"]
    if show_repos:
        lines.append(_repos_line(doc, strict_scope))
    snapshot = _snapshot_line(doc, checkout, strict_scope)
    if snapshot:
        lines.append(snapshot)
    if why:
        lines.append(f"matched: {why}")
    if strength is not None and strength.weak:
        lines.append(_weak_line(strength))
    primer = _primer_excerpt(doc, replacement=replacement)
    for section_hit in (section_hits or [])[:SECTION_DISPLAY_MAX]:
        lines.append(_section_line(section_hit, _primer_for(doc, section_hit, primer)))
    if primer:
        lines.append(_escape_controls(primer))
    related, paths = _related_line(doc, docs_by_id, strict_scope is not None, name_drafts)
    if related:
        lines.append(related)
    return _Block("\n".join(lines), source or doc, paths)


def _rank(hit_or_note) -> tuple[bool, float]:
    """The order `scoring` ranks by: reliable finds first, then by score."""
    return hit_or_note.weak, -hit_or_note.score


@dataclass(frozen=True)
class _Shown:
    """A hit as shown: the newest of its near-duplicates, in the place of the best-ranked one."""

    hit: Hit
    older: tuple[Doc, ...] = ()


def _subject(doc: Doc) -> tuple[str, frozenset[str], frozenset[str]] | None:
    """What makes active notes near-duplicates: one title, one set of entities, one set of
    linked repositories."""
    title = " ".join(doc.title.casefold().split())
    if not title or not doc.entities:
        return None
    entities = frozenset(" ".join(e.casefold().split()) for e in doc.entities)
    return title, entities, frozenset(repo_key(name) for name in linked_repos(doc))


def _near_duplicates(hits: list[Hit]) -> list[list[Hit]]:
    """Hits in rank order, those of one tier and subject gathered at the first one's place."""
    groups: dict[tuple, list[Hit]] = {}
    ordered: list[list[Hit]] = []
    for hit in hits:
        subject = _subject(hit.doc)
        if subject is None or hit.named:
            ordered.append([hit])
            continue
        key = (hit.weak, subject)
        if key not in groups:
            groups[key] = []
            ordered.append(groups[key])
        groups[key].append(hit)
    return ordered


Selection = tuple[list[_Shown], list[SupersededNote], int]


def _selected(outcome: SearchOutcome) -> Selection:
    """Top-N shown hits plus the superseded redirects outranking them, so the renderers cannot
    drift, and how many hits no shown group holds; a group's members are counted, named or not."""
    groups = _near_duplicates(outcome.hits)[:TOP_N]
    # a redirect applies only to a doc that would have WON a top-3 place
    cutoff = _rank(groups[-1][0]) if len(groups) == TOP_N else None
    notes = [n for n in outcome.superseded_notes if n.named or cutoff is None or _rank(n) < cutoff]
    shown = []
    for group in groups:
        newest = max(group, key=lambda hit: hit.doc.date)
        older = sorted(
            (hit.doc for hit in group if hit is not newest), key=lambda doc: doc.date, reverse=True
        )
        shown.append(_Shown(newest, tuple(older)))
    withheld = len(outcome.hits) - sum(len(group) for group in groups)
    return shown, notes, withheld


def only_weak_shown(selection: Selection) -> bool:
    """Something was shown, and every hit and redirect shown is a weak candidate (US-14)."""
    shown, notes, _ = selection
    items = [*(entry.hit for entry in shown), *notes]
    return bool(items) and all(item.weak for item in items)


def _older_line(older: tuple[Doc, ...]) -> str:
    named = ", ".join(
        f"{_escape_controls(doc.id)} ({doc.date.isoformat()})" for doc in older[:OLDER_NAMED_MAX]
    )
    rest = len(older) - OLDER_NAMED_MAX
    more = f" and {rest} more" if rest > 0 else ""
    return f"newest of {len(older) + 1} notes with this title and entities; older: {named}{more}"


def _weak_line(strength: Strength) -> str:
    """Why a hit is only a weak candidate, from the words it matched; never a likelihood."""
    if strength.word_forms:
        return f"weak candidate: word forms ({strength.word_forms}) — verify the meaning"
    if strength.partial:
        counted = ", ".join(map(_escape_controls, strength.counted))
        detail = f" ({counted})" if counted else ""
        return (
            f"weak candidate: partial compound name — {len(strength.counted)} of {strength.n_words} "
            f"query words counted{detail}. Verify the full name in the source."
        )
    covered = ", ".join(_escape_controls(word) for word in strength.covered)
    short = (
        f"; words of {SHORT_WORD_MAX_CHARS} characters or fewer count only as identifiers"
        if any(len(w) <= SHORT_WORD_MAX_CHARS for w in strength.covered)
        else ""
    )
    return (
        f"weak candidate: matched {len(strength.covered)} of {strength.n_words} query words "
        f"({covered}{short}) and no identifier — check it before relying on it"
    )


def surfaced_ids(outcome: SearchOutcome, *, selection: Ranked | None = None) -> list[str]:
    return (selection or render_ranked(outcome, [])).surfaced


def render_search_results(
    outcome: SearchOutcome, docs: list[Doc], scope_lead: str | None = None,
    checkout: SessionCheckout | None = None, **options,
) -> str:
    return render_ranked(outcome, docs, scope_lead, checkout, **options).text


def render_ranked(
    outcome: SearchOutcome, docs: list[Doc], scope_lead: str | None = None,
    checkout: SessionCheckout | None = None, *, show_query_terms: bool = True,
    name_drafts: bool = True,
) -> Ranked:
    selection = _selected(outcome)
    withheld = selection[2]
    footer = (
        f"({withheld} more document(s) matched below the top {TOP_N} — "
        f"narrow the query to see them.)"
        if withheld else ""
    )
    blocks = _blocks(
        selection, docs, outcome.strict_scope, scope_lead, checkout, show_query_terms, name_drafts,
    )
    return _rendered(blocks, footer)


def _blocks(
    selection: Selection, docs: list[Doc], strict_scope: Scope | None, scope_lead: str | None,
    checkout: SessionCheckout | None, show_query_terms: bool, name_drafts: bool,
) -> Iterator[_Block]:
    docs_by_id = {d.id: d for d in link_documents(docs, strict_scope)}
    show_repos = bool(scope_lead)
    shown, notes, _ = selection
    if only_weak_shown(selection):
        yield _Block(f"{scope_lead}\n{NO_RELIABLE_MATCH}" if scope_lead else NO_RELIABLE_MATCH)
    elif scope_lead:
        yield _Block(scope_lead)

    for entry in shown:
        hit = entry.hit
        tag = "  [ambiguous]" if hit.ambiguous else ""
        tag += WEAK_TAG if hit.weak else ""
        header = f"### {_escape_controls(hit.doc.id)} (score: {hit.score:.1f}){tag}"
        if entry.older:
            header += "\n" + _older_line(entry.older)
        yield _hit_block(
            hit.doc, docs_by_id, header, _why_matched(hit) if show_query_terms else "",
            hit.section_hits, show_repos, checkout,
            strength=hit.strength if show_query_terms else None, strict_scope=strict_scope,
            replacement=hit.named and bool(hit.doc.supersedes), name_drafts=name_drafts,
            source=hit,
        )

    rendered = {entry.hit.doc.id for entry in shown}
    newer = {doc.id: entry.hit.doc for entry in shown for doc in entry.older}
    for note in notes:
        # every redirect form below starts with this, so a weak one is marked whichever it is
        safe_id = _escape_controls(note.doc.id) + (WEAK_TAG if note.weak else "")
        if not note.doc.superseded_by:
            yield _Block(f"{safe_id}: superseded (no successor recorded)", note)
            continue
        if note.successor is None and strict_scope is not None:
            yield _Block(f"{safe_id}: superseded (successor unavailable)", note)
            continue
        # only past the guard above: an absent id must never render as the string "None",
        # which is what `_escape_controls(None)` gives
        safe_superseded_by = _escape_controls(note.doc.superseded_by)
        if note.successor is None:
            yield _Block(
                f"{safe_id}: superseded by {safe_superseded_by} "
                f"(successor not in store)", note,
            )
            continue
        # the whole chain, so the reader is sent to the current document and not to a stale one
        current = note.onward[-1] if note.onward else note.successor
        chain = " → ".join(_escape_controls(doc.id) for doc in (note.successor, *note.onward))
        if current.status == "superseded":
            next_id = current.superseded_by
            if note.loops:
                tail = f" (the chain loops back to {_escape_controls(next_id)})"
            elif not next_id:
                tail = " (itself superseded, no successor recorded)"
            elif strict_scope is not None:
                tail = " (itself superseded, successor unavailable)"
            else:
                tail = f" → {_escape_controls(next_id)} (successor not in store)"
            yield _Block(f"{safe_id}: superseded by {chain}{tail}", note)
            continue
        if current.status == "draft":
            # a draft is excluded from search results (data-model.md), and a redirect is
            # still a search result. Its id is named; the draft's own content is not
            yield _Block(f"{safe_id}: superseded by {chain} (successor is still a draft)", note)
            continue
        if current.status == UNCONFIRMED:
            yield _Block(f"{safe_id}: superseded by {chain} (successor status not confirmed)", note)
            continue
        if current.id in newer:
            newest = _escape_controls(newer[current.id].id)
            yield _Block(f"{safe_id}: superseded by {chain} (older than {newest})", note)
            continue
        yield _Block(f"{safe_id}: superseded by {chain}", note)
        # two redirects can end at one document: its block is shown once
        if current.id not in rendered:
            rendered.add(current.id)
            header = f"### {_escape_controls(current.id)} (successor)"
            yield _hit_block(
                current, docs_by_id, header, show_repos=show_repos, checkout=checkout,
                strict_scope=strict_scope, name_drafts=name_drafts,
            )


def render_scoreboard(docs: list[Doc], failed: int = 0) -> str:
    total = len(docs)
    drafts = sum(1 for d in docs if d.status == "draft")
    partial = sum(1 for d in docs if not d.spine_complete)
    notes = []
    if partial:
        notes.append(f"{partial} partial spine")
    if failed:
        notes.append(f"{failed} failed to load")
    count = f"{total} ({', '.join(notes)})" if notes else str(total)
    if not docs:
        return f"docs: {count} | drafts: {drafts} | last doc: never"
    # clamp negative "Nd ago" from a future-dated document (typo, tz skew, D13)
    days_ago = max(0, (datetime.date.today() - max(d.date for d in docs)).days)
    return f"docs: {count} | drafts: {drafts} | last doc: {days_ago}d ago"


def render_no_match(scope_lead: str | None = None) -> str:
    miss = "prior context: none found"
    return f"{scope_lead}\n{miss}" if scope_lead else miss


@dataclass
class RoleHit:
    doc: Doc
    score: float
    section: Section
    strength: Strength = field(default_factory=lambda: Strength(False, (), 0))
    ambiguous: bool = False

    @property
    def weak(self) -> bool:
        return self.strength.weak


def select_role_hits(
    outcome: SearchOutcome, role_map: dict[str, dict[str, Section]], role: str
) -> tuple[list[RoleHit], int]:
    """`(kept, n_with_role)`, where `n_with_role` counts past the cap so a withheld count can be
    reported."""
    kept: list[RoleHit] = []
    n_with_role = 0
    for hit in outcome.hits:
        section = role_map.get(hit.doc.id, {}).get(role)
        if section is None:
            continue
        n_with_role += 1
        if len(kept) < ROLE_TOP_N:
            kept.append(
                RoleHit(
                    doc=hit.doc, score=hit.score, section=section, strength=hit.strength,
                    ambiguous=hit.ambiguous,
                )
            )
    return kept, n_with_role


def _role_hit_block(
    role_hit: RoleHit,
    role: str,
    show_repos: bool = False,
    checkout: SessionCheckout | None = None,
    strict_scope: Scope | None = None,
    *, show_query_terms: bool = True,
) -> str:
    # tagged on the header itself so a lone block (after a 4 KB trim) still
    # can't be mistaken for an ordinary best-word-match result
    header = (
        f"### {_escape_controls(role_hit.doc.id)} (score: {role_hit.score:.1f})"
        f"  [role: {role}]"
        + ("  [ambiguous]" if role_hit.ambiguous else "")
        + (WEAK_TAG if role_hit.weak else "")
    )
    section_hit = SectionHit(section=role_hit.section, score=0.0, matched_tokens=[])
    lines = [header, f"path: {_escape_controls(role_hit.doc.path)}"]
    if show_repos:
        lines.append(_repos_line(role_hit.doc, strict_scope))
    snapshot = _snapshot_line(role_hit.doc, checkout, strict_scope)
    if snapshot:
        lines.append(snapshot)
    if show_query_terms and role_hit.weak:
        lines.append(_weak_line(role_hit.strength))
    lines.append(_section_line(section_hit))
    return "\n".join(lines)


def render_role_search_results(
    outcome: SearchOutcome, role_map: dict[str, dict[str, Section]], role: str,
    scope_lead: str | None = None, checkout: SessionCheckout | None = None,
    *, selected: tuple[list[RoleHit], int] | None = None, show_query_terms: bool = True,
) -> str:
    if selected is None:
        selected = select_role_hits(outcome, role_map, role)
    return render_ranked_role(
        selected, role, scope_lead, checkout, n_matches=len(outcome.hits),
        strict_scope=outcome.strict_scope, show_query_terms=show_query_terms,
    ).text


def render_ranked_role(
    selected: tuple[list[RoleHit], int], role: str,
    scope_lead: str | None = None, checkout: SessionCheckout | None = None,
    *, n_matches: int = 0, strict_scope: Scope | None = None, show_query_terms: bool = True,
) -> Ranked:
    """A `--role` result: "nothing matched" and "matched, but none has this role" stay distinct."""
    kept, n_with_role = selected
    lead = f"{scope_lead}\nrole: {role}" if scope_lead else f"role: {role}"
    show_repos = bool(scope_lead)

    if not kept:
        if not n_matches:
            return Ranked(f"{lead}\nprior context: none found — no document matched the query")
        return Ranked(
            f"{lead}\nprior context: none found — {n_matches} document(s) "
            f"matched the query, but none has a '{role}' section"
        )

    if all(rh.weak for rh in kept):
        lead += f"\n{NO_RELIABLE_MATCH}"
    blocks = [_Block(lead)] + [
        _Block(_role_hit_block(
            rh, role, show_repos, checkout, strict_scope, show_query_terms=show_query_terms,
        ), rh)
        for rh in kept
    ]
    withheld = n_with_role - len(kept)
    withheld_line = (
        f"({withheld} more document(s) have a '{role}' section but rank below the "
        f"top {ROLE_TOP_N} — narrow the query to see them.)"
        if withheld
        else ""
    )

    return _rendered(blocks, withheld_line)


def _telemetry_channel_line(bucket: "ChannelTotals", label: str | None = None) -> str:
    # the channel is read back from telemetry.jsonl, a file on disk like any other
    name = label or _escape_controls(bucket.channel)
    hit_rate = (bucket.hits / bucket.total * 100) if bucket.total else 0.0
    kb = bucket.context_bytes / 1024
    return (
        f"  {name:<10} {bucket.total:>5} row(s)   hit-rate {hit_rate:5.1f}%   "
        f"misses {bucket.misses}   ambiguous {bucket.ambiguous}   "
        f"context {kb:.1f} KB (~{bucket.context_tokens_estimate} tokens est.)"
    )


def _navigation_miss_line(count: int) -> str:
    # only when there are any: a standing "0" would read as a finding
    if not count:
        return ""
    return f"\nnavigation misses recorded in documents: {count}"


def _weak_only_line(overall: "ChannelTotals") -> str:
    # only when there are any, like the navigation-miss line: rows before US-14 have none
    if not overall.weak_only:
        return ""
    return (
        f"\nweak-only hits: {overall.weak_only} of {overall.hits} hit(s) showed only weak "
        f"candidates — counted as hits above, not as reliable finds"
    )


def render_telemetry_summary(summary: "TelemetrySummary", navigation_misses: int = 0) -> str:
    """`engmem telemetry`'s reading surface: totals, hit rate and context spent."""
    unreadable_note = (
        f" ({summary.unreadable} unreadable line(s) skipped)" if summary.unreadable else ""
    )
    if summary.total == 0:
        nav = _navigation_miss_line(navigation_misses)
        return f"telemetry: 0 row(s) recorded{unreadable_note}" + nav

    lines = [f"telemetry: {summary.total} row(s){unreadable_note}"]
    for bucket in summary.by_channel:
        lines.append(_telemetry_channel_line(bucket))
    lines.append(_telemetry_channel_line(summary.overall, label="overall"))
    return (
        "\n".join(lines) + _weak_only_line(summary.overall)
        + _navigation_miss_line(navigation_misses)
    )


# a whole `Search Keywords` section can yield hundreds of terms; the preview is what a human
# reads before typing yes, and one 5000-character line is not something anyone reads
PREVIEW_LIST_MAX = 20


def _display_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        shown = ", ".join(_escape_controls(v) for v in value[:PREVIEW_LIST_MAX])
        if len(value) > PREVIEW_LIST_MAX:
            shown += f", … (+{len(value) - PREVIEW_LIST_MAX} more)"
        return "[" + shown + "]"
    return _escape_controls(value)


def render_backfill_proposal(proposal: "BackfillProposal") -> str:
    """`engmem backfill`'s preview: one line per proposed field plus its evidence."""
    # every part below is derived from the document's own prose, and this preview is the
    # only thing the human sees before answering the write prompt: a value carrying a
    # newline would forge an extra "  field: value" line and be approved with the rest
    doc_id = _escape_controls(proposal.doc_id)
    if proposal.already_complete:
        return f"{doc_id}: spine already complete — nothing to backfill"

    lines = [f"{doc_id} ({_escape_controls(proposal.path.name)}):"]
    if not proposal.fields:
        lines.append("  (nothing left to write — see the note below)")
    for f in proposal.fields:
        lines.append(f"  {_escape_controls(f.name)}: {_display_value(f.value)}")
        lines.append(f"    <- {_escape_controls(f.source)}")
    for note in proposal.notes:
        lines.append(f"  note: {_escape_controls(note)}")
    return "\n".join(lines)
