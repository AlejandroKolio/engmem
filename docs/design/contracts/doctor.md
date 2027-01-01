# Contract: `engmem doctor`

Source: `src/engmem/doctor.py`. The command surface is `ENGMEM-SPEC.md` §5. This file records
why each check is shaped as it is. Added by US-06: "no results" can mean an empty memory,
another store, an executable that no longer starts, or a write the filesystem refuses, and
before doctor the only way to tell them apart was comparing configs by hand.

## Check checkpoint writes

`engmem doctor --checkpoint [--store PATH]` is a separate, opt-in filesystem
check. Run it in the target Git worktree. It shares the save command's store
selection and worktree exclusion. The store must exist. It tests a unique
lock directory at the root, lists the checkpoint directory through `confined`,
then uses the normal checkpoint writer with a hidden, non-Markdown target
and immediate cleanup. It creates no task, takes no task lock, reads no
checkpoint bodies and never recursively removes a directory. Only an empty
directory created by the check is eligible for removal.

Exit 0 means the operations succeeded in this process. Exit 1 reports a
worktree, lock, write or cleanup failure. Mixing other modes returns 2.
The check cannot predict a future permission change or validate a revision.

After a successful check it looks in the store root for the locks of this worktree's
tasks, `.checkpoint-<scope>-<task>.write-lock`, and prints them under one
`warning: checkpoint locks:` line: the count, the store, up to ten names in order and
how many more there are. No lock, no line. The exit code stays 0, since the write
check passed. A lock can belong to a save running now, so the warning says that a
save may be running or was interrupted and never calls a lock abandoned. Doctor
neither opens nor removes one. It matches the listed name in full, whatever kind of
entry has it, because any entry there stops a save. Locks of other worktrees are
neither named nor counted. A store root that cannot be listed gives
`warning: checkpoint locks: not checked`, also with exit 0. After a failed check
only its error is printed.

## Check a live reply

`engmem doctor --check-runtime NONCE [--store PATH]` consumes the single JSON
object returned by `engmem_runtime_info` on standard input. It runs separately
from agent, local and integrity checks. It compares the expected nonce first,
then version, package build and store key, without reading the shared logs.
A fresh, caller-chosen nonce correlates one response with one request. It
provides no authentication or protection against a dishonest client.

Exit 0 requires all four fields to match. Exit 1 means a mismatch or unavailable
identity, including when both builds are unknown. Exit 2 means invalid input or
usage. Input is limited to 4096 characters and duplicate keys are rejected.
Do not pass a JSON-RPC envelope or an old server's version alone.

## Shared skills

`doctor --agent skills` checks the shell and five templates. It leaves client
permissions unverified and requires no MCP setup or trigger rule. Both `skills`
and `codex` check the shared installation record and reject unsafe paths.
A missing claim on another installation's files is a warning with the command
to keep them independently. A damaged record is an error.

A repair of a Codex skill, ownership claim, trigger rule or shell executable
also runs the MCP installer. The suggested command retains the absolute path
recorded in a managed entry, even when the shell selects a different store.
For a managed workspace pin, opaque launcher or route that depends on the
client environment, it omits `--store` to preserve the selection. Without a
managed route, a path explicitly checked with `--store` also applies to the
repair. Doctor bases these suggestions on the same entry it checks for launch
and runtime diagnostics. Run the repair with the same `CODEX_HOME` and other
profile settings. Restart the client and start a new session after an update.

## Replacement integrity

`engmem doctor --integrity [--store PATH]` runs only the store checks in
`integrity.py`. It reads `sessions/` through the same confined paths as search.
It runs no installation probes, writes no files and takes no locks. Run it with
writers idle for a stable view. A lock may belong to a live writer. Confirm that
none is running before removing any reported empty lock directory.

Validate decision IDs and replacement links separately from document links.
A document can contain several unrelated decisions, so replacing one never
changes the others. Reject duplicate IDs, ambiguous YAML fields, unresolved
targets and cycles. Several predecessors may name the same successor. Check
the whole selected store because even a distant duplicate can make a lookup
ambiguous. Skip draft decisions until publication.

Check every document `superseded_by` link against the published records and walk the graph
for cycles. A valid chain can pass through several superseded records. The
`supersedes` reference on a replacement records its predecessor and the version
originally read. An existing forward link to this replacement completes the pair
even though writing that link changed the predecessor's version. With both records
active, compare the saved version to the predecessor's current bytes before
suggesting a retry. Stale or competing replacements need review. The command
never infers permission from a field in a document.

## A command of its own, not more `store show`

`engmem store show` prints `store:` on its first line for the `engmem.start` template, which
runs it at the start of every task. Doctor runs subprocesses, creates a probe file and reads
every file one client's wiring depends on. Putting that into `store show` would slow every
`/engmem` and add a write to a command the templates run on every task. `store show` stays as it
was. Doctor reuses its parts: `runtime.locate_store` and `runtime.source_description` for the
store, and `mcp_clients.wiring_verdict` and `mcp_clients.rewire_action`, which `store show`'s
`_wiring_line` now uses too. So the two commands cannot disagree about whether an entry
matches.

## Choosing a client

Doctor checks one client per run. An explicit `--agent` always wins.
`--local` keeps the project-local Claude default and rejects home-scoped
agents just as `install` does. The separate checkpoint, runtime and integrity
checks skip client selection.

Without either option, doctor looks for Claude Code and Copilot template
paths, a Claude Desktop engmem entry, a managed Codex block and shared skill
ownership for `skills` or the current `CODEX_HOME`. These are hints about
which client to check. ChatGPT leaves no local installation marker.
When it finds only Claude Code or no installation, doctor checks Claude Code.
When it finds another client, it prints the explicit command for each
candidate, such as `engmem doctor --agent codex`, retaining a supplied
`--store`. It explains when multiple clients are possible. If only another
Codex profile owns the skills, it asks for the original `CODEX_HOME`.
If discovery raises a filesystem error or cannot read the ownership record,
doctor reports the cause and asks for an explicit `--agent`.
The same applies to a Claude Desktop or Codex config that is not a regular file
or cannot be read or decoded, a Claude Desktop config that is not a JSON object
and a managed Codex block without its end line, even when Claude Code is
installed. An empty or blank Claude Desktop config is not a JSON object here,
although `install` accepts one. The error names the path and cause, never the
contents. An absent config is not an error, and neither is invalid TOML
without a managed block.
These usage hints exit 2 before session or executable probes. No client
configuration or installation is changed.

## The report

An agent check starts with the counts in `engmem doctor --agent A: E error(s), W warning(s),
U unverified`. A reader who stops at line one still knows whether something is broken. Each
following line is `<status>: <subject>: <detail>`. The status is one of four words:

- `ok`: checked on this host and fine.
- `warning`: works, but likely explains missing memory: an empty store, a template from
  another engmem version, an override only this shell has, CLI and MCP on different stores.
- `error`: this will fail when the client uses it. The line names the path, the error type
  (`FileNotFoundError`, `PermissionError`, `TimeoutExpired`, "not executable") and the fix.
- `unverified`: engmem cannot check it from here.

The report goes to stdout only, and stderr stays empty. A broken check is the answer the user
asked for, not a failure of the command, so `fail()` is not used for it. Exit code: 0 when no
line is an error, 1 when at least one is, 2 for a usage error (an unknown agent, `--local` with
a home-scoped one, a required client choice or an argument parsing error).
Scripts can distinguish a broken setup from a usage error.

**Different stores are a warning (AC-06.2).** A client may intentionally use a separate
store. Doctor reports the CLI selection and the configured MCP arguments. A workspace pin
keeps its name and resolved path even if the CLI has no matching workspace. With neither
pin, the server selects its store at launch, so the result is `unverified`. A user-written
Codex entry requires a manual edit because install preserves it.

A named workspace can depend on the client profile's environment. For example,
`XDG_CONFIG_HOME` selects the directory containing the registry. If the profile's
environment or a launcher such as `/usr/bin/env` can change that location, both
`doctor` and `store show` report the workspace name and leave the match unverified.
They do not print environment values or resolve the name in either registry.
Doctor skips both runtime logs.
A `--store` starting with `~` gets the same treatment when the profile or a
launcher can change the home directory. An explicit absolute `--store` remains
independent of both. Behind an opaque launcher, such as a shell, no visible option
counts: the entry is `unverified` and doctor does not print its arguments
(`contracts/install.md`, "Keeping a custom launcher").

Hints that repair skills, their ownership, the trigger rule or the shell command carry
a managed entry's absolute path even behind a launcher. For a workspace or another
selection only the client can resolve, the hint has no `--store`, so install keeps it.

A configured `--read-only` entry exposes only the two search tools. Both
`doctor` and `store show` report this restriction alongside the store selection.
A matching store still counts as a match. The flag says nothing about a shell
in the same client or a server process started before the configuration changed.

**Removing overrides.** With `--store`, doctor checks what this same shell and directory
would select without the flag. A workspace binding takes precedence over `ENGMEM_HOME`.
If the environment selects a store, doctor also checks what a client without either override
would use. A different path produces a warning. A broken saved setting behind an override
remains an error because commands relying on it will fail. Doctor continues the other
checks and exits 1 on errors.

When the sessions directory is missing, the suggested install command carries the checked
path explicitly. For Codex and Claude Desktop it also warns that installation pins a managed
MCP entry to this path, replacing any previous route.

## Sessions: listed, counted, and written once

Doctor lists `sessions/` with `confined.list_names` and refuses a link or junction.
A missing directory, a file in its place and a denied read each surface as their own
exception type. Doctor never creates the directory. Zero visible Markdown files
produces an empty memory warning. Otherwise doctor loads the store and reports
an incomplete load as an error.

Writability is checked by writing, not with `os.access`. `os.access` reads mode bits for the
real uid. It does not see a Windows ACL (there `W_OK` only checks the read-only attribute), a
macOS privacy denial on a protected folder, a full disk or quota, or a network mount that
squashes root. The probe goes through `staging.stage`, the call every draft and save makes
first: `O_CREAT | O_EXCL`, mode 0600, write, fsync. So when the probe fails, the write tools
fail the same way. Its name is `.engmem-doctor-probe.md.<uuid>.tmp`. That is dot-prefixed and
ends in `.tmp`, so `sessions/*.md` never matches it and a concurrent search never reads it.

Cleanup (AC-06.4): `stage` removes its own file on any exception, `KeyboardInterrupt` included.
After a successful stage, doctor unlinks the probe at once, inside the same `try`. An interrupt
that lands after `stage` returned is caught as a `BaseException`, the probe is discarded and the
interrupt raised again. A failed unlink is an error that names the file to delete by hand,
never a leftover nobody hears about. The store root, where
`telemetry.jsonl` lives, is not probed by the default command. A sandbox can permit writes to
`sessions/` alone. Test checkpoint access separately with `--checkpoint`.

## Executables: stat first, then run only what engmem wrote

Doctor reports `sys.executable` and the package version as facts. For the agents whose
templates run `engmem` in a shell, `executables.on_path("engmem")` finds the command and
`engmem --version` runs it. A missing command is an error. A different version is a warning:
two installs, and the shell runs the other one.

Doctor sets `_ENGMEM_DOCTOR_PROBE=1` only in its bounded version subprocesses.
The response adds a short SHA-256 fingerprint of the top-level Python modules
and Markdown templates, including handoff templates. Relative names and
CRLF-normalized bytes make the comparison independent of installation path
and checkout line endings. This identifies differences in package contents
for diagnostics. It does not authenticate a build or compare dependencies.
At the same version, a difference is a warning. A missing or malformed
fingerprint, including a version-only reply from an older release, leaves
the build unverified. Ordinary `--version` output stays unchanged.

For an MCP entry, the recorded command is checked step by step. A bare name is looked up on this
shell's PATH. It is `unverified` when found, because the client launches it with its own PATH,
and an error when not found. A relative path with a directory in it depends on the directory the
client starts in, and is a warning. An absolute path must exist and be executable
(`os.access(X_OK)`, reported as `PermissionError`). On Windows `X_OK` is true for every existing
file, so that branch never fires there; a file Windows cannot run is reported by the probe
instead, as `cannot run … (OSError: …)`. Then, only for a direct launch whose arguments start with
`-m engmem.cli`, the shape `install` writes, doctor runs `<command> -m engmem.cli --version`. Running it matters
because the usual failure passes a stat check: a Python that still exists but no longer imports
engmem (a venv recreated, Homebrew's Python upgraded). Any other shape is the user's own
program, and running it with arguments engmem made up could do anything (`uvx` would reach the
network), so that entry is stat-checked and reported as not run.

When a managed MCP command needs a new executable, the reinstall hint preserves the
absolute store path recorded in the client. For a workspace pin, a store chosen at
launch, a read-only server or a custom launcher, doctor suggests editing just the command to keep
all launch arguments intact. Reinstallation also retains a recognised read-only
mode. A missing entry uses the store being checked.

**Nothing is taken from the directory doctor runs in.** A project may hold its own `engmem/`
package or an `engmem.bat`, and doctor is run from inside projects. `python -m` puts the working
directory first on `sys.path`, so `<python> -m engmem.cli --version` started there imported and
ran the project's `engmem/cli.py` instead of the installed engmem, and reported whatever version
it printed. And `shutil.which` on Windows tries the current directory before PATH. So every
probe runs with `cwd` set to the filesystem root (`os.path.abspath(os.sep)`) and with
`PYTHONSAFEPATH=1`, which keeps the working directory off `sys.path` on Python 3.11 and later.
The neutral `cwd` also covers an older Python in the entry, and a relative `PYTHONPATH` entry
such as `.`, which `PYTHONSAFEPATH` does not touch. Commands are looked up by
`executables.on_path`, not `shutil.which`: it walks only the absolute PATH entries, with
`PATHEXT` on Windows. There, as in `shutil.which`, a name that already ends in one of the
`PATHEXT` extensions (`python.exe`) is tried as given before the suffixed names, and a bare name
gets each suffix. An empty or relative entry names the current directory too, and is skipped.
The agent's shell starts in a directory of its own, so a file found there tells nothing about
what the agent will run.

Every probe is bounded by `_PROBE_SECONDS` (15.0), and `subprocess.run` kills the child when the
time runs out. Its output goes to anonymous temporary files, not pipes (read up to 64 KiB each).
After the kill, `subprocess.run` on Windows drains the pipes, and a grandchild that still holds
them (a `.bat` wrapper's Python, say) would keep doctor waiting past the bound. With files there
is nothing to drain, so the bound holds on every platform. The files are closed and gone when the
probe returns. On Windows, a grandchild that outlives the kill keeps its handle until it exits;
the file lives in the system temp directory, never in the store or a config. stdin is closed. `PYTHONDONTWRITEBYTECODE=1` keeps the import from writing
bytecode caches into the install being checked (AC-06.4). `--version` is argparse's own action,
which prints and exits before any subcommand code runs. The probe uses this shell's
environment, not the client's (a Desktop entry's `env` is not applied). That is why a
successful probe says "runs engmem X" and nothing about the client.

## Templates, skills and the trigger rule

Each installed file must carry the stamp `install` writes (`<!-- engmem-template: <name>
v<version> workflow <level> sha256:<digest> -->`; `contracts/install.md`, "An installed template
is engmem's until someone edits it"). A missing file is an error with the install command.

**Severity follows compatibility, not age (US-26).** Until US-26 a stamp from any other version
was a warning and doctor exited 0. The audit found what that hid: a Codex start skill from 0.1.2
asked for a baseline the runtime no longer required and wrote a draft without `mode`, which the
0.1.4 MCP server refuses. The user saw a warning, and every capture failed. A version number
cannot tell which old templates still work: two releases can ship the same workflow, and an
unreleased build carries the last release's number. So the stamp also carries a workflow level,
selected by `template_stamps.workflow_for`. The full save requires level 2. Level 1
tried to supersede the earlier record before publishing its successor. Other templates
remain at level 1. A stamp of a lower level, or of none (every stamp before
US-26 is level 0), is an `error`, so doctor exits 1. The line names the version that installed
the file, this version, the client, the install command, and the new session the client needs
to load the result. Level 0 is incompatible for a recorded reason: its save step supersedes
without the version US-25 requires, and before 0.1.3 its drafts lacked `mode`. A higher level is
an `error` too, because this runtime cannot vouch for steps from a newer engmem. A stamp of the
current level from an older version is `ok` with a note if its wording still matches.
After checking edits, pending files and mode, compare each managed body to the
current rendering for the installed path and agent. Different wording is a
warning even for the same version. Project copies must include both modes.
A home copy without a mode token can still carry both modes.

A home copy whose stamp names a mode other than the saved one is a `warning` that names both
modes and the install command (`contracts/install.md`, "A home copy carries the saved mode"). The
copy still works, for its own mode: a daily copy in research mode records no observation, and a
research copy in daily mode makes a daily user pay for the protocol. A copy with no mode token
keeps both modes and is never reported this way, and neither is any copy while the saved mode
cannot be read. An edit or a pending `.engmem-new` is reported first, since the user's file is
what needs attention.

A file whose body no longer matches its digest, or, without a digest, none of the released
bodies, was edited after install. At the current level that is a `warning`: the stamp is
compatible, but engmem cannot vouch for steps someone changed. At another level the `error` says
that install will keep the edit and put its own version beside it. A `.engmem-new` file left by
such an install is a `warning` until the user keeps one of the two. A file with no stamp at all
is a `warning`: engmem cannot tell which workflow it follows, and install will treat it as the
user's.

The trigger rule is `ok` in the current wording or in the user's
own wording (`TRIGGER_MARKER`, the same rule install uses to leave it alone). It is a warning in
an earlier engmem wording, which install updates in place, and a warning when it is absent. The
warning names no defect of its own: the earlier wordings differ in more than one way (one has no
`--session`, the next one is not limited to engineering work), so it says only that an earlier
wording is there. Without the rule the agent is never told to search, but the templates still work. For
Codex, an `AGENTS.override.md` is a warning, because Codex then never reads the rule.

## The MCP runtime is what the server logged (US-26)

Doctor resolves the MCP entry once per diagnosis. The entry, command and runtime
checks use that same result even if the config changes during the command probe.
A missing or unreadable entry, a missing command, invalid MCP arguments,
an unknown workspace or an invalid store path leaves the runtime `unverified` without reading either log. A relative `--store`
also skips both logs because only the client knows its starting directory.
So does an opaque launcher, and a workspace, `~` or unpinned route in an environment the entry or its launcher can
change. The entry is then `unverified`. It remains a warning for a relative path and an
error in the other cases.

A client starts `engmem mcp` once and keeps that process. After `uv tool upgrade engmem` the
package on disk is new, and the server answering the client is still the old one until the
client restarts. The `mcp command` probe runs the configured command afresh, so it reports the
package, never the running process. Calling that "updated" would be the claim AC-26.4 forbids.

Every `telemetry.jsonl` and `cost.jsonl` row records the `engmem_version` that wrote it (owner
decision, 2026-10-15). An absolute `--store` or a `--workspace` resolved through
the registry identifies the server's store. If it differs from a CLI store
selected by `--store` or a workspace, doctor reports the mismatch and skips both
logs. Check the client profile and restart the server to apply a changed selection.
For legacy CLI selections such as the saved store, doctor reads the server's
store even when the two differ. Only a direct entry without a pin whose `env`
cannot change the selection, or the ChatGPT bridge, whose entry engmem does not
hold, lets doctor assume the server uses the CLI store. The report states that assumption.

Doctor takes the newest row across both logs whose `channel` is `mcp`.
- that row came from this version: `ok`, naming the time;
- it came from another version, or predates the field: `unverified`, with the restart to do,
  one search through the client, and doctor again;
- there is none: `unverified`, with the same steps.

It is never an error. An old row proves only that an old server ran at that time, not that one
runs now: a client restarted since has made no call yet. The rows do not say which client made
them. An `ok` confirms only the logged version at that time. The client and build remain
unknown. The runtime check reads only these two logs' rows. A line it
cannot parse, a log it cannot read, and a row whose `ts` is not a timestamp with a zone, as the
writers format it, are skipped: a string that merely sorts last must not become the newest row
forever. Anyone who can write the store can write these rows, so the time and version doctor
prints from them are escaped (`output._escape_controls`): a line break in a version cannot forge
an `error:` line for the walkthrough gate that reads doctor's output by prefix.

## Accepted limits (owner, 2026-10-08)

These are accepted as documented above: a store outside Codex's `writable_roots` is a warning,
not `unverified`. Only MCP commands of the shape `install` writes are run. The store root is not
write-probed. Codex profiles and an MCP entry's own `env` or launcher are not resolved.

## Sandboxes: a host result is not a guarantee (AC-06.5)

Every check runs in the shell doctor was started from. A client that runs commands in its own
sandbox may be refused what this shell was allowed. So no client ever gets an `ok` for access
from inside it. Each run ends with an `unverified: sandbox:` line naming the client and the
store. ChatGPT has no sandbox line; it gets the two bridge lines below.

Codex has a sandbox config engmem can read, so doctor reads it. The top-level `sandbox_mode`
and `[sandbox_workspace_write] writable_roots` come from `$CODEX_HOME/config.toml`, through the
same `parse_toml` install uses. `danger-full-access` is `unverified`. `read-only` is a warning:
shell writes are refused. Otherwise, a store at or under one of the `writable_roots` is
`unverified`: allowed by config, not tested from inside. A store outside them is a warning,
because shell `engmem` commands cannot write drafts, saves or telemetry there under
workspace-write. The action is the one `install` already prints: add the store to
`writable_roots`, or approve each write. Codex profiles are not resolved, and the workspace
Codex starts in is not known here. A store inside that workspace is writable without
`writable_roots`, and the warning names that exception.

## ChatGPT: the bridge (US-19)

ChatGPT reaches the store through a bridge, and engmem cannot see who that bridge lets in. So
`--agent chatgpt` ends with two `unverified` lines and never an `ok` (`_bridge_findings`):

- `tunnel` names the one supported bridge, OpenAI's Secure MCP Tunnel, and says its access
  check is OpenAI's and was not verified by engmem. It also reports what this shell can see:
  the `tunnel-client` path on PATH (not run; doctor runs no network tool), or that it is not on
  PATH. The profile records its own `--mcp-command` and `--store`, and engmem does not read it,
  so whether ChatGPT uses the tunnel at all is not claimed. Where the profile lives and what it
  looks like is `tunnel-client`'s own, so parsing it would be guessing at a format engmem does
  not own.
- `public bridge` says engmem cannot see whether one is in use and that such a bridge is not
  protected: `--read-only` only refuses writes, and whoever holds the URL reads documents,
  titles and search snippets (AC-19.4). A process scan for `ngrok` or `supergateway` would see
  only this machine and only now, and an empty result would read as a clean bill.

Both texts are `install`'s (`contracts/install.md`, "ChatGPT: which bridge, and what it
protects"), so the two commands say the same thing.

## Paths a config cannot hold

A JSON or TOML string can carry a NUL byte (`\u0000`); a path cannot. On POSIX
`os.path.realpath` raises `ValueError` on one, and without a check such a `--store` in an MCP
entry, or such a `writable_roots` entry, ended doctor (and `engmem store show`) with a traceback
and lost every line after it. On Windows the non-strict `realpath` returns the path unchanged
instead of raising (gh-106242), so a check that waits for the exception never fires there: the
store read as a plain mismatch and the raw NUL reached the terminal. So the check looks for the
byte in the string, before any `realpath`, on every platform. `mcp_clients.wiring_verdict` returns
`WiringVerdict.INVALID` for that store, shared by both commands, and `_real` returns None for
such a root. Doctor reports it as an error, because the server cannot start with it;
`store show` prints it as a `mismatch:` line, so `store set` shows it too. An unusable
`writable_roots` entry is a sandbox warning. Every such line names the config file and shows
the value quoted, so the NUL byte never reaches the terminal raw.

## What doctor does not do

It fixes nothing. Every action is printed for the user to run (US-17 owns any guided
walkthrough). The default agent check writes one probe file and removes it. It creates no directory, rewrites no
config, saves no store choice and moves no document. It reads the configs, the templates, the
instructions file and the rows of `telemetry.jsonl` and `cost.jsonl`. It lists
`sessions/` and loads documents to report incomplete loads.
`tests/install/test_doctor.py` compares byte snapshots of the whole sandbox, configs and store
included, before and after a run.

## Local copies on POSIX

Doctor checks permission bits on the lexical cache directory and its JSON
and temporary files, plus the telemetry, cost and feedback logs. Group or
other access triggers a warning. The check reports neither cache entry names
nor contents and never changes permissions.
