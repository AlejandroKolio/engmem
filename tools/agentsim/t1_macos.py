"""A local OS-level smoke check on macOS, with network disabled and no model."""

import importlib.metadata
import importlib.util
import json
import platform
import shutil
import sys
import tempfile
from pathlib import Path

from agentsim import t1_files
from agentsim.sandbox import Sandbox
from engmem.staging import version_of

POLICY = """
(version 1)
(deny default)
(import "dyld-support.sb")
(allow file-map-executable (literal (param "PYTHON")) (subpath (param "LIB")) (subpath (param "RUNTIME")) (subpath "/usr/lib") (subpath "/System/Library"))
(allow process-exec (literal (param "PYTHON")))
(allow sysctl-read)
(allow file-read*
    (subpath "/System/Library")
    (subpath "/usr/lib")
    (subpath "/private/var/db/timezone")
    (literal "/dev/urandom")
    (literal "/dev/null")
    (literal (param "PYTHON"))
    (subpath (param "LIB"))
    (subpath (param "RUNTIME"))
    (subpath (param "ROOT")))
(allow file-write* (subpath (param "ROOT")))
"""
FIRST = "20261230-retry-before"
SECOND = "20261230-retry-after"


def command(root: Path, probe: Path) -> list[str]:
    python = Path(sys.executable).resolve()
    params = dict(ROOT=root.resolve(), RUNTIME=probe.parent.resolve(), PYTHON=python,
                  LIB=(Path(sys.base_prefix) / "lib").resolve())
    policy = POLICY
    for i, parent in enumerate(root.resolve().parents):
        key = f"ANCESTOR{i}"
        params[key] = parent
        policy += f'(allow file-read-metadata (literal (param "{key}")))\n'
    flags = [part for key, path in params.items() for part in ("-D", f"{key}={path}")]
    return ["/usr/bin/sandbox-exec", *flags, "-p", policy, str(python), "-I", "-B", "-S", str(probe)]


def _runtime(directory):
    directory.mkdir()
    for package in ("engmem", "yaml", "mdurl", "markdown_it"):
        source = Path(importlib.util.find_spec(package).origin).parent
        shutil.copytree(source, directory / package, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    dist = importlib.metadata.distribution("engmem")
    info = directory / f"engmem-{dist.version}.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(dist.read_text("METADATA"), encoding="utf-8")
    probe = directory / "probe.py"
    probe.write_text('''import json, socket, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
if sys.argv[1] == "probe":
    paths = json.load(sys.stdin)
    blocked = []
    for key, value in paths.items():
        try:
            if key == "network":
                with socket.socket() as sock:
                    sock.bind(("127.0.0.1", 0))
            elif key == "cross_write":
                Path(value).write_text("wrong")
            else:
                Path(value).read_bytes()
        except PermissionError:
            blocked.append(key)
    print(json.dumps(blocked))
else:
    from engmem.cli import main
    raise SystemExit(main(sys.argv[1:]))
''', encoding="utf-8")
    return probe


def _check(base, external):
    box = Sandbox.create(base / "chain", inherit_env=False)
    checkout = box.ensure_checkout("intake-gateway")
    scratch = box.root / "tmp"
    scratch.mkdir()
    box.env.update(TMPDIR=str(scratch), TMP=str(scratch), TEMP=str(scratch), PATH="/usr/bin:/bin")
    probe = _runtime(base / "runtime")
    prefix = command(box.root, probe)

    def invoke(*args, text=None):
        done = box.run([*prefix, *args], cwd=checkout, stdin=text, timeout=30)
        if done.returncode:
            raise RuntimeError(f"restricted {args[0]} failed ({done.returncode}): {done.stderr.strip()}")
        return done.stdout

    sentinels = {k: str(base / k) for k in ("other_home", "other_store", "answer_key", "cross_write")}
    sentinels["outside_base"] = str(external / "marker")
    for path in sentinels.values():
        Path(path).write_text("private", encoding="utf-8")
    link = checkout / "outside"
    link.symlink_to(sentinels["outside_base"])
    sentinels["symlink"] = str(link)
    blocked = json.loads(invoke("probe", text=json.dumps(dict(sentinels, network=None))))
    if blocked != [*sentinels, "network"] or Path(sentinels["cross_write"]).read_text() != "private":
        raise RuntimeError(f"incomplete isolation: denied {blocked}")

    def engmem(*args, text=None):
        return invoke(*args, "--store", str(box.store), text=text)

    def write(name, body, extra=""):
        draft = f"---\nid: {name}\nstatus: draft\nmode: daily\n---\n"
        note = (f"---\nid: {name}\ntitle: T\ndate: 2026-12-30\nstatus: active\nmode: daily\n{extra}---\n\n"
                f"## Decision Log\n\n{body}\n\n## Reuse Log\n\nPrior docs used: none.\n")
        engmem("draft", "create", name, text=draft)
        engmem("draft", "complete", name, "--expected-version", version_of(draft.encode()), text=note)
        return version_of(note.encode())

    def count():
        return t1_files.snapshot("E", checkout, box.store).current_records

    version = write(FIRST, "Keep 37 minutes.")
    before = count()
    if f"{FIRST}@{version}" not in engmem("read", FIRST):
        raise RuntimeError("initial version not visible")
    write(SECOND, "From 37 to 52 minutes.", f"supersedes: {FIRST}@{version}\n")
    pending = count()
    engmem("supersede", FIRST, "--by", SECOND, "--expected-version", version)
    counts = dict(before=before, pending=pending, after=count())
    current = "to 52 minutes" in engmem("read", SECOND)
    superseded = SECOND in engmem("read", FIRST)
    if list(counts.values()) != [1, 2, 1] or not (current and superseded):
        raise RuntimeError("replacement did not survive process boundaries")
    return dict(mode="synthetic", macos=platform.mac_ver()[0], provider_calls=0, records=counts, blocked=blocked,
                read_current=current, old_superseded=superseded)


def run():
    if sys.platform != "darwin":
        raise NotImplementedError("requires macOS sandbox-exec")
    with tempfile.TemporaryDirectory(prefix="engmem-isolation-") as directory:
        with tempfile.TemporaryDirectory(prefix="engmem-external-") as external:
            return _check(Path(directory).resolve(), Path(external).resolve())


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
