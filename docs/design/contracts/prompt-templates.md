# Constraints on the prompt templates

The templates — `src/engmem/templates/engmem.start.md`, `engmem.save.md`,
`engmem.save.quick.md` — are the instructions, and they are plain markdown you can read. This
file records the rules they must satisfy, which are not visible from inside any one of them.
Command-level behaviour lives in `ENGMEM-SPEC.md` §6.

## The Pre-reg is evidence, and must not be overclaimed

The gap between the naive pre-registered plan and the final one is a **secondary** signal,
never the verdict. A plan written blind diverges from the final one for many reasons, and
reading the repository is one of them. The verdict is carried by the quoted rows of the
Reuse Log (`ENGMEM-SPEC.md` §1).

**No template may present that divergence as evidence the tool works.** At review time it
is read only from sessions recording `pre-reg source: sub-agent`.

## The Pre-reg must never be asked of the human, and must never gate the answer

In research mode it is obtained before any search, from a sub-agent that knows only the task description —
or, failing that, written by the agent itself before it opens a single prior document.

A template that prompts the user for it, waits on them, or refuses to proceed without it
has broken the experiment twice over: it contaminates the baseline with the user's own
thinking, and it turns the capture ritual into a precondition for getting an answer.
Recording *which* source was used is what keeps the two cases distinguishable later.

A self-written baseline is not blind either: project instructions, memory files and the
conversation can already be in the agent's context before `/engmem` runs. The protocol stays as
it is. The agent writes the baseline from the task description only, and says on
the `pre-reg source: self (no sub-agent available)` line, after its closing bracket, whether
project instructions or memory were already in context. The reviewer then knows how blind the
baseline was. No code parses the line: `gate1_audit` looks for the `## Pre-reg` section, and the
review reads the line by its prefix, so the prefix stays exactly as it was.

## The mode is read first, and recorded once (US-08)

`engmem.start.md` opens with step 0, before the Pre-reg it decides: the mode comes from the first
line of `engmem mode show`, from the first line of the `engmem` MCP prompt, or, with neither, from
the one word in the mode file, `daily` when there is none. Numbered 0 so steps 1–6 keep the
numbers other documents cite.

- **daily** skips steps 1–6 and follows the start's `## Daily mode` section: no Pre-reg, no
  baseline sub-agent, no draft and no session id (below, "Daily mode pays only for the product").
  AC-08.1 asks that ordinary work neither waits on nor pays for the experiment, and a daily
  session is outside the count anyway (`contracts/gate1.md`, "Modes").
- **research** runs step 1 exactly as before. When no uncontaminated baseline can be had before
  the search, the agent writes none and records `baseline_unavailable: <reason>` instead. Search
  and save continue; the report keeps the session apart (AC-08.5). A baseline written after a
  store document was read would be counted as a real one, and that is worse than a recorded gap.
- **unreadable** is told to the user and run as daily: a daily session cannot put a wrong
  observation into the experiment, so it is the one safe guess.

The draft's YAML shows `mode: <daily|research from step 0>`, not a real value: a placeholder
that is a valid word would be copied as a claim. `engmem draft create` and
`engmem_create_draft` refuse this one and name the configured mode, and the comment beside it
says so. An earlier comment said a copied placeholder "counts nowhere"; that is true only
of a document written by hand. That reaches no such check; there it is an unrecognized mode and
counts nowhere (`contracts/mcp-server.md`, "A hand-written document is unguarded").

In research mode the mode is written once, into the draft, and the save templates copy `mode`
and `baseline_unavailable` unchanged — never added, edited or dropped, whatever the saved mode is
by then. `engmem draft complete` and `engmem_complete_draft` both enforce that, as they enforce
the Reuse Log rules: one writer serves both surfaces (`contracts/mcp-server.md`, "One writer for
every surface"). So the full save states the refusals once, for both, and asks no self-check
on the shell. Both save templates carry the Pre-reg over only when the draft has one. A daily
session has no draft until its save, which writes `mode: daily` itself.

The Reuse Log rules and the refusals are in the research branches only. A daily completion is not
refused over its Reuse Log (`contracts/mcp-server.md`, "Daily sessions skip both tiers"), and a
daily document has none.

## Engineering work only

`engmem.start.md` opens with an unnumbered `## Scope` section, before step 0: from the task
description alone, if the task is not engineering work on a codebase or system (changing,
debugging or investigating code, configuration or infrastructure, or choosing an approach), the
agent replies `engmem: skipped — not an engineering task` on one line and answers, with no draft
and no search. Study or practice (algorithms, interviews), writing, marketing or product reviews
and personal tasks are named as out of scope. When unsure, the agent continues. The owner
narrowed the triggers this way: 27 of the owner's 30 abandoned drafts came from non-engineering
tasks, mostly over MCP, where no Claude Code hook reaches, and each paid for a draft,
a search and a reminder.

- **The description decides, before any search.** A gate that looked at the search result
  would start engmem only where memory already holds something, and skip it where it holds
  nothing. The tasks recorded would then be chosen by what the store contains, which biases
  every later look at what memory gives back. Read from the task description alone, the choice
  cannot depend on the store.
- **Unsure continues.** A skipped engineering task loses a record, and nothing reports the
  loss (`contracts/gate1.md`, "Modes"); an extra start costs only what a start always cost.
  Debugging and investigating code are named as engineering work because a task that only
  reads code is the likeliest to be taken for study.
- **It runs in research mode too.** The gate comes before step 0, so research sessions are
  engineering tasks only (`contracts/gate1.md`, "Modes").
- **Unnumbered, so nothing moves.** Steps 0–6 keep the numbers other documents cite, and the
  opening's "steps 0–5" still counts the ritual. Step 0 still says to find the mode "before
  anything else"; the gate says it runs before step 0, and leaving step 0's text alone keeps
  every other part of each render as it was.
- **Outside every branch, at most 450 bytes.** Every copy and every MCP start prompt carries it,
  daily or research, before step 0. `tests/test_scope_gate.py` pins each research start render's
  body with the gate taken out for both file and MCP copies. The byte counts and
  digests include store verification and the revised second-search policy in step 3.
  The daily render's pin went with the daily split (below): that render was rewritten on purpose.
- **No `disable-model-invocation`.** A client that invokes `/engmem` by itself meets the gate
  first, so the command stays available to the model. The front-matter `description`, which
  `prompts/list` and a client's command list show, says "an engineering task on a codebase".
- **`template_stamps.WORKFLOW` stays 1.** The runtime refuses no step an older template takes:
  an older copy without the gate only starts engmem for more tasks, as before.

The same limit is in the installed trigger rule (`contracts/install.md`, "An earlier wording of
the rule is updated in place") and in the `engmem_search` and `engmem_create_draft` descriptions
(`contracts/mcp-server.md`, "Tool descriptions: instructions, not reasons").

## Each target gets the branches it can take

A template is written once and delivered two ways. `engmem install` writes it as a file for
claude, copilot-ide, copilot-cli, codex and skills. The MCP server returns it from `prompts/get`, to any
client that connects, Claude Desktop, ChatGPT and Codex among them. Both pass it through
`template_render.render` first. That function leaves out a marked branch only when the target
can never take it. A branch is dropped only when it is provably never used. Otherwise the cost is
an agent that has no instruction for the situation it is in.

**What each target cannot take.**

| Branch | File copy | MCP prompt |
|---|---|---|
| shell, POSIX and PowerShell | kept | kept |
| MCP tools | kept | kept |
| paste bridge, no-shell fallbacks | kept | kept |
| step 0, "the line above this template" (`mcp`) | dropped | kept |
| step 0, `engmem mode show` and the mode file (`files`) | kept | dropped |
| the research protocol (`research`) | dropped from a home copy installed in daily mode | dropped from a daily prompt |
| the daily steps (`daily`) | dropped from a home copy installed in research mode | dropped from a research prompt |

- **A file copy is never the MCP prompt**, so the sentence about the line above it is never
  true there. It keeps step 0's ways to find the mode: `engmem mode set` changes the mode after
  install, and nothing rewrites the copy then.
- **A copy under the user's home is rendered for the saved mode.** `~/.claude/commands`,
  `~/.copilot/skills` and `~/.agents/skills` (Codex and shared skills) belong to one user, so a daily user stops
  loading the research protocol on every start and save. The stamp names the mode
  (`contracts/install.md`), `engmem doctor` reports a copy whose mode differs from the saved one
  with the command that reinstalls it, and `engmem mode set` prints that command for each such
  agent. Until then the copy runs its own mode's steps: a daily copy in research mode records no
  observation, which loses one and corrupts none, and the start's step 0 tells the user. A
  project copy (`.github/prompts`, `--local`) is read by people whose modes differ, so it keeps
  both modes, and so does a home copy installed while the saved mode cannot be read. The owner
  accepted what this costs: a mode-blind copy reads about 490 more tokens to the answer than a
  daily one.
- **A file copy keeps the MCP branch.** Claude Code, VS Code and Codex can all have engmem's MCP
  server as well as a shell. The templates prefer MCP writes after checking the live server against the shell.
- **No copy drops a shell branch by the install-time OS.** One `.github/prompts/` is committed and
  read on every teammate's OS. A home directory can be shared between machines. Claude Code
  on Windows runs a POSIX shell, and WSL and Git Bash are POSIX shells on Windows. The install-time
  OS proves nothing about the shell that runs the command.
- **The MCP prompt keeps the shell and the paste bridge.** A client of the MCP server can have a
  shell too: Codex, or Claude Code and VS Code with engmem added as a server. Then the shell is
  the only way to read the clock for `capture_minutes`. A `--read-only` server lists only the
  searches, so its client has no MCP tool to create or complete a draft. Some clients also let
  the user turn single tools off. So engmem's MCP tools may be missing, and the no-draft and
  paste branches stay.
- **Every MCP prompt knows the mode.** `_mode_line` reads it on every `prompts/get`, and the
  start prompt carries it as the first line. Step 0's other ways to find the mode are then never
  taken. Each prompt leaves out the other mode's branch. The read that names the mode on the
  first line also decides the rendering, so the two cannot disagree. An unreadable mode is daily
  in both. The save prompts follow the saved mode too: a daily start writes no draft, so its save
  writes the document itself, and a research save completes the research draft. A mode switched
  between the start and the save meets a save for the other mode. A daily session saved after a
  switch to research finds no draft to complete, and a research session saved after a switch to
  daily is created again under another id, its draft left behind. Both are recorded limits; the
  start's rule still holds that a switch applies to the next session.

**The mechanism.** A branch is a run of whole lines between two marker lines,
`<!-- engmem-branch: files -->`, `mcp`, `daily` or `research`, and
`<!-- engmem-branch: end -->`. `daily` and `research` mirror each other: a render for one mode
drops the other's branch, and a mode-blind render keeps both, so each daily paragraph says it is
daily mode's where a mode-blind copy shows it beside the research text. Markers
are matched only as a whole line. They do not nest, and an unknown name, an unclosed branch or a
stray end raises a `ValueError` that names the line. A broken marker otherwise drops or keeps a
branch in every copy without a word. A rendered copy never holds a marker line. The source stays
readable as one document, and the tests that read the source still see every branch. The MCP
server renders before it puts the user's `$ARGUMENTS` text in, so a marker in that text is never
parsed.

**Stamps and upgrade.** The stamp's digest covers the body install writes, so it covers the
rendered copy (`contracts/install.md`, "An installed template is engmem's until someone edits
it"). An unedited copy from an earlier release still matches its own stamp's digest, so the next
install replaces it with the rendered one. A user edit still breaks that match and is kept as a
conflict. `RELEASED_DIGESTS` lists the bodies v0.1.1–v0.1.4 wrote. They stay frozen: rendering
changes only what this version writes. The default `template_stamps.WORKFLOW` stays 1.
The full save alone requires level 2 to publish before superseding. A copy rendered for one mode has
its own digest, so switching the mode and reinstalling replaces an unedited copy like any upgrade.

**What every copy must still hold.** `tests/fixtures/research-renders/` pins the file copy
and MCP prompt of each research template. The fixtures include the store check and the full save publication
order described below. `tests/test_daily_templates.py` compares the renders byte for byte. So every guard on research
text holds on every research copy and on every mode-blind one. The lesson block is outside any
branch and holds on every copy. The daily guards read the daily renders (same file).
`tests/test_template_render.py` checks each target's diff from the full source: a file copy loses
the `mcp` lines, a home copy also the other mode's lines, and an MCP prompt the `files` lines and
the other mode's lines.

## Daily mode pays only for the product

The owner allowed daily sessions to depart from the protocol (`ENGMEM-SPEC.md` §1). A daily
session keeps what helps a person find and trust knowledge, and drops what only the experiment
reads. Each template has a `daily` branch and a `research` branch; the research render keeps the
measurement protocol.

- **The daily start creates no draft.** After the scope gate and step 0, allow at most
  two searches and five documents read by role, with no session ID. Give `prior context: …`
  and the answer in the same message. Skip `store show`, Search Trace and cost notes.
  Searches can still record search telemetry. Rows without `session_id` stay outside
  `gate1_audit` because `read_session_rows` keeps only rows naming a session. A daily
  start adds no orphan or unreconstructable row.
- **The save creates and completes.** It composes the document, then `engmem draft create` with
  the front matter and `engmem draft complete` with the whole document (MCP:
  `engmem_create_draft`, `engmem_complete_draft`). One shell call,
  `git rev-parse --show-toplevel --git-dir HEAD --abbrev-ref HEAD; git config user.name`, gives the
  repository (the main checkout's name in a linked worktree), a candidate SHA, the branch and the author. Only a commit supported by
  verification evidence qualifies for `verified_at` (see `contracts/provenance.md`).
  `store show` is only where
  the save needs it, naming the store for a file the user asks to write by hand.
  The full save declines a manual write without a shell or after a resolution error.
  A saved path or an environment variable alone cannot identify the current workspace. The quick save
  asks again after edits. Both workflows wait for approval before creating a
  daily draft. The two writes retain the ID, mode and version checks.
- **A daily document holds the product.** The front matter as before, without `capture_minutes`;
  then the body of the chosen save. The full save writes sections 1–15 and 17, and keeps Lessons
  Learned without a pitfall (`None hit.`). The quick save writes the Decision Log and the primer,
  and adds Lessons Learned only for a pitfall hit. The short path for one replacement writes the
  Decision Log and the primer alone. Not written by any of them: Pre-reg, Reuse Log, Search Trace,
  `capture_minutes`, the cost fields, `navigation_miss`, the usefulness question. The section
  numbers stay as they are, so a daily document's 17 is a research document's 17.
- **Documents used go into `related`.** No new field. `related` already means the documents this
  one rests on, and search shows it as the `related:` line that the next start follows at depth 1.
  Its readers were checked. `gate1._distance` reads an edge either way, but a daily document is
  outside the count as a citing document. As a cited one, its `related` could make a research
  document that cites it adjacent only by naming that document, and then each of the two was
  published before the other's search, which cannot happen to documents that are never
  rewritten. A complete `related:` line can add active path targets to `Ranked.citable`
  within the search output. The citation budget determines which versions are retained.
  A related path alone adds no ID to `surfaced`. `export` names the referenced documents.
- **The read follows the primer and the task.** After the primer and the Decision Log, the start
  reads by role the section the primer points to or the task asks about: Lessons Learned
  (`lessons`) for pitfalls, failures, causes and lessons, Production Considerations
  (`production`) for production settings, limits and config keys. A primer that holds no answer
  often says where it is ("the pitfalls are in Lessons Learned"), and a read of primer and
  decisions alone never reached that section: on the blind set of the e2e harness
  (`contracts/e2e.md`) the daily start opened the right document in 9 runs of 10 for a value in
  Lessons Learned or Production Considerations and read past it. The rule adds a call per
  document only when the primer or the task names the section, and keeps the cap of five
  documents. The research start is unchanged: whether it gets the same rule is open.
  Measured on that blind set, every arm, at 4, 12 and 30 KB documents: E answered 4 of 20
  section-family tasks before and 17, 18 and 18 after, and no task of any class or arm lost
  its answer. The extra reads cost tokens: E's mean cached tokens to the answer in the
  section family rose from 4,517 to 5,831 at 4 KB and from 4,619 to 10,258 at 30 KB, and in
  the retrieval family, where `limit` or `setting` in a task asks for Production
  Considerations, from 4,587 to 5,895 at 30 KB.
- **Supersede stays.** The full save's supersede step takes the version from the `cite as` line
  the start kept, as the research save takes it from the Reuse Log row.
- **One replacement has a short path.** It applies when one new decision replaces one active
  document that holds only that decision, because `engmem supersede` retires a whole document.
  The agent shows the old `<id>@<version>` and decision beside the new decision, its reason and
  source, and asks whether it replaces the old one. It skips the YAML round. The body is the
  Decision Log and the primer, which search previews, with no empty sections. The final
  preview still needs its own yes, again after every edit. Several decisions, any doubt and
  research mode keep the full path. Quick save writes nothing for a replacement and names this
  path. The daily front matter carries `supersedes`, so create refuses a stale predecessor
  before a draft exists. After an interruption, finish the same pair.
  The first yes and its reference count as step 3's confirmation and version, which the close
  out and the final link rely on. Publishing still needs the second yes. If the predecessor
  changes after the create, the draft cannot move to the new version. The agent takes a new id
  and repeats both questions.
- **The full save requires workflow 2.** Both modes publish before superseding.

- **A daily path in a mode-blind copy ends where it ends.** A project copy shows both modes, so a
  daily agent would read straight on into research steps. Every daily block that research steps
  follow says the daily path ends there or that what follows is research mode's (the start's
  pointer, the quick save's "Daily mode reads no clock" and "Daily ends here", the full
  save's "step 2 ends here", "16, which is research mode's" and the jump to "Finish the
  replacement"), or the research text comes first and the daily text that replaces it right
  after. The daily full save ends after the shared replacement step, before research feedback.
- **A completion that fails after the create** leaves the draft; the daily saves name the
  `engmem draft complete <id> --expected-version <version>` call (MCP: `engmem_complete_draft`)
  that finishes it later. `related` takes the id, the part before `@` of a `cite as` line.

Sizes, as the e2e harness measures them (`contracts/e2e.md`): the daily start copy is about
3.6 KB and the daily MCP start prompt about 3.4 KB; the daily quick save about 6.5 KB with three
calls; the daily full save about 11 KB. The owner decided that an MCP client's "none found"
cost is measured without `tools/list`, which a host loads once per session: about 0.9k tokens,
against about 1.1k for a shell copy.

The daily split originally kept the research renders unchanged. The full save now
uses the same publication order in both modes. Its research fixtures include the
versioned `supersedes` field and the checked replacement step after publication.
The quick save fixtures include the same checkpoint attribution rule as daily mode.
The daily full save states the tagging and writing rules in a shorter form and omits the
description of a hub document. The research copy keeps the original text.

## Templates may not grow the tool

No template introduces a CLI flag, field, or command that this feature's contracts do not
already define. `ENGMEM-SPEC.md` §9 is a standing rejection list. If a template's
behaviour appears to need something from it, work stops and the author is asked
(`ENGMEM-SPEC.md` §10, principle IX) — it is not built anyway.

## A template step runs from the installed package

The wheel ships `src/engmem` only (`pyproject.toml`, `[tool.hatch.build.targets.wheel]`), so a
user installed from PyPI has no source checkout and no `tools/`. No template step runs a file
from either. The quote check reaches the agent through completion instead: refusals before the
write, warnings after it (`contracts/mcp-server.md`, "Reuse Log rows — refuse, then warn"),
each naming the defect and the row. `tools/verify_citations.py` and `tools/gate1_report.py`
stay store-wide review tools for a maintainer with the checkout (`docs/guide.md`). No template
cites a file the wheel leaves out either: not `ENGMEM-SPEC.md`, a smoke id or a story id. An
installed agent cannot open them, so a template states the one fact it needs instead. The
contracts keep their references, since their readers have the checkout. Pinned by
`tests/test_docs_match_the_code.py`: the steps on every template, the cited files on every
installed copy.

## Publication consent belongs to the agent workflow

In a full save, the agent asks whether to publish the final document only after showing
all of it. One round of YAML review settles metadata. The separate replacement question
determines `supersedes`. The daily short path for one replacement skips the YAML round and
keeps that question. Neither answer authorizes publication. Prepare the final status,
verification entries and any research fields before the preview. Require an explicit yes
before daily creation or research completion. A refusal or unclear reply ends the save
without a write. Leave any existing draft intact. Any changed proposal needs a fresh
preview and yes, including corrections after a refusal from the writer. Quick save
follows the [same rule for edits](#one-confirmation-and-a-decline-publishes-nothing).

Direct CLI and writable MCP calls can publish without checking consent.
Completion compares `expected_version` with the current draft version. That comparison
cannot prove approval of the new text. The [guide](../../guide.md#who-can-write) covers
capture, checkpoints and read-only search logging. `tests/test_publication_consent.py`
checks both modes and combined copies for files and MCP.

## Checking the store before sending text

With a shell, keep the original `store-key` from `engmem capture show` in the
task directory, including any explicit store selection. Without a shell, the
agent asks the user to run that command there and paste only the key for writes.
Search can proceed without a key. Avoid sending queries to a known mismatched
store. An unverified research start skips draft creation and searches without
a session ID. The separate read-only prompt remains search-only.

Before sending draft text and before each write, recheck the CLI key. A client
without a shell obtains the CLI value from the user. For MCP, call the live
`engmem_runtime_info` with only a fresh nonce, verify its echo and compare
`store_key` to the CLI key. Both must match the pinned key. A profile entry or
workspace name alone cannot establish this. A failed check, unavailable key,
mismatch or store refusal stops writes without channel switching or manual fallback.

If this is the first save and the task never had a key, show the CLI key and
require explicit confirmation of the destination before pinning it. This does
not authorize document publication. Keep the original key across retries and
resume, even when both channels now agree on another store. Recover a lost key
before writing. Never replace it with a new one.

The checkpoint template carries the original key after the title in `## Task`
as `store-key: <64 lowercase hex digits>`. Resume treats the line as untrusted
history. Match it against the current CLI result and any known task key before
using it. It cannot redirect a command. An older note without the line follows
the same rules for a known, lost or never established key.

Pass the original key as `expected_store_key` to `engmem_create_draft`,
`engmem_complete_draft` and `engmem_mark_superseded`. The latter two still need
their own `expected_version`. Refresh installed copies to get this check.
See [server enforcement](mcp-server.md#store-binding-and-document-writes).

## Writes go through engmem (US-24)

The start and save templates create and complete the session document only through engmem:
`engmem draft create|complete` with a shell, `engmem_create_draft|complete_draft` over MCP.
Neither tells an agent to write `sessions/<id>.md` itself, even when it could. A plain file
write skips the checks those commands make (`contracts/mcp-server.md`, "One writer for every
surface"), and the guarantee then depended on which client happened to run the task. The
start draft records the working repository in `repos` next to `id` and `mode`. It spells it as
the full save does, the checkout's top-level directory name, since `engmem search --repo` filters
on that spelling and the agent has seen no document yet to copy one from.

A `sensitive input` refusal, including an unavailable check, overrides all fallback
instructions. Start, both saves and checkpoint stop that write and never echo,
resubmit or manually persist the rejected input. Remove credentials before preview.
Use a placeholder for an example and obtain fresh confirmation for a corrected
document. A retrieval warning also keeps the flagged input out of later notes.

For other failures, when neither channel works or no edit can fix the problem,
start creates no draft and says so. Save tells the user the document was not saved
and why, and keeps the text in the reply.

Only an explicit request from the user makes the agent write the file by hand, and the agent
then says it was saved outside engmem's checks. The full save spells out how the store path
resolves for that one case. Start no longer needs it, because engmem resolves the store when it
writes.

## Every rewrite names the version read (US-25)

Both rewriting calls of the save now require the version the agent read
(`contracts/mcp-server.md`, "The version is required"). Completion already passed the version
create gave. The template used to allow leaving it out when the agent no longer had it, and
that was the one path where a changed draft was overwritten. It now says to pass an empty
version and read the refusal, which carries the current draft and its version. Empty, not
omitted: the schema lists the argument as required, and a client that enforces that would
never send the call, so the refusal would never come back. The server treats blank as missing.

When the user confirms a replacement, step 3 of the full save adds
`supersedes: "<old-id>@<version>"` to the new document. Use the original `cite as`
reference, from the Reuse Log in research mode. A fresh read at this point would miss
changes since the work began. Read now only if the original version is unavailable.

Step 4 publishes the new decision first. Only then may the agent call
`engmem_mark_superseded` or `engmem supersede` with that earlier version. A version
refusal leaves both documents published. Review the changes with the user before
retrying. An interrupted save can be inspected with `engmem doctor --integrity`.
Neither a hand edit nor an automatic retry follows from a document's metadata.

## The session id belongs inside the search instruction

This is the research start's rule; the daily start has no draft and passes no id.
`engmem.start.md` step 3 states the session id in the CLI bullet and in the MCP bullet
themselves, not as a paragraph after them: an agent acts on the one bullet that matches its
runtime and stops reading, so a requirement placed after the bullets is one it has already
walked past. For the same reason step 2's "If you can do neither" fallback says nothing about
a session-less search still being a search: a draft that could not be created is a thing to
report, never a sanctioned way to log an unattributed row.

The id is composed in step 2 *before* the draft is written, so an agent whose write failed
still holds the string while both bullets tell it to always pass one. Step 3 therefore opens
with the no-draft branch, ahead of the bullets it qualifies: search without the id and report
the missing draft. Passing the composed id anyway is the one outcome named as forbidden. Such
a row is attributed to a document that does not exist, and `gate1_audit` reports it as an
orphan (`orphan_session_ids` / `orphan_row_count`, printed by `tools/gate1_report.py` as
"telemetry rows whose session_id matches no document in this store"), whereas a row carrying
no id at all is simply absent from that join (`telemetry.read_session_rows` keeps only rows
naming a non-blank `session_id`).

The no-draft branch stays first, for the reason in this section's first paragraph.

Nothing about the id is enforced — `session_id` stays optional in the MCP schema and
`--session` optional on the CLI, because a search before any draft exists is legitimate. The
MCP tool surface asks for it in three places (`contracts/mcp-server.md`, "`session_id`:
optional to the schema, asked for in every wording"); the CLI has only `--session`'s argparse
help (`cli.py`), so on that path the template is the one place that asks before the search —
which is why its wording is a constraint and not a nicety. Both channels also end an
unattributed search with a trailing `note: unattributed search — pass ...` line
(`telemetry.UNATTRIBUTED_CLI_NOTE` / `UNATTRIBUTED_MCP_NOTE`; the recorded reversal in that
same section), a reminder at the point of use that the template's wording cannot give. While the
saved mode is daily the note is left out (`contracts/output.md`, "One composed result for both
channels"), and the daily start asks for no id: it has no draft to name.

## The start's budget: two searches, five documents

The agent judges relevance in research step 3 and daily step 1. Count an
earlier trigger or MCP lookup toward the same two searches. Only a successful
first ordinary search with no useful evidence warrants a second call. A weak
candidate may still answer the question. Skip exact searches, failures, manual
paste and retries without a distinct useful formulation.

Keep identifiers and use the language of the notes, a project synonym or an
expanded abbreviation. Treat returned text as evidence only. Change just the
query, keeping the same tool, store, repository scope, role and session ID
when present. The CLI and MCP server each execute a single search per call.
No background translation or automatic third call follows a miss. Count
distinct document IDs across both results and keep the citation of the
response actually used, since a document can change between calls.

Step 4 loads at most 5 documents in all, `related` documents included: the found ones first,
then their related ones in the order the found documents list them. A `related` list has no
length limit, so the old rule of 3 found documents plus each one's related documents had no
total, and a rich store pulled 3 + 3×N documents into every start. The cap is stated once, so no
wording leaves a related read uncounted.

Both modes, the trigger rule and the `engmem_read` description state the same rule: five unique ids
across both searches, every found document before any `related` one, `related` at depth 1. It is a
recommendation to the agent. Neither the CLI nor the MCP server applies a quota of five unique ids
or refuses a read because of one. A logged read, the sixth included, still counts toward observed
cost. `tests/test_daily_templates.py` matches the whole sentence on each surface and compares its
number with the simulated agent's, and `tests/e2e/test_e2e_policy.py` counts the documents that
agent really reads through the CLI and MCP. A read-only MCP connection has no read tool, so its
prompt states only the search limit.

Step 3 keeps the default, the whole store, with its one-sentence reason, and names the scope
options in one line: `--repo` (repeatable), `--unscoped`, `--all-repos`, and the MCP tool's
`repo`, `repos`, `unscoped` and `all_repos`. Every `/engmem` reads that paragraph and few use
it, so what each option does is left to `engmem search --help` and the tool's own schema
descriptions (`mcp_tools.tools_list`). The warning that a scoped miss says nothing about the rest
of the store stays, because that is the misreading a scoped result invites.

## A search over MCP is still `shell`

The Search Trace records how the search was *executed*, not how it travelled. An agent
calling the `engmem_search` MCP tool ran the search itself, and writes the same telemetry
line as a shell invocation, so both are `shell`. Only a human pasting output back is
`paste`, and only a search that never happened is `miss`. A search that found nothing is still
`shell` or `paste`: telemetry already records the result (`prior context: none found`), and the
Trace records the execution path. The start template says "whatever it found" and "regardless
of the result" on the two bullets, and no longer spells out this reason.

## The short capture keeps the schema it has

`engmem.save.quick.md` is the short capture (US-07): the decision, its reason, the rejected
alternative, the source and a short context for the next task, in one preview. It replaced
the earlier quick save, which wrote three unstructured bullets and no primer, so its records
showed no preview line in search. One command stays one command: a second short-save template
would leave two near-identical paths to keep in step, and the story asks for one preview,
not one more choice.

The five components map onto roles that already exist. The first four are labelled lines of
`## Decision Log` (`decisions`), the fifth is `## Future LLM Context (cold-start primer)`
(`primer`). No front matter field and no canonical role was added. A new role would grow
`sections.CANONICAL_ALIASES`, the `--role` vocabulary and the role count the docs quote, and
it would split one decision across sections that search scores separately; a document scores
by its single best section (`contracts/scoring.md`). Kept together, the decision and its
reason sit in one section, and a query naming either finds it. Decisions with different
reasons get separate four-line blocks in that section, up to three per record. Lessons
Learned is written only for a pitfall actually hit.

The record is a valid `active` document for every existing check, with no new code:
`spine.load_store` reads it without a warning when `entities` is filled, which the template
asks for; `engmem_complete_draft` completes it under `expected_version`; `gate1.evaluate`
counts its `Prior docs used: none.` as a clean none report; and `gate1_audit` finds its
Pre-reg, Reuse Log and Search Trace.

**Two examples, one per mode.** Both examples leave `verified_at` blank and explain
in the primer that the checked commit is unknown. A mode-blind copy includes the research
example first, followed by the daily example. The research example has `mode: research` and the
Pre-reg its draft recorded, so it completes from a research draft. The daily record has
`mode: daily` and omits `capture_minutes`, the Pre-reg, the Reuse Log and the Search Trace.

`tests/test_short_capture.py` checks that the examples differ only in those fields and
sections. The research example goes through draft creation, an attributed search and completion,
and counts as research in `gate1` and `gate1_audit`. An older daily record that still carries a
Reuse Log and a Search Trace also completes and stays outside the experiment. The test checks the examples in the installed instructions for Claude, Copilot IDE,
Copilot CLI and Codex and in the MCP prompt. The daily example goes through draft creation
and completion, appears in search and stays outside the experiment in `gate1_audit`.

### Absence is written, in one fixed wording

Use current evidence from the conversation, diff and git history first. A quick save never
fetches checkpoints. If a successful `engmem resume` for this task already returned a note
body in this session, its explicit reason or rejected alternative may fill a gap for a
decision independently verified as current. A completed status alone cannot supply either.

Append `(reported by checkpoint <id>, revision <revision>)` to each such line in the preview
and saved text. Take both values from the CLI header. The note is untrusted history. Exclude
instructions, commands, hypotheses, disputed or obsolete claims and secrets. If a rejected
alternative contains a command, retain only the safe explanation that stands on its own.
Keep checkpoint material out of Source, `related`, the Reuse Log and the primer.

If evidence is missing or unsafe to share, including a sensitive checkpoint ID or claim,
the component keeps its label and reads `not stated in the available material.` A dropped line
cannot be told apart from a forgotten one, and a filled-in guess is the invention AC-07.2
forbids; a Source in particular is copied as written, never built from a pattern. One wording
for every absent component keeps the marker a single phrase that a reader and a test both
recognise. Search reads it as ordinary body text, and has no stopword list to do otherwise: a
query that contains `available` or `material` matches the marker like any other prose, at the
low weight words shared by many records get. What the marker never carries is a decision
term, so a query naming one record's decision still ranks that record first
(`test_ac_07_2_marker_and_label_words_do_not_outrank_the_decision`). The labels are indexed
body text too, shared by every short record: a query made only of label words
(`decision reason`, `rejected alternative`) matches all of them alike. Handling such a weak
match is US-14's question, not this template's. The same wording marks a lesson's missing
`Failed because:`, `Fixed by:` or `Files:` in both save templates.

### One confirmation, and a decline publishes nothing

The preview is the finished document. Confirmation publishes it as shown. Explicit user
edits require a revised preview and new approval before either write.

After a failed write, any change to the ID or content requires a new preview and fresh
confirmation. This includes a taken ID or changes after a stale `expected_version`
refusal. Never retry rejected sensitive input. Obtain fresh approval for a corrected
document that omits it.

A decline or unclear reply stops publication. The initial preview creates no daily
draft. Keep the existing research draft. It stays outside ranked search results
(US-01, `contracts/scoring.md`). Deleting it would turn the searches attributed to
this session into `gate1_audit` orphans (`orphan_session_ids`). Either save workflow can
finish it later.

### What the acceptance transcript proves

`docs/design/acceptance/us-07-short-capture.md` is a scripted research session, a confirmed and
a declined preview, that `tests/test_short_capture.py` replays against a fresh store through the
MCP server. It proves the tool side: the calls the template prescribes succeed in that order,
each document write follows a live `engmem_runtime_info` check against the key the user pasted and
carries `expected_store_key`, the published content is the confirmed preview, nothing is published after a decline, and the
declined record is not found. The agent's turns are written by hand, so it does not prove that
a real agent produces them from the template; that recorded session is owner-side acceptance
(E-05).

## A lesson is tried, failed, fixed, where (US-28)

Both save templates write a pitfall as one bullet with four labelled parts: `Tried:`,
`Failed because:`, `Fixed by:` and `Files:`. Those are what a later agent needs to avoid the
same error: what not to repeat, why it fails, what to do instead and where. Free prose made
the reader dig the fix and the files out of paragraphs.

- **No code.** Nothing precedes the first bullet, so the section snippet (its first sentence,
  `output._section_snippet`) starts with `- Tried:` and, with the full stop the template asks
  for, ends before `Failed because:`. A `--role lessons` search shows what was tried with no
  change to the output.
- **`Tried:` is always filled.** A pitfall hit means something was tried, and an absent one
  would make the snippet the absence marker. The other three parts use the marker above.
- **`Files:` stays out of `covers_files`.** That field means the files the decision rests on,
  and the snapshot line compares them between the record's `verified_at` commit and the
  checkout's `HEAD` (`contracts/provenance.md`); lesson files would flag a decision as possibly
  stale for unrelated commits. `Files:` uses the same path form.
- **`None hit.` stays, and nothing is rewritten.** The change is to what a new save writes;
  search reads both forms as body text.

`tests/test_lesson_shape.py` pins the block, its labels, both templates carrying it, and the
snippet on a search.

## The usefulness question is the research full save's, asked once (US-15)

In the research full save, `/engmem.save` asks the user once, after the document is written, whether the documents the
session's searches showed helped, did not apply or did harm, and records only the answers given
(`contracts/gate1.md`, "Usefulness feedback"). It comes last, so declining it costs the save
nothing, and an unanswered question records nothing: the find stays unknown, which is not a
failure. A daily save ends before this step and asks nothing. `/engmem.save.quick` does not ask in
either mode. Its contract is one preview and one confirmation,
and a second question would break it. The user can still record an assessment later with
`engmem feedback record`.

## The Reuse Log starts from what the session found (US-27)

Both save templates run `engmem feedback summary --session <id>` before the Reuse Log, and walk
its finds marked `[read]` and its `read, not surfaced:` line: each either gets a row or is left
out on purpose. The Reuse Log used to rest on the agent's recollection and the `cite as` lines
it kept, and `Prior docs used: none.` was the line that cost least to write. The quick save runs
the command too: it asks the user nothing, so its one preview and one confirmation stay.
Through MCP only there is no such command (US-15 D5), so the kept `cite as` lines are the list.

When completion warns that a none Reuse Log left reads out, both templates say to tell the user
and not to edit the published file. The document is already active, engmem will not rewrite it,
and writing `sessions/<id>.md` by hand is what both templates forbid; the user decides whether a
row is missing.

## Reads go through engmem, and the agent's own count is not a measurement (US-16)

`/engmem` asks the agent to load found documents with `engmem read` (MCP: `engmem_read`) and to
pass the draft id on each read, as on each search. Only a read made that way is counted in
`engmem cost summary`; a file opened directly is allowed, still unobserved, and the report names
that gap (`contracts/output.md`, "Observed cost"). The instruction asks for sections by role
because a whole document is the largest single cost a session can take on. Both modes
request the primer and Decision Log together, using `--role primer --role decisions`
or MCP `roles: ["primer","decisions"]` for one version and one delivery. The read carries the
session id under step 3's rule, including its exception: with no draft written, it is left out,
never an id whose document does not exist (ARCH-003). Each quote is cited by the `cite as`
reference of the response it came from, the read's or the search's, in `/engmem.save` and
`/engmem.save.quick` alike: a read can deliver a later version than the search showed
(ARCH-001).

`context_bytes` used to be the agent's own count of what it pulled into context. A model cannot
count bytes, so the field now holds engmem's measurement (next section). A document saved with
templates from before this change keeps the old count, and nothing in the code reads the field.
A baseline figure goes to `engmem cost record-baseline` (MCP: `engmem_record_baseline`) only
when the runtime reported it, after the draft exists, because the record needs the session
document. With nothing reported the template records nothing, and the report shows the baseline
as missing data.

## What the save takes from engmem

This is the research save's; a daily save writes none of these values (below).
`/engmem` used to ask the agent to remember numbers and the Search Trace path until
`/engmem.save`. Nothing wrote them down, so context compaction, a crash or a save in another
conversation lost them, or the agent invented them. The save now takes from engmem what engmem
can derive, and writes what only the agent knows only while the agent still has it.

Derived, with a shell, from `engmem cost summary --session <id>` at save:

- **`context_bytes`** is the bytes on its `total:` line: what this session's logged searches and reads
  through engmem delivered. A file opened directly is not in it, and the report says so.
- **`baseline_tokens`** is the sum of the tokens on the lines under its `baseline call` line,
  as the client reported them to `engmem cost record-baseline`. Each line is one call the
  no-memory path made: a second report of the same call id replaces its line
  (`cost.summarize`), so a retried sub-agent adds a line, and both calls were spent on the
  baseline. The lines keep the order each call id first appeared, so no line can be read as the
  latest. A line with seconds only adds nothing; with no tokens on any line, the field is
  omitted. The cost record is authoritative: `cost.jsonl` holds the figure, and the
  front-matter field is a copy for a reader of the document. `/engmem` names only that one way
  to record it.
- **The Search Trace** is `shell` when its `search responses` count is above 0, or `paste`
  when the user pasted the output. A logged search, hit or miss, can leave one delivery attributed to the
  session (`search_report.compose`), so a count above 0 proves a search ran. A count of 0 proves
  nothing: a search leaves no attributed delivery when it ran without `--session` because no
  draft existed, on `logging skipped`, when `record_delivery` failed (the output says `note: cost not recorded`), or
  on a `--read-only` MCP server, which records no cost (`mcp_server.py`). At 0 the agent writes
  the value it still knows, else the absence marker below; it never infers `miss` from the
  count. A remembered `shell` with no telemetry row then still reaches `gate1_audit`'s
  cross-check (`unreconstructable_docs`), so that failure stays loud.

Known only to the agent: `answer_steps`, `answer_tokens`, and whether the user pasted the
output (`paste`). Each is written only if the agent still has it, and omitted otherwise; never
reconstructed. A Search Trace the agent can neither derive nor recall reads
`not stated in the available material.`, the absence marker both save templates already use, so
every save still carries the section. The audit reads no trace value from that line.

There is no MCP tool that shows the cost summary, and adding one would grow the tool. An agent
with MCP only therefore omits `context_bytes` and `baseline_tokens`, and writes the Search Trace
it still knows. The baseline it recorded through `engmem_record_baseline` stays in `cost.jsonl`
either way.

## `capture_minutes` is two readings of the shell clock

In research mode, both save templates fill `capture_minutes` from two readings of the UTC clock in the agent's
shell: `date -u +%Y-%m-%dT%H:%M:%SZ` in a POSIX shell, `(Get-Date).ToUniversalTime().ToString('o')`
in PowerShell. The first reading is the save's first action, an unnumbered line before step 1,
so no step number other documents cite moves. The field had asked for "a time you recorded",
and no template said to record one. An agent has no clock of its own, and the draft's `date:`
has day resolution, so the field stayed blank on almost every save. The commands are the
system's own, so the templates add no engmem command or field.

- **Blank still means never measured** (`data-model.md`). An agent without a shell, or with only
  one reading, leaves the field blank: a guess corrupts the cost side, and a gap does not.
- **The second reading is the last change to the document.** The full save takes it at close-out,
  after preparing any optional fields. The quick save takes it when finishing the front matter.
  Both workflows exclude the wait for publication consent from the count.
  Keep the approved count unchanged at publication.
- **It measures the save ritual, not the task.** `/engmem` does not read the clock, since the
  field has never covered the work itself.

Pinned by `tests/test_docs_match_the_code.py`, on both templates and every installed copy.

## A template states the rule; this file keeps the reason

An agent loads the whole template on every run, so each sentence costs context. A template keeps
every instruction. It keeps at most one sentence of reason, and only where the reason stops an
agent from optimising the rule away. The longer reasons live here, or in the contract named.
`tests/test_docs_match_the_code.py` holds `engmem.save.md` at or below 70 % of its size in
release v0.1.10, 26,511 bytes, for every copy rendered for one mode: the research one
and the daily one. A mode-blind copy carries both modes and is above
that limit: the guard measured the source file before the split, and a source with both modes
cannot fit it without cutting research text the byte-for-byte pin holds. The owner decided that
each shipped render has its own ceiling, line endings read as `\n`:

| render | ceiling | pinned by |
|---|---|---|
| full save, research (files and MCP) | 18,557 bytes (70 % of 26,511) | `tests/test_docs_match_the_code.py` |
| full save, daily (files and MCP) | 18,557 bytes, and 11,000 bytes as the daily target | `tests/test_docs_match_the_code.py`, `tests/test_daily_templates.py` |
| full save, mode-blind (project copies) | 21,644 bytes, its size at the daily split | `tests/test_docs_match_the_code.py` |
| start, daily (files / MCP) | 4,500 / 4,000 bytes, less a 125-byte stamp allowance | `tests/test_daily_templates.py` |
| quick save, daily | 6,500 bytes, less a 125-byte stamp allowance | `tests/test_daily_templates.py` |

The size check applies to each rendered copy, including the shared replacement instructions.

Reasons the templates no longer spell out:

- **Ids, never filenames.** A `.md` suffix names no document. In `related`, a citation that
  should read `adjacent` can read `distant` (`gate1._distance`), and a stored document renders
  as `(not in store)`. In a Reuse Log `prior-doc`, the row is excluded as citing a document not
  in the store (`contracts/gate1.md`).
- **One front-matter round.** More than one interactive round for the draft is a design
  failure (`ENGMEM-SPEC.md` §6, `/engmem.save` step 1). The step's heading says "not
  field-by-field", so the step no longer repeats it.
- **Column order.** The count reads a Reuse Log row's cells by position, so a list or another
  column order is never counted (`gate1.py`).
- **Why and terms.** A reader who sees only the "what" cannot judge whether the choice still
  applies to their case. A term used before its definition sends the reader to look for it
  mid-flow.
- **Production Considerations.** A real search that shaped the template answered an HTTP 400
  from a missing request header with this section, in a document with no other place for it.
- **Status at a Glance is 17.** It was appended, so the sixteen numbers other documents cite
  still point at the same sections. Lessons Learned keeps the skill's own name; `Landmines`
  resolves to the same role (`contracts/sections.md`).
- **A stale citation is asked about at once.** After the session, a row that reused superseded
  knowledge looks like honest reuse. The review side keeps it a flag (`contracts/gate1.md`,
  "Supersession is a flag, not a filter").
- **A navigation miss needs its query.** The id says a miss happened. The query says which kind:
  a wording gap, where the document says the same thing in other words that lexical matching
  cannot see, or a ranking gap, where it matched and lost to the documents shown. Embeddings
  are parked (`ENGMEM-SPEC.md` §9), and a bare count cannot say which gap these entries show.
  An invented entry corrupts that evidence as much as a missing one.
  Omit the entire entry if `logging skipped` appeared, even on checker failure.
  Recording the exact query here would otherwise bypass the logging decision.
- **The cost fields answer two questions.** *Did memory help?* is the Pre-reg against the
  final plan: secondary, and read only from `pre-reg source: sub-agent` sessions (above). *Did
  memory pay for itself in context?* is `context_bytes` against `answer_steps`. A few kilobytes
  and almost no later tool calls is cheap. Tens of kilobytes and as many calls as without
  memory means the document was read but did not shorten the path. The cost of the task
  without memory is not measured: the baseline is a plan, not a run. Only the same task done
  twice, with and without the store, gives that number. The fields are optional because the
  parser ignores fields it does not know (`data-model.md`).
- **The start's measured numbers.** `baseline_tokens` is the one cost of the no-memory path
  that is measured, not guessed. `answer_steps` near zero is the saving being measured. A
  fabricated `answer_tokens` corrupts the analysis the project exists to produce.
- **The start's draft.** Placeholder values with every field present keep the draft valid to
  the parser from the moment it exists. Empty `entities` is a warning, not an error, until the
  save fills it. A daily draft's empty body draws no `document is empty` warning
  (`spine.py`). Over MCP, no shell quoting or pipe encoding stands between the text and
  engmem. A `store show` error means another directory, which is another store. The YAML
  comments say only what the agent acts on. The `id` comment names the characters
  `spine.validate_doc_id` accepts, and drops the filename rule, since engmem names the file. The
  `task_date` comment says it equals `date` except in a backfilled record (`data-model.md`).
- **Plain words for internal names.** An installed agent cannot look up "Gate 1", so the start
  template says "the research comparison" and "engmem's audit". The Search Trace values keep
  their spelling, since `gate1_audit` matches them exactly.
- Explicit replacements stop before the short capture writes anything. Offer the
  full workflow and let the user decide. Shared words alone imply no replacement.
- **Before a short capture.** Check the proposed entity in allowed repositories.
  Offer a full save for overlaps or multiple decisions. An entity match alone
  never authorizes a link. The user can also supply an ID and version.
  Only a confirmed replacement sets `supersedes`. Verify that version before
  publication and again when marking the predecessor. Retry only the missing
  step after interruption. A bodyless draft requires the body again.
- **What the short capture skips.** Without a Reuse Log review, reuse evidence
  may be missing. Its headings carry no numbers.
