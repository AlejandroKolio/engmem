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

Each matrix job runs [two required suites](tests/README.md#running-the-suites)
separately. The first tests the current wheel, including CLI and MCP. The
second checks the offline T1 harness for frozen product `611b941`. Each uses
three pytest workers and reports the 20 slowest test phases. Keeping each
file on one worker lets the end-to-end tests share expensive module fixtures.

For a single parallel run of all tests against an editable install on macOS
or Linux, use a short temporary directory so the worker paths fit within the
160-byte sandbox limit.

    base=$(mktemp -d) && uv run --locked pytest -q -n 3 --dist=loadfile --durations=20 --basetemp="$base/pt"

Squash merge is the only merge method; write the PR title as the commit message you
want in the history.

## Releases

Set the version in `pyproject.toml` and commit the corresponding `uv.lock` update.
`engmem.__version__` reads the installed package metadata.

Before 1.0, use `uv version --bump minor` for a new user-facing capability or a
change that requires users to adapt their workflow. Use `uv version --bump patch`
for compatible fixes, performance improvements and maintenance. Document
incompatible changes and migration steps in the release notes.

Open a release PR with the version change and `docs/releases/VERSION.md`.
After the owner merges it, record the full merge SHA as the candidate. A merge
alone does not authorize publication.

1. Wait for successful `ci` on that exact commit. In a clean, detached checkout
   of the candidate, build both distributions with the release workflow's command.

    ```sh
    uv build --python 3.11 --managed-python --build-constraints .github/build-constraints.txt --require-hashes
    ```

   Review the sdist file list against the workflow allowlist. Check that the
   wheel contains the intended package files and templates.
   Check the version and release notes. Compare the candidate's `README.md` with
   the sdist copy and the description in the wheel's `METADATA`. Stop on any
   mismatch in the file lists, contents, description or version. Record the file
   names and SHA-256 digests for comparison after publication.
2. Refresh `origin/main` and review any commits since the candidate. Even a
   README-only change can affect what PyPI displays. The owner may keep the
   original SHA and defer those changes, or choose a new SHA. For a new SHA,
   repeat CI verification, review the release notes and version, rebuild and
   compare again. Stop if the diff is unexplained or the owner has not confirmed
   the exact SHA and tag.
3. Check the remote tag, GitHub releases (including drafts) and the version on
   PyPI immediately before tagging. Stop if the name is taken or any check is
   inconclusive. Confirm that the
   checkout still matches the approved full SHA and that the version in
   `pyproject.toml` matches the approved tag. Set `candidate` and `tag` to those
   two approved values. Push only that tag.

    ```sh
    test "$(git rev-parse HEAD)" = "${candidate:?}" &&
      state=$(git status --porcelain) &&
      test -z "$state" &&
      test "${tag:?}" = "v$(uv version --short)" &&
      git tag "$tag" "$candidate" &&
      git push --no-follow-tags origin "refs/tags/$tag"
    ```

The tag triggers `release.yml`. It checks the version, runs the suite, builds both
distributions and publishes to PyPI. Match the remote tag to the approved SHA
and compare both published files with the reviewed artifacts before creating
the GitHub release from that same tag and release notes.

If a push or upload fails, check the remote ref, workflow run and files already
on PyPI before deciding how to recover. Stop on a missing or different file,
an unavailable registry or an unexpected digest. Preserve the evidence for the
owner. Never move a published tag or blindly retry an upload. A version already
used for incorrect contents needs a new release decision and a new version.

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
