# Search warnings for empty entities

A search for `Settings` can find one useful document and print a warning for
each of 100 unrelated files. On the fixture below, the CLI prints 311 bytes
of results and 4,100 bytes of diagnostics. Both MCP modes write 4,400 bytes
of diagnostics to server stderr. The client receives the search result in
one JSON-RPC frame. Grouping these warnings reduces stderr only.

## What users see

For each search, count the files that the loader reports with empty
`entities`. This is a count across the loaded store, before repository
filtering or ranking. With zero or one such file, preserve the current
output byte for byte. With two or more, print one line at the position of
the first occurrence. Show the exact count and the first file's basename.
Escape control characters in this example using the existing output rules.

For 100 files the CLI writes this line to stderr.

```text
warning: entities is empty in 100 files (e.g. 5000-item.md). Use --all-warnings.
```

Running `engmem search Settings --all-warnings` with the same store and
options restores every original stderr line in order. It performs another
search with the usual side effects. Changes to the store between calls can
change the list. The flag works with scope, exact, role and semantic search
where those combinations are already valid. It has no effect on ranking,
output budgets, citations, exit codes or which records are written.

Both MCP search tools use the same grouping rule, including in read-only
mode. Direct the server operator to the CLI for details on the same store.

```text
engmem-mcp: entities is empty in 100 files (e.g. 5000-item.md). Use CLI --all-warnings.
```

Keep the MCP schema, tool text and JSON-RPC stream unchanged. Clients with
no shell access still receive the existing result and partial-load count.
The new flag belongs only to the CLI search command.

## Where the change belongs

1. In `spine.py`, give `Problem` an optional category and set it at the
   existing empty-entities check. The loader already emits this warning
   once per accepted document after duplicate rejection. Keep the original
   message and all entries in `LoadResult` for every consumer.
2. Use one shared, side-effect-free formatter for search warnings. Count
   that category, then walk the ordered list once. Emit the summary once,
   skip later occurrences of that category and pass every other warning
   through unchanged. Never classify by matching the text of a message
   or filename. Keep the count local to one invocation, including when
   the server reuses parsed documents. Two linear passes need only a
   counter and an emission flag.
3. In `commands.py` and `mcp_server.py`, opt into the formatter only for
   searches. The existing loaders also serve `roles` and MCP write tools.
   Their detailed diagnostics must survive. Keep errors before warnings,
   stray-file diagnostics separate and the existing per-channel prefixes.
4. In `cli.py`, keep `--all-warnings` independent of the scope group.
   Today `--a`, `--al`, `--all` and `--all-` select `--all-repos`.
   Adding the new option directly makes those inputs ambiguous. Preserve
   their existing meaning without advertising new scope shortcuts or
   changing parser defaults across commands.

A dedicated flag lets users rerun the same search for details. Pointing
them to `roles` would depend on a side effect of a different command.
Neither `doctor` nor `doctor --integrity` currently lists these warnings.
A global change to the loader would also remove details from other commands.

## Verification before merging

Use one matching file `2701-hit.md` with `entities: [Settings]` and
zero, one, two or 100 unrelated files starting at `5000-item.md` with
`entities: []`. Compare each case with its own baseline on the same store.
The corpus size affects both score and document count.

- First failing test: two empty lists currently yield two CLI warnings.
  Expect exactly one line with count 2 and example `5000-item.md`.
  With LF the proposed line takes 79 bytes versus 82 on this fixture.
- At 100, expect one summary, 81 CLI bytes versus 4,100. Verify the
  expanded output against all 100 names in order. At zero and one,
  compare exact streams. Check a filename with a control character
  and an unrelated message containing the words `entities is empty`.
- Make `4000-unreadable.md` a directory and add `5050-other.md` with
  `status: unexpected` and populated entities. The error stays first.
  Collapse the 51 and 49 repeats around the status warning into a
  single count of 100 before that warning. Preserve `1 failed to load`,
  the hit and exit 0. Also cover invalid UTF-8 and an empty body.
- Exercise both MCP search tools, two successive calls in one process,
  ordinary and read-only modes. Parse every stdout frame. Check tool
  text and server stderr separately. Read-only search still records
  telemetry only, with no version copies, cost row or citation.
- Check abbreviated scope options, `--all-repos --all-warnings`, scoped
  searches and other consumers of the shared loaders. Keep terminal
  errors and semantic search's refusal of incomplete loads intact.
- Update the search section of [the specification](../../../ENGMEM-SPEC.md)
  and the [output contract](../../design/contracts/output.md). Run the
  search, diagnostic, MCP and protocol tests and repeat the measurements
  before accepting the change.
