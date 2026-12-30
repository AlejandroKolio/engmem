from dataclasses import replace

import pytest

from agentsim import live, t1
from agentsim.t1_records import Call, ChainLog, Session, assess, pilot

pytestmark = pytest.mark.e2e


def example(run):
    key = run.case.current
    answer = f"ANSWER: {key.header}, {key.minutes} min in {key.table}"
    start = Call(live.DEFAULT_MODEL, 0, {"total_cost_usd": 0.01})
    save = replace(start, usage={"total_cost_usd": 0.03})
    reply = replace(start, usage={"total_cost_usd": 0.04})
    sessions = []
    for step in run.steps:
        is_e = run.arm == "E"
        calls = (start, save, reply) if is_e else (start,)
        sessions.append(Session(step, calls, answer if step == "C" else "Recorded",
                                lookups=int(is_e and step == "C"), save_stop="final" if is_e else None))
    return ChainLog(run, tuple(sessions), violations=(), refused=False, current_records=0)


def logs(stage="pilot"):
    return [example(run) for run in t1.plan(stage)]


def test_pilot_counts_running_totals_once_and_never_gates_on_success_or_persistence():
    data = logs()
    data[0] = replace(data[0], sessions=(*data[0].sessions[:-1], replace(data[0].sessions[-1], answer="ANSWER: unknown")))
    report = pilot(data, budget=20, judging=1)
    assert report["pilot_usd"] == pytest.approx(0.32)
    assert report["projected_usd"] == pytest.approx(13.8)
    assert report["within_budget"] is True
    assert "correct" not in str(report)
    assert not pilot(data, budget=14, judging=1)["within_budget"]
    assert not pilot(data, budget=500, judging=190)["within_budget"]


@pytest.mark.parametrize("bad", [0, -1, None, float("nan"), float("inf"), True])
def test_unapproved_or_invalid_budget_refused(bad):
    with pytest.raises(ValueError):
        pilot(logs(), budget=bad, judging=0)


@pytest.mark.parametrize("change", [
    {"answer": "no marker"}, {"lookups": 0}, {"save_stop": "bound"}, {"save_stop": None},
    {"memory_read": True}, {"step": "A"},
])
def test_pilot_refuses_incomplete_c(change):
    data = logs()
    i = next(i for i, log in enumerate(data) if log.run.arm == "E")
    entry = data[i]
    data[i] = replace(entry, sessions=(*entry.sessions[:-1], replace(entry.sessions[-1], **change)))
    with pytest.raises(ValueError):
        pilot(data, budget=100, judging=0)


@pytest.mark.parametrize("bad", [
    {"model": "other"}, {"returncode": 1}, {"usage": {}}, {"usage": {"total_cost_usd": 0.005}},
    {"usage": {"total_cost_usd": float("nan")}},
])
def test_check_every_save_reply(bad):
    data = logs()
    i = next(i for i, log in enumerate(data) if log.run.arm == "E")
    first = data[i].sessions[0]
    broken = replace(first, calls=(*first.calls[:-1], replace(first.calls[-1], **bad)))
    data[i] = replace(data[i], sessions=(broken, *data[i].sessions[1:]))
    with pytest.raises(ValueError):
        pilot(data, budget=100, judging=0)


def test_pilot_requires_exact_blocks_and_is_not_confirmatory():
    data = logs()
    for incomplete in (data[:-1], data + data[:1], data[::-1], logs("confirmatory")):
        with pytest.raises(ValueError):
            pilot(incomplete, budget=100, judging=0)


def test_record_correctness_cost_and_contamination_are_distinct():
    entry = next(r for r in logs() if r.run.arm == "E" and r.run.case.family == "replace")
    row = assess(entry)
    assert row["correct"] and not row["needs_human"] and row["cost_usd"] == pytest.approx(0.12)
    refused = assess(replace(entry, sessions=entry.sessions[:1], refused=True))
    assert not refused["correct"] and refused["cost_usd"] is None
    dirty = assess(replace(entry, violations=("unauthorised write",)))
    assert not dirty["correct"] and dirty["cost_usd"] == row["cost_usd"]
    a, b, c = entry.sessions
    read = assess(replace(entry, sessions=(a, replace(b, memory_read=True), c)))
    assert not read["correct"] and read["cost_usd"] == row["cost_usd"]
    gap = replace(a, calls=(a.calls[0], replace(a.calls[1], usage={}), a.calls[2]))
    unknown = assess(replace(entry, sessions=(gap, b, c)))
    assert unknown["correct"] and unknown["cost_usd"] is None
    mixed = replace(c, answer=c.answer + f" or {entry.run.case.initial.minutes} min")
    assert assess(replace(entry, sessions=(a, b, mixed)))["needs_human"]


def test_zero_billing_must_not_look_like_a_free_chain():
    data = logs()
    index = next(i for i, log in enumerate(data) if log.run.arm == "N")
    entry = data[index]
    first = entry.sessions[0]
    free = replace(first.calls[0], usage={"total_cost_usd": 0.0})
    data[index] = replace(entry, sessions=(replace(first, calls=(free,)),))
    with pytest.raises(ValueError):
        pilot(data, budget=100, judging=0)


def test_confirmatory_failed_call_never_scores_a_correct_answer():
    entry = next(r for r in logs() if r.run.arm == "N")
    c = entry.sessions[0]
    failed = replace(c.calls[0], returncode=1)
    assert not assess(replace(entry, sessions=(replace(c, calls=(failed,)),)))["correct"]


def test_chain_sum_is_decimal_at_an_exact_threshold():
    log = next(entry for entry in logs() if entry.run.steps == "AC" and entry.run.arm == "GN+")
    sessions = tuple(replace(s, calls=(replace(s.calls[0], usage={"total_cost_usd": price}),))
                     for s, price in zip(log.sessions, (0.1, 0.2)))
    assert assess(replace(log, sessions=sessions))["cost_usd"] == 0.3


def test_pilot_projection_includes_pilot_spend_at_the_exact_budget_limit():
    data = logs()
    assert pilot(data, budget=14.12, judging=1)["within_budget"]


def test_timeout_of_writer_and_failed_c_save_do_not_erase_a_good_c_answer():
    entry = next(r for r in logs() if r.run.arm == "E" and r.run.steps == "AC")
    a, c = entry.sessions
    timed = replace(a, calls=(Call("", 124, {}),), save_stop=None)
    row = assess(replace(entry, sessions=(timed, c)))
    assert row["failed"] and row["correct"] and row["cost_usd"] is None
    failed = replace(c, calls=(c.calls[0], replace(c.calls[1], returncode=1)), save_stop="failed")
    row = assess(replace(entry, sessions=(a, failed)))
    assert row["failed"] and row["correct"] and row["cost_usd"] == pytest.approx(.07)
    row = assess(replace(entry, sessions=(timed,)))
    assert row["failed"] and not row["correct"] and row["cost_usd"] is None
    with pytest.raises(ValueError):
        assess(replace(entry, sessions=(a,)))


def test_failed_finder_without_model_is_retained_and_unpriced():
    entry = next(r for r in logs() if r.run.arm == "N")
    timed = replace(entry.sessions[0], calls=(Call("", 124, {}),), answer="")
    row = assess(replace(entry, sessions=(timed,)))
    assert row["failed"] and not row["correct"] and row["cost_usd"] is None
