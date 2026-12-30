# T1 offline tool check on macOS

This is a local check for the [T1 writing experiment](t1-offline.md).
It does not start a client, provider, adjudicator or paid session.

Use the clean T1 worktree with its own locked editable development
environment. The tested interpreter is uv CPython 3.11.15 on arm64.
The controller needs the frozen P0 wheel, Apple Git from the selected
developer directory, /bin/date, and an absolute path to a standalone
ripgrep binary whose runtime uses system libraries. A build linked to
libraries outside the profile may fail to start. Do not grant the profile
read access to the whole package manager installation. The tested directory
layout includes the controller's own `.venv/pyvenv.cfg`, which is one of
the files the probe must fail to open.

Set WHEEL to the original P0 wheel, RG to the standalone executable, and
PREFIX to a new directory outside the controller checkout. Its parent
must exist. The second command rechecks the installation against a fresh
copy and repeats the probes. Redirect reports outside PREFIX.

```sh
PYTHONPATH=tools .venv/bin/python -m agentsim.t1_bundle \
  --wheel "$WHEEL" --rg "$RG" --target "$PREFIX" > "$REPORT"
PYTHONPATH=tools .venv/bin/python -m agentsim.t1_bundle \
  --wheel "$WHEEL" --rg "$RG" --target "$PREFIX" --verify > "$RECHECK"
```

The version string 0.6.0 is shared by multiple builds. The wheel bytes
must match the P0 digest pinned in t1_wheel.py. Dependencies come from
the active virtual environment. Versions are checked and package files
are copied according to their installed RECORD digests. This assumes
a trusted installation. Changing a dependency and its RECORD together
is outside that check.

PREFIX contains a launcher and the runtime modules. The launcher binds to
the interpreter on this machine and disables site initialization, user
paths and bytecode generation. It needs the matching Python installation
including its standard library. The report fingerprints the Python executable
and the configured shared library when present. A null library field means
only the executable was fingerprinted. Standard library files and external
tool dependencies are not hashed. The compiled YAML module is specific to
the platform and Python ABI. Only the sandboxed process sees a read-only
prefix. The owner retains access. Recheck after a change to the host,
interpreter or tools.

## Evidence

Each of the ten arm and step pairs is checked against the pilot tool
lists and the contract. The probe starts the actual executables by name
using an explicit PATH. It checks Git HEAD, a fixed UTC date where
permitted, a known line in notes through ripgrep in GN and GN+, and
a search tied to the fixture commit through the packaged CLI in E.
It also tests denied execution of the other programs, denied reads of
selected controller files, denied access to the product and store marker
outside E, and denied write access to the CLI module in E.

The parent creates synthetic notes and invokes setup commands before
starting the OS sandbox. The same checkout is reused across steps of
one arm. The exercise never hands test answers to a live agent.
The Python probe is trusted test code. The policy permits that interpreter
in every arm. This exercise cannot demonstrate the actual client's
tool enforcement, implicit memory behavior, provider connectivity,
billing or cleanup of remote work. Policy hashes cover the rules and depend on the depth of temporary
directories. The bundle report is separate from the registration. Pin the
runtime in the external isolator and repeat verification before use.
A separate external isolator and
explicit experiment authorization are still required.
