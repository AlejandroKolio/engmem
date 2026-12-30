# T1 v2 offline preparation

This is a candidate for the writing experiment in [the Layer 2 contract](e2e.md).
No pilot or model call is made by these commands. The product under test is the
P0 checkout at `611b94195582b60ed2f105bdc083dd2adab6c601`. The harness lives
in a separate worktree. Never mount it, the answer key or the logs in a participant's sandbox.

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

The external collector must start each chain with an empty store and a fresh checkout,
enforce the sandbox, inspect actual file changes between sessions, and capture the
tool trace and client bills. It must not expose any other step's prompt. Use
`agentsim.t1.plan(stage)` on the controller and pass only `run.prompt(step)` and
`run.tools(step)` for that session. An allowlist alone is insufficient isolation.
The collector and live launch are outside this offline tool. Do not use the older
Layer 2 live command to run this design.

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
publications as observed agent behavior. Count affected chains separately from
the answer grade and billed usage. Invalid labels, inconsistent billing, or
a simulated user departing from the script are collector errors. A failed
save may end at an unanswered question.

The five rules apply in the order written, including ties before the fourth rule.
No minimum number of priced pairs was specified. Check `priced_pairs` and
`unpriced_instances` before interpreting cost claims. With only one priced pair,
the ratio interval can collapse to a point. With no priced pairs cost estimates
are null. A lack of evidence is insufficient to claim equivalence.
