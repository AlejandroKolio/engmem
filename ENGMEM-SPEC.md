# ENGMEM v0.1 - Implementation Specification

`2026-08-18 · single document for development · supersedes all previous documents for implementation purposes`

This document is self-contained. It is meant to be used with Claude Code: read it in full,
then build from it story by story; what not to build is §9. Working rules are in §10.

---

## 1. What this is and why (business context)

**Engmem** is personal engineering memory for working with AI. Every closed engineering
task turns into a structured markdown document (an "Engineering Session": the problem,
decisions with their reasons, rejected alternatives, landmines, lessons) and is filed into
a local git-backed store. On a new task, the agent pulls relevant context back out of the
store and works as if it remembered all of the engineer's past work. Mission: no engineering
decision should ever be lost.

**Author and sole user of v0.1** — a senior engineer (Java/Spring, backend platform),
working with AI agents daily.

**Key hypothesis (NOT proven — v0.1 exists to test it):** prior docs pulled into a new task
measurably change its outcome, and the benefit outweighs the cost of writing them. The test
is an experiment: 3–4 weeks of work, every doc carries a Reuse Log (facts about using prior
docs, with quotes), followed by a review (Gate 1).

**Consequence for the code — critical:** telemetry, the Reuse Log, pre-reg, the Search Trace
field, the scoreboard — these are **the experiment's measuring instrument**, not optional
features. They must not be simplified, dropped, or "optimized away" without the author's
explicit permission.

**Daily sessions have that permission.** The owner allowed daily sessions to drop or relax the
measurement parts: the Reuse Log checks, the Pre-reg, the Search Trace, session-id attribution,
and the cost and timing fields. Research sessions keep the protocol exactly as written here. A
daily session is already outside every Gate 1 figure (`docs/design/contracts/gate1.md`,
"Modes"), so what it drops removes nothing from the count. The runtime uses the permission in
three places: a daily completion makes no Reuse Log refusal and no citation or unlisted-reads
note, a daily draft's create result leaves out the Reuse Log shape and the session-id directive,
and a search or read made while the saved mode is daily does not end with the unattributed note.
A daily start creates no draft. Searches can still record search telemetry. A daily save omits
the Pre-reg, the Reuse Log, the Search Trace, `capture_minutes`, the cost fields and
`navigation_miss` (§6). The checks that protect the data (the front matter, the id, the mode,
the version read) hold in every mode.

**The project's success metric** is knowledge reused, not document count and not the tool's
feature count.

The work splits in two, and the halves must not be fused:

1. **Record** the lesson so it stays true — solved by the capture templates.
2. **Bring it back** with a payoff on a new task — the unproven half, and the reason this
   tool exists.

By default the hypothesis is false until the Reuse Log shows otherwise. What counts as
showing it:

| | Reuse loop | Convenient archive |
|---|---|---|
| What happened | A prior document supplied something **not remembered**, and it **changed the artifact** of the new task | Pleasant to have; the task would have gone the same way without it |
| Signal | A concrete artifact is named: a class, a contract, a decision, a landmine | "Gave general context"; recognising something familiar |
| Conclusion | Keep building | Valid as a personal tool, but nothing more is justified |

## 2. Hard constraints

1. Local-first, git-native, LLM-agnostic. Markdown is the source of truth. No databases.
2. No server/daemon/cloud. No network calls from the CLI at all.
3. Python ≥3.11. The base install requires only **pyyaml and markdown-it-py**.
   The CLI uses argparse (stdlib). Only `search --semantic` uses the separately
   installed E5 packages and model (§5). Other packages, including click, typer,
   rich and pydantic, remain forbidden.
4. The CLI is thin and dumb. The engine checks inputs, applies search scope
   and checks draft versions on completion. The agent judges relevance and
   chooses what to propose for publication (§6).
5. Nothing "for future growth": the list of cut features is §9; build none of it.

Update (author-approved exception): constraint 3 admits a second runtime dependency,
`markdown-it-py`. `backfill` reads link destinations out of a document body to derive
`related`, and a regex over raw markdown cannot tell a real link from one quoted inside
a code fence, an inline code span, or escaped brackets — it invents edges between
documents in a store whose premise is that edges are set deliberately. The parser was
already in the repository as the dev-only oracle for `tests/test_commonmark_parity.py`,
so this promotes a component the suite already exercises rather than adding an unknown
one. `sections.py`'s splitter stays on regexes, held honest by that same oracle. The
rest of the list is unchanged and still in force.

## 3. Architecture (three layers)

```
┌──────────────────────────────────────────────────────────────┐
│ CLI `engmem` (Python): twenty-four subcommands, validation,   │
│ search and storage.                                          │
├──────────────────────────────────────────────────────────────┤
│ Prompt templates (agent workflow in Markdown):               │
│ /engmem (start), /engmem.save, /engmem.save.quick            │
├──────────────────────────────────────────────────────────────┤
│ Store: a folder of markdown docs + git                       │
└──────────────────────────────────────────────────────────────┘
```

**Key decision: Markdown is the sole source of truth.** `search` parses the front matter of every doc directly
on each invocation (20–200 files ≈ milliseconds). The only derived search data kept
between runs are the disposable parse cache below and the opt-in semantic cache (§5)
under `~/.cache/engmem` or `$XDG_CACHE_HOME/engmem`.

**Note on `engmem.cache` (English, added when the store grew past ~800 documents — see
`cache.py`'s module docstring for the implementation):** the on-disk cache under
`~/.cache/engmem/` that speeds up body-section tokenisation in `search` is *not* the
derived index this section rules out, and the distinction is load-bearing, not a
technicality. `INDEX.md`/SQLite/a persisted search index is a **second source of truth**:
it is built once, then read instead of the documents, so it can silently drift from them —
exactly the failure this decision exists to prevent. The cache
is the opposite shape: an entry is served only when the sha256 of the document body this
search just read equals the hash stored with it, so a hit is only ever possible for the very
text the entry was built from — whatever the file's size or mtime say, and never from a
re-read that could describe a different text (see `contracts/cache.md`). There is no
invalidation logic to get wrong and no lag between an edit and the miss it causes — a
mismatch is not a bug to fix, it is simply a miss that falls back to recomputing from the
document itself, the very thing `search` already does on every call. Losing the entire cache
directory changes nothing observable except latency; it is disposable, reconstructible,
and never consulted as an authority independent of the markdown files it was derived from.
That is what makes it a pure function of file bytes rather than an index.

**Store** selection with no registered workspaces follows this order: the `--store PATH` flag → the `ENGMEM_HOME` env var → the
choice saved by `engmem store set` → default `~/Developer/engmem`. A blank setting is skipped as
if it were unset, and the answer is always absolute — `install --agent claude-desktop` writes it
into a config file another process reads back from a working directory of its own; see
`contracts/runtime.md`. Inside: `checkpoints/*.md` + `sessions/*.md` + `telemetry.jsonl` + `versions/` (US-13: the
exact bytes of each document version a search or, since US-16, `engmem read` showed; never read
as documents, §5 search step 4b) + `feedback.jsonl` (US-15) + `cost.jsonl` (US-16).

One config file, one line, only the store path: `$XDG_CONFIG_HOME/engmem/store` (default
`~/.config/engmem/store`; `%APPDATA%\engmem\store` on Windows). *(2026-10-07, owner decision,
US-05: "no config files" is relaxed to exactly this file, because without it `install --store`
was forgotten and the CLI, the installed templates and the MCP entry could each use a different
store without saying so.)* An override never rewrites it; a file that exists but cannot be used
stops the command with a named cause instead of falling back to the default; no file at all is
the behaviour from before. Nothing else is configurable through it.

A second one-line file holds the mode: `$XDG_CONFIG_HOME/engmem/mode` (same location rules),
`daily` or `research`, written by `engmem mode set`. *(2026-10-08, owner decision, US-08: the
rule above becomes "one-line setting files: the store path and the mode"; daily is the default
and research mode is opt-in; no environment override, so the shell and the MCP server read one
answer.)* No file means daily; a file that exists but cannot be used is a named error, never read
as daily. See `contracts/runtime.md`, "The saved mode".

## 4. Document schema (front matter + sections)

```yaml
---
id: 1000001-response-cache   # <story-id>-<slug> or <YYYYMMDD>-<slug>; = the filename
title: Response Cache API
date: 2026-08-18                  # when the doc was written (CLI/agent)
task_date: 2026-06-10             # when the work happened (for backfill; otherwise = date)
status: draft                     # draft | active | superseded
supersedes:                       # optional <old-id>@<old-version> for a confirmed replacement
superseded_by:                    # id of the doc that superseded this one (empty = not superseded)
backfilled: false                 # true for docs written after the fact
tags: [platform, caching]         # domain, lowercase
entities: [ResponseCacheController, ResponseCache, ETAG, TTL]
                                  # real classes, endpoints and terms
aliases: ["cached responses"]     # optional alternate names for this document (§7)
related:
  - ttl-etag-revalidation-v2       # ids of other docs; the reason goes in a comment
covers_files: [ResponseCacheController.java]
verified_at: {platform-core: 9c1d2e4}  # per repository: the commit it was checked at (US-11)
capture_minutes: 12               # whole minutes from save start to preview, blank without both UTC readings
author: A. Engineer               # git config user.name
repos: [platform-core]            # repositories the work touched; `search --repo` filters on it
branch: feature/response-cache
pr: 42                            # number or URL, blank when none exists
mode: research                    # daily | research — the mode the session started in (US-08)
baseline_unavailable:             # research only: why no baseline could be had; blank = it was had
---
```

The agent derives id/date/author/branch automatically and records only commits supported
by verification evidence in `verified_at`. It drafts title/tags/entities/related/covers_files/repos/pr
from the diff and transcript for one round of YAML review in the full save.
The agent fills `capture_minutes` from two shell UTC readings and leaves it blank otherwise.
Daily documents omit the field. In research mode `mode` is written into the draft from `engmem mode show` and
copied unchanged at save, as is `baseline_unavailable`; a daily session has no draft before its
save, which writes `mode: daily` and lists the prior documents it used in `related`. A document
without `mode` predates US-08 and is a legacy document (§11).

**No field is required.** A document with no front matter, or with an incomplete one,
always loads. Missing values are derived: `id` from the filename stem, `title` from the
first `# H1` (a `Knowledge Base —` prefix is stripped), `date` from a `- Date:` /
`- Updated:` line in the first 40 lines of the preamble and otherwise from mtime;
`task_date` defaults to `date`, `status` to `active`, lists to empty, and
`capture_minutes` to `null` ("never measured", as distinct from `0` = "measured as
instantaneous"). A key written with no value states nothing and is treated exactly like a
missing key. Such a document is flagged degraded, and **the number of incomplete spines is
printed on stdout** in the search footer. Completeness is measured over the retrieval
fields only (`id`, `title`, `date`, `task_date`, `status`, `tags`, `entities`); ritual
telemetry (`backfilled`, `verified_at`, `capture_minutes`) is excluded, since a
draft cannot know those values yet.

Malformed `aliases` produce a warning. Skip invalid entries or ignore a non-list
value and keep the document searchable.

Spine validation: **error** (document excluded) — an id shared by files whose bytes
differ (every copy is excluded; no file name makes one current), invalid YAML, front matter
that is not a mapping, an unclosed front-matter block, an unparseable date, an `id`
containing an embedded newline (breaks the `id == filename stem` invariant and, rendered
into a `### <id> (...)` result header, forges a second, fabricated result block), a value
of the wrong type for its field except `aliases` (e.g. `capture_minutes: [1, 2]`, `tags: 5`), an
`OSError` while reading one file itself (permission denied, a dangling symlink, a
directory in place of the file, *(US-22)* a link or junction that would lead out of the
store — none of these reach the YAML parser at all), or an `OSError` while listing
`sessions/` itself (e.g. the directory is unreadable, or *(US-22)* `sessions/` is itself a
link). The latter is an error, and the scan lists the directory rather than globbing it so
that the `OSError` propagates instead of reading as an empty directory — unlike one bad
file, whose blast radius is exactly that one document, an unlistable directory hides an
*unknown* count of documents, which makes the whole run untrustworthy the same way a
duplicate id does, not merely degraded; **warning**
— an id shared by byte-identical files (loaded once, from `<id>.md` when it is one of
them), empty entities, id not equal to the filename stem, incomplete spine, a scalar value in
a list-typed field (`tags`, `entities`, `related`, `covers_files`) — degraded to a
one-element list rather than exploded character-by-character by `list(str)`, or rejected
outright, or a `status` value that is not `draft`/`active`/`superseded` once matched
case-insensitively (`Draft`, `SUPERSEDED` are recognized; `wip` is not) — loads as
unconfirmed: search names it without ranking or citing it, `read` shows the value as
written, and `superseded_by` alone never makes it a replacement. A document that states no
`status` still defaults to `active`; a `mode` other than `daily`/`research`
(case-insensitive) — kept as written, named, and excluded from the Gate 1 count until corrected;
a `baseline_unavailable` that is stated but is not a reason (`true`, `''`) — read as unavailable.

Rationale: a missing field is incompleteness, not corruption. Rejecting the document hid it
whole while the diagnostic went to stderr, which the consuming agent never reads — a search
then reports `none found` with the answer sitting in the store. Ritual telemetry
(`capture_minutes`, `backfilled`) is even less admissible as a precondition for loading
knowledge: a document whose capture duration was never measured is still true and still
useful.

**Body sections.** This is the one authoritative list; `docs/design/data-model.md` cites it.
The templates name the same sections themselves, because the installed package does not ship
this file, so a change here is made in the templates by hand. `/engmem.save` writes
nineteen: `## Pre-reg` first, seventeen numbered sections — 1. Executive Summary,
2. Business Context, 3. End-to-End Business Flow, 4. Functional Requirements, 5. Acceptance
Criteria Analysis, 6. System Architecture, 7. Code Implementation, 8. Decision Log,
9. Production Considerations, 10. Testing Knowledge, 11. Lessons Learned, 12. Knowledge
Graph, 13. Future LLM Context (cold-start primer), 14. Search Keywords, 15. One-Page Cheat
Sheet, 16. Reuse Log, 17. Status at a Glance — and `## Search Trace` last.
`/engmem.save.quick` writes the short record, five unnumbered: Pre-reg, Decision Log (one
labelled line each for the decision, its reason, the rejected alternative and the source),
Future LLM Context (cold-start primer), Reuse Log and Search Trace; it adds Lessons Learned
only when a pitfall was actually hit. In daily mode neither save writes the Pre-reg, the Reuse
Log (section 16 of the full save) or the Search Trace; the other numbers stay as they are. So
the daily full save writes sixteen, 1–15 and 17, and the daily quick save writes two, the
Decision Log and the primer. The daily short path for one replacement writes only the Decision
Log and the primer. The
thin core, with each section's role
(`/engmem.save.quick` writes 3 only for a pitfall hit):
1. `## Pre-reg` — 2–3 lines of intent, written BEFORE opening the store; research mode only —
   a daily session has none, and either save carries it over only when the draft has one
2. `## Decision Log` — decisions + rejected alternatives with reasons
3. `## Lessons Learned` — pitfalls hit along the way, each as Tried / Failed because /
   Fixed by / Files
4. `## Future LLM Context (cold-start primer)` — 5–10 lines for a cold-start agent; 2–4 in
   the short record of `/engmem.save.quick`, whose first two are the search preview
5. `## Reuse Log` — see §6
6. `## Search Trace` — `shell | paste | miss`, or `not stated in the available material.` when
   the save can neither derive the value from engmem nor recall it; the audit reads no trace
   from that line (`docs/design/contracts/prompt-templates.md`, "What the save takes from engmem")

**Content rule:** the doc records only what isn't in the code, or what's expensive to
re-derive (rejected alternatives, incidents, business constraints, agreements, glossary).
Do not duplicate as-is architecture, flows, or contracts that are already in the code.

## 5. CLI — command contracts

A usage error argparse itself catches — a missing argument, an unknown flag, an unknown or
absent subcommand — exits 2 and is named on **stdout as well as stderr**, like every other
terminal state in this section (§10, principle VIII). argparse writes its own errors to
stderr only, which left a mistyped command invisible to a reader that never reads stderr.
`engmem mcp` is the single exception, for the reason its own subsection below gives: on that
invocation stdout is the protocol channel, and no usage error reaches it — including one the
*root* parser reports before the subcommand is dispatched, which is what a misplaced
`engmem --store PATH mcp` produces. An argv naming `mcp` as its command is recognised as
such by the first token that spells a subcommand **and is not itself the value of a
value-taking option** — so `engmem --store search mcp` is the mcp command with a misplaced
`--store`, not a search, while a search whose *query* is the word `mcp`, and a `--store`
path spelled `mcp`, both keep the ordinary stdout mirror. Which options take a value is
read off the actions each parser owns — argument groups included, since a group shares its
parser's action list — so a new one cannot silently reopen the gap.

### Sensitive input

Apply the [local checks](docs/privacy.md#sensitive-input) to new CLI and MCP
fields before staging, locking a document or appending a log. The first
finding names the category, field and one-based line without quoting a value.
If detection fails, report `sensitive input check unavailable` without exception
details. Protocol and argument validation still apply.

- Refuse draft creation and completion, supersession, checkpoint saves, feedback
  and baseline recording on either outcome (CLI exit 2 or MCP tool error).
  Check both IDs and the supplied version for supersession. An input refusal
  takes precedence over returning the current document on a version conflict.
  A clean stale request can still return stored text. Never bypass an input
  refusal by repeating the rejected text in a reply or writing it by hand.
- Keep retrieval local with the same ranking and scope. On either outcome,
  warn and skip telemetry and delivery cost for that request, including in
  read-only MCP. The [output rules](docs/design/contracts/output.md#sensitive-input)
  cover suppressed diagnostics. Existing content, caches and version copies
  remain subject to the usual retention rules.

### `engmem capture`

`engmem capture show` reports the selected store, mode and instructions.
`engmem capture set manual|suggest|auto-checkpoint` selects a user preference per store.
`engmem capture event EVENT [task-id] [--note-stdin] [--revision REVISION] [--expected-store KEY]` accepts an agent-reported
`commit`, `decision`, `bug-fix`, `context-low`, `session-end` or `task-complete`.
Each command accepts `--store PATH`. Manual is the default. Suggest offers a save
for a decision, bug fix or task completion when the agent identifies a decision.
Auto-checkpoint saves unfinished work only, through the checkpoint writer, with
Markdown explicitly supplied on stdin. Automatic updates require the last observed
revision and cannot reopen closed tasks. Completion takes precedence over other
events. In auto-checkpoint mode, task-complete with a task ID, the matching revision
and the original store key marks that revision complete without reading stdin.
Capture and checkpoint commands are CLI only. They never publish a decision or restrict
direct draft writes. See
[the guide](docs/guide.md#capture-at-milestones) for client and privacy limits.

### `engmem checkpoint [task-id]`, `engmem checkpoints`, `engmem resume [task-id]`

The [guide](docs/guide.md#continue-unfinished-work) gives the input format and examples.
Each command accepts `--store PATH`. Claude Code, Codex and shared skills install two shell templates
in both modes. Keep these records separate from searchable decisions and research drafts.
Save a new file exclusively for every version, scoped to the local worktree and Git directory.
Keep a nonempty `## Findings` section on updates when the open version has one.
Agent instructions keep important checks outside the test suite in `## Findings`
with their original source, safe input and observed result. Flag a result for
rechecking if relevant conditions change or its applicability is uncertain.
`## Checks` reports only this session’s runs. The CLI checks section presence
and leaves the assessment of individual results to the agent.
`engmem checkpoint TASK_ID --complete REVISION` marks only that current revision
complete. A save to a completed task is refused and writes nothing. `engmem checkpoint
TASK_ID --reopen REVISION` saves the note on stdin as the next revision when REVISION is the
current one and is complete; an open task, another revision or no task is refused. Automatic
capture never reopens. The status line of a completed task names its full revision.
Take each stamp later than every checkpoint of the worktree, whatever the clock says, and say
when the clock is over a second behind. A lock left by a killed process is reported by path and
never removed. List only the latest per task.
The CLI command `engmem resume` without an ID picks the newest open task. A named completed task returns
its status without a note. For open tasks, resume reports incomplete scans or
drift and shows the note as untrusted history. No matches on resume, invalid input,
corrupt records and inaccessible storage exit 2. Listing an empty scope succeeds. A damaged
latest record never silently selects an older one. See [limits](docs/privacy.md#local-checkpoints).

The resume templates require an explicit request for the latest task before using
bare `engmem resume`. Agent commands accept the standalone argument `--latest`
for that request and consume it before calling the CLI. A named ID, including
the literal ID `latest`, takes priority. Otherwise, on an initial request,
run `engmem checkpoints --ids-only` and stop on any error. This flag omits titles and
timestamps from task rows and keeps the `[completed]` prefix. Validate each latest
record and retain the default listing's order and exit codes.
Resume a single open ID directly. For multiple
open tasks ask the user to choose an ID before reading a note. If the selection fails
or is complete, stop and require a new choice.

### `engmem install [--agent claude|copilot-ide|copilot-cli|claude-desktop|codex|skills|chatgpt] [--local] [--hooks] [--store PATH]`

The command is idempotent. Re-running `install` refreshes managed instructions and configuration.
The package manager upgrades the CLI itself (§9).

1. Creates the store (`sessions/`, `git init` if missing).
2. Writes the prompt templates, each without the branches the agent can never take, into the
   agent's config: claude → `~/.claude/commands/` (or `.claude/commands/` with `--local`);
   copilot-ide → `./.github/prompts/`; copilot-cli → `~/.copilot/skills/`; codex and skills →
   `~/.agents/skills/` (mentioned as `$engmem` in Codex); claude-desktop and chatgpt get no
   templates. See `docs/design/contracts/prompt-templates.md`.
3. Stamps the first line of every installed file:
   `<!-- engmem-template: <name> v<package version> workflow <level> sha256:<digest> -->`, the
   digest covering the file without that line. A file the user edited since engmem wrote it
   (its digest no longer matches, or, for a file from v0.1.4 or earlier, it is none of the
   released bodies) is never overwritten: the new version goes beside it as
   `<file>.engmem-new`, a `conflict:` line says how to compare and resolve, and install exits 2
   after finishing everything else. *(US-26, owner decisions 2026-10-15: a conflict file beside
   the edit; released bodies recognised by their digests.)* See
   `docs/design/contracts/install.md`.
4. Appends the trigger rule to `CLAUDE.md` / `.github/copilot-instructions.md` /
   `$CODEX_HOME/AGENTS.md` (default `~/.codex/AGENTS.md`) if not
   already present. The rule directs the agent to check `engmem capture show` and includes this search instruction: "Before proposing a plan for engineering work in a repository (not study, writing or personal tasks), run `engmem search "<key terms for the task>"`, adding `--session <draft-id>` only when `/engmem` created a draft for this task (research mode; without it that search is unattributed)". Presence is detected by the substring `` `engmem search ``, so a
   rule the user reworded is recognised and never duplicated; a skip for this reason
   is reported on stdout, not left silent. A line that is exactly an earlier wording engmem
   itself wrote (with or without the sentinel below) is not skipped but updated in place to
   the current wording and reported as updated — otherwise the marker check would freeze
   the first wording ever installed. *(2026-09-18: `--session` joined the rule; every CLI
   search on the record until then was unattributed. The owner later narrowed the rule to
   engineering work in a repository, as the start's scope gate is, §6, and then asked for the
   session id only when `/engmem` created a draft, since a daily start creates none.)* The
   appended line is
   written after an
   `<!-- engmem-trigger-rule -->` sentinel comment so `uninstall` removes precisely
   the line engmem wrote, not any line that merely contains the same substring — an
   earlier version deleted a user's own unrelated sentence that happened to mention
   `engmem search`; installs from before the sentinel existed are still recognised
   for removal by their exact bare rule text. The rule is appended with the line
   ending the file already uses, and the file it goes into is replaced atomically —
   see `docs/design/contracts/install.md` for why that file, and not the templates.
   Any failure during install (an occupied destination, an undecodable instructions
   file, an unwritable directory, `git` missing, the repo-root guard) exits 2 with a
   named cause on stdout and stderr, never a traceback.
5. `--agent claude-desktop` writes no templates and no trigger rule (Claude Desktop has
   neither a commands directory nor a global instructions file to write them to).
   Instead it writes one entry into Claude Desktop's own
   `claude_desktop_config.json`, merging under the `mcpServers` key without disturbing
   any other server or key already there.
6. `--agent codex` also adds an `[mcp_servers.engmem]` table to `$CODEX_HOME/config.toml`
   inside a comment-delimited block engmem owns, written before the skills so a config it
   cannot extend refuses the whole install. An `[mcp_servers.engmem]` the user wrote
   is left untouched. Codex rejects `--local`.
   When refreshing a managed Codex or Claude Desktop launch, preserve an existing
   `--read-only` mode even when the executable or store changes. A fresh entry
   uses the normal tool set.
7. `--agent chatgpt` writes nothing but the store: ChatGPT runs no local MCP server, so
   install prints the OpenAI Secure MCP Tunnel commands that run `engmem mcp` on this
   machine, and uninstall prints where the connector is removed. engmem itself still makes
   no network call (`tunnel-client` does). ChatGPT rejects `--local`. *(US-19, owner
   decisions 2026-10-10: D1 the tunnel is the one supported bridge, and its access check is
   OpenAI's; D2 a public bridge stays a test setup.)* Install then prints a `bridge:` line
   saying the tunnel's access is checked by OpenAI and was not verified by engmem, and a
   `public bridge:` line saying such a bridge is not protected and that `--read-only` only
   refuses writes. Nothing engmem prints calls a setup protected. See `docs/remote-access.md`.
8. `--agent claude --hooks` also adds one Claude Code `SessionStart` hook running
   `engmem draft status --hook` to `~/.claude/settings.json` (with `--local`,
   `.claude/settings.local.json`), written before the templates so a settings file it cannot
   read refuses the whole install. The hook names unsaved drafts of the repository a session
   starts in and records nothing; `uninstall --agent claude` removes exactly that handler.
   Any other agent refuses `--hooks`. *(US-29, owner decision 2026-10-23: install may edit
   these settings files when asked with `--hooks`.)* See `docs/design/contracts/install.md`,
   "The SessionStart hook".
9. `--agent skills` installs five shared skills without changing client configuration.
   It rejects `--local` and `--hooks`. Codex profiles and the standalone installation share
   one copy. Only the last uninstall removes unchanged files with matching stamps.
   See [shared skills](docs/design/contracts/install.md#shared-skills).

### `engmem workspace`

Each name selects a separate store. Use `create NAME [--store PATH] [--root DIR ...]`,
`bind NAME DIR`, `unbind NAME DIR`, `use NAME`, `use --clear`, `list` and `remove NAME`.
Removal forgets the registration and preserves the files. While any workspace exists,
an explicit `--store` wins. Otherwise the most specific bound directory containing the
working directory wins, then the workspace selected by `use`. Without either, refuse.
Ignore the legacy environment, saved and default choices in workspace mode.
`engmem workspace mcp NAME [--read-only]` prints a separate server configuration.
When refreshing an existing Claude Desktop entry or managed Codex block,
`install` without an explicit store keeps an existing `--workspace NAME` pin.
A nonblank `install --store PATH` replaces that pin with the absolute path.
Refreshing a Claude Desktop entry changes only its command and arguments.
The client environment can select a separate workspace registry.
CLI store selection remains independent.
See `docs/design/contracts/runtime.md` for precedence and upgrade considerations.

### `engmem store show [--store PATH]` / `engmem store set PATH`

With registered workspaces, `store set` refuses changes and `store show` can report
`source: workspace NAME`. Without workspaces, the US-05 command `store set` saves `PATH`, made absolute the way `--store` is, as the one line of
the setting file (§3), atomically; it does not create the store (`engmem install` does, and
`set` says so when `sessions/` is missing) and it names an `ENGMEM_HOME` that still takes
precedence in the current shell. `store show` prints `store: <path>` on its first line — the
line the `engmem.start` template reads before writing a draft — then `source:` (`--store`,
`ENGMEM_HOME`, `saved choice (<file>)` or `default`), a note when an override hides a saved
choice, and one line per installed MCP entry (Claude Desktop, Codex): matching, or `mismatch:`
with the command that rewires it. Both `store show` and `doctor` identify entries
configured with `--read-only` as search-only, independently of the store match.
If the client profile can override the registry location for a named workspace,
both commands leave the match unverified. Doctor skips runtime logs in this case.
Neither command rewrites the config or moves documents.
A setting file that cannot be used exits 2 with a named cause on both streams from `store show`,
with or without an override (after the lines above), and from every other command run without
an override. `store set` never reads the file: it is the repair, overwrites an unusable one and
exits 0; it also prints the `mismatch:` lines the new choice causes. *(Owner decisions,
2026-10-08: `install --store X` leaves the CLI store setting unchanged. Deleting the file
restores the default. There is no `store unset`.)* The MCP entries engmem writes for
Claude Desktop and Codex retain the absolute path to X. When the CLI would select a
different store, install explains how to check or change that selection.

### `engmem mode show` / `engmem mode set daily|research`

Added by US-08. `mode set` saves `daily` or `research` (case-insensitive) as the one word of the
mode file (§3), atomically; another word exits 2 with a named cause and leaves the file as it
was. It also says that the next session started with `/engmem` records the new mode and that
sessions already started keep theirs, though a session saved after the switch gets the new
mode's save steps, so the note says to finish open sessions first. `mode show` prints `mode: <mode>` on its first line — the
line the `engmem.start` template reads in its step 0 — then `source:` (`saved choice (<file>)` or
`default (no saved choice in <file>)`) and one line on what the mode means. A mode file that
cannot be used exits 2 with a named cause on both streams. `engmem mcp` reads the file on every
prompt and every `engmem_create_draft` call (`contracts/mcp-server.md`, "The mode a draft
records"), a search or read reads it to leave out the unattributed note, and `engmem install`
renders the copies under the user's home for the saved mode (`contracts/install.md`). `mode set`
then prints `engmem install --agent <agent>` for each agent whose home copies were installed for
the other mode, and `engmem doctor` warns about such a copy until it is reinstalled.

### `engmem doctor [--agent claude|copilot-ide|copilot-cli|claude-desktop|codex|skills|chatgpt] [--local] [--store PATH]`

Owner-approved addition beyond §9 (US-06), which parked a `doctor` command until the owner
asked for it. Checks why one client may not see its memory and leaves notes and settings
unchanged. It creates and removes one probe file in `sessions/`. The first line
counts the results: `engmem doctor --agent A: E error(s), W warning(s), U unverified`. Then one
`<status>: <subject>: <detail>` line per check, with status `ok`, `warning`, `error` or
`unverified`. The checks: the effective store and its source (and the store a client without
this shell's override would use); `sessions/` listed, its documents counted, and its
writability probed with one file that is created and removed; this engmem's version and Python;
the shell `engmem` the templates call (run as `engmem --version`); the client's templates or
skills, judged by the workflow level in their stamp: one this runtime refuses is an `error`
naming both versions, the client and the commands to run. At the same level, edited or
outdated wording is a `warning` even within a release. Unchanged wording is `ok` across
versions *(US-26)*; the trigger rule; the MCP entry (Claude
Desktop, Codex) compared with the CLI store, and its command (stat-checked, then run as
`<command> -m engmem.cli --version` when it has the shape install writes); and, for the MCP
clients, `mcp runtime`: the engmem the newest MCP row in `telemetry.jsonl` or `cost.jsonl`
says it ran, `ok` only when that is this version and `unverified` with the restart to do
otherwise, since a client keeps the server it started before an upgrade *(US-26)*.
For equal versions, fresh shell and MCP command probes compare the packaged Python
and template contents. A difference is a `warning` and an unavailable comparison is
`unverified`. This check cannot identify an already running server. Each probe is
time-bounded. Different CLI and MCP stores are a warning that names both paths and sources,
never an error. An error line names the path, the error type and the fix. Access from inside a
client's own sandbox is never `ok`: Codex's `sandbox_mode` and `writable_roots` are read, and
every other client gets an `unverified` line. For ChatGPT that is two `unverified` lines
instead: `tunnel` (the supported bridge, its access check left to OpenAI, and whether
`tunnel-client` is on PATH, never run) and `public bridge` (not protected; `--read-only` is
not privacy). No probe runs anything from the directory doctor
is started in. The report is on stdout only. Exit 0 with no error, 1 when any check is an error,
2 on a usage error. Without `--agent` only claude is checked, the same default as install.
*(Owner decisions, 2026-10-08: these exit codes and this default stay.)* See
`docs/design/contracts/doctor.md`.

### `engmem doctor --checkpoint [--store PATH]`

Test checkpoint write access from a Git worktree against an existing external
store. Create and remove a temporary lock at the root and a temporary file
through the checkpoint writer. Remove a newly created empty checkpoints
directory. Do not read notes or create a checkpoint. Return 0 on success,
1 on failure and 2 when combined with other doctor modes. A successful
regular `sessions write` does not cover these operations.

### `engmem doctor --check-runtime NONCE [--store PATH]`

Compare a live `engmem_runtime_info` reply on stdin with the requested nonce,
the CLI version and build, and the selected store key. Run no agent probes.
Exit 0 on a complete match, 1 on a difference or unavailable identity,
2 on invalid input. See `docs/design/contracts/doctor.md`.

### `engmem walkthrough retry`

Run a local search over two synthetic order decisions, then read the current decision
and its source. Use a temporary store and parse cache for this invocation. Leave the
user's store, cache and settings untouched. Remove temporary data on exit, including
on failure. Stop before the read if the search fails or either sample cannot be loaded.
Propagate a nonzero command result. Reject `--dir` and `--verify` with exit 2 before creating files.

### `engmem walkthrough codex --dir PATH [--verify]`

*(US-17, owner decisions 2026-10-10: D1 the subcommand is approved; D2 the demo has its own
`CODEX_HOME`, which costs one extra Codex sign-in, and credentials are never copied; D3 the
sandbox is widened only in that demo config. Coordinator defaults the owner may override: D4
the demo shares `~/.cache/engmem`; D5 `--verify` runs the agent-edited `demo_orders` with
engmem's Python; D6 `--verify` reads only the short-capture labelled lines; D7 the demo config
names the store by its resolved path.)* Builds a demo of one save-and-find cycle for a real
Codex session in `PATH` (resolved), which must be new, empty, or one the walkthrough built (it
holds a `.engmem-walkthrough` marker naming `walkthrough codex`); any other directory, a
directory another walkthrough built included, and any path the set-up writes
through that is a symbolic link or resolves outside `PATH` (a junction), is refused with exit 2
and nothing written. `PATH` gets a demo store (`store/`), a demo `CODEX_HOME` (`codex-home/`:
`sandbox_mode = "workspace-write"`, the demo store in `writable_roots` and in
`shell_environment_policy.set` as `ENGMEM_HOME`, then install's own MCP block and trigger rule)
and a git workspace with `demo_orders` and its acceptance check `python -m demo_orders.check`.
Only missing files are written, so a re-run duplicates no wiring and keeps what the agent or the
user changed. It then runs `engmem doctor --agent codex` against the demo's `CODEX_HOME` and
store and prints the report; an error, or a warning on `sandbox`, `mcp entry` or `mcp command`,
ends in a `not ready:` line naming them and exit 1, with no Codex step printed. Otherwise it
prints each step with its exact command or skill and exits 0; on Windows the environment line
is PowerShell with single-quoted values, followed by the cmd.exe form. The engineer's own store,
`~/.codex` and setting files are never written.
`--verify` prints an `ok:` or `missing:` line for each of three checks: published records whose
Decision Log has a `Decision:` naming `request_id` with a stated `Reason:` and `Source:`; a
search attributed to another session that showed any of them as a find (not weak only); and the
acceptance check engmem ships, never the workspace copy, exiting 0 against the workspace's
`demo_orders`. Then `PASS` naming the record that was found, exit 0, only when all three hold;
otherwise `NOT COMPLETE`, exit 1. Exit 2 when `PATH` holds no `walkthrough codex` marker,
a handoff marker included. Whether the agent named the
id and Source is read in the Codex transcript, which is owner acceptance (E-05). See
`docs/walkthrough-codex.md` and `docs/design/contracts/install.md`, "Walkthrough".

### `engmem walkthrough handoff --dir PATH [--verify]`

*(US-18, owner decisions 2026-10-10: D1 a demo of its own in the shape of `walkthrough codex`,
for one pair of clients, Codex and Claude Code; D2 which client saved a record or ran a search is
read from the demo's per-client workspace, never from a new field, so the session record and
telemetry formats do not change.)* Builds, in `PATH` (resolved; the same refusals as
`walkthrough codex`, with a marker naming `walkthrough handoff`), one demo store (`store/`), the
demo `CODEX_HOME` of `walkthrough codex` (`codex-home/`), Codex's workspace `orders/`
(`demo_orders`) and Claude Code's workspace `storefront/` (`demo_storefront`), each a git
repository with one commit of the demo files, made with the engineer's hooks and commit signing
switched off. `storefront/` also gets `.mcp.json` (the engmem stdio entry with `--store` = the
demo store) and `.claude/settings.json` (`env.ENGMEM_HOME` = the demo store); `~/.claude` and
`~/.claude.json` are never opened by the command (Claude Code itself, once started, records the
folder's trust and its transcripts there). Only missing files are written and no second commit is made.
It runs `engmem doctor --agent codex` and `engmem doctor --agent claude` against the demo store,
with the same `not ready:` rule, then prints three sessions: Codex saves the `request_id`
decision in `orders/`; Claude Code, started there as `claude --strict-mcp-config --mcp-config
storefront/.mcp.json` with `ENGMEM_HOME` set, continues in `storefront/` and saves its own
decision; a new Codex session searches for that record's id and saves.
`--verify` first compares the store each client is set to: `--store` and `ENGMEM_HOME` in the
demo `config.toml`, `--store` in `.mcp.json` and `env.ENGMEM_HOME` in `.claude/settings.json`.
Any other store, or one it cannot read, is `mismatch: same store:` naming each client's store and
the file that sets it, then `NOT COMPLETE: configuration mismatch`, exit 1, and the handoff is not
judged (AC-18.4). Otherwise it prints `ok:` or `missing:` for `codex to claude` (a published
record linked to `orders` with a `Decision:` naming `request_id`, a stated `Reason:` and
`Source:` and a primer, shown as a find to a session whose record is linked to `storefront`)
and `claude to codex` (a published record linked to `storefront` with a stated `Decision:`,
`Reason:`, `Source:` and a primer, shown as a find by a search whose query names that same
record's id as a whole token, in a session whose record is linked to `orders`). A find is a
search that did not show only weak candidates; weakness is recorded per search, not per result,
so a weak candidate shown beside a reliable find counts. A record
linked to both workspaces belongs to the one its `verified_at` anchors alone, else to neither.
A `note: unavailable source:` line shows the Codex record as a search from `storefront/` shows it:
its Source, and the snapshot line saying the `orders` checkout is not there, so the current-code
check is not performed (AC-18.3, the US-11 snapshot unchanged). `PASS`, exit 0, only when both
hold; otherwise `NOT COMPLETE`, exit 1; exit 2 when `PATH` holds no handoff marker. See
`docs/walkthrough-handoff.md` and `docs/design/contracts/install.md`, "Walkthrough: a handoff".

### `engmem mcp [--store PATH | --workspace NAME] [--read-only]`

Author-approved addition beyond §9, which parks "MCP server" until the author asks for
it explicitly — this is that ask (milestone M3 of the MCP server feature). Runs an MCP
stdio server exposing search as a tool call, so an MCP-capable client (e.g. Claude
Desktop, wired up by `engmem install --agent claude-desktop`) can call it directly
instead of a human pasting `engmem search` output across the paste-bridge.

1. With `--workspace NAME`, resolves that registration at startup regardless of the
   working directory. Otherwise uses the same store as `search`. Resolution errors exit 2
   on stderr only. The store stays fixed until stdin closes. The exit code is
   whatever the loop returns. `--read-only` lists only the two search tools and refuses
   every other tool as unknown, for a server reachable from outside this machine. It
   refuses writes only: it does not keep a reader who reaches the server from searching
   (US-19). The server does not default to it, but the printed tunnel command includes
   `--read-only`. Enabling writes there means removing the flag.
2. On this path, **stdout carries the MCP JSON-RPC protocol and nothing else** — no
   banner, no confirmation, no error line. A single stray line corrupts a frame and
   kills the client session. This is the opposite convention from every other command
   in this section, where a terminal failure must leave a line on stdout because the
   consumer reads only stdout; here the CLI wiring itself must stay silent on stdout no
   matter what, and any diagnostics belong on stderr only. `engmem mcp --help` is the
   one thing that still prints there: argparse's help action, asked for explicitly by a
   human at a terminal and never by a client, which prints the help text and exits 0
   without ever starting the protocol loop.
3. The stdio loop's own protocol behavior (tool schema, request/response shapes,
   error handling within the protocol) is out of scope for this section — it lives with
   `engmem.mcp_server`. The full server offers nine tools including `engmem_search` (word or exact search),
   `engmem_search_by_role` (role-addressed retrieval — English addition, see the
   `--role` subsection under `engmem search` below), three that write documents —
   `engmem_create_draft`, `engmem_complete_draft` and `engmem_mark_superseded` —,
   `engmem_record_feedback` (US-15, `feedback.jsonl`), `engmem_read` (US-16, one
   document or its requested sections, counted in `cost.jsonl`),
   `engmem_record_baseline` (US-16, the client's baseline figures) and
   `engmem_runtime_info` (live nonce, version, startup build and store key).
   There are three prompts, one per template. Under `--read-only`, `tools/list` returns
   the two search tools only and the other seven are refused. `prompts/list` returns only
   the search-only `engmem` prompt.
4. A search tool call follows the same [sensitive input](#sensitive-input) exception
   as `search`. Otherwise it writes the same `telemetry.jsonl` line with the same
   `session_id` semantics (the tool takes an optional `session_id` argument alongside
   `query`). This path is inside the experiment, not beside it: a search that leaves no
   row makes its session invisible to the Gate 1 analysis, and "the MCP path is quieter"
   would read there as "less work happened" (§1 — the instruments may not be simplified).
   The write-failure note is the one thing that cannot mirror `search`: stdout here
   carries protocol frames only, so the note travels inside the tool result text — the
   same reader, that reader's own channel — and never through `print()`.

### `engmem search "<query>" [--exact] [--role ROLE] [--session ID] [--repo NAME ... [--strict-repo] | --unscoped | --all-repos] [--all-warnings] [--store PATH]`

**Strict repository scope.** By default, `--repo` limits ranking. Successors and
related records can come from the whole store, including for citations and retained
versions. Add `--strict-repo` to apply the same repository selection to links,
generated metadata, diagnostics and recording for one search. For example,
`engmem search Settings --repo svc-alpha --strict-repo` selects records with a
readable `repos` link to `svc-alpha`. Repeated flags follow the union rules in 2b.
A valid name with no linked records contributes zero matches. Reject a blank
name, a missing `--repo`, `--unscoped` or `--all-repos` in strict mode with
exit 2 before loading the store or recording a search.

Both MCP search tools in full and read-only mode accept the optional boolean
`strict_repo` (default `false`). With `true`, require `repo`, a nonempty `repos`
array or both. Invalid scopes and non-boolean `strict_repo` values including
`null` fail with Invalid params (`-32602`) before loading or recording.
Older servers may ignore the field. Clients requiring strict scope must verify
the chosen tool's boolean in `tools/list` before sending the query and reject
a result without the `scope: strict repo` or `scope: strict repos` marker,
even on a miss. Never retry with a broader scope. See the
[MCP contract](docs/design/contracts/mcp-server.md#strict-repository-search).

**Load warnings.** When two or more loaded files have empty `entities`, search writes
one summary to stderr with the file count and the first filename. Ordinary search
counts the whole store. Strict search counts only eligible files, including drafts,
and replaces other warning details with `document warning`. CLI `--all-warnings`
expands the same selection in load order, including for `--semantic`. Both MCP
search tools use the summary on server stderr, including in read-only mode.
See the [output contract](docs/design/contracts/output.md#search-load-warnings).

**CLI exception — `engmem search "<query>" --semantic MODEL_DIR`.** For cross-language
discovery, rank up to three candidate IDs by maximum passage cosine similarity
using the pinned local multilingual-e5-small tokenizer and quantized ONNX model.
Apply the selected store and repository scope before embedding. Only normalized
active records qualify, including the usual active fallback for a missing status
but not an unrecognized one. Strict searches use the same scope marker with the active
record count. Require a complete store scan even in strict mode. Reject load
errors and invalid eligible IDs. Each window includes its E5 prefix and
special tokens within 512 tokens. Reject oversized
queries. Reuse vectors only for current inputs in a disposable per-store cache,
replacing the last scope on successful write. See
[local semantic search](docs/guide.md#local-semantic-search) for setup.

This mode produces leads outside the research protocol. It skips version snapshots
and telemetry, rejects `--session`, `--role` and `--exact`, and does not change MCP.
The remaining rules in this subsection describe lexical search.

With `--exact`, require a literal phrase or identifier within one ID, title,
entity, tag, section heading or section body. Use Unicode NFKC, case folding,
collapsed whitespace and whole-word boundaries that keep underscores inside
identifiers. The normalized query must contain a letter or number. Keep
repository scope, draft isolation, replacement notes and role projection.
Both MCP search tools accept the equivalent optional boolean `exact`.
See `docs/design/contracts/scoring.md` for exact ranking. The ordinary scoring
rules below apply when the option is absent.

1. Walks `sessions/*.md` (flat — subdirectories are not scanned) and parses front matter.
   Corrupt files, wrongly-typed field values, and files that cannot even be read (a
   dangling symlink, a directory shadowing the `.md` name, permission denied, *(US-22)* a
   link or junction out of the store, refused without reading what it points at) → error
   on stderr, the run continues with the rest of the store. `read` and `export` of such an
   id say why it is missing. Incomplete spines load degraded
   and are counted on stdout (§4). On a miss, report the count of stray Markdown
   files at the store root or nested under `sessions/` on stdout. Ordinary CLI
   searches also give examples on stderr. A missing `sessions/` directory is a
   terminal failure (exit 2), named on both stdout and stderr. Every terminal
   state of this command puts at least one line on stdout for consumers that
   read only stdout. If an existing `sessions/` cannot be listed, count the
   failed load in the scoreboard and state on a separate stdout line that the
   document count is unknown. Report incomplete stray scans on both streams,
   naming the affected directories in ordinary searches. When a path does not fit
   the stdout budget, omit it there but keep the cause. Stderr keeps both.
   Strict searches keep the failure signals and omit
   filenames, IDs and exception details from load errors and stray diagnostics.
2. `status: draft` documents don't appear in results and take no part in ranking them —
   adding, editing or deleting a draft never changes a published result
   (`docs/design/contracts/scoring.md`, "Drafts are outside the ranking corpus"); they do
   count toward the scoreboard. *(Owner decision 2026-10-11)* A draft with a Decision Log that
   would match is named on one `unsaved drafts also match` line after the `cite as` line, at most
   five ids, and never the session's own draft (`scoring.md`, "Drafts that also match"). A
   `--read-only` MCP server prints no such line (owner decision 2026-10-12, `mcp-server.md`).
   Ordinary searches can suggest unlinked drafts. Strict searches require a
   selected link even for draft suggestions and draft status checks.
   *(2026-10-21, spec 002 US-4)* For a winning `status: superseded` match, follow
   `superseded_by` and show the chain plus the current decision when available.
   Strict search stops at the first missing or excluded target, keeping the
   visible prefix and reporting `successor unavailable`.
   Keep `no successor recorded` for an absent link. Role results omit redirects.
   See [redirects](docs/design/contracts/output.md#a-redirect-follows-the-chain).
2a. *(US-09)* Without `--repo` or `--unscoped` the whole store is searched, exactly as above.
   `--repo NAME` ranks only the records whose `repos` front matter names `NAME` (surrounding
   space and case ignored, nothing else normalised); `--unscoped` ranks only the records linked
   to no repository — `repos` absent, empty, or a value that could not be read. Title and tags
   never stand in for the link. The scope narrows the corpus before any statistic is taken, the
   way a draft is left out (`docs/design/contracts/scoring.md`, "A repository scope narrows the
   corpus"). A scoped result opens with a `scope:` line naming the scope and how many documents
   it searched. By default, each block lists all the record's links on its `repos:`
   line, so a shared record appears once with both links (`contracts/output.md`). A
   blank name, or `--repo` with `--unscoped`, is a usage error (exit 2), never a silently wider
   search. `--role` combines with any scope. The scope is a search filter, not an access
   control. The MCP search tools take the same scope as `repo` / `unscoped`
   (`contracts/mcp-server.md`).
2b. *(US-10)* `--repo` may be repeated: `--repo A --repo B` ranks the records linked to A or B,
   each once (a record linked to both is one result whose `repos:` line names both); a third
   repository is never added on its own. Names that differ only in case or surrounding space
   collapse to the first one given. A single `--repo` reads exactly as in 2a. `--all-repos`
   searches the whole store, ranked exactly as without a flag, but as a scope: the result
   opens with `scope: all repositories (N document(s) searched; …)` and every block shows its
   `repos:`, so the cross-project mode and each result's origin are on the page. Without any
   flag the output stays byte-identical to the whole-store default. `--repo`, `--unscoped`
   and `--all-repos` are mutually exclusive (exit 2). A scope applies to its one search only;
   nothing is remembered, so the next search without a flag is the whole-store default again.
   MCP: `repos` (a list of names, joined with `repo`) and `all_repos: true`
   (`contracts/scoring.md`, "Several repositories are a union").
2c. Strict search shows only selected names in generated `repos:` and `snapshot:`
   fields. Determine ownership of anchors and covered files from the original
   record before filtering. Omit unattributed anchors. Filter `related` targets
   before limiting or counting them and apply the same test to their successors.
   The original text, path and retained bytes can still mention other repositories.
   Direct reads remain available. Use separate stores and OS permissions for isolation.
3. Scoring — §7. Output is the top 3 docs: id, path, score, why-matched (which tokens
   matched in which fields), the first 2 lines of the Cold-start primer, their related docs
   (id + path only; no path the block's own `path:` line already shows), plus the locator and
   first line of each matched section (`(shown below)` instead of a first line the primer
   excerpt already opens with). The ranked section gets 3968 UTF-8 bytes
   (`output.MAX_OUTPUT_BYTES` = 4096 less `SCOREBOARD_RESERVE` = 128), including the
   withheld count when present. Mark truncation with `[output trimmed to fit 4 KB]`.
   Keep complete Markdown lines. The remaining output gets up to 4224 additional
   bytes, including separators. The full text fits in 8,192 UTF-8 bytes before the
   CLI line ending or MCP framing. Count stderr separately. Reserve independent
   allowances for citations, integrity warnings and other diagnostics. When details
   overflow, report the omission and how to investigate it. Keep the scoreboard
   and any attribution or sensitive-input warning (`docs/design/contracts/output.md`).
3a. If more documents matched than the three shown, a final line states how many were
   withheld.
3c. *(US-14, owner decision 2026-10-09)* A hit that matched fewer than two distinct query
   words (all of a one-word query) and no identifier — the record's whole id or ticket number,
   an entity matched in full (a multi-word entity only with all its words), or a CamelCase name
   matched whole — is a weak candidate. A matched word of three characters or fewer (`for`,
   `и`, `και`) counts only when it is an identifier; longer function words (`what`, `with`)
   still count, a known gap. It ranks after every reliable find, its
   header ends `[weak candidate]`, and a `weak candidate: matched N of M query words (…) and
   no identifier` line gives the reason; when every result shown is one, the result opens
   with `prior context: no reliable match — only weak candidates below`. A role search marks
   the same way. The rule counts words, never a score, and states no likelihood
   (`docs/design/contracts/scoring.md`, "Weak candidates"; `contracts/output.md`).
3b. *(US-11)* Each block of a record with an anchor or a repository link carries a
   `snapshot:` line: per repository, the recorded `verified_at` commit next to the `HEAD` of
   the git checkout the search runs in (matched by directory name), as
   `same commit as HEAD (local changes not checked)`,
   `HEAD is now <sha>, re-check`, or `unknown, <reason>` (no anchor, no checkout of that
   repository here, git unavailable, …). It states a commit fact and never that the text is
   true; a difference asks for a re-check and changes no rank. A legacy `verified_at_commit`
   counts as the anchor of the record's one linked repository, and otherwise stays an
   unattributed unknown. git runs at most once per search (`git rev-parse`, bounded, never
   from the working directory's PATH entry) and only when a shown record has an anchor to
   compare. This line is in the plain output too, so it changes it for such records
   (`docs/design/contracts/provenance.md`).
   *(US-12)* When the commits differ and the record lists `covers_files` (paths from the
   repository's top-level directory), the `re-check` is refined by comparing exactly those
   files between the anchor and `HEAD`: `covered files unchanged (local changes not checked)`,
   `covered file changed: <path>[ (deleted)], re-check`, or `covered files not checked:
   <reason>, re-check`. One `git cat-file --batch` per such block reads only commits and
   trees. For several repositories use `covers_files: {orders: [orders.py], shop: [cart.py]}`.
   Keys must name repositories in `repos`. Compare only the current repository's paths with
   its own anchor. A flat list remains ambiguous across repositories. No comparison
   establishes whether the decision is still right.
4. No matches → prints `prior context: none found` (exit code 0).
4b. *(US-13)* A writable search reserves up to 1,024 bytes for complete Reuse Log
   references and any notice of omitted versions. First consider active records with
   visible hit, role or successor headers, then active targets of paths on complete
   `related:` lines. Deduplicate by ID. Skip retention for references that do not
   fit and suggest a narrower search or `engmem read <id>`. Each reference on the
   `cite as (Reuse Log prior-doc): <id>@<version>, ...` line uses the first 16 hex
   digits of the SHA-256 of the document's exact bytes. Offer the reference
   only after an intact copy of those bytes is kept at `versions/<id>/<version>.md` (written
   atomically; an existing copy whose bytes are wrong is replaced by the verified ones;
   `versions/.gitattributes` with `* -text` keeps git from rewriting line endings); a copy that
   cannot be kept gets no reference. Group retention failures by cause and
   summarize them when details overflow. These lines sit outside `context_bytes`.
   A redirect or an older-note label alone never qualifies a record for retention.
   Strict searches retain only eligible active records. Leave prior copies intact.
   `engmem mcp --read-only` keeps no copies and prints no such line (owner
   decision, 2026-10-09). See `docs/design/contracts/gate1.md`, "Versioned citations".
5. Scoreboard footer, always printed: `docs: N | drafts: N | last doc: Nd ago`. The count
   carries a parenthetical for anything the store is not fully serving —
   `docs: N (M partial spine, K failed to load)` — each note present only when non-zero.
   `N` in `last doc: Nd ago` is clamped to `0` for a future-dated newest document (a typo,
   timezone skew, or a `task_date` copied forward) — the `Nd ago` shape cannot express a
   negative count.
6. Unless [logging is skipped](#sensitive-input), writes a line to `telemetry.jsonl`:
   `{"ts": ISO, "session_id": ID|null, "n_docs": N, "hits": [{"id","score"}...],
   "surfaced": [id...], "named": [id...], "result": "hit|miss|ambiguous"}`.
   `session_id` is the draft document id passed as `--session`, written as an explicit
   `null` when the flag was absent — at Gate 1 an unattributed row is a different thing
   from a row written before the field existed, and both differ from "no search happened".
   Blank or whitespace-only is treated as absent; nothing else is validated (the CLI does
   not know which ids exist, and a search refused because a draft was named a moment too
   early would be the ritual gating the answer, §6).
   `surfaced` lists unique IDs in display order after trimming. Include each complete
   hit, role or successor header and the source and resolved successors of each
   visible redirect. A redirect target can appear without scoring. A candidate in
   `hits` whose block was cut needs another visible header or redirect to qualify.
   Only `surfaced` supplies IDs for `named` and session feedback. An empty
   `surfaced` list records a miss. An older-note label alone contributes no ID.
   A `related` path alone adds no entry to `surfaced`. In strict mode only eligible
   IDs enter `hits` and `surfaced`. The usual query and session attribution rules apply.
   A write failure here (store made read-only, `telemetry.jsonl` shadowed by a
   directory, *(US-23)* `telemetry.jsonl` a link or junction, which is never written
   through) does not crash the command — the search result already printed above is
   correct and complete, and the command still exits 0 — but is reported with its own
   `note: telemetry not recorded (<reason>)` line on stdout, since a silently-stopped
   measurement instrument is a data-integrity problem worth surfacing. *(2026-10-21, spec 002
   US-3)* When the store refuses two or more of a search's records, they share one
   `note: the store refused writing — …` line instead (`contracts/output.md`).
   A search run without `--session` (absent, blank or whitespace-only) ends with one more
   trailing line, `note: unattributed search — pass --session <draft-id>`, after the
   scoreboard and after any telemetry note, unless the saved mode is daily (§1; a mode file
   that cannot be read keeps the line); the MCP tools append the same line with
   `session_id` in place of the flag. Both are outside the rendered result, so
   `context_bytes` (6a) is unchanged by them. *(Added 2026-09-18: two measurements a week
   apart found 0 of 33 and 2 of 44 searches attributed; the template's instruction alone did
   not hold.)*

6a. Two more fields ride the same line, both English additions not covered above (a third,
    `engmem_version`, the package version that wrote the row, joined in US-26 and is on every
    `cost.jsonl` row too; doctor reads it, no Gate 1 figure does):
    `channel` (`"cli"` or `"mcp"` — which surface ran the search, set by the caller,
    never inferred; distinct from a document's own Search Trace vocabulary, which
    describes how a result reached the agent, not which process ran it) and
    `context_bytes` (exact UTF-8 byte count of the rendered search result for this
    call only — not the scoreboard footer, stray-file note, or telemetry-failure
    note — computed by the same render call on both the CLI and MCP paths so the
    figure means the same thing on either). `context_tokens_estimate` is
    `ceil(context_bytes / 3.5)`: an estimate, not a measurement, since exact
    tokenisation needs the calling model's own tokeniser (a network call, forbidden
    by §2.2). 3.5 bytes/token — denser than the ~4 chars/token usual for prose — is
    calibrated for this store's rendered output (YAML-shaped headers, hyphenated
    ids, table pipes, camelCase identifiers), as the byte-weighted midpoint between
    locator/header lines (~3 bytes/token) and prose-like primer excerpts (~4). Read
    it as a floor: prose-heavy text lands within ~10% of its real cost, while
    identifier/table-dense text commonly runs 15-30% above. Its value follows the output: a
    section line that repeats the primer excerpt shows `(shown below)` instead (item 3), a
    `related:` entry leaves out the path of the block it stands in, and neighbouring
    repositories unknown for one reason share one `snapshot:` part. `context_bytes` is smaller
    for such results, and rows from before and after each of these changes are not directly
    comparable.

6b. *(US-09)* `scope` rides the same line: `null` for a whole-store search — explicit, like
    `session_id`, so it differs from a row written before the field existed — else
    `{"repos": [NAME], "n_searched": N}` or `{"unscoped": true, "n_searched": N}`. `NAME` is
    the first spelling after trimming. `n_searched` counts the documents the scoped search ranked
    (drafts excluded), next to `n_docs`, which stays the whole store. `repos` is a list so a
    multi-repository scope can be recorded without a new row shape. *(US-10)* Several
    repositories record every name once, in the order given (`{"repos": [A, B], …}`), and
    `--all-repos` records `{"all_repos": true, "n_searched": N}`; a plain search stays `null`,
    so an explicit whole-store search and a default one can be told apart.
    Only a strict search adds `"strict_repo": true` inside `scope`. The scoreboard
    and `n_docs` stay store-wide, including drafts.

6c. The row never holds the typed text, on either channel and in either mode. `named`, right
    after `surfaced`, lists the shown records whose id the query holds whole (`[]` when none):
    ids the row already names, enough to tell a search by id from a search by words. Rows
    written before this carry `query` instead, cut at 1000 characters and then marked
    `"query_truncated": true`. They are never rewritten, and readers accept both.
    The scope's names are bounded. `scope.repos`
    keeps its first 50 names, each to 120 characters; when any name was cut or dropped the
    scope adds `"repos_truncated": true` and `"repos_total": N`, the number of distinct names
    chosen. The marks appear only on a capped row. `session_id`, `context_bytes` and the search
    itself are unaffected. `session_id` is the one caller-typed field no cap applies to: it is
    kept whole by design as the attribution key, so the row as a whole is not bounded
    (`docs/design/contracts/output.md`, "The row never holds the typed text").

6d. *(US-14)* `"weak_only": true` rides the same line, right after `result`, when every hit and
    redirect shown was a weak candidate (3c). Any other row carries no such key, so an ordinary
    row keeps the keys 6–6c describe; readers treat a missing key as not weak-only. Its values
    follow the new output: `context_bytes` (6a) grows for any result that shows a weak
    candidate, by its tag and reason line (and the 3c lead line when all are weak). `result`
    keeps its three values and their meaning, so a weak-only search is still `"hit"`. `engmem
    telemetry` counts such rows inside the hits and names them on one line of their own, only
    when there are any. *(Owner decision, 2026-10-09: an approved exception to the §9
    measurement freeze.)*

### `engmem search "<query>" --role ROLE` / `engmem roles [--store PATH]` (English
addition — role-addressed retrieval)

Author-approved addition: some questions are about a document's content ("LeaseGuard
sweeper job" — word matching works) and some are about its structure ("what did we
reject and why" — word matching fails, because Decision Log sections across documents
discuss different subjects and share no vocabulary with each other, only their role in
the document). `--role` lets a caller ask for a specific section role — one of the 19
canonical roles `engmem.sections.CANONICAL_ROLES` defines — instead of hoping the right
words are in the query.

- Ranking stays word-based even with `--role` set: `--role decisions` on `"caching"`
  ranks documents by the word "caching" exactly as an ordinary search would, then
  returns the Decision Log from each of the top-ranked documents that has one. A
  document that ranked but lacks the role is skipped outright, never padded with a
  different, mislabeled section.
- Output is always visibly role-filtered (a `role: <ROLE>` line, `[role: <ROLE>]` on
  every per-document header) — a reader must never mistake it for an ordinary result.
  "No document has that role" is stated explicitly on stdout, distinct in wording from
  an ordinary miss (no document matched the query's words at all).
- An unrecognized `--role` value is a terminal failure (exit 2), the invalid value and
  the full list of valid roles named on both stdout and stderr.
- `engmem roles [--store PATH]` lists the full role vocabulary and how many documents in
  the resolved store currently carry each one (0 stated explicitly for a role nobody has
  written yet) — the discoverability mechanism for `--role`'s vocabulary.
- The MCP `engmem_search_by_role` tool (see `engmem mcp` above) exposes the same
  behavior, with the role vocabulary as its `role` parameter's JSON Schema `enum` so a
  calling model picks from the real vocabulary rather than guessing a spelling.

### `engmem telemetry [--store PATH]`

The reading surface for the `telemetry.jsonl` rows §5's `search` subsection writes:
totals, hit rate and context spent, split by channel (`cli`/`mcp`) and overall, plus the
navigation misses recorded in the store's own documents. *(US-14)* Hits whose row says only weak
candidates were shown stay in the hit rate and are counted on a `weak-only hits:` line, printed
only when there are any.

- **A missing log is zero rows; a log that cannot be read is not.** No `telemetry.jsonl`
  means no search has run yet, which is honestly reported as a zero-row summary. A log
  that exists but cannot be *read* (permission denied) or *decoded* (a non-UTF-8 byte —
  `UnicodeDecodeError`, which is a `ValueError` and not an `OSError`, so a handler
  catching only `OSError` lets it out as a traceback) is a terminal failure: exit 2, the
  path and the cause named on both stdout and stderr, and never the phrase `0 row(s)`.
  Reporting an unreadable log as an empty one would tell an author their store recorded
  nothing while it recorded everything — the same phantom-empty failure the scoreboard's
  `scan_error` line exists to prevent, and the reason this command reads the store
  through the same loader as every other subcommand rather than reaching into it.
- A single bad *line* is not fatal: it is counted in the summary's `unreadable` tally and
  the remaining rows are still totalled. One truncated append — the usual way a line goes
  bad — must not cost the reader the entire measurement history. "Bad" is every line the
  reader cannot total, not only unparseable JSON: valid JSON that is not an object
  (`123`, `null`), a `context_bytes`/`context_tokens_estimate` that is not a number, a
  `channel` that is not a string, and the shapes that defeat the decoder itself before any
  field is inspected — a number with more digits than CPython will convert, nesting deep
  enough to exhaust the stack. Each of those is one row's defect; charging the whole
  file for it (or letting it out as a traceback) would be the same phantom-empty lie as
  the bullet above, only louder. The distinction the two bullets draw is byte versus row:
  a bad byte invalidates every offset in the file, a bad row does not.

### `engmem feedback record SESSION_ID DOC_ID helped|not-applicable|harmful [--decision TEXT] [--source TEXT]` / `engmem feedback summary [--session ID]`

*(US-15)* A hit and a verified quote say a document was shown and quoted, not whether the task
went better. `record` appends the user's assessment of one find (a document a search attributed
to `SESSION_ID` showed) to the store's `feedback.jsonl`, marked `"assessed_by": "user"`, with the
decision it changed and where that can be seen when given. It refuses, writing nothing, an
assessment outside the three, a session id naming no document, a document no search of that
session showed, and a text over 1000 characters. The MCP tool `engmem_record_feedback` does the
same for a client with no shell; a `--read-only` server does not offer it. `summary` prints the
finds, how many the user assessed (helped / not applicable / harmful), how many have unknown
influence, and positive reuse, which counts `helped` only. Unknown is neither a success nor a
failure, and not applicable and harmful are listed apart from positive reuse. A user assessment
is not a causal result and is not part of the Gate 1 count (§11). Owner decisions of 2026-10-09:
assessments live in `feedback.jsonl`, not in a new Reuse Log classification, and only the full
`/engmem.save` asks the question. `tools/gate1_report.py`
prints the same summary after its audit block. *(US-27)* With `--session`, a find the session
read through `engmem read` is marked `[read]`, and citable documents it read that no search
surfaced (an id named only on an `older:` line included) are named on a `read, not surfaced:`
line; both save templates read this before the Reuse Log, and completing a none Reuse Log in
such a session warns, naming them. Rules: `docs/design/contracts/gate1.md`, "Usefulness
feedback".

### `engmem draft create DOC_ID` / `engmem draft complete DOC_ID --expected-version V` (document on stdin)

*(US-24, owner decision 2026-10-13)* The two steps the installed templates take to start and
finish a session document, for an agent with a shell. Before them, that agent wrote
`sessions/<id>.md` with its own file tools, bypassing every check the MCP write tools make. Both
commands read the document from stdin, typically from a heredoc, and run it through the same
writer as `engmem_create_draft` and `engmem_complete_draft` (`src/engmem/drafts.py`):
- path containment;
- the configured `mode`;
- create never overwrites, and of two creators of one id exactly one wins;
- a declared `supersedes` must name the exact version of a unique active document, checked
  under that document's lock before create and again before publication. Conflicting copies
  of another published successor also refuse it. Completion cannot drop or change a
  `supersedes` its draft already has, but can add the first one;
- complete runs under the document lock, refuses a draft changed since `--expected-version`,
  or a call without one (US-25), and returns its current text and version;
- the Reuse Log row checks, for a draft that is not daily (§1);
- the `draft -> active` transition.

A direct CLI or writable MCP caller can publish without checking consent.
`--expected-version` and `expected_version` identify the current draft bytes.
The version cannot prove approval of the proposed replacement. The read-only MCP
server rejects both writes and can still log search telemetry.

`create` prints the version to pass back. Messages name the CLI's own commands. A refusal, a
terminal on stdin, bytes that are not UTF-8, or a failed write exits 2 and says nothing was
written. A draft is never left half-published. When neither the CLI nor MCP can write, the
agent reports the failure. Only for failures unrelated to the [sensitive input
check](#sensitive-input) may an explicit request authorize a hand edit, labelled as
saved outside these checks. Rules: `docs/design/contracts/mcp-server.md`, "One writer for every
surface", and `docs/design/contracts/prompt-templates.md`, "Writes go through engmem".

### `engmem supersede OLD --by NEW --expected-version VERSION [--store PATH]`

The CLI and `engmem_mark_superseded` share one operation. Publish NEW first. Both
documents must explicitly identify themselves and be active. NEW must contain a body.
Lock both documents in filename order, check the exact version of OLD and replace
only OLD's `status` and `superseded_by` lines. If OLD already points to NEW, a retry
with a well-formed version succeeds without writing when the chain ends at an active
record. A conflicting link is refused. Exit 0 on success or 2 on refusal.

### `engmem conflicts [--repo NAME] [--doc ID] [--limit N] [--store PATH]`

Read active sessions using the spine's status rules. Exclude ambiguous IDs, those whose
files differ. Byte-identical copies are one record: compare it once, and name its files in
a note when it is shown. That note does not make the scan incomplete.
Compare whole trimmed entity names and repository names case-insensitively,
and whole trimmed file paths case-sensitively. Require at least one shared
entity or file. Exclude pairs with two disjoint nonempty repository sets.
With `--repo`, require both documents to name that repository.

Use an inverted index to find candidates. Bound broad scans at 50,000 pair
comparisons. With `--doc`, consider all eligible peers of that document.
Rank by the number of matching kinds (entity, file), then shared values,
then a shared repository, all descending, with IDs breaking ties. Show up
to `--limit` pairs (1–100, default 20). Exit 0 for a complete scan even when
the display limit truncates output. Exit 1 for an unknown target or incomplete
scan (load errors, ambiguous IDs, unreadable repository fields or exhausted budget), 2 for
invalid arguments.

After a successful CLI or MCP draft completion, offer up to three candidates
for the published document. Review errors cannot invalidate a committed save.
An agent can compare sources and propose replacement, complementary advice,
a different context, contradiction or no relation. Require user confirmation
before edits. Neither the review nor the command stores classifications.

### `engmem history [--document] ID [--store PATH]`

Without `--document`, ID names an entry in a `decisions` list.
Read the entire connected history of a decision in the selected store, including
predecessors that converge on a common successor. Show each decision once, its
successor if any, source document and both statuses. Report missing dates and
reasons explicitly. No writes or changes to document ranking or replacement.

Published session front matter may contain a manually maintained `decisions`
list. A nonempty list requires a document ID matching the filename, explicit
`active` or `superseded` document status and a nonempty body. Skip drafts.
Each entry requires an `id` with document ID syntax unique among decisions in
the store, and `status` of `active` or `superseded`. Only superseded entries must
name a successor via `superseded_by`. Active entries cannot have that field.
Optional `changed_at` (YYYY-MM-DD) and nonblank `reason` describe the status change.
Reject unknown entry fields.

With `--document`, ID names a whole session document. Show the records joined to it by
finished `superseded_by` links, one per line with status, successor and file. Name each
replacement that touches them and is not finished, without following it. A draft is
shown as a draft. An ID of the other kind is not resolved. The error names the command
that accepts it.

If a document cannot be read or a decision graph is invalid anywhere in the store, either
form reports the errors and prints only the links it can verify. It also does this when the
document's chain, or that of any document holding a shown decision, has an unfinished or
broken replacement. Document links never become decision links. An active entry then reads
`[active, not confirmed as current]` and the command exits 1. Stop before a duplicated ID,
a cycle, a missing successor or an ID named in an invalid record, whatever the order of
entries, and never choose between competing replacements. An invalid record counts as a
draft only if `draft` is its sole status. Publication still rejects an invalid decision graph.
Exit 0 for a complete history, 1 for an incomplete one or an unknown or invalid ID, 2 for
invalid arguments.

### `engmem doctor --integrity [--store PATH]`

Check the store without running installation probes or changing any file. Report
invalid, missing or unpublished successors, cycles, conflicting or unfinished replacements
and write locks. The `supersedes` reference on a published replacement lets the user
recover an interrupted save. It never authorizes a write. Exit 0 when clean, 1 for
findings or 2 for an invalid store setting.

### `engmem draft status [--hook] [--store PATH]`

*(US-29)* Names the unsaved drafts whose `repos` names the repository the working directory is
in (git's top level, matched as search scope matches), newest first, at most three. With
`--hook` it prints the JSON a Claude Code `SessionStart` hook reads — a line for the user and
context for the agent, naming only drafts dated within the last 14 days and counting the older
ones — or nothing, and exits 0 on every failure once its arguments parse; it
never reads stdin and writes nothing. Rules: `docs/design/contracts/install.md`, "The
SessionStart hook".

### `engmem read DOC_ID [--role ROLE]... [--session ID] [--all-warnings] [--store PATH]`

*(US-16, owner decision 2026-10-09)* Prints one document's body, or only its sections
of `ROLE`, under a `document: <id> -- <title> (status: …)` header that names a successor for a
superseded document. Unless [logging is skipped](#sensitive-input), it appends one
line to `cost.jsonl` with the bytes of the whole response.
Repeat `--role` for distinct roles in request order (MCP `roles` instead of `role`).
All sections come from one version. A partial response names the missing roles.
Repeated empty-entities warnings for other files are grouped on stderr unless
`--all-warnings` is set. It refuses (exit 2, the cause on both streams, nothing
delivered or recorded) an unknown id, an unknown or repeated role, or a request
with no matching section. *(Owner decision
2026-10-11)* `DOC_ID` may be the `<id>@<version>` a search or read cites: the current version
reads as the bare id, an older one is read from its retained copy with a `note: this is version
…, as cited; the document has changed since` line, and a version with no retained copy is
refused. A draft is printed with a note that it was not reviewed at save, and with no `cite as`
line. Control
characters other than a line break and a tab are escaped. Like a search it retains the
document's exact bytes under `versions/` (a draft excepted) and ends with `cite as (Reuse Log
prior-doc): <id>@<version>`, the version of the whole file even for a `--role` read, or a `note: version of
… not retained` line (§5 search 4b). Without `--session` it ends with `note: unattributed read —
pass --session <draft-id>`, unless the saved mode is daily, as for a search. The MCP tool `engmem_read` does the same; a `--read-only` server
does not offer it. There is no size cap (coordinator decision D3); the templates ask for
`--role`. It exists to make reading observable, and to give an MCP-only client a way to read a
whole document; it is not a replacement for grep or for opening a file, which stay possible and
unobserved. Rules: `docs/design/contracts/output.md`, "Observed cost".

### `engmem cost record-baseline SESSION_ID [--tokens N] [--seconds T] [--call-id ID]` / `engmem cost summary --session ID`

*(US-16, owner decision 2026-10-09)* The ranked section budget applies per search.
`cost.jsonl` is an append-only log beside `telemetry.jsonl`, which it leaves unchanged: one line
per logged search or read response (`op`, a fresh `op_id`, `session_id`, `channel`,
`bytes` — the UTF-8 size of the whole response text, transport excluded) and one per baseline
figure the client reported (`tokens` and/or `seconds`, `call_id`, `"reported_by": "client"`).
`record-baseline` refuses a figure not above zero or not finite, a call with neither figure, a
session with no document and a call id over 200 characters; `engmem_record_baseline` is its MCP
twin. `summary` shows, for one session: search responses and document reads, apart and in total,
as measured by engmem (the same text in two deliveries counts twice; a line repeating an
`op_id` counts once); estimated tokens, `ceil(bytes / 3.5)`, labelled an estimate; the
baseline as measured and reported by the client and tied to its call, or as missing data; a
`coverage, not complete:` block naming files opened directly, CLI diagnostics on stderr, the
model's context outside engmem, MCP server diagnostics and any excess of session
telemetry rows over recorded search deliveries (a `--read-only` server records no deliveries). Equal counts can
hide missing deliveries because the logs have no shared operation ID. The report always
shows `savings: not claimed`, since no alternative workflow was measured. An unreadable
or undecodable log exits 2. Rules: `docs/design/contracts/output.md`,
"Observed cost".

### `engmem export DOC_ID [--out FILE --confirm FINGERPRINT] [--store PATH]`

*(US-20, owner decisions 2026-10-10: D1 two steps and no prompt; D2 references to the rest of the
store and local paths are cut and listed.)* Hands one published document to someone else as a
file, and nothing else from the store. Without `--out` it prints a preview: the exact text of the
file (UTF-8, LF line endings), a list of what was cut and where (the file line and section, or the
front-matter field, with the value cut, which is printed here only), and a `fingerprint:` line,
the first 16 hex digits of the SHA-256 of exactly those bytes. It ends `nothing was written.` and
exits 0. With `--out FILE --confirm FINGERPRINT` it builds the file again and writes it only when
it hashes to that fingerprint; otherwise the document or the store changed since the preview, and
it refuses. One of the two flags without the other is refused. The file is created, never
replaced: an existing entry at `FILE` (a dangling link included), a missing directory, and a
`FILE` inside the store or inside a directory of its root (compared by file identity after links,
so a link into the store, or the folder a linked `sessions/` points at, counts) are refused.
Every refusal exits 2, names the cause on both streams and writes nothing anywhere. The front
matter is rebuilt from an allow-list (`id`, `title`, `date`, `task_date`, `status`, `backfilled`,
`tags`, `entities`, `covers_files`, `repos`, `verified_at`, `verified_at_commit`, `author`,
`branch`, `pr`), so `aliases`, `related`, `supersedes`, `superseded_by`, `navigation_miss`,
measurement fields and unknown fields are cut. YAML comments never reach the file.
In the body and in every kept value, another document's id or file name (with or without a version), a versioned
citation, a `[[wiki link]]`, the title of a document this one points at, the title of any other
document of two words or more, and a local path (home and temporary directories, Windows drives
and shares, Git Bash drives, `~/`, `file://`, the store and the home directory) are replaced by
`[excluded reference]`. The document's own id is never cut, and its own title only where another
document's title runs across it. A Reuse Log quotes other documents, so its whole content is
replaced by one marker unless it is `Prior docs used: none.` Repository names, commits, PR
links and repository-relative paths stay. A draft is refused; a superseded document is
exported with `status: superseded`, its successor cut, and a preview note says so. Control
characters other than a line break and a tab are escaped in the file and the preview alike. The
store is left byte-identical: no version is retained, and nothing is written to `cost.jsonl`,
`telemetry.jsonl` or anywhere else. There is no MCP tool, so an agent connected over MCP cannot
take a document out of the store. Rules: `docs/design/contracts/export.md`.

## 6. Prompt templates — behavior specification

A `logging skipped` warning excludes that query from both reports and
`navigation_miss`, including when the check was unavailable. Omit the whole
entry. Only logged deliveries contribute to the cost summary.

### `/engmem <task description>` (start)

**Scope, before step 0.** The owner narrowed engmem to engineering work. From the task
description alone, before any search, the agent decides whether the task is engineering work on
a codebase or system: changing, debugging or investigating code, configuration or
infrastructure, or choosing an approach. If it is not (study or practice, writing, marketing or product reviews,
personal tasks), the agent replies `engmem: skipped — not an engineering task` on one line,
creates no draft, runs no search, and answers. When unsure, it continues. Steps keep their
numbers. The gate runs in research mode too, before the Pre-reg, so research sessions are
engineering tasks only, and a task skipped wrongly leaves no draft and no telemetry: no audit
figure can see it (`docs/design/contracts/gate1.md`, "Modes"). Rules: `docs/design/contracts/prompt-templates.md`, "Engineering work only".

0. **Mode** (US-08): read it first — `engmem mode show`, the first line of the `engmem` MCP
   prompt, or the mode file; `daily` when nothing is saved or the mode cannot be read (said to
   the user). Daily runs none of steps 1–6: it follows the daily steps below, and a daily copy
   or `engmem` MCP prompt leaves steps 1–6 out. Research runs them unchanged.
1. **Pre-reg** (research mode): capture 2–3 lines of "how this would be solved without prior context" —
   BEFORE any search, and without asking the author. Preferably via a separate sub-agent
   that is given only the task statement, with no access to the store and no knowledge of
   engmem; if no sub-agent is available, write it yourself, before opening any doc. The
   source is recorded in a `pre-reg source:` line. Reason: a step that costs the author
   effort and gives them nothing back is the first thing to get dropped (D2). When no
   uncontaminated baseline can be had before the search, none is written and the draft records
   `baseline_unavailable: <reason>`; search and save go on, and the session is an incomplete
   observation (§11).
2. **Draft** (research mode): first verify the destination, as
   [the store check](docs/design/contracts/prompt-templates.md#checking-the-store-before-sending-text)
   describes. Only then create `sessions/<id>.md` through engmem, passing the original key as
   `expected_store_key` over MCP. Use front matter `status: draft`, `mode` from step 0 and the
   Pre-reg section. If the key is unavailable, the check fails or the store refuses, create no draft,
   do not switch channels and report it. No creation time is recorded (`date:` has day resolution), so nothing
   here anchors `capture_minutes`.
3. **Search:** if you can run commands, call `engmem search "<key terms>" --session <id>`,
   the draft just created. Over MCP use `engmem_search` with the same draft ID.
   Without a draft, search with no session ID and report the missing attribution. Never pass an
   ID whose document was not created. Never query a known mismatched store.
   If neither channel is available, offer one command for manual paste.
   In both modes the agent can rephrase once after a successful non-exact search
   with no relevant result. Use project vocabulary or the language of the notes,
   preserve identifiers and change only the query. No retries on errors or manual
   paste. At most two searches per lookup across all entry points before step 4.
   Count each document ID once and cite the version actually used.
4. Load ≤5 docs in all, related docs included: the found ones first, then their related docs
   (depth 1, no further) in the order the found docs list them. An ID counts once across both
   searches. This is an instruction to the agent, not a limit the CLI or MCP server enforces.
5. Record the Search Trace (shell | paste | miss) — it goes into the doc at save time, alone
   on its own line: the audit reads only a line that is exactly the value. With a shell, the
   save reads it back from engmem: a `search responses` count above 0 in `engmem cost summary`
   means a search ran; a count of 0 proves nothing.
6. Explicitly list what was pulled in (or "prior context: none found"), and answer the
   actual question IN THE SAME message. The ritual doesn't delay or replace the answer;
   there must be no message that consists only of a ritual report.

**Daily mode** (the default) creates no draft at the start. After the scope gate and step 0, run
up to two searches and load up to five unique document IDs in all across both, the found ones
first, then their direct `related` ones, with no session id. Read by role. Several sections of
one document still count once. Give `prior context: …` and the answer in the same message. Skip
`store show`, Search Trace and cost notes. Searches and reads can still leave logs, caches and
retained versions. Rules and reasons: `docs/design/contracts/prompt-templates.md`, "Daily mode
pays only for the product".

### `/engmem.save` (finish)

1. Generate a FULL front matter draft from the diff and transcript (all fields in §4).
   Show the YAML once and wait for "y" or edits. This reviews metadata only. Copy
   `mode` and `baseline_unavailable` from the draft unchanged. Carry over the Pre-reg
   only when the draft has one.
2. Fill in the thin-core sections. Decision Log must contain rejected alternatives.
3. **Reuse Log** — a table, one row per prior doc that actually influenced the work:
   `| prior-doc | what was taken (artifact + QUOTE from the doc) | how it influenced the
   work | reuse|anti-reuse|harmful |`
   `prior-doc` is `<id>@<version>` as the search result's `cite as` line gives it, so the quote
   is checked later against exactly the version it was taken from; a bare `<id>` is still
   read, as a legacy row checked against the document's current text (US-13).
   Rules: a row exists only if the doc was opened and had an effect; the artifact must be
   concrete (class/contract/decision/landmine); a row without a quote is invalid; do NOT
   estimate time saved — that's the author's judgment at review time; nothing used →
   exactly the line `Prior docs used: none.`
4. Ask whether this work supersedes a prior decision. If confirmed, put
   `supersedes: "<id>@<version>"` in the new document using the prior document's original
   Reuse Log reference. Leave the prior document untouched until step 7.
5. Set `status: active` in the proposed document. Both save templates fill `verified_at`
   only for repositories where evidence identifies one commit checked for all of that
   repository's decisions. Reading `HEAD` alone is insufficient. Omit unproven entries,
   retain the repository links and explain the gap in the first two primer lines.
   In research mode finish any optional fields, then set `capture_minutes` to the whole
   minutes between the shell UTC readings at save start and just before preview.
   Leave it blank without both readings.
6. In both modes the agent asks for an explicit yes to publish the final document.
   Show the entire document first. YAML review and replacement confirmation grant no
   publication consent. On refusal or ambiguity stop before daily creation or research
   completion. Repeat the preview and request after any change, including on retry.
   Publish only the approved document.
7. Only after publication, finish a confirmed replacement with `engmem_mark_superseded`
   or `engmem supersede`, passing the version from step 4. Review any intervening changes
   before retrying with a newer version. Never patch the old document by hand.
8. *(US-15, optional, research mode)* Ask the user once whether the documents this session's searches showed
   helped, did not apply, or did harm. Record only what the user answers (`engmem feedback
   record`, or `engmem_record_feedback`); no answer is recorded as nothing, and the find stays
   unknown. Never record an assessment the user did not give.

**Daily mode:** no draft exists, so the save composes the document, takes the front-matter facts
from one git call, and only after approval runs `engmem draft create` with the front matter and
`engmem draft complete` with the whole document (MCP: `engmem_create_draft`,
`engmem_complete_draft`). It writes `mode: daily`, lists the prior documents it used in `related`,
and writes no Pre-reg, Reuse Log (section 16), Search Trace, `capture_minutes`, cost fields or
`navigation_miss`, and asks no usefulness question. The supersede step stays, with the version
from the `cite as` line the start kept. When one new decision replaces one active document
that holds only that decision, a short path applies. The agent shows the old `<id>@<version>`
beside the new decision, its reason and source and asks whether it replaces the old one.
The body has only the Decision Log and the primer. Publication still needs its own yes.
Several decisions, any doubt and research mode take the full path.

### `/engmem.save.quick` (short capture)

One confirmation per final preview: the decision, its reason, the rejected alternative and the
source as labelled lines of the Decision Log, plus 2–4 lines of cold-start primer as the
context for the next task; Reuse Log, Search Trace and (when the draft has one) Pre-reg as
for any save; front matter filled automatically, `mode` copied from the draft, status → active. A component the session's material does not contain
is written as `not stated in the available material.`, never invented. Edits require a new preview
and explicit approval before publication. After a failed write, changes
to the ID or content require a new preview and approval. A decline or unclear reply
stops publication and preserves any existing draft. Skip the supersede question. An explicit
replacement stops before any write and goes to `/engmem.save`.
In daily mode the record has no Reuse Log and no Search Trace, the front
matter comes from one git call, and the document is created and completed only after the
confirmation, so a decline creates no draft. Constraints: `docs/design/contracts/prompt-templates.md`.

## 7. Lexical scoring (deterministic, no ML)

**Normalization:** NFKC → split into runs of Unicode letters, numbers and combining marks
(everything else, `_` included, separates) → casefold each token. CamelCase tokens are
additionally split into fragments + an abbreviation, keeping the original:
`ResponseCacheController` → `responsecachecontroller, response, cache, controller,
rcc`; the split reads Unicode case, so `CacheMémoire` → `cachemémoire, cache, mémoire, cm`.
The same applies to both the query and the doc's fields. Diacritics stay significant
(`cafe` ≠ `café`); no inflection changes in ordinary ranking, no segmentation of text written without spaces.
Rationale and limits: `contracts/scoring.md`, "Tokenisation".

**Match rules:**
- A match = equality of normalized tokens. No substrings, no prefixes.
- Query tokens ≤3 characters long, and purely numeric ones (story IDs), only exact-match
  against the ORIGINAL (unsplit) field tokens.

**Score (additive, not tiered):**
`score(doc) = Σ over query tokens [ max field weight where the token matched ] × (matched
tokens / total query tokens)`
Field weights: id = 5, entities = 3, title = 2, tags = 1. Ties broken by recency (date), newer
first. Active hits sharing a title, entities and linked repositories show as one block, the
newest (`contracts/output.md`, "The newest of near-duplicates").

**Document aliases.** Ordinary CLI and MCP searches also accept an optional
`aliases` list of strings in a document's front matter. Match a whole alias in
the query using exact identifier boundaries. Take the greater of the spine score
above and the best alias score (title weight times the fraction of distinct
original query words covered), then add the usual body score. A full query
matching an alias is reliable. A single-token alias shared by multiple active
records in scope is ambiguous. See `docs/design/contracts/scoring.md` for details.
Exact search ignores aliases. Export omits the field.

**Weak candidates** *(US-14)*: a hit that matched fewer than two distinct query words (all of
a one-word query; a word of three characters or fewer counts only as an identifier) and no
identifier is a weak candidate and ranks after every reliable find
(§5, search 3c). The golden table below is unaffected: every approved result is reliable.

**Homonyms:** if a short token (≤3) matches entities across docs whose full forms differ
(MQ → MessageQueue vs MetricsQuery), output one top doc from each cluster, marked
`ambiguous`, with result=ambiguous in telemetry.

**Ground truth is the golden tests (§8): if the formula and a test conflict, the test
wins.**

## 8. Golden fixtures (write BEFORE the scorer — S2 starts with these)

Fixture docs in `tests/fixtures/sessions/` (minimal front matter + a couple of sections):

| File | Key contents |
|---|---|
| `1000001-response-cache.md` | entities: ResponseCacheController, ResponseCache, ETAG, TTL; tags: platform, caching |
| `ttl-etag-revalidation-v2.md` | entities: ETAG, TTL, revalidation, CacheRevalidationController; tags: platform; related: 1000001-response-cache |
| `mq-message-sweeper.md` | entities: MessageQueue, MQ, SweeperJob; tags: platform, sweeper |
| `metrics-query-refactor.md` | entities: MetricsQuery, MQ, QueryService; tags: platform |
| `maze-render-old.md` | status: superseded, superseded_by: maze-render-new; entities: MazeRenderer |
| `maze-render-new.md` | entities: MazeRenderer, Spring Data; tags: tech-debt |
| `wip-something.md` | status: draft |
| `broken.md` | deliberately broken YAML |

Assertions (id → expected outcome):

| # | Query | Expected outcome |
|---|---|---|
| G1 | `1000001` | response-cache first (exact id) — holds at fixture size; see `contracts/scoring.md`, "Spine and body scores are not on one scale" |
| G2 | `482` | response-cache NOT found (numbers are exact-match only) |
| G3 | `ResponseCacheController` | response-cache first |
| G4 | `response cache` | response-cache first (CamelCase fragments) |
| G5 | `MQ` | exactly two results, one from each of the MessageQueue and MetricsQuery clusters, marked ambiguous |
| G6 | `mq` | identical to G5 (casefold) |
| G7 | `MessageQueue sweeper` | mq-message-sweeper first (2-token coverage) |
| G8 | `σφάλματα και MessageQueue sweeper` | mq-message-sweeper first, same order as `MessageQueue sweeper`; non-Latin words no fixture contains don't break the run and don't match anything. Since US-02 they count toward coverage like any unmatched word (owner-approved; `contracts/scoring.md`, "Tokenisation") |
| G9 | `ETAG` | response-cache and revalidation-v2 rank above the rest |
| G10 | `ET` | empty, `prior context: none found` (≤3 chars — exact only, ET ≠ ETAG) |
| G11 | `etag revalidation` | revalidation-v2 first (2/2 coverage vs 1/2) |
| G12 | `MazeRenderer` | maze-render-new in the output; old appears only as `superseded by maze-render-new` |
| G13 | `wip` / terms from the draft doc | the draft is absent from the output; drafts: 1 in the scoreboard |
| G14 | any query with broken.md present | warning on stderr, results for the remaining docs are still returned |
| G15 | `nonexistent-term-xyz` | `none found`, exit 0, telemetry result=miss |
| G16 | `platform` | top 3 with a withheld count. CLI stdout fits 4096 bytes for this fixture |

## 9. Deliberately cut — DO NOT BUILD (parked for v0.2+)

INDEX.md and any independent index · SQLite · vectors/embeddings except the explicit
local CLI mode in §5 · log/upgrade/index
commands (`log` = grep, no built-in CLI updater; `doctor` was parked here too, until the
owner approved it for US-06, see §5) · automatic FRESH/STALE verdicts from git diff
([repository snapshots](docs/guide.md#repository-snapshots) compare commits and covered
files without deciding whether a record still applies) · [Decisions]/[Landmines] annotation blocks ·
a symptom layer · transliteration and stemming · config files (beyond the
one-line store setting, §3) ·
pre-commit hooks · extraction of de-grounded patterns · any cloud interaction.

**Current exceptions.** The remaining exclusions still apply.

- **Document aliases.** Ordinary CLI and MCP searches use [alternate names for one
  document](docs/design/contracts/scoring.md#document-aliases). Exact search ignores them
  and [export](docs/design/contracts/export.md#front-matter-an-allow-list) drops the field.
  See [search tests](tests/test_alias_search.py) and [export tests](tests/test_export.py).
- **Homebrew.** The [external tap](docs/guide.md#install-and-connect-an-agent) provides
  `brew install alejandrokolio/tap/engmem`. Use `brew update` and `brew upgrade engmem`
  to upgrade the package. Then run `engmem install` with the original options to
  [refresh the agent instructions](tests/install/test_upgrade.py).
- **Local E5.** Only the CLI offers `engmem search "<query>" --semantic MODEL_DIR`.
  It requires [separate local setup](docs/guide.md#local-semantic-search). A missing
  model [fails the search](tests/test_semantic.py) without a lexical fallback.

**Built after all, and why** — two earlier exceptions and their rationale.

- **BM25 over section bodies.** Spine-field matching alone could not answer a question
  whose words appear only in prose. It is scored in-process from the same token counts
  the search already builds — no derived index file, so the §3 rule still holds.
- **MCP server.** Claude Desktop cannot run shell commands, so without it the tool was
  unreachable from the client the author actually uses. Implemented on the standard
  library alone; the `mcp` SDK stays rejected under §2.3.

**Two new modules in `src/`, and why each earns the exception this section otherwise
refuses.** Neither `src/engmem/gate1.py` (added 2026-08-27) nor `src/engmem/gate1_audit.py`
(added 2026-08-27) was ever on the cut list above — both are new surface, which this section is
deliberately hostile to. Both are admitted for the same reason, applied to two different
questions: each is the analysis layer for a pre-registered §11 concern, not a product feature,
and each removes a duplication this section exists to prevent.

- `gate1.py` is the shared per-row verdict (citation integrity, classification, distance,
  staleness, dogfooding) `tools/verify_citations.py` and `tools/gate1_report.py` both need;
  their exit-code contracts genuinely differ so they cannot merge into one command, and
  duplicating that verdict logic across two files is exactly the drift this section exists to
  prevent (`QUOTE_RE` and the row parser were byte-identical in both before this module
  existed).
- `gate1_audit.py` is the sample-completeness question, not the row-validity one: did a session
  start the ritual, search, and honestly record the outcome, joining `telemetry.jsonl`'s
  `session_id` against the store for the first time. It is a separate module from `gate1.py`
  rather than more functions inside it because the two answer different questions over an
  overlapping input, not because the exception needed spreading thinner.

Full reasoning for both: `docs/design/contracts/gate1.md`.

**Large modules: split where the seam does not cut the shared index.** `scoring.py` was
examined for a seam, and one exists, but cutting it would break the thing that makes it fast:
`search`, `search_with_role_sections` and `role_coverage` deliberately share one built section
index, and splitting them would either duplicate that sharing or widen the API between modules
for no reader benefit. `mcp_server.py` stayed whole until a second protocol surface arrived:
its write tools and path containment were a separate concern, but a split without a second
caller cost a re-export layer for nothing. That surface arrived with
`engmem draft create|complete` *(owner decision, 2026-10-13; §5)*, which writes through the
same code as the MCP tools. So that code now lives in `src/engmem/drafts.py`, and both surfaces
call it. Tests patch the module that owns a call, so no re-export layer was added. *(Owner
request, 2026-10-22: split the large modules before they grow.)* `mcp_server.py` then lost two
parts that never needed the server: the tool catalog, which is data, to `mcp_tools.py`, and the
document-writing tools, including the shared supersede operation, to `mcp_documents.py`; `serve` and
the dispatch stay. `install.py` lost its MCP client configs (Claude Desktop's JSON, Codex's
TOML, the wiring verdict `doctor` and `store show` read) to `mcp_clients.py`, and the
primitives for a file engmem edits but does not own to `user_files.py`, which both use.
`cli.py` keeps the parser and the entry point; the subcommands it dispatches to are in
`commands.py`. `scoring.py` was split too, at the two seams that do not touch the shared index
*(plan approved by the owner, 2026-10-23)*: how text becomes tokens to `tokens.py`, and section
entries, their cache payload and how the index is built to `section_index.py`. The three entry
points, ranking and scope stay together in `scoring.py`, which builds the store-wide index
through one wrapper. The cost, accepted for a module of about 640 lines instead of 900: five
names that were private are now imported across modules (`entries_for_doc`,
`build_section_index`, `SectionEntry`, `camel_expansion`, `is_restricted`).

**Limited word forms after a miss or a weak result.** This narrow exception permits a second
pass for common Russian noun and adjective endings and regular English plurals
when ordinary search has no reliable hit or redirect, before role selection. Only
active documents can supply weak candidates. Exact mode and draft suggestions
skip the pass. See `docs/design/contracts/scoring.md` for limits. The token
index retains the original forms.

Transliteration and general stemming stay cut. A
measured comparison against `python-slugify` showed stdlib NFKD reproduces its output
on every accented-Latin heading, so the dependency bought nothing these documents need.

These are decisions from three rounds of design review. If something on this list seems
necessary, stop work and ask the author — do not build it.

Update (English, author-approved exception): "MCP server" above is no longer parked.
The author explicitly asked for it — `engmem mcp` and `install/uninstall --agent
claude-desktop`, milestone M3 — see §5. The rest of this list is unchanged and still
in force.

**Amendment, recorded 2026-09-19: the measurement layer is frozen until the tenth counted
story.** The apparatus has outgrown what it measures — about 5 900 lines of Python under
`src/`, 18 000 of tests and 6 200 of contracts, spec, templates and the anatomy page, against a
live store of 10 documents, 27 telemetry rows and no distant reuse event since the first
document on 2026-07-29. §11 already reads this state: "Fewer than 10 counted stories, no
distant event" is undecided and expires at story 10, past which "The measurement superstructure
measures zero. That is a result". Until story 10 no new measurement surface enters the
repository: no new tool under `tools/`, no new audit figure or telemetry field, and no contract
section other than the "why" of a fix. Parked by name: excluding `dsa`-tagged documents from
the endpoint population in code, and a distance census or any change to `gate1._distance`.
Still allowed: fixes to defects that stop a story being collected or counted (the two just
landed: `engmem_complete_draft` refusing a Reuse Log row with no quote or an unreadable
classification, and the `--session` trigger rule with its `note: unattributed search` line) and
the clean-up of existing text, tests and unused surface. A story, so that the freeze has an
end, is §11's cross-repository work story: a session document, status `active` and not
`backfilled`, about work in a repository; one tagged `dsa`, `dsa-mentor` or `algorithms-course`
is practice, not counted. The count is read by hand from the "completed (status: active)"
figure on the "ritual:" line of `tools/gate1_report.py`'s audit block, minus such documents and
minus any whose `repos` names `engmem` (§11, dogfooding); no code encodes this, which is the
point. The freeze lifts at count 10, when §11's table is read, or earlier if a §11 row is met.
*(2026-10-09, owner decision: US-13 — checking a quote against the version it cites, with its
`version_unavailable` state and `version references:` report line — is an approved exception; see
§11's amendment of that date.)* *(2026-10-09, owner decision: US-14's `weak_only` telemetry
field, written only when true, and the `weak-only hits:` summary line are a further approved
exception; see §5, search 6d.)* *(2026-10-09, owner decision: US-16 is a further approved
exception — `cost.jsonl`, `engmem read`, `engmem cost record-baseline|summary`, the MCP tools
`engmem_read` and `engmem_record_baseline`, and the modules `src/engmem/cost.py` and
`src/engmem/read_report.py`. `engmem read` is admitted to make reading observable — a session's
cost included only its searches, while the documents it read were invisible — and because an
MCP-only client had no way to read a whole document; it is not a grep replacement. The
telemetry row and every Gate 1 figure are unchanged; see §5, `engmem read` and `engmem cost`.)*
*(2026-10-15, owner decision: US-26 adds `engmem_version` to every `telemetry.jsonl` and
`cost.jsonl` row, so `engmem doctor` can tell a restarted client's server from one still
running the engmem it started with. No reader of Gate 1 figures uses it; see §5, search 6a.)*
*(2026-10-23, owner decision: US-27 is within "fixes to defects that stop a story being
collected" and needs no exception; its completion check only warns.)* It reads the existing
`surfaced` and `op: read` rows and adds no field or figure.

## 10. Principles

### Product stance

1. AI assists — the engineer is in control.
2. Local-first, git-native, LLM-agnostic.
3. Structure matters more than raw content.
4. **The metric is reused knowledge, not document count.**
5. The agent writes facts; a human judges value.
6. A stable "dumb" index beats a smart, moving one: edges are set by a human at the moment
   of maximum context.
7. Gates are mandatory: scaling, tooling, and external validation only happen after reuse
   is proven.
8. Nothing is built "for future growth" — every layer appears in response to a documented
   pain point.

### Engineering discipline

Referenced by number from the source as `principle VIII` and so on. Keep the numbering
stable if this section is edited.

**I. Test-first, always.** Red → Green → Refactor. The test that specifies the new
behaviour is written and observed to fail before the implementation exists. A test is never
weakened, skipped, or rewritten to make failing code pass. When a test and the code
disagree, work stops until the contract is resolved.

**II. Definition of done.** Tests written first, suite green, no debug leftovers, no
commented-out code, no TODO markers left behind.

**III. Small, verifiable increments.** One behaviour, one commit, suite green. Commit
messages state intent, not a restatement of the diff.

**IV. Verification before completion claims.** "Done", "fixed", and "passing" are backed by
having run the command and read its output, in the current state of the code.

**V. Surgical changes only.** Touch the minimum required. No drive-by refactoring, no
speculative abstractions, config knobs, or extension points nothing needs yet.

**VI. Plan before code.** Approach, files, and the tests to be written, agreed before
implementation. Ambiguity is resolved, not assumed away.

**VII. Simplicity and dependency discipline.** Standard library first. A new runtime
dependency needs an explicit reason the standard library cannot serve, and the author's
approval. CI enforces the two base dependencies, `pyyaml` and `markdown-it-py`.
The optional local E5 setup stays outside the base install (§2).

**VIII. Errors are loud.** No silent `except: pass`, no fallback values papering over broken
state. A failure names its cause. This one governs the design: the consumer is an agent that
reads stdout and never reads stderr, so a diagnostic written only to stderr is a swallowed
error. Every terminal state leaves a line on stdout.

**IX. Stop when blocked or uncertain.** Ambiguity gets a question, not an invented
assumption. Asking costs one round-trip; a wrong guess compounds through everything built on
it.

## 11. Gate 1 — pre-registered endpoints and interpretation

**Recorded 2026-08-25.** The intent of writing this down now, rather than after results
are in, is that no endpoint is chosen to fit data already seen. If an endpoint below turns
out to be the wrong question, it is replaced by editing this section *and saying so* — never
by reading the result differently.

### Primary endpoint

**At least one distant reuse event across 4–5 cross-repository work stories.**

A reuse event counts when a Reuse Log row cites a prior document, quotes it verbatim, is
classified `reuse` (not `anti-reuse`/`harmful`, and not a blank or misspelled cell — a
classification the count cannot read defaults to excluded, never to `reuse`), and that quote
is traceable to a decision in the new work. `src/engmem/gate1.py` decides the mechanical
half — citation integrity, classification, distance, and whether the citing document is
itself a draft or superseded — shared by `tools/verify_citations.py` (which fails the run on
an unverifiable quote) and `tools/gate1_report.py` (which never fails; it renders every row
and hands the "changed a decision" half to the human). See
`docs/design/contracts/gate1.md`.

*Distant* is the part that matters, so it is defined mechanically rather than felt:
a cited document is **adjacent** if it shares a repository or a tag with the citing
document, or is reachable from it through one `related` edge. Otherwise it is **distant**.
`tools/gate1_report.py` computes this; the human may overrule it per row, in writing.

The reasoning: an adjacent document is one the author would plausibly have remembered or
found anyway — it demonstrates the store works as an archive. A distant one is knowledge
that had genuinely fallen out of reach, which is the only thing the retrieval layer can
claim credit for.

A citation of a `superseded` document is **not** excluded by that fact alone: it is flagged
(`gate1.py`'s staleness axis) and still counts if the row is otherwise `verified`/`reuse`/
`distant` — per `templates/engmem.save.md`, a stale citation becomes `harmful` only when the
human says so at review time, and this endpoint does not pre-empt that judgment. Front matter
this module cannot parse scores **undecidable**, never `distant` — a parse failure must not
work in the endpoint's favour.

### Secondary endpoints, declared now rather than after a miss

1. **Token cost**: `engmem search` versus an agent grepping the store for the same query,
   over 15–20 real queries taken from `telemetry.jsonl`. `tools/baseline_cost.py` automates
   only one side of this — the estimated token cost of engmem's own search result per query
   (`ceil(bytes / 3.5)`, the same estimator `engmem telemetry` uses). The comparison side (a
   fresh agent session per query, file-reading only, counted the same way) is a second,
   deliberately separate measurement the tool does not run.
2. **Navigation hit-rate**: recorded `navigation_miss` entries against total searches. A
   navigation miss is not a search miss — see §4's field table.

### Interpretation, fixed in advance

| Outcome | Reading |
|---|---|
| Primary met | The retrieval layer earns its place. Continue. |
| Primary missed, secondaries met | The measurement layer is unproven; the store as compressed context is proven. Keep the store, stop investing in the measurement superstructure. |
| Primary missed by story 10–12, no distant event at all | The measurement superstructure measures zero. That is a result, not a failure to be retried with softer criteria. |
| Fewer than 10 counted stories, no distant event | **Undecided, and not a miss.** The sample is too small to separate a rare event from an absent one, so no reading is licensed in either direction — including the flattering one that the tool "just needs more time". This row expires at story 10: past that count the row above governs and "not enough data yet" stops being available. |

**Amendment, recorded 2026-09-06, before the numbers for this period were collected.** The
table above had no row for the state the experiment occupies most of the time: too few
completed stories to say anything at all. Without it, a zero at four stories has no
pre-registered reading, and one would have been chosen *after* seeing that zero — the exact
substitution this section exists to prevent. Recorded here rather than read into an existing
row, per this section's own rule. The new row is bounded on purpose so that it cannot become
the escape hatch the third row forbids: it expires at story 10, and it softens none of the
three rows above it.

**Left open, and named rather than resolved:** this section counts "stories" without saying
whether a `backfilled` document is one. It is not, in any reading that matters — a backfilled
document ran no ritual, has no pre-registration, and its Reuse Log was filled from memory
(§4: "docs written after the fact") — but that exclusion is *not* currently written into the
primary endpoint's population, and writing it in now, with the store's composition already
known, would be choosing a rule against visible data. It is flagged here so the gap is on the
record, to be closed by the author deliberately rather than discovered at review time.

**Amendment, recorded 2026-09-12.** A document created before the `## Pre-reg` section existed —
and any document without that section — is not a ritual document for the audit coverage figures
in `tools/gate1_report.py`. Seven such documents sat in the live store on 2026-09-11: written by
an earlier engmem whose save template had no Pre-reg and no Search Trace section, carrying no
`backfilled: true` because that flag postdates them, and counted as ritual starts for want of
anything saying otherwise. The author stamped all seven `backfilled: true` that day, and the
audit now also reads the missing section directly, so the same gap does not depend on somebody
remembering to stamp the next one. The excluded documents are counted and named in the block on
their own line, and a document that is both backfilled and Pre-reg-less is counted once, as
backfilled. See `docs/design/contracts/gate1.md`, "(e) A document with no Pre-reg section never
ran the ritual either."

This changes the audit's population and nothing else. The primary endpoint's population is
untouched: a Reuse Log row from a document the audit now excludes still counts exactly as it did
before. "Left open, and named rather than resolved," above, holds that gap open on purpose, for
the reason given there, and this amendment does not close it from the side — recorded here rather
than read into the endpoint quietly, per this section's own rule.

**Amendment, recorded 2026-10-08 (owner decision, US-08): daily and research modes.** A session
records the mode it was started in, `mode: daily` or `mode: research`, in its draft. This is the
transition rule, and no new protocol version is introduced:

- **Research mode is this section's protocol, unchanged**, plus one recorded fact: when no
  uncontaminated baseline could be had before the first search, the draft states
  `baseline_unavailable: <reason>`.
- **A document without `mode` is a legacy document** — every document written before this
  date — and is counted exactly as before. Nothing already written is rewritten, and the
  endpoints, the interpretation table and the earlier amendments stand as they are.
- **A `mode: daily` document is outside the experiment.** Its rows are excluded from the count
  under that name (`excluded: outside the experiment (mode: daily)`), it is in no ritual figure,
  and `tools/gate1_report.py` lists it on its own line; it is neither a success nor a failure.
- **A research document with `baseline_unavailable` is an incomplete observation**, excluded from
  the valid group and from every baseline comparison and listed on its own line.
- **A `mode: research` document with neither a Pre-reg section nor `baseline_unavailable`** is
  excluded under its own name: a shell agent writes its draft unchecked, and such a document
  never ran the protocol. Only documents stating `mode: research` are read this way.
- **Any other `mode` value** is excluded under its own name until corrected; the template's
  unfilled placeholder is one.
- **Story-level figures** — "documents reporting no reuse", "documents with a Reuse Log
  section", "honestly reporting 'Prior docs used: none.'" — count legacy and research documents
  only. Every other mode is shown beside each figure as "N more kept apart by mode", never added
  to it; with no such documents the lines read exactly as before.
- **A session's mode never changes after its draft is created**; a change of the saved mode
  applies from the next session.

Recorded before any session has been written in either mode. See
`docs/design/contracts/gate1.md`, "Modes".

**Amendment, recorded 2026-10-09 (US-13), ratified by the owner the same day: a quote is checked
against the version it cites.** A
Reuse Log row whose `prior-doc` is `<id>@<version>` has its quote checked against the retained
copy of that version, never against the document's current text; with no intact copy it is
`version_unavailable`, excluded under that name with its reason, never verified. A row with a
bare `<id>` is a legacy row and is checked and counted exactly as before, against the current
text. No row written before this date can carry a version with a retained copy, since nothing
kept copies before it, so no earlier row can become valid and the valid and distant figures are
unchanged. The other figures are unchanged too unless a `prior-doc` cell contains `@`: a cell
`<existing-id>@<anything>` that did not resolve was `cited_missing` and is now
`version_unavailable`, excluded either way. The report adds one `version references:` line
naming how many rows are which. A versioned row whose cited document is gone stays
`cited_missing`. This is an owner-approved exception to the §9 measurement freeze. See `docs/design/contracts/gate1.md`,
"Versioned citations".

**Amendment, recorded with the daily split (owner decision): the research population is
engineering tasks only.** From the scope gate (PR #85) on, the research population is engineering tasks only:
the gate runs before the Pre-reg, from the task description alone, and a false skip leaves no
draft, telemetry or cost row, so no audit figure can see it. See `docs/design/contracts/gate1.md`,
"Modes".

### What does not count as evidence

- **Dogfooding.** Reuse requires forgetting, and while building engmem the author forgets
  nothing about engmem. Stories about this repository are excluded from the count.
  Mechanism: a citing document whose `repos` front matter names `engmem`
  (case-insensitively) — see `docs/design/contracts/gate1.md`, "Dogfooding identification,"
  for the alternatives considered and why `repos` was chosen over `covers_files` or a
  deny-list.
- **A story still in draft, or superseded.** Search itself excludes `draft` and `superseded`
  documents from its results (§5, search step 2); the count now excludes a Reuse Log row whose *citing*
  document carries either status, so the counted population matches what the retrieval layer
  actually serves.
- **A daily session, or an incomplete observation.** Neither is in the count; both are named in
  the report (amendment of 2026-10-08 above).
- **Divergence between the pre-registered plan and the final one.** It is a secondary
  signal at best: a plan written blind diverges for many reasons, reading the repository
  among them. The verdict is carried by quoted Reuse Log rows.
- **A row without a verbatim quote.** `src/engmem/gate1.py` rejects it, and so does the
  count — both `tools/verify_citations.py`'s exit code and `tools/gate1_report.py`'s table
  are computed from that one verdict, not two independent readings of the same rows.
- **A row classified `anti-reuse`.** The prior document was opened, quoted, and the work
  deliberately went the other way because of it — a genuine influence event, not an
  oversight. It is excluded from the primary count regardless: the endpoint is
  conservative by design, crediting the store only when it supplied the answer the work
  used, never when it supplied a foil the work correctly rejected. *(Added 2026-09-03;
  not a change to the endpoint — the exclusion entered the primary endpoint paragraph
  above on 2026-08-28, commit `9663592`, and was not declared at the time. It changes no
  verdict now: the three populated Reuse Log rows in the live store are all classified
  `reuse`. `anti-reuse` had no written definition anywhere in the repository until this
  date — see `templates/engmem.save.md`'s Reuse Log rules and `data-model.md`'s Reuse
  Log Entry table. The count itself is unchanged; `gate1.py` already excluded
  `anti-reuse` under its own name, this bullet only records the exclusion and its
  rationale.)*
