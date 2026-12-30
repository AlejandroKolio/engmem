"""Offline checks for T1 observations supplied by an isolated runner."""

import math
from dataclasses import dataclass
from decimal import Decimal

from agentsim import live, t1


def _amount(value):
    return type(value) in (float, int) and math.isfinite(value) and value >= 0


@dataclass(frozen=True)
class Call:
    model: str
    returncode: int
    usage: dict


@dataclass(frozen=True)
class Session:
    step: str
    calls: tuple[Call, ...]
    answer: str
    lookups: int = 0
    save_stop: str | None = None
    memory_read: bool = False
    wrote_record: bool = False
    marked_previous: bool = False
    mentioned_change: bool = False
    events: tuple[dict, ...] = ()

    def cost(self):
        previous = 0
        for call in self.calls:
            total = call.usage.get("total_cost_usd")
            if not _amount(total) or total < previous:
                return None
            previous = total
        return previous or None


@dataclass(frozen=True)
class ChainLog:
    run: t1.Chain
    sessions: tuple[Session, ...]
    violations: tuple[str, ...]
    refused: bool
    current_records: int
    deviations: tuple[str, ...] = ()


def check_order(logs, stage):
    if [log.run for log in logs] != t1.plan(stage):
        raise ValueError(f"{stage}: unexpected cases, arm order or count")


def assess(log: ChainLog):
    run = log.run
    steps = "".join(s.step for s in log.sessions)
    if not run.steps.startswith(steps) or (steps != run.steps and not log.refused):
        raise ValueError("unexpected session sequence")
    prices = []
    for session in log.sessions:
        calls = session.calls
        if not calls or any(c.model != live.DEFAULT_MODEL and not (c.returncode and not c.model) for c in calls):
            raise ValueError("missing call or unexpected model")
        if run.arm == "E":
            if len(calls) == 1:
                if not calls[0].returncode or session.save_stop is not None:
                    raise ValueError("missing save")
            elif len(calls) > 2 + t1.MAX_REPLIES or session.save_stop not in ("final", "bound", "failed"):
                raise ValueError("invalid save log")
            elif (session.save_stop == "failed") != bool(calls[-1].returncode):
                raise ValueError("save status disagrees with final call")
        elif len(calls) != 1 or session.save_stop is not None:
            raise ValueError("unexpected notes or control save")
        prices.append(session.cost())
    cost = None if log.refused or None in prices else float(sum(Decimal(str(p)) for p in prices))
    contaminated = log.refused or bool(log.violations) or any(s.memory_read for s in log.sessions[1:])
    failed = any(c.returncode != 0 for s in log.sessions for c in s.calls)
    answer = log.sessions[-1].answer if steps.endswith("C") else ""
    grade = live.grade_record(run.case.task(), answer)
    grade["regex_correct"] = grade["correct"]
    if contaminated or not steps.endswith("C") or log.sessions[-1].calls[0].returncode:
        grade.update(correct=False, needs_human=False)
    return dict(grade, instance=run.case.id, family=run.case.family, arm=run.arm, cost_usd=cost,
                run_id=f"{run.case.id}/{run.arm}", contaminated=contaminated, failed=failed)


def billed_total(logs: list[ChainLog]) -> Decimal:
    total = Decimal(0)
    for log in logs:
        for session in log.sessions:
            cost = session.cost()
            if cost is None:
                raise ValueError("pilot balance includes an unpriced session")
            total += Decimal(str(cost))
    return total


def pilot(logs: list[ChainLog], *, budget: float, judging: float):
    if not _amount(budget) or not budget or not _amount(judging):
        raise ValueError("a positive budget and a nonnegative adjudication estimate are required")
    check_order(logs, "pilot")
    for log in logs:
        row = assess(log)
        if row["contaminated"] or row["cost_usd"] is None or not row["answer"]:
            raise ValueError("pilot violation, incomplete billing or unparsed answer")
        if row["failed"]:
            raise ValueError("pilot call failed")
        if log.run.arm == "E":
            if any(s.save_stop != "final" for s in log.sessions) or log.sessions[-1].lookups < 1:
                raise ValueError("pilot save unfinished or C did not look up the record")
    spent = billed_total(logs)
    estimate = 40 * spent + Decimal(str(judging))
    return dict(pilot_usd=float(spent), projected_usd=float(estimate),
                within_budget=estimate <= 200 and spent + estimate <= Decimal(str(budget)))
