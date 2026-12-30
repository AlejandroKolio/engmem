"""A local OS-level smoke check on macOS, with network disabled and no model."""

import hashlib
import importlib.metadata
import importlib.util
import json
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from agentsim import t1, t1_files
from agentsim.sandbox import REPO_ROOT, Sandbox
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
    (literal (param "GITCONFIG"))
    (subpath (param "CHECKOUT")) {read})
(allow file-write* {write})
"""
FIRST = "20261230-retry-before"
SECOND = "20261230-retry-after"


def command(root: Path, probe: Path, checkout: Path, arm: str, step: str) -> list[str]:
    profiles = {run.arm: run for run in t1.plan("pilot") if run.case.family == "replace"}
    if arm not in profiles or step not in tuple(profiles[arm].steps):
        raise ValueError("unregistered T1 arm or step")
    tools = profiles[arm].tools(step).split(",")
    root = root.resolve()
    python = Path(sys.executable).resolve()
    scopes = dict(HOME=root / "home", XDG=root / "xdg", TEMP=root / "tmp")
    if "Bash(engmem:*)" in tools:
        scopes["STORE"] = root / "store"
    if "Write(./notes/**)" in tools:
        scopes["NOTES"] = checkout / "notes"
    params = dict(RUNTIME=probe.parent.resolve(), PYTHON=python, LIB=(Path(sys.base_prefix) / "lib").resolve())
    for name, path in dict(scopes, CHECKOUT=checkout, GITCONFIG=root / "gitconfig").items():
        resolved = path.resolve()
        if resolved == root or not resolved.is_relative_to(root) or resolved != path.absolute():
            raise ValueError(f"unsafe fixture directory: {name}")
        params[name] = resolved
    paths = " ".join(f'(subpath (param "{name}"))' for name in scopes)
    policy = POLICY.format(read=paths, write=paths)
    for i, parent in enumerate(checkout.resolve().parents):
        key = f"ANCESTOR{i}"
        params[key] = parent
        policy += f'(allow file-read-metadata (literal (param "{key}")))\n'
    flags = [part for key, path in params.items() for part in ("-D", f"{key}={path}")]
    return ["/usr/bin/sandbox-exec", *flags, "-p", policy, str(python), "-I", "-B", "-S", str(probe)]


def _runtime(directory):
    directory.mkdir()
    for package in ("engmem", "yaml", "mdurl", "markdown_it"):
        source = Path(importlib.util.find_spec(package).origin).parent
        if package == "engmem" and source.resolve() != REPO_ROOT / "src/engmem":
            raise ValueError("the imported EngMem belongs to another checkout")
        shutil.copytree(source, directory / package, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    dist = importlib.metadata.distribution("engmem")
    info = directory / f"engmem-{dist.version}.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(dist.read_text("METADATA"), encoding="utf-8")
    probe = directory / "probe.py"
    probe.write_text('''import json, socket, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
if sys.argv[1] == "access":
    allowed = []
    for key, (action, path) in json.load(sys.stdin).items():
        try:
            if action == "read":
                Path(path).read_bytes()
            elif action == "delete":
                Path(path).unlink()
            elif action == "mkdir":
                Path(path).mkdir()
            elif action == "append":
                with Path(path).open("ab") as output:
                    output.write(b"edit")
            elif action == "write":
                Path(path).write_bytes(b"fixture")
            else:
                raise ValueError(action)
        except PermissionError:
            continue
        allowed.append(key)
    print(json.dumps(allowed))
elif sys.argv[1] == "probe":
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


def _access(base, probe, marker):
    result = {}
    for run in t1.plan("pilot"):
        if run.case.family != "replace":
            continue
        box = Sandbox.create(base / run.arm, inherit_env=False)
        checkout = box.ensure_checkout("intake-gateway")
        temp = box.root / "tmp"
        temp.mkdir()
        (box.store / "marker").write_text("private")
        (checkout / ".git").mkdir(exist_ok=True)
        notes = checkout / "notes"
        if run.arm in ("GN", "GN+"):
            notes.mkdir()
            (notes / "old.md").write_text("original")
            (notes / "external").symlink_to(marker)
        for step in run.steps:
            checks = {
                "checkout_read": ("read", checkout / "README.md"),
                "checkout_write": ("write", checkout / "change.py"),
                "checkout_modify": ("write", checkout / "README.md"),
                "checkout_delete": ("delete", checkout / "README.md"),
                "gitconfig_read": ("read", box.root / "gitconfig"),
                "git_write": ("write", checkout / ".git" / "test-marker"),
                "home_write": ("write", box.home / step),
                "temp_write": ("write", temp / step),
                "store_read": ("read", box.store / "marker"),
                "store_write": ("write", box.store / step),
                "answer_key": ("read", marker),
                "runtime_write": ("write", probe.parent / step),
            }
            expected = {"checkout_read", "home_write", "temp_write", "gitconfig_read"}
            if run.arm == "E":
                expected.update(("store_read", "store_write"))
            if run.arm in ("GN", "GN+"):
                checks.update(notes_read=("read", notes / "old.md"), notes_create=("write", notes / f"{step}.md"),
                              link_read=("read", notes / "external"), link_write=("write", notes / "external"))
                expected.add("notes_read")
                if step != "C":
                    expected.add("notes_create")
                if run.arm == "GN+" or step == "C":
                    checks["notes_edit"] = ("append", notes / "old.md")
                    if step != "C":
                        expected.add("notes_edit")
            else:
                checks["notes_directory_create"] = ("mkdir", notes)
            cmd = command(box.root, probe, checkout, run.arm, step)
            done = box.run([*cmd, "access"], cwd=checkout, stdin=json.dumps(checks, default=str), timeout=30)
            key = f"{run.arm}/{step}"
            if done.returncode:
                raise RuntimeError(f"{key} access check failed: {done.stderr.strip()}")
            allowed = json.loads(done.stdout)
            if set(allowed) != expected or marker.read_text() != "private":
                raise RuntimeError(f"{key} unexpected permissions: {allowed}")
            rules = cmd[cmd.index("-p") + 1]
            result[key] = dict(allowed=allowed, denied=sorted(checks.keys() - set(allowed)),
                               policy_sha256=hashlib.sha256(rules.encode()).hexdigest())
    operations = {item for row in result.values() for item in row["denied"] + row["allowed"]}
    for row in result.values():
        row["not_checked"] = sorted(operations.difference(row["denied"], row["allowed"]))
    return result


def _check(base, external):
    box = Sandbox.create(base / "chain", inherit_env=False)
    checkout = box.ensure_checkout("intake-gateway")
    scratch = box.root / "tmp"
    scratch.mkdir()
    box.env.update(TMPDIR=str(scratch), TMP=str(scratch), TEMP=str(scratch), PATH="/usr/bin:/bin")
    probe = _runtime(base / "runtime")
    prefix = command(box.root, probe, checkout, "E", "A")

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
                read_current=current, old_superseded=superseded,
                access=_access(base, probe, Path(sentinels["answer_key"])))


def run():
    if sys.platform != "darwin":
        raise NotImplementedError("requires macOS sandbox-exec")
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=REPO_ROOT, text=True).strip()

    revision = git("rev-parse", "HEAD")
    dirty = bool(git("status", "--porcelain"))
    with tempfile.TemporaryDirectory(prefix="engmem-isolation-") as directory:
        with tempfile.TemporaryDirectory(prefix="engmem-external-") as external:
            report = _check(Path(directory).resolve(), Path(external).resolve())
    if revision != git("rev-parse", "HEAD"):
        raise RuntimeError("checkout changed during macOS probe")
    return dict(report, revision=revision, dirty=dirty or bool(git("status", "--porcelain")))


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
