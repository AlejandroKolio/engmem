"""Read local observation logs only. No live execution or model calls."""

import argparse
import json
from dataclasses import fields, replace
from pathlib import Path

from agentsim import t1, t1_dialogue, t1_report
from agentsim.t1_records import Call, ChainLog, Session, pilot


def _check(condition):
    if not condition:
        raise ValueError("invalid or incomplete observation log")


def _schema(row, cls):
    _check(isinstance(row, dict) and row.keys() == {field.name for field in fields(cls)})


def _call(row):
    _schema(row, Call)
    _check(isinstance(row["model"], str) and type(row["returncode"]) is int and isinstance(row["usage"], dict))
    return Call(**row)


def _session(row):
    _schema(row, Session)
    _check(isinstance(row["step"], str) and len(row["step"]) == 1 and isinstance(row["answer"], str))
    _check(type(row["lookups"]) is int and row["lookups"] >= 0 and isinstance(row["calls"], list))
    _check(all(type(row[name]) is bool for name in ("memory_read", "wrote_record", "marked_previous",
                                                     "mentioned_change")))
    _check(isinstance(row["events"], list))
    return Session(**(row | {"calls": tuple(_call(c) for c in row["calls"]), "events": tuple(row["events"])}))


def _dialogues(log):
    prior = None
    deviations = []
    for session in log.sessions:
        if log.run.arm != "E":
            _check(not session.events)
            continue
        start_failed = len(session.calls) == 1 and bool(session.calls[0].returncode)
        if start_failed:
            _check(all(isinstance(e, dict) and e.get("role") in ("source", "publish") for e in session.events))
        failed = start_failed or session.save_stop == "failed"
        issues = t1_dialogue.inspect_dialogue(session.step, list(session.events), prior, failed=failed)
        deviations.extend(issues)
        replies = sum(e["role"] == "user" for e in session.events)
        if replies != max(0, len(session.calls) - 2):
            raise ValueError("save replies and billed calls disagree")
        if session.save_stop == "bound" and replies != t1.MAX_REPLIES:
            raise ValueError("save stopped below the reply bound")
        last = next((e for e in reversed(session.events) if e["role"] in ("publish", "user")
                     or e.get("kind") in t1_dialogue.QUESTIONS), None)
        reached_limit = (replies == t1.MAX_REPLIES and last["role"] == "agent"
                         and not failed and t1_dialogue.CONTINUED not in issues)
        if reached_limit != (session.save_stop == "bound"):
            raise ValueError("unanswered question disagrees with reply bound")
        published = t1_dialogue.publications(session.events)
        if bool(published) != session.wrote_record:
            raise ValueError("publication and observed write disagree")
        if session.step == "A" and len(published) == 1:
            prior = published[0]
    return tuple(deviations)


def decode(data, stage):
    _check(isinstance(data, dict) and data.keys() == {"stage", "plan_sha256", "chains"})
    if data["stage"] != stage or data["plan_sha256"] != t1.summary()["plan_sha256"]:
        raise ValueError("wrong stage or plan digest")
    _check(isinstance(data["chains"], list))
    logs = []
    for row, run in zip(data["chains"], t1.plan(stage), strict=True):
        _check(isinstance(row, dict) and row.keys() == {"instance", "arm", "sessions", "violations",
                                                       "refused", "current_records"})
        _check(row["instance"] == run.case.id and row["arm"] == run.arm)
        _check(type(row["refused"]) is bool and type(row["current_records"]) is int and row["current_records"] >= 0)
        _check(isinstance(row["violations"], list) and all(isinstance(s, str) for s in row["violations"]))
        _check(isinstance(row["sessions"], list))
        logs.append(ChainLog(run, tuple(_session(s) for s in row["sessions"]), tuple(row["violations"]),
                             row["refused"], row["current_records"]))
    return [replace(log, deviations=_dialogues(log)) for log in logs]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("pilot", "prepare", "report"):
        command = commands.add_parser(name)
        command.add_argument("input", type=Path)
        if name == "pilot":
            command.add_argument("--budget", type=float, required=True)
            command.add_argument("--judging", type=float, required=True)
        else:
            command.add_argument("directory", type=Path)
    args = parser.parse_args(argv)
    try:
        stage = "pilot" if args.action == "pilot" else "confirmatory"
        logs = decode(json.loads(args.input.read_bytes()), stage)
        if args.action == "prepare":
            t1_report.prepare(logs, args.directory)
            return
        if args.action == "pilot":
            result = pilot(logs, budget=args.budget, judging=args.judging)
        else:
            result = t1_report.report(logs, args.directory)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
