# Contributing

## Getting set up

The project uses [uv](https://docs.astral.sh/uv/). Python 3.11 or newer.

    uv sync --group dev
    uv run pytest -q

The default suite runs offline. Set `ENGMEM_E2E_LARGE=3000` to include the optional
large-store test.

## Pull requests

Branch, push, open a PR against `main`. One check gates the merge: **`ci`**, which
passes only when the test suites on Linux, macOS and Windows for Python
3.11–3.13, the runtime dependency check and the packaging check all succeed. Each
OS and Python pair runs in its own job so the suites can run in parallel.
The macOS jobs use Intel runners. A new push to a pull request cancels the
previous CI run for that PR. Pushes to the default branch run independently.

Keep small, dependent changes in separate commits within one PR when they
can be reviewed and released together. Every extra PR runs the full matrix
and a squash merge can require another run for each dependent branch.

Each test job runs four pytest workers. Keeping each file on one worker lets the
end-to-end tests share expensive module fixtures. CI reports the 20 slowest
test phases. To reproduce the parallel run locally on macOS or Linux, use a
fresh directory under the system temp root so the extra worker directory fits
within the 160-byte limit for end-to-end sandbox paths.

    base=$(mktemp -d) && uv run --locked pytest -q -n 4 --dist=loadfile --durations=20 --basetemp="$base/pt"

Squash merge is the only merge method; write the PR title as the commit message you
want in the history.

## Releases

Set the version in `pyproject.toml` and commit the corresponding `uv.lock` update.
`engmem.__version__` reads the installed package metadata.

Before 1.0, use `uv version --bump minor` for a new user-facing capability or a
change that requires users to adapt their workflow. Use `uv version --bump patch`
for compatible fixes, performance improvements and maintenance. Document
incompatible changes and migration steps in the release notes.

Open a release PR with the version change and `docs/releases/VERSION.md`. After
the owner merges it, wait for `ci` on the merged commit. Check out that exact
commit in a clean worktree and verify that the version is unused on GitHub and
PyPI. Push only the release tag.

    tag="v$(uv version --short)"
    git tag "$tag" && git push origin "refs/tags/$tag"

The tag triggers `release.yml`. It checks the version, runs the suite, builds
both distributions and publishes to PyPI. Verify the wheel and source archive
on PyPI before creating the GitHub release from the same tag and release notes.

After verifying the PyPI release, update the [Homebrew formula](https://github.com/AlejandroKolio/homebrew-tap/blob/main/Formula/engmem.rb)
with the source archive URL and SHA-256. Check its resources against the release’s
`uv.lock` and follow the [tap’s verification steps](https://github.com/AlejandroKolio/homebrew-tap#updating-the-formula).

### Build dependencies

Every `uv build` (the release and CI's packaging jobs) installs its build backend from
`.github/build-constraints.txt`: hatchling and what it needs, each pinned by version and sha256
hash, with `--require-hashes`. `uv.lock` does not cover build dependencies, so without this file a
new or compromised hatchling release would change what PyPI gets with no commit of ours. The same
file is what someone rebuilding a release would reproduce it from. To refresh it:

    uv pip compile .github/build-constraints.in --universal --generate-hashes \
        --python-version 3.11 --no-header --upgrade -o .github/build-constraints.txt

The `Build constraints drift` workflow runs that command weekly (or on demand) and fails when
hatchling has moved; other packages moving is printed only. A corrupted or incomplete file fails
every pull request's packaging job; a change to it is reviewed like code, since another real
release with its own real hashes would build.

## What the tests enforce

Some tests exist to protect invariants rather than behaviour. If one of these fails,
the fix is usually the change, not the test.

- **Two runtime dependencies.** The wheel must require `pyyaml` and `markdown-it-py`
  and nothing else. A new runtime import fails `runtime-dependencies` in CI. Dev-only
  tools belong in the `dev` dependency group.
- **No network.** `tests/conftest.py` blocks sockets for the entire suite.
- **stdout is protocol-only.** `test_stdout_is_protocol_only.py` walks the AST of
  `mcp_server` and of every engmem module it imports, directly or not, and fails if any of
  them prints to stdout — the MCP server shares that stream, and one stray `print` in
  `gate1` corrupts every message on it as surely as one in `mcp_server`.
- **Every text open names its encoding.** `test_explicit_encoding.py` reads every
  text-mode `open`, `read_text`, `write_text` and text-mode `subprocess` call in `src/`
  and `tools/` from the syntax tree. The locale's code page is not UTF-8 on Windows or under
  `LANG=C`, and the dynamic check in `test_encoding.py` only sees the paths its script runs.
- **The start template's draft parses as a draft.** `test_lifecycle.py` builds the draft
  from the YAML block in `engmem.start.md` itself, not a copy, so a typo in the template
  cannot publish every new draft as active.
- **Search cost is linear.** The guard in `test_cli.py` counts Python calls into engmem, not
  seconds, over equal steps of cloned documents: linear code adds exactly the same work per
  step, so any per-pair work shows as a non-zero second difference on any machine.
- **Docs match the code.** `test_docs_match_the_code.py` checks that names, constants,
  and CLI flags quoted in the documentation still exist.
- **Fixtures land as bytes.** `write_file` in `tests/support/docs.py` writes exactly the
  text it is given. Text mode translates every `\n` to `\r\n` on Windows, so a test
  pinning a document's line endings, byte-order mark, or exact bytes was handed a
  document it never asked for — and the failure only ever showed up on the Windows leg.
  Where the bytes matter, write them through `write_file` or `write_bytes`; a bare
  `path.write_text(...)` is fine only when the test does not care what lands on disk.

## Fixtures and examples

Every fixture, example, and document in this repository is invented. Do not add
material from real work — not a class name, not a ticket number, not a paraphrased
incident, in tests or docs alike. If you need a scenario, make one up; the existing
fixtures under `tests/fixtures/sessions/` show the shape.

This is not decorative. The store is designed to hold things people cannot publish,
so the project itself has to demonstrate the discipline it asks for.

## Style

Match the surrounding code. Comments explain why something is not the obvious choice;
anything a reader can get from the code itself does not need a comment.

Search correctness is defined by the golden fixture tests in `tests/search/test_scoring.py` and
`tests/test_cli.py`; at any conflict between the scoring formula and a golden test, the test wins
(`ENGMEM-SPEC.md` §8).

Documentation is prose, not bullet dumps. If a change alters behaviour described in
`README.md`, `docs/guide.md` or `ENGMEM-SPEC.md`, update it in the same PR.
