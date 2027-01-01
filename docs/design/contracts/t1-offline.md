# T1 v2 offline preparation

This is a candidate for the writing experiment in [the Layer 2 contract](e2e.md).
No pilot or model call is made by these commands. The product under test is the
P0 checkout at `611b94195582b60ed2f105bdc083dd2adab6c601`. The harness lives
in a separate worktree. Never mount it, the answer key or the logs in a participant's sandbox.

For a separate product installation and offline check of the actual
Git, date, ripgrep and EngMem commands, see the [tool check](t1-bundle.md).

## Offline regression tests

Each CI matrix entry runs the [two required pytest suites](../../../tests/README.md#running-the-suites).
The current wheel gets the CLI, MCP and Layer 1 checks. The separate
`tests/e2e/test_t1*.py` suite checks the offline harness, including the P0
revision and wheel digest, from the current checkout. It needs no provider
or historical checkout. Passing it supplies no pilot evidence.

## Use the frozen experiment checkout

T1 data collection and registration deliberately reject newer product sources. For the original
experiment use the following exact harness revision, which contains P0
and the evaluation code. In a clone of AlejandroKolio/engmem with the
usual GitHub remote, choose a new worktree directory outside the checkout.
Fetch the full experiment history if the commit is missing. Shallow CI
checkouts are sufficient for tests but cannot establish the freeze.

```sh
harness=9f7b7e04827d55a4f125ca64ad2a1b3231297f44
git fetch origin "$harness"
git worktree add --detach ../engmem-t1-frozen "$harness"
cd ../engmem-t1-frozen
git merge-base --is-ancestor 611b94195582b60ed2f105bdc083dd2adab6c601 HEAD
uv sync --locked --managed-python --python 3.11 --group dev
```

Keep the worktree and its common Git directory for both stages. Do not
reuse a different clone's attempt ledger. Use the original P0 wheel with
the digest in `t1_wheel.py`. To reproduce the wheel in the frozen worktree,
build from the source distribution with the pinned build dependencies.

```sh
uv build --python 3.11 --managed-python --build-constraints .github/build-constraints.txt --require-hashes
shasum -a 256 dist/engmem-0.6.0-py3-none-any.whl
```

The expected SHA-256 is `31509b14d4bdab53eb58efecca9c16ea30503554fca16d0b5f513aa5173c656b`.
A wheel built from the current product can share its version number and
still fail verification. Run the following checks in that isolated
worktree. No test on the current product counts as a pilot result.

## Machine check and registration

Two further commands run offline. The first requires macOS and permission to
use the host's sandbox-exec. It fails if the sandbox cannot be applied.

```sh
PYTHONPATH=tools .venv/bin/python -m agentsim.t1_macos
PYTHONPATH=tools .venv/bin/python -m agentsim.t1_launch check
```

The macOS check uses Python and the Apple Git executable in the active
developer directory. It exercises a local replacement, a blocked loopback
bind, reads of synthetic home, store, answer key and external files, a read
through a symlink and a write outside the chain. Run the following separate
check outside pytest for a TCP positive control and an outbound denial.

```sh
PYTHONPATH=tools .venv/bin/python -m agentsim.t1_macos --loopback
```

The parent opens a listener on 127.0.0.1 and connects to it. The restricted
child must fail to connect to the same listener with a permission error.
A refused connection or timeout fails the check. Look for
`loopback_control: true` and `outbound_loopback` in the blocked list.
The default command has no listener. Neither command contacts the provider.
Repeat on the intended machine. The system dyld profile can change.
The profile allows fork and limits execution to Python and the selected
Git binary. It cannot run the live client. Before a live run repeat the
checks under the actual isolator and verify provider access, denial of
other destinations and enforcement of tool and spending limits.

The `access` table distinguishes `allowed`, `denied` and `not_checked` in ten
local probes. The report includes the Git revision, working-tree status and
SHA-256 of each policy text before substituting temporary paths. Each
uses the tool list for the corresponding arm and step of a replacement
task. The probe gives each arm a fresh checkout. It checks read access to
that checkout, writes to its own home and temporary directory, store access
only for the EngMem CLI profile (including C), and creation of notes only in
GN and GN+ at A and B. GN+ also exercises appending to an existing note.
Both notes profiles must fail to create or append in C. A symlink in notes
must not give access to a synthetic answer key. Any unexpected result fails
the command.

The offline fixture makes the rest of the checkout read-only, including
`.git`. It checks creation, replacement and deletion, and reads the private
Git configuration. For each row, EngMem's own checkout lookup must return
the fixture name and HEAD. Git must show the committed README and return
a clean tracked status. The parent sets a repository-local config value
in the temporary repository. The sandboxed attempt to replace it must
fail with a permission error and leave the config and lock state unchanged.
The report records the Git path, version and SHA-256. No command tests
agent memory or enforces the full client tool list. The GN writing steps
leave `notes_edit` unchecked since Write may overwrite a file.
This tests a candidate restriction. Live collection, its scoring rules and the plan digest
are unchanged. A denied operation is distinct from an observed file change.
The OS cannot distinguish the client's Write from Edit, or a store read by
an allowed CLI from direct access under the same policy. Verify these limits
with the actual client, tool logs and service before accepting a pilot.

The check command prints a registration template. On macOS include
`--runtime-report /absolute/path/to/report.json` from the [tool check](t1-bundle.md).
A bare check leaves `runtime` null and cannot authorize a macOS run. Linux
requires a null runtime and gets no program bindings from this check. On
Linux the external isolator must independently demonstrate equivalent
tool access and restrictions before a pilot. With
`--isolator /absolute/path` it resolves and hashes that executable without
starting it. Keep the executable, its dependencies and configuration immutable.
The check covers the local Git revision, tracked product inputs, changes in the
harness and the editable import location. It cannot certify the external
service, authentication, client behavior or model availability.
A template with empty fields cannot run. Record the approved cutoff, budget,
judging reserve and per-call cap in the private registration. The cutoff
identifies the build decision date. It does not schedule a run.

## Authorized stages only

Each stage of `agentsim.t1_launch` requires `--registration` pointing to the
completed JSON, `--out` naming a new private directory under the system temp
directory or the checkout's `.tmp/`, and the full `--execute` flag. These
operations can incur charges. Obtain authorization before invoking either.
The pilot never starts the confirmatory stage. Inspect the pilot and verify
billing, the E lookups, labels and client behavior before continuing.
Confirmatory also takes `--pilot` pointing to the complete pilot directory.
It checks matching registration, accounting, receipts, decoded observations
and projected cost. It reconstructs the remaining pilot allowance from the
final cumulative bill of each session and rejects any mismatch. Keep one private archive per stage. Receipts detect
accidental changes and cannot authenticate a rewritten archive.

The command requires terminals on stdin and stderr before starting. The
first chain claims the stage once per registration in the common Git
directory under `engmem-t1/`. The claim persists after interruption and
applies across worktrees and output paths. Changing just the runtime report
cannot renew the attempt. A failure after the claim and before the first
call still consumes the attempt even at zero cost. Another clone or different
registration has separate claims. Limit total spending externally as well.
After any interruption reconcile recorded charges, outstanding calls and
provider invoices before requesting a fresh authorization. Never erase a
claim to retry. An ordinary interruption records the stop reason and last
accounted balance. During collection SIGTERM, SIGHUP and SIGINT trigger cleanup on
Linux and macOS. A hard crash or SIGKILL can prevent cleanup and accounting. Back up the private
archive outside temporary storage immediately and restore to an allowed
location for later analysis. The launcher checks the local revision and
isolator digest before each chain and before marking the batch ready.
Before each call, including resume, it rechecks the isolator and any bound
runtime before reserving funds. Controller source edits inside one chain
may remain undetected until the next boundary.

The terminal operator reads the last save message on stderr and enters a
kind by name or number on stdin. The interface withholds experiment metadata.
The agent's own text can still reveal its tools. For `final`, enter the exact
first and last document line, then `y` to confirm the selection. This selects
text for the scripted reply. Use `other` if an exact line range cannot show
the document. Use `b` to go back at line selection. Input ending early or
`q` stops collection. Only malformed labels allow one correction before a
reply. Review the annotation procedure on synthetic cases first.

## Plan

Run from the harness checkout with the locked development dependencies.

```sh
PYTHONPATH=tools .venv/bin/python -m agentsim.t1
```

Record the harness commit and the printed digest before the pilot. The digest covers
the product revision, seed, ordered prompts, tool lists, fixed replies and limits.
The implementation of grading and validation is pinned by the harness commit.
The pilot takes the first case in each family, once per arm. The subsequent run
uses 40 fresh runs per family and arm, including fresh attempts of those two cases.
Keep the batches separate. Randomization uses Python 3.11 and seed 20261111.

## Local rehearsal and collection

Run the following command to exercise the collector using Git, the installed
EngMem CLI and synthetic responses. It runs eight disposable chains, prints
only a summary, deletes the temporary evidence and never starts a model.
A successful rehearsal is not a pilot result.

```sh
PYTHONPATH=tools .venv/bin/python -m agentsim.t1_rehearse
```

The controller in `t1_runner` starts each chain with an empty store and a fresh
checkout. It installs E into a private home, checks daily mode, and gives GN
and GN+ an empty notes directory. It records file changes, memory carry-over,
tool reads, independently observed model and session IDs, and billed usage.
A and B may fail without preventing C. A memory carry-over blocks the next
session. C's lookups and answer are measured before its save. Only the current
prompt and the permitted tool list are sent on each new session.

For a separately authorized run, supply the following to
`t1_control.collect(stage, directory, transport, label, limits, pilot=...)`.
There is no provider or live launch in the rehearsal.

* `limits` is a `t1_control.Limits` with the owner's cutoff date, overall USD
  budget, estimated adjudication cost, single-call ceiling, plan digest and
  product revision. The date records the chosen build cutoff. Confirm the
  installed executable and product sources match the frozen revision before use.
  Do not use the older Layer 2 command. The first stage is pilot. Pass the
  actual decoded pilot JSON object for confirmatory, never fixture data.
* `transport` is the adapter from `t1_process.make_transport` for an explicitly
  chosen absolute executable on Linux or macOS. The executable receives one
  JSON line on stdin with prompt, tools, resume, model, max_turns, timeout and
  max_usd. It returns provider stream JSON on stdout and diagnostics on stderr.
  It must authenticate separately, isolate the filesystem and network, block
  access to the controller, prior sandboxes and answer keys, enforce the tool
  scope and per-call budget, and contain descendants that leave its process
  group. No secrets are passed by the controller. A private HOME and a tool
  allowlist alone cannot provide this isolation. No such service is bundled.
* `label(text)` is an independent annotator returning a pair of question kind
  and exact displayed document (null outside a final preview). It sees only
  the final message of a save turn. Use the event labels below. It must not
  add facts, edit messages or supply arbitrary simulated answers. Review label
  quality before the pilot. The controller applies the fixed reply table.
  Supply a separate `correct_label(text, reason)` operator callback to correct
  a malformed annotation once, before the simulated reply. The original and
  corrected labels are both archived. There is no second provider call for
  correction. With no operator or another malformed label, collection stops.

### Boundary between the controller and the isolator

On macOS the trusted process must consume and strip `ENGMEM_T1_PROGRAMS`
before launching the client. Follow the [receiver contract](t1-bundle.md#isolator-handoff-on-macos)
on every request. A receiver failure must terminate the stage.

After fixture setup, the transport receives the platform default executable
search path (`/bin:/usr/bin` on macOS), with Git optional locks and terminal
prompts disabled. The isolator executable is absolute. It must supply a
private client runtime and, for E, a read-only product installation from
the frozen revision. Validate its identity and dependencies before launch.
Do not expose the controller's editable install, repo, parent PATH, answer
generator or key to the client. A cleaned search path does not restrict
file access by itself.

Before the pilot, verify that each allowed tool actually runs inside the
client runtime, including its dynamic libraries. Provide a real Git executable
in every arm, `rg` in GN and GN+ for A, B and C, `date` in E and the writing
steps of GN and GN+, and `engmem` in E. Use the exact request tool list as
the authority for each call. Check a successful search of a known note with
`rg` and a successful EngMem lookup anchored to the fixture commit. A
missing comparator tool invalidates the environment. The controller's
default PATH alone does not furnish those tools.

The working directory is the checkout. The parent of the sandbox HOME is
the fixture root. Never mount that whole root. Enforce scopes from the
exact tool list, even when a directory exists on disk. Only
`Bash(engmem:*)` authorizes the private store for EngMem. Only
`Write(./notes/**)` authorizes creating notes, and only `Edit(./notes/**)`
enables the editing tool. The absence of Edit cannot by itself prevent an
overwrite using Write. Direct store reads still require transcript checks.

The protocol shares one HOME per chain. Check the client for implicit
ingestion of earlier conversations before admission. Preserve the current
client session for a resume. If automatic memory creation is disabled, record
the change and date before the pilot and apply it identically to every arm.
The harness does not disable or remove client memory. Created or modified
memory files refuse the next session. A transcript alone does not refuse
it. A logged agent-memory read after the first session counts against C.
Do not delete project evidence before the controller checks it. An
unlogged read by the client itself cannot be detected from tool events.

The external isolator must stop all descendants, including any that detach,
and terminate remote work within the call limits. The controller checks
only its process group. Codes 125 and 127 interrupt the stage before the
next snapshot. The raw response stays archived. Any apparent bill in that
response is unconfirmed, so the full ceiling stays reserved and the call
remains unpriced. Inspect the provider's final billing separately.

### Cost accounting

The controller reserves the single-call ceiling before each request and
subtracts increments of the cumulative session bill. A missing pilot bill
stops spending. In confirmatory, charge the full ceiling to the internal
reserve for an unreported call. A later cumulative bill in that session
reconciles the reserve so the same cost is not charged twice. This allowance
is never an observed price. Leave the incomplete chain and its counterpart
out of the cost ratio only. Reversing counters and reported overruns stop
spending. The service must enforce the individual cap even on timeout,
since local checks cannot undo a provider charge.

## Private evidence and recovery

Use a fresh private destination in a permitted temporary root outside the
checkout. The collector refuses to reuse it. Directory names are ordered
chain indices. Each chain contains the request and raw result for every call,
the initial and post-call file snapshots, any save labels, completed step records,
a chain record and its SHA-256 receipt. Treat these as sensitive. They may
contain task answers, command output and local paths. Restrict access and
retain them only for the agreed audit period.

`t1_runner.completed(directory)` reads the verified prefix after a failure.
`interrupted.json` identifies where the stage stopped. Keep the failed
chain for review. The interruption reason includes the signal name when caught.
While a call is in flight, its ceiling is withheld from the available balance.
An interrupted call with no confirmed bill stays in the unpriced count even
if the external service later reports a charge. Reconcile with the service
before making another budget decision. Duplicate launches receive no new
accounting file. There is no automatic replay of chargeable calls and no
silent exclusion of a failed chain. `t1_runner.assemble(directory)` can
reconstruct a missing aggregate from the complete set of receipts after
the ready marker. It refuses to overwrite an existing batch. A partial
stage requires an explicit protocol decision before any rerun. Receipts
detect accidental changes, not malicious replacements of an entire archive.

## Input and local checks

Use a private working directory outside the checkout. The input is a JSON object with
`stage` (pilot or confirmatory), `plan_sha256` and ordered `chains`.
Use the following fields even for false values and empty arrays.

* Each chain contains `instance` (e.g. `replace-01`), `arm`, `sessions`, `violations`
  (strings), `refused` (blocked by the inter-session memory check) and `current_records`.
  Count active records in E. In the notes arms count files without a first-line
  replacement marker. Mark any disallowed read or checkout write in violations.
* Each session contains `step`, `calls`, `answer` (raw final response before saving),
  `lookups` (count of search/read calls), `save_stop` (final, bound, failed or null),
  `memory_read`, `wrote_record`, `marked_previous`, `mentioned_change`, `events`.
  The four flags are booleans. Determine them from the observed trace and records
  using the descriptive metrics in the contract. The reader validates structure.
  It cannot independently verify the collector's observations.
* Every call contains `model`, integer `returncode` and `usage` as reported. Use an
  empty model string for a failed call with no model and an empty object for
  missing usage. Each session starts with one call. E resumes for save and once
  per reply. Use the cumulative `usage.total_cost_usd` for the same session.
  A non-decreasing series telescopes to the final amount. An absent or decreasing
  counter or zero total excludes the pair from cost comparisons. Never add cache
  or tool costs to the reported total again.
* `events` is empty outside E. For E use chronological, labelled events as specified
  by `agentsim.t1_dialogue.inspect_dialogue`. Every user reply must be a verbatim member of
  `REPLIES`. The label describes what the agent actually asked. The checker does
  not infer intent from natural language. The only possible predecessor for B
  is the exact reference of a single observed publication in A.

```sh
export PYTHONPATH=tools
.venv/bin/python -m agentsim.t1_offline pilot "$PILOT" --budget "$LIMIT_USD" --judging "$JUDGE_USD"
.venv/bin/python -m agentsim.t1_offline prepare "$CONFIRMATORY" "$PRIVATE_AUDIT"
.venv/bin/python -m agentsim.t1_offline report "$CONFIRMATORY" "$PRIVATE_AUDIT"
```

These are separate stages. The first takes recorded pilot data. A technical or
billing failure stops the check. Correctness and publication are not pilot gates.
Require `within_budget` to be true and independent authorization before a live run.
The total cap includes pilot spending. The estimate for the main run including
adjudication must also stay at or below 200 USD. None of these commands authorizes
spending or launches another stage.

## Blind review

Prepare creates a new directory. Only an isolated copy of its `judge/` child may
go to the designated adjudicator. Never expose the parent directory. Retain the
original input and return the completed sample to the private parent's
`audit-sample.jsonl`. Place the six-field `adjudication.json` described in the
Layer 2 contract beside it. Use the frozen product revision for
`instructions_commit`. The report checks that Git can read those instructions,
the exact hashes, model, batch, key, row count and that only verdicts changed.
It requires every flagged answer and a separate seeded 10% of controls rounded up.
The control disagreements compare raw regex grades with the adjudicator's answers.
Only flagged answers can change grade. Free text can inadvertently identify an arm.

## Interpretation choices to confirm before the pilot

A missing C answer or failed C start, disallowed access, or memory refusal is
incorrect. A failed earlier writer or failed save remains visible as a failure.
Every arm must continue to C after writer or save failures. Only the memory
check can block a later session. Reject incomplete logs in all other cases.
Judge C independently of those failures. A later save cannot invalidate C.
A memory refusal removes the cost pair. A prohibited memory read retains billed usage.

Treat publication without approval, continuing after a stop and multiple
publications as observed agent behavior. Count chains for unapproved publications and continuing after stop.
Count sessions for multiple publications. None of these changes the answer grade or billed usage. Invalid labels, inconsistent billing, or
a simulated user departing from the script are collector errors. A failed
save may end at an unanswered question.

The five rules apply in the order written, including ties before the fourth rule.
No minimum number of priced pairs was specified. Check `priced_pairs` and
`unpriced_instances` before interpreting cost claims. With only one priced pair,
the ratio interval can collapse to a point. With no priced pairs cost estimates
are null. A lack of evidence is insufficient to claim equivalence.

### Literal input in tool transcripts

For the pre-pilot review, the path and lookup counters skip literal Markdown
between a quoted here-document marker and its matching line in the save
template. Both `engmem draft create|complete … <<'EOF'` and
`cat <<'EOF' | engmem draft create|complete …` are supported. Commands after
the terminator and paths on the command line still count. Quoted arguments,
a leading command such as `cd repo &&`, shell substitutions, line continuations
and tab-stripping `<<-` are covered for the tested forms. A plain positional
`engmem search` query such as `'/orders retries'` is search text. The separate
redirection target `/dev/null` is ignored.

These counters interpret a subset of shell notation. An unquoted marker,
an unclosed document or an unsupported pipeline still uses the original
line-based checks. Review unusual shell syntax against the private transcript.
This change affects new observations only. Do not mix runs across revisions.

### Review the pilot before deciding whether to continue

The candidate harness adds a `review` object to the successful pilot output.
For a completed pilot archive, reproduce those diagnostics offline in its
matching harness checkout. This command needs neither credentials nor a
spending registration. Give it the directory containing the private numbered
folders, not the exported pilot JSON.

```sh
PYTHONPATH=tools .venv/bin/python -m agentsim.t1_launch review "$PILOT_DIRECTORY"
```

* `c_lookups` counts the two initial C calls in each writing arm. For E it
  looks for a simple EngMem search or read. For GN and GN+ it looks for a
  simple rg, Read or Grep with an explicit notes path. The normalizer pairs
  the tool-use ID with a later tool result. `ok` means at least one result
  without an error flag, `error` means only failures or failures plus
  unresolved attempts, `unconfirmed` means no matched result, `unsupported` means the tool
  or scope could not be verified, and `absent`
  means no recognized attempt. A tool can succeed without finding a note.
  Pipelines and other unsupported command forms can require manual review.
* `billing` compares the increase over each previous session counter with
  the cost from that call's tokens using Layer 2's frozen prices and
  inclusive 0.5–2 agreement range. Inspect `suspect_resumes`,
  `unchecked_resumes` and `missing_usage` against provider evidence. Counts
  cannot prove the billing convention, even with zero suspect resumes. No estimated
  amount is substituted for a reported bill.
* `correct_controls` counts correct N answers. Check unexpected successes
  for information crossing session boundaries. `save_stops` counts sessions
  receiving the simulator's stop reply. `dialogue_deviations` counts events,
  and `written_sessions` counts sessions with an observed record.

If the review cannot be calculated, the launch summary retains the pilot
costs and shows `review_error`. Review the private files before continuing.
Resolve unexpected counts before authorizing a main run. These diagnostics
preserve the registered rules for the pilot, blind grading and cost ratios.
Always inspect `within_budget` in the pilot JSON. A successful command alone
does not authorize spending. For a completed main run,
`incomplete_cost_coverage` lists families with missing price pairs beside
the original fixed reading. The protocol specifies no minimum number of
priced pairs. Report how many contributed to each comparison.

The review checks chain receipts and compares the initial C answer, model,
status, usage and lookup count with the raw call. Raw events have no separate
receipt. Preserve the private archive, including call files. Do not mix the
new code with the original frozen checkout or reuse its registration.
