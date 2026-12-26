# A2.3 Strict Repository Interfaces Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Enable the approved strict repository contract in CLI search and both MCP search tools.

**Architecture:** Validate one named scope before loading the store. Pass it to A2.2's diagnostic helpers before printing any file information, then reuse it for search and recording. Keep the existing semantic and read-only policies.

**Tech Stack:** Python 3.11+, argparse, JSON-RPC, pytest.

---

Start at 4982598 with the locked development environment active. Use the
[approved design](../specs/2026-12-26-strict-repo-search-design.md) and
the internal helpers verified in [A2.2](2026-12-26-strict-repo-search.md).
Each task ends with focused tests, diff inspection and a local commit.
Keep the feature branch local through A2.4.

### Task 1 · CLI validation and diagnostics

**Files** — `src/engmem/cli.py` owns the option, `src/engmem/commands.py`
validates scope and emits diagnostics. Create `tests/test_strict_cli.py`.
Extend `tests/test_semantic.py` using its existing encoded fixture.

- [x] Begin with these CLI cases, importing `pytest`, `main` from
  `engmem.cli`, and `ALPHA, BETA, note` from `test_strict_repo`.

```python
@pytest.mark.parametrize("detail", [[], ["--all-warnings"]])
def test_strict_cli(tmp_path, capsys, detail):
    note(tmp_path, "2701-old", status="superseded", successor="2702-new")
    note(tmp_path, "2702-new", BETA, word="BetaOnly", entities="[]")
    (tmp_path / "beta-stray.md").touch()
    assert main(["search", "Settings", "--st", str(tmp_path), "--strict-repo",
                 "--repo", ALPHA, *detail]) == 0
    out, err = capsys.readouterr()
    assert "scope: strict repo svc-alpha " in out
    assert "2701-old: superseded (successor unavailable)" in out
    assert all(x not in out + err for x in ("2702-new", BETA, "BetaOnly", "beta-stray"))
    assert not (tmp_path / "versions" / "2702-new").exists()


@pytest.mark.parametrize("options", [[], ["--unscoped"], ["--all-repos"],
                                    ["--repo", ALPHA, "--repo", " "]])
def test_invalid_scope(tmp_path, capsys, options):
    assert main(["search", "Settings", "--store", str(tmp_path),
                 "--strict-repo", *options]) == 2
    out, err = capsys.readouterr()
    assert "--repo" in out and "store not found" not in out + err
    assert not list(tmp_path.iterdir())
```

- [x] Add semantic candidate and incomplete-scan controls to the semantic
  suite. Check legacy `--st` without strict mode on the same CLI fixture.

```python
def test_strict_semantic(store, encoded, capsys):
    record(store, "signal-one", "lamp")
    record(store, "signal-hidden", "beacon", repo="south")
    assert search(store, "--repo", "north", "--strict-repo") == 0
    out, err = capsys.readouterr()
    assert "scope: strict repo north " in out and "signal-one" in out
    assert "signal-hidden" not in out + err and len(encoded) == 1
    (store / "sessions" / "unreadable.md").mkdir()
    assert search(store, "--repo", "north", "--strict-repo") == 2
    out, err = capsys.readouterr()
    assert "complete store scan" in out and "unreadable.md" not in out + err
```

```python
def test_store_abbreviation(tmp_path, capsys):
    note(tmp_path, "2701-hit")
    assert main(["search", "Settings", "--st", str(tmp_path)]) == 0
    assert "2701-hit" in capsys.readouterr().out
```

- [x] Run `python -m pytest -q tests/test_strict_cli.py tests/test_semantic.py -k 'strict or abbreviation'`.
  Expect unrecognized option failures before the change.
- [x] Add the option outside the exclusive group. Immediately after
  `_add_store_option(search_parser)`, preserve the old short spelling
  without changing other parsers. Follow the existing abbreviation pattern.

```python
search_parser.add_argument(
    "--strict-repo", action="store_true",
    help="keep links and generated metadata within the selected --repo names",
)
options = search_parser._option_string_actions
options["--st"] = options["--store"]
```

- [x] At the start of `_search_scope`, reject unnamed modes before their
  existing early returns. The exclusive group already rejects simultaneous
  named and unnamed choices. Keep blank-name rejection and change the
  last return to `return Scope(repos=names, strict_repo=args.strict_repo), 0`.

```python
if args.strict_repo and not args.repo:
    fail("engmem search: --strict-repo requires --repo NAME")
    return None, 2
```

- [x] Import `search_diagnostics` and `stray_errors` from search_report.
  Add the optional keyword `scope: Scope | None = None` to `_read_sessions`
  and `_report_strays`. Replace the load in the former and its call in
  `cmd_search`. Preserve the existing semantic complete-scan guard.

```python
result = search_diagnostics(load_store(sessions_dir), scope)
```

```python
result, failure = _read_sessions(store, summarize=not args.all_warnings, scope=scope)
```

- [x] In `_report_strays` filter errors before printing and restrict the
  existing block that lists file names to non-strict searches. Return the
  original list for aggregate counting. In `cmd_search` call
  `_report_strays(store, scope=scope)`. Keep ordinary exceptions unchanged.
  Cover strict scan failure without including its exception text.

```python
try:
    strays, scan_errors = stray_documents(store)
except OSError:
    if scope is None or not scope.strict_repo:
        raise
    strays, scan_errors = [], ["incomplete stray file scan"]
scan_errors = stray_errors(scan_errors, scope)
if strays and not (scope and scope.strict_repo):
```

- [x] Verify ordinary commands and strict cases pass, then commit.

```bash
python -m pytest -q tests/test_strict_cli.py tests/test_semantic.py tests/test_search_warnings.py tests/test_walkthrough_retry.py tests/test_repo_scope.py tests/test_multi_repo_scope.py tests/test_stray_docs.py
git diff --check
git add src/engmem/cli.py src/engmem/commands.py tests/test_strict_cli.py tests/test_semantic.py
git commit -m "feat: enable strict repository scope in CLI search"
```

### Task 2 · Both MCP search tools and the schema budget

**Files** — `src/engmem/mcp_server.py` validates and loads, `src/engmem/mcp_tools.py`
describes both tools, `tests/fixtures/mcp-tool-schemas.json` pins the schema.
Create `tests/mcp/test_strict_repo_mcp.py`.

- [x] Write the first tests. Exercise both advertised schemas and refusals
  before reading even an absent store.

```python
import pytest

from support import rpc
from test_strict_repo import ALPHA, BETA, note

TOOLS = ["engmem_search", "engmem_search_by_role"]


def call(n, name, **options):
    args = {"query": "Settings", **options}
    if name == TOOLS[1]:
        args["role"] = "decisions"
    return rpc.tools_call_msg(n, name=name, arguments=args)


@pytest.mark.parametrize("ro", [False, True])
def test_strict_schema(tmp_path, ro):
    listing = {"id": 1, "jsonrpc": "2.0", "method": "tools/list"}
    _, frames, _ = rpc.run(tmp_path, listing, read_only=ro)
    schemas = {t["name"]: t["inputSchema"] for t in frames[0]["result"]["tools"]}
    for name in TOOLS:
        prop = schemas[name]["properties"]["strict_repo"]
        assert prop["type"] == "boolean" and prop["default"] is False
        assert "strict_repo" not in schemas[name]["required"]


@pytest.mark.parametrize("name", TOOLS)
@pytest.mark.parametrize("ro", [False, True])
def test_refuse_before_loading(tmp_path, name, ro):
    invalid = [{}, {"unscoped": True}, {"all_repos": True}, {"repos": []},
               {"repo": " "}, {"repos": [ALPHA, " "]}, {"repos": [1]},
               {"repo": ALPHA, "all_repos": True}, {"repos": [BETA], "unscoped": True}]
    bad = [dict(strict_repo=True, **opts) for opts in invalid]
    bad += [dict(repo=ALPHA, strict_repo=v) for v in (None, 1, "true", [])]
    requests = [call(i, name, **args) for i, args in enumerate(bad, 1)]
    _, frames, _ = rpc.run(tmp_path, *requests, read_only=ro)
    assert len(frames) == len(bad)
    assert all(f["error"]["code"] == -32602 for f in frames)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("name", TOOLS)
@pytest.mark.parametrize("ro", [False, True])
def test_per_call_scope(tmp_path, name, ro, capsys):
    note(tmp_path, "2701-shared", f"{ALPHA}, {BETA}")
    note(tmp_path, "2702-new", BETA, word="BetaOnly", entities="[]")
    args = [{"repo": ALPHA, "strict_repo": True}, {"repo": ALPHA},
            {"repo": ALPHA, "strict_repo": False},
            {"repo": ALPHA, "repos": [ALPHA.upper(), BETA], "strict_repo": True},
            {"repos": [ALPHA], "strict_repo": True}]
    messages = [call(i, name, **opts) for i, opts in enumerate(args, 1)]
    _, frames, _ = rpc.run(tmp_path, *messages, read_only=ro)
    texts = [rpc.text(frame["result"]) for frame in frames]
    assert texts[0] == texts[4] and BETA not in texts[0]
    assert "scope: strict repo svc-alpha " in texts[0] and "2701-shared" in texts[0]
    assert texts[1] == texts[2] and BETA in texts[1]
    assert "scope: strict repos svc-alpha, svc-beta " in texts[3]
    assert capsys.readouterr().err.count("2702-new.md") == 3
    assert len(rpc.telemetry_lines(tmp_path)) == 5
    assert (tmp_path / "versions").exists() == (not ro)
```

- [x] Run `python -m pytest -q tests/mcp/test_strict_repo_mcp.py`. Expect
  a missing property and a server ignoring the new request parameter.
- [x] Extend `_SCOPE_PROPERTIES` and add the equivalent JSON property
  after `all_repos` in both search schema snapshots. Keep the 10,028-byte
  cap and all required instruction phrases. Shorten shared descriptions
  only where meaning survives. Measure with `test_tool_descriptions.py`.

```python
"strict_repo": {
    "type": "boolean", "default": False,
    "description": "Keep links within `repo` or `repos`.",
},
```

```json
"strict_repo": {"type": "boolean", "default": false}
```

Use these description values for session_id, repo, repos, unscoped,
all_repos and exact respectively. Keep the policy shared by both tools.

```text
Pass draft ID or search is unattributed.
Filter by repos, ignoring case.
Several repos only on user request.
Only records without repos. Use alone.
Show repos for all records. Use alone.
Whole phrase or ID, ignoring case and whitespace differences.
```

- [x] In `_search_scope` validate the new field before scope construction.
  Retain `_scope_names` type and blank checks, union and existing conflict
  detection. Reject a missing selection before the unnamed-mode returns.
  Keep the legacy null behavior for older fields. Change the named return
  to `return Scope(repos=tuple(names), strict_repo=strict)`.

```python
strict = args.get("strict_repo", False)
if not isinstance(strict, bool):
    raise _ProtocolError(INVALID_PARAMS, "invalid params: 'strict_repo' must be a boolean")
```

```python
if strict and not names:
    raise _ProtocolError(INVALID_PARAMS, "invalid params: 'strict_repo' requires 'repo' or 'repos'")
```

- [x] Import both diagnostic helpers from search_report. Extend
  `_load_store_for_tool` with `scope: Scope | None = None` as a keyword.
  Apply the first helper immediately after loading. In
  `_run_search_for_tool` call `_load_store_for_tool(store, summarize=True, scope=scope)`.
  Keep ordinary non-search callers unchanged.

```python
result = search_diagnostics(load_store(sessions_dir, _KEPT_DOCS), scope)
```

- [x] Keep the existing stray lookup, replace the exception handler, and
  sanitize before printing the issues or handing them to the composer.

```python
except OSError as exc:
    if scope and scope.strict_repo:
        return "error: could not scan for stray markdown files", True
    return f"error: could not scan {store} for stray markdown files: {exc}", True
stray_scan_errors = stray_errors(stray_scan_errors, scope)
```

- [x] Check every MCP suite and the transport compatibility tests. Require
  a green schema snapshot and budget test without changes to the cap.

```bash
python -m pytest -q tests/mcp tests/test_repo_scope.py tests/test_multi_repo_scope.py tests/test_search_report.py tests/test_search_warnings.py
git diff --check
git add src/engmem/mcp_server.py src/engmem/mcp_tools.py tests/fixtures/mcp-tool-schemas.json tests/mcp/test_strict_repo_mcp.py
git commit -m "feat: support strict repository search in both MCP modes"
```

### Task 3 · Cross-channel regression checks

**Files** — Create `tests/test_strict_transports.py`. Exercise public entry
points using the fixture from A2.2. Keep the tests independent of internal
search calls. Report any production gap with a failing case.

- [x] Compare both headings on fresh stores in CLI, MCP and read-only
  MCP with exact search on and off. Check the hidden target, generated
  metadata and evidence on disk.

```python
import json

import pytest

from engmem.cli import main
from support import rpc
from test_strict_repo import ALPHA, BETA, note


def run(root, channel, exact=False):
    if channel == "cli":
        args = ["search", "Settings", "--store", str(root), "--repo", ALPHA, "--strict-repo"]
        assert main(args + (["--exact"] if exact else [])) == 0
        return ""
    args = dict(query="Settings", repo=ALPHA, strict_repo=True, exact=exact)
    code, frames, raw = rpc.run(root, rpc.tools_call_msg(1, arguments=args),
                                read_only=channel == "read-only")
    assert code == 0 and not frames[0]["result"].get("isError")
    return raw


@pytest.mark.parametrize("channel", ["cli", "mcp", "read-only"])
@pytest.mark.parametrize("heading", ["Decision Log", "Cold-start primer"])
@pytest.mark.parametrize("exact", [False, True])
def test_hidden_target(tmp_path, capsys, channel, heading, exact):
    note(tmp_path, "2701-old", status="superseded", successor="2702-new")
    note(tmp_path, "2702-new", BETA, heading=heading, word="BetaOnly", entities="[Settings]")
    raw = run(tmp_path, channel, exact)
    out, err = capsys.readouterr()
    assert "2701-old: superseded (successor unavailable)" in raw + out
    row, = rpc.telemetry_lines(tmp_path)
    assert row["scope"]["strict_repo"] is True and row["surfaced"] == ["2701-old"]
    for token in ("2702-new", BETA, "BetaOnly"):
        assert token not in raw + out + err + json.dumps(row)
    assert not (tmp_path / "versions" / "2702-new").exists()
    assert (tmp_path / "cost.jsonl").exists() == (channel != "read-only")
```

- [x] Add cases for a visible prefix with a cycle, a missing edge or a
  return via beta. Check that hiding a target preserves an existing copy.

```python
@pytest.mark.parametrize("channel", ["cli", "mcp", "read-only"])
@pytest.mark.parametrize(("end", "marker"), [
    ("2701-old", "the chain loops back to 2701-old"),
    ("2702-new", "successor unavailable"),
    ("2709-missing", "successor unavailable"),
])
def test_chain(tmp_path, capsys, channel, end, marker):
    note(tmp_path, "2701-old", status="superseded", successor="2704-mid")
    note(tmp_path, "2704-mid", status="superseded", successor=end, word="Other")
    note(tmp_path, "2702-new", BETA, status="superseded", successor="2703-return", word="Other")
    note(tmp_path, "2703-return", word="Other")
    versions = tmp_path / "versions" / "2702-new"
    versions.mkdir(parents=True)
    prior = versions / "existing.md"
    prior.write_bytes(b"older search")
    raw = run(tmp_path, channel)
    out, err = capsys.readouterr()
    assert "2704-mid" in raw + out and marker in raw + out
    for target in ("2703-return", "2702-new", "2709-missing"):
        assert target not in raw + out + err
    assert list(versions.iterdir()) == [prior] and prior.read_bytes() == b"older search"
```

- [x] Verify on the feature branch. Expect all cases to pass. Run the
  probes with real subprocesses outside the unit suite, reviewing rows,
  stderr, help and byte budgets. Run the full suite in the system temp
  directory. A2.4 covers final documentation and release compatibility.

```bash
python -m pytest -q tests/test_strict_transports.py tests/test_strict_cli.py tests/mcp/test_strict_repo_mcp.py tests/test_strict_repo.py
git diff --check
git add tests/test_strict_transports.py
git commit -m "test: verify strict search boundaries across CLI and MCP"
```

## Verification at 200a6e4

On macOS, 4,862 tests passed on Python 3.11 and two Windows-only cases
were skipped. All 663 focused cases passed on Python 3.11, 3.12 and 3.13.
The MCP tool list measured 10,023 bytes against the existing 10,028-byte
cap. The schema keeps the warning about unattributed searches. Twenty-four
strict subprocess checks passed. Twenty-four ordinary results matched
4982598 after normalizing temporary paths. A2.4 remains open for the
documentation and final compatibility check.
