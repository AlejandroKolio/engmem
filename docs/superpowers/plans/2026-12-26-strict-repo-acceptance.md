# A2.4 Strict Repository Search Acceptance Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Document strict scope and check compatibility against 462c012.

**Architecture:** Keep the A2.2 search rules and A2.3 interfaces. Verify the limits of a single search separately from direct reads. Compare CLI and MCP results, citations and retained versions using fresh stores.

**Tech Stack:** Python 3.11+, argparse, pytest, MCP over stdio.

Use [the approved design](../specs/2026-12-26-strict-repo-search-design.md) throughout.

### Task 1. User guidance and boundary tests

- [x] In `tests/test_strict_cli.py`, normalize whitespace in `search --help` and check for `requires --repo` and the warning limit. Exercise a visible note mentioning another service, and direct `read 2702-new` after a strict search. Check hidden successor versions and citations before read. Extend long-name and wide-result budget coverage in `tests/test_multi_repo_scope.py` to strict mode.
- [x] Run `python -m pytest -q tests/test_strict_cli.py tests/test_multi_repo_scope.py`. Confirm the help assertion fails for the missing guidance. Investigate any other failures before editing production code.
- [x] Update search help in `src/engmem/cli.py` and repository search in `docs/guide.md`. Show `engmem search Settings --repo svc-alpha --strict-repo`, defaults, shared records, diagnostics including --all-warnings, both MCP tools, tools/list preflight and marker. Explain old servers, no broader retry, allowed content, direct reads and isolation.
- [x] Repeat tests plus `tests/test_docs_match_the_code.py`, inspect help, run `git diff --check` and commit only these files.

### Task 2. Normative contracts

- [x] Inspect `ENGMEM-SPEC.md` and `docs/design/contracts/{scoring,output,mcp-server}.md` for claims about whole-store resolution, warnings and repository selection. Compare each claim with code and tests.
- [x] Amend those four files. Document ordinary defaults, strict selection, redirects, drafts, shared links and anchors, metadata, diagnostics, aggregates, scope.strict_repo and version attribution. Cover both MCP modes, schema discovery before querying, validation including null, -32602, single-call scope and no broader retry. Update `docs/design/contracts/provenance.md` only if a claim there needs qualification.
- [x] Run `python -m pytest -q tests/test_docs_match_the_code.py tests/test_strict*.py tests/mcp/test_strict_repo_mcp.py tests/mcp/test_tool_descriptions.py`. Inspect the documented examples, check `git diff --check` and commit the contracts.

### Task 3. Acceptance

- [x] Compare 24 ordinary cases with 462c012 and exercise the corresponding strict cases. Confirm both tool schemas and the 10,028 byte budget.
- [x] Run focused tests on Python 3.12 and 3.13 and the full suite with `ENGMEM_E2E_LARGE=3000 python -m pytest -q -n 3 --dist=loadfile` on Python 3.11. Review the cumulative diff.
- [x] Record results and verify recovery from a local bundle. Update the local backlog with the evidence and delivery status.

## Verification at 3e57d15

On macOS, 4,867 tests passed on Python 3.11 with the 3,000-document
scenario enabled. Two Windows-only tests were skipped. All 809 focused tests
passed on each of Python 3.11, 3.12 and 3.13. An additional run against
the unmodified search and read-only tests selected from 462c012 passed
all 238 cases.

Across 24 ordinary subprocess cases, output, stderr, scope, surfaced IDs
and retained version paths matched 462c012 after normalizing temporary
paths. Passing false explicitly to MCP preserved the same results. All
24 strict checks passed. The two optional boolean fields and description
edits leave the tool list at 10,023 bytes within the 10,028-byte limit.
