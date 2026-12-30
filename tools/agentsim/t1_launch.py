"""Inspect the frozen T1 design or run one explicitly authorized stage with an external isolator."""

import argparse
import hashlib
import json
import os
import signal
import subprocess
import sys
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from pathlib import Path

import engmem
from agentsim import live, t1, t1_control, t1_offline, t1_process, t1_records, t1_report, t1_runner
from agentsim.sandbox import ENGMEM_BIN, REPO_ROOT, check_allowed
from agentsim.t1_operator import Operator


def revision():
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=REPO_ROOT, text=True).strip()

    if Path(engmem.__file__).resolve().parent != REPO_ROOT / "src/engmem" or not ENGMEM_BIN.is_file():
        raise ValueError("use this checkout's editable install and CLI")
    paths = ("src/engmem", "pyproject.toml", "uv.lock")
    if git("diff", "--name-only", t1.PRODUCT_REVISION, "--", *paths):
        raise ValueError("the product differs from frozen P0")
    if git("status", "--porcelain", "--untracked-files=all", "--", *paths, "tools/agentsim"):
        raise ValueError("commit or isolate product and harness changes before registration")
    return git("rev-parse", "HEAD")


def template(isolator: Path | None):
    binary = digest = None
    if isolator is not None:
        if not isolator.is_absolute() or not isolator.is_file() or not os.access(isolator, os.X_OK):
            raise ValueError("supply an absolute path to the executable isolator")
        binary = str(isolator.resolve(strict=True))
        with open(binary, "rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return dict(harness=revision(), isolator=binary, isolator_sha256=digest, model=live.DEFAULT_MODEL,
                judge=t1_report.JUDGE, limits=dict(cutoff=None, budget_usd=None, judging_usd=None,
                                                 per_call_usd=None, product=t1.PRODUCT_REVISION,
                                                 plan_sha256=t1.summary()["plan_sha256"]))


def _registration(data):
    if not isinstance(data, dict) or not data.get("isolator"):
        raise ValueError("an approved isolator is required")
    expected = template(Path(data["isolator"]))
    limits = t1_control.Limits(**data["limits"])
    if data != dict(expected, limits=data["limits"]):
        raise ValueError("registration differs from this build, isolator or pinned models")
    return limits


def pilot_evidence(directory, registration):
    directory = check_allowed(directory)
    if json.loads((directory / "registration.json").read_bytes()) != registration:
        raise ValueError("pilot registration differs")
    accounting = json.loads((directory / "accounting.json").read_bytes())
    if accounting["limits"] != registration["limits"] or accounting["stop"] or accounting["unpriced_calls"]:
        raise ValueError("pilot accounting incomplete")
    batch = t1_runner.verified_batch(directory)
    if batch["stage"] != "pilot":
        raise ValueError("expected a complete pilot")
    limits = accounting["limits"]
    balance = Decimal(str(limits["budget_usd"])) - Decimal(str(limits["judging_usd"]))
    for log in t1_offline.decode(batch, "pilot"):
        for session in log.sessions:
            cost = session.cost()
            if cost is None:
                raise ValueError("pilot balance includes an unpriced session")
            balance -= Decimal(str(cost))
    try:
        recorded = Decimal(str(accounting.get("remaining")))
    except InvalidOperation:
        raise ValueError("invalid pilot balance") from None
    if not recorded.is_finite() or recorded != balance:
        raise ValueError("pilot balance disagrees with billed sessions")
    return batch


def _ledger():
    common = subprocess.check_output(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=REPO_ROOT, text=True
    ).strip()
    return Path(common) / "engmem-t1"


def _claim(stage, registration, directory):
    limits = registration["limits"].copy()
    for name in ("budget_usd", "judging_usd", "per_call_usd"):
        limits[name] = str(Decimal(str(limits[name])).normalize())
    canonical = json.dumps(dict(registration, limits=limits), sort_keys=True, allow_nan=False)
    key = hashlib.sha256(canonical.encode()).hexdigest()
    ledger = _ledger()
    ledger.mkdir(mode=0o700, exist_ok=True)
    try:
        t1_runner._write(ledger / f"{key}-{stage}.json", {"directory": str(directory.resolve())})
    except FileExistsError:
        raise ValueError(f"{stage} already attempted with this registration") from None


@contextmanager
def _shutdown_signals():
    previous = {}
    stopping = False

    def stop(number, frame):
        nonlocal stopping
        if not stopping:
            stopping = True
            raise t1_runner.StageInterrupted(signal.Signals(number).name)

    try:
        if sys.platform in ("linux", "darwin"):
            for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
                previous[number] = signal.signal(number, stop)
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


def _run(args):
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise ValueError("the operator needs a terminal on stdin and stderr")
    data = json.loads(args.registration.read_bytes())
    limits = _registration(data)
    pilot = pilot_evidence(args.pilot, data) if args.stage == "confirmatory" else None
    transport = t1_process.make_transport(Path(data["isolator"]))
    operator = Operator(sys.stdin, sys.stderr)

    def verify(index):
        _registration(data)
        if index == 0:
            _claim(args.stage, data, args.out)

    with _shutdown_signals():
        path = t1_control.collect(args.stage, args.out, transport, operator.label, limits, pilot=pilot,
                                  correct_label=operator.correct_label, registration=data, verify=verify)
    result = {"stage": args.stage, "archive": str(path)}
    if args.stage == "pilot":
        logs = t1_offline.decode(json.loads(path.read_bytes()), "pilot")
        result.update(t1_records.pilot(logs, budget=limits.budget_usd, judging=limits.judging_usd))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="stage", required=True)
    commands.add_parser("check").add_argument("--isolator", type=Path)
    for stage in ("pilot", "confirmatory"):
        cmd = commands.add_parser(stage, allow_abbrev=False)
        cmd.add_argument("--registration", type=Path, required=True)
        cmd.add_argument("--out", type=Path, required=True)
        cmd.add_argument("--execute", action="store_true", required=True,
                         help="invoke the registered isolator for this stage, which may incur costs")
        if stage == "confirmatory":
            cmd.add_argument("--pilot", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = template(args.isolator) if args.stage == "check" else _run(args)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, OverflowError, ValueError, RuntimeError, TypeError, KeyError, subprocess.CalledProcessError) as error:
        parser.error(ascii(str(error)))


if __name__ == "__main__":
    main()
