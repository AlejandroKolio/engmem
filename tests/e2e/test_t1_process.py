"""The T1 transport against temporary local scripts standing in for the external isolator."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import asdict, replace
from pathlib import Path

import pytest

from agentsim import live, t1_capture, t1_process
from agentsim.sandbox import TIMED_OUT, Completed, Sandbox
from agentsim.t1_runner import Request

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(sys.platform not in ("linux", "darwin"), reason="the transport is POSIX only"),
]

REQUEST = Request("Окно \"retry\"\n$HOME `x`", "Read,Glob", None, timeout=20, max_usd=.5)
ADDED_BY_THE_RUNTIME = {"LC_CTYPE", "__CF_USER_TEXT_ENCODING"}


@pytest.fixture
def place(tmp_path):
    box = Sandbox.create(tmp_path / "box", inherit_env=False)
    checkout = box.root / "work" / "gateway"
    checkout.mkdir()
    return box, checkout


@pytest.fixture
def isolator(tmp_path):
    def build(body):
        path = tmp_path / "isolator with space"
        path.write_text(f"#!{sys.executable} -I\nimport json, os, signal, subprocess, sys, time\n{body}", encoding="utf-8")
        path.chmod(0o700)
        return path

    return build


def ticking(checkout, *, ignore_term=False):
    """Source that starts a descendant which appends to `ticks` for ever and holds stdout open."""
    ignore = "signal.signal(signal.SIGTERM, signal.SIG_IGN);" if ignore_term else ""
    loop = f"import signal,time;{ignore}f=open({str(checkout / 'ticks')!r},'a',buffering=1)\nwhile True: f.write('x\\n'); time.sleep(.01)"
    return (f"subprocess.Popen([sys.executable, '-c', {loop!r}])\n"
            f"while not os.path.exists({str(checkout / 'ticks')!r}): time.sleep(.01)\n")


def assert_silent(checkout):
    size = (checkout / "ticks").stat().st_size
    time.sleep(.15)
    assert size and (checkout / "ticks").stat().st_size == size


def test_the_request_environment_and_folder_reach_the_isolator_unchanged(place, isolator, monkeypatch):
    monkeypatch.setenv("T1_PARENT_ONLY", "must-not-leak")
    box, checkout = place
    path = isolator("print(json.dumps(dict(request=json.loads(sys.stdin.buffer.read()), env=dict(os.environ),"
                    "cwd=os.getcwd(), argv=sys.argv[1:])))\nprint('Окно', file=sys.stderr)\nsys.exit(3)")
    done = t1_process.make_transport(path)(box, checkout, REQUEST)
    assert isinstance(done, Completed) and done.returncode == 3 and done.stderr == "Окно\n" and 0 < done.seconds < 20
    seen = json.loads(done.stdout)
    assert seen["request"] == asdict(REQUEST) and seen["argv"] == []
    assert Path(seen["cwd"]).resolve() == checkout.resolve()
    assert {k: v for k, v in seen["env"].items() if k not in ADDED_BY_THE_RUNTIME} == \
        {k: v for k, v in box.env.items() if k not in ADDED_BY_THE_RUNTIME}


def test_a_stream_is_returned_as_it_was_printed_and_can_be_captured(place, isolator):
    events = [dict(type="system", model=live.DEFAULT_MODEL, session_id="s"),
              dict(type="result", session_id="s", result="ANSWER: 42", total_cost_usd=.1, usage={"input_tokens": 1})]
    text = "\n".join(map(json.dumps, events)) + "\n"
    done = t1_process.make_transport(isolator(f"sys.stdout.write({text!r})"))(*place, REQUEST)
    assert done.stdout == text and done.returncode == 0
    assert t1_capture.parse(done).answer == "ANSWER: 42"


def test_large_input_and_output_do_not_block_even_when_the_input_is_ignored(place, isolator):
    path = isolator("sys.stdout.write('o' * 3_000_000); sys.stderr.write('e' * 3_000_000)")
    done = t1_process.make_transport(path)(*place, replace(REQUEST, prompt="p" * 3_000_000))
    assert (len(done.stdout), len(done.stderr), done.returncode) == (3_000_000, 3_000_000, 0)


def test_bytes_that_are_not_utf8_are_replaced(place, isolator):
    done = t1_process.make_transport(isolator("sys.stdout.buffer.write(b'a\\xff')"))(*place, REQUEST)
    assert done.stdout == "a\ufffd"


def test_a_timeout_keeps_partial_output_and_ends_descendants(place, isolator):
    path = isolator(ticking(place[1]) + "print('partial', flush=True); print('why', file=sys.stderr, flush=True)\ntime.sleep(60)")
    done = t1_process.make_transport(path)(*place, replace(REQUEST, timeout=1))
    assert done.returncode == TIMED_OUT and done.stdout == "partial\n"
    assert done.stderr == "why\ntimed out after 1 s" and 1 <= done.seconds < 10
    assert_silent(place[1])


def test_the_isolator_may_clean_up_on_timeout_but_stays_timed_out(place, isolator):
    path = isolator("def end(*_): print('cleaned', flush=True); sys.exit(0)\n"
                    "signal.signal(signal.SIGTERM, end)\nprint('ready', flush=True)\ntime.sleep(60)")
    done = t1_process.make_transport(path)(*place, replace(REQUEST, timeout=1))
    assert done.stdout == "ready\ncleaned\n" and done.returncode == TIMED_OUT


def test_processes_that_ignore_the_polite_signal_are_killed(place, isolator, monkeypatch):
    monkeypatch.setattr(t1_process, "GRACE", .2)
    path = isolator("signal.signal(signal.SIGTERM, signal.SIG_IGN)\n" + ticking(place[1], ignore_term=True) + "time.sleep(60)")
    done = t1_process.make_transport(path)(*place, replace(REQUEST, timeout=1))
    assert done.returncode == TIMED_OUT and done.seconds < 10
    assert_silent(place[1])


def test_a_descendant_left_after_a_normal_exit_is_ended_too(place, isolator):
    done = t1_process.make_transport(isolator(ticking(place[1]) + "print('done')"))(*place, REQUEST)
    assert (done.returncode, done.stdout, done.stderr) == (0, "done\n", "") and done.seconds < 10
    assert_silent(place[1])


def test_an_interrupted_harness_leaves_no_processes(place, isolator):
    def interrupt():
        while not (place[1] / "ticks").exists():
            time.sleep(.01)
        os.kill(os.getpid(), signal.SIGINT)

    path = isolator(ticking(place[1]) + "time.sleep(60)")
    thread = threading.Thread(target=interrupt, daemon=True)
    started = time.monotonic()
    with pytest.raises(KeyboardInterrupt):
        thread.start()
        t1_process.make_transport(path)(*place, REQUEST)
    assert time.monotonic() - started < t1_process.GRACE
    assert_silent(place[1])


class Stop(Exception):
    pass


@pytest.fixture
def stops():
    """Raised by SIGTERM in this process, as the launcher does; each one is new and kept in order."""
    raised = []

    def stop(number, frame):
        raised.append(Stop(len(raised)))
        raise raised[-1]

    previous = signal.signal(signal.SIGTERM, stop)
    yield raised
    signal.signal(signal.SIGTERM, previous)


def signal_when(number, *paths):
    """Sends `number` to this process once for each path, when it appears."""
    def send():
        for path in paths:
            while not path.exists():
                time.sleep(.01)
            os.kill(os.getpid(), number)

    threading.Thread(target=send, daemon=True).start()


def answering(checkout, then):
    """Source of an isolator that on SIGTERM leaves `asked` and goes on with `then`."""
    return (f"def asked(*_):\n    open({str(checkout / 'asked')!r}, 'w').close()\n    {then}\n"
            f"signal.signal(signal.SIGTERM, asked)\n{ticking(checkout)}"
            "while True: time.sleep(.01)\n")


@pytest.mark.parametrize(("number", "expected"), [(signal.SIGINT, KeyboardInterrupt), (signal.SIGTERM, Stop)])
def test_an_interrupted_harness_lets_the_isolator_clean_up(place, isolator, stops, number, expected):
    cleaned = place[1] / "cleaned"
    path = isolator(answering(place[1], f"time.sleep(.3); open({str(cleaned)!r}, 'w').close(); sys.exit(0)"))
    signal_when(number, place[1] / "ticks")
    started = time.monotonic()
    with pytest.raises(expected) as caught:
        t1_process.make_transport(path)(*place, REQUEST)
    assert cleaned.exists() and time.monotonic() - started < t1_process.GRACE
    assert expected is KeyboardInterrupt or caught.value is stops[0]
    assert_silent(place[1])


def test_an_isolator_that_ignores_the_interruption_is_killed_when_the_grace_ends(place, isolator, stops, monkeypatch):
    monkeypatch.setattr(t1_process, "GRACE", .5)
    signal_when(signal.SIGTERM, place[1] / "ticks")
    started = time.monotonic()
    with pytest.raises(Stop) as caught:
        t1_process.make_transport(isolator(answering(place[1], "pass")))(*place, REQUEST)
    assert (place[1] / "asked").exists() and .5 <= time.monotonic() - started < 5
    assert caught.value is stops[0]
    assert_silent(place[1])


def test_a_second_interruption_ends_the_grace_and_the_first_one_is_raised(place, isolator, stops):
    signal_when(signal.SIGTERM, place[1] / "ticks", place[1] / "asked")
    started = time.monotonic()
    with pytest.raises(Stop) as caught:
        t1_process.make_transport(isolator(answering(place[1], "pass")))(*place, REQUEST)
    assert len(stops) == 2 and caught.value is stops[0]
    assert time.monotonic() - started < t1_process.GRACE
    assert_silent(place[1])


def test_an_interruption_after_a_timeout_does_not_start_the_grace_again(place, isolator, stops):
    signal_when(signal.SIGTERM, place[1] / "asked")
    started = time.monotonic()
    with pytest.raises(Stop) as caught:
        t1_process.make_transport(isolator(answering(place[1], "pass")))(*place, replace(REQUEST, timeout=1))
    assert caught.value is stops[0] and 1 <= time.monotonic() - started < t1_process.GRACE
    assert_silent(place[1])


def test_a_group_that_does_not_end_fails_the_call_and_keeps_its_output(place, isolator, monkeypatch):
    monkeypatch.setattr(t1_process, "_end_group", lambda group: False)
    done = t1_process.make_transport(isolator("print('kept')"))(*place, REQUEST)
    assert done.returncode == t1_process.NOT_ENDED and done.stdout == "kept\n" and "still running" in done.stderr


def test_an_isolator_that_cannot_start_is_reported(place, isolator):
    path = isolator("")
    transport = t1_process.make_transport(path)
    path.unlink()
    done = transport(*place, REQUEST)
    assert done.returncode == 127 and done.stdout == "" and str(path) in done.stderr


@pytest.mark.parametrize("change", [
    {"max_usd": None}, {"max_usd": 0}, {"max_usd": -1.0}, {"max_usd": float("nan")}, {"max_usd": float("inf")},
    {"max_usd": True}, {"max_usd": "1"}, {"timeout": None}, {"timeout": 0}, {"timeout": float("inf")},
])
def test_a_request_without_a_real_ceiling_starts_nothing(place, isolator, change):
    marker = place[1] / "started"
    transport = t1_process.make_transport(isolator(f"open({str(marker)!r}, 'w')"))
    with pytest.raises(ValueError):
        transport(*place, replace(REQUEST, **change))
    assert not marker.exists()


@pytest.mark.parametrize("case", ["name", "relative", "missing", "folder", "not executable"])
def test_only_an_absolute_path_to_an_executable_file_is_accepted(tmp_path, isolator, monkeypatch, case):
    path = isolator("")
    monkeypatch.chdir(tmp_path)
    if case == "not executable":
        path.chmod(0o600)
    given = {"name": Path("sh"), "relative": Path(path.name), "missing": tmp_path / "none", "folder": tmp_path,
             "not executable": path}[case]
    with pytest.raises(ValueError):
        t1_process.make_transport(given)


def test_an_unsupported_platform_is_refused(isolator, monkeypatch):
    path = isolator("")
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(NotImplementedError):
        t1_process.make_transport(path)


@pytest.mark.parametrize("name", ["SIGTERM", "SIGKILL"])
def test_an_isolator_that_exits_just_before_the_signal_is_no_error(name):
    process = subprocess.Popen([sys.executable, "-I", "-c", ""], stdout=subprocess.PIPE, start_new_session=True)
    process.stdout.read()
    time.sleep(.2)
    t1_process._signal_group(process.pid, getattr(signal, name))
    assert process.wait() == 0
    t1_process._signal_group(process.pid, getattr(signal, name))
