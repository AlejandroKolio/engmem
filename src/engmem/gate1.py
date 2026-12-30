"""Per-row Reuse Log verdicts shared by `tools/verify_citations.py` and `tools/gate1_report.py`.

Rules and their reasons: contracts/gate1.md.
"""

from __future__ import annotations

import enum
import re
from dataclasses import dataclass
from pathlib import Path

from engmem import confined
from engmem.settings import Mode
from engmem.sections import split_sections
from engmem.spine import Doc, Problem, load_store
from engmem.versions import retained_body, split_reference

QUOTE_RE = re.compile(r'"([^"\n]*)"|“([^”\n]*)”|«([^»\n]*)»')
NONE_LINE = "prior docs used: none."
# cells are read by position, so this is the one header whose rows the count reads as written
REUSE_LOG_HEADER = ("prior-doc", "taken", "impact", "classification")


class Integrity(enum.StrEnum):
    """Axis A, in evaluation order -- contracts/gate1.md, "The five axes"."""

    NO_QUOTE = "no_quote"
    CITED_MISSING = "cited_missing"
    # the row names a version, and no intact retained copy of it exists (US-13)
    VERSION_UNAVAILABLE = "version_unavailable"
    QUOTE_NOT_FOUND = "quote_not_found"
    VERIFIED = "verified"


class Classification(enum.StrEnum):
    """Axis B: the three the author may write, plus the two this module derives."""

    REUSE = "reuse"
    ANTI_REUSE = "anti-reuse"
    HARMFUL = "harmful"
    MISSING = "missing"
    UNRECOGNIZED = "unrecognized"


class Distance(enum.StrEnum):
    """Axis C, computed only once axis A reaches `verified`."""

    ADJACENT = "adjacent"
    DISTANT = "distant"
    UNDECIDABLE = "undecidable"


class Staleness(enum.StrEnum):
    """Axis D, computed whenever the cited document resolves in the store."""

    CITED_ACTIVE = "cited_active"
    CITED_SUPERSEDED = "cited_superseded"


class Observation(enum.StrEnum):
    """Which experimental condition the citing document was recorded under (US-08)."""

    LEGACY = "legacy"  # no `mode` field: written before modes existed, counted as before
    RESEARCH = "research"
    DAILY = "daily"
    INCOMPLETE = "incomplete"  # `baseline_unavailable` stated outside daily mode
    # `mode: research` with neither a Pre-reg nor `baseline_unavailable`: the shell path writes
    # drafts unguarded, so this is what a skipped baseline looks like there
    MISSING_BASELINE = "missing_baseline"
    UNRECOGNIZED = "unrecognized_mode"


# legacy and research are one protocol, the one Gate 1 was pre-registered on -- contracts/gate1.md
COUNTED_OBSERVATIONS = frozenset({Observation.LEGACY, Observation.RESEARCH})


def observation_of(doc: Doc) -> Observation:
    if doc.mode == Mode.DAILY:
        return Observation.DAILY
    if doc.mode is not None and doc.mode != Mode.RESEARCH:
        return Observation.UNRECOGNIZED
    if doc.baseline_unavailable is not None:
        return Observation.INCOMPLETE
    if doc.mode is None:
        return Observation.LEGACY
    if not any(s.canonical == "prereg" for s in split_sections(doc.body)):
        return Observation.MISSING_BASELINE
    return Observation.RESEARCH


def observation_reason(observation: Observation, raw_mode: str | None) -> str | None:
    """The verdict-cell reason for a condition outside the count, None for a counted one."""
    if observation == Observation.DAILY:
        return "excluded: outside the experiment (mode: daily)"
    if observation == Observation.INCOMPLETE:
        return "excluded: incomplete observation (baseline_unavailable)"
    if observation == Observation.MISSING_BASELINE:
        return "excluded: research session with no Pre-reg and no baseline_unavailable"
    if observation == Observation.UNRECOGNIZED:
        return f"excluded: mode {raw_mode!r} not recognized"
    return None


# the classification cell a human may write; `missing`/`unrecognized` are this module's
# own readings, so a cell spelling either of them out is `unrecognized` like any other word
VALID_CLASSIFICATIONS = frozenset(
    {Classification.REUSE, Classification.ANTI_REUSE, Classification.HARMFUL}
)
KNOWN_STATUSES_EXCLUDED_FROM_THE_COUNT = frozenset({"draft", "superseded"})
# this repository's own package name (pyproject.toml) -- see contracts/gate1.md
# "Dogfooding identification" for why `repos` and not `covers_files` or a deny-list
DOGFOODING_REPOS = frozenset({"engmem"})


@dataclass
class RowVerdict:
    citing: Doc
    cited: Doc | None
    cited_id: str  # as written in the row; may not resolve when integrity is CITED_MISSING
    source: str  # "<filename>:<line>", for human-readable messages
    quotes: tuple[str, ...]
    integrity: Integrity
    unfound_quotes: tuple[str, ...]
    classification_raw: str
    classification: Classification
    distance: Distance | None  # set only when integrity is VERIFIED
    staleness: Staleness | None  # set whenever `cited` resolved
    dogfooding: bool
    # the version the row cites; None for a legacy row, checked against the current text
    cited_version: str | None = None
    version_problem: str | None = None  # why `cited_version` could not be checked


@dataclass
class DocConflict:
    doc_id: str
    row_count: int


@dataclass
class Verdicts:
    rows: list[RowVerdict]
    none_reports: list[str]  # doc ids that cleanly reported "Prior docs used: none."
    # in a counted mode only; the same clean reports from daily, incomplete or unrecognized-mode
    # documents are kept apart here, never in the figure above (contracts/gate1.md, "Modes")
    none_reports_kept_apart: list[str]
    conflicts: list[DocConflict]  # both the none-sentence AND real rows -- reported, not resolved
    # every file `load_store` could not read, and an unlistable `sessions/`: named by the tools,
    # never counted in a figure -- a document here has no row above (contracts/gate1.md)
    load_errors: list[Problem]


def _normalized(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


@dataclass
class TableRow:
    line: str
    cells: list[str]


def _is_separator(stripped: str) -> bool:
    return re.fullmatch(r"[|\s:-]+", stripped) is not None


def _cells(stripped: str) -> list[str]:
    return [c.strip() for c in stripped.strip("|").split("|")]


def reuse_log_headers(section_body: str) -> list[TableRow]:
    """Each table's header row: a `|` row directly above a separator row."""
    lines = section_body.splitlines()
    headers = []
    for line, below in zip(lines, lines[1:]):
        stripped, under = line.strip(), below.strip()
        if stripped.startswith("|") and not _is_separator(stripped) and under.startswith("|") and _is_separator(under):
            headers.append(TableRow(line=line, cells=_cells(stripped)))
    return headers


def header_misplaces_cells(cells: list[str]) -> bool:
    """True when rows under this header put prior-doc, the quote or classification where the count
    does not read them."""
    names = [c.casefold() for c in cells]
    return (
        len(names) < 4
        or names[0] != REUSE_LOG_HEADER[0]
        or any("taken" in n for i, n in enumerate(names) if i != 1)
        or any("classification" in n for i, n in enumerate(names) if i != 3)
    )


def reuse_log_rows(section_body: str) -> list[TableRow]:
    rows = []
    for line in section_body.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|") or _is_separator(stripped):
            continue
        cells = _cells(stripped)
        if len(cells) >= 2 and cells[0].casefold() not in (REUSE_LOG_HEADER[0], ""):
            rows.append(TableRow(line=line, cells=cells))
    return rows


def _line_number(path: Path, row_line: str) -> int:
    for n, line in enumerate(confined.read_utf8(path, confined.SESSION_DEPTH).splitlines(), start=1):
        if line.strip() == row_line.strip():
            return n
    return 0


def _repos(doc: Doc) -> set[str] | None:
    """`None` means `repos` could not be read -- distinct from "read fine, no repos field". The
    value is the one `spine.parse_document` read; see contracts/gate1.md, "Front matter is
    parsed once"."""
    return None if doc.repos is None else set(doc.repos)


def _distance(citing: Doc, cited: Doc, repos: dict[str, set[str] | None]) -> Distance:
    if cited.id in citing.related or citing.id in cited.related:
        return Distance.ADJACENT
    if set(citing.tags) & set(cited.tags):
        return Distance.ADJACENT
    citing_repos, cited_repos = repos.get(citing.id), repos.get(cited.id)
    if citing_repos is None or cited_repos is None:
        # unparseable front matter must not read as "shares nothing", which is
        # what made an unparseable document score distant -- see contracts/gate1.md
        return Distance.UNDECIDABLE
    if citing_repos & cited_repos:
        return Distance.ADJACENT
    return Distance.DISTANT


def quotes_in(taken_cell: str) -> tuple[str, ...]:
    spans = (match[match.lastindex] for match in QUOTE_RE.finditer(taken_cell))
    return tuple(span for span in spans if len(_normalized(span)) >= 4)


def classification_of(cells: list[str]) -> tuple[str, Classification]:
    if len(cells) < 4:
        return "", Classification.MISSING
    raw = cells[3].strip()
    if not raw:
        return raw, Classification.MISSING
    normalized = raw.casefold()
    if normalized in VALID_CLASSIFICATIONS:
        return raw, Classification(normalized)
    return raw, Classification.UNRECOGNIZED


def cited_reference(cell: str, docs: dict[str, Doc]) -> tuple[str, str | None]:
    """`(cited id, version)`; a cell naming an existing id exactly stays a bare id, so every row
    that resolved before versions existed resolves the same way (contracts/gate1.md)."""
    reference = cell.strip("[] `")
    if reference in docs:
        return reference, None
    return split_reference(reference)


def _quoted_body(
    store: Path, cited_id: str, cited_version: str | None, bodies: dict[str, str]
) -> tuple[str | None, str | None]:
    """`(normalized body, None)` the quotes are checked against, else `(None, reason)`."""
    if cited_version is None:
        return bodies[cited_id], None
    body, problem = retained_body(store, cited_id, cited_version)
    return (None, problem) if body is None else (_normalized(body), None)


def _row_verdict(
    store: Path,
    citing: Doc,
    table_row: TableRow,
    docs: dict[str, Doc],
    bodies: dict[str, str],
    repos: dict[str, set[str] | None],
) -> RowVerdict:
    cells = table_row.cells
    cited_id, cited_version = cited_reference(cells[0], docs)
    cited = docs.get(cited_id)
    source = f"{Path(citing.path).name}:{_line_number(Path(citing.path), table_row.line)}"

    quotes = quotes_in(cells[1])

    # exactly the check order verify_citations.py already used: each step needs the
    # data the step before it established -- see contracts/gate1.md
    version_problem = None
    if not quotes:
        integrity, unfound = Integrity.NO_QUOTE, ()
    elif cited is None:
        integrity, unfound = Integrity.CITED_MISSING, ()
    else:
        body, version_problem = _quoted_body(store, cited_id, cited_version, bodies)
        if body is None:
            integrity, unfound = Integrity.VERSION_UNAVAILABLE, ()
        else:
            unfound = tuple(q for q in quotes if _normalized(q) not in body)
            integrity = Integrity.QUOTE_NOT_FOUND if unfound else Integrity.VERIFIED

    staleness = None
    if cited is not None:
        staleness = (
            Staleness.CITED_SUPERSEDED if cited.status == "superseded" else Staleness.CITED_ACTIVE
        )

    distance = _distance(citing, cited, repos) if integrity == Integrity.VERIFIED else None

    classification_raw, classification = classification_of(cells)

    citing_repos = repos.get(citing.id) or set()
    dogfooding = bool({r.casefold() for r in citing_repos} & DOGFOODING_REPOS)

    return RowVerdict(
        citing=citing, cited=cited, cited_id=cited_id, source=source, quotes=quotes,
        integrity=integrity, unfound_quotes=unfound,
        classification_raw=classification_raw, classification=classification,
        distance=distance, staleness=staleness, dogfooding=dogfooding,
        cited_version=cited_version, version_problem=version_problem,
    )


def evaluate(store: Path) -> Verdicts:
    result = load_store(store / "sessions")
    docs = {d.id: d for d in result.docs}
    bodies = {d.id: _normalized(d.body) for d in result.docs}
    repos = {d.id: _repos(d) for d in result.docs}

    rows: list[RowVerdict] = []
    none_reports: list[str] = []
    none_reports_kept_apart: list[str] = []
    conflicts: list[DocConflict] = []

    for doc in sorted(docs.values(), key=lambda d: d.id):
        reuse = next((s for s in split_sections(doc.body) if s.canonical == "reuse"), None)
        if reuse is None:
            continue

        table_rows = reuse_log_rows(reuse.body)
        has_none_line = NONE_LINE in reuse.body.casefold()

        if has_none_line and table_rows:
            # a plausible half-edit: report it loudly rather than silently picking a side
            conflicts.append(DocConflict(doc_id=doc.id, row_count=len(table_rows)))
        elif has_none_line:
            counted = observation_of(doc) in COUNTED_OBSERVATIONS
            (none_reports if counted else none_reports_kept_apart).append(doc.id)
            continue

        for table_row in table_rows:
            rows.append(_row_verdict(store, doc, table_row, docs, bodies, repos))

    return Verdicts(
        rows=rows, none_reports=none_reports, none_reports_kept_apart=none_reports_kept_apart,
        conflicts=conflicts, load_errors=result.errors,
    )


def excluded_by_status(row: RowVerdict) -> str | None:
    """The citing document's own lifecycle state, when it excludes the row from the count."""
    return row.citing.status if row.citing.status in KNOWN_STATUSES_EXCLUDED_FROM_THE_COUNT else None


INTEGRITY_EXCLUSIONS = {
    Integrity.NO_QUOTE: "excluded: no quote in the `taken` cell",
    Integrity.CITED_MISSING: "excluded: cited document not in store",
    Integrity.VERSION_UNAVAILABLE: "excluded: cited version cannot be checked",
    Integrity.QUOTE_NOT_FOUND: "excluded: quote not found in cited document",
}

CLASSIFICATION_EXCLUSIONS = {
    Classification.HARMFUL: "excluded: classification harmful",
    Classification.ANTI_REUSE: "excluded: classification anti-reuse",
    Classification.MISSING: "excluded: classification cell missing",
}


def exclusion_reason(row: RowVerdict) -> str | None:
    """`None` means the row is eligible: verified, classified reuse, in scope, not dogfooding --
    axis E (the verdict column) is then left for the human, whatever axis C (distance) says."""
    # the axes in the order contracts/gate1.md ("Who fills the last column") fixes: integrity,
    # then the citing document's status, then its mode, then dogfooding, then classification --
    # first one wins
    integrity_reason = INTEGRITY_EXCLUSIONS.get(row.integrity)
    if integrity_reason is not None and row.version_problem is not None:
        return f"{integrity_reason} -- {row.version_problem}"
    if integrity_reason is not None:
        return integrity_reason
    status = excluded_by_status(row)
    if status is not None:
        return f"excluded: citing document status is {status}"
    mode_reason = observation_reason(observation_of(row.citing), row.citing.mode)
    if mode_reason is not None:
        return mode_reason
    if row.dogfooding:
        return "excluded: dogfooding (story about this repository)"
    if row.classification == Classification.UNRECOGNIZED:
        # the one classification whose reason quotes what the human actually wrote
        return f"excluded: classification {row.classification_raw!r} not recognized"
    return CLASSIFICATION_EXCLUSIONS.get(row.classification)


def cited_as_written(row: RowVerdict) -> str:
    """The `prior-doc` reference as the row states it, for every message that names it."""
    return row.cited_id if row.cited_version is None else f"{row.cited_id}@{row.cited_version}"


def checked_against_current_text(row: RowVerdict) -> bool:
    """A legacy row whose quotes were compared with the cited document's text as it is now --
    the limitation AC-13.5 has every tool name (contracts/gate1.md, "Versioned citations")."""
    return row.cited_version is None and row.integrity in (
        Integrity.VERIFIED, Integrity.QUOTE_NOT_FOUND
    )


def is_valid(row: RowVerdict) -> bool:
    return exclusion_reason(row) is None


def is_primary_candidate(row: RowVerdict) -> bool:
    return is_valid(row) and row.distance == Distance.DISTANT
