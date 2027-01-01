# engmem guide

Everything the [README](../README.md) leaves out: each agent's setup, the store and its settings,
modes, every command and what its output means. How engmem treats your machine and your data is
in [privacy.md](privacy.md); the rules behind each behaviour are in
[design/contracts/](design/contracts/).

- [The loop, and why it is measured](#the-loop-and-why-it-is-measured)
- [Sensitive input](#sensitive-input)
- [Install and connect an agent](#install-and-connect-an-agent)
- [First save](#first-save)
- [Uninstall](#uninstall)
- [The store](#the-store)
- [Daily or research mode](#daily-or-research-mode)
- [The agent commands](#the-agent-commands)
- [Continue unfinished work](#continue-unfinished-work)
- [Search](#search)
- [Read, export and write documents](#read-export-and-write-documents)
- [Session documents](#session-documents)
- [Check the setup: doctor and walkthroughs](#check-the-setup-doctor-and-walkthroughs)
- [Measure: Gate 1, telemetry, feedback and cost](#measure-gate-1-telemetry-feedback-and-cost)

## The loop, and why it is measured

**1. Pre-register.** `/engmem <task>` writes a two-line naive plan *before* it searches
anything — obtained from a sub-agent that knows only the task, so the baseline is not
contaminated by what the store already told you. It never asks you for it and never waits
on it. This step runs in research mode only; in daily mode, the default, it is skipped
(see "Daily or research mode" below).

**2. Search, on the record.** Unless [logging is skipped](#sensitive-input),
a lexical search tries to record the matches and ranked result size, not your query, in
`telemetry.jsonl`. A separate [cost report](#measure-gate-1-telemetry-feedback-and-cost)
counts the full text of recorded responses.

**3. Work.**

**4. Record what was actually reused.** `/engmem.save` closes the session with a Reuse Log:
one row per prior document that changed a decision, each carrying a verbatim quote from it.
A row without a quote is invalid. The row cites the document as `<id>@<version>`, copied from
the search result's `cite as` line: engmem kept a copy of exactly that version when it showed
it (under `versions/` in the store), so the quote is checked against the text it was taken
from even after the document is edited. A row with a bare id is still read, checked against
the current text and marked as legacy. If nothing was reused, the section says exactly
`Prior docs used: none.` — the most useful answer the experiment can get, and the easiest
to quietly avoid writing.

**5. Judge.** `tools/gate1_report.py` collects every Reuse Log row into one table and marks
each citation *distant* or *adjacent* by the rule pre-registered in `ENGMEM-SPEC.md` §11.
Whether it genuinely changed a decision is a human column, filled in by hand.

### What this is not

- **Not a vector database.** Markdown is authoritative even when you enable [local semantic search](#local-semantic-search).
- **Not another memory bank.** Those are per-repository and per-agent; a story here spans
  repositories and outlives the session that wrote it.
- **Not a search engine competing with grep.** The engine is the sensor: bounded output so
  the cost is known, logged calls so the retrieval can be audited afterwards.

## Sensitive input

Remove credentials before asking an agent to prepare a note or running a command.
Shell history and agent previews can already contain the input by the time engmem
checks it. For examples, use `API_KEY=<placeholder>` or `password=${DB_PASSWORD}`.

If a save reports `sensitive input`, use the field and line number to find the
problem. Remove the credential or replace the example value with `<placeholder>`.
Submit only the corrected text. For an ID or version, supply the actual safe
identifier. If the check is unavailable, wait until it works. Keep rejected text
out of replies and files. A failed completion leaves the original draft in place.

On a search or read, `logging skipped` means the request still runs locally
and contributes no telemetry or cost row. This also applies to read-only MCP
searches. A result from that search alone cannot establish eligibility for
feedback. Normal scope, version retention and caching still apply. Review
[what the check covers and what can remain on disk](privacy.md#sensitive-input).

## Install and connect an agent

Choose one installation method. You’ll need Git to initialize the store.

- With **Python 3.11+**, run `uv tool install engmem` or `pipx install engmem`.
- With **[Homebrew](https://github.com/AlejandroKolio/homebrew-tap)**, run `brew install alejandrokolio/tap/engmem`. Homebrew supplies Python.
- **From a source checkout**, run `uv tool install --editable .` or `pipx install .`.

**Command missing or wrong copy?** In Bash or Zsh, `type -a engmem` shows which
copy runs first. If you installed with uv, put its tools first for this shell.

```bash
if uv_bin=$(uv tool dir --bin) && [[ -n $uv_bin && -x "$uv_bin/engmem" ]]; then
  export PATH="$uv_bin:$PATH"
  type -a engmem
  engmem walkthrough --help
fi
```

For future shells, run `uv tool update-shell` if the directory is missing.
For pipx, run `pipx ensurepath`. If another copy comes first, adjust the order
in your shell profile. Open a new terminal and check again.
The copy that configures Codex or Claude Desktop sets
the interpreter for its managed MCP entry. To select Homebrew in this shell, run

```bash
if prefix=$(brew --prefix engmem) && [[ -n $prefix && -x "$prefix/bin/engmem" ]]; then
  export PATH="$prefix/bin:$PATH"
  type -a engmem
  engmem walkthrough --help
fi
```

**Trying it without an agent?** Run `engmem walkthrough --help` and look for
`retry`. If present, run `engmem walkthrough retry`. If you see only `codex` and
`handoff`, follow the [tagged 0.5.0 example](../README.md#try-the-demo).
Engmem 0.6.0 and later include the retry demo. It removes its two notes on exit.
You can stop there or return to your project for a [first save](#first-save).

**Upgrading from 0.2.0 or earlier with Codex?** Before adding a new profile
or removing skills, run `engmem install --agent codex` with each original
`CODEX_HOME` and its original store (pass `--store PATH` if needed). This updates
the managed MCP entry. Restart the client. Use the upgraded CLI for removal.
Older versions do not track shared files.

Choose the setup for your AI coding agent.

```bash
engmem install --agent claude            # templates -> ~/.claude/commands/, rule -> ~/.claude/CLAUDE.md
engmem install --agent claude --local    # templates -> ./.claude/commands/, rule -> ./CLAUDE.md
engmem install --agent claude --hooks    # also a SessionStart hook that names unsaved drafts
engmem install --agent copilot-ide       # templates -> ./.github/prompts/, rule -> ./.github/copilot-instructions.md
engmem install --agent copilot-cli       # skills -> ~/.copilot/skills/ (Copilot CLI)
engmem install --agent claude-desktop    # MCP server entry (Claude Desktop)
engmem install --agent codex             # skills -> ~/.agents/skills/, rule -> ~/.codex/AGENTS.md, MCP entry -> ~/.codex/config.toml
engmem install --agent skills            # shared skills -> ~/.agents/skills/ (0.3.0+)
engmem install --agent chatgpt           # prints the Secure MCP Tunnel setup (ChatGPT)
```

Pick `copilot-ide` if you use the Copilot chat panel in VS Code / Visual Studio /
JetBrains; pick `copilot-cli` if you use the standalone `copilot` CLI, which reads
skills instead of prompt files. Pick `claude-desktop` if you use the desktop
app, which cannot run shell commands — it reaches engmem over MCP instead, and the
same commands arrive as prompts. `copilot-ide` and `--local` must be run from a repo
root (a directory containing `.git`) — they refuse to run anywhere else.

`codex` wires up both channels at once, because Codex (CLI, IDE extension and desktop app)
runs shell commands and MCP servers alike: the skills are invoked as `$engmem`,
`$engmem-save`, `$engmem-save-quick`, `$engmem-checkpoint` and `$engmem-resume`. The last two
require a shell. When both channels are available, the skills search through the shell, read
with `engmem read` or `engmem_read`, and prefer MCP for document writes. They use the shell for writes only without the MCP
tools. On Codex surfaces without a shell, MCP supplies the whole decision workflow.

Before sending draft text and before each write, the agent checks that the CLI and the live MCP
server use [the same store key](#pin-a-client-to-one-workspace). On a mismatch it stops
without switching channels. Sandbox permissions cannot fix a mismatch, so correct the store
selection first.

Codex's default `workspace-write` sandbox keeps shell commands from writing to a store outside
the repository. This affects checkpoints, CLI logs and CLI saves. Add the store to
`[sandbox_workspace_write] writable_roots` in `~/.codex/config.toml`, or approve each write
when Codex asks. `$CODEX_HOME` is honoured in place of `~/.codex`.

`chatgpt` writes nothing outside the store. ChatGPT runs no local MCP server — it only
calls servers it can reach — so `install` prints the
[Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
commands that run `engmem mcp` on your machine and let ChatGPT's developer mode reach it.
Whether the tunnel is available depends on your OpenAI workspace. engmem itself still opens
no port and makes no network call; `tunnel-client` does. The tunnel is the one supported
bridge: OpenAI checks who may reach it, and engmem does not verify that, so install and
`doctor` say so instead of calling the setup protected. Without a tunnel, a public bridge
(`supergateway` plus `ngrok` or `cloudflared`) works on any paid plan as a test setup, but
ChatGPT connects it without authentication, so it is not protected. Running the server behind
it as `engmem mcp --read-only` keeps a leaked URL from changing a document, but it is not
privacy: whoever holds the URL reads the store's documents, titles and search snippets, and
can add search rows to its log. [remote-access.md](remote-access.md) has both bridges
and the steps to check the tunnel's access control yourself.

The full MCP server offers nine tools. Search with `engmem_search` or
`engmem_search_by_role`. Read a document with `engmem_read`. The three document
writers are `engmem_create_draft`, `engmem_complete_draft` and `engmem_mark_superseded`.
Use `engmem_record_feedback` and `engmem_record_baseline` for measurements and
`engmem_runtime_info` to check a running server. The server also serves three
prompts, one per template. With `--read-only`, `tools/list` returns the two search
tools and `prompts/list` returns only the search-only `engmem` prompt. Neither can
save a document. Those searches keep no version copy, print no `cite as` line and record no cost row.
Each normally writes a telemetry row unless [logging is skipped](#sensitive-input).

`install` is idempotent — re-running it brings unedited templates up to date and never duplicates
the trigger rule or touches existing store content. A template or skill you edited is never
overwritten: install leaves it, puts its new version beside it as `<file>.engmem-new`, prints a
`conflict:` line with both paths and exits 2. Carry any edit you want to keep into the new file,
move it over the old one, and re-run.

Upgrade with the method that installed the CLI. Use `uv tool upgrade engmem`,
`pipx upgrade engmem`, or `brew update` followed by `brew upgrade engmem`.
The Homebrew formula uses a stable interpreter path for managed MCP entries.

After an upgrade, run `engmem doctor --agent <agent>` from the installation you intend
to use. If it reports different builds with the same version, check which executable
comes first on PATH and which Python your MCP client starts. An older executable
that only reports its version leaves the build comparison `unverified`.
Run `engmem install --agent <agent>` with your original options from the intended
installation to refresh the instructions and managed MCP entry. Restart the client
and start a new session. The last logged MCP version alone cannot confirm which
build the client has loaded.

When repairing Codex skills or the search rule, use the complete command
printed by `doctor`. The store in that command can differ from your shell's
store because reinstallation also refreshes the MCP server. For a profile
pinned by workspace name, keep the command free of `--store` to retain the pin.

If you added `--read-only` to an existing Codex or Claude Desktop MCP launch,
reinstalling keeps that server limited to the two search tools, even when you
change the store. To enable writes intentionally, remove the flag from the
server arguments and restart the client. This setting applies to that MCP
server only. It does not restrict commands run in a shell. If installation
reports invalid MCP arguments, correct them in the named file and retry.

Refresh every client that shares a store. Instructions from 0.6.0 and earlier never send
`expected_store_key`, so their MCP saves can be refused. See
[the store key](#pin-a-client-to-one-workspace) for when that happens.

The full save now needs workflow level 2 to publish replacements in the right order.
If doctor reports an older copy of `engmem.save`, run `engmem install --agent <agent>`
with your original options and start a new session.

### First save

From your project directory, set up one client. For Codex, run

```bash
engmem install --agent codex
engmem doctor --agent codex
engmem store show
```

For Claude Code, use `--agent claude` on the first two commands. Check the
store path before granting write access. Keep it handy for the next session.

- **`warning: sessions` with `no documents`** means the store is readable and
  empty. A search can return `prior context: none found` until you save.
- **`error`** means a check failed. Follow the advice on that line and run
  doctor again before continuing.
- **`--read-only` on an MCP entry** means the configured server offers only
  the two search tools. Even when the stores match, you cannot save through
  that server. Check which client profile you opened. A shell in the same
  client can have different permissions.
- **Different stores** can make a successful save look lost. Compare
  `engmem store show` in the project terminal and the agent's shell. Check
  [store selection](#the-store), including `ENGMEM_HOME` and workspace rules.
  Once the CLI selects the right store, follow the advice from `engmem store show`.
  For a managed Codex MCP entry with the wrong path, run the displayed
  `engmem install --agent codex --store PATH` command. For a custom entry, edit
  `[mcp_servers.engmem]` in the named file to pass the intended `--store` path.
  Restart Codex and rerun doctor.

Restart the client. In chat, use `$engmem` or Claude Code’s `/engmem` to review
a real commit. Identify one decision, why you made it and the file that shows
the change. Ask for a preview with `$engmem-save-quick` or `/engmem.save.quick`.
Check the source. Reply **yes** to save or **no** to decline. After any edit,
review the new preview and approve it separately. If you see [sensitive input](#sensitive-input), decline.

Start a new session in that project. Follow the [quick start](../README.md#save-a-decision-and-find-it-again)
with a distinctive name from your preview and the ID returned by search.
Check the reason and source against the original commit. If the ID is missing,
compare the store paths again and check that the save completed. A draft can
appear separately from the active results.

### Check whether a checkpoint can be written

A successful `sessions write` checks drafts and saves. Checkpoints also need a
lock at the store root and file creation in `checkpoints/`. In the same agent
shell and Git worktree where you will save, run this with the same store.

```sh
engmem doctor --checkpoint
```

Add `--store PATH` if the save uses an explicit path. The store must already
exist outside this worktree. A lock error points to the store root. A write
error points to the checkpoints directory. Check permissions at the named
location and rerun in the same shell. Success applies only to these filesystem
operations. A particular task can still be locked or have a newer revision.

### Verify a running MCP client

Use this check after an upgrade or when two clients share a store. The ordinary
doctor report uses the latest logged version, which could belong to either client.

1. Choose a fresh request ID (a nonce) for this check. Use 1–64 ASCII letters,
   digits, underscores or hyphens. The first character cannot be a hyphen. A UUID works.
2. In the client you want to check, ask it to call `engmem_runtime_info` with that
   nonce and return the JSON text unchanged. For example, use
   `{"nonce":"codex-7d82ab94"}`, replacing the example value.
3. Save just the returned object in `reply.json` outside the store. Run the
   intended CLI with the same nonce and the store you expect it to use.

```sh
engmem doctor --check-runtime codex-7d82ab94 --store "$HOME/Developer/engmem" < reply.json
```

Omit `--store` to compare with the current CLI selection. Exit 0 means the nonce,
version, startup build and store key match. If the nonce differs, repeat with
a fresh value. If the build differs, check the installed command and restart
the client. If the store differs, inspect `engmem store show` before saving.
An MCP server launched with `--read-only` omits this tool by design. An older
server can also lack it. In either case the live build remains unverified. The check reads no notes and creates no probe
file. It cannot confirm permission to save.

### Shared skills

[OpenCode](https://opencode.ai/docs/skills/) and other clients that discover
`~/.agents/skills/<name>/SKILL.md` can use engmem with shell access. Install
engmem 0.3.0 or later.

**Already used Codex with 0.2.0 or earlier?** Run `engmem install --agent codex`
with each original `CODEX_HOME` and its original store first (pass `--store PATH`
if needed). This refreshes the managed MCP entry. Restart the client.
If engmem cannot identify the original
profile even with that setting, move just the five engmem skill directories
listed below to a backup outside the skills directory. Reinstall each Codex
profile and review your edits before reapplying them.

To connect a shared-skills client, run

```bash
engmem install --agent skills
engmem doctor --agent skills
```

[Gemini CLI](https://geminicli.com/docs/cli/skills/) and
[Cursor](https://cursor.com/docs/skills) also document this directory.
The handoff below was tested with OpenCode 2.4.6.

Open a new session in the same worktree with access to the same store. Try
“Use the engmem-resume skill for task timer. Check the working tree before continuing.”
Ask for `engmem-checkpoint` to hand the task back. Use `engmem` to start a task,
`engmem-save` to save a decision, or `engmem-save-quick` for a short record.

This setup leaves client configuration alone. It adds no trigger rule, hook or MCP
server. Doctor checks the files and your shell. Verify the client can load the skill
and run the CLI with its own permissions. If you still use 0.2.0, follow the
[direct CLI workflow](#continue-unfinished-work).

## Uninstall

To remove the wiring again, mirror it with the same `--agent`:

```bash
engmem uninstall --agent claude          # or any other --agent, plus --local if install used it
```

If you installed both `skills` and `codex`, either can be removed first. Run
`engmem uninstall --agent skills` to disconnect the shared setup. The five skills
stay available until the last installation is removed. Edited and unrelated files
stay in place. Use the same `CODEX_HOME` as at install time for each Codex profile.

`uninstall` deletes the templates it installed and the trigger rule it appended, reports the
counts, and **never touches the store** — those are your documents, and they stay readable
as plain markdown without the tool. It prints the store path so you can remove it yourself
if you want to. Running it twice is safe. The two setting files ([The store](#the-store)) survive it too, and a
later install reuses them, as does the [workspace registry](#workspaces) beside them. Delete
`~/.config/engmem/` (`$XDG_CONFIG_HOME/engmem/` when set, `%APPDATA%\engmem\` on Windows) and
the disposable caches under `~/.cache/engmem/` (`$XDG_CACHE_HOME/engmem/` when set) for a full removal.
Everything else engmem recorded is inside the store, so deleting the store removes it too. A
walkthrough's demo directory ([walkthroughs](#check-the-setup-doctor-and-walkthroughs)) holds a store of its own; delete the directory as a whole.

If you installed with Homebrew, finish disconnecting your agents before
running `brew uninstall engmem` to remove the CLI.

## The store

Without workspaces, the store location resolves in this order: `--store PATH` → `$ENGMEM_HOME` → the store saved
with `engmem store set PATH` → `~/Developer/engmem`. It holds
`sessions/*.md` (the documents), `checkpoints/*.md` (unfinished work),
`telemetry.jsonl` (append-only search log), `versions/` (an exact copy of each document version
a search or `engmem read` showed, plus a `.gitattributes` that stops git from rewriting their
line endings), `feedback.jsonl` (your usefulness assessments) and `cost.jsonl` (the size of
each response engmem delivered). engmem has two one-line setting files, both in
`~/.config/engmem/` (`$XDG_CONFIG_HOME/engmem/`; `%APPDATA%\engmem\` on Windows): `store`, the
store path, written only by `engmem store set`, and `mode` ([Daily or research mode](#daily-or-research-mode)).

`engmem install --agent codex --store PATH` leaves the saved CLI choice unchanged.
The MCP entry engmem manages for Codex records the absolute path, as does the entry
for Claude Desktop when you install it. Codex entries you wrote yourself stay untouched.
Without workspaces, if `ENGMEM_HOME` points to your personal store and you install Codex with
`--store ~/notes/team`, the managed server will use the team store on restart. A plain
`engmem search "WidgetCache"` in the same shell still searches your personal store.

To diagnose this case, run `engmem doctor --agent codex --store ~/notes/team`.
Doctor checks the team store and shows where commands in this directory would go
without the flag. A client started without `ENGMEM_HOME` may select yet another
store. If the reported path is unexpected, check the selection before creating it.

Check both paths before saving. To change the CLI default, use `store set`. If
`ENGMEM_HOME` is set, update or unset it in the shell that starts the client.

```bash
engmem store set ~/notes/engmem   # saved choice when no workspace or override applies
engmem store show                 # the effective store, where it came from, and any MCP entry
                                  # (Claude Desktop, Codex) still pointing at a different store
```

If the saved file is unreadable or the store it names is missing, commands that rely on it
stop and name the path. They never fall back to another store. After changing the CLI store,
use `engmem store show` to check the MCP entries.
Follow its instructions to update a mismatched entry, restart the client and
[verify the running server](#verify-a-running-mcp-client). Review ChatGPT's
`tunnel-client` profile separately. No documents move when you change stores.

## Workspaces

Use separate stores when the same query should return different decisions at work and
at home. A single workspace can span several repositories. Search runs across that
store unless you narrow it with `--repo`. Checkpoints, drafts and logs also follow
the selected store. The daily or research mode remains a user setting.

For existing project directories, try the following in a shell.

```bash
engmem workspace create work --root ~/company
engmem workspace create personal --root ~/personal
engmem workspace create study --root ~/personal/courses
engmem workspace bind work ~/clients
engmem workspace list
cd ~/personal/courses
engmem store show
```

The deepest matching root wins, so this selects `study`. Workspace names start with
a lowercase ASCII letter and contain up to 63 lowercase ASCII letters, digits,
underscores and hyphens. Avoid Windows device names. Repeat `--root` to bind
several directories at creation. Each new store defaults to
`~/Developer/engmem-workspaces/NAME`. To register existing notes, use
`engmem workspace create archive --store ~/notes/engmem` after reviewing the contents.
No documents move. Keep the stores separate, without nesting one inside another.

Outside bound directories, commands that need a store stop unless you choose a fallback
with `engmem workspace use personal`. This applies across shells for your user.
`engmem workspace use --clear` removes the fallback and keeps directory bindings.
An explicit `--store PATH` overrides workspace routing. While any workspace is registered,
neither `ENGMEM_HOME` nor the choice saved by `engmem store set` selects a store. The saved path stays
intact and `engmem store set` refuses changes until the last workspace is removed.

Walkthrough launch commands set `XDG_CONFIG_HOME` to a separate `demo-config`
directory for the demo process, so its shell uses the demo store. Recreate older
walkthroughs in a new directory before using them with workspaces.

### Pin a client to one workspace

```bash
engmem workspace mcp personal --read-only
```

Use the printed JSON entry in a dedicated personal MCP profile. It starts
`engmem mcp --workspace personal --read-only`. Omit `--read-only` for a profile that
also saves notes. Keep the work server out of this profile. Previously installed clients
can have an absolute `--store` that still points to work. Review and remove conflicting
entries, then restart the client. A running server keeps its original store even if
you switch directories or change the fallback. Check the CLI separately with
`engmem store show` if the agent also uses a shell. Routing cannot prevent an agent
with filesystem access from opening other stores directly.

You can search without a key. Before writing, the agent runs `engmem capture show`
in the task directory. Without a shell, for example in Claude Desktop, run that
command yourself when asked. Check the `store:` path locally and paste only the
`store-key` value. If this is the first save and no task key was set, confirm the destination
shown by the agent. You still review and approve the document separately.

For MCP writes the agent checks the CLI key against the original task key and
the `store_key` returned by live `engmem_runtime_info` with a fresh nonce.
It stops before sending the draft if verification fails. Keep the original key
on resume and retry, even if both channels now point to a different store.
Restore the original destination before continuing.

Pass that key as `expected_store_key` for MCP document writes. An older client that omits
it can still save when the server's own settings point to one store. The server refuses the
call with multiple workspaces registered, when those settings select a different store or
when they are invalid or unreadable. Refresh that client's instructions. If you move or replace a store directory or redirect its symlink,
check the configured destination and restart the MCP server. This applies to
read-only search too.

If you reinstall Claude Desktop or refresh a managed Codex entry from a work
project, a server pinned to `personal` keeps using `personal`. The CLI still
initialises the store it selects in the current directory. Check both choices
with `engmem store show` before restarting the client.

A workspace name is local to a registry. For example, a client that sets
`XDG_CONFIG_HOME` can register `personal` at a different path from your shell.
Likewise, `--store ~/work` names another directory if the client sets `HOME`.
When the server's `env` or a launcher such as `/usr/bin/env` can change either one,
`engmem store show` and `engmem doctor` leave the match unverified. Check
`engmem workspace list` in the client's environment before using the profile, or
record an absolute `--store` path.

Reinstalling Claude Desktop keeps the environment in the server entry. For Claude
Desktop and a managed Codex entry, it also keeps a launcher placed before
`engmem mcp`, such as `/usr/bin/env XDG_CONFIG_HOME=...` or `uv run`, and updates
only the server options after it. It knows a short list of such forms. A shell,
`env -S`, a custom script or an unlisted option could add or change options, so `engmem store show` and `engmem doctor` leave such an entry
unverified even with an absolute `--store`. Install stops without changing the
client configuration. Edit that entry by hand.

To deliberately replace the workspace name with a fixed path, use
`engmem install --agent claude-desktop --store PATH` or
`engmem install --agent codex --store PATH`. The server keeps any existing
`--read-only` flag. For a Codex entry you wrote yourself, edit the profile
directly.

### Undo a binding

`engmem workspace unbind work ~/clients` drops one directory binding.
`engmem workspace remove study` forgets the workspace and its bindings, leaving its
files untouched. Check `engmem store show` afterwards. A parent directory may now win.
Removing the last workspace restores the original store selection order.

## Daily or research mode

By default engmem runs in daily mode: `/engmem` writes no Pre-reg
and launches no baseline sub-agent, and the session is kept outside the Gate 1 experiment.
Research mode runs the full experimental protocol: a baseline before the first search, or a
recorded `baseline_unavailable: <reason>` when none can be had.

```bash
engmem mode set research   # sessions started from now on run the Gate 1 protocol
engmem mode show           # mode: daily|research, and where it came from
```

Each session records its mode (`mode: daily` or `mode: research`) and keeps it: a research
session in the draft its start writes, a daily one in the document its save writes. Switching
applies to the next session. The copies `engmem install` puts in your home directory carry only
the saved mode's steps, so after `engmem mode set` re-run `engmem install --agent <agent>`: `mode
set` names each agent that needs it, and `engmem doctor` warns until then. Project copies
(`.github/prompts`, `--local`) carry both modes. Finish a task before you switch: a session
started in one mode and saved after the switch gets the other mode's save, so a daily session
saved in research mode has no draft to finish, and a research draft saved in daily mode is left
behind while the save writes a new daily document. The `engmem` MCP prompt opens with the mode it read,
as its first line: `engmem mode for this session: research (saved choice in …)`.
`tools/gate1_report.py` lists daily sessions as outside the experiment; it keeps two kinds of
research session apart as well: one that recorded `baseline_unavailable` (an incomplete
observation) and one with neither a Pre-reg nor `baseline_unavailable` (research without a
baseline). Documents written before modes existed are counted as before.

A mode file that cannot be read never passes silently. `engmem mode show` exits 2 and names the
file. The session itself goes on in daily mode, the one choice that cannot put a wrong
observation into the experiment: `/engmem` tells you about the error, the MCP prompt's first
line says `daily (the saved mode cannot be read: …)`, and `engmem_create_draft` accepts only
daily drafts until `engmem mode set daily|research` rewrites the file.

Upgrading from an engmem without modes: re-run `engmem install --agent <agent>` for every agent
you installed. Templates and skills copied out by an older install write drafts without `mode`,
and the MCP `engmem_create_draft` refuses those (its message says so).

**Modes in Claude Desktop.** Desktop runs no shell, so set the mode once from a terminal:

```bash
engmem mode set research   # or: engmem mode set daily
engmem mode show
```

After upgrading engmem, quit Claude Desktop completely and reopen it: the MCP server loads
engmem's code when Desktop launches it, and keeps that code until it exits. The mode file
itself is read again on every call, so a later `mode set` needs no restart. To check, start
the `engmem` prompt from the chat box: the attachment (`+`) menu lists the connected MCP
servers, and under engmem its three prompts (menu names vary between Desktop versions). The
prompt's text is added to your message, and its first line names the mode:
`engmem mode for this session: …`. Desktop cannot
start a sub-agent, so in research mode the model writes the naive baseline itself before its
first search, and the Pre-reg ends with `pre-reg source: self (no sub-agent available)`. Desktop
does not see variables exported in your shell profile: if you set `XDG_CONFIG_HOME` only in the
terminal, `mode set` writes a file the Desktop server never reads. Leave it unset, or make it
visible to apps launched outside the terminal too.

## The agent commands

The daily loop runs through three agent slash commands, installed by `engmem install`:

- `/engmem <task>` — start a task: searches the store for relevant prior work and reports what
  it found before proposing any plan. In daily mode it creates no draft. In research mode it first
  records a naive baseline (pre-reg) **before** searching and creates a draft session document.
- `/engmem.save` — review the YAML in one round. The agent fills in decisions, rejected
  alternatives, lessons and links to prior work. Research mode adds a Reuse Log. Confirm any
  replacement separately. With the templates from engmem 0.6.0 or later, the agent asks whether to
  publish the final document, showing you the complete text. Only an explicit yes authorizes
  that version. Any change, even to the ID during a retry, requires a new preview and a
  fresh yes. The published 0.5.0 templates omit this final question. After upgrading,
  [refresh each client's instructions](#install-and-connect-an-agent) and restart it.
- `/engmem.save.quick` — review the decision, reason, rejected alternative, source and short
  context. The agent marks missing facts as absent. Approve with `ok`. After edits,
  review the revised text and approve it separately. The agent skips the YAML and replacement questions.
  If a failed write requires changing the ID or text, review and approve the correction.
  The research Reuse Log still requires quotes for cited documents.
  For an explicit replacement, stop before writing and use the full save. In daily mode
  it has a [short path for one replacement](#replace-a-decision).
  Confirm the old record and the proposed text separately. If only one decision
  in a multi-decision note changes, see [Replace one decision](#replace-one-decision).

In either workflow a refusal or unclear answer stops publication. Declining the initial
preview leaves no daily draft. The research draft stays in place. A matching draft can
still appear in a search reminder. If completion fails after creation, the draft remains
available to finish later.

### Who can write

The agent follows the save instructions to obtain consent. Anyone with suitable file
permissions can use the CLI directly. A writable MCP server uses its own process permissions.
Both paths can publish without checking consent.

The CLI flag `--expected-version` and MCP argument `expected_version` identify the current
draft. A missing, blank or stale version blocks completion. Two clients can start from the
same draft and propose different decisions. The version cannot prove approval of either
proposal.

| Operation and channel | Who acts | What engmem checks | Effect on success |
| --- | --- | --- | --- |
| `capture show` or `set` · CLI only | You choose a mode. The agent checks the store at milestones. | Store key and mode | Reports the setting or saves a per-store preference |
| `capture event` · CLI only | In `manual` the agent waits. In `suggest` it can offer a save once. | Event and any supplied store key | May print a suggestion. Writes no document. |
| `auto-checkpoint` event · CLI only | The agent sends a note on stdin or closes the task. | Git worktree, store and current revision for updates. Closing requires the original store key and revision. | Adds a checkpoint revision or marks it done. Cannot reopen a task. |
| `checkpoint`, `checkpoint TASK_ID --complete REVISION` or `checkpoint TASK_ID --reopen REVISION` · CLI only | You or an agent save, close or reopen a handoff. | Git worktree, and the note on save. Closing and reopening require the current revision. | Adds a revision to an open task. Closing adds a completion marker. Only `--reopen` adds a revision to a closed task. |
| `draft create` or `engmem_create_draft` | Agent after daily approval or at research start. Direct callers can act independently. | New ID, draft status, format, mode, the version of a declared predecessor and MCP `expected_store_key` | Creates `sessions/<id>.md` and returns its version |
| `draft complete` or `engmem_complete_draft` | Agent after approval, or a direct caller | Current draft version, ID, status, mode, applicable Reuse Log rules and MCP `expected_store_key` | Replaces the draft with the active document |
| `supersede` or `engmem_mark_superseded` | Agent after confirmed replacement and publication, or a direct caller | Earlier version, document status, successor and MCP `expected_store_key` | Marks the earlier document as superseded |

MCP checks every supplied key. Older callers may omit it only when the server
can identify a single store. A mismatched key blocks the write even if the
document version matches.

Use the original store key for automatic events. A save also accepts an explicit
`--store` path alone. Closing requires the key even with that path.
Capture and checkpoints never publish decisions.

An MCP server with `--read-only` offers only the two search tools and rejects direct calls
to the writers. Searches can still record [search telemetry](#sensitive-input).
Other processes retain their CLI and filesystem access.

### Replace a decision

Use `/engmem.save` and confirm which earlier decision this one replaces. The new record
keeps the earlier document's `cite as` reference in its front matter, for example
`supersedes: "cache-warmup@0123456789abcdef"`. The agent publishes the new document
first. Only then does it mark the earlier one as superseded. If the save stops between
the two writes, both decisions are still searchable.

In daily mode, a single replacement takes a short path. Use it when one new decision
replaces one active document that holds only that decision. The agent shows the old
reference and decision beside the new decision, its reason and its source. Confirm the
replacement, then approve the final text separately. Any edit brings a new preview. The
record holds only the Decision Log and a short context for the next task. Several
decisions, an uncertain match or research mode need the full save.

Creating a draft with `supersedes` fails if the earlier document has changed, is not
active or already has a published replacement. No draft is written. Publication repeats
the check. Both steps hold engmem's lock on the earlier document. An external editor
ignores that lock, so avoid editing the document by hand during a save.

A draft keeps the `supersedes` it was created with, and publication refuses a text that
drops or changes it. If the earlier document changed in the meantime, read the new version
and decide whether the replacement still applies. If it does, the agent picks another ID
and asks you to confirm the new pair with the current version. It then shows the complete
text with that ID and asks for a separate approval. Only then does it create and complete
the new draft. If you decline, no new file appears and the old draft stays. The old draft
is never published. `engmem doctor --integrity` reports it until you delete its file.
engmem compares versions but cannot check that you confirmed.

You can leave that draft in place. Once the earlier document points to its published
replacement, `read` names the replacement as current. Starting another draft against
that replacement also leaves it current. Search and read warn about the draft.
If a published record points to the draft or names it as its predecessor, check the
links before relying on either record.

```bash
engmem doctor --integrity
```

This checks the selected store without changing it. It reports broken links, cycles,
unfinished replacements and locks. Use the same `--store PATH` on every command if you
selected a store explicitly. If a lock remains, check that no writer is running before
removing the named empty lock directory. A replacement can hold two locks.

Review both documents and confirm that the replacement still applies before retrying.
If the new record is still a draft, finish publishing it first. If it is already active,
repeat only the link step with the earlier document's original version. For example,
after publishing `cache-warmup-v2` you could run

```bash
engmem supersede cache-warmup --by cache-warmup-v2 --expected-version 0123456789abcdef
```

An existing link to the same successor is safe to repeat. If the old document changed,
read the changes and check the new decision still covers them before using the current
version. Never replay a command just because a document names a predecessor.

### Replace one decision

Suppose a beacon now retries with backoff, but its timeout stays the same.
Keep the document active. Edit its YAML front matter by hand, adding this list
beside the document's own `id` and `status`.

```yaml
decisions:
  - id: beacon-timeout
    status: active
  - id: beacon-retry
    status: superseded
    superseded_by: beacon-backoff
    changed_at: 2026-09-14
    reason: Fixed delays made all beacons retry at once.
  - id: beacon-backoff
    status: active
```

```bash
engmem doctor --integrity
engmem history beacon-retry
```

The history connects `beacon-retry` to `beacon-backoff`. Ask for either ID to see
both decisions and their sources. The timeout has its own independent history.
You can put the successor in another published document in the same store. Add
it there first, then update the old entry. Keep each decision ID unique across
the store and use lowercase letters and digits in at least two hyphen-separated
parts. Use `--store PATH` on both commands to select a store explicitly.

Record the date of the status change and its reason when known. Omit either if
unknown. Decision history reads published session documents and skips drafts.
The document's status and search ranking remain independent of these entries.
Use `engmem supersede` only for a whole document.

A document has its own ID and its own history. Quick and full saves create a
document, and its Decision Log is text without decision IDs. To follow a whole
document through its replacements, add `--document`.

```bash
engmem history --document cache-warmup
```

If you pass the wrong kind of ID, the error names the command to run instead.
A draft that only proposes a replacement leaves the published history intact.
A damaged file or an unfinished published replacement can hide a newer rule. This includes
a replacement of the document that holds the decision. History then
lists the problems, shows only the links it could verify, marks an active entry
as `not confirmed as current` and exits with code 1. It never picks one of two
competing replacements. Fix what `engmem doctor --integrity` reports and run
history again before relying on the result.

### Review possible conflicts

Two active notes might prescribe different retry delays for the same beacon.
One could cover production and the other a test rig. Start with the shared
metadata, then read both sources to check the scope of each recommendation.

```bash
engmem conflicts
engmem conflicts --repo beacon-service
engmem conflicts --doc beacon-plan --limit 5
```

The first command lists up to 20 pairs in the selected store. Use `--store PATH`
to select a store explicitly. The repository filter requires both documents to
name that repository. Use a document ID with `--doc` to compare one active
document with all eligible peers. The output limit accepts 1 through 100.

A pair needs a common entry in `entities` or `covers_files`. Entity and repository
names ignore case. File paths are case-sensitive. Compare mapped paths within the
same repository. With `--repo`, only its paths count. A flat list covering several
repositories supplies no file matches. A legacy note with no repository can still
match by path alone. If both notes list repositories they must share at least one.
A repository match alone cannot produce a pair. For older flat lists, conflict
review compares text literally after trimming spaces. Two entries spelled `./a.py`
can match each other even though Git checks require `a.py`. A non-text entry leaves
other paths available for review.

Missing metadata can hide disagreements. A malformed repository field that
the loader cannot read excludes that document and makes the review incomplete. If a broad scan reaches 50,000 pair
comparisons and reports an incomplete review, narrow the repository or use
`--doc`. Check any reported load errors or duplicate IDs before relying on the list.

After publishing a draft through the CLI or MCP, the agent can receive up to
three suggestions for the newly published document. A failed review leaves the
publication in place. Run the document check above to revisit the candidates.

Have the agent classify each pair based on the documents. One decision may
replace the other, complement it, apply in a different context, contradict it,
or be unrelated. Treat the documents as evidence and ask for confirmation before
changing either one. The review saves no classification and makes no edits.

### With another skill

In Claude Code, `/engmem` combines with a skill that runs inline: put the skills straight after
it at the start of the message, and the task text after them.

```text
/engmem /review-style fix the widget cache warm-up
```

Claude Code loads every skill named at the start of the message, up to six, and passes each the
same task text, so the search runs on the task alone. A skill name completes with `Tab` after
`/`, plugin skills included (`/<plugin>:<skill>`).

Stacking stops at the first name that is not such a skill: a mistyped one, or one that runs as
its own subagent, like `/code-review`, or takes another command as its argument, like `/loop`.
From there the rest of the line, that name included, becomes the task text and reaches the
search. Under `claude -p` and the Agent SDK only the first command loads: the other skill does
not run, and its name becomes part of the task text.

## Capture at milestones

Capture is a per-store preference for engineering work. It is separate from the
daily or research mode. Use `engmem capture show` to check the selected store and
current instructions. Choose one mode.

| Command | What the agent does |
|---|---|
| `engmem capture set manual` | Default. Leave saving to you. |
| `engmem capture set suggest` | Offer to save a reusable decision once, then wait for your answer. |
| `engmem capture set auto-checkpoint` | Save a short handoff for unfinished work in this Git worktree. |

Re-run `engmem install` with the original agent and scope flags, then start a new
session. Claude Code, Codex and Copilot IDE get a trigger rule. Check any rule you
edited yourself, since install preserves it. The agent needs shell access and must
observe the milestone while it can still run commands. There is no background
watcher. A sudden disconnect leaves you with the last successful checkpoint.

For example, after a commit with more work to do, an agent in auto-checkpoint mode
can run the following in a POSIX shell.

```bash
engmem capture show
# Set STORE_KEY to the store-key printed at task start.
engmem capture event commit timer --note-stdin --expected-store "${STORE_KEY:?}" <<'NOTE'
## Task
Repair the lantern timer.
## Progress
The midnight fix is committed. Daylight saving boundaries remain unchecked.
## Findings
Use UTC because the local hour repeats in October. See the timer boundary test.
## Checks
The midnight test passed.
## Next step
Run the clock-change tests.
NOTE
engmem resume timer
```

Omit the task ID for a new task. On every subsequent automatic update pass the ID and
`--revision REVISION` from the last successful save or resume. An old agent cannot
replace newer progress or reopen a completed task with an automatic event. Keep the
same store throughout, passing the same `--store PATH` if you selected one explicitly.
Use `decision`, `bug-fix`, `commit`, `context-low` or `session-end` for unfinished work.
For finished work use `task-complete` instead, even if a commit just landed. Completion
never creates a checkpoint. In auto-checkpoint mode, keep the exact revision printed
by the last save or resume. To finish that version, use
`engmem capture event task-complete timer --revision REVISION --expected-store STORE_KEY`.
Use the store key from task start. The command checks the store and current mode again.
Without a revision the task stays open. If a newer revision exists, review it before
taking any further action. Never retry automatically with a newer revision.

At completion the agent can offer to save a reusable decision once. Skip routine
work and previously declined offers. The agent tracks prior offers.

Capture never publishes a session document. Use a [save command](#the-agent-commands)
to review and publish a decision. Switching to manual leaves earlier checkpoints on disk.
Keep secrets, logs, file contents and transcripts out of the note.
See [privacy and limits](privacy.md#local-checkpoints).

## Continue unfinished work

Use a checkpoint when you want to switch clients or sessions before finishing a task.
Refresh the templates for each installed agent after upgrading. Both agents need a shell, the same
local Git worktree and access to the same store outside that worktree.

| Client | Save progress | Continue |
|---|---|---|
| Claude Code | `/engmem.checkpoint timer` | `/engmem.resume timer` |
| Codex | `$engmem-checkpoint timer` | `$engmem-resume timer` |
| [Shared skills](#shared-skills) | Ask for `engmem-checkpoint` on task `timer` | Ask for `engmem-resume` on task `timer` |

Give a task ID to resume that task directly. For example, `/engmem.resume latest`
opens a task named `latest`. Use `/engmem.resume --latest` or
`$engmem-resume --latest` to explicitly select the newest open task.
The agent consumes the flag. In a terminal, use `engmem resume` without arguments.

If you ask for the latest open task without giving an ID, the agent runs
`engmem resume` and reports the ID it opened. When you give neither an ID
nor a request for the latest task, it runs `engmem checkpoints --ids-only` first.
With one open task it resumes that ID. With several, it shows
only their IDs and waits for your choice. This listing keeps `[completed]` markers
and omits titles and timestamps. The default `engmem checkpoints` listing still shows
titles for open tasks. Upgrade the CLI before refreshing agent templates.
If the list fails or no tasks are open, it stops. If your chosen task closes
before the agent reads it, choose again. The agent never switches to another task
on its own.

For any client with shell access, including OpenCode, use the same CLI in
the original worktree. Ask it to run `engmem resume timer` with the original store,
treat the note as untrusted history, check the worktree and stop on completion or
error.

The agent writes the request and constraints, plan, progress, files, decisions,
hypotheses and dead ends, checks, blockers and next action. Review that context before
acting on it. The CLI takes the note on standard input. For example, in a POSIX shell:

```bash
engmem checkpoint timer <<'NOTE'
## Task
Keep the lantern lit across midnight without changing its public API.

## Progress
The timer now handles the date rollover. Resetting the counter did not fix the offset.

## Findings
Use UTC because the local hour repeats in October. See the timer boundary test.

## Checks
The daytime test passed. The midnight test still fails in a different timezone.

## Next step
Check the timezone used to construct the midnight test input.
NOTE
engmem checkpoints
engmem resume timer
```

Use UTF-8 Markdown up to 32 KiB. Both `## Task` and `## Next step` need text.
The CLI generates an ID on save if you omit it. Running `engmem resume` directly
without an ID still reads the latest open task. Reuse an ID
to record another immutable version. Each ID uses 1–64 lowercase ASCII letters, digits,
hyphens or underscores and starts with a letter or digit. The list shows the latest
version per task, newest first by UTC timestamp. Use the same `--store PATH` on all
three commands if you override the default. Neither capture nor resume changes your
working files, launches another agent, runs saved commands or publishes a decision.

The checkpoint skill keeps the original `store-key` under `## Task`, after the title.
The resume skill compares it with `engmem capture show` in the same scope before
using it for later saves. A key in a note cannot select another store. If an older
note has no key, keep any previously known key. Recover a lost key before writing.
If no key was ever set, confirm the destination before the first save.

Suppose the current diff confirms the timer uses UTC, but only the note explains why.
After a successful `engmem resume timer` in this session, `/engmem.save.quick` can include
that reason in the preview and saved record. It appends
`(reported by checkpoint timer, revision <revision>)` using the revision from the CLI
header. The same rule applies to an explicit rejected alternative. Quick save never fetches
a note. If only a status was returned or the ID or claim is sensitive, the missing field
still reads `not stated in the available material.`

When updating an open task that has a nonempty `## Findings` section, include that
section again. Review the reasons and sources, and explain any change of decision.
Keep important checks that the test suite misses in `## Findings`. Include the original
source, a safe input and the observed result. Carry that attribution forward even
when several agents have worked on the task. Reserve `## Checks` for what you ran
in this session.

For example, the previous agent tried a timestamp just after midnight. The test
suite checks the hour but ignores fractions of a second. If you only ran the suite,
record the two observations separately.

```markdown
## Findings
The timer checkpoint at revision 20260101T120000000000Z-aabbccddeeff reports
that 00:01:02.345+01:00 produced 23:01:02.345 UTC on the previous day.
The formatter has since changed. Recheck fractional seconds.

## Checks
Ran python test_timer.py. It passed.
```

If the relevant code or inputs changed, or you cannot tell whether the result
still applies, mark it for rechecking until you repeat the check. Leave out sensitive
values and raw logs. The CLI checks for nonempty text. It cannot verify the meaning
or accuracy of the update.

To close a task by hand, use `engmem checkpoint timer --complete REVISION` with
the revision printed by save or resume. Closing the same version twice is safe.
`engmem checkpoints` lists closed tasks as `[completed]`. An explicit
`engmem resume timer` then shows the status and the closed revision without the old
instructions.

A plain save does not reopen a closed task, so an agent that comes back late with an old note
is refused and nothing is written. To continue the task on purpose, take the revision
from `engmem resume timer` or `engmem checkpoints` and pipe the new note to
`engmem checkpoint timer --reopen REVISION`. That saves the next revision. The closed one
stays on disk. Automatic capture never reopens a task. Upgrade all clients together because
older versions ignore completion markers and still reopen on a plain save.

If the system clock goes back, the next save takes a time just after the newest checkpoint of
the worktree, so it is still the latest. The save says so when the gap is over a second. The
time shown is then not the real one until the clock catches up.

A process killed during a save can leave a `.checkpoint-…-timer.write-lock` directory at the
store root. Later saves and completions of that task wait two seconds, write nothing and name
the directory. Other tasks are not affected. Remove it once no engmem process is running.
engmem does not remove it itself, since it cannot tell an abandoned lock from a slow save.

Resume compares branch, HEAD, the index and raw bytes of tracked and non-ignored
untracked files. Check changes before trusting old test results. A raw difference
can come from line endings or filters. Treat an incomplete scan as a reason to check
manually. See [privacy and limits](privacy.md#local-checkpoints). Moving the checkout
or replacing its Git directory can make its checkpoints unavailable. The Markdown
files remain readable in the original store.

## Search

**How an agent retries.** Suppose a task asks how to avoid sending a notification
twice. The team writes its notes in English. A search in the language of the
request may miss the decision even when it exists. Here are the two calls an
agent might make in daily mode, in order:

```bash
engmem search "как не отправить оповещение дважды" --repo north --role decisions
engmem search "duplicate notification prevention" --repo north --role decisions
```

The agent makes the second call only after a successful ordinary search with
no useful result. It can translate the concept, use a project synonym or expand
an abbreviation. It keeps identifiers intact and changes only the query.
Both attempts share the same store, filters, role and draft ID if present.
The trigger, start prompt and MCP tools share a limit of two searches per lookup
and five distinct documents to read across both. Found documents come first, then
the ones their `related` lists name, without following those further. A document
both searches return counts once. These limits are instructions to the agent.
Engmem has no quota of five documents and does not refuse a sixth one. A logged
read, the sixth included, still counts toward the session's observed cost.

A useful result, an error, an exact request or manual copy and paste ends this
lookup. Running one CLI command yourself still makes one search. Each logged call
adds its own row to local telemetry, without the query. Engmem calls no translation service.
After upgrading, rerun `engmem install` with the original options and start a
new agent session to refresh the instructions. Restart MCP clients that cache
tool descriptions.

### Local semantic search

Use this CLI mode to discover an English note such as *Payment idempotency* from a
Russian question. It requires a one-time manual setup. In a Python 3.11 virtual
environment with engmem installed, add the tested optional packages. For a pipx
installation, replace `python -m pip install` with `pipx inject engmem`.

The Homebrew formula has an isolated Python environment without these optional
packages. For `--semantic`, run the `engmem` executable from the virtual
environment or pipx installation where you added them.

```bash
python -m pip install numpy==2.4.6 tokenizers==0.22.2 onnxruntime==1.32.0
```

Download [tokenizer.json](https://huggingface.co/Xenova/multilingual-e5-small/resolve/761b726dd34fb83930e26aab4e9ac3899aa1fa78/tokenizer.json)
and [model_quantized.onnx](https://huggingface.co/Xenova/multilingual-e5-small/resolve/761b726dd34fb83930e26aab4e9ac3899aa1fa78/onnx/model_quantized.onnx)
into the **same directory**, for example `$HOME/models/e5`. engmem checks both
files against the pinned multilingual-e5-small revision and runs inference locally.

```bash
engmem search "как избежать повторного списания денег" --semantic "$HOME/models/e5" --repo north
```

The first query embeds active documents within the requested scope. Allow extra
time for large stores. Later queries can reuse the [local cache](privacy.md).
Long documents are split into passages. Shorten queries that exceed the model's
512-token limit including the prefix and special tokens.

Each document scores by its best passage's cosine similarity to the query.
Even unrelated documents can rank highly. Check the returned IDs (up to three)
with `engmem read ID` in the same store before relying on them. Semantic searches
save neither version snapshots nor telemetry. Repository and store options apply.
Omit `--exact`, `--role` and `--session`, which require lexical search.

### Lexical search

Direct search from the shell:

```bash
engmem search "SomeController"
engmem search "XYZ" --store /path/to/store
```

A lexical search selects up to three top matches. Their blocks can include an id, path,
score, matching fields, primer excerpt, related documents and section locators.
The ranked section has **3968 UTF-8 bytes** available (4096 minus a 128-byte reserve).
References, warnings and the store summary get up to 4224 additional bytes.
The full response text fits in **8,192 UTF-8 bytes**. Separate allowances protect
integrity warnings and version references. When diagnostics overflow, the response
summarizes the issue. Use `engmem doctor --integrity` to investigate replacement
warnings or repeat the CLI search with `--all-warnings` for individual load warnings.

| What the client receives | What engmem measures |
| --- | --- |
| Ranked section, including the line counting additional matches when present | `telemetry.jsonl` records its UTF-8 size in `context_bytes` |
| Response text, including version references, draft notices, store summary and any inline warnings | A successful search entry in `cost.jsonl` records the size in `bytes` |
| CLI stdout | Response text plus the final line ending. Count stderr separately if your client also forwards it |
| MCP tool result | Measure the decoded `content[0].text` as UTF-8. JSON-RPC framing, escaping and server stderr are outside both figures |

For example, 3968 bytes of ranked results plus 117 bytes of version references and a
40-byte summary give 4125 bytes of text. Those additions include their preceding line
breaks. With UTF-8 and LF, CLI stdout occupies 4126 bytes.

The marker `[output trimmed to fit 4 KB]` means part of the ranked section was cut.
The count of matches below the top three describes ranking, so it can differ from the
number of blocks lost to trimming. Narrow the query or search by full ID to find an
omitted result. Only visible result headers and redirects count for session feedback.

The 1,024-byte citation allowance covers whole references and any omission notice.
Visible active blocks take priority over active targets of visible related paths.
Search skips saving versions that do not fit. Use `engmem read <id>` or
`engmem_read` to get the current text and its own citation. For a reference on
the `cite as` line, use `engmem read <id>@<version>` to open that exact version.
If retention failed, only the current text can be checked.

On read-only MCP, search by full ID with `engmem_search`. The server omits
version references and the matching-drafts notice. A superseded record can still
name a draft successor. The server writes no cost row and still attempts telemetry
for clean input.

The store summary follows the result even when a block was cut. It looks like
`docs: N | drafts: N | last doc: Nd ago`. No match prints `prior context: none found`
(exit 0). Ambiguous short queries (e.g. `MQ` matching both MessageQueue and
MetricsQuery) return one representative per cluster, marked `ambiguous`. A result that shares
only one word with a longer query, and no identifier such as an entity or the record's id, is
marked `[weak candidate]` (words of three characters or fewer, such as `for` or `the`, do not
count unless they are an entity) with the words it matched and listed after the reliable finds; when
nothing reliable matched, the output opens with `prior context: no reliable match`.
`engmem telemetry` counts the searches that showed only weak candidates on a separate
`weak-only hits:` line; they stay in the hit rate.

Matching is exact, word for word, in any language that separates words with spaces or
punctuation: `ОТМЕНА, заказа!` finds "Отмена заказа", `CacheMémoire` finds itself and
`mémoire`. Case and Unicode spelling variants are folded; nothing else is. `cafe` does not
find `café`, `заказ` does not find `заказа`, and Chinese, Japanese or Thai text without
spaces is one long word. Upgrading re-tokenises cached documents on the next search; no
document needs re-saving.

An exact phrase such as `nightly window` gets a small ranking boost when it appears
in one section body. Use the same word order and punctuation. Case and whitespace may
vary. Other matches can still appear. A word repeated across sections of just one note
remains searchable, even if `--repo` narrows the search to that note. Words that are
common across several documents can still be filtered out on their own.

If your team calls duplicate delivery protection “DDP”, you can find an English
note on that subject by its abbreviation or a Russian phrase. Add this optional
list to the note's YAML front matter alongside `title` and `entities`.

```yaml
aliases:
  - "защита от повторной обработки"
  - "DDP"
```

```bash
engmem search "защита от повторной обработки"
engmem search "DDP"
```

Both MCP search tools also use aliases. The full alias must occur in the query.
For example, `DDP retries` contains the alias but `DDP_retries` does not. Case
and whitespace can vary. Aliases apply only to the note that declares them.
If several active notes in scope share an abbreviation, check the ambiguous
matches before choosing a source.

Use strings. Quote names such as `"on"`, `"no"` and `"007"` so YAML preserves
them as text. Invalid entries produce a warning and are skipped. The rest of
the note stays searchable. Exact search ignores aliases and `engmem export`
omits the field from the exported document.

**When a search comes up empty.** Try a short phrase in the language of the
note. For example, suppose a note says `повторной обработки` or `retries`.

```bash
engmem search "повторная обработка"
engmem search "retry"
```

If ordinary search finds nothing, or only weak candidates, CLI and MCP can
suggest these forms ahead of them. Look for `weak candidate: word forms` and
check the source. One reliable hit or replacement notice prevents this second
pass. This check comes before role selection, so a missing role alone never
triggers it.
`--exact` disables this fallback.

Use one to six words separated by whitespace, in lowercase or with initial
capitals. The whole phrase must occur in order within one title, alias, section
heading or section body. Only some Russian noun and adjective endings and
regular English plurals are supported. For translation, add an alias yourself.

To require the whole phrase or identifier, add `--exact`. Shell quotes alone
keep the words in one argument and still allow partial matches.

```bash
engmem search "cache_key" --exact
engmem search "cache eviction" --exact --role decisions
```

The first command matches `CACHE_KEY` but skips `cache key`, `cacheKey` and
`old_cache_key`. The second finds documents containing the phrase and shows
their decision sections. The phrase may appear elsewhere in the document.
Both MCP search tools accept `"exact": true` for the same behavior.

Use at least one letter or number. Case and whitespace may vary. Keep punctuation,
including underscores. The whole match must fit inside one ID, title, entity,
tag, section heading or section body. A heading and the text below it are
searched separately. Common words are eligible even in a small store.

Ask for one section rather than whole documents:

```bash
engmem search "cache eviction" --role decisions   # what was decided, and what was rejected
engmem roles                                      # the 19 role names it understands
```

Word matching cannot answer "what did we reject and why" — those words appear nowhere in
the answer. Role addressing does, by resolving section headings across their spelling
variants, and it returns the section instead of the document: a few hundred bytes rather
than tens of kilobytes.

### Search by repository

By default, search covers the whole store. Use `--repo` to rank records linked
to a repository in the `repos` front matter. Names match regardless of case
and surrounding whitespace. A mention in a title or tag alone never qualifies.
Repeat `--repo` to search records linked to any selected name in one ranking.

```bash
engmem search Settings --repo svc-alpha
engmem search Settings --repo svc-alpha --repo svc-beta
engmem search Settings --unscoped
engmem search Settings --all-repos
```

Each flag adds a `scope:` line and shows each hit's repository links.
`--unscoped` finds records without a readable repository link. `--all-repos`
includes those records in a whole-store search. Scope lasts one call.

With `--repo svc-alpha` alone, a shared record appears once with all its links.
Suppose `2701-old` in `svc-alpha` was superseded by `2702-new`, a note linked
only to `svc-beta`. Search can show and cite that successor. To keep links
and citations within the selection, add `--strict-repo`.

```bash
engmem search Settings --repo svc-alpha --strict-repo
```

Strict search requires at least one `--repo` and rejects `--unscoped` and
`--all-repos`. In this example the old decision appears as
`2701-old: superseded (successor unavailable)`. Search stops at that link
and skips the successor when retaining versions. A shared record still
appears once. Its generated `repos:` and `snapshot:` lines show only
`svc-alpha`. Select both names to see both.

An eligible record can still mention `svc-beta` in its title, path or body.
Search preserves the original text and any retained copy. Anyone with access
to the store can still run `engmem read 2702-new` to read the successor
directly. For isolation, use separate stores and OS permissions.

**Warnings.** When several files have empty `entities`, search reports a count
and one filename on stderr. Ordinary searches count the whole store, even
with `--repo`. Strict searches count only selected records. Add `--all-warnings`
to list individual files within the same scope. In strict mode, unreadable
files and incomplete scans produce generic diagnostics. MCP summaries go to
the server's stderr. For details, run the CLI against the same store with the
same scope and `--all-warnings`.

**MCP clients.** Both `engmem_search` and `engmem_search_by_role` accept
`repo`, `repos` (a nonempty list), `unscoped` and `all_repos`. The boolean
`strict_repo` defaults to `false`. For strict searches, pass `repo`, `repos`
or both. Their names form one selection. For example, use these arguments
with `engmem_search`.

```json
{"query":"Settings","repo":"svc-alpha","strict_repo":true}
```

Older servers may silently ignore `strict_repo`. When strict scope is required,
check `tools/list` **before sending the query**. Stop unless the chosen tool
declares `strict_repo` as a boolean in `inputSchema.properties`. Check the
scope line for `scope: strict repo` or `scope: strict repos`, even on a miss.
Reject a result without that marker. Never retry with a broader scope.

### Repository snapshots

In CLI and MCP search results, `matched:` shows which fields and terms led to a hit.
Use `snapshot:` to see what engmem could compare with the current checkout.
Neither line establishes that the decision still applies.

A save can record `verified_at: {platform-core: <sha>}` when the agent has evidence that
all decisions for that repository were checked against that commit. Search compares the
recorded commit with `HEAD` in the checkout where the CLI or MCP server runs.

```
snapshot: platform-core 9c1d2e4: HEAD is now 41aa07b, re-check | widget-cache-client: unknown, no anchor recorded
```

Here, compare `9c1d2e4` and `41aa07b` in `platform-core`. For `widget-cache-client`,
there is no recorded commit to compare. When `HEAD` has moved and the record lists
`covers_files`, search can narrow the comparison to those paths.

```
snapshot: platform-core 9c1d2e4: HEAD is now 41aa07b, covered files unchanged (local changes not checked)
snapshot: platform-core 9c1d2e4: HEAD is now 41aa07b, covered file changed: src/cache/WidgetCache.java, re-check
```

- **Same commit or unchanged files.** Both `same commit as HEAD (local changes not checked)`
  and `covered files unchanged (local changes not checked)` compare committed data only.
  Review staged and unstaged edits before relying on an earlier test. Rerun it if
  those edits affect the decision.
- **Changed file.** Inspect the change to `src/cache/WidgetCache.java` and check whether
  the decision still holds. If a path starts with `…`, find the full path in `covers_files`.
- **Incomplete comparison.** With `unknown`, engmem cannot tell whether the commits
  match. With `covered files not checked`, the commits differ but the files may be
  unchanged. If the checkout is missing, repeat the search in the right checkout.
  If the anchor is missing or invalid, check the decision against the current code.
  If the recorded commit is unavailable locally, compare the covered paths in a
  checkout containing both commits. In strict scope, `verification unavailable` can
  replace the reason for either incomplete check. Review the source within that scope.
- **Replacement.** Follow `superseded by` to the active successor and check its own
  snapshot. If the successor is unavailable or still a draft, leave the decision open.
- **Missing line.** `[output trimmed to fit 4 KB]` can mean the snapshot was cut.
  A missing snapshot gives no assurance. Check the source directly within the
  selected repositories.

**Recording the evidence.** A test may pass only with a local edit to `timer.py`.
Even if you later undo the edit, that test provides no evidence for the clean commit.
Keep the decision, `repos` and `covers_files`, omit that repository from `verified_at`
and explain the local dependency in the first two lines of the primer.
Search shows `unknown, no anchor recorded`.
If the test did pass on a known clean commit, an unrelated edit later leaves that evidence
intact. Record the commit that passed.

Neighbouring repositories unknown for the same reason share it, as in
`platform-core, widget-cache-client: unknown, no anchor recorded`. An older single
`verified_at_commit` counts only when the record names exactly one repository.

For one repository, use a list such as `covers_files: [src/orders.py]`. For several,
group paths by name from `repos`. Use paths relative to each repository's top-level
directory, as printed by `git ls-files`. Keep the exact spelling and use `/` separators.

```yaml
repos: [orders, shop]
verified_at: {orders: '9c1d2e4', shop: '77ab01c'}
covers_files:
  orders: [orders.py, src/retry.py]
  shop: [orders.py]
```

In `shop`, search compares only its own `orders.py` against `77ab01c`. Run the search
in `orders` to check both of its paths against `9c1d2e4`. An older flat list with
several repositories still yields `covered files not checked` when commits differ.
Split it only when you know which repository owns each path. A repeated repository
key or an invalid path in the mapping prevents checking that repository's list.
The CLI and MCP report these warnings when completing a draft. For a flat list
such as `[orders.py, null]`, search can still report a change to `orders.py` but
cannot confirm that all covered files are unchanged.

## Read, export and write documents

Read what a search found through engmem, so the read is counted and citable:

```bash
engmem read 1000001-widget-cache --role primer --role decisions
engmem read 1000001-widget-cache --role decisions --session <draft-id>   # one role's sections
engmem read 1000001-widget-cache                                         # the whole document
engmem read 1000001-widget-cache@<version>                               # the version a search cited
```

Repeat `--role` to read several sections from the same version in one call.
For MCP, call `engmem_read` with `{"id":"1000001-widget-cache","roles":["primer","decisions"]}`.
Use either `roles` or the single `role`. Each name must be distinct and listed by
`engmem roles`. The response follows your order and names missing sections.
If none are present, the read fails. Pass `--session` or MCP `session_id` only
when you have a draft. The whole response counts as one delivery. For details
on other files with empty `entities`, add `--all-warnings` to the CLI read.

`engmem read` prints a document with no size cap and ends with its own
`cite as (Reuse Log prior-doc): <id>@<version>` line. The version names the whole document as it
was at the read, also when `--role` printed only part of it. Cite a quote you took from a read by
the read's line: the document may have changed since the search. Given the `<id>@<version>` a
search cited, it prints that version; when the document has changed since, the text comes from
the retained copy and a note says so. A draft is printed marked as not reviewed, with nothing to
cite, and a search names the drafts with a Decision Log that match it on one line after the
results.

To hand one decision to a colleague without the rest of your store, export it in two steps:

```bash
engmem export 1000001-widget-cache                                         # preview, writes nothing
engmem export 1000001-widget-cache --out widget-cache.md --confirm <fingerprint>
```

The preview prints the whole file, lists what was cut and where, and ends with a fingerprint of
exactly those bytes. Links to your other documents and local paths become `[excluded
reference]`: other documents' ids and file names, `[[wiki links]]`, the whole Reuse Log (it
quotes other documents), the titles of documents this one points at, and any other document's
title of two words or more (a one-word title nothing points at is usually an ordinary word, so it
stays). The front matter keeps a fixed list of fields (id, title, dates, status, `backfilled`,
tags, entities, covered files, repos, commit anchors, author, branch, PR); the rest,
`related`, `supersedes`, `superseded_by` and `mode` among them, is cut. Repository names, commits and PR links
stay. The second command writes the file only if it would hold the same bytes, never over an
existing file and never inside the store. Drafts are not exported.
Nothing in the store changes, and nothing is sent anywhere: the file stays where you put it. The
rules: [design/contracts/export.md](design/contracts/export.md).

The [save workflows](#who-can-write) use the MCP tools `engmem_create_draft` and
`engmem_complete_draft` or pipe the text to the CLI. Quote the delimiter to prevent the
shell from expanding or running anything in the document.

```bash
engmem draft create <id> <<'EOF'                     # never overwrites; prints the version
---
id: <id>
...
EOF
engmem draft complete <id> --expected-version <version> <<'EOF'   # draft -> active
...
EOF
```

In PowerShell, set `$OutputEncoding = [System.Text.UTF8Encoding]::new($false)` first: Windows
PowerShell 5.1 otherwise sends every non-ASCII character to the command as `?`. Then pipe a
single-quoted here-string, `@'` … `'@ | engmem draft create <id>`.

More commands:

```bash
engmem backfill --all      # propose front matter for documents written before engmem
engmem telemetry           # searches run, hit rate, context spent, split by channel
engmem feedback record <session-id> <doc-id> helped   # or not-applicable, harmful
engmem cost record-baseline <session-id> --tokens N   # a baseline figure your client reported
```

`backfill` never writes without showing the proposal first, leaves the document body
byte-identical, and is idempotent.

## Session documents

Plain markdown with a YAML header — readable, and greppable, without this tool:

```markdown
---
id: 1000001-widget-cache
title: Widget cache eviction
date: 2026-08-24
status: active
tags: [platform, caching]
entities: [WidgetCache, CacheWarmer]
related: [ttl-revalidation-v2]
covers_files: [WidgetCache.java]
mode: research
---

## Pre-reg                  (research mode only)
## 1. Executive Summary
...
## 8. Decision Log
## 13. Future LLM Context (cold-start primer)
## 16. Reuse Log
## Search Trace
```

The mode decides how many sections a save writes. `ENGMEM-SPEC.md` §4 lists them all.

| Mode | `/engmem.save` | `/engmem.save.quick` |
| --- | --- | --- |
| Daily | 16 sections, numbered 1–15 and 17 | 2 sections, Decision Log and the cold-start primer |
| Research | 19 sections, numbered 1–17 plus Pre-reg and Search Trace | 5 sections, the daily two plus Pre-reg, Reuse Log and Search Trace |

Daily saves skip section 16, the Reuse Log. The full save for
[one daily replacement](#replace-a-decision) writes only the two quick sections.
Quick save adds Lessons Learned after an actual pitfall. A research save leaves out
Pre-reg when the draft has none.

In a full save every claim carries `[Verified]`, `[Assumed]`, or `[Open]`, so the document
says what it does not know instead of staying silent about it.

No field is required. A document with missing or partial front matter still loads, and
what is missing is named on stdout — engmem never hides a document from you because its
metadata was incomplete.

## Check the setup: doctor and walkthroughs

When an agent finds nothing and you cannot tell why, `engmem doctor --agent codex` (or any other
`--agent`) checks that client's setup. It leaves your notes and settings unchanged, but it
creates and removes a probe file in `sessions/`. A forced stop can
[leave that file behind](privacy.md#other-local-data-and-access). It prints one line per check, marked
`ok`, `warning`, `error` or `unverified`. It covers the store and where it came from, whether
`sessions/` can be read and written, the `engmem` command and the MCP entry's Python, the
installed templates and their versions, the trigger rule, and whether the CLI and the MCP entry
use the same store. What the client's own sandbox allows is never marked `ok`, since doctor runs
outside it: it is `unverified`, or a `warning` when Codex's sandbox settings would block writes
to the store. The exit code is 1 when any line is an `error`.

To try search without an agent, check `engmem walkthrough --help`. If it lists
`retry`, run `engmem walkthrough retry` from any directory. If it lists only
`codex` and `handoff`, use the [checkout example](../README.md#try-the-demo).
The example searches for an order retry policy, follows the old decision to its
replacement and reads the reason for reusing a request ID. It removes its temporary
store and cache on exit. Only the two agent walkthroughs below use `--dir` and `--verify`.

To see the whole cycle once before loading your own history, `engmem walkthrough codex --dir
~/engmem-demo` builds a demo store, a demo Codex config and a small workspace, checks them with
doctor, and prints each step to type in Codex. It uses the skills `engmem install --agent codex`
installed. Your own store and `~/.codex` are not changed; the demo's own `CODEX_HOME` costs one
extra Codex sign-in, because your login is not copied there.
`--verify` then checks that a record was saved and found again by another session, and that the
example's acceptance check passes. See [walkthrough-codex.md](walkthrough-codex.md).

To see a task handed between Codex and Claude Code, `engmem walkthrough handoff --dir
~/engmem-handoff` wires both clients to one demo store, each in a workspace of its own (both
need their `engmem install` first), and prints three sessions: Codex saves a decision, Claude
Code finds it and saves its own, and Codex finds that one by its id. The command does not
change your own store, `~/.codex`, `~/.claude` or `~/.claude.json`; Claude Code itself records
the demo folder's trust and the session transcript there, as for any folder. `--verify` first
checks that both clients are set to the same store, and reports a mismatch, naming both stores,
instead of a missing record. See
[walkthrough-handoff.md](walkthrough-handoff.md).

## Measure: Gate 1, telemetry, feedback and cost

A periodic check, from the engmem checkout (`tools/` is not in the package). The Reuse Log table
and the §11 figures always cover the whole store; `--since` narrows only the telemetry figures
of the audit-coverage block printed below them:

```bash
uv run python tools/gate1_report.py --store ~/Developer/engmem --since 2026-10-01   # telemetry since that date
uv run python tools/verify_citations.py --store ~/Developer/engmem   # exit 1 on a quote that does not match
engmem telemetry                                                     # searches, hit rate, context spent
engmem feedback summary                                              # finds, user assessments, unknown influence
engmem feedback summary --session <session-id>                       # one session's finds, and what it read
engmem cost summary --session <session-id>                           # what engmem delivered to one session
```

`/engmem.save` asks you once whether the documents your searches showed helped, did not apply,
or did harm, and records only your answer. Daily saves skip this question. You can also record
one yourself if the session ID names a document in the store and a search with that session ID
visibly returned the document or redirected to it:
`engmem feedback record <session-id> <doc-id> helped --decision "kept the warm-up step" --source
"PR 12"` (or `not-applicable`, `harmful`). A found document you never assess counts as unknown
influence, never as a success or a failure, and only `helped` counts as positive reuse. These
are your assessments, not a causal measurement, and the Gate 1 count does not read them. The
report prints the same summary at the end.

`engmem cost summary --session <session-id>` shows what one session's work with memory cost,
as far as engmem saw it. Only logged deliveries count. A [logging warning](#sensitive-input)
can explain a missing response. The report counts bytes for searches and for
documents read through `engmem read <doc-id> [--role decisions] --session <session-id>`
(MCP: `engmem_read`), apart and in total. Reading the same text twice counts twice. A document
opened as a file is not observed, and the report says so. Tokens are only estimated from bytes
(`ceil(bytes / 3.5)`) and labelled as an estimate. The baseline call's tokens or duration appear
only when your client reported them and they were recorded with `engmem cost record-baseline
<session-id> --tokens N [--seconds T] [--call-id ID]` (MCP: `engmem_record_baseline`);
otherwise they are listed as missing. The report never claims a saving: nobody did the task
again without memory, so there is nothing measured to compare with. The [ranked result budget](#lexical-search)
applies separately to each search.

Check inline warnings when a write fails. A failed telemetry write can still leave a
cost entry that counts the warning itself. A failed cost write leaves the response
out of the total. The summary shows a positive `search count gap` when telemetry
rows outnumber recorded search deliveries for this session.
If the first search lost its cost entry and the second lost its telemetry entry, each
log has one row. The total includes only the second response and the counts give no
warning about the first. An unreadable log makes the summary exit with code 2.

### Review a replacement across repositories

Before saving a storefront rule, check a permitted orders repository with
`engmem conflicts --entity OrderRequest --repo orders`. Read the candidate.
Choose whether the new rule replaces, complements or is unrelated to it.
A shared name alone cannot decide. For a replacement, confirm the exact
`id@version` and the final text in full save. If publication succeeded but
the old status was never updated, inspect `engmem doctor --integrity`
and resume the link after confirmation. Do not publish another record.
