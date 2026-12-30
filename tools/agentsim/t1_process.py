"""Runs one T1 request through an external isolator, a local program the owner names. It knows no
provider, model or credentials: isolation and the `max_usd` ceiling are the isolator's to enforce."""

import contextlib
import json
import math
import os
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict
from pathlib import Path

from agentsim.sandbox import TIMED_OUT, Completed, Sandbox
from agentsim.t1_runner import Request, Transport

GRACE = 5.0
NOT_ENDED = 125


def _positive(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def _signal_group(group: int, number: int) -> bool:
    """False once the group is gone. macOS answers EPERM while only zombies are left in it."""
    try:
        os.killpg(group, number)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def _end_group(group: int) -> bool:
    """Kills what is left of the group and waits until it is gone, so nothing writes after the
    caller's snapshot."""
    deadline = time.monotonic() + GRACE
    while time.monotonic() < deadline:
        if not _signal_group(group, signal.SIGKILL):
            return True
        time.sleep(.01)
    return False


def _exited(process: subprocess.Popen, timeout: float) -> bool:
    try:
        process.wait(timeout)
    except subprocess.TimeoutExpired:
        return False
    return True


def _stop(process: subprocess.Popen) -> bool:
    """Ends the group and says whether it is gone. A running isolator first gets SIGTERM and up to
    `GRACE` to clean up; an interruption meanwhile cuts that short."""
    try:
        if process.returncode is None:
            _signal_group(process.pid, signal.SIGTERM)
            _exited(process, GRACE)
    finally:
        if process.returncode is None:
            _signal_group(process.pid, signal.SIGKILL)
            process.wait()
        ended = _end_group(process.pid)
    return ended


def _read(output) -> str:
    output.seek(0)
    return output.read().decode("utf-8", errors="replace")


def make_transport(executable: Path) -> Transport:
    """A transport that starts `executable` without arguments in the checkout, with exactly
    `box.env`, writes the request to its stdin as one JSON object and returns its output as printed.

    The isolator leads a process group of its own, which is ended before every return and before an
    interruption is passed on, at most `GRACE` for cleanup and as long again for the kill. A process
    that leaves the group (`setsid`) is out of reach here; the isolator must contain it. Return codes
    besides the isolator's own: `TIMED_OUT`, 127 when it cannot start, `NOT_ENDED` when the group
    outlived SIGKILL and the disk may still change."""
    if sys.platform not in ("linux", "darwin"):
        raise NotImplementedError(f"the T1 transport does not support {sys.platform}")
    if not executable.is_absolute() or not executable.is_file() or not os.access(executable, os.X_OK):
        raise ValueError(f"the isolator must be an absolute path to an executable file: {executable}")

    def invoke(box: Sandbox, checkout: Path, request: Request) -> Completed:
        if not _positive(request.max_usd):
            raise ValueError("a T1 request needs a positive max_usd")
        if not _positive(request.timeout):
            raise ValueError("a T1 request needs a positive timeout")
        # files, not pipes: a descendant holding a pipe open would block the read
        with tempfile.TemporaryFile() as given, tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            given.write(json.dumps(asdict(request), allow_nan=False).encode() + b"\n")
            given.seek(0)
            started = time.perf_counter()
            try:
                process = subprocess.Popen([str(executable)], stdin=given, stdout=out, stderr=err, cwd=checkout,
                                           env=box.env, start_new_session=True)
            except OSError as exc:
                return Completed("", str(exc), 127, time.perf_counter() - started)
            try:
                in_time = _exited(process, request.timeout)
                ended = _stop(process)
            except BaseException:
                with contextlib.suppress(BaseException):
                    _stop(process)
                raise
            code, note = process.returncode, ""
            if not in_time:
                code, note = TIMED_OUT, f"timed out after {request.timeout} s"
            if not ended:
                code, note = NOT_ENDED, f"{note}\nprocesses of the isolator are still running".lstrip()
            return Completed(_read(out), _read(err) + note, code, time.perf_counter() - started)

    return invoke
