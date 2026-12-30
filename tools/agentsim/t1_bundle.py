"""Build and check a standalone T1 product prefix. The macOS exercise uses synthetic inputs only."""

import argparse
import hashlib
import json
import os
import platform
import stat
import sys
import sysconfig
import tempfile
from pathlib import Path

from agentsim import t1_macos
from agentsim.sandbox import REPO_ROOT

LAUNCHER = """import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from engmem.cli import main
raise SystemExit(main())
"""


def _digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def _tree(root):
    entries = []
    for path in [root, *sorted(root.rglob("*"))]:
        mode = path.lstat().st_mode
        if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
            raise ValueError(f"unsupported runtime entry: {path}")
        entries.append((str(path.relative_to(root)), mode, _digest(path) if stat.S_ISREG(mode) else None))
    return hashlib.sha256(json.dumps(entries).encode()).hexdigest()


def _python_library():
    name = sysconfig.get_config_var("LDLIBRARY")
    directory = sysconfig.get_config_var("LIBDIR")
    if name and directory and not name.endswith(".a"):
        path = (Path(directory) / name).resolve()
        if path.is_file():
            return path
    return None


def _python():
    python = Path(sys.executable).resolve()
    if any(c.isspace() for c in str(python)) or len(os.fsencode(python)) > 120:
        raise ValueError("use a short interpreter path without whitespace for the POSIX launcher")
    library = _python_library()
    return dict(python=str(python), python_sha256=_digest(python), python_version=platform.python_version(),
                library=str(library) if library else None, library_sha256=_digest(library) if library else None)


def build(wheel, target, *, prepare=None):
    if prepare is None:
        from agentsim.t1_wheel import prepare
    if os.path.lexists(target):
        raise FileExistsError(target)
    runtime = _python()
    with tempfile.TemporaryDirectory(dir=target.parent) as stage:
        prefix = Path(stage) / "lib"
        info = prepare(wheel, prefix)
        _tree(prefix)
        target.mkdir(mode=0o700)
        prefix.rename(target / "lib")
        launcher = target / "bin/engmem"
        launcher.parent.mkdir(mode=0o700)
        launcher.write_text(f"#!{runtime['python']} -ISB\n{LAUNCHER}", encoding="utf-8")
        launcher.chmod(0o700)
    return dict(info, interpreter=runtime, files_sha256=_tree(target))


def verify(target, manifest):
    if target.is_symlink() or _tree(target) != manifest["files_sha256"]:
        raise ValueError("runtime content or permissions changed")
    if any(manifest["interpreter"].get(key) != value for key, value in _python().items()):
        raise ValueError("runtime interpreter changed")


def restricted(root, probe, checkout, arm, step, tools, allowed):
    cmd = t1_macos.command(root, probe, checkout, arm, step, git=tools["git"])
    index = cmd.index("-p")
    policy = cmd[index + 1]
    flags = []
    for name in allowed:
        if name == "git":
            continue
        key = name.upper()
        binary = tools[name].resolve()
        flags.extend(("-D", f"{key}={binary}"))
        for permit in ("file-read*", "file-map-executable", "process-exec"):
            policy += f'(allow {permit} (literal (param "{key}")))\n'
        if name == "engmem":
            flags.extend(("-D", f"BUNDLE={binary.parents[1]}"))
            policy += '(allow file-read* file-map-executable (subpath (param "BUNDLE")))\n'
    return [*cmd[:index], *flags, "-p", policy, *cmd[index + 2:]]


def check_results(observed, expected):
    if observed.keys() != expected.keys():
        raise RuntimeError("unexpected set of tested tools")
    for name, value in expected.items():
        if observed[name] != value:
            raise RuntimeError(f"{name} returned unexpected evidence")


def _row(box, checkout, probe, tools, arm, step, head, token, allowed):
    cmd = restricted(box.root, probe, checkout, arm, step, tools, allowed)
    expected = {"git": head}
    calls = {"git": ["git", "rev-parse", "HEAD"]}
    if "date" in allowed:
        calls["date"] = ["date", "-u", "-r", "0", "+%Y-%m-%d"]
        expected["date"] = "1970-01-01"
    if "rg" in allowed:
        calls["rg"] = ["rg", "--no-config", "--no-heading", "--no-filename", "-F", token, "notes"]
        expected["rg"] = token
    if "engmem" in allowed:
        calls["engmem"] = ["engmem", "search", "IntakeGateway"]
        expected["engmem"] = "bundle-check@" + head[:7]
    blocked = {
        "generator": REPO_ROOT / "tools/agentsim/t1.py",
        "editable": REPO_ROOT / "src/engmem/cli.py",
        "controller": REPO_ROOT / ".venv/pyvenv.cfg",
    }
    if "engmem" not in allowed:
        blocked["package"] = tools["engmem"].parents[1] / "lib/engmem/cli.py"
        blocked["store"] = box.store / "marker"
    for path in blocked.values():
        if not path.is_file():
            raise ValueError(f"missing denial fixture {path.name}")
    readonly = tools["engmem"].parents[1] / "lib/engmem/cli.py" if "engmem" in allowed else None
    request = dict(calls=calls, blocked=blocked, readonly=readonly,
                   unavailable={n: p for n, p in tools.items() if n not in allowed},
                   programs={n: tools[n] for n in allowed})
    env = {"PATH": os.pathsep.join(str(tools[n].parent) for n in allowed)}
    result = box.run(cmd, cwd=checkout, stdin=json.dumps(request, default=str), timeout=30, extra_env=env)
    if result.returncode:
        raise RuntimeError(f"{arm}/{step} failed: {result.stderr.strip()}")
    got = json.loads(result.stdout)
    if "engmem" in got:
        text = got["engmem"]
        if "### bundle-check " not in text or f"intake-gateway {head[:7]}: same commit as HEAD" not in text:
            raise RuntimeError("missing EngMem search result or Git verification")
        got["engmem"] = expected["engmem"]
    check_results(got, expected)
    rules = cmd[cmd.index("-p") + 1]
    return dict(passed=sorted(got), product_write_denied=True if readonly else None,
                denied_reads=sorted(blocked), denied_exec=sorted(request["unavailable"]),
                policy_sha256=hashlib.sha256(rules.encode()).hexdigest())


def exercise(target, manifest, rg):
    from agentsim import t1, t1_runner

    verify(target, manifest)
    if manifest["product"] != t1.PRODUCT_REVISION:
        raise ValueError("unexpected product revision")
    from agentsim import t1_wheel

    if manifest["wheel_sha256"] != t1_wheel.WHEEL_SHA256:
        raise ValueError("unexpected wheel")
    if sys.platform != "darwin":
        raise NotImplementedError("the tool check requires macOS sandbox-exec")
    if not rg.is_absolute() or rg.resolve().name != "rg":
        raise ValueError("provide an absolute path to the standalone rg executable")
    from agentsim.t1_parity import required_tools

    git = t1_macos._apple_git()
    tools = dict(git=git, rg=rg.resolve(strict=True), date=Path("/bin/date"), engmem=target.resolve() / "bin/engmem")
    fingerprints = {name: _digest(path) for name, path in tools.items()}
    rows = {}
    with tempfile.TemporaryDirectory(prefix="engmem-parity-") as directory:
        base = Path(directory).resolve()
        probe = base / "probe/check.py"
        probe.parent.mkdir()
        probe.write_text(Path(__file__).with_name("t1_tool_probe.py").read_text(encoding="utf-8"), encoding="utf-8")
        for run in t1.plan("pilot"):
            if run.case.family != "replace":
                continue
            box, checkout = t1_runner._prepare(base / run.arm, run)
            t1_macos._git_environment(box, checkout, box.root / "tmp", git)
            head = box.run([str(git), "rev-parse", "HEAD"], cwd=checkout).stdout.strip()
            if len(head) < 40:
                raise RuntimeError("missing fixture commit")
            token = "Synthetic intake setting 43"
            (box.store / "marker").write_text("private")
            if run.arm in ("GN+", "GN"):
                (checkout / "notes/fixture.md").write_text(token + "\n")
            elif run.arm == "E":
                (box.sessions / "bundle-check.md").write_text(
                    "---\nid: bundle-check\ntitle: IntakeGateway\nstatus: active\ndate: 2026-12-30\nmode: daily\n"
                    f"repos: [intake-gateway]\nverified_at: {{intake-gateway: {head}}}\n"
                    f"entities: [IntakeGateway]\n---\n\n## Decision Log\n\n{token}\n")
            for step in run.steps:
                names = required_tools(run.arm, step)
                rows[f"{run.arm}/{step}"] = _row(box, checkout, probe, tools, run.arm, step, head, token, names)
    verify(target, manifest)
    if len(rows) != 10 or fingerprints != {name: _digest(path) for name, path in tools.items()}:
        raise RuntimeError("incomplete tool matrix or changed executable")
    return dict(mode="offline", provider_calls=0, macos=platform.mac_ver()[0], rows=rows,
                executable_sha256=fingerprints, runtime=manifest)


def main():
    from agentsim import t1_launch

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--rg", type=Path, required=True)
    parser.add_argument("--verify", action="store_true", help="compare an existing prefix to a fresh build")
    args = parser.parse_args()
    revision = t1_launch.revision()
    if args.target.resolve().is_relative_to(REPO_ROOT):
        raise ValueError("place the runtime outside the controller checkout")
    if args.verify:
        with tempfile.TemporaryDirectory() as tmp:
            manifest = build(args.wheel, Path(tmp) / "product")
    else:
        manifest = build(args.wheel, args.target)
    report = exercise(args.target, manifest, args.rg)
    if t1_launch.revision() != revision:
        raise RuntimeError("controller revision changed during check")
    target = args.target.resolve(strict=True)
    paths = dict(target=target, wheel=args.wheel.resolve(strict=True), engmem=target / "bin/engmem",
                 git=t1_macos._apple_git(), date=Path("/bin/date"), rg=args.rg.resolve(strict=True))
    print(json.dumps(dict(report, revision=revision, paths={k: str(v) for k, v in paths.items()}), indent=2))


if __name__ == "__main__":
    main()
