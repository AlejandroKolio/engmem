from dataclasses import replace

import pytest

from agentsim import t1_billing
from test_t1_records import logs

pytestmark = pytest.mark.e2e


def example(totals, *, invalid=None):
    log = next(row for row in logs() if row.run.arm == "E")
    first = log.sessions[0]
    bills = [{"total_cost_usd": price, "input_tokens": count}
             for price, count in zip(totals, (25000, 30000, 37500), strict=True)]
    if invalid is not None:
        bills[1].update(invalid)
    calls = tuple(replace(call, usage=bill) for call, bill in zip(first.calls, bills, strict=True))
    return replace(log, sessions=(replace(first, calls=calls),))


def test_running_totals_reset_at_each_session():
    log = example([.10, .22, .37])
    assert t1_billing.audit([log, log]) == dict(calls=6, resumes=4, missing_usage=0,
                                                unchecked_resumes=0, suspect_resumes=0)


def test_incremental_reports_that_look_cumulative():
    log = example([.10, .12, .15])
    assert t1_billing.audit([log])["suspect_resumes"] == 2
    assert log.sessions[0].cost() == .15


@pytest.mark.parametrize("totals", [[.10, .16, .46], [.10, .34, .415]])
def test_both_agreement_boundaries_are_inclusive(totals):
    assert not t1_billing.audit([example(totals)])["suspect_resumes"]


@pytest.mark.parametrize("bad", [True, -1, 0, "30000", None, 1.5])
def test_invalid_or_empty_tokens_do_not_change_billing(bad):
    log = example([.10, .22, .37], invalid={"input_tokens": bad})
    assert t1_billing.audit([log]) == dict(calls=3, resumes=2, missing_usage=1,
                                           unchecked_resumes=1, suspect_resumes=0)


def test_missing_counter_leaves_both_intervals_unchecked():
    assert t1_billing.audit([example([.10, None, .37])]) == dict(
        calls=3, resumes=2, missing_usage=0, unchecked_resumes=2, suspect_resumes=0)


def test_cache_tokens_are_part_of_the_price_comparison():
    log = example([.1, .22, .37], invalid={"input_tokens": 0, "cache_read_input_tokens": 600000})
    assert t1_billing.audit([log]) == dict(calls=3, resumes=2, missing_usage=0,
                                           unchecked_resumes=0, suspect_resumes=0)
