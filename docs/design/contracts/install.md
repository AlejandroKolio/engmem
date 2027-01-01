# Contract: install and uninstall

Source: `src/engmem/install.py` (templates, trigger rules, the install and uninstall commands),
`mcp_clients.py` (the Claude Desktop and Codex MCP entries, whether one still launches this
engmem with this store, and the ChatGPT steps), `claude_hooks.py` and `unsaved_drafts.py` (the
SessionStart hook and what it prints) and `user_files.py` (reading and atomically replacing a file engmem does
not own). What each agent mode writes, and where, is `ENGMEM-SPEC.md`
§5. This file records how those writes happen; each rule was learned from damage.

## Two kinds of file, and only one of them is engmem's

**engmem's own files** — the templates in `~/.claude/commands/`, `.github/prompts/`,
`~/.copilot/skills/<name>/SKILL.md` and `~/.agents/skills/<name>/SKILL.md` — are rewritten whole
by every install and can be rebuilt from the package at any time. They stay engmem's only until
the user edits one (next section). Since US-26 `_write_template` stages and replaces them through
`replace_user_file`, like the user's files. Before that they were written in place, on the
grounds that a torn write cost only a re-run. That no longer holds: a torn template no longer
matches its digest, so the next install would keep it as the user's edit, and the client would
go on loading half a command. A new template is therefore created `0600`, as below; the client
that reads it runs as the same user.

**The user's files** — the trigger-rule file (`CLAUDE.md`, `.github/copilot-instructions.md`,
Codex's `AGENTS.md`), `claude_desktop_config.json` and Codex's `config.toml` — hold content engmem cannot regenerate (the user's own
instructions; every other MCP server they configured, tokens included), and engmem rewrites
them **whole** to append or drop a couple of lines. They go through `replace_user_file`,
which stages a sibling temp file with `staging` (the store's own staged write; there is no
second implementation here) and `os.replace`s it, so a failure mid-write leaves the original
exactly as it was. Anything raised between the stage and the commit — a `BaseException`, not
only an `OSError` — takes the temp file with it: that file is a full copy of the original, API
tokens included, and a Ctrl-C would otherwise leave one behind per run.

Four consequences follow, each deliberate:

- **A new file is created 0600, an existing one keeps its mode** (`staging.commit` restores
  it). The Desktop config routinely carries other servers' API tokens, so private-by-default
  is the side to err on when engmem is the one creating it.
- **A symlink is written *through*, never *over*.** `replace_user_file` resolves the link
  first and replaces the target; `os.replace` on the link itself would leave a regular file
  where the link was, and a `CLAUDE.md` symlinked into a dotfiles repository is the ordinary
  setup. This is the opposite of `backfill`'s rule for store documents, which refuses a
  symlink outright (`contracts/backfill.md`, "What the replaced file inherits"); its reasons —
  a relocatable store, two names sharing one `id` — do not apply to a fixed path in the user's
  own home.
- **A read-only file in a writable directory is still replaced**, with its mode restored. The
  directory is where the permission lives, as in every atomic-replace editor; refusing would
  let a `chmod` on a dotfiles copy block the install.
- **A hard link is broken.** `os.replace` puts a new inode at the path, so a second name for
  the same `CLAUDE.md` keeps the old content and stops tracking the one engmem wrote. Not
  worked around: the alternative is truncate-and-rewrite in place, which trades a broken link
  for a destroyed file on a full disk or a crash, and a hard link to a config file is rare
  where a symlink is the setup engmem protects.

## An installed template is engmem's until someone edits it (US-26)

Before US-26 install overwrote every template whole, and doctor compared only the version in its
stamp. An edit the user made to a skill, such as a team step, was lost without a word on the
next upgrade. AC-26.3 asks for the edit to survive or for a reviewable conflict.

**Knowing what engmem wrote.** The stamp carries `sha256:<digest>`: the first 16 hex digits of
the SHA-256 of the file without its stamp line, line endings read as `\n`
(`template_stamps.digest`). The body is the copy rendered for that agent, not the source
template (`contracts/prompt-templates.md`, "Each target gets the branches it can take"), so a
copy written before rendering still matches its own digest and is replaced. A file whose body
still matches is one engmem wrote and nobody changed, so install replaces it. Stamps written
before US-26 have no digest. For them
`template_stamps.RELEASED_DIGESTS` lists the digest of every template v0.1.1 to v0.1.4
installed, for every agent. They were computed by installing each tag into a scratch home, and
an unedited old file is recognised by that list (owner decision, 2026-10-15). Treating every old
file as an edit was rejected: the first upgrade from 0.1.4 would then stop on every template of
every client. Overwriting them unchecked was rejected because it is the silent loss this story
removes. A body that matches neither, including a file with no stamp, cannot be shown to be
engmem's, so it is kept. A file identical to the one about to be written is replaced whatever
its stamp, since nothing can be lost.

**The conflict is a file beside the edit** (owner decision, 2026-10-15). The user's file is left
as it is, byte for byte; bytes that are not UTF-8 count as an edit too, since nothing shows them
to be engmem's. This version's template goes next to it as `<name>.engmem-new`, a name no client
loads as a command or a skill, because it does not end in `.md`. Install finishes everything
else, says `engmem install incomplete` on its first line, prints one `conflict:` line per file
with both paths, and exits 2. The way out it prints is one: carry any edit worth keeping into
the new file, then move it over the old one. The result carries this version's stamp, so doctor
reports at most an edited file, never an incompatible one. Merging the other way, into the old
file, was the first wording and was wrong: the old file keeps its old stamp, so it stays
incompatible to doctor and conflicting to every install however much of the new text it holds.
The line says so: until the move, the file keeps the workflow it was installed with.

The `.engmem-new` file is where the user is told to put the edits they keep, so it can hold
their work too. Install overwrites it only while its body still matches its own stamp, which
means nobody has touched it since an install wrote it. Once the user has carried an edit into
it, a re-run leaves both files as they are. The `conflict:` line then says the merge is in
progress, and that deleting the file starts again from this version's template. Without this
rule, re-running install mid-merge (a dotfiles bootstrap, or a "did it work?" check) erased the
carried edit without a word. `uninstall` follows the same rule. It removes a `.engmem-new` only
while it is engmem's text, and says so when it keeps one.

A file the user keeps editing stays theirs, and is compared again on every install. Once the
file is engmem's again, the next install removes a `.engmem-new` it left earlier and nobody
edited, and so does `uninstall`. Stopping before writing anything was rejected, because it leaves the user nothing
to compare against. Replacing the file and keeping a backup was rejected, because the edit
would silently stop taking effect.

Outside the shared skills directory, `uninstall` still removes edited templates.

## Shared skills

`skills` and `codex` render the same five files in `~/.agents/skills`. Each uses the
skill name for cross-references and shows the Codex invocation once. Only `codex`
writes a trigger rule and MCP configuration.

A single `.engmem-owners.json` beside the skill directories records `skills` and
each `codex:<resolved CODEX_HOME>` once. The same files can serve multiple stores.
A profile's MCP entry alone cannot establish ownership because users can supply
their own. Install and uninstall use the same document lock and replace the
record atomically. Before this record existed only Codex installed these files,
so migration checks for an unchanged matching template and the original managed
MCP block or trigger marker in the active profile before assigning it ownership.
If that evidence is missing, the command asks for the original `CODEX_HOME`.
A malformed record, link or non-regular skill file stops the operation before
any Codex configuration is changed.

Removing one owner leaves the files intact for the rest. The last uninstall
checks the template name and body digest of each skill and pending copy before
deleting it. Edits and unrelated files stay in place.

## A home copy carries the saved mode

The copies under the user's home (`~/.claude/commands`, `~/.copilot/skills`, and
`~/.agents/skills` for Codex and shared skills) are rendered for the saved mode (`install.copy_mode`): a daily user's
copy has no research steps, a research user's no daily ones (`contracts/prompt-templates.md`,
"Each target gets the branches it can take"). A project copy (`.github/prompts`, `--local`) is
read by people whose modes differ, so it keeps both. A home copy installed while the saved mode
cannot be read keeps both too: rendering it as daily would hide the research steps from a user
whose file is only damaged, and the file's error reaches the user from `engmem mode show`.

**The stamp names the mode** as an optional token after the workflow level:
`<!-- engmem-template: <name> v<version> workflow <level> mode daily sha256:<digest> -->`. A copy
that keeps both modes has no token, and every stamp written before the token existed still parses
(`template_stamps.read_stamp`), as a copy with both modes. The digest covers the body as before,
so a copy rendered for one mode is replaced like any unedited copy when the mode or the version
changes. An engmem from before the token cannot parse a stamp that carries it, so a downgrade
treats that copy as the user's and puts its own beside it, as it does for an edit.

**A copy can fall behind the mode.** `engmem mode set` rewrites no copy. It prints
`engmem install --agent <agent>` for each agent whose home copies carry the other mode
(`install.agents_installed_for_another_mode`), and `engmem doctor` warns about such a copy
(`contracts/doctor.md`). The MCP prompts need nothing: they are rendered on every call.
`template_stamps.workflow_for` selects level 2 for `engmem.save` in both modes because
the full save must publish before superseding. Other templates still use level 1.

## The file is read as bytes, and appended to in its own dialect

`read_user_file` decodes the bytes itself (`staging.read_document`) rather than calling
`read_text`, which translates line endings and silently swallows a byte-order mark; a file
rebuilt from what `read_text` returned hands a Windows user a whole-file diff — every line
re-ended, the BOM gone — for a two-line append. The trigger rule is therefore appended with
the newline the file already uses (`staging.newline_of`), and the BOM is written back. The
Desktop config is the exception: engmem re-serialises that document from scratch, and RFC 8259
forbids emitting a BOM, so it is dropped there.

A file engmem cannot decode as UTF-8 stops the command with a named cause. It is not skipped
and not rewritten from a lossy reading: install's whole job on that file is to append to a
copy of it, and a copy engmem could not read is not one.

The trigger shares one lookup budget with `/engmem` and MCP. After a successful
ordinary search with no relevant result, the agent retries once using a project
synonym or the language of the notes. Only the query changes. Keep identifiers,
scope, store, role and session attribution. Exact requests and errors never trigger
expansion. Reinstalling updates the earlier capture rule in place.

The rule also carries the start's load limit: five unique documents across both searches, found
ones before their `related` ones, at depth 1. An agent that searches on the trigger alone never
reads the start template, so without it nothing bounded those reads. It is an instruction to the
agent, and `engmem read` does not enforce it.

The engineering trigger also directs shell-capable clients to `engmem capture show`.
The agent interprets milestones and asks at most once per decision. The CLI
checks the current preference again when the agent reports an event. Installation
does not enable automatic saves or add a background watcher.

## An earlier wording of the rule is updated in place, never skipped

`_append_trigger_rule` decides "leave alone" on `TRIGGER_MARKER` (`` `engmem search``), a
substring chosen so a rule the user reworded is never duplicated. Every wording engmem has
ever written contains that substring too, so without a second check the first wording
installed on a machine would be the last: a re-run of `engmem install` after the rule changed
would report "already present" and write nothing. That is what happened when `--session`
joined the rule on 2026-09-18 — the rule in the wild still read the earlier wording, and every
CLI search it triggered was unattributed.

The migration runs before the marker check. A line whose stripped text is exactly one of
`LEGACY_TRIGGER_RULES` is replaced with `TRIGGER_RULE` in place — same position, same leading
indent, same line ending, sentinel (if any) untouched, BOM written back — and the install
reports "trigger rule updated". Only an exact legacy line qualifies: a user's own sentence
that merely contains the marker is still skipped, per the rule above. A bare legacy line with
no sentinel (pre-sentinel installs) is updated in place too, without adding a sentinel, so the
file changes by exactly one line either way. `_remove_trigger_rule` recognises the legacy
wordings alongside the current one, sentinel-anchored or bare, so an uninstall on a file that
was never migrated still removes exactly engmem's lines.

`LEGACY_TRIGGER_RULES` grows by one entry each time the wording changes and never shrinks: an
entry dropped is a file somewhere that install will skip and uninstall will leave behind.

The second entry is the `--session` wording, moved there when the owner narrowed the rule to
"engineering work in a repository (not study, writing or personal tasks)". 27 of the owner's 30
unsaved drafts came from non-engineering tasks, mostly over MCP, so the rule names what it is
not for. The start template's scope gate (`contracts/prompt-templates.md`,
"Engineering work only") and the two MCP descriptions that say when to start
(`contracts/mcp-server.md`, "Tool descriptions") carry the same limit, since the rule reaches
only the clients install writes it for.

The third entry is that engineering-only wording, which asked for `--session <draft-id>` on every
search. A daily start creates no draft (`contracts/prompt-templates.md`, "Daily mode pays only for
the product"), so an agent following it in daily mode had no id to pass, and an id it invented
became an orphan row in `gate1_audit`. The current rule asks for the search, and for the session
id only when `/engmem` created a draft for the task, which is research mode. A file holding the
engineering-only wording is updated in place to it, and uninstall still removes that wording.
`tests/support/home.py` carries its own copy of the current and every legacy text, so a change
to either constant fails a test rather than silently moving the goalposts.

## Where the install store persists

`install --store X` initialises X and leaves the CLI store setting alone, even on the first
install (AC-05.2, owner decision 2026-10-08). Only `engmem store set X` writes that setting.
This keeps a test installation from changing the default for later shell commands.

New Claude Desktop and managed Codex entries record the absolute path in the
MCP launch arguments. On refresh, a nonblank `--store` also records an absolute
path, replacing any workspace name. Without that explicit choice, an existing
`--workspace NAME` stays in the client profile. Otherwise refreshing the client
from another project would silently redirect its searches to that project.
The server resolves the name at launch. A user-written Codex entry stays
untouched. The CLI resolves and initialises its store independently.

For Claude Desktop, refresh replaces at most `command` and `args` in the
`engmem` server entry. Keep the remaining fields even on an explicit
store change. In particular, removing `env` could change which registry
resolves the same workspace name on the next launch.

If shell commands would select another store, install names the effective path and source
on stdout. It suggests updating `ENGMEM_HOME`, checking the project binding with
`engmem workspace list`, or running `engmem store set X`, according to the source.
If the selection fails, install reports the cause. The explicit override still worked.
`chatgpt` prints its tunnel steps separately.

Without `--store`, install resolves the saved choice like every other command; a broken one
stops install (and uninstall) before anything is written or removed.

## Preserving read-only MCP launches

The local MCP server normally offers both searches and writes. When an existing
Claude Desktop entry or managed Codex block requests `--read-only`, refreshing
the interpreter or changing the store must keep the search-only tool set.
The installer reads the old launch options before generating the new argument
list. It writes one canonical `--read-only` flag before the `--workspace` or `--store` argument. New entries
keep the default tool set. If the installer cannot parse the existing launch
arguments, it leaves the client configuration unchanged and names the file to
repair. A user-written Codex table remains untouched.

## Keeping a custom launcher

Install regenerates `command` only for a direct launch. The arguments must fit the
program: `engmem` followed by `mcp`, or this interpreter, `python` or `pypy` followed
by `-m engmem.cli mcp`. Names may carry a version and `.exe`, `.bat` or `.cmd`. This
covers entries install wrote and a `uv tool` environment whose Python has moved.
`python mcp` is not one of them: it runs a local file named `mcp`.

Before such a command, install understands a short list of forms:

- `env` followed only by `NAME=value` words, then `engmem`, Python, `uv` or `uvx`
- `uv run` followed by `engmem` or Python, with an optional `--` before the executable,
  or by `-m engmem.cli` directly after the `uv` options, without `--`
- `uvx` and `uv tool run` followed by `engmem` or `engmem@VERSION`
- Python's `-X utf8`, `-I` and `-u`

The accepted `uv` options are `--offline`, `--project`, `--directory`, `--python`,
`--with` and `--env-file`, plus `--no-project` and `--no-sync` for `uv run` and
`--from` for the tool commands. Before `run` or `tool run` only the first three
count. Each option may appear once per group: these three may appear both before and
after `run` or `tool run`, but a repeat within one group is refused. A value may follow
as the next word or after `=`. An empty value, a value starting with `-`, or a value
given to a flag is refused. The list is short on purpose: an unlisted option costs a
hand edit, a misread one changes the store.

They pass the later arguments on unchanged, so the server's options can be read
and replaced. For example, `/usr/bin/env XDG_CONFIG_HOME=B python -m engmem.cli mcp
--workspace personal` chooses registry B. Regenerating the whole command would drop
that prefix, and the same name would then open another store. Install keeps `command`
and every argument up to `mcp`, and replaces only the options after it. It says that
it kept the launcher and did not check the program behind it.

Any other launcher is opaque: a shell, any `env` option including `-S` joined to its value,
an unlisted option, a script, or an unfamiliar program. `sh -c 'exec "$@" --store B'` can follow a
visible `--store A` with its own, and the last one wins. Install exits 2 before
changing the client configuration and asks for a hand edit, even with `--store`.
Diagnostics trust none of the visible options. They report the entry as
`unverified`, without its arguments, and doctor reads no runtime log.

The guarantee rests on names and arguments, not on running the program: a script called
`python`, `engmem`, `env` or `uv` is taken for the real one.

When the launcher or the entry's `env` can change what a `~` path names, or the
store an unpinned server selects, a refresh without `--store` keeps that selection
as written, as it does for a workspace name. Refusals never print a kept launcher.

## Checking the wiring: `engmem store show`

The MCP entries install writes (`claude_desktop_config.json`, Codex's block) record the store
they were installed with, so a later `engmem store set` can leave them pointing elsewhere.
`installed_mcp_wirings` reads both configs — read only, through the same `load_json_object` and
`parse_toml` install uses — and `store show` prints one line per entry: matching, `mismatch:`,
or `unverified:`. A mismatch names the install command that rewires it only for a managed
direct launch that allows writes. A kept launcher, a read-only server and a Codex entry the
user wrote get a hand edit instead. The entry's `--store` is read the way `engmem mcp` will read it, through
`runtime.store_path_of`: the last occurrence wins, a blank value is no `--store` at all (the
server resolves at launch), and a leading `~` is expanded — neither client runs the args
through a shell, so the server expands it itself, and comparing the raw spelling reported a
false mismatch. A value still relative after that has no fixed base (it depends on the cwd the
client launches from) and is reported as such, never as a match or a mismatch.

The shell and the client can disagree about what a route names. A workspace name depends
on the registry, a `~` on the home directory, and an entry without a pin on both and on
`ENGMEM_HOME`. If the entry's `env`, or Codex's `env_vars`, names a variable its route depends
on, or the entry uses a launcher that can, `store show` reports a workspace or `~` route as `unverified:`
with its original spelling. A path depends on the home directory when its first component
starts with `~`, so `./~/work` does too. No environment value is printed. An absolute
`--store` is still compared, except behind an opaque launcher.

The server and diagnostics share the same MCP options, including accepted abbreviations.
Diagnostics parse standard MCP launches without executing a command or printing usage.
Behind a launcher they read only the options after `mcp` ("Keeping a custom launcher").
A non-string argument or a route flag missing its argument cannot establish a store.
The handoff check also rejects such an entry, even if an earlier flag named the intended store.
A config it cannot parse is a `warning:` line, not a failure: the effective store
is still the answer the user asked for. Nothing is rewritten and no document is moved; which
store holds the user's documents is their call (AC-05.4). The comparison itself is
`wiring_verdict` and the fix `rewire_action`, shared with `engmem doctor`, which checks the rest
of one client's wiring (`contracts/doctor.md`).

## Every failure is a diagnosis, never a traceback

`ENGMEM-SPEC.md` §5 promises exit 2 with a named cause on both streams for every failure the
user's own environment can produce: a template path occupied by a directory, an unwritable
directory, an instructions file or a Desktop or Codex config engmem cannot decode, a `git` on PATH that
cannot be executed, a full disk during the replace. `SetupError` is the single carrier: every
filesystem step raises it with the path and the OS reason, and `cmd_install` turns it into
`fail()` plus exit 2 in one place. Uninstall cannot, because by the time it reaches the
instructions file the templates are already gone: `_remove_trigger_rule_reporting_failure`
counts the failure, the summary still prints what *was* removed and names the file left
behind, and it opens with `engmem uninstall incomplete` — a reader who stops at the first line
must not read a partial uninstall as a clean one.

Two paths stay outside that promise on purpose, both bugs in engmem's own packaging rather
than anything a user can act on: a template missing from the installed wheel
(`_template_source`) and one that does not carry the front matter every shipped template has
(`_to_skill_front_matter`). "Fix it by hand and re-run" is the wrong advice for a file the
user does not own; the traceback names the template and belongs in a bug report.

Failures are swallowed in one kind of place. `claude_desktop_entry_present` and
`codex_mcp_block_present` only decide whether uninstall adds its "you may have meant a
different agent" nudge, so a config they cannot read counts as nothing found: the command has
already done its work by then, and a second diagnosis of a file this run was never going to
write would bury the summary that matters. For the same reason `engmem uninstall --agent codex`
looks for its block before it parses `config.toml`: a broken config with no block in it holds
nothing of engmem's, and is not reported. `engmem uninstall --agent claude` does the same with
the Claude Code settings file, and `engmem draft status --hook` swallows every failure by design
("The SessionStart hook").

## The SessionStart hook (US-29)

Sessions were lost at the draft: `/engmem` writes one, and it becomes a record only when someone
runs a save, which is easy to forget. Tools that capture every session through client hooks
solve the forgetting by recording transcripts and tool output, which puts secrets and
customer data into a store that is often synced. engmem takes the trigger and leaves the
recording: `engmem install --agent claude --hooks` adds one Claude Code `SessionStart` hook,
and the hook only names unsaved drafts.

- **The entry.** `{"hooks": [{"type": "command", "command": "engmem draft status --hook",
  "timeout": 10}]}`, appended to `hooks.SessionStart` with no `matcher`, so it runs on every
  start, resume, clear and compact. The command is bare `engmem`, not the interpreter path the
  MCP entries use: the string is then the same on every machine and needs no quoting for any
  Windows shell, it survives a reinstall that moves the environment, and it depends on exactly
  what the templates' own `engmem` calls depend on. The store resolves at run time. A missing
  `engmem` shows as a non-blocking hook error and the session goes on (checked 2026-10-23 in
  the terminal client; the desktop client is not checked). An older `engmem` without
  `draft status` exits 2 with a usage error, which was not checked. `engmem doctor` already
  reports a missing `engmem` and a version mismatch, so it gains no check of its own. Which
  shell runs hooks on Windows is not verified.
- **Which handler is engmem's.** One whose `command` equals that string. Install adds the entry
  only when none exists; uninstall removes every such handler and nothing else — the group's
  `matcher` and its other handlers stay — then drops a group, `SessionStart` and `hooks` that
  the removal left empty. A handler that mentions `draft status` but is not that string (an
  absolute path, `python -m engmem.cli`) is the user's: it is named in a `note:` and never
  removed.
- **Which file.** `~/.claude/settings.json`, or with `--local` the project's
  `.claude/settings.local.json` — the personal file, never the committed `.claude/settings.json`,
  which would remind every collaborator. On the machine checked it is ignored through the
  user's global git ignore file; that cannot be assumed, so after writing it install runs
  `git check-ignore` and, when git says it is not ignored, names it with "add it to
  .gitignore"; when git cannot answer, a different note says so. engmem does not edit
  `.gitignore`. `--local` keeps install's rule that the working directory holds a `.git`
  directory, so it is refused in a linked worktree or submodule, where the hook itself still
  works.
- **Scope.** Uninstall looks in the scope `--local` selects, as it does for templates, so one
  uninstall does not remove the other scope's hook. Whether Claude Code runs an identical
  command twice when both scopes hold it is not verified.
- **Order and failures.** The settings write is the one step of `install --hooks` that can
  refuse — invalid JSON, a non-object, a `hooks`, `SessionStart` or group of another shape —
  so it runs before the templates and the trigger rule, and a refusal leaves nothing, as
  Codex's config does. The file is re-serialised with two-space indentation: keys and values
  are kept, formatting is not. Uninstall first looks for the command in the file's bytes; a
  file without it is not reported when it cannot be parsed or decoded, since it holds nothing
  of engmem's.
- **What the hook reads.** The store's documents, of which it parses only the front matter of
  files whose front matter mentions `draft` (`spine.read_drafts`, a superset that cannot skip a
  draft), and `git rev-parse` in the working directory; nothing else. It never
  reads stdin, which carries a transcript path, and writes nothing in the store or home. A draft
  is named when its `repos` holds the checkout's name under search's scope rule
  (`scoring.in_scope`), newest first, at most three. A draft named otherwise, or with
  `repos: []`, is missed, never another repository's. In a linked worktree or submodule the
  checkout's name is that directory's, so reminders miss there too.
- **What it prints.** JSON with `systemMessage` (shown to the user) and
  `hookSpecificOutput.additionalContext` (given to the agent, which can offer to finish a
  draft), or nothing. Both name only the drafts dated within the last 14 days
  (`unsaved_drafts.RECENT_DAYS`), and add ``(+K older; `engmem draft status`)`` when older
  ones exist. 27 of the owner's 30 unsaved drafts came from non-engineering tasks, and
  naming old ones at every start repeats a reminder about work that will not be saved. With no recent draft the hook prints nothing,
  older drafts or not; `engmem draft status` without `--hook` still lists them all. Every failure once the arguments parse — an unreadable store, a broken
  saved store choice, no git, a bug — prints nothing and exits 0: a hook's stdout reaches the
  agent, and a reminder must never break a session. An import failure or a usage error happens
  before the command runs and is outside that promise. Without `--hook` the same command is
  for a person, and fails as other commands do.

## Codex's `config.toml`: a block engmem owns inside a file it does not

The standard library reads TOML (`tomllib`) but cannot write it, and re-serialising the user's
config through a third-party writer would drop their comments and reorder their tables for a
five-line change. So the entry is plain text between `CODEX_MCP_BEGIN` and `CODEX_MCP_END`,
and both directions work on lines: install appends the block or replaces it where it stands,
uninstall removes the markers, the server and its subtables. Codex can insert project trust
tables before the end marker. Uninstall keeps unrelated tables there verbatim. It recognises
a header only after a complete TOML section so a line inside a multiline value cannot start
a new table. The file still goes through `replace_user_file`, keeping
its BOM and line ending like the trigger-rule files.

Text edits on a structured file are only safe if the result is checked, and checking that it
still parses is not enough: a key the user typed below engmem's header belongs to engmem's
table, and with the header gone it parses fine as part of the table above — `enabled = false`
moved onto another server switches that server off. So every write compares meaning: install
requires the composed file to parse to the original config plus engmem's entry, uninstall
requires it to parse to the original minus that entry (and minus `mcp_servers` when it was
the only server). An inline `mcp_servers = {…}`, which a later table header cannot extend,
fails the same comparison. Every refusal names the path and the fix, and leaves the bytes
alone.

A reinstall rewrites only the three lines engmem owns — `[mcp_servers.engmem]`, `command` and
`args`, the first three after the begin marker — and keeps every later line of the block byte
for byte (`_refreshed_block`). Codex itself writes there: "always allow" on a tool adds
`[mcp_servers.engmem.tools.<tool>]` with `approval_mode = "approve"` inside the block (seen in
a real config on 2026-10-23). The block used to be rewritten whole and a reinstall refused
over any key it would drop, so one "always allow" blocked every later upgrade. The meaning
check now allows exactly `command` and `args` to change. The three lines are rewritten whole,
so a comment on one of them does not survive. They must keep engmem's shape — the header,
then `command` and `args` on one line each, a one-line value being one that parses alone; a
block reshaped by hand is refused with that rule named. A block whose lines were all
commented out holds no entry and is replaced whole, as before. The block is split on `\n`
only: `str.splitlines` also splits on U+0085, U+2028 and U+2029, which `toml_string` writes
raw into a store path.

Where Codex puts such a table when another table follows engmem's block is not verified. If
it lands after the end marker, a reinstall still works, and uninstall refuses with "would
change the rest of" rather than leave a stray `engmem` table behind.

`toml_string` reuses `json.dumps`, whose escapes TOML shares, with two exceptions it handles:
DEL, which TOML forbids raw and JSON leaves alone, and a lone surrogate (an undecodable byte
in a POSIX path), which no TOML string can hold and is refused by name.

An `[mcp_servers.engmem]` without the markers is the user's, and is reported, never rewritten,
never removed: the same rule as `TRIGGER_MARKER` for the trigger rule.

The config step runs before the skills and the trigger rule. It is the only codex step that
refuses on a well-formed environment, and running it last left a refused install with three
skills and a rule already written.

Codex sandboxes shell commands to the working tree by default, so the CLI half of the wiring
cannot write checkpoints, drafts, saves or telemetry to a store outside it. Install says so and
names `writable_roots` instead of editing the sandbox: widening what an agent may write is the
user's decision.

With both channels available, the templates search through the shell, read with `engmem read` or
`engmem_read`, and prefer MCP for document writes, in both modes. Checkpoint and capture commands exist only in the shell. Before
sending draft text and before each write, the agent compares the store keys of both channels
([the check](prompt-templates.md#checking-the-store-before-sending-text)). On a mismatch it stops
without switching channels. `writable_roots` cannot repair a mismatch.

The trigger rule Codex gets is the shared wording, `/engmem` included, where Codex would say
`$engmem`. A Codex-only wording would be one more exact line for install and uninstall to
recognise forever (`LEGACY_TRIGGER_RULES`), for a reference the model reads correctly either
way. Codex reads `AGENTS.override.md` instead of `AGENTS.md` when it exists; install does not
write into the user's override and says so instead.

## Walkthrough: a Codex config of its own (US-17)

Owner decisions, 2026-10-10: the `walkthrough` subcommand is approved (D1); the demo has its own
`CODEX_HOME`, at the cost of one extra sign-in, and credentials are never copied (D2); the
sandbox is widened only in that demo config (D3). Coordinator defaults the owner may override:
D4 to D7 below.

`engmem walkthrough codex` writes a demo `CODEX_HOME` instead of pointing the user's own Codex at
the demo store. The user's `[mcp_servers.engmem]` launches the server with `--store` set to their
store, so a demo run with only `ENGMEM_HOME` changed would send shell commands to the demo and
MCP writes to the real store. That split is the one thing the demo must not allow. Skills are
the exception: Codex reads them from `~/.agents/skills` whatever `CODEX_HOME` says. They name no
store, so the walkthrough uses the installed ones and installs none. It reuses
`install_codex_mcp` (given the demo's config path) and `_append_trigger_rule`, so a re-run is
as idempotent as install, and a user's own entries in the demo config are kept the same way.

Install never widens the sandbox, because that is the user's decision. The walkthrough does,
but only in the demo config it creates (D3): `writable_roots` holds only the demo store, and the
file is written once, so a later edit stays. The Codex login is not copied (D2). Credentials are
not engmem's to move, and the cost is one sign-in.

The demo directory is resolved once (D7), so `writable_roots`, `shell_environment_policy.set`
and the MCP entry's `--store` all name the store's real path. On macOS `/tmp` is a link to
`/private/tmp`, and a sandbox comparing paths could otherwise see two different directories.
Three things about Codex were confirmed only from the strings in the Codex 0.160.0 binary,
never by running it: that `shell_environment_policy.set` exists, that skills are read from
`~/.agents/skills` whatever `CODEX_HOME` is, and how `writable_roots` matches paths. The owner's
real Codex run (E-05) is what confirms them.

Every file the walkthrough creates is opened with `x` (exclusive). An existing file, or a link
left in its place, is never written over. Before anything is written, every path it writes
through is checked: the store and its `sessions/`, the demo `CODEX_HOME` and its two files, the
workspace, and each workspace file with its parent directories. A symbolic link is refused by
name. Any other path whose resolved form leaves the demo directory is refused too. That covers
a Windows junction, which `is_symlink()` does not report, and which could otherwise let the MCP
block be written into the user's own `.codex`. A directory without the walkthrough's marker is
refused when it is not empty: the marker is what makes "re-run" and "someone else's directory"
different.

Both walkthroughs set `ENGMEM_HOME` to the demo store and `XDG_CONFIG_HOME` to
`demo-config/` for the client shells and doctor subprocesses. The Codex launch
and its doctor check also set `CODEX_HOME` to `codex-home/`. Doctor runs with
`PYTHONSAFEPATH=1` so an `engmem/` directory left in the demo cannot stand in
for the installed package. The walkthrough keeps its own environment unchanged.

Setup copies only an explicitly saved mode into `demo-config/engmem/mode`.
Without a saved choice, a new demo uses daily and creates no mode file.
Before writing, setup checks the mode file and its parent directories for
symbolic links and paths that resolve outside the demo. It rejects an existing
demo workspace registry, an invalid saved mode or a demo mode file that
disagrees with the selected mode (exit 2). A rerun leaves a matching file
intact. Choose a new directory to switch modes. The installed skills and
commands stay in the original profile and may need a separate refresh.

`--verify` reuses `_finds` from feedback, so "found" means what the usefulness summary means:
shown to a session other than the document's own, and not only as a weak candidate. It does not
check that the session came later. The session ID must name a unique active record or draft
linked to `workspace`. Daily searches lack attribution, so check the ID and Source manually
in the second chat. Without attributed recall, `--verify` exits 1. Every published record
that qualifies is a candidate, because session 2 may save a `request_id` record of its own; the
check passes when any of them was found. It reads only the short-capture labelled lines
(`Decision:`, `Reason:`, `Source:`), so the walkthrough asks for `$engmem-save-quick` (D6).

The acceptance check `--verify` runs is the source engmem ships, passed to `python -c` with the
workspace on `PYTHONPATH`, never the workspace's `demo_orders/check.py`. The agent can edit that
copy, and an edited copy that prints PASS would otherwise complete the walkthrough. A changed copy
is reported in a `note:` line. What the check imports is still the workspace's `demo_orders`,
code the agent edited, and it runs with the Python engmem runs on (D5). The output says so.

The demo's MCP server, and shell `engmem` commands outside Codex's sandbox, share
`~/.cache/engmem` with the user's store (D4). A demo search can prune cache entries for the
user's documents. They are rebuilt on the next search, the sharing contracts/cache.md already
accepts, and no document is touched.

## Walkthrough: a handoff between Codex and Claude Code (US-18)

Owner decisions, 2026-10-10: `engmem walkthrough handoff` is a demo of its own in the shape of
`walkthrough codex`, for one pair of clients (D1); which client saved a record or ran a search is
read from the demo's per-client routes, never from a new field (D2), so the session record and
telemetry formats stay as §9's measurement freeze has them.

The parts both demos share live in `engmem/demo.py`: claiming the directory, the containment
check, the exclusive writes, the demo `CODEX_HOME`, the doctor gate and the printed environment
lines. `walkthrough.py` keeps the Codex demo and the dispatch; `handoff.py` holds this one. The
marker now holds the name of the walkthrough that built the directory, and each demo refuses a
directory the other built. The two layouts differ (`workspace/` against `orders/` and
`storefront/`), and one store holding both demos' records would let one `--verify` count the
other's sessions.

**One store, two routes.** Codex gets the same demo `CODEX_HOME` as `walkthrough codex`. Claude
Code gets two project files in its workspace, both naming the demo store: `.mcp.json` with the
stdio entry `stdio_mcp_entry` builds for Desktop, and `.claude/settings.json` with
`env.ENGMEM_HOME` and `env.XDG_CONFIG_HOME`. The printed start line sets both variables and passes `--strict-mcp-config
--mcp-config <that .mcp.json>`. That flag makes Claude Code use only the servers in that file, so
an `engmem` server the engineer added at user scope, which names their own store, cannot take
the MCP half of the session while the shell half goes to the demo. That is the same split the
separate `CODEX_HOME` prevents for Codex. Without the flag, a project `.mcp.json` server still
outranks a user-scope one of the same name, but only after the engineer approves it. The
`env` in the project settings covers a start without `ENGMEM_HOME`. Claude Code's docs do not say
which wins when both are set, and here both name the same store.

`CLAUDE_CONFIG_DIR` was the alternative and is not used. It moves `~/.claude` and `~/.claude.json`
as a whole, so the session would lose the `/engmem` commands and the trigger rule that `engmem
install --agent claude` put in `~/.claude`. The demo would then have to install its own copies,
and the docs do not say whether the sign-in moves with it. The commands name no store, so the
installed ones are used and none are written, as with Codex's skills. `engmem doctor --agent
claude` checks them, read only, with the demo store, and the same `not ready:` rule applies.

What was checked against Claude Code's documentation and never by running it: the `.mcp.json`
shape, project-over-user precedence by server name, `--strict-mcp-config` ignoring every other MCP
configuration, the `env` key applying to the Bash tool, and the trust prompt for a new folder.
The command writes nothing outside the demo directory, but the Claude Code session the owner
starts records the folder's trust and project state in `~/.claude.json` and its transcript under
`~/.claude/projects/`, as for any folder. The docs say so and list it under cleaning up, rather
than claim those files untouched.
The owner's real run is what confirms them.

**Who did what is read from the workspace.** Each client works in its own git checkout, `orders`
for Codex and `storefront` for Claude Code, and the save templates link a record to the checkout
it was saved in (`repos`, spelled as the checkout's directory name). In research mode each
receiving session searches with its own draft ID and saves the session. In daily mode the
user checks the ID and Source manually in both chats. A published record
belongs to the client whose workspace it links. A search belongs to the client of the document
its `--session` names. A draft links no repository yet, so a session counts only once it has
saved, and the steps end each session with a quick save for that reason. A record linked to both
workspaces is decided by its `verified_at` anchors: the templates record an anchor only for a
checkout at hand. Anchors in both, or in neither, leave it with no client, and the `missing:` line
names its session as one whose client is unknown, or names the record itself as linking both
workspaces with anchors that do not tell. It is never guessed. The step messages ask each
agent to link the record to its own repository only, because an agent that read about the other
repository tends to link it too. `--verify` cannot see which binary ran a session. That is said in
its `not checked here:` line.

**A mismatch is reported as one, never as a missing record (AC-18.4).** Before it looks at any
record, `--verify` reads the four places a client's store is set: `--store` and
`shell_environment_policy.set.ENGMEM_HOME` in the demo `config.toml`, `--store` in `.mcp.json`,
`env.ENGMEM_HOME` in `.claude/settings.json`. The `--store` values are read with `store_argument`,
the same way `store show` and doctor read them. Paths are compared resolved. When any one of them
names another store, or names none, or its file cannot be parsed, the line is `mismatch: same
store:`. It names each client's store with the file that sets it, and the handoff checks are not
run. With the clients on different stores, a record one of them cannot see is a configuration
fact, not a knowledge gap.

**The two checks (AC-18.1, AC-18.2).** "Found" means what it means in `walkthrough codex` and the
usefulness summary, `_finds`: shown to a session other than the document's own, by a search that
did not show only weak candidates. Weakness is recorded per search, not per result: a telemetry
row says only whether every result it showed was weak (`weak_only`), so a search with one reliable
find counts every record it showed, a weak candidate beside it included. Re-scoring the row's
query at verify time was considered and not done: it would score against the store as it is now,
not as the search saw it, and a per-result flag is a new telemetry field, which §9 freezes. The
`ok:` lines and the docs state the limit. `codex to claude` asks for a Codex record with the short-capture
`Decision:` naming `request_id`, a stated `Reason:` and `Source:`, and a cold-start primer, since
the primer is what the search result shows. `claude to codex` asks for any published Claude Code
record with a stated `Decision:`, `Reason:` and `Source:` and a primer. It counts a search only for
the record whose id its query names, and only when that same search showed that record. The id is
matched whole, between characters that cannot be part of an id (`[a-z0-9-]`), so
`20261011-storefront` does not name `20261011-s`, and a search naming one record that shows
another counts for neither. AC-18.2 is about finding it by its id, and the telemetry
row's `named` says that without the query's text (`contracts/output.md`, "The row never holds
the typed text"). For a row written before that field its `query` is matched the same way.

**The unavailable source (AC-18.3) was already handled by US-11.** A search run where the record's
repository has no checkout keeps the anchor and shows `<repo> <anchor>: unknown, no checkout of
it here`, and the Decision Log keeps the Source. Nothing new was needed for the search. The demo
makes the case happen: the `orders` checkout is not where Claude Code works. Each workspace gets
one commit of the demo files at set-up, so a save has a commit to anchor. That commit is made with
`core.hooksPath` pointed at a directory that does not exist and `commit.gpgsign=false`, so no hook
and no signing setting of the engineer's runs for it. It is made once: a workspace that already
has a `HEAD` is left alone. `--verify` prints the same snapshot line through `SessionCheckout`,
which now takes the directory to look in. It is a `note:`, not a gate: the owner's PASS is the
two finds.

## ChatGPT: nothing to write

ChatGPT's connector lives in the ChatGPT workspace, so `--agent chatgpt` creates the store and
prints the `tunnel-client` commands with `--mcp-command` built from `stdio_mcp_entry`. Unlike a
fresh entry for the other MCP clients, the printed tunnel command includes `--read-only`. It is quoted as one argument for the platform's shell
(`shlex` on POSIX, `list2cmdline` on Windows). Uninstall prints where the
connector is deleted and reports 0, without the "other agent present" nudge, which would read
as if it had looked for ChatGPT's files.

## ChatGPT: which bridge, and what it protects (US-19)

Owner decisions, 2026-10-10 (E-04). D1: OpenAI's Secure MCP Tunnel is the one supported bridge.
OpenAI decides who reaches it, so engmem opens no port and gains no network server or auth
code (`tests/test_no_network.py`, `contracts/mcp-server.md`). D2: a public bridge (`supergateway` plus `ngrok` or `cloudflared`) stays documented as a test setup and is
always called not protected.

So after the tunnel steps install prints two lines, `TUNNEL_BRIDGE_STATUS` and
`PUBLIC_BRIDGE_STATUS` (both in `mcp_clients.py`), shared with doctor so the two cannot drift:

- `bridge:` names the tunnel and says who decides access: OpenAI, not verified by engmem. engmem
  sees neither the tunnel nor the workspace, so it does not say who that is ("your workspace",
  "only", "private"), and the bare word "protected" would claim something nothing here observed.
- `public bridge:` says such a bridge is not protected: whoever holds its URL reads the store's
  documents, titles and search snippets. It also says `--read-only` only refuses writes. Before
  US-19 the README said a leaked URL "can read the store but never change a document", which a
  reader could take as "read-only, so safe" (AC-19.4).

Neither line depends on what is set up, because install sets up nothing for ChatGPT.
`scripts/setup-openai.sh` does run `tunnel-client init`, so its summary names the tunnel only
when that ran in the same run, and otherwise says no bridge was set up. Both forms still leave
the access check to OpenAI. Tests pin both install lines word for word and check that no output
calls anything protected. On POSIX the script itself is run under bash with stub `uv`, `engmem` and `tunnel-client`, both
with and without the tunnel variables, because a text check cannot tell whether the tunnel line
depends on `tunnel-client init` having run. AC-19.1..19.3 (no access without authorization, read
works and writes are refused, a revoked client is refused) are enforced by OpenAI's tunnel, not
by engmem, so they are checked by the owner against the real tunnel: `docs/remote-access.md`.

That procedure runs on a store holding one synthetic document, given inline and loaded by a test
so it cannot drift invalid: whatever the store holds goes to ChatGPT's history, and to an
unauthorized account if a step fails, so a real document there would turn a failed check into a
leak. Every negative step is followed by a positive control, a search from an authorized account
that must add a `telemetry.jsonl` line; without it a refusal could mean the tunnel was simply
down. Revocation must remove one client's access while the tunnel keeps running: deleting the
tunnel or stopping `tunnel-client` refuses everyone and proves nothing about that client.
