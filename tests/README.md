# Adding a test

- **Fixtures** (`conftest.py`): `store` is an empty store (`store/sessions/`), `fixture_store` a copy of `fixtures/sessions/`, `env` a redirected HOME plus a project cwd. A module that needs another layout defines its own `store`, which wins.
- **Helpers** live in `support/`: `search` (`run_search`, `cli_search`, `mcp_search`), `rpc` (the in-process MCP harness and `McpClient`; import the module, `from support import rpc`), `docs` (`ACTIVE_CONTENT`, `DRAFT_CONTENT`, `write_file`, `replaced`), `fs` (`entry_names`, `without_access`), `platform` (skip markers), `paths` (`TESTS_DIR`, `REPO_ROOT`; never build paths from `__file__`).
- **Variants** of a shared document go through `docs.replaced`, which fails if the text it replaces is gone. A document whose exact bytes are the point of the test (CRLF, BOM) stays a literal.
- **Never import another test module**; shared code belongs in `support/`. Basenames must stay unique across `tests/` and its folders.
- **The e2e harness** lives in `tools/agentsim/` (importable here: `tools` is on the test path) and its tests in `e2e/`, all marked `e2e`. They run the smoke plan by default; `ENGMEM_E2E_FULL=1` runs every profile on every class, and `ENGMEM_E2E_LARGE=<documents>` the large tier (contracts/e2e.md).
- `conftest.py` also holds the autouse safety net (no network, real user files untouched, isolated cache); do not work around it.

## Running the suites

Plain `pytest` collects both suites. Every CI matrix entry requires both commands.
Run them from the repository root. Keep the globs quoted so pytest handles
them on every platform.

```sh
uv run --locked --group dev --no-editable --reinstall-package engmem pytest --ignore-glob="tests/e2e/test_t1*.py"
uv run --locked --group dev pytest tests/e2e -o "python_files=test_t1*.py"
```

The first command rebuilds and installs the current wheel for the CLI, MCP
and Layer 1 smoke tests. Keep `--reinstall-package engmem` so edits under
`src/` take effect even when the project metadata is unchanged.

Reserve `tests/e2e/test_t1*.py` for the second command,
which tests the [offline T1 harness](../docs/design/contracts/t1-offline.md)
for frozen product `611b941`. Both suites include `e2e` tests.

To check the split, compare the node IDs from `pytest -q --collect-only`
with those from each command with `-q --collect-only` added. Every ID must
occur in exactly one suite.
