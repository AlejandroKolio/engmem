# First decision · D2

**Goal** — From a fresh installation, find the reason and source of a decision in a new
session. Give a reader without a coding agent a working demo and a clear stopping point.

**Baseline** — At 0b75d98 the root help lists 24 commands. Both the 0.5.0 release and
the development wheel can report 0.5.0. Only the development build lists retry in
`engmem walkthrough --help`. The two example notes disappear after the demo. They cannot
be the first search result in the user's own store.

**Design** — Start with one reproducible uv path, keep other installation methods and
clients accessible, and give the root help a short introduction before the command list.
Keep the existing demo and quick-start anchors. Use the existing commands and save
instructions. No new subcommands, permission changes, prompts, storage or dependencies.

## D2.2 · First run

- [x] Add tests/test_first_decision.py. Run `python -m pytest -q tests/test_first_decision.py`
  on the original code. Check the help order and working commands, the version-specific
  instructions, the empty store and a way to find the saved decision. Keep other tests intact.
- [x] In README.md and docs/guide.md connect installation, feature detection, the tagged
  0.5.0 checkout or installed demo, one client, doctor, review and quick save, and a fresh
  search with a source check. Keep shell commands distinct from agent prompts. Include
  recovery from a missing or shadowed executable and distinguish an empty store from an
  error or a different store. Avoid inventing a project decision from the temporary demo.
- [x] In src/engmem/cli.py add a concise path to root help. Verify that ordinary parsing,
  help exits, the existing set of commands and MCP output stay intact. Run the new tests
  with tests/test_docs_match_the_code.py, tests/test_cli.py, tests/test_readme_demo.py
  and tests/test_walkthrough_retry.py. Review requirements and quality in that order.

## D2.3 · Verification

- [x] Run the documented steps in disposable profiles for the released package and a
  freshly built wheel outside the checkout. Verify PATH recovery, empty-store warnings,
  installed client instructions, and a synthetic approved decision through draft create,
  completion, search and read in separate processes. Check both example clients and the
  release demo at its exact tag. Record timings and any intervention without user transcripts.
- [x] Run the full suite with the 3,000-document scenario, focused checks on Python 3.11–3.13,
  and packaging checks. Distinguish machine timings and scripted saves from live usability
  tests. Leave the two-minute hypothesis for a human pilot.

## Local verification at 0ed1a8e

On macOS, 5,082 tests passed with the 3,000-document scenario enabled. Two
Windows-only cases skipped. All 528 focused tests passed on Python 3.11, 3.12
and 3.13. The four first-run tests failed on 0b75d98 and passed on this branch.

Validated the published package from uv, pipx and Homebrew, a local wheel,
an editable uv installation and a pipx checkout installation. Each ran in two
fresh profiles. The Codex profile used its configured MCP server. The Claude
Code profile used the CLI. Scripted writes to disposable stores recovered a
real synthetic commit and its reason in new processes. Also checked missing
executables, empty stores, mismatched store paths, managed and custom MCP
entries, the release fallback in Bash and Zsh and the installed retry demo.

No live model or human was timed. The first-time user study remains open.
