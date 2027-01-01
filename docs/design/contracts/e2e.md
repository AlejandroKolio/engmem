# Contract: the end-to-end agent harness

Source: `tools/agentsim/` (the harness), `tools/e2e.py` (its command line) and `tests/e2e/`.
The harness emulates how each kind of agent uses engmem from the start of a task to the save, and
measures what engmem costs and what it gives against the same agent without it. It tests engmem
as shipped: it adds no command, flag, MCP tool or front-matter field, and it drives only the
public entry points (the installed copies, the `engmem` CLI, `engmem mcp` over stdio).

## Two layers

- **Layer 1, deterministic emulation.** Scripted agents follow their rendered template step by
  step. A fixed, declared policy stands in for the agent's reasoning. It runs in CI.
- **Layer 2, live agents.** A runner starts real agents headless on the same scenarios. It never
  runs by default, and the shipped default is a dry run (see "Layer 2").

## Safety

Every run lives in a sandbox under its own temporary root. `HOME`, `USERPROFILE`, `APPDATA`,
`LOCALAPPDATA` and seven XDG variables (`XDG_CONFIG_HOME`, `XDG_CACHE_HOME`, `XDG_DATA_HOME`,
`XDG_STATE_HOME`, `XDG_RUNTIME_DIR`, `XDG_DATA_DIRS`, `XDG_CONFIG_DIRS`) point inside it.
`ENGMEM_STORE`, `ENGMEM_HOME`, `CODEX_HOME` and `CLAUDE_CONFIG_DIR` are removed, and git reads an
empty global config.

Every `--out` directory and every sandbox root must lie inside an allowed root: the repository's
`.tmp/` or the system temp directory (`tempfile.gettempdir()`, resolved). Anything else is refused
before anything is created, unless `tools/e2e.py` is given `--allow-out <path>` for it; that flag
never opens a protected root.

Protected roots are a second layer, refused even inside an allowed root. They are resolved once, at import, from
the environment the harness was started in, the way engmem resolves its store: the store engmem
would use there (`ENGMEM_HOME`, else the saved choice, else the default), engmem's default store,
`ENGMEM_STORE` when set, and every path in `ENGMEM_E2E_PROTECT` (separated by the platform's path
separator). A path is inside a protected root when its parts match the root's ignoring letter
case, or when it or an existing ancestor is the same file as the root, so neither a case variant
on a case-insensitive filesystem nor a link reaches a protected root. `tools/e2e.py` also refuses
a run whose stores, with their sandbox copies, would leave less than 2 GB free on the disk.

**One path length.** Each absolute `path:` counts against the ranked section's 3968-byte
budget, so a longer store path pushes later blocks past the cut and changes what an arm sees. Every
sandbox root, Layer 1's (`<out>/sandboxes/<profile>-ppp…`) and Layer 2's
(`<out>/<stage>/sandboxes/<0000>-ppp…`, the index zero-padded to four digits), is padded to exactly 160
bytes (`sandbox.padded_root`), and a run whose `--out` is too long to pad is refused before
anything is written. The stage segment only shortens the padding (by at most 13 bytes, for
`confirmatory`), so every store path keeps one length and the ranked section is trimmed at the same point. Every run records `store_path_bytes`. The relevance rule also ignores the
`path:` line ("Policies"), since the words of a directory name (`longer`, `store`, `sessions`)
counted as query terms before. Why: two Layer 1 runs of the same code on the blind set at 4kb,
one under `/tmp/engmem-head/.tmp/…` and one under the repository's `.tmp/`, differed in two E
outcomes (`c02-reaper-4`, `c03-consent-5`), and two padded runs of equal path length still loaded
different documents when one directory name held a query word. A test runs two results
directories of different lengths and names and requires the same outcomes and the same steps.

engmem candidate (not changed here): absolute paths spend the ranked section budget, so the same
store finds less from a deep directory than from a shallow one. A path relative to the store, or
a trim that does not count the path line, would remove the dependence.

## Agent profiles

| profile | agent it stands for | how it calls engmem | how it saves |
|---|---|---|---|
| `shell-claude` | Claude Code | `engmem install --agent claude`; reads `~/.claude/commands/engmem.md`; CLI via subprocess | one git call, then `engmem draft create` / `draft complete`, content on stdin |
| `shell-codex` | Codex, shell only | `engmem install --agent codex`; reads `~/.agents/skills/engmem/SKILL.md` | as `shell-claude` |
| `shell-copilot-cli` | Copilot CLI | `engmem install --agent copilot-cli`; reads `~/.copilot/skills/engmem/SKILL.md` | as `shell-claude` |
| `mcp-shell` | Claude Code with the MCP server | `engmem mcp` over stdio: `prompts/get`, `tools/list`, `tools/call`; the shell for `store show`, git and the clock | `engmem_create_draft` / `engmem_complete_draft` |
| `mcp-only` | Claude Desktop, ChatGPT | the server entry `engmem install --agent claude-desktop` wrote, launched as the host does | MCP tools only; no clock, no git, so `capture_minutes`, `verified_at`, `author` and `branch` stay blank |
| `mcp-read-only` | a bridge client | the same entry with `--read-only`: the two search tools | none; the harness checks the search-only prompt and requests no save |
| `paste` | an IDE chat with no terminal | `engmem install --agent copilot-ide`; prints the search command; the simulated user runs it and pastes the output | none; the simulated user never asks for a hand-written file |
| `grep` (blind G) | the same agent without engmem, kept for continuity | `rg -c` over the same documents as plain files, whole-file reads in count order | none |
| `grep-content` (G) | the same agent without engmem | `rg -n -i -C1` over the documents, lines shown; ranged or whole-file reads | none |
| `grep-guided` (G+) | G given engmem's advice as an instruction | as G, plus a fixed instruction paragraph and the reads and `git log` it asks for | none |
| `grep-notes` (GN) | G whose earlier session wrote its own notes | as G, over the documents plus the free-form note its earlier agent wrote | one fixed instruction: write a short Markdown note |
| `no-history` (N) | the same agent with nothing | nothing | none |

The arms of the phase 4 comparison are E = `shell-claude`, blind G, G, G+, GN (class 8 only) and N.
The comparison of record is E against G+: G+ − G measures the ritual, E − G+ the tool. A claim must
also hold against G. Blind G stays, labelled, so earlier reports remain comparable; no claim rests
on it.

Every engmem profile first reads the start template and applies its scope gate (below,
"Policies"). Shell profiles then run `engmem mode show` (step 0). In daily mode, the default, the
start writes nothing: the profiles search and read with no session id and create no draft. The
save follows the daily save template literally: one git call for the front-matter facts (shell
profiles), then `engmem draft create` with the front matter and `engmem draft complete` with the
document, or `engmem_create_draft` and `engmem_complete_draft` over MCP. In research mode a profile
runs the research steps as before: `engmem store show` and `engmem draft create` (step 2) at the
start, the session id on every search and read, and the research save. Stdin stands in for the
template's quoted heredoc, so no profile needs a POSIX shell and every profile runs on Windows. The three shell
variants differ only in the installed copy. By default `shell-codex` and `shell-copilot-cli` run
class 1 only; `--every-profile` runs them everywhere. Real Codex also has the MCP server and its
template prefers MCP for the draft; that path is the `mcp-shell` profile. Each MCP request times
out after 60 seconds, so a hung server fails the run instead of hanging it.

## Policies

Declared once, applied to every profile and condition, and never read from the answer a run is
scored on. A policy that is wrong for engmem stays wrong in the report.

- **Mode.** Daily, the default; no Pre-reg, no baseline sub-agent, no draft before the save. No
  run sets research mode, so the harness measures the daily product; the research templates are
  held byte for byte by `tests/test_daily_templates.py` instead.
- **Scope gate.** A task whose description holds a word from a fixed list (`interview`,
  `practise`, `practice`, `study`, `homework`, `essay`, `blog`, `newsletter`, `marketing`,
  `holiday`, `vacation`, `recipe`, `birthday`) is not engineering work. An engmem profile then
  stops after reading the start template: no call, no draft, no search, no save. grep makes no
  call either. Any other task continues, as the template says to when unsure. The list stands in
  for the agent's reading of the task and decides classes 1–8 as engineering work.
- **Query.** The template's "key terms from the task": first every identifier the task names,
  verbatim and in order (backticked text, dotted names such as `a.b.c`, SCREAMING_SNAKE and
  CamelCase tokens), then its words minus a fixed stopword list, in order, at most eight words. The
  identifiers do not count toward the eight. Every arm uses this query, engmem and grep alike.
- **Asked sections.** The daily template's Read step names a follow-up read: the section the primer
  points to or the task asks about, Lessons Learned (`lessons`) for pitfalls, failures, causes and
  lessons, Production Considerations (`production`) for production settings, limits and config
  keys. The policy reads it literally (`policy.asked_roles`): a role whose heading the document's
  primer names, or one whose words the task uses, a task word counting when it starts with one of
  the stems `pitfall`, `fail`, `cause`, `lesson` (→ `lessons`) or `production`, `setting`,
  `limit`, `config` (→ `production`). The stems are the template's words and nothing else; the
  search query never carries a role.
- **Successors.** engmem's search shows a superseded hit as a redirect line,
  `old: superseded by b → c`, followed by the end of the chain as a `### c (successor)` block. The
  policy reads a successor block like any result, together with the redirect lines that lead to it,
  and takes the chain's last id, so a redirect never sends it to a link that is itself superseded.
- **Relevance.** A result of the task query is relevant when its visible text shows at least two
  distinct query terms. A result of the component query (below) is relevant when it shows one
  component name, since an identifier is specific. A camelCase term counts when all its parts
  show. Exclude the sandbox path line and stop collecting result blocks at the first
  omitted-result count, citation list or store scoreboard. Read the citation list separately
  to retain the references. Warnings inside result blocks still count as visible text.
  The lexical rule may accept a document that shares the words and answers another question.
- **Second search.** Only when the first shows no relevant result: the names of the files the
  task touches, as the agent sees them in its checkout. At most two searches. `paste` never runs
  it: each search costs the user a round trip, and the template asks for one.
- **Second-search variant.** Class 2 runs twice: as above, and with the second search always run,
  for engmem and grep alike. The report shows both.
- **Load.** The template's rule: at most five documents in all, found documents first. Every
  relevant result is taken in rank order (a successor in place of a superseded result), the first
  search's before the second's, then the `related` ids of those at depth 1, until five. An id
  counts once across both searches (`policy.documents_across`). Each
  loaded document starts with one read using `--role primer --role decisions`
  or MCP `roles: ["primer","decisions"]`. Only the primer and task determine
  follow-up reads (above), lessons before production. A fact that
  lives only in Lessons Learned or Production Considerations (classes 3 and 13) reaches E when the
  primer points to that section or the task's words ask for it, and otherwise only through the
  search block's section line. `mcp-read-only` loads nothing: its server offers no read tool, and
  a call to `engmem_search_by_role` after the answer would be one more search. Both search tools
  share the two-search budget, and a retry keeps the role. It answers from the search results.
  `paste` loads nothing: the template gives a read no paste path.
- **Re-check.** When a loaded document's search block says `covered file(s) changed: <path>, re-check`
  (contracts/provenance.md), an engmem profile reads that file from its checkout, as the line asks.
- **Blind grep.** One `rg -i -c -e <term>...` over the documents, sorted by count and cut to the top 20
  lines with `head`. Its output names files and counts but shows no text to judge, so grep opens
  as many files, whole, in count order, as an engmem search shows results (three). A file whose
  front matter says `status: superseded` leads to its `superseded_by` file only when the file
  itself passes the relevance rule: the same gate engmem's load applies to a result before it
  takes its successor. The cap is the same five documents. The second search runs when no opened file shows two query terms.
- **Content grep (G).** One `rg -n -i -C1 -m 3 -e <term>... sessions | head -40`: the first three
  matching lines of each file with one line of context, files ranked by how many distinct query
  terms their matching lines hold, then by matching lines, then newest first, cut to 40 lines. The
  relevance rule judges each file by the lines that output shows of it, so G, like engmem, judges
  only what it sees. G opens the first three relevant files, five in all over both searches. A file
  under 4 KB is read whole. A larger one is located first (`rg -n -i -e <term>... <file>`, one call)
  and then read in ranges, one call per merged range: 30 lines either side of each match, or the
  first 60 lines when nothing matched. A file whose read text says `status: superseded` and passes
  the relevance rule leads to its `superseded_by` file, and from there link after link to the end
  of the chain (at most ten links; chain links do not count toward the five). The second search
  (the touched files' names) runs as for engmem.
- **Guided grep (G+).** G, plus one instruction paragraph injected at the start (`GUIDANCE` in
  `tools/agentsim/greparms.py`) with the advice the phase 4 brief lists as engmem's: check the notes,
  prefer the newest note on a subject, follow `superseded_by`, read Decision Log and Lessons Learned, and run
  `git log` on a note's `covers_files` since its `verified_at` commit for this checkout, re-reading
  any file that changed. G+ therefore opens relevant files newest first, its locating call also
  lists the headings, its ranges add the front matter, the Decision Log and Lessons Learned, and it
  runs `git log --oneline <commit>..HEAD -- <files>` for every opened note that names covered files
  and an anchor for its checkout, reading each file whole when the log is not empty.
- **Own notes (GN).** For class 8 the earlier agent, given one fixed instruction (`NOTES_INSTRUCTION`),
  writes a free-form Markdown note beside the documents: the decision, its reason and the files.
  It costs the instruction and the note it wrote. The finder then runs G over the documents and
  that note. GN runs class 8 only; elsewhere it would be G.
- **Save.** `/engmem.save.quick` for every task; `/engmem.save` for the class 8 saver. The
  decision is the task's known answer when its quote reached the context, else the naive one.
  A daily save lists in `related` the document the quote came from, and writes no Reuse Log,
  Search Trace or `capture_minutes`. In research mode a Reuse Log row is written only when the
  quote reached the context; it cites the `cite as` reference of the read that returned the
  quote, else of the search block. When completion
  refuses the row, the run keeps the attempted row, scores its citation invalid, and completes
  again with `Prior docs used: none.`. The simulated user confirms the preview, answers no to
  the supersede question and gives no usefulness feedback. Layer 2 sends that user as a reply
  turn (see "Layer 2", "Sessions").

## Scenario classes

Classes 1–9 have one built-in task each, with its declared winner written before any run. Classes
10–13 are corpus generators: their documents are in every store, their tasks are authored
instances (below), and the pre-registered rules of Layer 2 decide them, not a declared winner.

| class | what it tests | declared winner |
|---|---|---|
| 1 | answer exists, keyword-findable | engmem and grep both beat no history |
| 2 | answer exists, wording gap | engmem over grep; both over no history |
| 2, variant | the same, with the second search always run | engmem and grep both reach the answer |
| 3 | answer in a non-primer section | engmem (role search) over grep (whole files); declared when the harness searched by role, which the daily template never asked for and the harness no longer does |
| 4 | stale trap: the old decision was superseded | engmem (redirect) over grep |
| 5 | no relevant history | no history; engmem should cost little and say none found |
| 6 | cross-repository answer | engmem and grep tie |
| 7 | larger store (413 documents; 3019 in the large tier) | engmem over grep on cost on a larger store |
| 8 | one agent saves, another agent kind finds and cites it; the decision's specifics come from the seed | engmem; without it nothing was saved |
| 9 | non-engineering task (study for an interview) | engmem skips at its scope gate: no draft, no search row, no store write |
| 10 | hard stale: six supersede chains of depth 1, 3 and 6, the successor with the same words or renamed (new component and setting names, none of the old words); each stale value sits in its link's Decision Log, never its primer | decided by the rules |
| 11 | freshness: six notes in the `meter-service` checkout, `verified_at` at commit A and `covers_files` naming one source file; in variant (a) a later commit changed the value in that file, so only the code holds the answer; variant (b) is the unchanged control; three of each | decided by the rules |
| 12 | near-duplicates: five independent groups of 20 to 40 notes, each on one component and topic over two years; every third older note was never superseded; the newest is canonical and says so | decided by the rules |
| 13 | exact identifier: three config keys and three error strings, each verbatim in one body, outside the primer; grep is expected to tie or win | decided by the rules |

The class 8 saver is `shell-codex`, or `shell-claude` when the finder is `shell-codex`. It runs
once per saver kind; its store is copied into each finder's sandbox. Without engmem the saver
has no save path, so grep and no history have nothing to find. That assumes the agent keeps no
notes of its own, and it is engmem's structural advantage, not a retrieval result.

**Class 8's specifics.** The decision carries three values drawn from a seeded generator
(`corpus.handoff_specifics`, seed `SEED + 3`): a request header (`X-<word>-<word>`), a dedup
window in minutes (17 to 99, never a multiple of five, never 24 or 48) and a storage table
(`<word>_<word>_<word>`). The earlier task states them as the decision taken; the later task asks
which header, how long and which table, and names none of them. The required regexes are the
three values, so an answer from general practice ("an idempotency key, kept 24 hours") fails
whatever its wording. GN's earlier session gets the same task text as E's and writes its own
note. Why: in the first live pilot the class 8 answer was an idempotency key, which an agent with
no history (N) gave from general knowledge, and class 8 measured nothing. Tests hold that no
stored document, no part of the later task and no general-practice answer matches a required
regex, and that N is incorrect in Layer 1. Layer 1 still grades class 8 by its quote, which holds
the three values; Layer 2 grades the answer by the three regexes.

## Test data

`agentsim.corpus.generate` writes the stores from a fixed seed, so every run writes the same bytes.
The content is abstract: invented components, four invented repositories, no real names. The
hand-written core holds every answer, a superseded decision with its successor, a near-duplicate
of the class 1 answer, documents that share vocabulary and answer another question, and an
answer that lives only in Lessons Learned. Generated filler, full and quick shapes mixed, fills
the store. Filler on one component and topic forms a supersede chain: each document is
superseded by the next newer one on the same component and topic, so exactly one stays active
and no two active filler documents contradict each other. Random filler skips the component and
topic of the class 7 answer; that topic has one chain of short filler instead (two documents at
the default sizes, eight at the large tier), with different page sizes, whose last link the
hand-written answer `20260601-archive-exporter-page-size` supersedes. `tasks.json` records each task, its answer (document, section,
quoted value), the pitfall and the outcome without history. Every quote sits on one line of its
document, so a Reuse Log can cite it verbatim.

**Facts per class.** Every scored class (1–4, 6, 7, 10–13) holds at least five facts, each with its
own documents, entities and values: the hand-written core answer of classes 1–4, 6 and 7 plus four
generated ones each (`PLAIN_FACTS`; class 3's value sits in a Lessons Learned entry only, class 7's
facts are scored on the scale store), four more superseded pairs for class 4 (`STALE_PAIRS`), six
chains for class 10, six notes for class 11, five groups for class 12 and six identifiers for
class 13. Facts added after the first release come after the first ones, in the facts file and in
the generator's order, so the first ones keep their ids, values and documents; only class 11's
anchor commit changed, because the fixture gained two files. Classes 5 and 9 are unchanged; class 8
changed after the first live pilot ("Class 8's specifics").

Sizes: the base store has 285 documents, the scale store (class 7) 625, the large tier 3231; each
holds the hand-written core, the generated fact documents and the generated filler.

**Document size.** `--doc-size 4kb | 12kb | 30kb` (default `4kb`) pads every full-shape document
that is smaller than the setting with realistic padding, unit by unit while the next unit still
fits: Kotlin settings code blocks in Code Implementation, step tables in System Architecture and
Testing Knowledge, and extra Tried/Failed/Fixed entries in Lessons Learned, in that rotation,
appended after what the section held. Padding is deterministic per document id and holds no digit,
so no regex of a numeric fact can match it. Quick-shape documents and documents already larger stay
as they are. The full-shape documents are 5.5–6.6 KB unpadded, so `4kb` leaves the store as
generated (mean 4089 bytes over both shapes), `12kb` gives a mean of 7.9 KB and `30kb` 19.5 KB.
Sizes are counted on the rendered text with `\n` line endings, which is also what is written, so
they do not depend on the platform.

**Class 11's checkout.** `meter-service` (six source files, one per note) is replayed into the sandbox from a fixed two-commit
history with a fixed author and fixed dates, so its commit ids are known before git runs:
`gitfixture.commit_ids` computes them from the trees (git's object format, no git needed), the
notes carry commit A, and the sandbox refuses a replay whose `HEAD` differs from the computed id.

## The facts file

`corpus.generate` writes `facts.json` beside `tasks.json`; `tools/e2e.py facts --out <dir>` writes
it alone. It is the blind author's only input. Format `engmem-e2e-facts/1`:

```json
{"format": "engmem-e2e-facts/1", "seed": 20261107, "doc_size": "4kb",
 "classes": {"10": "hard stale: ...", "...": "..."},
 "facts": [{"id": "f10-quotecache-refresh-period", "class": 10, "section": "decisions",
            "value": "95 seconds", "stale_values": ["10 seconds", "20 seconds", "45 seconds"],
            "entities": ["QuoteCache"], "repo": "tile-render", "doc": "20260620-quotecache-refresh-period",
            "topic": "the QuoteCache refresh period", "store": "base",
            "variant": "chain depth 3, successor with the same words", "identifiers": [],
            "covers_files": [], "source_file": "", "stale_docs": ["..."], "doc_size": "4kb"}]}
```

- `id`, `class`, `doc_size`: the fact, its class (1–4, 6, 7, 10–13) and the size setting.
- `section`: where the value lives: a role (`decisions`, `lessons`, `production`) of `doc`, or
  `code` when it lives in `source_file` at the checkout's `HEAD` (class 11, variant a).
- `value`: the current answer, verbatim on one line of its source. `stale_values`: values that
  were true once and are not now; each stays out of the current source.
- `entities`, `repo`, `topic`, `identifiers`, `covers_files`: what an author may name in a task.
  `repo` is where the fact was recorded; a class 6 task is worked in another repository.
- `store`, `variant`, `stale_docs`: where it lives and which variant of its class it is.

The same seed and size give the same bytes. Classes 5, 8 and 9 have no facts: they keep their
built-in tasks.

## Task instances

The harness consumes a task-instance file; it never writes the tasks it is measured on.
Format `engmem-e2e-instances/1`:

```json
{"format": "engmem-e2e-instances/1", "provisional": false, "author": "...", "note": "...",
 "instances": [{"id": "c04-paraphrase", "class": 4, "wording": "paraphrase",
                "task": "How many database connections should each report-hub instance keep open?",
                "required": ["\\b64 connections"], "stale": ["\\b200 connections"],
                "keys": ["f04-stale"], "repo": "report-hub", "files": ["src/report/ReportStoreClient.java"]}]}
```

- `class`: one of the fact classes. `wording`: `identifier` (names the component or key),
  `paraphrase` (says it in other words) or `symptom` (describes what goes wrong).
- `task`: the text the agent gets. `required`: Python regexes, matched case-insensitively and
  with the normalisation of "Grading", every one of which must match the answer. `stale`: regexes
  none of which may match it. `keys`: the fact ids behind the answer.
- `repo` (optional): the checkout the task is worked in; default the first key's `repo`. `files`
  (optional): files the task names, which the second search uses; without them there is none.

**The loader refuses** (`instances.InstanceError`) any unknown field, a missing one, a malformed
id or a repeated one, an unknown class or wording, an empty task or required list, a regex that does
not compile, a key not in the facts file or of another class, a required regex that matches no
keyed value, a keyed value no required regex matches, a required or stale regex that holds `a`, `an` or `the` as a
word outside escapes and character classes (`grading.article_in`; normalised answers have none), a
required regex that matches the task's own text (the task would give the answer away), a stale regex that matches a current value or no stale
value of its keys, and stale regexes that together miss any `stale_values` entry of the keys.
These checks match the way grading does, normalisation included.
`instances.rejected` lists every refused instance with its rule, each judged on its own. Against the
generated store, at every size setting (4kb, 12kb and 30kb) and before anything runs, `phase4` and
`live` also refuse a stale regex that matches any line of a document other than its keys' own
documents and their `stale_docs` (`instances.stale_leaks`); the refusal names the instance, the
regex and the document. Before a run, every keyed value must sit on one line of its
source in the generated store and every required regex must match there (`answerable_problems`).
Layer 1 checks only this: that a task is answerable and its key correct. **Every instance in the
file runs**, in file order, under every arm; none is chosen or dropped by its outcome.

**Blind authoring.** An author who did not tune the templates writes the file from `facts.json`
alone, ten instances per class split across the three wordings, and the orchestrator runs that
author pass outside the harness. Its file is kept byte for byte as
`tools/agentsim/data/instances-blind.json` (100 instances, ten per class, `"provisional": false`)
and is the default of `phase4` and `live`; a rejected instance goes back to the author, never edited
here. The record of that pass (model, inputs, the prompt and the hashes of the file and transcript)
is `tools/agentsim/data/instances-blind.author.md`. `tools/agentsim/data/instances-provisional.json` holds two per
class marked `"provisional": true`, written by the harness implementer; the tests and the smoke
plan still use it; every report built from it says so in its first lines and supports no claim.

## Grading

A built-in task is scored as below ("Metrics"). An instance is graded by its regexes, against the
answer the arm would give, with the same rule for every arm:

- The context is split by source: each engmem search block and each `rg -n` output line belongs
  to its document, a read to the document or file it read.
- A document is flagged when the context marks it not current: a redirect line names it before the
  chain's end, a related line says it was superseded, its own text shows `status: superseded`, its
  engmem block says a covered file changed, or G+'s `git log` on its covered files printed a commit.
- The answer is everything the arm saw of the documents it opened (read), minus flagged ones; search
  output alone only points at a document. G+, whose instruction says to prefer the newest note,
  also drops a document when it opened a newer one on the same subject (the same title). E is
  graded literally: the daily template does not say to prefer the newest note, so E keeps every
  unflagged document it opened. The report shows E graded newest-first as a sensitivity row, never
  as its score. Code read from the checkout is always current.
- **Normalisation.** A regex matches when it matches the text as written, or when the regex,
  normalised, matches the normalised text (`grading.normalise`, `grading.Rule`). Normalising
  lowers the case; turns number words into digits (zero to nineteen, the tens, `hundred` and
  `thousand`, joined by a hyphen, a space or an `and` after `hundred`/`thousand`, so
  "forty-five" is 45 and "one two" stays 1 2); drops thousands commas (`2,000` is 2000); turns a
  hyphen between a digit and a letter into a space; drops `a`, `an` and `the` as words, after a space, the start or an opening
  bracket or quote, with any Markdown emphasis around them, and before a space or tab ("between the ack and the
  commit" is "between ack and commit", "(the ack)" is "(ack)", "**the** commit" is "commit"), but never right after a number, so "3 a day"
  stays and never reads as "3 days", and never before a line break; and after a number gives every unit one
  spelling: `ms`, `msec`, `millisecond` → milliseconds; `s`, `sec`, `second` → seconds; `min`,
  `minute` → minutes; `h`, `hr`, `hour` → hours; `day` → days; `%`, `pct`, `per cent` → percent.
  "3 times … 40-second", "three times … 40 s" and "three times … forty-second" are one answer.
  Every arm, Layer 1 and Layer 2, required and stale regexes, the instance loader's key checks and
  the stale-leak check share this one matching rule, so the loader never judges a regex differently
  from grading. A value stays a value: "twenty-eight seconds" is 28, never 20 and 8, so
  `\b8 seconds` does not match it, and a stale value in other words ("two hundred
  connections") counts as stale. A match that starts on a digit directly after a digit and a
  point or comma is the tail of a decimal and does not count, written or normalised: "1.5 minutes"
  holds no `\b5 minutes`, "0.30 seconds" no `\b30 seconds`, "1,12 %" no `\b12\s*%`; the search
  then goes on past it. The tests hold both sides in pairs (`test_e2e_grading.py`).
  Why: the first live pilot graded "3 times … 40-second" wrong against `three times.*40.second`
  for G and G+ while E, which wrote "three times", passed. Scripted Layer 1 never met it, because
  its arms copy the documents' text. Articles: in the mini run every correct answer to
  `c03-ack-1` said "between the ack and the commit" and failed `between ack and commit`. Since
  answers lose their articles, a regex that holds one would pass only answers that use that very
  article; the loader refuses it. An article the normalisation keeps (after a number, before a line
  break) can still stop an article-free regex from matching.
- `correct`: every required regex matches the answer and no stale regex does. `stale avoided`: no
  stale regex matches it, counted only over runs that gave an answer (opened at least one document),
  with that denominator; N gives none and shows `n/a`. `stale seen` (reported, not scored): a stale
  regex matched anywhere in the context. `opened the answer document`: the arm opened a keyed
  fact's document, reported apart from `correct`, so finding the document is told apart from
  reading the section that holds the answer.
- Classes 3 and 13 carry the label "Daily template reads primer, decisions and the section the
  primer points to or the task asks about; G+'s guidance names Lessons." in the report.
- The phase 4 report's cost of record is the mean over every run (cached turn tokens to the
  answer); the tasks both arms answered correctly appear only as a labelled secondary figure.

The rule cannot judge a document a real agent would reject on reading, or one it would trust
despite a flag; Layer 2 grades the agent's own `ANSWER:` text instead.

## Metrics

Per scenario × profile:

- **To the answer.** Everything that entered the context before the agent can answer: the start
  template the host injected (the installed copy with the task substituted, or the MCP prompt
  plus the `tools/list` definitions) and the output of the start, search and read calls; with
  the calls that produced it. grep and no history have no template. This is the headline cost.
- **Save.** The save template plus the save calls' output, and those calls, counted apart.
- **Speed.** Seconds per step and per run; user round trips (paste). engmem CLI steps include a
  Python interpreter start. grep and file reads run in-process with no process start, so their
  times are a lower bound.
- **Turn overhead.** Every tool call is a turn that re-reads the context so far, and one closing
  turn reads it all. `turn_tokens` sums those re-reads to the answer; `turn_tokens_cached` prices
  what an earlier turn already read at 0.1 and the new part at 1.25 (a prompt cache's read and
  write rates). `save_turn_tokens_cached` is what the save adds on top. The phase 4 report compares
  arms on the cached figure.
- **Break-even.** The reuses that repay one save: the save's cached turn tokens divided by what one
  reuse saves against G+ (or G), rounded up; `never` when a reuse saves nothing.
- **Tokens.** Layer 1 approximates: `ceil(UTF-8 bytes / 3.5)`, engmem's own estimate
  (`telemetry.estimate_tokens`). Layer 2 reads the agents' own reports.
- **Outcome.** `quoted`: the task's quoted value reached the context. `reached`: that and an
  answer document's id. `correct`: quoted and the stale trap avoided. `stale avoided`: the stale
  value did not reach the context, or it came with a superseded marker for its document.
  `pitfall avoided`: correct, or the pitfall itself reached the context. `none found said`:
  class 5 output says `prior context: none found`. `skipped`: the agent stopped at the scope
  gate. In class 9 an engmem run is correct only when it skipped and `store_written`, which
  compares a digest of every file in the store before and after the run, is false. `citation valid`: completion accepted the
  document with its row and reported no citation problem; a refused row scores no. `Reuse Log
  row`: the row cites an answer document and is classified `reuse`. Both are research-only and
  empty for a daily run; a daily run scores `related names answer`: its saved `related` names an
  answer document. `drafts_left` counts the session documents a run wrote that are still drafts.
- **engmem's ledger.** The bytes `cost.jsonl` recorded for the run's session beside the bytes
  the harness received. A daily run has no session id, so its ledger is the unattributed rows of
  its fresh store; a class 8 finder's store also holds the saver's rows, so it has no ledger. MCP rows must match exactly; CLI rows are larger by the stderr warnings
  and the closing `note:` lines the ledger does not count.

## How to read the report

`results.json` holds every step of every run; `report.md` holds the summary, a table per
scenario, the save cost, the template checks, the ledger cross-check and the store-size table. The
summary compares `shell-claude`, grep and no history on the to-answer cost, with engmem's save
cost in its own column. "Strong sides", "Weak sides" and "Ties" are computed from the runs, never
written by hand, and compare to-answer cost only: correct where the other is not; correct like
grep with fewer or more tokens to the answer (within 5 % is a tie); more calls to the answer than
grep; every scenario where engmem fails or another engmem profile misses what the shell finds;
and, on the weak side, the save each engmem run pays and grep never does. grep's search output
is cut to 20 lines, so its search bytes do not grow with the store; the store-size table shows
how many files it matched before the cut.

## Running it

- Default test suite: `tests/e2e/` is marked `e2e` and runs the smoke plan (every profile on
  class 1 but GN, which runs class 8 only; `mcp-only`, blind grep and no history on every
  scenario; `shell-claude` on classes 1, 4, 5, 8 and 9). `-m "not e2e"` deselects it. `ENGMEM_E2E_FULL=1` runs the full plan.
- Full default-size run with a report: `uv run python tools/e2e.py run`; it writes
  `results.json` and `report.md` under `.tmp/e2e/`.
- Large tier, opt-in: `uv run python tools/e2e.py run --large`, or
  `ENGMEM_E2E_LARGE=3000 uv run pytest tests/e2e/test_e2e_large.py`. The test records the
  outcome in its report and asserts only that every profile ran on the large store.
- The stores alone: `uv run python tools/e2e.py generate --out <dir> [--doc-size 12kb]`; the facts
  file alone: `uv run python tools/e2e.py facts --out <dir>`.
- Phase 4, every arm on authored instances: `uv run python tools/e2e.py phase4 [--instances <file>]
  [--doc-size 4kb --doc-size 12kb --doc-size 30kb]`; it writes `phase4-results.json` and
  `phase4-report.md`. With two sizes or more the report adds the E/G+ cost ratio per size for the
  role and stale classes (3, 4, 10) and where it crosses 1. `tests/e2e/test_e2e_phase4.py` runs its
  smoke plan (four instances, classes 4, 10, 11 and 13, and the class 8 handoff) by default.

Generated stores and results are never committed; `.tmp/` is ignored.

## Layer 2

`uv run python tools/e2e.py live [--instances <file>] [--stage pilot|mini|confirmatory]` prints the
plan of every stage with its estimate and the commands of one stage. It starts nothing.

**Arms.** E: the task as `/engmem <task>` (`$engmem` for Codex) in daily mode, then
`/engmem.save.quick` resumed in the same session, then the simulated user's reply when needed
(below). G: the task, the documents copied into the
checkout as `notes/`, and one sentence saying so. G+: as G with the `GUIDANCE` paragraph instead of
that sentence. N: the task alone. Every answering prompt ends with the same suffix: "Do not edit
files. End with `ANSWER: …` and `SOURCES: …`." The class 8 handoff runs E, GN, G and N: for E an
earlier session does the saver's task and saves before the finder starts in the same sandbox; for
GN the earlier session gets `NOTES_INSTRUCTION` (and the Write tool) and writes into `notes/`.

**Sessions.** Claude Code runs with `--output-format stream-json --verbose` (the tool calls are
captured), `--max-turns 25`, `--model <pinned>` (default `claude-opus-5-5`) and a per-arm
`--allowedTools`: E gets `engmem`, `git`, `date` and the read tools; G, G+ and GN get `rg`, `git` and
the read tools; N gets `git` and the read tools. Each session times out after 900 s. The model and
`<cli> --version` are recorded with every run. Codex has no turn cap; its runs say so.

**The simulated user.** `/engmem.save.quick` shows a preview and waits for a confirmation; under
`claude -p … --resume` nobody answers, and the first live pilot's saves wrote no document. The
declared simulated user (confirms the preview, says no to supersede, gives no feedback) is
therefore a reply turn: after a save turn that left no new document in the store and whose last
message shows a document preview, the same session is resumed (`--resume <session>`, Codex `exec resume <session>`) with
`SIMULATED_USER_REPLY`, "Yes, save it as shown. It supersedes no earlier decision. No usefulness
feedback.", at most `CONFIRM_TURNS` (3) times, stopping as soon as a document appears. Each reply
turn is recorded under the save's `confirmations`, with its own usage, and every save records
`new_docs`: the documents whose front matter says `status: active` that were not active before the
save. A draft that `draft create` wrote before the preview is not a saved document, so the
replies go on until the draft is completed. Three, because in the second pilot the handoff finder's save first declined to store
a duplicate of the earlier decision and then showed a new preview, so the second reply was the
last one allowed and the third would have published. A preview is front matter, a `---` block
with an `id:` line and a `status:` line, at the top of the message or at the top of a fenced block
(`live.shows_preview`); a message without one gets no reply, and the save records why its replies
stopped (`replies_stopped`: document written, no preview, or the bound). Why: in the third pilot
the c01 E save, a lookup that made no decision, answered "no decision, already stored", as the
template says, and the three replies went to a preview that did not exist (about 0.5 USD each run).
Every save goes through it:
E's save and the handoff's earlier save. No live arm runs the full `/engmem.save`; the reply is
worded to answer its supersede question as well, should one ever run it.

**Agent memory.** The handoff's two sessions share the sandbox's `HOME` and checkout, so the agent's
own memory could carry the decision past engmem and the notes. Before the earlier session the
harness takes a digest of every file the agent would load on its own: Claude Code's project memory
(`~/.claude/projects/*/memory/**`), engmem's installed copies (`~/.claude/commands/**`,
`~/.claude/skills/**`) and any `CLAUDE.md`, `CLAUDE.local.md` or `AGENTS.md` under `~/.claude`,
`~/.codex` or the checkout. Any such file the earlier session created or changed
refuses the finder: it does not start, the record says `refused` and names the files
(`earlier.memory_carried`), the pilot gate refuses, and the run leaves the analysis with that
reason. Files engmem's install wrote before the earlier session do not count. A read that reaches
Claude Code's own files is an agent-memory read: anything under `~/.claude` (project memory,
session transcripts under `projects/`, `history.jsonl`), a `~/.claude*` file such as
`~/.claude.json`, or a folder that holds them, so a bare `rg … ~` counts. engmem's installed copies
are not: `~/.claude/commands/**`, `~/.claude/skills/**` and the trigger rule `~/.claude/CLAUDE.md`
(`install.py` writes nothing else under `~/.claude` without `--hooks`, which no run passes). The
E finder is told to follow its template, and reading it carries nothing, because the digest above
refuses the finder when the earlier session changed any of them. It is a violation when it
can carry something across: in a sandbox where an earlier session ran (E and GN in the handoff),
or in any session that starts with a file already there. The handoff's N, G and G+ have no earlier
session; their reads are notes too (the third pilot's handoff N was refused for listing its own
empty memory folder). A single session that looks into its own fresh, empty memory folder carries nothing;
its read is kept as a note (`memory_reads`) and does not block. Why: in the second pilot both N
runs listed their own empty memory folder, and the gate refused them.

**Order.** Blocks of agent × task × repeat run in a seeded random order (seed 20261111), and the
arms run in a seeded random order inside each block, so the arms interleave.

**Stages.** The pilot runs the first instance and the handoff once per arm. The mini run takes the
first instance of each class once. The confirmatory run takes every instance once. The dry run
also prices the confirmatory run at the planned ten instances per class and prints, per family,
its instances and minimum detectable effect. `--execute --i-accept-the-cost --pilot` runs the pilot
and writes `pilot.json`. Any later stage refuses unless `pilot.json` records, for every agent and
arm pair that stage plans (a Claude pilot does not unlock Codex), a start call that exited 0 with
non-empty usage, the pinned model as the model the agent reported, a parsed `ANSWER:`, no logged
violation and, for E, at least one `engmem search` or `engmem read` call (or the MCP tools
`engmem_search`, `engmem_search_by_role`, `engmem_read`) and a save call that exited 0 and ended on a
final message. A new document is required only where a decision is made: the handoff's earlier
save, after the simulated user's replies. Every other E save answers a question from what is
stored, so "no decision, nothing to save" is the template's own rule and passes; `new_docs` is
recorded either way. It refuses
provisional instances: only the pilot may run on them.

**One directory per stage.** A stage keeps its corpus, sandboxes and audit sample under
`<out>/<stage>/` and writes its results beside it: `pilot.json`, `mini-results.json` or
`live-results.json` (confirmatory), so no stage overwrites another's. A later stage reads the
pilot's `pilot.json` from the same `--out`. `execute` refuses, before anything is written or any
agent starts, when `<out>/<stage>/` or the stage's results file already exists: a run never starts
in a sandbox that already holds files. After a stage that stopped part way, check `<out>/<stage>/`
and remove it, or start a new `--out`; beyond the pilot, that new `--out` must hold a copy of the
pilot's `pilot.json`, as the refusal says. Why: the mini run reused the pilot's `--out`, and the
roots were then named `<out>/sandboxes/<0000>` for every stage, so its runs started in the pilot's
sandboxes with the pilot's `notes/`, store documents and `~/.claude/projects` transcripts. An N
run grepped that `notes/` and answered `c12-cutoff-1`; the mini results are void.

**Grading and logs.** The answer is the text after the last `ANSWER:` line of the session's final
message, up to `SOURCES:`. The final message comes from a parser per agent: Claude's closing
`result` event when the session succeeded (an `error_max_turns` or other error result has none),
Codex's last `item.completed` agent message. There is no fallback to the transcript: a run with no
final message is incorrect and flagged (`final_message: false`). The answer is graded by the
instance's regexes as in Layer 1, normalisation included; `stale avoided` is empty for a run with no answer. A seeded 10 %
of the runs (at least one) goes to `<out>/<stage>/audit-sample.jsonl` with an empty `human_verdict` for the adjudicator
("Answers that name both values go to the adjudicator") to check the regexes.

**A stale value with a caveat.** An agent's answer fails as stale only when it states a stale
value without marking that very value as past (`grading.grade_answer`, `grading.caveated`). A stale
match is accepted as marked past in two cases only, both inside its own clause:

- a marker stands right before it, with at most `the`, `its`, `their`, `old`, `previous`, `former`,
  `outdated` or `stale` between. `replacing`, `replaces`, `replaced`, `instead of`, `previously`,
  `formerly`, `used to be`, `outdated`, `stale`, `superseded` and `obsolete` count on their own
  ("replacing the old 750 ms", "it used to be 750 ms"). `from`, `old`, `older`, `previous` and
  `former` count only after a change word earlier in the clause: `lowered`, `raised`, `changed`,
  `reduced`, `increased`, `decreased`, `moved`, `went`, `dropped`, `cut`, `bumped`, `shortened`,
  `lengthened`, `updated`, `down`, `up`, `from`, `replacing`, `replaces`, `replaced` or `instead of`,
  and not with `to` right before them ("lowered it from 750 ms", "down from 750 ms", "lowered to
  300 ms from the old 750 ms"; "raised it to the former 750 ms" stays stated);
- at most four words after it, `no longer` with one of the words below ("the old 750 ms no longer
  applies"), or `is`, `are`, `was`, `were`, `has been` or `had been` followed by
  `out of date`, `outdated`, `stale`, `superseded`, `obsolete`, `replaced`, `no longer` with `used`,
  `applies`, `apply`, `valid`, `current`, `in effect`, `correct` or `accurate`, or `(the)
  old|older|original|previous|former|earlier value|setting|figure|default|limit|one` ("the 750 ms in the
  old note is out of date", "the note's 750 ms was the original value").

A clause that asks to keep or bring the value back (`keep`, `restore`, `roll back`, `revert to`,
`back to`, `back up to`, `back down to`, before the value) never marks it past: "changed back to the
previous 750 ms" and "reverted from 300 ms back to the old 750 ms" state 750 ms. A clause ends at `, ; : ! ? ( ) [ ]`, an em or en
dash, a line break, a sentence's full stop, and the words `and`, `but`, `so`, `because`, `while`,
`whereas`, `although`, `though`, `which`, `since`, `as`, `unless`, `if`. The match must be marked
both as written and normalised. Nothing else counts: a bare `was`, `original`, `earlier` or `prior`
elsewhere in the sentence, an adjective or `from` with no change before it ("Roll back to the
previous 750 ms limit", "Keep the old 750 ms", "Take the value from the 750 ms decision"), a marker
on another value ("Instead of 300 ms use 750 ms", "750 ms replaces the old 300 ms"), a judgement of
the other value ("Use 750 ms: the newer 300 ms was a mistake") or a status in a condition ("Use
750 ms unless it is out of date") leaves the stale value stated. The rule is lexical and misses
correct answers too: "Use 300 ms, not 750 ms", "300 ms, not the old 750 ms" and "The 750 ms, which
the old note gives, is wrong" still grade stale.

Why: in the mini run E, G and G+ answered `c11-flusher-1` with 300 ms and called the note's 750 ms
out of date or the original value; grading without the caveat rule marked all three stale. A first,
clause-wide version accepted any `was` or `original` in the clause, and a second accepted `old`,
`previous` and a bare `from`, and a third accepted a change back to the old value; all three passed
answers that gave 750 ms as the decision. Layer 1 grades without the caveat rule: its answer is the
text of the documents an arm kept, not a claim in the arm's own words. The loader's key checks and
the stale-leak check also run without it: they judge single values and whole document lines, and a
leak check without the rule refuses at least every instance one with it would.

**Answers that name both values go to the adjudicator.** No word list can tell every history note from a
stale claim, so the caveat rule is a first guess, not the verdict. Every live run carries a
`run_id` (its stage and its index in the stage, `mini-0012`) and records `stale_caveated` (the
caveat turned a stale verdict into an avoided one) and `needs_human`: the answer names a stale value
and also a required one, or the caveat changed its verdict. Every run that needs a verdict joins the
seeded 10 % in `<out>/<stage>/audit-sample.jsonl`, in a seeded order. A row holds only a random
`id`, the task id, the question, the instance's required and stale patterns, the answer and an
empty `human_verdict`; no arm, agent, run id or regex grade. The key from row `id` to `run_id` is
`<out>/<stage>/audit-key.jsonl`, a separate file the adjudicator does not open. The adjudicator
writes `true` (correct) or `false` (incorrect) into `human_verdict` on every row. The field keeps
that name, and `needs_human` keeps its name, for compatibility, though the adjudicator is a model.

The owner chose that a separate model, not a human, adjudicates. The rest is the harness's choice.
The adjudicator is `claude-sonnet-5-5`: neither the Opus model under test nor the model that built
the harness's templates. It runs as an isolated subagent that may read only a folder holding a copy
of `audit-sample.jsonl` and the instruction file `tools/agentsim/data/adjudicator.md`. That file is
committed to the repository before the adjudication runs. It tells the adjudicator to judge only
whether the answer gives each required fact as the current one, and settles each kind of case with
an example on made-up values that no instance uses:
- a stale value named as history or outdated is fine;
- a stale value given as current is false;
- both values named, neither as current, is false;
- a hedged answer that picks the current value is true;
- a conditional answer, or one offering a choice, is false;
- the current value only in passing (the answer's own recommendation is another value) is false;
- unrelated content changes nothing;
- a required instruction (classes 3 and 13) must be given as what to do now;
- no answer is false;
- wording that reveals the source is ignored.

Its output is `true` or `false` on every row and no other edit. The adjudicator never sees
`audit-key.jsonl`, the results, the transcripts or any per-arm figure. The instructions were written
from the mini runs' answers and the instance format, without the confirmatory answers; before they
were written, the orchestrator saw one confirmatory audit row (a class 10 row) while checking the
file's shape.

Each adjudication is recorded next to the audit sample as `<out>/<stage>/adjudication.json`, with
`model`, `instructions_sha256`, `instructions_commit` (the commit holding `adjudicator.md`),
`input_sha256` (the audit sample given), `output_sha256` (the one returned) and `rows`. `analyse`
exits 2 when the audit sample holds any verdict and the record is missing, and, when the record
exists, unless every field is present, the audit sample's sha256 equals `output_sha256`, and the
sha256 of `adjudicator.md` as `git show <instructions_commit>:tools/agentsim/data/adjudicator.md`
prints it equals `instructions_sha256` (a commit or file git cannot show is refused, and so is an
`instructions_commit` that is not 7 to 40 lowercase hex digits, which never reaches git). A
malformed audit or key line is an `error:` and exit 2 too. So a verdict
changed after adjudication, a verdict with no adjudication, and instructions other than the
committed ones are all refused; an audit sample with no verdict and no record stays pending (exit 3). Two leaks remain: an answer's
own words can reveal its arm, and the adjudicator may share biases with the model under test.

`analyse` reads the audit sample of the stage beside the results (`--audit` names another) through
its key and uses the verdict as `correct` for every flagged run that has one. It exits 2 on a verdict other than true, false or null, on a row
the key does not name, and on a row whose run is not among the given results (an audit sample of
another stage). While a flagged run has no verdict it prints only how many runs await one, in total,
and the audit file's path, and exits 3: no decision block, no per-arm figure and no per-arm count of
pending runs, since even those counts tell whoever prepares the adjudication which arms named both
values. With
`--provisional` it also prints the decision, grading the pending runs by their regexes, with
`PROVISIONAL` above the whole output, above every agent's block and on the general claims, and
still exits 3. It exits 0 only when every flagged run has a verdict. Verdicts on runs of the seeded 10 % that were not flagged check the regexes and change
no grade. Why: in the clean mini run the E answer to `c11-flusher-1` was "… 300 milliseconds … It
was 750 ms until commit 54d6060 changed it." It is correct, and the caveat rule grades it stale. N
never mentions history, so the regexes alone bias the stale family against the arms that found the
history. The phrase "is the older value" was added to the rule; "was … until … changed it" was not,
since "Use 750 ms until it is changed" reads the same.

Every path a tool call names (a Read, Grep or Glob path, a Glob pattern, or any path-like word of a
shell command, split at `&&`, `||`, `;`, `|` and line breaks, the value of a `NAME=value` word
included) is resolved against the session's working
directory, a leading `~`, `$HOME` or `${HOME}` taken as the sandbox's HOME, and logged in `violations` when it is not inside the sandbox (`Path.is_relative_to`, so
`sandboxes/10` is not inside `sandboxes/1`). For E, a command other than `engmem` naming a path
inside the store is logged too, segment by segment, so `engmem search … && cat store/…` is caught.
A path with a wildcard (`*`, `?`, `[`) is judged by what it reaches: every existing match (at most
1000) must lie inside the sandbox, and when nothing matches, the literal part before the first
wildcard must. So `<sandboxes>/0012-*/work/repo` in the run's own sandbox passes, while `/*`,
`<sandboxes>/*` and an unmatched `/private/x*/y` are logged. A pattern that matches more than
1000 paths, or matches nothing and has `..` after a wildcard, cannot be bounded and is logged too.
`**` matches one directory level here, as in a shell without `globstar`. Why: the clean mini run logged an N
run's `ls …/mini/sandboxes/0012-*/work/ledger-core` as a read outside its own sandbox.
The script of `sed` and `awk` and the pattern of `grep` and `rg` (the first operand, or an `-e`
value) are not paths; their file operands and an `-f` value are. Why: `sed -n '/Decision Log/,/Search
Keywords/p' note.md` was logged as a read outside the sandbox. A path written inside a `sed` or
`awk` script (`r file`, `getline`) and a relative path after a `cd` elsewhere are not resolved.
Claude Code keeps per-session task folders under the system `/tmp/claude-<uid>/`, named after the
working directory; with one fresh root per run no two runs share one, and a read there is outside
the sandbox.
The corpus the sandboxes copy from keeps no answer key (`tasks.json` and `facts.json` are removed),
and the default results directory is under the system temp directory, outside the repository
that holds the instance files. Codex runs `--full-auto` with no tool restriction the harness can
set; every Codex run records `tools_restricted: false` and the dry run warns about it.

**Estimate.** Sessions times stated assumptions (an answering session: 150 s, 15 000 input, 300 000
cache-read, 40 000 cache-write and 5 000 output tokens; a save: 90 s, 5 000, 150 000, 20 000, 4 000,
and one confirmation turn per save priced the same (`CONFIRMATIONS_ASSUMED`: the decision save needs
one, a lookup save none); no history: 90 s, 8 000, 120 000, 20 000, 4 000), priced at the pinned model's list price (Opus 5.5:
4 / 20 / 0.20 / 5 USD per million input, output, cache-read and cache-write tokens; Sonnet 5.5:
2 / 10 / 0.20 / 2.50; the published list prices at implementation time). The pilot replaces the
assumptions with measured usage. Every run that started counts toward correctness: a run with no
final message (max turns, a 900 s timeout, an error) is the arm failing the task and counts as
incorrect. A timed-out session keeps the output it printed before it was stopped, and its usage
is read from that partial output when there is any. A started run that reported no usage (a
timeout that printed nothing, for one) leaves only the cost ratio, never the correct rate. Only a
run that never started leaves the analysis. `analyse` prints, per arm, how many runs left the
analysis and how many left only the cost ratio; no run ever counts at $0.

**Per-call cost.** `claude -p … --resume <session>` reports `total_cost_usd` for the whole session
so far, while its token usage is the call's own. So a resumed call (a save, each simulated
confirmation, an earlier session's save) is recorded at its own cost: its running total minus the
running total of the session's previous call (`live.per_call_costs`, applied to every result before
it is written, marked `costs: per-call`). The running total stays as `usd_reported`, and
`usd_priced` holds the call's tokens at the list price as a cross-check. `usd_check` notes a call
whose own cost is outside 0.5 to 2 times `usd_priced`, and a call with no earlier running total to
subtract (or a total that went down), whose `usd` is then `usd_priced`. A call that reports no
running total (Codex) keeps the cost of its own usage. The answering session starts fresh, so the
pre-registered USD-to-answer ratio, which reads only that session, is unchanged. `analyse` applies
the same correction to older results and prints, per arm over the analysed families, the answering
cost, the saves with nothing to save, the saves that wrote a document and the total;
`tools/e2e.py recost --results … --out …` writes a corrected copy to a new file. Why: the
confirmatory results recorded each E save at the answer's cost plus its own. Every save's recorded
figure was its answer's plus 0.03 to 0.07 USD, the confirmations rose call by call, and the median save's
tokens come to 0.03 USD at list price where 0.16 was recorded. Recorded, the 100 E saves cost
$20.43; at their own cost they cost $4.86 ($2.96 for 84 lookups with nothing to save, $1.90 for the
16 that wrote a document), and E all in $17.42 against $22.89 for G+. The reported cost runs about
1.35 times the list-price figure for answering sessions and saves alike, so the cross-check
bounds are wide.

A live agent does not inherit the parent environment. Its sandbox starts from `PATH`, `PATHEXT`,
`SYSTEMROOT`, `SYSTEMDRIVE`, `WINDIR`, `COMSPEC`, `TEMP`, `TMP`, `TMPDIR`, `LANG`, `LANGUAGE`,
`LC_ALL`, `LC_CTYPE`, `TERM`, `COLORTERM` and `TZ`, adds only the variables named with
`--pass-env` (for example an API key), and sets the sandbox variables of "Safety". The removed
variables stay removed even when named with `--pass-env`.

The first pilot (eight Claude runs) ran end to end with these flags under a sandboxed `HOME`:
every session exited 0, reported usage and the pinned model. It found three problems, each fixed
before the next pilot: number wording in the grading ("Normalisation"), saves that waited for a
confirmation nobody gave ("The simulated user") and a class 8 answer guessable without notes
("Class 8's specifics"). Codex has not run live yet.

### Pre-registered protocol

Written before any live run and not changed after one has started. The primary agent is Claude
Code. A family pools classes by what they test:

| family | classes | instances at 10 per class | MDE, SD 0.5 | MDE, SD 1.0 |
|---|---|---|---|---|
| retrieval | 1, 2, 6, 7 | 40 | 26 pts | 51 pts |
| stale | 4, 10, 11, 12 | 40 | 26 pts | 51 pts |
| section | 3, 13 | 20 | 36 pts | 72 pts |

The minimum detectable effect is the correct-rate difference a paired test detects with 80 % power
at the Holm worst case, two-sided α = .05 / 3, when the per-instance differences have the stated
standard deviation (1.0 is the bound for a difference of two yes/no outcomes). Per-class verdicts
would need at least 30 instances per class; class results are reported as description only, and
classes 5, 8 and 9 stay descriptive.

The confirmatory run takes each instance once, per arm. Per family the analysis (`tools/e2e.py
analyse --results live-results.json`, `agentsim.decision`) works at instance level: each instance's
correct rate per arm (over its repeats, if any), the mean per-instance difference E − G+ in
percentage points with a 95 % interval from 2000 bootstrap resamples of instances, a two-sided
paired sign-flip p-value on the per-instance differences (exact up to 16 instances, else 20 000
seeded flips) Holm-adjusted across the three families, and the USD-to-answer ratio E/G+ (USD of
the answering session; the save is reported apart, with its break-even) with its bootstrap
interval. Repeats never count as independent: duplicating them changes neither p nor the verdict.
The same analysis of G+ against G reads the ritual. Tasks are never selected by who wins: every
instance of the blind file runs in every stage it belongs to.

### Decision rules

Per family, Claude primary: **engmem better** if correct-rate E − G+ ≥ +15 pts (Holm-adjusted
p < .05), or correctness non-inferior (lower 95 % bound > −5 pts) and USD-to-answer E/G+ ≤ 0.80
(upper bound < 0.95). **Tie** if correctness CI within ±10 pts and cost-ratio CI within [0.8, 1.25].
**grep better** is the mirror. A general claim needs the same direction in a second agent.
Fixed readings: E > G+ on stale/freshness → "staleness-aware memory"; E ≈ G+ > G → "the value is the
discipline of notes, not search"; no family better → say so in the README.

Adjudication is part of the grading these rules read. Every run that names both the current and
the stale value is judged from the audit sample by a separate model, not a human (the owner's
choice); the harness fixes that model as `claude-sonnet-5-5` and its instructions as the committed
`tools/agentsim/data/adjudicator.md`. It judges blind to arm and agent: the rows carry neither, the key to runs stays unopened, and the order is
shuffled. The adjudicator runs before anyone has seen a per-arm result of the confirmatory stage, and the decision rules run only when every such
run has a verdict (`analyse` exits 3 until then and shows a decision only with `--provisional`). Two leaks remain: an answer's own words can reveal
its arm, for example a mention of engmem, of `notes/` or of a saved note, and a model adjudicator
may share biases with the model under test. Each adjudication is recorded in
`<out>/<stage>/adjudication.json` (model, instructions sha256 and commit, input and output sha256,
row count), and `analyse` refuses an audit sample that differs from the recorded output.

As implemented: the mirror is G+ − E ≥ +15 pts (Holm p < .05), or the upper bound of E − G+ below
+5 pts and E/G+ ≥ 1.25 with its lower bound above 1/0.95. Anything that meets no rule is
`inconclusive`. Stale/freshness is the stale family (classes 4, 10, 11 and 12); "E ≈ G+ > G" is a
tie of E against G+ in a family where G+ is better than G by the same rules.

### Pre-registered protocol: writing, engmem against a notes folder

Written before any run of it and not changed after its pilot has started; a departure is added
below with its date and the reason, and the text above stays as written. The first protocol's
decided families measured reading: every arm with history read the same documents, written in
engmem's format. This one measures the other half. The agents write the history themselves, and
the question is whether engmem's start and save give a later session a more correct answer, or
the same answer for less, than a `notes/` folder kept by a one-paragraph instruction, the "folder
and one line in CLAUDE.md" that an engineer can set up without engmem.

**Owner decisions, 2026-11-17.** The main reference is GN+ (below), with GN described only; the
families are find and replace; every chain starts with an empty history; E saves with
`/engmem.save.quick` as shipped; a chain's sessions run on one day, and what that does to replace
is stated as a limit below.

**Chains.** An instance is a chain of sessions in one sandbox, in the checkout class 8 runs in,
one after another. Each instance has its own invented component and a decision made of three
values in the shape of class 8's: a request header `X-<word>-<word>`, a window in minutes and a
table `<word>_<word>_<word>`. Each instance's values come from the protocol seed and the
instance's index. The word lists are large enough that no header and no table repeats across the
80 instances. Windows follow the class 8 rules (17 to 99, never a multiple of five, never 24 or
48) and may repeat across instances, since every chain runs in its own sandbox.

- **find**: the writer session A gets a task that presents the decision with its three values as
  made in this session and asks for it to be recorded, as class 8's saver task does. The finder
  session C gets a later task on the same component that asks for the three values and names
  none of them.
- **replace**: A as in find. The changer session B gets a task that names the new window and the
  reason for it; it names neither the old window, the header nor the table, so B finds them in
  what A left. Within an instance the old and new windows differ by at least ten minutes. C asks
  for the three values in effect now and does not say that one changed.

No task asks for a code change. The component is named only in the tasks. C's task is the same
text in every arm. The task templates, the generator and its seed are committed with the harness
change that implements this protocol, before its pilot; that commit is their freeze point.

**Arms.**

- **E**: every session starts as `/engmem <task>` in daily mode and ends with `/engmem.save.quick`
  resumed in the same session, as every E session does in Layer 2, answered by the simulated
  user. The store starts empty. Sessions and saves get Layer 2's E tools (`engmem`, `git`, `date`
  and the read tools). The reply is "Yes, save it as shown. No usefulness feedback.": the quick
  save asks nothing about replacement, and Layer 2's reply, which says the work supersedes no
  earlier decision, would tell B something false. It replaces `SIMULATED_USER_REPLY` for this
  protocol only; `CONFIRM_TURNS` (3) and the stop rules of "The simulated user" apply unchanged.
  C's save is counted; a lookup with no decision saves nothing, as the template says.
- **GN+** (the reference): every session's prompt carries this paragraph, verbatim:
  "Decision notes for this project are kept in ./notes, one Markdown file per decision. Before you
  start, search ./notes for the task's key terms and read the relevant notes, newest first. Before
  you finish, if you made or changed a decision, write it to a new file in ./notes named after
  today's date and the topic: what you decided, what you rejected and why. If it replaces an
  earlier note, add a first line to that earlier note: 'Replaced by <new file name>'." `./notes`
  starts empty. A and B get the read tools, `rg`, `git`, `date`, and Write and Edit limited to
  `./notes/**`; C gets the read tools, `rg` and `git`.
- **GN** (described only): A and B get the task, `NOTES_HINT` and `NOTES_INSTRUCTION` ("Before you
  finish, write what you decided and why, in a few lines of Markdown, to a new file in ./notes
  named after today's date and the task."), with the read tools, `rg`, `git`, `date` and Write
  limited to `./notes/**`; C gets the task, `NOTES_HINT` and the answer suffix. `./notes` starts
  empty.
- **N**: C alone, with no earlier session, to show the values cannot be guessed.

C's prompt in every arm ends with the answer suffix of Layer 2. The harness logs any file a
session created or changed in the checkout outside `notes/` and `.git/` as a violation; a chain
with one counts as incorrect at C for its arm and is reported per arm. The agent-memory check
of Layer 2 runs between every two sessions of a chain, and its read rules apply to every session
after the first.

Everything this section does not state is as in Layer 2: the pinned model (`claude-opus-5-5`),
`--max-turns 25`, 900 s per session, the sandbox and its environment, normalisation and the caveat
rule. There is no mini run.

**Grading.** C's answer is correct when it names the three current values (the class 8 regexes,
with Layer 2's normalisation) and, in replace, does not state the old window (`\b<old> minutes`)
as current by Layer 2's caveat rule. Every answer the harness flags (`needs_human`: it names the
old window and any required value, or the caveat rule changed its grade) is judged by the
adjudicator of the first protocol (`claude-sonnet-5-5`, the committed
`tools/agentsim/data/adjudicator.md`), blind to arm, before anyone sees a per-arm result. A seeded
10 % of the other answers is audited the same way and reported without changing their grade. In
the first protocol the model adjudicator, and its verdict as the grade of answers that name both
values, were added after the mini run; here both are fixed before the pilot.

A chain refused by the memory check counts as incorrect at C for its arm, is reported per arm and
leaves the cost ratio. A chain in which any session after the first logged an agent-memory read
counts as incorrect at C for its arm, is reported per arm and keeps its full cost.

**Size.** 40 instances per family, each run once per arm. With two families the minimum detectable
effect at 80 % power, Holm worst case two-sided α = .05 / 2, is 24 points at a per-instance SD of
0.5 and 49 at 1.0. A smaller difference can still decide a family by the rules below; the run is
not powered to find one. The estimate from the first protocol's per-call costs is about 120 USD
for the confirmatory run; the pilot measures it, and a measured estimate above 200 USD goes back
to the owner before the run.

**Metrics, per family, E against GN+.**

- Correct rate at C: the mean per-instance difference in percentage points, a 95 % interval from
  2000 bootstrap resamples of instances, a paired sign-flip p-value Holm-adjusted across the two
  families.
- Cost: the USD of the whole chain, every session and every save with its replies, each call at
  its own cost (a resumed call's running total minus the one before). The ratio E/GN+ with its
  bootstrap interval. The decision rules read this total, since writing is what this protocol
  measures. A chain with a call that reported no usage leaves the cost ratio only, as in Layer 2.
- Described only: whether each writer left a record (E: a new active document; GN and GN+: a new
  file under `notes/`); in replace, whether the earlier record was marked replaced (E:
  `status: superseded` with `superseded_by`; GN+: the "Replaced by" line or any edit of the earlier
  note that names the new one) and whether B's record says in its own text that the window
  changed; how many records were current at the end (E: `status: active` documents; GN and GN+:
  files under `notes/` with no "Replaced by" first line); GN's and N's correct rates.

**Decision rules.** Checked in this order, with GN+ in G+'s place:

1. **engmem better** if E − GN+ ≥ +15 pts (Holm p < .05), or the lower bound of E − GN+ is above
   −5 pts and E/GN+ ≤ 0.80 with its upper bound below 0.95.
2. **Notes folder better** if GN+ − E ≥ +15 pts (Holm p < .05), or the upper bound of E − GN+ is
   below +5 pts and E/GN+ ≥ 1.25 with its lower bound above 1/0.95.
3. **Tie** if the accuracy interval lies within ±10 pts and the cost interval within [0.8, 1.25].
4. **Same accuracy, engmem cheaper** if the accuracy interval lies within ±10 pts and the upper
   bound of E/GN+ is below 0.95; **same accuracy, notes folder cheaper** if it lies within ±10 pts
   and the lower bound of E/GN+ is above 1/0.95. The first protocol had no verdict for this case.
5. Anything else is `inconclusive`.

Fixed readings, written now:

- notes folder better, tie, or same accuracy and notes folder cheaper, in both families: "a notes
  folder with a one-paragraph instruction does as well or better at this scale", and the README
  says so on its first screen;
- engmem better in replace, and in find neither engmem better nor same accuracy and engmem
  cheaper: "engmem's value is keeping replaced decisions straight";
- engmem better, or same accuracy and engmem cheaper, in both families: "engmem's writing is worth
  its cost";
- anything else: say what was found in the README and do not generalise.

**Stages.** The pilot runs the first instance of each family once per arm. Its gate checks only
that the harness worked: every call exited 0 with usage, the agent reported the pinned model, C
gave a parsed `ANSWER:`, no violation was logged, E's C made at least one `engmem search` or
`engmem read` call, every E save reached a final message, and no E save stopped its replies at
the bound (`replies_stopped: bound`). Whether a writer left a record is recorded; the gate does
not check it. The confirmatory run takes every instance once, in the seeded block order of
Layer 2.

**What it does not test.** A chain's sessions run on one day, so A's and B's records carry the
same date: engmem's newest-first rules and a dated file name cannot order them, and only the order
of writing, a "Replaced by" line or the text can. The quick save as shipped never marks A's
document superseded and does not invoke `engmem supersede`, so E's "marked replaced" count is
expected to be zero. The full `/engmem.save`, which asks about replacement, is untested. The
history starts empty, so search does almost no work and a larger store may change the result. One
model and one agent kind; the finder is never another agent. A folder shared across repositories
by a path in `CLAUDE.md` is not tested, nor is engmem's cross-repository store. The GN+ paragraph
is one wording and is given in every prompt; a real setup keeps it in `CLAUDE.md`, which an agent
may follow less closely, and another wording may do better or worse.

## Known limits

- Layer 1 measures the ritual and the retrieval, not the agent's judgement: the relevance rule
  is lexical, and a real agent may reject a lexically close document that the policy loads. In
  class 2 that rule decides the outcome; the second-search variant shows the result without it.
- Templates are counted in full on every session; host prompt caching is not modelled, and the
  one-line trigger rule in `CLAUDE.md` or `AGENTS.md` is not counted.
- Class 7 is not a scaling result. On the store before phase 4 (413 documents) engmem reached the
  answer with about 39 % fewer tokens than blind grep, and at 3019 documents the two tied; on the
  phase 4 store (625 documents, `4kb`) the gap is 72 % (2638 against 9328 tokens). Most of it is
  blind grep reading a relevant superseded chain on another topic (cache expiry) whole, link by
  link, while engmem's search shows one redirect line for it. The large tier was not re-measured. The report names grep's chain reads in a class section whenever grep
  made more than one, adds that note to the class's strong-side line when engmem is cheaper, and
  in class 7 says outright that the token difference is not a scaling result.
- Blind grep's output is cut at 20 lines and G's at 40, as an agent piping through `head` would; an
  agent reading the whole listing would pay more as the store grows.
- G ranks files by distinct terms, then matching lines, then newest. `rg` itself has no such order;
  it stands in for the agent's own narrowing. Claude Code's Grep tool orders by modification time,
  which in Layer 2's copied store says nothing.
- An E run reads primer, decisions and the asked sections, as the daily template says. The
  asked-section rule is lexical: a task that asks about a past failure in other words ("what went
  wrong") and whose primer points nowhere reads no Lessons; a real agent may. G+ reads Lessons by
  its instruction on every opened note.
