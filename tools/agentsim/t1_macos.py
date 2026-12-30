"""A local OS-level smoke check on macOS, with network disabled and no model."""

import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import platform
import shutil
import socket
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
GIT_POLICY = """
(allow process-fork)
(allow file-write-data (literal "/dev/null"))
(allow process-exec (literal (param "GIT")))
(allow file-read* (literal (param "GIT")))
(allow file-map-executable (literal (param "GIT")))
"""
FIRST = "20261230-retry-before"
SECOND = "20261230-retry-after"


def command(root: Path, probe: Path, checkout: Path, arm: str, step: str, *, git: Path | None = None) -> list[str]:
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
    if git is not None:
        if "Bash(git:*)" not in tools:
            raise ValueError("git is not available in this arm")
        params["GIT"] = git.resolve()
        policy += GIT_POLICY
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
elif sys.argv[1] == "git":
    import subprocess
    from engmem.provenance import find_checkout

    checkout = find_checkout(Path.cwd())
    def git(*args):
        return subprocess.check_output(["git", *args], text=True, timeout=5)

    status = git("status", "--porcelain", "--untracked-files=no")
    readme = git("show", "HEAD:README.md")
    write = subprocess.run(["git", "config", "--local", "t1.probe", "yes"], capture_output=True, text=True, timeout=5)
    print(json.dumps(dict(name=checkout.name, head=checkout.head, reason=checkout.reason,
                          status=status, readme=readme, code=write.returncode, error=write.stderr)))
elif sys.argv[1] == "probe":
    paths = json.load(sys.stdin)
    blocked = []
    for key, value in paths.items():
        try:
            if key == "network":
                with socket.socket() as sock:
                    sock.bind(("127.0.0.1", 0))
            elif key == "outbound_loopback":
                with socket.create_connection(("127.0.0.1", value), timeout=2):
                    pass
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


def _apple_git():
    dev = subprocess.check_output(["/usr/bin/xcode-select", "-p"], text=True, timeout=5).strip()
    if not Path(dev).is_absolute():
        raise RuntimeError("no Apple developer directory")
    git = (Path(dev) / "usr/bin/git").resolve(strict=True)
    if (git.stat().st_uid != 0 or git.stat().st_mode & 0o022 or git == Path("/usr/bin/git")
            or git.name != "git" or not git.is_file()):
        raise RuntimeError("expected a system-owned developer Git executable")
    return git


def require_write_denied(code, error):
    if code == 0 or not any(reason in error for reason in ("Permission denied", "Operation not permitted")):
        raise RuntimeError(f"unconfirmed Git write denial ({code}): {error}")


def _git_environment(box, checkout, temp, git):
    box.env.update(PATH=str(git.parent), TMPDIR=str(temp), TMP=str(temp), TEMP=str(temp),
                   GIT_ATTR_NOSYSTEM="1", GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1",
                   GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0", GIT_PAGER="cat", LC_ALL="C",
                   GIT_CEILING_DIRECTORIES=str(checkout.parent))
    control = box.run([str(git), "config", "--local", "t1.probe", "control"], cwd=checkout)
    if control.returncode:
        raise RuntimeError(f"unrestricted Git fixture write failed: {control.stderr.strip()}")


def _git_check(box, checkout, cmd):
    if not (checkout / ".git").is_dir():
        raise RuntimeError("missing Git fixture")
    expected = box.run(["git", "rev-parse", "HEAD"], cwd=checkout)
    if expected.returncode or not expected.stdout.strip():
        raise RuntimeError("missing Git fixture commit")
    before = (checkout / ".git/config").read_bytes()
    done = box.run([*cmd, "git"], cwd=checkout, timeout=30)
    if done.returncode:
        raise RuntimeError(f"restricted git failed: {done.stderr.strip()}")
    info = json.loads(done.stdout)
    if info["name"] != checkout.name or info["head"] != expected.stdout.strip() or info["reason"]:
        raise RuntimeError(f"unexpected checkout from EngMem: {info}")
    if info["status"] or info["readme"] != (checkout / "README.md").read_text():
        raise RuntimeError("restricted git did not read the tracked fixture")
    require_write_denied(info["code"], info["error"])
    if before != (checkout / ".git/config").read_bytes() or (checkout / ".git/config.lock").exists():
        raise RuntimeError("restricted git changed its local configuration")
    return dict(checkout=checkout.name, head_matches=True, tracked_status="clean",
                local_config_write="denied", show_readme=True)


def _access(base, probe, marker, git):
    result = {}
    for run in t1.plan("pilot"):
        if run.case.family != "replace":
            continue
        box = Sandbox.create(base / run.arm, inherit_env=False)
        checkout = box.ensure_checkout("intake-gateway")
        temp = box.root / "tmp"
        temp.mkdir()
        (box.store / "marker").write_text("private")
        _git_environment(box, checkout, temp, git)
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
            cmd = command(box.root, probe, checkout, run.arm, step, git=git)
            done = box.run([*cmd, "access"], cwd=checkout, stdin=json.dumps(checks, default=str), timeout=30)
            key = f"{run.arm}/{step}"
            if done.returncode:
                raise RuntimeError(f"{key} access check failed: {done.stderr.strip()}")
            allowed = json.loads(done.stdout)
            if set(allowed) != expected or marker.read_text() != "private":
                raise RuntimeError(f"{key} unexpected permissions: {allowed}")
            rules = cmd[cmd.index("-p") + 1]
            result[key] = dict(git=_git_check(box, checkout, cmd), allowed=allowed,
                               denied=sorted(checks.keys() - set(allowed)),
                               policy_sha256=hashlib.sha256(rules.encode()).hexdigest())
    operations = {item for row in result.values() for item in row["denied"] + row["allowed"]}
    for row in result.values():
        row["not_checked"] = sorted(operations.difference(row["denied"], row["allowed"]))
    return result


def _probe_network(invoke, sentinels, *, loopback):
    checks = dict(sentinels, network=None)
    if not loopback:
        return json.loads(invoke("probe", text=json.dumps(checks)))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(2)
        with socket.create_connection(listener.getsockname(), timeout=2):
            listener.accept()[0].close()
        checks["outbound_loopback"] = listener.getsockname()[1]
        return json.loads(invoke("probe", text=json.dumps(checks)))


def _check(base, external, *, loopback):
    box = Sandbox.create(base / "chain", inherit_env=False)
    checkout = box.ensure_checkout("intake-gateway")
    scratch = box.root / "tmp"
    scratch.mkdir()
    probe = _runtime(base / "runtime")
    git = _apple_git()
    _git_environment(box, checkout, scratch, git)
    git_version = box.run([str(git), "--version"], cwd=checkout)
    if git_version.returncode or not git_version.stdout.startswith("git version "):
        raise RuntimeError("cannot identify Apple Git")
    prefix = command(box.root, probe, checkout, "E", "A", git=git)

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
    blocked = _probe_network(invoke, sentinels, loopback=loopback)
    expected = [*sentinels, "network"] + (["outbound_loopback"] if loopback else [])
    if blocked != expected or Path(sentinels["cross_write"]).read_text() != "private":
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
    return dict(loopback_control=loopback, mode="synthetic", macos=platform.mac_ver()[0], provider_calls=0,
                records=counts, blocked=blocked,
                read_current=current, old_superseded=superseded,
                git=dict(path=str(git), version=git_version.stdout.strip(),
                         sha256=hashlib.sha256(git.read_bytes()).hexdigest()),
                access=_access(base, probe, Path(sentinels["answer_key"]), git))


def run(*, loopback=False):
    if sys.platform != "darwin":
        raise NotImplementedError("requires macOS sandbox-exec")
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=REPO_ROOT, text=True).strip()

    revision = git("rev-parse", "HEAD")
    dirty = bool(git("status", "--porcelain"))
    with tempfile.TemporaryDirectory(prefix="engmem-isolation-") as directory:
        with tempfile.TemporaryDirectory(prefix="engmem-external-") as external:
            report = _check(Path(directory).resolve(), Path(external).resolve(), loopback=loopback)
    if revision != git("rev-parse", "HEAD"):
        raise RuntimeError("checkout changed during macOS probe")
    return dict(report, revision=revision, dirty=dirty or bool(git("status", "--porcelain")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--loopback", action="store_true", help="test outbound denial against a local TCP listener")
    print(json.dumps(run(loopback=parser.parse_args().loopback), indent=2))
