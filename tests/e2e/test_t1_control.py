from dataclasses import replace
from decimal import Decimal

import pytest

from agentsim import t1, t1_control, t1_runner
from test_t1_offline import batch
from test_t1_runner import answer

pytestmark = pytest.mark.e2e


def settings(**overrides):
    fields = dict(cutoff="2026-12-30", budget_usd=50, judging_usd=2, per_call_usd=.5,
                  plan_sha256=t1.summary()["plan_sha256"], product=t1.PRODUCT_REVISION)
    return t1_control.Limits(**(fields | overrides))


@pytest.mark.parametrize("change", [
    {"budget_usd": None}, {"budget_usd": -1}, {"budget_usd": True}, {"cutoff": ""},
    {"cutoff": "2026-02-31"}, {"judging_usd": float("nan")}, {"per_call_usd": 0},
    {"plan_sha256": "wrong"}, {"product": "other"},
])
def test_bad_configuration_never_reaches_transport(change):
    with pytest.raises(ValueError):
        settings(**change)


def test_confirmatory_requires_passed_matching_pilot_and_budget():
    data = batch("pilot")
    with pytest.raises(ValueError):
        t1_control.open_stage("confirmatory", settings())
    with pytest.raises(ValueError):
        t1_control.open_stage("confirmatory", settings(budget_usd=10), data)
    with pytest.raises(ValueError):
        t1_control.open_stage("pilot", settings(), data)
    meter = t1_control.open_stage("confirmatory", settings(), data)
    assert meter.remaining == Decimal("47.68")
    data["chains"][1]["sessions"][0]["calls"][0]["model"] = "other"
    with pytest.raises(ValueError):
        t1_control.open_stage("confirmatory", settings(), data)


def test_bill_cumulative_session_totals_and_stop_before_next_request():
    meter = t1_control.open_stage("pilot", settings(budget_usd=1, judging_usd=.1, per_call_usd=.3))
    req = t1_runner.Request("start", "Read", None)
    sent = []

    def fixture(box, checkout, request):
        sent.append(request)
        return answer(request.resume or str(len(sent)), "ok", [.2, .4, .3][len(sent)-1])

    invoke = meter.guard(fixture)
    invoke(None, None, req)
    invoke(None, None, replace(req, resume="1"))
    invoke(None, None, req)
    assert meter.remaining == Decimal(".2")
    with pytest.raises(ValueError):
        invoke(None, None, req)
    assert len(sent) == 3 and all(r.max_usd == .3 for r in sent)


@pytest.mark.parametrize("bad", [.9, None, -1])
def test_unpriced_or_excessive_bill_stops_before_another_call(bad):
    meter = t1_control.open_stage("pilot", settings())
    sent = []

    def transport(*args):
        sent.append(1)
        return answer("first", "ok", bad)
    invoke = meter.guard(transport)
    req = t1_runner.Request("start", "Read", None)
    invoke(None, None, req)
    with pytest.raises(ValueError):
        invoke(None, None, req)
    assert len(sent) == 1


def test_last_call_cannot_leave_a_valid_stage_with_an_excess_bill(tmp_path):
    count = 0

    def transport(box, checkout, request):
        nonlocal count
        count += 1
        return answer(request.resume or str(count), "ANSWER: unknown", .6 if count == 22 else .01)

    out = tmp_path / "private"
    with pytest.raises(ValueError, match="per-call"):
        t1_control.collect("pilot", out, transport, lambda _: ("message", None), settings())
    assert len(list(out.glob("*/call-*.json"))) == 22
    assert not (out / "pilot.json").exists()


def test_confirmatory_missing_bills_reserve_full_cost_without_discarding_the_remaining_run():
    from agentsim.sandbox import Completed
    meter = t1_control.open_stage("confirmatory", settings(), batch("pilot"))
    results = iter([Completed("", "", 124, 900), answer("ok", "start", .2),
                    answer("ok", "resume", None), answer("ok", "reply", .95), answer("next", "ok", .1)])
    guarded = meter.guard(lambda *_: next(results))
    start = t1_runner.Request("start", "Read", None)
    for request in [start, start, replace(start, resume="ok"), replace(start, resume="ok"), start]:
        guarded(None, None, request)
    meter.check_complete()
    assert meter.remaining == Decimal("46.13")
    assert meter.unpriced_calls == 2


def test_a_decreasing_counter_still_stops_the_confirmatory_run():
    meter = t1_control.open_stage("confirmatory", settings(), batch("pilot"))
    results = iter([answer("same", "x", .4), answer("same", "y", .3)])
    guarded = meter.guard(lambda *_: next(results))
    request = t1_runner.Request("start", "Read", None)
    guarded(None, None, request)
    guarded(None, None, replace(request, resume="same"))
    with pytest.raises(ValueError):
        meter.check_complete()


def test_unconfirmed_last_call_reserves_one_ceiling_even_if_transport_raises():
    meter = t1_control.open_stage("pilot", settings(budget_usd=1, judging_usd=.1, per_call_usd=.3))
    req = t1_runner.Request("start", "Read", None)
    meter.guard(lambda *_: answer("session", "a", .15))(None, None, req)

    def interrupted(*args):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        meter.guard(interrupted)(None, None, replace(req, resume="session"))
    assert meter.unpriced_calls == 1 and meter.remaining == Decimal(".45")
    assert meter.totals == {"session": Decimal(".15")}
    with pytest.raises(ValueError, match="no confirmed bill"):
        meter.check_complete()


def test_pilot_projection_and_opening_balance_use_unrounded_session_bills():
    data = batch("pilot")
    row = next(item for item in data["chains"] if item["arm"] == "GN+")
    row["sessions"][0]["calls"][0]["usage"]["total_cost_usd"] = .010000000000000002
    meter = t1_control.open_stage("confirmatory", settings(), data)
    assert meter.remaining == Decimal("47.679999999999999998")
    with pytest.raises(ValueError, match="projected cost"):
        t1_control.open_stage("confirmatory", settings(budget_usd=15.12), data)


@pytest.mark.parametrize("code", [125, 127])
@pytest.mark.parametrize("stage", ["pilot", "confirmatory"])
def test_failed_transport_never_releases_the_ceiling_on_partial_output(tmp_path, code, stage):
    import json

    out = tmp_path / "private"
    sent = []

    def fixture(box, checkout, request):
        sent.append(request)
        return replace(answer("unconfirmed", "partial", .01), returncode=code)

    pilot = batch("pilot") if stage == "confirmatory" else None
    with pytest.raises(RuntimeError, match="transport"):
        t1_control.collect(stage, out, fixture, lambda _: ("message", None), settings(), pilot=pilot)
    accounting = json.loads((out / "accounting.json").read_text())
    assert len(sent) == 1
    assert accounting["unpriced_calls"] == 1
    assert Decimal(accounting["remaining"]) == Decimal("47.5" if stage == "pilot" else "47.18")
    assert str(code) in accounting["stop"]
    assert len(list(out.glob("*/call-001.json"))) == 1
    assert not list(out.glob("*/snapshot-001.json")) and not (out / "ready.json").exists()
