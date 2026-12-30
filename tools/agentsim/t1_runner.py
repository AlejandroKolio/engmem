"""T1 collection controller. A caller supplies the isolated transport and the dialogue labeler."""

import hashlib
import json
import os
import tempfile
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from agentsim import live, t1, t1_capture, t1_chain, t1_dialogue, t1_files, t1_offline, t1_records
from agentsim.sandbox import Completed, Sandbox, check_allowed


TRANSPORT_FAILURES = (125, 127)


@dataclass(frozen=True)
class Request:
    prompt: str
    tools: str
    resume: str | None
    model: str = live.DEFAULT_MODEL
    max_turns: int = live.MAX_TURNS
    timeout: int = live.LIVE_TIMEOUT
    max_usd: float | None = None


Transport = Callable[[Sandbox, Path, Request], Completed]


class StageInterrupted(RuntimeError):
    def __init__(self, signal_name):
        self.signal_name = signal_name
        super().__init__(f"stage interrupted by {signal_name}")


def _write(path, value):
    with path.open("x", encoding="utf-8") as output:
        json.dump(value, output, allow_nan=False)
        output.write("\n")


def _prepare(root, run):
    box = Sandbox.create(root, inherit_env=False)
    scratch = box.root / "tmp"
    scratch.mkdir()
    box.env.update({key: str(scratch) for key in ("TMPDIR", "TMP", "TEMP")})
    checkout = box.ensure_checkout(run.case.task().repo)
    if run.arm == "E":
        box.setup_engmem("store", "set", str(box.store), cwd=checkout)
        box.setup_engmem("install", "--agent", "claude", cwd=checkout)
        if not box.setup_engmem("mode", "show", cwd=checkout).stdout.startswith("mode: daily"):
            raise ValueError("the E arm requires daily mode")
    elif run.arm != "N":
        (checkout / "notes").mkdir()
    box.env.update(PATH=os.defpath, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    return box, checkout


@dataclass
class _Collector:
    run: t1.Chain
    box: Sandbox
    checkout: Path
    private: Path
    invoke: Transport
    seen: set[str]
    correct_label: Callable | None = None
    violations: list[str] = field(default_factory=list)
    calls: int = 0

    def snapshot(self):
        return t1_files.snapshot(self.run.arm, self.checkout, self.box.store)

    def changes(self, before, after, step):
        case = self.run.case
        return t1_files.changes(before, after, step=step, old_minutes=case.initial.minutes,
                                new_minutes=case.current.minutes)

    def session(self, step, prior, label):
        initial = self.snapshot()
        current = initial
        memory_read = False
        has_memory = step != self.run.steps[0] or live._projects_hold_files(self.box)

        def perform(prompt, tools, resume):
            nonlocal current, memory_read
            request = Request(prompt, tools, resume)
            done = self.invoke(self.box, self.checkout, request)
            self.calls += 1
            _write(self.private / f"call-{self.calls:03}.json",
                   dict(step=step, request=asdict(request), response=asdict(done)))
            if done.returncode in TRANSPORT_FAILURES:
                raise RuntimeError(f"T1 transport unavailable or not quiescent ({done.returncode})")
            after = self.snapshot()
            _write(self.private / f"snapshot-{self.calls:03}.json", asdict(after))
            turn = t1_capture.parse(done)
            if resume is None and turn.session:
                if turn.session in self.seen:
                    raise ValueError("reused session for a new T1 step")
                self.seen.add(turn.session)
            store = self.box.store if self.run.arm == "E" else None
            for issue in live.read_violations(turn.tools, self.box.root, self.checkout, store):
                if live.MEMORY_READ in issue:
                    memory_read = True
                    if not has_memory:
                        continue
                self.violations.append(issue)
            change = self.changes(current, after, step)
            self.violations.extend(change.violations)
            current = after
            return t1_chain.Evidence(turn, change.publications)

        def recorded_label(text):
            kind, document = label(text)
            _write(self.private / f"label-{self.calls:03}.json", dict(kind=kind, document=document))
            if self.correct_label is None:
                return kind, document
            try:
                t1_chain._agent_event(text, lambda _: (kind, document))
            except ValueError as error:
                kind, document = self.correct_label(text, str(error))
                _write(self.private / f"label-{self.calls:03}-corrected.json", dict(kind=kind, document=document))
            return kind, document

        session = t1_chain.collect(self.run, step, perform, recorded_label, prior)
        total = self.changes(initial, current, step)
        wrote = bool(t1_dialogue.publications(session.events)) if self.run.arm == "E" else total.wrote_record
        return replace(session, memory_read=memory_read, wrote_record=wrote,
                       marked_previous=total.marked_previous, mentioned_change=total.mentioned_change)


def collect_chain(run: t1.Chain, private: Path, invoke: Transport, label: t1_chain.Label, *,
                  seen=None, correct_label=None):
    private = check_allowed(private)
    private.mkdir(mode=0o700, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="engmem-t1-") as root:
        box, checkout = _prepare(Path(root), run)
        collector = _Collector(run, box, checkout, private, invoke, seen if seen is not None else set(),
                               correct_label)
        _write(private / "snapshot-000.json", asdict(collector.snapshot()))
        before = live.memory_files(box, checkout)
        prior = None
        sessions = []
        refused = False
        for step in run.steps:
            carried = live.carried_memory(box, checkout, before)
            if carried:
                collector.violations.extend(f"carried memory: {path}" for path in carried)
                refused = True
                break
            session = collector.session(step, prior, label)
            sessions.append(asdict(session))
            _write(private / f"step-{step}.json", sessions[-1])
            if step == "A":
                published = t1_dialogue.publications(session.events)
                prior = published[0] if len(published) == 1 else None
        row = dict(instance=run.case.id, arm=run.arm, sessions=sessions, refused=refused,
                   violations=collector.violations, current_records=collector.snapshot().current_records)
        _write(private / "chain.json", row)
        return row


def _manifest(directory):
    manifest = json.loads((directory / "plan.json").read_bytes())
    if manifest["plan_sha256"] != t1.summary()["plan_sha256"]:
        raise ValueError("archive belongs to another T1 plan")
    return manifest


def completed(directory: Path):
    """Read the verified prefix for inspection only. Never invoke a transport."""
    directory = check_allowed(directory)
    rows = []
    for index, run in enumerate(t1.plan(_manifest(directory)["stage"])):
        folder = directory / f"{index:04}"
        receipt = folder / "chain.sha256"
        if not receipt.is_file():
            break
        data = (folder / "chain.json").read_bytes()
        if hashlib.sha256(data).hexdigest() != json.loads(receipt.read_bytes()):
            raise ValueError(f"chain {index} disagrees with its receipt")
        row = json.loads(data)
        if (row["instance"], row["arm"]) != (run.case.id, run.arm):
            raise ValueError("unexpected T1 chain order")
        rows.append(row)
    return rows


def verified_batch(directory: Path):
    directory = check_allowed(directory)
    manifest = _manifest(directory)
    stage = manifest["stage"]
    if (directory / "interrupted.json").exists() or not (directory / "ready.json").is_file():
        raise ValueError("incomplete or interrupted T1 collection")
    rows = completed(directory)
    if len(rows) != len(t1.plan(stage)):
        raise ValueError("incomplete T1 chain receipts")
    batch = dict(manifest, chains=rows)
    for log in t1_offline.decode(batch, stage):
        t1_records.assess(log)
    return batch


def assemble(directory: Path):
    directory = check_allowed(directory)
    batch = verified_batch(directory)
    path = directory / (batch["stage"] + ".json")
    _write(path, batch)
    return path


def collect_stage(stage: str, directory: Path, invoke: Transport, label: t1_chain.Label, *,
                  check_complete=None, correct_label=None, registration=None, verify=None, on_interrupt=None):
    runs = t1.plan(stage)
    directory = check_allowed(directory)
    directory.mkdir(mode=0o700, exist_ok=False)
    if verify:
        verify(0)
    if registration is not None:
        _write(directory / "registration.json", registration)
    _write(directory / "plan.json", dict(stage=stage, plan_sha256=t1.summary()["plan_sha256"]))
    seen = set()
    count = 0
    try:
        for index, run in enumerate(runs):
            if index and verify:
                verify(index)
            folder = directory / f"{index:04}"
            collect_chain(run, folder, invoke, label, seen=seen, correct_label=correct_label)
            data = (folder / "chain.json").read_bytes()
            _write(folder / "chain.sha256", hashlib.sha256(data).hexdigest())
            count += 1
        if verify:
            verify(len(runs))
        if check_complete is not None:
            check_complete()
    except (Exception, KeyboardInterrupt) as error:
        reason = error.signal_name if isinstance(error, StageInterrupted) else type(error).__name__
        _write(directory / "interrupted.json", dict(completed=count, reason=reason,
                                                    chain=f"{count:04}" if count < len(runs) else None))
        if on_interrupt:
            on_interrupt(error)
        raise
    _write(directory / "ready.json", dict(chains=count))
    return assemble(directory)
