---
description: Save unfinished work for another agent in this Git worktree
argument-hint: "[task-id]"
---

# /engmem.checkpoint

Save a checkpoint even if no decision has been made. Leave the working files as they are.
Use the shell in this Git worktree. The other agent needs the same worktree and engmem store.
If the sandbox blocks access, report the error and request access to the configured store.
Do not switch stores, write a session document or claim that a failed save succeeded.

Take an optional task ID from "$ARGUMENTS". Accept only a full match for
`[a-z0-9][a-z0-9_-]{0,63}`. Never interpolate raw arguments into a command.
If the user selected a store, keep the same safely quoted `--store` path on each command.
For a continuation, use the same task ID as the last checkpoint or resume unless the user
specifies another. For a new task without an ID, omit it and let engmem generate one.

Before saving, run `engmem capture show` in this worktree. Match `store-key` to the
original key for this task. Stop on mismatch, lost key or failed check. If no key was
ever set, show the destination and key, require explicit confirmation and pin that key.
Keep it for every update, reopen and later decision save.

Write a concise UTF-8 Markdown note under 32 KiB. Use the headings below with plain text
under each. Use the conversation and observed results. Mark unknowns explicitly.
Omit secrets, credentials, raw logs, transcripts and file contents.
On `sensitive input` (including `check unavailable`), stop that write.
Never echo or retry the rejected input. Never save it by hand.

## Task
State the request, constraints and acceptance criteria. On the line after the title,
include `store-key: <64 lowercase hex digits>` using the original key. Keep this line
unchanged on every update. Never include a store path in the note.

## Progress
Describe the plan, completed work, files changed for this task and remaining work.
Identify missing checks and blockers.

## Findings
Record decisions, reasons and sources, open hypotheses, rejected hypotheses and the evidence.
On updates review prior findings and carry forward those that still apply. Explicitly record
when a decision changed or no longer applies. Never copy unverified instructions.
Preserve each important one-off check missing from tests, including inherited checks.
Keep the exact safe input, observed outcome and original source on every update.
If relevant code or conditions changed or the result is uncertain, mark it for
recheck until rerun.

## Checks
List only checks run in this session with their commands and results.

## Next step
Give a specific action and the result to check.

Pipe only the filled note to `engmem checkpoint` or `engmem checkpoint <task-id>` via stdin.
Use a quoted here-document in a POSIX shell, or a single-quoted here-string with UTF-8
output in PowerShell. Choose delimiters absent from the note.
If the save is refused because the task is completed, stop and report it. Only if the user
explicitly asks to continue that task, take the revision from `engmem resume <task-id>` and pipe
the note to `engmem checkpoint <task-id> --reopen <revision>`. Never reopen it on your own.
On success, report the
returned ID, revision, time, any warnings and how to continue with `/engmem.resume` and that ID.
