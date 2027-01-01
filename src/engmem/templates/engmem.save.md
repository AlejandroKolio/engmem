---
description: Finish an engmem task — save what was learned as a complete session document
---

# /engmem.save — finish a task

Omit credentials before preview.
On `sensitive input` (including `check unavailable`), stop that write.
Never echo or retry the rejected input. Never save it by hand.
Report only the refusal. Use `<placeholder>` in a corrected draft.

<!-- engmem-branch: research -->
Finish the draft `/engmem` started (`sessions/<id>.md`, `status: draft`). Reuse the text
sent to `engmem draft create` or `engmem_create_draft` and the returned `version`. For a
short record use `/engmem.save.quick`.

**Read the clock first.** With a shell, read the current UTC time before anything else:
`date -u +%Y-%m-%dT%H:%M:%SZ` in a POSIX shell, `(Get-Date).ToUniversalTime().ToString('o')`
in PowerShell. Keep the value for `capture_minutes`. Without a shell, leave `capture_minutes` blank.

<!-- engmem-branch: end -->
<!-- engmem-branch: daily -->
Daily has no draft: skip Pre-reg, Reuse Log (16), Search Trace, navigation misses
and cost fields, and ask no usefulness question. For brevity use `/engmem.save.quick`.

<!-- engmem-branch: end -->
Run `engmem capture show` before sending text and before each write.
Without a shell, ask the user to run it in the task directory and paste only `store-key`.
Never replace the original key on retry or resume. If lost, stop. If none was set,
show the key, require explicit destination confirmation, then pin it.
Match CLI to the pinned key. For MCP, call live `engmem_runtime_info` with a
fresh nonce. Verify its echo and match `store_key` too. Pass that key as
`expected_store_key`.
On mismatch, store refusal or unavailable checks, stop with no fallback.

<!-- engmem-branch: daily -->
## Daily short path: one replacement

Only if one new decision replaces one active document that holds only that decision.
For several decisions or any doubt follow steps 1–4 in full.

1. Show the old `<id>@<version>` (step 3) and its decision, then the new decision, its reason
   and source. Ask “Does this replace <id>@<version>?” Without an explicit yes, write nothing.
2. Fill step 1's front matter without review and add `supersedes`. Body: `## Decision Log`
   (`- Decision:`, `- Reason:`, `- Source:`) and `## Future LLM Context (cold-start primer)`,
   2–4 lines. Add no other section.
3. That yes and `<id>@<version>` are step 3's confirmation and version.
   Go to step 4 for a separate yes. Every edit needs a new preview.

<!-- engmem-branch: end -->
## 1. Front-matter draft (one interactive round, not field-by-field)

Draft all fields from the diff and conversation:

`id`, `title`, `date`, `task_date`, `status`, `superseded_by`, `backfilled`, `tags`,
`entities`, `related`, `covers_files`, `verified_at`, `capture_minutes`, `author`,
`repos`, `branch`, `pr`, `mode`

Clear inherited `verified_at` and omit `verified_at_commit`. For each repo, add a SHA to
`verified_at` only if evidence shows every recorded decision there was checked at that
exact commit. HEAD alone or a later clean tree is insufficient.
Keep verified commit A if HEAD moves to B or unrelated files change.
For local-only or uncertain checks, or without a shell or checkout, omit that SHA.
Keep `repos` and `covers_files`. For each omitted SHA, explain why in the first two primer lines.
Leave the map blank if no repo qualifies. Example for a proven commit:
`verified_at: {platform-core: <sha>}`.

<!-- engmem-branch: research -->
Copy `mode`, and `baseline_unavailable` when the draft has it, from the draft unchanged. Never
add, edit or drop them, even if the user has switched mode since: they record how this session
started. A draft without `mode` stays without one.
Research only: with a shell, `git -C <its checkout> rev-parse HEAD` gives each repo's candidate.

<!-- engmem-branch: end -->
<!-- engmem-branch: daily -->
Daily mode: leave out `capture_minutes`; `mode: daily`; `id` is `<YYYYMMDD>-<slug>` in lowercase
letters, digits, hyphens; `date`, `task_date` are today; `related` lists the ids (before
`@`) of the prior documents this work used.
With a shell, run `git rev-parse --show-toplevel --git-dir HEAD --abbrev-ref HEAD; git config user.name`
once for the checkout (directory name in `repos`), candidate SHA, branch and author.

<!-- engmem-branch: end -->
Never guess:

- `related` — ids without `.md`.
- `covers_files` — decision paths from the top-level directory (`git ls-files`).
  Use a list for one repo. For several use `covers_files: {orders: [a.go], shop: [b.go]}`.
- `author` — `git config user.name`, optionally `user.email`. Blank if unknown.
- `repos` — e.g. `[platform-core]`. Spell each as its directory name, every time (`engmem search --repo`).
  List several only if `covers_files` spans them. For `…/orders/.git/worktrees/…` use `orders`.
- `branch` — `git rev-parse --abbrev-ref HEAD`. Blank if detached or without a shell.
- `pr` — number (`#482`) or URL. Blank if no PR exists yet.

Show the full YAML once. Ask for `y` or edits. Apply edits.

<!-- engmem-branch: research -->
## 2. Body sections — the numbered seventeen, plus engmem's own two

Write every section below in this order, with the numbered heading exactly as shown
(`## 8. Decision Log`, not `## Decision Log`).

<!-- engmem-branch: end -->
<!-- engmem-branch: daily -->
## 2. Daily body sections

<!-- engmem-branch: end -->
For an empty section, keep its heading and say why in one line. Never invent content.
<!-- engmem-branch: research -->
A **hub or census document** (a survey such as a glossary or status board) often has
no decisions or lessons.

<!-- engmem-branch: end -->
Read the diff, history and ticket. Name unavailable sources. Ask about gaps.

<!-- engmem-branch: research -->
**Tag every factual claim.** `[Verified]` — read in the code, history or ticket, or confirmed
by the user. `[Assumed]` — an inference; say what it rests on. `[Open]` — a real gap. Never
upgrade `[Assumed]` to `[Verified]` to read better. Verify assumptions.

**Explain WHY, not only HOW**: for each non-obvious choice, name the problem it solves and what
the alternative would have cost. **Define every domain term before using it in a flow.**

**Diagrams in ASCII** — boxes and arrows, matching the prose. **Concrete over abstract** —
real scenarios with real values (`request id req-4471`, not "a request"). **Write in plain
technical English, following ASD-STE100 principles: one idea per sentence; sentences of 20
words or fewer; active voice; one term for one concept, used the same way throughout. No
filler and no marketing tone.**

<!-- engmem-branch: end -->
<!-- engmem-branch: daily -->
**Tag factual claims** `[Verified]` (from code, history, ticket or user), `[Assumed]` (state
basis) or `[Open]`. Verify assumptions. Never upgrade a tag.

**Explain why**: the problem each choice solves and what the alternative would have cost.
Define domain terms first. Use ASCII diagrams and real values. Write ASD-STE100 English:
one idea per sentence, 20 words at most, active voice, one term per concept. No filler.

Daily: Write every section below but 16, which is research mode's, in this order, numbered as shown.

<!-- engmem-branch: end -->
1. **`## 1. Executive Summary`** — 2–4 sentences on what happened. Write after the Decision Log.
2. **`## 2. Business Context`** — define each domain term, its purpose, owner and location.
3. **`## 3. End-to-End Business Flow`** — trace one request or job end to end with an ASCII
   diagram and real values at each hop (`widgetId: WGT-4471` reaches `WidgetCacheController`).
4. **`## 4. Functional Requirements`** — the acceptance-relevant behaviour contract, each item
   tagged `[Verified]` / `[Assumed]` / `[Open]`.
5. **`## 5. Acceptance Criteria Analysis`** — each criterion this work was judged against,
   tagged `[Verified]` / `[Open]` against what was built.
6. **`## 6. System Architecture`** — the shape of the *system* this work touched (components,
   call path, an ASCII diagram), not of the *change*.
7. **`## 7. Code Implementation`** — per changed class or unit: purpose, methods, rules it
   enforces, dependencies, and the risks of touching it. Do not paste it wholesale.
8. **`## 8. Decision Log`** — per decision: the options considered, why each rejected one lost,
   and why the chosen one won. A log with no rejected alternative is usually incomplete. With
   no decisions (a hub or census document), write the single line
   `No decisions recorded — <why>.`; never fabricate one.
9. **`## 9. Production Considerations`** — what shows only once deployed: error handling, edge
   cases, monitoring, logging, the rollback path. Do not skip it lightly: a later search may
   need it.
10. **`## 10. Testing Knowledge`** — what was tested, how, and what to re-run before trusting
    this area. Tag anything not exercised `[Assumed]`.
11. **`## 11. Lessons Learned`** — pitfalls actually hit. If none, say so (`None hit.`); never
    leave it blank. Write each pitfall as one lesson in this shape:

    ```
    - Tried: <what was done, one sentence ending with a full stop>
      Failed because: <the cause, not the symptom>
      Fixed by: <what made it work>
      Files: <paths as git ls-files prints them, comma-separated>
    ```

    Nothing precedes the first bullet in the section: search shows its first sentence. `Tried:`
    is always filled; a `Failed because:`, `Fixed by:` or `Files:` the session cannot state
    keeps its label and reads `not stated in the available material.`, in place of `[Open]`.
    `Files:` is not copied into `covers_files`.
12. **`## 12. Knowledge Graph`** — `Entity → Related Entity → Purpose` rows, consistent with
    the front matter's `entities:` and `related:`.
13. **`## 13. Future LLM Context (cold-start primer)`** — 5–10 lines a cold-starting agent can
    act on (2–3 for a hub or census document). `engmem search` shows its first two lines as
    the result preview: without them the document is invisible there.
14. **`## 14. Search Keywords`** — terms and synonyms a future search might use that `tags` and
    `entities` do not already cover verbatim.
15. **`## 15. One-Page Cheat Sheet`** — the densest paragraph, for a reader who opens one section.
<!-- engmem-branch: research -->
16. **`## 16. Reuse Log`** — see the rules below.
<!-- engmem-branch: end -->
17. **`## 17. Status at a Glance`** — short table or bullets: what is done, deployed, open, and
    blocked on whom. It records the work's *state*, which is what most likely changed since.

<!-- engmem-branch: daily -->
Daily step 2 ends here.

<!-- engmem-branch: end -->
<!-- engmem-branch: research -->
Plus engmem's own two sections, in every save:

- **`## Pre-reg`** — first, before the numbered sections. Carry it over **unedited** from the
  draft, if it has one; never rewrite it with hindsight. Skip it otherwise:
  a daily draft has none, and none is written now.
- **`## Search Trace`** — last: `shell`, `paste` or `miss`, alone on its own line. The audit
  reads only that exact line; `- shell` or `Trace: shell` counts as no trace. With a shell, run
  `engmem cost summary --session <id>`: a `search responses` count above 0 means `shell`, or
  `paste` if the user pasted the output. Otherwise write the value you still know, else
  `not stated in the available material.`

  ```
  ## Search Trace

  shell
  ```

### Reuse Log rules

Start from what this session found. With a shell, run `engmem feedback summary --session <id>`
before writing the Reuse Log: every find marked `[read]` and every id on its
`read, not surfaced:` line either gets a row below or is left out on purpose. Through MCP only,
the `cite as` lines you kept are the list. If completing the draft warns that the Reuse Log says
none while this session read documents, tell the user, and do not edit the published file.

One row per prior document that **actually influenced** this work:

| prior-doc | taken | impact | classification |
|---|---|---|---|

- `prior-doc` is `<id>@<version>`, copied exactly from the `cite as (Reuse Log prior-doc):`
  line of the response the quote came from: the `engmem read` result's when you quote a read,
  the search result's when you quote the search. The id is the front-matter `id`, else the
  filename **stem**; a `.md` suffix does not resolve. Never compute or guess a version: the
  quote is checked against engmem's copy of that version. If no search showed you the
  document, write the bare id; the row is then checked against the current text as legacy.
- `taken` names a concrete artifact (a class, contract, decision, or pitfall) **and** a direct
  quote from that document, in double quotes. A row without a quote is invalid — do not write
  one. The quote is **verbatim**: never paraphrased, tidied, or reconstructed from memory; an
  approximate quote reads as a fabricated one. Completion checks every quote and returns
  refusals and warnings; read them, each one names the defect and the row. A warning comes
  after publishing, so tell the user and do not edit the published file.
- `classification` is one of `reuse`, `anti-reuse`, `harmful` — exactly that spelling,
  lower case, nothing else in the cell.
- `engmem draft complete` and `engmem_complete_draft` refuse the whole document when any row
  has no quoted span, a classification outside those three, or a `prior-doc` version that is
  not one a search showed, when the table's columns are not in the order above, or when the
  section has neither a row nor `Prior docs used: none.`. Correct reported defects and repeat
  the preview and approval before retrying.
- A valid row:

  | prior-doc | taken | impact | classification |
  |---|---|---|---|
  | 20260101-widget-cache@3f9a0c1b2d4e5f60 | `CacheWarmer` ordering: "CacheWarmer must run before WidgetCache accepts traffic" | kept the warm-up step in the rollout plan | reuse |
- `anti-reuse`: the document was quoted, and the work chose to deliberately go the other way
  because of it. The test is whether the work followed the prior document or went against it:
  adopting a rejection the document records is `reuse`; doing what it rejected is
  `anti-reuse`. Under `harmful` the document misled the author; under `anti-reuse` the outcome
  is better for having read it.
- Never estimate time saved in a row; the human judges it at review. Never list a related
  document that was not opened and used.
- If nothing was reused, the entire section is exactly the sentence
  `Prior docs used: none.` — never leave it blank, never omit it.
- **Before writing a row, check the cited document's `status`.** If it is `superseded`,
  ask the user: *"you cited <id>, which was superseded by <successor>. Did you rely on the
  stale document rather than its successor?"* Record their answer in the row's `impact`
  cell. Such a row is a finding, not invalid. Classify it `harmful` if the stale content led
  somewhere the successor would not have.

<!-- engmem-branch: end -->
## 3. Supersede check

Review scoped entity hits or a manual ID@version. Ask which relation applies
(replaces, complements, unrelated). Only for replacement, confirm the exact
`supersedes: "<old-id>@<version>"` in YAML. Do not edit the earlier document.
<!-- engmem-branch: research -->
Use the version of the earlier document this document was built on.
In research mode use its `<id>@<version>` row in your Reuse Log.
<!-- engmem-branch: end -->
<!-- engmem-branch: daily -->
Use, in daily mode, the `<version>` the `cite as` line you kept gives.
<!-- engmem-branch: end -->
Do not read the earlier document again to get a newer version. Only if you have no such
version, read it now with `engmem_read` or `engmem read` and check it really is replaced.
Stop on stale versions. For stale supersede, the refusal carries its current text and version.
Review and reconfirm, then call again with that version only if this document still replaces it.

## 4. Close out

Keep step 1's `verified_at` entries only if still proven for all final decisions in that repo.
Add no new SHA. Set `status: active` and include step 3’s `supersedes` if confirmed.
<!-- engmem-branch: research -->
Research only. Add optional fields from steps 5 and 6 now. Set `capture_minutes` last.
Before preview, read the UTC time again with the same command. Write the whole minutes
between the two readings. Without both readings, leave it blank. Never estimate from `date`.
<!-- engmem-branch: end -->

Earlier answers do not authorize publication. Show the entire final document and ask
“Publish this exact document?” On refusal or ambiguity, stop without writing.
Require an explicit yes before any write. After any change, including on retry,
show it again and ask again.

<!-- engmem-branch: daily -->
Daily mode prefers MCP. Never write `sessions/<id>.md` yourself.

1. For front matter alone with `status: draft` and any `supersedes`, call `engmem_create_draft`
   (`id`, `content`, `expected_store_key`) or pipe to `engmem draft create <id>`.
   If the id is taken or the draft's `supersedes` is stale, use a new id and repeat
   both questions.
2. For the whole document, call `engmem_complete_draft`
   (`id`, `content`, `expected_store_key`, returned version as `expected_version`)
   or pipe to `engmem draft complete <id> --expected-version <version>`.

Pipe with a quoted delimiter absent from the text. POSIX: `<<'EOF'` … `EOF`.
PowerShell: `$OutputEncoding = [System.Text.UTF8Encoding]::new($false)`, then
`@'` … `'@ |` the command. If complete fails after create, the draft stays.
Step 2 with the same store key finishes it later.

**Other failures only.** Fix correctable errors. If blocked, publish nothing, say why
and keep the text in your reply. Write by hand only on explicit request in the store on
line one of `engmem store show`. Disclose skipped checks.
Without a shell or if resolution fails, never write by hand.
Daily goes to **Finish the replacement**.

<!-- engmem-branch: end -->
<!-- engmem-branch: research -->
Research mode completes the existing draft through engmem.

  - If available, call the `engmem_complete_draft` MCP tool with `id`, `expected_store_key`,
    the document as `content` and the version create gave as `expected_version`.
    Prefer it to the shell when you have both.
  - Otherwise, pipe it with a quoted delimiter absent from the document.
    In POSIX use `engmem draft complete <id> --expected-version <the version create gave> <<'EOF'` … `EOF`.
    In PowerShell, preserve UTF-8 with `$OutputEncoding = [System.Text.UTF8Encoding]::new($false)`,
    then `@'` … `'@ | engmem draft complete <id> --expected-version <version>`.
    Do not write `sessions/<id>.md` yourself.
  - Both require `status: draft` on disk and `status: active` in the proposed document.
    If the draft changed, read the returned draft and version. Incorporate changes
    under step 1's evidence rule. Repeat the preview and obtain a fresh yes before
    retrying with that version. Never retry without reading what changed.
    If you no longer have the version, pass an empty `expected_version` (or
    `--expected-version ""`). The refusal returns the current draft and version.
  - **Other failures only.** If blocked or neither channel works, tell the user why the
    document was not saved. Keep the text in your reply. The draft stays out of search.
    Only if the user explicitly asks, write `sessions/<id>.md` by hand. Say it was saved
    outside engmem's checks (version, Reuse Log, lock). Use line one of `engmem store show`.
    Without a shell or if resolution fails, never write by hand. Never infer a workspace from
    `$ENGMEM_HOME`, `~/.config/engmem/store` or `~/Developer/engmem`.

<!-- engmem-branch: end -->
### Finish the replacement

Only after successful publication and the user's confirmation in step 3, call
`engmem_mark_superseded` with `expected_store_key`, `id=<old-id>`, `superseded_by=<id>`
and `expected_version=<version>` from step 3, or run
`engmem supersede <old-id> --by <id> --expected-version <version>`.
On refusal tell the user the new document is published and this call left the old one unchanged.
After interruption check `engmem doctor --integrity`. Confirm and retry only the missing step,
never create a third record. For an empty draft re-enter the body and reconfirm.

<!-- engmem-branch: daily -->
Daily ends here.

<!-- engmem-branch: end -->
<!-- engmem-branch: research -->
### Usefulness feedback (optional)

After the document is written, ask the user once, naming the documents this session's
searches showed: *"did any of these help, not apply, or do harm?"* `engmem feedback summary
--session <id>` lists them. For each document the user assesses, record exactly what they said:

- With a shell: `engmem feedback record <id> <doc-id> helped|not-applicable|harmful`, adding
  `--decision "<the decision it changed>"` and `--source "<commit, PR or review>"` when the
  user names them.
- Through MCP: call `engmem_record_feedback` with `session_id`, `doc_id`, `assessment`, and
  `decision` / `source` when given.

The assessment is the user's: never record your own judgement, never fill in a document the
user did not assess, and record nothing if the user does not answer. This changes nothing in
the Reuse Log.

## 5. Navigation misses — the other half of the retrieval instrument

If you used a store document that `engmem search` did **not** surface (found by grep, by
memory, or through `related` of a document the search never showed), record it as optional
front matter, one entry per document.
Omit the entry on `logging skipped`, including `check unavailable`.

```yaml
navigation_miss:
  - doc: <id of the document the search failed to surface>
    query: <the exact query that should have found it and did not>
```

Both fields are required in an entry: the query shows what kind of miss it was. Omit the
field if nothing like this happened. Never write an empty entry or invent one.

## 6. Cost of this session

Optional fields. With a shell, take the first two from `engmem cost summary --session <id>`;
without one, omit them. Write the last two only if you still have `/engmem`'s number: omit a
lost one, never reconstruct it.

```yaml
baseline_tokens:   # research mode: the sum of the tokens on the lines under `baseline call`
context_bytes:     # the bytes its `total:` line shows
answer_steps:      # tool calls needed after the search to reach the answer
answer_tokens:     # only if the runtime really reports it
```

Never present the gap between the Pre-reg and the final plan as proof that memory helped: the
Reuse Log is the evidence. Never present the cost of this task *without* memory as measured:
nobody ran it.
<!-- engmem-branch: end -->
