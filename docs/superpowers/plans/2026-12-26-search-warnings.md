# Search warnings implementation plan

> **For agentic workers:** Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal** — One per-search stderr summary of repeated empty entities, with full CLI diagnostics on demand.

**Architecture** — Mark the warning at its source, retaining all diagnostics. Share a pure formatter between search callers and leave loading, ranking and JSON-RPC intact.

**Tech stack** — Python 3.11+, argparse, pytest, existing in-process RPC harness.

---

## Task A1.3 · Search diagnostics across CLI and MCP

Use the [approved design](../specs/2026-12-26-search-warnings-design.md).
Work on the feature branch with the locked development environment active.
Keep these three cycles together so a commit never advertises a missing flag.

### 1 · Repeated CLI warnings

- [x] Create `tests/test_search_warnings.py`. Use `support.docs.write_file`
  for one complete note `2701-hit` with `entities: [Settings]` and notes
  `5000-item`, `5001-item` with `entities: []`. Drive the actual CLI.

```python
def test_two_warnings(tmp_path, capsys):
    _populate(tmp_path, 2)
    code, out, err = run_search(tmp_path, "Settings", capsys=capsys)
    assert code == 0 and "2701-hit" in out
    assert err == "warning: entities is empty in 2 files (e.g. 5000-item.md). Use --all-warnings.\n"
```

- [x] Run `pytest -q tests/test_search_warnings.py -k two_warnings`.
  Expect two separate lines where the assertion expects one. Add controls
  for zero and one, the 100-file mixed scan in the design, unrelated text,
  escaping, and `roles` retaining the old list.
- [x] In `src/engmem/spine.py` add an optional category to `Problem`,
  populated only at the existing empty-entities check. In
  `src/engmem/search_report.py` use the existing channel type and escaping.

```python
category: Literal["empty_entities"] | None = None

def warning_messages(warnings: list[Problem], channel: Channel | None) -> Iterator[str]:
    count = sum(w.category == "empty_entities" for w in warnings) if channel else 0
    emitted = False
    for warning in warnings:
        if count < 2 or warning.category != "empty_entities":
            yield warning.message
        elif not emitted:
            example = _escape_controls(warning.path.name)
            hint = "CLI " if channel == "mcp" else ""
            yield f"entities is empty in {count} files (e.g. {example}). Use {hint}--all-warnings."
            emitted = True
```

- [x] In `src/engmem/commands.py`, use a keyword-only opt-in in
  `_read_sessions`. Pass it only from `cmd_search`. Leave errors alone.

```python
for message in warning_messages(result.warnings, "cli" if summarize else None):
    print(f"warning: {message}", file=sys.stderr)
```

- [x] Run `pytest -q tests/test_search_warnings.py`. Expect green.

### 2 · Restore all details

- [x] Compare the old stderr from `roles` with the following search in the
  same mixed store. Expect exit 2 from the parser before adding the flag.

```python
code, out, err = run_search(store, "Settings", "--all-warnings", capsys=capsys)
assert code == 0 and out == compact_out and err == original_stderr
```

- [x] Keep `--all-repos` independent from the new search flag in
  `src/engmem/cli.py`. Preserve the four prefixes listed in the design.
  In `src/engmem/commands.py`, opt out of grouping on explicit request.

```python
search_parser.add_argument("--all-warnings", action="store_true",
                           help="show every load warning on stderr")
result, failure = _read_sessions(store, summarize=not args.all_warnings)
```

- [x] Run `pytest -q tests/test_search_warnings.py tests/test_multi_repo_scope.py`.
  Assert full names and order, identical stdout, unchanged old scope prefixes,
  and correct combinations with exact, role, repository and semantic flags.

### 3 · MCP, including read-only

- [x] Send two searches in one server, one by role. Repeat with read-only.
  Run `pytest -q tests/test_search_warnings.py -k mcp` and observe the
  individual lines for each request before the change. The final regression
  test uses the mixed 100-file case to cover the error and status lines too.

```python
requests = (rpc.tools_call_msg(1, arguments={"query": "Settings"}),
            rpc.role_tools_call_msg(2, query="Settings", role="decisions"))
code, replies, raw = rpc.run(store, *requests, read_only=read_only)
assert code == 0 and [r["id"] for r in replies] == [1, 2]
assert capsys.readouterr().err == 2 * (
    "engmem-mcp: entities is empty in 2 files (e.g. 5000-item.md). Use CLI --all-warnings.\n"
)
```

- [x] Apply the same opt-in to `src/engmem/mcp_server.py` solely in
  `_run_search_for_tool`. Preserve non-search diagnostics.

```python
result = _load_store_for_tool(store, summarize=True)
for message in warning_messages(result.warnings, "mcp" if summarize else None):
    print(f"engmem-mcp: {message}", file=sys.stderr)
```

- [x] Exercise errors, partial-load marker, JSON-RPC isolation and read-only
  side effects. Run `pytest -q tests/test_search_warnings.py tests/mcp tests/test_search_report.py`.
  Require zero failures. Check `git diff --check` and commit the tested change
  with `git commit -m "feat: summarize repeated empty entities warnings in search"`
  after staging only the five source files and the new tests.

## A1.4 · Acceptance

Repeat the baseline inputs with the same store path length. Compare CLI and MCP
streams, including expanded diagnostics and read-only search. Check the examples
in [the output contract](../../design/contracts/output.md#search-load-warnings)
and run the full suite on the final commit.
