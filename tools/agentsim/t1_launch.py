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
from agentsim import live, t1, t1_control, t1_offline, t1_pilot_review, t1_process
from agentsim import t1_records, t1_report, t1_runner, t1_runtime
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


def _isolator(path):
    if path is None:
        return None, None
    if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError("supply an absolute path to the executable isolator")
    binary = path.resolve(strict=True)
    with binary.open("rb") as stream:
        return str(binary), hashlib.file_digest(stream, "sha256").hexdigest()


def template(isolator: Path | None):
    binary, digest = _isolator(isolator)
    return dict(harness=revision(), runtime=None, isolator=binary, isolator_sha256=digest, model=live.DEFAULT_MODEL,
                judge=t1_report.JUDGE, limits=dict(cutoff=None, budget_usd=None, judging_usd=None,
                                                 per_call_usd=None, product=t1.PRODUCT_REVISION,
                                                 plan_sha256=t1.summary()["plan_sha256"]))


def _registration(data):
    if not isinstance(data, dict) or not data.get("isolator"):
        raise ValueError("an approved isolator is required")
    expected = template(Path(data["isolator"]))
    limits = t1_control.Limits(**data["limits"])
    if data != dict(expected, limits=data["limits"], runtime=data.get("runtime")):
        raise ValueError("registration differs from this build, isolator or pinned models")
    return limits


def pilot_evidence(directory, registration):
    directory = check_allowed(directory)
    if _read(directory / "registration.json") != registration:
        raise ValueError("pilot registration differs")
    accounting = json.loads((directory / "accounting.json").read_bytes())
    if accounting["limits"] != registration["limits"] or accounting["stop"] or accounting["unpriced_calls"]:
        raise ValueError("pilot accounting incomplete")
    batch = t1_runner.verified_batch(directory)
    if batch["stage"] != "pilot":
        raise ValueError("expected a complete pilot")
    limits = accounting["limits"]
    balance = Decimal(str(limits["budget_usd"])) - Decimal(str(limits["judging_usd"]))
    balance -= t1_records.billed_total(t1_offline.decode(batch, "pilot"))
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
    identity = dict(registration, limits=limits)
    identity.pop("runtime", None)
    canonical = json.dumps(identity, sort_keys=True, allow_nan=False)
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


def _read(path):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate key in T1 registration or report")
        return obj

    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def _check(args):
    data = template(args.isolator)
    if args.runtime_report:
        data["runtime"] = _read(args.runtime_report)
        t1_runtime.admit(data["runtime"], data["harness"])
    return data


def _run(args):
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise ValueError("the operator needs a terminal on stdin and stderr")
    data = _read(args.registration)
    limits = _registration(data)
    report = data["runtime"]
    t1_runtime.admit(report, data["harness"])
    pilot = pilot_evidence(args.pilot, data) if args.stage == "confirmatory" else None
    transport = t1_process.make_transport(Path(data["isolator"]))
    operator = Operator(sys.stdin, sys.stderr)

    def prepare_call(box, request):
        prepared = t1_runtime.prepare(report, box, request) if report is not None else box
        if _isolator(Path(data["isolator"])) != (data["isolator"], data["isolator_sha256"]):
            raise ValueError("isolator changed before the next request")
        return prepared

    def verify(index):
        _registration(data)
        if report is not None:
            t1_runtime.check_files(report)
        if index == 0:
            _claim(args.stage, data, args.out)

    with _shutdown_signals():
        path = t1_control.collect(args.stage, args.out, transport, operator.label, limits, pilot=pilot,
                                  correct_label=operator.correct_label, registration=data, verify=verify,
                                  prepare_call=prepare_call)
    result = {"stage": args.stage, "archive": str(path)}
    if args.stage == "pilot":
        logs = t1_offline.decode(json.loads(path.read_bytes()), "pilot")
        result.update(t1_records.pilot(logs, budget=limits.budget_usd, judging=limits.judging_usd))
        try:
            result["review"] = t1_pilot_review.inspect(path.parent, logs)
        except (OSError, ValueError, TypeError, KeyError, OverflowError, RuntimeError):
            result["review_error"] = "Review unavailable. Inspect the private pilot archive before continuing."
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="stage", required=True)
    review = commands.add_parser("review", help="inspect a complete pilot archive without starting a client")
    review.add_argument("directory", type=Path)
    check = commands.add_parser("check")
    check.add_argument("--isolator", type=Path)
    check.add_argument("--runtime-report", type=Path)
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
        if args.stage == "review":
            folder = check_allowed(args.directory)
            batch = t1_runner.verified_batch(folder)
            result = t1_pilot_review.inspect(folder, t1_offline.decode(batch, "pilot"))
        else:
            result = _check(args) if args.stage == "check" else _run(args)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, OverflowError, ValueError, RuntimeError, TypeError, KeyError, subprocess.CalledProcessError) as error:
        parser.error(ascii(str(error)))


if __name__ == "__main__":
    main()
