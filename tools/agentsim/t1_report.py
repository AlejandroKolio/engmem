"""Offline blind adjudication and final reporting for T1 v2."""

import hashlib
import json
import math
import random
import secrets
from dataclasses import asdict
from pathlib import Path

from agentsim import live, t1, t1_dialogue
from agentsim.t1_records import ChainLog, assess, check_order

MANIFEST = "private-manifest.json"
JUDGE = "claude-sonnet-5-5"


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _batch(logs):
    return _digest(json.dumps([asdict(log) for log in logs], sort_keys=True).encode())


def _lines(rows):
    return "".join(json.dumps(row) + "\n" for row in rows).encode()


def _sample(grades):
    rng = random.Random(t1.SEED)
    mandatory = [row for row in grades if row["needs_human"]]
    others = [row for row in grades if not row["needs_human"]]
    sample = mandatory + rng.sample(others, math.ceil(len(others) * live.AUDIT_SHARE))
    rng.shuffle(sample)
    return sample


def _blind(grades, ids):
    tasks = {case.id: case.task() for case in t1.cases()}
    rows, key = [], []
    for grade, token in zip(_sample(grades), ids, strict=True):
        task = tasks[grade["instance"]]
        rows.append(dict(id=token, task=task.id, question=task.description, required=list(task.required),
                         stale=list(task.stale_patterns), answer=grade["answer"], human_verdict=None))
        key.append(dict(id=token, run_id=grade["run_id"]))
    return rows, key


def prepare(logs: list[ChainLog], directory: Path):
    check_order(logs, "confirmatory")
    grades = [assess(log) for log in logs]
    rows, key = _blind(grades, [secrets.token_hex(12) for _ in _sample(grades)])
    instructions = live.committed_instructions(t1.PRODUCT_REVISION)
    if not instructions:
        raise ValueError("frozen adjudication instructions unavailable")
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    judge = directory / "judge"
    judge.mkdir(mode=0o700)
    (judge / Path(live.INSTRUCTIONS_PATH).name).write_bytes(instructions)
    (judge / live.AUDIT_FILE).write_bytes(_lines(rows))
    (directory / live.AUDIT_FILE).write_bytes(_lines(rows))
    (directory / live.AUDIT_KEY_FILE).write_bytes(_lines(key))
    manifest = dict(batch=_batch(logs), input_sha256=_digest(_lines(rows)), key_sha256=_digest(_lines(key)),
                    plan=t1.summary()["plan_sha256"])
    (directory / MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")


def _verdicts(directory, logs, grades):
    audit = directory / live.AUDIT_FILE
    manifest = json.loads((directory / MANIFEST).read_bytes())
    key_data = (directory / live.AUDIT_KEY_FILE).read_bytes()
    if (manifest["batch"] != _batch(logs) or manifest["plan"] != t1.summary()["plan_sha256"]
            or manifest["key_sha256"] != _digest(key_data)):
        raise ValueError("unexpected batch, design or audit key")
    if not (directory / live.ADJUDICATION_FILE).is_file():
        raise ValueError("pending blind adjudication")
    if problem := live.adjudication_problem(audit):
        raise ValueError(problem)
    record = json.loads((directory / live.ADJUDICATION_FILE).read_bytes())
    rows = [json.loads(line) for line in audit.read_bytes().splitlines()]
    tokens = [row["id"] for row in rows]
    original, key = _blind(grades, tokens)
    if (record["model"] != JUDGE or record["rows"] != len(rows) or len(set(tokens)) != len(rows)
            or record["input_sha256"] != manifest["input_sha256"]
            or record["instructions_commit"] != t1.PRODUCT_REVISION or key_data != _lines(key)
            or _digest(_lines(original)) != manifest["input_sha256"]):
        raise ValueError("adjudication does not match the frozen input")
    for row, expected in zip(rows, original, strict=True):
        if type(row.get("human_verdict")) is not bool or dict(row, human_verdict=None) != expected:
            raise ValueError("missing verdict or changed audit content")
    return live.human_verdicts(audit)


def _observations(logs, grades):
    result = {}
    for family in ("find", "replace"):
        result[family] = {}
        for arm in t1.ARMS:
            pairs = [(log, grade) for log, grade in zip(logs, grades, strict=True)
                     if grade["family"] == family and grade["arm"] == arm]
            sessions = [s for log, _ in pairs for s in log.sessions]
            result[family][arm] = dict(
                wrote_a=sum(s.wrote_record for s in sessions if s.step == "A"),
                wrote_b=sum(s.wrote_record for s in sessions if s.step == "B"),
                marked_previous=sum(s.marked_previous for s in sessions if s.step == "B"),
                mentioned_change=sum(s.mentioned_change for s in sessions if s.step == "B"),
                unapproved_publication=sum("unapproved_publication" in log.deviations for log, _ in pairs),
                continued_after_stop=sum("continued_after_stop" in log.deviations for log, _ in pairs),
                multiple_publications=sum(len(t1_dialogue.publications(s.events)) > 1 for s in sessions),
                multiple_current=sum(log.current_records > 1 for log, _ in pairs),
                current_records=[log.current_records for log, _ in pairs],
                refused=sum(log.refused for log, _ in pairs),
                memory_reads=sum(any(s.memory_read for s in log.sessions[1:]) for log, _ in pairs),
                violations=sum(bool(log.violations) for log, _ in pairs),
                failed=sum(g["failed"] for _, g in pairs),
                unpriced=sum(g["cost_usd"] is None for _, g in pairs),
            )
    return result


def report(logs: list[ChainLog], directory: Path):
    from agentsim.t1_analysis import analyze

    check_order(logs, "confirmatory")
    grades = [assess(log) for log in logs]
    verdicts = _verdicts(directory, logs, grades)
    final, pending = live.apply_verdicts(grades, verdicts)
    if pending:
        raise ValueError("pending blind adjudication")
    controls = [g for g in grades if not g["needs_human"] and g["run_id"] in verdicts]
    audit = dict(flagged=len(verdicts) - len(controls), sampled=len(controls),
                 disagreements=sum(g["regex_correct"] != verdicts[g["run_id"]] for g in controls))
    result = analyze(final)
    incomplete = {
        family: dict(priced_pairs=row["cost_ratio"]["priced_pairs"], instances=row["instances"])
        for family, row in result["families"].items() if row["cost_ratio"]["priced_pairs"] < row["instances"]
    }
    return dict(result, incomplete_cost_coverage=incomplete, audit=audit, observations=_observations(logs, grades))
