# A4 Publication and Consent Implementation Plan

**Goal** — Document who can write and make the full agent save request explicit publication consent.

**Scope** — Keep permissions, CLI arguments, MCP schemas, storage and installed clients unchanged. An agent instruction applies when that workflow is followed. The version is computed from the existing draft. It cannot attest to a person's review of the proposed content. A future independent gate would need trusted approval bound to the exact proposed bytes and destination, checked at write time outside the caller's control. Leave that design decision open.

## A4.1 and A4.2 · Establish behavior

- [x] Exercise daily creation and completion via CLI and MCP stdio with a current, stale, missing and blank version. Verify byte preservation and direct read-only calls. Repeat on 1a72019.
- [x] Compare manual, suggest and auto-checkpoint events with direct checkpoint save and close on synthetic worktrees. Check stale revisions, reopen behavior, settings, the absence of session files and read-only search telemetry. Map checks to tests and instructions.
- [x] Identify the gap at 1a72019. Full save requests front matter edits and asks about supersession. Neither step requests publication of the finished document. Quick save already has a preview decision.

## A4.3 · Align the contract and enforce it in rendered instructions

- [x] Add tests/test_publication_consent.py and observe failure on the old instructions with `python -m pytest -q tests/test_publication_consent.py`. Check daily, research and combined copies with and without MCP. Assert the order of preview, request, decline and writes. Keep the quick-save contract. Guard the documentation boundary.
- [x] Update src/engmem/templates/engmem.save.md, its research render fixtures and README.md, docs/guide.md, ENGMEM-SPEC.md and relevant contracts together. Show the final document after preparing publication fields. Request an explicit yes before daily creation or research completion. On refusal or ambiguity stop. If the proposed text changes, seek new approval. Keep separate replacement checks, sensitive input refusals, version handling and template size limits.
- [x] Run template, managed write, docs, installation and end-to-end checks. Review the change against the requirements and then for quality. Repeat synthetic probes, run the full suite, verify the packaged instructions and restore from a local bundle.

## Local verification at 4d5d4ee

On macOS, 5,073 tests passed on Python 3.11 with the 3,000-document
scenario enabled. Two Windows-only tests skipped. All 763 focused
tests passed on each of Python 3.11, 3.12 and 3.13.

CLI and MCP stdio probes matched 1a72019, including version conflicts,
read-only calls, checkpoint revisions and capture events. In two separate
stores the same draft version permitted different valid final documents.

Checked packaged full and quick instructions in daily and research mode
for Claude, Codex, shared skills, Copilot CLI, Copilot IDE and MCP prompts.
These checks inspect instructions. An agent's compliance and an independent
authorization mechanism remain outside this verification.
