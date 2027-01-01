# Security Policy

## Supported versions

engmem is pre-1.0. Only the latest commit on `main` is supported; fixes land there
and are not backported.

## Reporting a vulnerability

Never put details of a vulnerability in a public issue, discussion or pull request.

1. Open the repository's [Advisories page](https://github.com/AlejandroKolio/engmem/security/advisories)
   while signed in to GitHub. If it shows **Report a vulnerability**, use that button.
   The report is private.
2. If the button is missing, private reporting is off. It was off when checked on
   1 January 2027. [Open a blank issue](https://github.com/AlejandroKolio/engmem/issues/new)
   titled `Private security contact request`. Write only that you need a private channel.
   Include no details, such as the affected command, version, impact, logs or store content.
3. Wait until **Report a vulnerability** appears or the repository owner, `AlejandroKolio`,
   names a private channel in that issue. Check that the reply comes from that account.
   Ignore contacts offered by anyone else. Keep the details to yourself until then.

You can check the setting yourself. `true` means the button is available.

```bash
gh api repos/AlejandroKolio/engmem/private-vulnerability-reporting --jq .enabled
```

Once you have a private channel, include what you did, what happened, and what you
expected. A failing test or a minimal synthetic store that reproduces the problem is
worth more than a description.

Expect an acknowledgement within a week. Please keep a valid report private until a fix
is on `main`.

## Threat model

engmem reads and writes markdown on the machine it runs on. It has two runtime
dependencies (`pyyaml` and `markdown-it-py`), no server, and makes no network calls — `tests/conftest.py` blocks
sockets for the whole suite so a new call cannot be added unnoticed.

The [sensitive input check](docs/privacy.md#sensitive-input) is a local safeguard
for common credential formats in new input. A finding or a checker failure blocks
covered writes and suppresses retrieval logs. It cannot guarantee that a store is
free of secrets. Protect notes, versions, local logs and caches as private data.
Use synthetic examples in reports about missed detections or disclosure.

That shapes what counts as a vulnerability here. Anything that moves store content
off the machine, or reaches outside the configured store directory, is in scope:

- a search, install, or MCP path that opens a socket
- a path traversal that reads or writes outside the store
- a document whose contents can execute code when parsed or rendered
- a write tool that modifies a file the user did not point it at

Out of scope: what you choose to put in your own store, and the contents of a store
you have deliberately committed to a repository. engmem cannot tell a public note
from a private one — that judgement is yours, before the file is written.

## What the published package is built from

The release workflow builds the sdist and wheel PyPI publishes from pinned inputs only:

- every GitHub Action is pinned to a commit;
- uv is the newest version whose checksum ships in that pinned `setup-uv`, not the latest at run
  time;
- the build backend (hatchling and its dependencies) comes from `.github/build-constraints.txt`
  by version and hash;
- the build job restores no cache, and builds with a uv-managed Python 3.11 (`--managed-python`),
  whose download uv checks against a hash of its own, never an interpreter from the runner image.

Not locked: the editable install CI's test jobs and the release's test job make
(`uv sync`, `uv run`) builds the project with an unpinned hatchling. It cannot reach the published
artifact, which the build job makes on its own runner, but it is unpinned third-party code running
in CI with a read-only token.

## Windows is checked less than Linux and macOS

CI runs the whole suite on Windows, but about fifty of its tests are skipped there, and some
guarantees are weaker there or absent:

- **No `dir_fd` opens.** On Linux and macOS a read or an append inside the store opens each
  path component relative to the one before, with `O_NOFOLLOW`, so a link swapped in at any
  depth makes the open fail. Windows has no such open. engmem checks each component with
  `lstat`, opens the file by name, and afterwards confirms the name is still the file it
  opened. Two races remain: a directory above a file swapped for a junction between the check
  and the open is read through, and a link swapped in for a log that does not exist yet can
  leave an empty file outside the store. Tests of the `dir_fd` path are skipped there; the
  fallback path itself runs on every platform, switched on by the tests.
- **No private file modes.** On Linux and macOS a new document, its staged copy and a Claude
  Desktop config engmem creates are `0600`, and a rewrite keeps the file's mode. On Windows
  `chmod` only sets the read-only bit, so these files get the permissions of their folder.
  Those tests are skipped there.
- **No unwritable-store tests.** The tests that make a store, a log or a config unwritable and
  check what engmem reports are skipped, because `chmod` there only sets the read-only bit,
  which stops neither reads nor creating files in a directory. The code paths exist; they are
  not exercised on Windows.
- **Appends take a lock.** On Windows `O_APPEND` is a seek and a write, so log appends run under
  a lock directory in the store; a lock left by a killed process blocks that log until it is
  removed by hand.

Symlinks and junctions themselves are tested on Windows. The details and the reasons are in
`docs/design/contracts/runtime.md`, "Reads stay inside the store" and "Logs are written inside
the store". A report that turns either race into a read or a write outside the store is in
scope.
