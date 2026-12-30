"""Owner-supplied T1 limits. The isolated transport must enforce the individual request ceiling."""

from dataclasses import asdict, dataclass, field, replace
from datetime import date
from decimal import Decimal
from pathlib import Path

from agentsim import live, t1, t1_offline, t1_records, t1_runner


@dataclass(frozen=True)
class Limits:
    cutoff: str
    budget_usd: float
    judging_usd: float
    per_call_usd: float
    plan_sha256: str
    product: str

    def __post_init__(self):
        if not isinstance(self.cutoff, str) or date.fromisoformat(self.cutoff).isoformat() != self.cutoff:
            raise ValueError("use the approved YYYY-MM-DD cutoff")
        if self.product != t1.PRODUCT_REVISION or self.plan_sha256 != t1.summary()["plan_sha256"]:
            raise ValueError("unexpected T1 product or plan")
        if not all(t1_records._amount(n) for n in (self.budget_usd, self.judging_usd, self.per_call_usd)):
            raise ValueError("invalid dollar amounts")
        if not self.per_call_usd or self.budget_usd <= self.judging_usd:
            raise ValueError("no spending allowance")


@dataclass
class Meter:
    limits: Limits
    remaining: Decimal
    reserve_missing: bool = False
    totals: dict[str, Decimal] = field(default_factory=dict)
    reserved: dict[str, Decimal] = field(default_factory=dict)
    unpriced_calls: int = 0
    stopped: str = ""

    def check_complete(self):
        if self.stopped:
            raise ValueError(self.stopped)

    def guard(self, transport, *, prepare_call=None):
        def invoke(box, checkout, request):
            self.check_complete()
            ceiling = Decimal(str(self.limits.per_call_usd))
            if self.remaining < ceiling:
                raise ValueError("not enough budget to reserve one more call")
            if request.resume and request.resume not in self.totals:
                raise ValueError("unknown session counter")
            if prepare_call is not None:
                box = prepare_call(box, request)
            self.stopped = "no confirmed bill for previous call"
            self.remaining -= ceiling
            self.unpriced_calls += 1
            done = transport(box, checkout, replace(request, max_usd=self.limits.per_call_usd))
            if done.returncode in t1_runner.TRANSPORT_FAILURES:
                self.stopped = f"unconfirmed transport exit {done.returncode}"
                return done
            raw = live.claude_usage(done.stdout).get("total_cost_usd")
            session = live.claude_session(done.stdout)
            if session and ((request.resume and request.resume != session)
                            or (not request.resume and session in self.totals)):
                return done
            if raw is None and self.reserve_missing:
                key = session or request.resume
                if key:
                    self.totals.setdefault(key, Decimal(0))
                    self.reserved[key] = self.reserved.get(key, Decimal(0)) + ceiling
                self.stopped = ""
                return done
            if not session or not t1_records._amount(raw) or not raw:
                return done
            total = Decimal(str(raw))
            delta = total - self.totals.get(session, Decimal(0))
            if delta < 0:
                return done
            delta -= self.reserved.pop(session, Decimal(0))
            self.totals[session] = total
            self.remaining += ceiling - delta
            self.unpriced_calls -= 1
            self.stopped = "transport exceeded per-call limit" if delta > ceiling else ""
            return done
        return invoke


def open_stage(stage: str, limits: Limits, pilot=None) -> Meter:
    remaining = Decimal(str(limits.budget_usd)) - Decimal(str(limits.judging_usd))
    if stage == "pilot" and pilot is None:
        return Meter(limits, remaining)
    if stage != "confirmatory" or pilot is None:
        raise ValueError("confirmatory requires a completed pilot and pilot requires a fresh batch")
    logs = t1_offline.decode(pilot, "pilot")
    result = t1_records.pilot(logs, budget=limits.budget_usd, judging=limits.judging_usd)
    if not result["within_budget"]:
        raise ValueError("projected cost exceeds the approved budget or protocol cap")
    return Meter(limits, min(remaining - t1_records.billed_total(logs),
                             Decimal(200) - Decimal(str(limits.judging_usd))), reserve_missing=True)


def collect(stage: str, directory: Path, transport, label, limits: Limits, *, pilot=None, correct_label=None,
            registration=None, verify=None, prepare_call=None):
    meter = open_stage(stage, limits, pilot)

    def record(stop):
        t1_runner._write(directory / "accounting.json", dict(limits=asdict(limits), stop=stop,
                                                            remaining=str(meter.remaining),
                                                            unpriced_calls=meter.unpriced_calls))

    def finish():
        meter.check_complete()
        record("")

    def interrupted(error):
        record(meter.stopped or type(error).__name__)

    return t1_runner.collect_stage(stage, directory, meter.guard(transport, prepare_call=prepare_call), label,
                                   check_complete=finish, correct_label=correct_label, registration=registration,
                                   verify=verify, on_interrupt=interrupted)
