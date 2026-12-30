# Contract: rendering search results, the scoreboard, telemetry and backfill previews

Source: `src/engmem/output.py`. Everything an agent or a human reads from engmem is built
here, and every value it renders — a path, an id, a heading, a body snippet, a proposed field
value — comes out of a markdown file engmem did not write and validated only as far as its
spine. The renderer is the last place that can be true about it.

## Sensitive input

Check the full query or read reference, session ID and each requested repository
name before clipping for output or logging. Check names before case-insensitive
deduplication. On detection or checker failure, preserve local retrieval, scope,
scores and stored text. The following exceptions apply throughout this contract.

- Append a value-free warning ending in `logging skipped.` Omit both the telemetry
  and cost rows and any unattributed reminder for this request, including on the
  read-only bridge. A failed read uses a generic error without the reference.
- Omit query-derived `matched:` lines and weak-match explanations even if only
  the session or scope triggered the warning. Keep the `[weak candidate]` tag.
- Replace the entire requested name list in `scope:` with `[hidden]` only when
  at least one requested name triggered a finding or could not be checked.
  Keep the strict marker and document count. Document metadata may independently
  contain the same names. CLI semantic search follows the same scope and warning
  rules and always skips delivery logging.

Normal caching and version retention still apply. The [privacy guide](../../privacy.md#sensitive-input)
lists other copies outside the check.

## Nothing untrusted may forge a line

The output has structure a reader acts on: `### <id> (score: N)` opens a hit block, `path:`
names the file to open, `  <- ` names the evidence behind a field about to be written. A
value carrying a line break would make the fragment after the break a line of that structure
— a second hit block naming a document that does not exist, or an extra field on a backfill
preview a human is about to approve.

`_escape_controls` is applied to every untrusted value on its way into a rendered line. It
escapes, never strips, so the tampering stays visible and a document with a stray control
character still renders. The escaped set (`_CONTROL_RE`) is every C0 and C1 control
character, DEL, and `U+2028`/`U+2029`; `\n` and `\r` alone were too narrow twice over.
`str.splitlines()` and most renderers also break on `\v`, `\f`, `\x1c`–`\x1e`, `U+0085`,
`U+2028` and `U+2029`, so each of those forged a line just as well. `ESC` forges nothing, but
`engmem search` writes to a terminal, where `\x1b]0;…\x07` in a filename retitles the window
and `\x1b[2J` clears it. A control character has no legitimate place in an id, a path, a
locator or a one-line excerpt, so all of them are escaped rather than enumerated by effect.

The backfill preview has the stronger reason: it is the only thing shown before the `[y/N]`
write prompt, so a forged line there is a field a human approves without ever having seen
what will be written.

## One parser decides which heading is the primer

`_primer_section` takes the first section `sections.split_sections` returns whose canonical
role is `primer` or whose heading matches `_PRIMER_PHRASE_RE` (a spelling the alias table does
not carry, such as the unhyphenated "Cold Start Primer"). The rejected alternative, a regex of
its own over the raw body, disagreed with the alias table in both directions: `## Future LLM
Context` is a primer to `--role primer` and was not one here, and a `## Cold-start primer`
quoted inside a fenced code block — which a document *about* the session format contains —
was read as that document's own primer. `split_sections` already handles fences, setext
headings and ordinal prefixes; a second opinion on the same question is a second set of
defects.

The excerpt stops at the first line starting with `#`. That is the section's lead-in either
way, and it is load-bearing: the excerpt is appended as its own line, and a body line starting
with `### ` would be indistinguishable from a real hit header.

## The line explaining a trim must survive the trim

`_trim_to_bytes` cuts from the end, and the withheld-count line ("N more document(s) matched
below the top 3") is the one line whose whole purpose is to be read when the output was cut,
so appending it to the block list put it first in line to be cut. `_rendered` reserves its
bytes before trimming and appends it afterwards; both renderers go through it, so the search
and `--role` paths cannot drift apart on a rule that only shows up under a full store.

The ranked section has 3968 UTF-8 bytes available. `_rendered` subtracts
`SCOREBOARD_RESERVE` (128) from `MAX_OUTPUT_BYTES` (4096), then reserves the
withheld count and its separator when applicable. The marker
`[output trimmed to fit 4 KB]` is part of the budget. The withheld count describes
matches below the selection cutoff, independently of any block lost to trimming.
Miss messages follow their own short rendering paths.

**Keep the budget on the ranked section.** The 128-byte reserve is an allowance.
`compose` preserves the store summary (including failed loads), scan diagnostics,
version references or retention warnings, matching draft notices, and any logging or
attribution notes that apply. These lines can exceed the reserve even when no
warnings occur. A `cite as` reference identifies a retained version. Selection happens
before trimming, so a reference can survive the loss of its hit block. No reference
is issued for a failed retention. Keep the warning that explains the missing version.
A shared hard limit would require a separate representation for overflow. Clipping
the assembled message could silently hide missing sources or incomplete reads.

The CLI prints the text with a final line ending. Count diagnostics separately when
a client consumes stderr too. MCP returns the text in `content[0].text`. Its UTF-8 byte
count excludes JSON escaping, framing and the server's stderr. Neither transport has
a 4096-byte ceiling on the full search response.

The `unsaved drafts also match` line (`contracts/scoring.md`, "Drafts that also match")
names at most `DRAFTS_NAMED_MAX` (5) ids and then `+N more`. This limits the number
of names, leaving their encoded size dependent on the ids.

## Repository links in ordinary scoped results (US-09)

A search run with a scope (`--repo` / `--unscoped`, MCP `repo` / `unscoped`;
`contracts/scoring.md`, "A repository scope narrows the corpus") renders through the same
functions with a `scope_lead`: `scope_line` opens the result —
`scope: repo <name> (<n> linked document(s) searched; records linked to no repository are left
out)` or `scope: unscoped (<n> document(s) linked to no repository searched)` — and every
block, hit, successor and role hit alike, carries a `repos:` line after its `path:`
(`_repos_line`). `<n>` is the size of the scoped ranking corpus, drafts excluded.

- The lead line exists because a miss inside a scope is not a miss in the store: without it,
  `prior context: none found` from `--repo` read exactly like an empty store, and a reader had
  no way to see that the other repositories, and the unlinked records, were never searched.
- `repos:` lists every link as written (`a, b` for a record shared by two repositories, which
  is shown once — AC-09.2), `none` for a record with no link, and `unreadable` when `repos`
  could not be read. Every name, and the scope's own name, goes through `_escape_controls`:
  the scope is typed by a caller and the links come from a file, so either could forge a line.
- Both lines sit inside `_rendered`'s budget — the lead is the first block, so the trim never
  reaches it — and so inside `context_bytes`: they are text the reader pays for. A miss is
  not trimmed, so the scope's name is shown to `SCOPE_NAME_DISPLAY_MAX` characters and cut
  with `…`: a caller-typed name must not be able to carry the output past the cap.
- Without a scope nothing changes: no lead, no `repos:` lines, byte for byte the earlier
  output (US-11's `snapshot:` line, below, is the one later addition to it). Showing links
  on every result would also have served US-10, but it would have moved
  `context_bytes` for every search already in the telemetry history (an owner decision left
  open). US-10 took the opt-in road instead: `--all-repos`, below.

## Several repositories, and the whole store by choice (US-10)

An ordinary scope of several repositories (`--repo a --repo b`, MCP `repos`) leads with
`scope: repos <a>, <b> (<n> linked document(s) searched; records linked to no repository are
left out)`; one repository keeps US-09's `scope: repo <name> (…)` byte for byte, so a single
`--repo` result did not change. A record linked to two chosen repositories is one block whose
`repos:` line names both (AC-10.2); the union is formed before ranking (`scoring.md`), so no
renderer has to deduplicate.

`--all-repos` (MCP `all_repos: true`) ranks the default's corpus and leads with
`scope: all repositories (<n> document(s) searched; the whole store, records linked to no
repository included)`, then shows every block's `repos:` like any scope (AC-10.3). It is the
explicit cross-project view: the same records as a plain search, with the mode and each
result's origin on the page, at the price of those lines in `context_bytes`. A plain search
still prints neither, so its output and its telemetry history stay comparable.

The names are typed by the caller, and a miss is never trimmed, so the list is bounded twice:
each name to `SCOPE_NAME_DISPLAY_MAX` characters (US-09), and the names listed stop before the
joined list passes `SCOPE_NAMES_DISPLAY_MAX` characters, the rest counted as `and <k> more`
(`_scope_names`). For a checked, clean list the first name is always shown, so the line never lists nothing. With both
caps the lead stays a few hundred characters whatever the caller passes, well inside the
budget left after `SCOREBOARD_RESERVE`. The telemetry row keeps more, but not without bound:
up to `SCOPE_NAMES_RECORD_MAX` names, each to `SCOPE_NAME_RECORD_MAX` characters; a capped row says so (`ENGMEM-SPEC.md` §5, search step 6c).

## Strict repository search

With `--strict-repo` or MCP `strict_repo: true`, the ranked result starts with
`scope: strict repo` for one distinct name or `scope: strict repos` for several,
even on a miss. Keep the same name limits, searched count and output budget.
The [selection](scoring.md#strict-repository-search) applies to exact and role
searches too. Role blocks omit redirects and related links.

A record linked to `svc-alpha` and `svc-beta` appears once. Select only alpha and
its generated `repos:` and `snapshot:` lines show only `svc-alpha`. Select both
and both names appear. Compute [anchor ownership](provenance.md#where-it-is-shown)
and group identity from the full record. Only eligible hits can represent a
group or appear among its older notes. Keep the original title, path and text,
which may mention other repositories.

Filter `related` IDs before taking the first `RELATED_MAX` (3) and counting
the remainder. Skip missing or excluded targets. For an eligible superseded
target, check its immediate successor under the same rule. If unavailable,
show just the eligible ID with `(superseded)`. Keep eligible siblings.
Draft links retain their usual labels. Draft suggestions require a selected
link and remain disabled on read-only MCP.

## Each block shows its snapshot anchors (US-11)

Every hit, successor and `--role` block of a record that carries an anchor or a repository link
has a `snapshot:` line after `path:` (and after `repos:` when scoped): per repository, the
recorded commit next to the current checkout's `HEAD`, as `same commit as HEAD (local changes not checked)`,
`HEAD is now <sha>, re-check`, or `unknown, <reason>` (`_snapshot_line`; the rules are
`contracts/provenance.md`). Neighbouring repositories unknown for the same reason share one
part, `svc-a, svc-b: unknown, <reason>` (`contracts/provenance.md`, "Where it is shown"). A
record with neither gets no line. In strict mode only selected repository keys
survive. Omit unattributed anchors and use `verification unavailable` for unknown
snapshot or covered-file checks.

When the commits differ and the record lists `covers_files`, US-12 replaces the bare
`re-check` with the result of comparing those files (`_covered_part`): `covered files
unchanged (local changes not checked)`, `covered file(s) changed: <path>[ (deleted)], … and N more, re-check` (at most
`COVERED_DISPLAY_MAX` paths named, each cut to `COVERED_PATH_DISPLAY_MAX` characters from the
front), or `covered files not checked: <reason>, re-check`. The commit difference stays on the
line in every case.

This is the first change to a plain search's output since the scope work kept it
byte-identical: the line is not behind a flag, so a record with an anchor or a link now costs
one more line, and `context_bytes` grows with it for those records. A plain search remains
unscoped and still prints no `scope:` or `repos:` line. Owner decision (2026-10-09): the line is
shown in the default search output, always; recorded in
`contracts/provenance.md`, "Where it is shown".

## The row never holds the typed text

A query can carry a customer name or an incident detail that no note holds, and the log is
append-only. No reader needs the words. The Gate 1 join, the usefulness summary and the cost
report use `session_id`, `surfaced`, `weak_only` and the counts. Only the handoff walkthrough
asks whether a search named a record, so the row records that answer instead of the text:

- `named`, right after `surfaced`, holds the shown ids that the query contains whole, ignoring
  case, between characters that cannot be part of an id. It is `[]` when there are none, so a
  row that says "named nothing" differs from one written before the field. It repeats ids from
  `surfaced` and never adds one, so an id typed for a record that was not shown leaves no trace.
- No hash of the query is kept: a short query can be guessed from its hash.
- `named` replaces `query` and says less, so it adds no measurement under the §9 freeze.
- Rows written earlier keep their `query` and `query_truncated`. engmem does not rewrite them.
  `read_session_rows` derives `named` from an old row's `query`, and trusts `named` when the
  row has it. A row with neither names nothing. If the stored query was truncated,
  an ID ending exactly at the cut has no proven right boundary and does not count.
- This holds in daily and research mode and for both channels, the search-only MCP server
  included. Keeping `versions/` copies does not depend on it: a shown document is retained
  before the row is written, and still when the row cannot be.

The caller still types `session_id` and the scope's repository names, and the row keeps both.
The names are capped, since every reader of `telemetry.jsonl` reads every line; `session_id` is
kept whole by design (below), so the row as a whole is not bounded. The caps are far above real
use and the marks are additive:

- Exact searches add `"exact": true` to the search telemetry row, including role
  searches. Ordinary searches omit this field, as do earlier records.
- `scope.repos` keeps its first `SCOPE_NAMES_RECORD_MAX` (50) names, each to
  `SCOPE_NAME_RECORD_MAX` characters, the display cap `SCOPE_NAME_DISPLAY_MAX` (120). A real
  union is a handful of repositories, and 120 is past a GitHub repository name's 100-character
  limit, so a real name is never cut. When any name was cut or dropped the scope adds
  `"repos_truncated": true` and `"repos_total": N`, the number of distinct names chosen, so an
  analysis can tell a capped row from a real one and knows how many there were.
- `weak_only` appears only on a row where it is true (below, "Weak candidates are marked, never
  dropped"). The caps change only what is recorded: the search, `n_searched`, `context_bytes`
  (measured on the rendered result, never on the row) and `session_id` are the same.
  `session_id` is not capped: it is the attribution key the Gate 1 join matches against a
  draft's id, and a cut id would quietly attribute the row to no session.
- Every reader keeps working on old and new rows: `summarize` reads `channel`, `result`,
  `weak_only` and the context counts, `read_session_rows` reads `session_id`, `ts`, `surfaced`,
  `weak_only` and `named` (or an old row's `query`), and neither reads `scope`.

## Search load warnings

For each search, `spine.load_store` records one `empty_entities` warning per
accepted document whose parsed entity list is empty. Files left out over a shared id
do not contribute. Ordinary searches count the loaded store,
including drafts and records outside the requested repositories.

Before printing diagnostics, strict searches call `search_report.search_diagnostics`.
Keep warnings only for eligible paths, including eligible drafts. Show the escaped
basename with `entities is empty` or, for any other warning, `document warning`.
Report load errors generically as `incomplete document load`, including duplicate
IDs. Preserve failed-load counts and flag an unlistable sessions directory or an
incomplete stray scan without copying exception text, paths or IDs. A lexical miss
can still include the store-wide stray file count.

`search_report.warning_messages` groups by the empty-entities category alone. Zero
occurrences produce no line for this category. One keeps its individual message.
With two or more, the first becomes a summary and later occurrences disappear, even
when another warning separates them. The example uses the first file's basename
with control characters escaped. Load errors still come first. Other warnings keep
their text and relative order, and the scoreboard still counts failed loads.

For 100 affected files starting with `5000-item.md`, the CLI writes this to stderr.

```text
warning: entities is empty in 100 files (e.g. 5000-item.md). Use --all-warnings.
```

Both MCP search tools write this to server stderr, including in read-only mode.

```text
engmem-mcp: entities is empty in 100 files (e.g. 5000-item.md). Use CLI --all-warnings.
```

Each request counts anew, even when the server reuses parsed documents. Neither
line enters the ranked text, the JSON-RPC response or the recorded delivery size.
The summary does not impose a byte limit on stderr.

For individual warnings, repeat the CLI search with `--all-warnings` against the same
store and scope. This runs a fresh search with the usual side effects and lists
eligible warnings in load order. Strict filtering and generic wording still apply.
CLI `--semantic` uses the same warning rules and requires a complete store scan.
Other commands and MCP tools retain their existing diagnostics. The loader keeps
the full list in `LoadResult.warnings` in every mode.

## Records without a winner

Two situations leave engmem unable to say which record is current. It names them after
the ranked result, on stdout and in the MCP text alike, and never picks one:

- **`conflict:`** files whose bytes differ share an `id` (`LoadResult.shared_ids`). None is
  ranked, cited or read, whatever the files are called. `read` fails, with `isError` over
  MCP, and names the files. A reference with a version is refused too.
- **`status not confirmed`** the record states a status outside `draft`, `active` and
  `superseded`. It is not ranked or cited. `read` delivers the text with the status as
  written and no `cite as` line. `superseded_by` is not followed. A redirect that ends at
  such a record says `successor status not confirmed` and shows no block.

A search prints a line only when its query matches one of the withheld records
(`scoring.matching_withheld`), or when a redirect ends at a conflicting id. A strict search
considers only the records its scope admits, and names only their files; a copy elsewhere is
`a copy outside this scope`. A read-only server skips conflicts between drafts alone.

Byte-identical copies are one record. The search that shows it adds one
`note: <id> has identical copies` line. `doctor --integrity` still reports them, since a
replacement would change only one file. They block neither a publication nor `history`.

Like the stray-file note, these lines sit outside `context_bytes` and the telemetry row.
The failed-load count includes every copy of a conflicting id.

## Unfinished replacements

`record_state.py` composes these lines once, for search and `read` on both channels. They
never write a file.

- **`replacement not finished: <old> -> <new> (<reason>)`** `<new>` declares `supersedes:
  <old>@<version>`, but `<old>` does not name it back. The reason is the one
  `doctor --integrity` gives (`publication_graph.pending_replacements`): pending, stale
  version, competing replacements, an unpublished side, a missing predecessor. Neither
  record is ranked differently. The line asks for a review of both and points to
  `doctor --integrity`, which prints the recovery command when one is safe.
- **`decisions in <id>: superseded: <old> -> <new>; active: <id>`** An active record can hold
  replaced decisions. If its `decisions` list fails validation the line says it cannot be
  verified. A read of an earlier cited version omits it, since the list describes the
  current file.
- **`current record: <id>`** or **`no current record: <why>`** `read` only, for a superseded
  record. Only a chain whose every link is finished and which ends at an active record gives
  a current one.

A search prints the first line when the result shows or redirects through either side, and the
second for each record it cites. A strict search replaces an ID outside its scope with
`a record unavailable in this scope`, uses a reason without IDs, and leaves out the successors
of replaced decisions. A read-only server skips claims made by drafts.

The lines follow the ranked text and sit outside its output budget, so trimming never drops
them. Files are read again only when some claim looks unfinished or a delivered record has
`decisions`.

A `related` link to a superseded record names its successor, and adds `draft`,
`status not confirmed` or `itself superseded` when that successor is not current.

## One composed result for both channels

For searches that pass the [input check](#sensitive-input),
`search_report.compose` builds the whole stdout of a search once: the unlistable-`sessions/` line,
stray-scan warnings, the ranked result, the stray note, the `cite as` line and any
`version ... not retained` notes (US-13, `contracts/gate1.md`, "Versioned citations"), the
scoreboard, the telemetry note, any `cost not recorded` note and the channel's unattributed note,
in that order (a store refusing two or more of those records gets one folded note after the
scoreboard instead of each one's own, "One note for an unwritable store", below), and it writes
the one telemetry row and the one `cost.jsonl` row ("Observed cost", below). The `cite as` line is
housekeeping like the stray note: it is outside `render_result`'s text, so `context_bytes` and
every rendered-result test are unchanged by it.

The CLI prints the composed text. Both MCP search tools return it in the tool
result, with channel-specific attribution instructions (AC-09.4).

On writable searches, `_shown_docs` selects active hits, displayed active successors
and active targets of related paths, or just the active role hits for role output.
Selection precedes the final byte trim, so a citation can survive a cut block.
Cite each retained version once. Its ID and version refer to the original document
bytes even when strict search shows only some repository links. A strict search
never retains an excluded target or removes copies from earlier calls.
Read-only MCP omits the `cite as` line. Only telemetry is eligible for logging.

Both channels use the same selection for result text and recording. Only eligible
IDs enter strict telemetry `hits` and `surfaced`. A related path alone adds no
`surfaced` entry. Only strict searches set `scope.strict_repo` to `true`. Other rows
omit that field. The scoreboard and `n_docs` cover the store, including drafts.
`scope.n_searched` counts the scoped ranking corpus. Caller input follows the usual
query and session rules (`ENGMEM-SPEC.md` §5, search steps 6–6c).

The unattributed note is left out while the saved mode is daily
(`search_report.unattributed_trailer`, which `read_report.compose_read` shares). The owner
allowed daily sessions to drop session-id attribution (`ENGMEM-SPEC.md` §1), and a daily
session is outside every Gate 1 figure, so the note would ask for a join nothing reads. The
mode is read only when no session id was passed: one read of a one-line file
(`settings.effective_mode`), nothing a search notices. A mode file that cannot be read keeps the
note: it may be hiding a research setting, and a note too many costs 55 bytes. There were four copies of this composition, and they had drifted: the MCP
ones never read `scan_error`, so the MCP-only channel showed an unlistable `sessions/` as `prior
context: none found / docs: 0`, the phantom empty the spec forbids, while the CLI said "unknown,
not zero". `render_result` is the pure half — the text `context_bytes` measures, with no I/O; only
`compose` writes telemetry. `tools/baseline_cost.py` measures through it, so a calibration run
reports exactly what telemetry records and adds no row to the store it measures.

Role selection preserves the document ranking's ambiguity flag. A role hit
shows `[ambiguous]` after its role label even if another matching document
lacks that role. The abbreviation can still mean more than one thing in scope.

## Weak candidates are marked, never dropped (US-14)

`scoring` decides which hits are weak candidates (`contracts/scoring.md`, "Weak candidates")
and ranks them after every reliable find; the renderer only says so, in the same order.

- A weak hit's header ends `  [weak candidate]` (`WEAK_TAG`), after `[ambiguous]` or
  `[role: …]` when either is there, so a block that lost its other lines to trimming
  still says it. Under its `matched:` line one more line gives the reason, from the words
  alone: `weak candidate: matched 1 of 5 query words (policy) and no identifier — check it
  before relying on it`. When a matched word did not count for being short, the parenthesis
  says so: `(policy, for; words of 3 characters or fewer count only as identifiers)`. It
  names a count, never a score or a likelihood.
- For a partial compound name the line lists only the words that counted toward a reliable
  match. It must not repeat a missing identifier. Otherwise a reader checking the visible
  result for query terms can mistake the warning itself for evidence from the document.
- When every hit and every redirect shown is a weak candidate (`only_weak_shown`), the result
  opens with `prior context: no reliable match — only weak candidates below`
  (`NO_RELIABLE_MATCH`), directly under the `scope:` line of a scoped search and the `role:`
  line of a role search, the way `none found` sits under them. With any reliable find shown there is no such line: the reliable blocks
  come first, and the marked ones after them.
- A weak superseded match is marked on its redirect line (`old-note  [weak candidate]:
  superseded by new-note`); its successor's block is the successor's own text, not a match.
- Shown, not hidden, because the card allows both and a hidden candidate is one the reader
  cannot overrule: an author who knows the logo note is the answer still sees it. The cap is
  still three blocks, and a weak candidate takes a place only no reliable find claimed. Nothing
  is ever shown that matched no word (AC-14.3): `prior context: none found` is unchanged.
- `cite as` names a weak candidate like any shown document: whether to cite it is the
  reader's call after reading it.

The telemetry row says it too. A row carries `"weak_only": true`, right after `result`, when the
result was shown and every hit and redirect shown was a weak candidate; a role search's row
carries it when every role hit kept is weak. Any other row carries no `weak_only` key at all, so
an ordinary row has the keys of one written before US-14 (owner decision D3, 2026-10-09, which
also ratifies the field as an exception to the §9 measurement freeze). Its values are not always
the same: `context_bytes` and `context_tokens_estimate` measure the rendered result, which now
carries the tag, the reason line and, when every result is weak, the lead line, so both grow for
any result that shows a weak candidate, mixed or weak-only; and `hits` and `surfaced` follow the
new order, weak after reliable. Readers treat a missing key as not weak-only. The cost is that a
row from before US-14 and a reliable row since cannot be told apart by the row alone; the
release date can. The field sits beside `result`, never in it, so a `result: "hit"` row keeps
its meaning for every reader written before it. `summarize` counts a row's `weak_only` only when
it is exactly `true` and the row is a `hit`; the count stays inside `hits`, and `engmem
telemetry` adds one line, only when there is any, `weak-only hits: N of M hit(s) showed only
weak candidates — counted as hits above, not as reliable finds`. No telemetry figure is
user-confirmed usefulness, weak or not: that is the Reuse Log's classification, which this does
not touch (AC-14.4).

## Observed cost (US-16)

The ranked section is one part of a search response. A task can include
several searches, document reads and a baseline call. `engmem cost summary --session ID` reports what engmem can actually see, under three
labels that never mix: measured by engmem, reported by the client, estimated. Whatever none of
the three covers is named as missing data.

**A ledger of its own.** `cost.jsonl` is a second append-only file, not more fields on the
telemetry row. A read row in `telemetry.jsonl` would be counted as a search by `summarize`, by
the Gate 1 audit and by the feedback finds, and a new search field would change every row. Here
`telemetry.jsonl`, `engmem telemetry`, `feedback summary` and `tools/gate1_report.py` stay byte
for byte what they were, and nothing on the Gate 1 side reads the new file. Since US-27,
`feedback summary --session` and `drafts._citation_notes` read its read ids, and only those;
`gate1.py`, `gate1_report.py` and the store-wide summary still do not. Each line carries
`ts`, `op_id` (a fresh uuid4 hex), `op`, `session_id` (explicit `null` when unattributed) and
`channel`. `search` and `read` add `bytes`; `read` also adds `doc_id` and `role` (`null` for a
whole document). `baseline` adds `tokens`, `seconds`, `call_id` and `"reported_by": "client"`.
Lines are appended the way `feedback.jsonl` and `telemetry.jsonl` are, through
`confined.append_line`: a line torn by an interrupted write is closed first, so it never
swallows the next one, and the file is never written through a link (`contracts/runtime.md`,
"Logs are written inside the store").

**What a delivery measures.** `bytes` is the UTF-8 length of the whole response text the
command or tool sent: for a search, every line `compose` returns (warnings, the result, the
`cite as` line, the scoreboard, the notes), not only the `context_bytes` part, which keeps its
§5 meaning. The transport is not counted: the CLI's final newline and the MCP JSON envelope.
The one line left out is `note: cost not recorded (...)` itself, written when the row could not
be appended; a delivery with no row is not counted at all. The same text in two deliveries is
counted twice, because it was sent twice.

**One operation, once.** The reader skips a line whose `op_id` it already counted for the
session (a copied or replayed line) and says how many it skipped. A line it cannot count (no
`op_id`, an unknown `op`, `bytes` that is not a non-negative integer, a baseline with no
figure or no session) is counted as unreadable and named, as `summarize` does for telemetry.
There are no lines older than this file, so a line without `op_id` is malformed, not legacy.

**Reads go through `engmem read`.** Before US-16 an agent opened a found document as a file,
and engmem never saw it. `engmem read ID [--role ROLE] [--session S]` and the MCP tool
`engmem_read` (`read_report.compose_read`, one composition for both channels) deliver a
document's body, or only its sections of one role, under a `document:` header naming its
status and, when superseded, its successor. An unknown id, an unknown role and a document with
no section of that role are refused, and a refused read delivers nothing and writes no row.

`ID` is a bare id or the `<id>@<version>` a search or read cites. Before 2026-10-11 the
reference was refused as an unknown id, so an agent had to cut the version off by hand. An id
the store holds exactly, `@` and all, is read whole and never split. A version equal to the
document's current bytes reads as the bare id. Any other version is read from its retained copy
under `versions/`, with `note: this is version <v>, as cited; the document has changed since`
after the header, which still names the current status; a version not retained (or not a
version) is refused with the cause from `versions.retained_body` and the bare id to read
instead. The cited version's text is what the citing row was checked against, and the note is
the cue that the decision may have moved on.

A draft is read (owner decision, 2026-10-11; it was refused before, as it is never a search
result, US-01). The header says `status: draft` and the next line is `read_report.DRAFT_NOTE`:
not reviewed at save, not a recorded decision, nothing to cite. There is no `cite as` line and
nothing is retained, so a draft never becomes a Reuse Log reference this way. A search names the
drafts that match it (`contracts/scoring.md`, "Drafts that also match"). Control characters other
than a line break and a tab are escaped, as in a search result. After the text comes the read's
own `cite as (Reuse Log prior-doc): <id>@<version>` line, through the same
`search_report.cite_lines` a search uses (a cited older version is cited as asked, from the
copy it was read from): the document's bytes are retained under `versions/`
first, and a copy that cannot be kept prints the same `note: version of ... not retained` line
instead (coordinator decision D4, 2026-10-09, ARCH-001). The version is that of the whole
document file even for a `--role` read, so a quote from any section is checked against one
copy. Without it, a document edited between the search and the read was delivered as text the
search's version does not hold, and the quote failed its check; a document no search showed had
no reference at all. The line is part of the delivery and counted in its bytes. There is no size
cap on a read (coordinator decision D3); the templates ask for `--role`. A read without a session ends
with `note: unattributed read — pass --session <draft-id>` (MCP: `session_id`), unless the saved
mode is daily (above, "One composed result for both channels"). A file opened
directly is still possible and still unobserved, so every report names that gap.

**Baseline figures are the client's.** engmem cannot see what the baseline sub-agent cost; only
the client can. `engmem cost record-baseline SESSION_ID --tokens N --seconds T --call-id X` and
`engmem_record_baseline` record what the client reported, refusing a figure that is not above
zero (or not finite), a call with neither figure, a session with no document and a call id over
`cost.CALL_ID_MAX` characters. The report shows them as "measured and reported by the client",
tied to the call id, or "a call with no id". A later report naming the same call id replaces the
earlier one, and the report says how many were replaced. Without a report the baseline is
"not reported by the client -- missing data". A `baseline_tokens` value in front matter is a
copy the save takes from this report (`contracts/prompt-templates.md`, "What the save takes from
engmem") and is not read here.

**Estimates say so.** Estimated tokens are `ceil(bytes / 3.5)` of the measured total, the
estimator `engmem telemetry` uses, on a line that ends "an estimate, not a measurement". No
client reports the tokens of a delivery, so that line reads "not reported by the client --
missing data".

**What is not observed.** The `coverage, not complete:` block always names files opened
directly (and, when the session has no observed read, says that reading cost is missing) and
the model's own context outside engmem. Diagnostics on CLI or MCP stderr are outside the measured response,
even when the client forwards them to the agent. A refused read records no delivery.

For the requested session, `searches_without_delivery` is the positive part of the
telemetry row count minus the deduplicated search delivery count. A read-only server
can increase this gap. So can a cost write failure or a legacy search. The logs have
no shared operation id. If one search records only telemetry and another records only
cost, the counts agree. Only the second response contributes to the total. The
coverage note explains this limitation even when the difference is zero.

**No savings line.** A saving needs the same task done another way and measured. The baseline
sub-agent writes a plan, it does not do the task, so its cost is a cost of observing, not the
alternative. The report always ends `savings: not claimed -- ...`, and the costs it did observe
are listed above that line.

## The snippet is the section's first sentence

Each section line ends with the first sentence of that section, capped at
`SECTION_SNIPPET_MAX_CHARS`, unless the primer excerpt already shows it ("A section line does
not repeat the primer excerpt", below). Spec 002 US-1 replaced it with the sentence holding the
most query tokens (#47) and was reverted (#59) on a measurement, not a preference.

The case for it was that a value later in a section never reached the agent, which then grepped
and opened the file. Replayed against the 20,112-document store with the first query of each of
the 125 runs of a synthetic retrieval round that searched engmem, the target document's block
held the answer value in 76 of them with the matched sentence and in 80 with the first sentence.
Not one answer more anywhere, and four fewer in the supersession-chain questions: a matched
sentence is longer than a first one, and those results already sit near the ranked section budget (median
3,850 bytes), so the trim dropped the line that held the value. The agents' follow-up calls
after a search (median four) were not for a missing value: in 80 of the 125 runs it was already
shown, and they still opened the target document or grepped for other words.

## A section line does not repeat the primer excerpt

A hit block shows the first two lines of its Cold-start primer below its section lines. When
the primer section is also one of those section lines, its snippet is the first sentence of the
same text. The block then printed the same words twice, up to 140 characters of them.
The primer section's own line now shows `(shown below)` in place of its snippet when the primer
excerpt opens with that snippet. The locator and the size stay, so the reader still sees which
sections matched and how large they are.

Two checks decide it. `_primer_for` passes the excerpt only to the line of the section that
`_primer_section` picks, by its locator. Every other section keeps its snippet, even when its
text happens to open the excerpt: a Landmines body of `None` next to a primer that starts with
"None of the caches" is that section's own text. `_opens_with` is a prefix test on
whitespace-normalised text. A snippet cut with `…` counts by the text before the `…`. A first
sentence that runs past the excerpt's two lines keeps its snippet.

The trim can separate the two. The primer line comes after all the section lines, and the renderer
cuts at a line boundary, so it can keep a `(shown below)` line and cut the primer line it
points at. The snippet's words would then be gone, and the line would say they are there.
`render_search_results` checks the trimmed text (`_orphaned_block`): when the last block it kept
has a `(shown below)` line and ends on a section line, that block's section lines get their own
snippets back (`_with_snippets`), and the result is trimmed again. Only those lines are
rewritten, so no git call runs a second time for the block's `snapshot:` line. The blocks above
it are whole, so their primer lines are there. The rewritten block is the block as it was before
this change, so the trim keeps at least what it kept then. The excerpt stays below the section
lines: moving it up would put it ahead of the other section lines in every trimmed result,
which is a change of what a trim keeps, not only of its size.

This cut changes no ranking and no selection. It was replayed against the build before it, in
two sets:

- The 125 real first queries of the synthetic retrieval round on the 20,112-document store (the
  bench spec 002 used for US-1, run on a copy of the corpus). The target document's block held
  the answer value in 78 results, against 70 before, and the target was shown in 87, against 84.
  No result lost either. 33 results were trimmed, against 37, and none kept a `(shown below)`
  without its primer line. The median result went from 3,402 to 3,202 bytes.
- In the repository: the 18 queries of `tests/fixtures/retrieval-eval/v1` on two temporary
  stores, six searches (hit, redirect, miss, two scopes, role) and 101 searches on a store built
  to be trimmed. The shown and cited ids were the same in all 143 results. In two trimmed ones
  the cut fell right after a `(shown below)` line, and its snippets came back; in one of
  them a section line that the earlier build cut was now shown. No result lost a line.

`context_bytes` is smaller for such results from this change on, so telemetry rows before and
after it are not directly comparable (`ENGMEM-SPEC.md` §5, search 6a).

## Measured, and kept or cut

After #80 four parts of a hit block were still open questions. The owner asked for each one to
be decided by measurement: cut a part only when no result loses its answer or its target and
no reader loses what it reads, and then only when the cut saves bytes. Each option was measured
on its own against the build of #80, in two sets:

- The bench: the 125 real first queries of the synthetic retrieval round on a copy of the
  20,112-document store, the same bench as above. Before: 405,857 bytes in all, median 3,202,
  the target shown in 87 results, the answer value in the target's block in 78, 33 trimmed.
- The in-repository replay: the same 143 searches as above.

| Option | Value in the target's block | Trimmed | Bytes | Decision |
|---|---|---|---|---|
| a `related:` path the block already shows, left out | 86 | 23 | 401,803 | cut |
| `snapshot:` neighbours with one reason share a part | 81 | 28 | 402,962 | cut (`provenance.md`) |
| `path:` relative to the store | 87 | 23 | 386,113 | kept absolute |
| `path:` left out | 87 | 11 | 367,047 | kept |
| a table snippet shows its first data row | 78 | 33 | 405,812 | kept |
| `matched:` without its section part | 85 | 23 | 388,362 | kept |
| `matched:` names the section `first section` | 83 | 33 | 400,885 | kept |

No option lost a target or a value in any result. With both cuts the bench gives 398,229 bytes,
median 3,148, the target in 87 results and its value in all 87, and 17 trimmed. The replay
shows the same documents, cites the same ids and lists the same sections in all 143 results; 12
of them changed, all in the two cut lines, from 390,542 to 389,802 bytes in all.

**A `related:` entry never repeats the block's own path.** A successor usually lists the record it
replaced, and that record's successor is the block itself:
`related: v1 (superseded by v2, /…/sessions/v2.md)` under `path: /…/sessions/v2.md`. The path
is left out when it is the one on the block's `path:` line (`_related_part`):
`related: v1 (superseded by v2)`. In the same block, a few lines up, so nothing is lost even
when the block is read alone. On the bench 83 related entries were such repeats.

**The `path:` line stays, absolute.** It took 51,451 of the 405,857 bytes, and its length
depends on where the store is. Who reads it:

- The current templates read a found document by id (`engmem read`, `engmem_read`), and so do
  the released templates of 0.1.3 and 0.1.4. Those of 0.1.1 and 0.1.2 say "load" without a
  command, so an agent opens the file by its path. Every template before 0.1.5 is workflow 0,
  which doctor reports as incompatible with the install command to run (`contracts/doctor.md`).
- The paste bridge. A person runs `engmem search` and pastes the result into a chat whose agent
  has no shell. That agent cannot run `engmem read`, and neither it nor the person knows the
  store's directory without `engmem store show`. The absolute path is what either of them
  opens. A path relative to the store, or none, takes that away.
- An MCP client with file tools (Claude Code, Codex) can open the path instead of calling
  `engmem_read`. The templates ask for `engmem_read`, and a file opened directly stays possible
  and unobserved ("Observed cost").
- Scoped and `--all-repos` results show the same line. Nothing in engmem parses it: the audit,
  `tools/` and telemetry read ids.

With the two cuts above, every shown target already carries its value, so a shorter path could
only save bytes, at the cost of the paste-bridge reader.

**A table snippet keeps its header.** All 33 section lines on the bench that open with a table
open with the Reuse Log's own table, `| prior-doc | taken | impact | classification |`, and 2
of them are in the target's block. Showing the first data row instead kept 78 values and saved 45
bytes over the 125 results. It gains nothing, and the header is what names the columns of the
row shown after it. Like US-1, this would change the text an agent judges by, so only the
bench decides it, and the bench shows no gain.

**`matched:` keeps its section part.** It took 22,423 bytes on the bench. It always names the
section shown first below it (`scoring` names only the winning section), so it never changes
which block comes first or which section line leads, and dropping it changes no ranking. Its
words are not all elsewhere: 714 matched words on the bench appear in no other part of a
`matched:` line. With the two cuts above both options keep the value in all 87 results, so
neither adds an answer. Dropping the part (5.0 % fewer bytes, 11 trimmed) loses those words.
Naming it `first section` keeps them (1.3 % fewer bytes, 11 trimmed). But it puts a position
where a name was, and a trim that cuts the block after its `matched:` line would leave the
position pointing at nothing.

## The newest of near-duplicates

Active notes that share a title, a set of entities (case and spacing ignored, entities not
empty) and a set of linked repositories (compared by `scoring.repo_key`, as a scope compares
them), and that fall in the same tier, are one subject recorded over time. A search shows only
the newest of them, by `date`, in the place of the best-ranked one, and names the others with
their dates on the line under its header, newest first:

`newest of 8 notes with this title and entities; older: a (2025-08-04), b (2025-06-19), c (2024-11-02) and 4 more`

The repositories are part of the subject because an unscoped search, the daily default, shows no
`repos:` line: a newer note on another repository's component of the same name would otherwise
replace the best match without the reader seeing why. Notes of one date keep the best-ranked
one. The shown note keeps its own score, matched words and tier.

The older notes get no block and no `path:` line, and none of their text is shown, so none of
them gets a `cite as` reference or a retained version (`search_report._shown_docs`, both
channels); `engmem read <id>` still opens any of them and cites its own version. An id named
only on the older line is not in `surfaced_ids`, so it is not a find: a session that reads one
lists it on the summary's `read, not surfaced:` line, which says no search showed it as a result
or a redirect, never that no search showed it (`contracts/gate1.md`). A redirect whose chain ends
at one of the older notes keeps its line, with `(older than <newest>)` after the chain, and shows
no successor block: the newest is already shown above. That line names the older note, so it is
in `surfaced_ids` like every id a redirect line names (`ENGMEM-SPEC.md` §6), and still has no
`cite as`. A redirect that leaves the group, or ends at the newest itself, reads as before.

The withheld count leaves out every member of a shown group: the line counts them all, naming
the first three and counting the rest as "and N more". The cutoff for redirects is the rank of
the third shown group's best-ranked member, so a superseded note still needs to outrank a place
it would have won. Only hits are grouped, and a hit is always active: drafts are outside the
ranking corpus and a superseded note is a redirect. The role search (`--role`) is unchanged.

Why: recency entered the ranking only as the last tie-break, and BM25 favours a short or
repetitive older note over a newer one. Among the 20 to 40 notes of one subject in class 12 of the
e2e harness (`contracts/e2e.md`), the top three were older active notes, the canonical newest one
was missing from the daily start's loads, and an agent that reads every relevant result read stale
values beside it: E answered 0 of 10. A recency tie-break within a score margin would reorder
those results but still show three of them. Grouping by title and entities is lexical: two
different notices that happen to share a title fold too, and only the newest gets a block. The
older ones stay named, and a narrower query or `engmem read` reaches them.

Measured before it shipped, each set against the build before it:

- The e2e harness's blind set, every arm, at 4, 12 and 30 KB documents: E answered class 12 in
  10 of 10 at each size, against 0, and the stale family (classes 4, 10, 11, 12) in 38 of 40,
  against 28. No task of any class or arm lost its answer; E's mean cached tokens to the answer
  in the stale family fell (5,351 to 4,819 at 30 KB, against the build with the start's asked
  sections only).
- The 125 real first queries of the synthetic retrieval round on a copy of the 20,112-document
  store ("Measured, and kept or cut", above): the target shown in 87 results and its value in
  all 87, as before, and 11 trimmed, as before. 6 results changed, 374,208 bytes in all became
  375,555. Those 6 are the only results that held a group, and in 5 of them the store holds
  three card-processor notices with one title, one set of entities and one repository, and the
  newest replaced an older one in the third place. The store holds 21 groups in all, none of them
  across repositories.

What the replay does not cover: no target in it sat inside a group, neither as the newest nor as
an older note, so it measures no case where the fold hides a distinct note that held the answer.
Class 12 is built so that the newest is canonical. A store whose same-titled notes record
different facts loses those facts from the blocks, keeps them on the older line by id and date,
and needs a narrower query or `engmem read` to reach them.

## A redirect follows the chain

In word and exact searches without a role, a superseded document that would have
won a place gets a redirect. Follow `superseded_by` until the chain ends.
For example, `old-note: superseded by mid-note → new-note` leads to
`### new-note (successor)` when the last record is active. Show its block once
even when several redirects end there. Include the redirect and each resolved
successor in `surfaced_ids`.

Ordinary search resolves every step against the whole store. A missing target
appears as `<id> (successor not in store)`. Strict search stops before any
missing or excluded target. Show `2701-old: superseded (successor unavailable)`
for an unavailable first target. After a visible prefix append
`(itself superseded, successor unavailable)`. Omit the unavailable ID in both cases.

Other endings work the same in either scope.

- Use `superseded (no successor recorded)` when the first record has no link.
- Append `(itself superseded, no successor recorded)` if a later record lacks the link.
- Append `(successor is still a draft)` after a draft ID and omit its body.
- Stop with `(the chain loops back to <id>)` if the next ID is already on the
  chain, including the original hit.

A chain that ends at an older near-duplicate of a shown note ends `(older than <newest>)` and
shows no block ("The newest of near-duplicates", above).

No document in the middle of a chain is shown as a block: each of them is known to be stale. A
document whose status is not `superseded` ends the chain whatever its `superseded_by` says. The
`related:` line, the related documents a search retains a version of and the `engmem read`
header still take one step; following the chain there is not done yet.

## One note for an unwritable store

A search writes up to three records besides its answer: the telemetry row, the cost row and,
for each shown document, a retained version. Each one that fails is reported in the result
rather than losing the result, and on its own each keeps its own `note:` line, where it always
stood. On a store the reader cannot write (a read-only mount, a shared copy, CI) all three fail
on every search, and the agent read three lines about the store instead of the answer. So when
two or more of the records failed because writing was refused — a `PermissionError`, or
`EROFS` — they are folded into one line after the scoreboard:

`note: the store refused writing — telemetry, cost and versions of '<id>', '<id>' were not
recorded, so a quote from them can only be checked against the current text (<the first
refusal>)`

It names only the records that were refused, in that order, and every document whose version was
refused, once; the quote clause comes with them. "Refused writing", not "not writable": a
read-only `telemetry.jsonl` and `cost.jsonl` in a store whose `versions/` still takes copies fold
too. A record that failed any other way (a directory where `telemetry.jsonl` should be, a
`versions` that is not a plain directory) keeps its own line, and one refused record alone is not
folded: under `engmem mcp --read-only` the search writes telemetry only, so an unwritable store
still prints `note: telemetry not recorded (...)` and nothing more. A Windows sharing violation
(winerror 32 or 33: another process, an antivirus or a sync client, holds the file) also arrives
as `PermissionError`; it is a busy file, not a refusing store, and keeps its own line.

The writers (`telemetry.log_search`, `log_role_search`, `cost.record_delivery`) return the
`OSError` itself rather than its text, so the cause can be told apart without parsing a message;
the lines print it as before. The cost row measures the text as delivered, every note but its own
included, the folded one too (`search_report._assemble`). `engmem read` is not folded: it writes
a version and a cost row, and prints a note for each that fails.

## Known limits

`surfaced_ids` reports what the renderer *selected*, not what survived the trim, so a trimmed
run can log an id the reader never saw. Telemetry reads it as "prior context surfaced", which
over-counts in exactly the runs where the output was too long.

`_selected` admits a redirect only when it ranks strictly before the last shown hit, or the
best-ranked member of the last shown near-duplicate group, on `(weak, -score)` (`_rank`): a
reliable redirect beats a weak hit, a weak one never displaces a reliable hit, and between two of a
kind the higher score wins. A superseded document tied with the third hit would have taken that
place on the `(weak, -score, -date, id)` order `scoring` actually sorts by, and its redirect is
dropped. The failure is silence about a stale document, never handing one over, and closing it
would mean restating `scoring`'s sort key in the renderer.

Search reports incomplete loads directly after the results. It lists up to three
failed file names on ordinary local searches. Strict repository filters and
read-only MCP return the count alone because an unreadable file might be
outside the requested scope or contain a draft.
