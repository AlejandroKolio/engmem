# A3 Sensitive Input Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Keep recognizable newly supplied credentials out of temporary notes and journals while preserving local retrieval.

**Architecture:** Follow the [A3 policy](../specs/2026-12-27-sensitive-input-design.md). Share a pure checker between both transports. Guard common writers before staging and make logging conditional per read or search request.

**Tech Stack:** Python 3.11+, existing standard library and pytest. No external detection service.

### Task 1. Local detection

- [x] Create tests/test_sensitive.py. Assert that literal credentials are identified on their actual lines and safe examples pass. Include long near misses, exceptions, bare IDs, templates, quoted assignments and invented provider tokens. Run `python -m pytest -q tests/test_sensitive.py` and confirm the missing checker.
- [x] Add src/engmem/sensitive.py. Expose `check(**fields: str | None) -> Finding | None` with fixed internal field names and a value-free message. Keep the exception guard around the detection engine. Use a single shared finding to signal an unavailable check.
- [x] Rerun tests, review complexity and diagnostic content, check the diff and commit.

### Task 2. New writes

- [x] In tests/test_sensitive_writes.py, exercise refusal before stage, checkpoint publication and append. Assert no match in either stream, no new file, intact old bytes, clean retry and stale-version behavior on CLI and MCP. Confirm red with `python -m pytest -q tests/test_sensitive_writes.py`.
- [x] Guard create_draft and complete_draft in drafts.py, saving new notes in checkpoints.py, record in feedback.py and record_baseline in cost.py. Preserve existing error types. Check note IDs before the lock, leave reading old revisions alone. No settings change.
- [x] Run the new tests and existing checkpoint, write, feedback, baseline, version and concurrency suites. Check the diff and commit.

### Task 3. Retrieval

- [x] In tests/test_sensitive_retrieval.py assert normal retrieval, safe warnings, no new search telemetry or cost, unchanged selected repositories, read-only MCP and log recovery on the next clean call. Confirm red with `python -m pytest -q tests/test_sensitive_retrieval.py`.
- [x] Gate search_report.compose, read_report.compose_read and semantic search. Protect new parameters and echo paths including scope labels. Keep stored contents and scores intact. Limit supporting changes to commands.py, mcp_server.py, output.py and semantic.py as needed.
- [x] Verify ordinary, role, exact, semantic, strict and read-only modes plus the A2 suites. Check and commit.

### Task 4. Contracts and agent handoff

- [x] Review docs/guide.md, docs/privacy.md, ENGMEM-SPEC.md, SECURITY.md, the output and MCP contracts and save templates. Identify claims about unconditional logging, refused saves and manual fallback. Add a regression test for template instructions, observing red first.
- [x] Update affected instructions and documentation with limitations, corrections and examples. Ensure save refusals do not cause manual persistence or raw echo. Run documentation, template and installation tests before committing.

### Task 5. Acceptance

- [x] Replay synthetic input through CLI and real MCP stdio in isolated stores. Compare ordinary cases with the baseline and inspect disk after refusals. Verify recovery, error injection and concurrent changes.
- [x] Run focused tests on three Python versions, full regression with `ENGMEM_E2E_LARGE=3000`, cumulative review, clean restoration and local backlog validation.

## Local verification at 1157020

On macOS, 5,054 tests passed on Python 3.11 with the 3,000-document
scenario enabled. Two Windows-only tests skipped. All 1,267 focused
tests passed on each of Python 3.11, 3.12 and 3.13.

Synthetic CLI and stdio MCP probes covered write refusal, corrected retries,
stale updates, injected checker failure and recovery in both search modes.
A paused completion retained its bytes during a rejected second write.
A marker at the end of a long field, a case variant hidden by repository
deduplication and a query word in a weak match all have regression coverage.
Semantic tests used a local test double.

Across 24 ordinary and 24 strict subprocess cases the output, stderr, scope,
surfaced IDs and retained version paths matched 2c7da49 after normalizing
temporary paths. Explicit false matched ordinary search. The isolated wheel
included the checker and all five templates and passed two retry walkthroughs.
