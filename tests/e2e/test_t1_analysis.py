"""The writing protocol's statistics and decision rules (contracts/e2e.md, "Pre-registered protocol:
writing, engmem against a notes folder"), on synthetic rows only."""

from __future__ import annotations

import copy
import itertools
import json
import math
import random

import pytest

from agentsim import decision, t1_analysis as t1

pytestmark = pytest.mark.e2e

ARMS = ("E", "GN+", "GN", "N")
BETTER, FOLDER, TIE = "engmem better", "notes folder better", "tie"
E_CHEAPER, FOLDER_CHEAPER = "same accuracy, engmem cheaper", "same accuracy, notes folder cheaper"
OPEN = "inconclusive"


def _family(family, correct=None, cost=None):
    """40 instances per arm; `correct` and `cost` map an arm to a value or a function of the index."""
    correct = {"E": 40, "GN+": 40, "GN": 40, "N": 0, **(correct or {})}
    cost = {arm: 1.0 for arm in ARMS} | (cost or {})
    return [
        {"family": family, "instance": f"{family}-{i:02d}", "arm": arm,
         "correct": i < correct[arm] if isinstance(correct[arm], int) else correct[arm](i),
         "cost_usd": cost[arm](i) if callable(cost[arm]) else cost[arm]}
        for i in range(40) for arm in ARMS
    ]


def _both(find=None, replace=None):
    return _family("find", **(find or {})) + _family("replace", **(replace or {}))


def test_the_result_carries_every_statistic_and_is_strict_json():
    result = t1.analyze(_both(find={"correct": {"E": 30, "GN+": 20, "GN": 10, "N": 2}, "cost": {"E": 1.5}}))
    assert json.loads(json.dumps(result, allow_nan=False)) == result
    assert result["contrast"] == {"primary": "E", "reference": "GN+"}
    assert result["method"] == {
        "instances_per_family": 40, "bootstrap_resamples": 2000, "sign_flips": 20000,
        "interval": 0.95, "alpha": 0.05, "seed": 20261111,
    }
    assert set(result["families"]) == {"find", "replace"}
    find = result["families"]["find"]
    assert set(find) == {
        "instances", "correct", "accuracy_difference_points", "p", "p_holm", "cost_ratio", "verdict",
    }
    assert find["instances"] == 40
    assert find["correct"] == {
        "E": {"count": 30, "percent": 75.0}, "GN+": {"count": 20, "percent": 50.0},
        "GN": {"count": 10, "percent": 25.0}, "N": {"count": 2, "percent": 5.0},
    }
    assert find["accuracy_difference_points"]["estimate"] == 25.0
    assert find["cost_ratio"] == {
        "estimate": 1.5, "low": 1.5, "high": 1.5, "priced_pairs": 40, "unpriced_instances": [],
    }


def test_the_difference_interval_matches_the_normal_approximation():
    """10 gains, 4 losses and 26 ties: mean 15 points, per-instance SD 0.573."""
    rows = _both(find={"correct": {"E": lambda i: i < 10 or i >= 14, "GN+": lambda i: i >= 10}})
    diff = t1.analyze(rows)["families"]["find"]["accuracy_difference_points"]
    values = [1] * 10 + [-1] * 4 + [0] * 26
    half = 196 * math.sqrt(sum((v - 0.15) ** 2 for v in values)) / 40
    assert diff["estimate"] == 15.0
    assert diff["low"] == pytest.approx(15 - half, abs=2.6)
    assert diff["high"] == pytest.approx(15 + half, abs=2.6)


def test_the_p_value_matches_the_exact_sign_test_and_holm_covers_both_families():
    """With only -1, 0 and 1 the sign-flip test is the exact two-sided binomial test."""
    rows = _both(
        find={"correct": {"E": lambda i: i < 10 or i >= 14, "GN+": lambda i: i >= 10}},
        replace={"correct": {"E": 40, "GN+": 34}},
    )
    families = t1.analyze(rows)["families"]
    find = 2 * sum(math.comb(14, k) for k in range(10, 15)) / 2 ** 14
    replace = 2 / 2 ** 6
    assert families["find"]["p"] == pytest.approx(find, abs=0.012)
    assert families["replace"]["p"] == pytest.approx(replace, abs=0.005)
    assert families["replace"]["p_holm"] == 2 * families["replace"]["p"]
    assert families["find"]["p_holm"] == families["find"]["p"]


def test_the_cost_ratio_divides_totals_and_resamples_the_pairs():
    rows = _both(find={"cost": {"E": lambda i: 1.0 + i, "GN+": lambda i: 2.0 * (1 + i)}})
    ratio = t1.analyze(rows)["families"]["find"]["cost_ratio"]
    assert (ratio["estimate"], ratio["low"], ratio["high"]) == pytest.approx((0.5, 0.5, 0.5))


def test_an_unknown_cost_drops_the_pair_from_the_ratio_and_keeps_its_answer():
    rows = _both(find={"correct": {"E": 40, "GN+": 20}, "cost": {
        "E": lambda i: None if i == 3 else 100.0 if i == 5 else 1.0,
        "GN+": lambda i: None if i == 5 else 2.0,
    }})
    find = t1.analyze(rows)["families"]["find"]
    assert find["cost_ratio"]["estimate"] == 0.5
    assert find["cost_ratio"]["priced_pairs"] == 38
    assert find["cost_ratio"]["unpriced_instances"] == ["find-03", "find-05"]
    assert find["correct"]["E"]["count"] == 40 and find["instances"] == 40


def test_an_unknown_cost_of_a_described_arm_changes_nothing():
    known = t1.analyze(_both())
    assert t1.analyze(_both(find={"cost": {"GN": None, "N": None}})) == known


def test_with_no_priced_pair_the_ratio_is_null_and_only_accuracy_can_decide():
    unpriced = {"cost": {"E": None}}
    result = t1.analyze(_both(find=unpriced, replace={"correct": {"E": 40, "GN+": 20}, **unpriced}))
    json.dumps(result, allow_nan=False)
    ratio = result["families"]["find"]["cost_ratio"]
    assert (ratio["estimate"], ratio["low"], ratio["high"], ratio["priced_pairs"]) == (None, None, None, 0)
    assert result["families"]["find"]["verdict"] == OPEN
    assert result["families"]["replace"]["verdict"] == BETTER


def test_row_order_and_extra_fields_do_not_change_the_result():
    rows = _both(find={"correct": {"E": 31, "GN+": 25}, "cost": {"E": lambda i: 1 + i % 7}})
    shuffled = [dict(row, turns=3, usd=9, note="x") for row in rows]
    random.Random(7).shuffle(shuffled)
    before = copy.deepcopy(shuffled)
    assert t1.analyze(shuffled) == t1.analyze(rows)
    assert shuffled == before


@pytest.mark.parametrize(("find", "expected"), [
    ({"correct": {"E": 40, "GN+": 25}}, BETTER),
    ({"cost": {"E": 0.5}}, BETTER),
    ({"correct": {"E": 25, "GN+": 40}}, FOLDER),
    ({"cost": {"E": 2.0}}, FOLDER),
    ({}, TIE),
    ({"cost": {"E": lambda i: 0.05 if i % 2 else 1.61}}, OPEN),
    ({"correct": {"E": 35, "GN+": 32}}, OPEN),
], ids=["accurate", "cheaper", "folder-accurate", "folder-cheaper", "tie", "wide-cost", "wide-accuracy"])
def test_the_data_reach_the_rules(find, expected):
    assert t1.analyze(_both(find=find))["families"]["find"]["verdict"] == expected


@pytest.mark.parametrize(("args", "expected"), [
    ((15.0, 1.0, 20.0, 0.049, 1.0, 0.9, 1.1), BETTER),
    ((14.9, 1.0, 20.0, 0.001, 1.0, 0.9, 1.1), OPEN),
    ((15.0, 1.0, 20.0, 0.05, 1.0, 0.9, 1.1), OPEN),
    ((0.0, -4.9, 20.0, 1.0, 0.80, 0.7, 0.949), BETTER),
    ((0.0, -5.0, 20.0, 1.0, 0.80, 0.7, 0.949), OPEN),
    ((0.0, -4.9, 20.0, 1.0, 0.80, 0.7, 0.95), OPEN),
    ((-15.0, -20.0, -1.0, 0.049, 1.0, 0.9, 1.1), FOLDER),
    ((-15.0, -20.0, -1.0, 0.05, 1.0, 0.9, 1.1), OPEN),
    ((0.0, -20.0, 4.9, 1.0, 1.25, 1.06, 1.4), FOLDER),
    ((0.0, -20.0, 5.0, 1.0, 1.25, 1.06, 1.4), OPEN),
    ((0.0, -20.0, 4.9, 1.0, 1.25, 1 / 0.95, 1.4), OPEN),
    ((0.0, -10.0, 10.0, 1.0, 1.0, 0.8, 1.25), TIE),
    ((0.0, -10.1, 10.0, 1.0, 1.0, 0.8, 1.25), OPEN),
    ((0.0, -10.0, 10.0, 1.0, 0.85, 0.79, 0.949), E_CHEAPER),
    ((0.0, -10.0, 10.0, 1.0, 0.85, 0.79, 0.95), OPEN),
    ((0.0, -10.0, 10.1, 1.0, 0.85, 0.79, 0.949), OPEN),
    ((0.0, -10.0, 10.0, 1.0, 1.2, 1.06, 1.26), FOLDER_CHEAPER),
    ((0.0, -10.0, 10.0, 1.0, 1.2, 1 / 0.95, 1.26), OPEN),
    ((0.0, -10.1, 10.0, 1.0, 1.2, 1.06, 1.26), OPEN),
])
def test_each_rule_holds_at_its_recorded_bound(args, expected):
    assert t1.verdict(*args) == expected


@pytest.mark.parametrize(("args", "expected"), [
    ((15.0, 1.0, 20.0, 0.01, 1.5, 1.4, 1.6), BETTER),
    ((0.0, -4.0, 4.0, 1.0, 0.8, 0.8, 0.9), BETTER),
    ((0.0, -4.0, 4.0, 1.0, 1.25, 1.1, 1.25), FOLDER),
    ((0.0, -4.0, 4.0, 1.0, 0.88, 0.82, 0.94), TIE),
    ((0.0, -4.0, 4.0, 1.0, 1.15, 1.06, 1.24), TIE),
], ids=["accuracy-over-cost", "rule-1-over-3", "rule-2-over-3", "rule-3-over-4",
        "rule-3-over-4-mirror"])
def test_the_first_rule_that_holds_decides(args, expected):
    assert t1.verdict(*args) == expected


def test_every_pair_of_verdicts_has_the_reading_written_for_it():
    verdicts = (BETTER, FOLDER, TIE, E_CHEAPER, FOLDER_CHEAPER, OPEN)
    folder_enough, worth = {FOLDER, TIE, FOLDER_CHEAPER}, {BETTER, E_CHEAPER}
    seen = {}
    for find, replace in itertools.product(verdicts, verdicts):
        expected = (
            "folder_as_well_or_better" if find in folder_enough and replace in folder_enough
            else "engmem_worth_its_cost" if find in worth and replace in worth
            else "engmem_value_is_replacement" if replace == BETTER
            else "no_generalisation"
        )
        result = t1.reading(find, replace)
        assert result["id"] == expected, (find, replace)
        seen[result["id"]] = result["text"]
    assert seen == {
        "folder_as_well_or_better":
            "a notes folder with a one-paragraph instruction does as well or better at this scale",
        "engmem_value_is_replacement": "engmem's value is keeping replaced decisions straight",
        "engmem_worth_its_cost": "engmem's writing is worth its cost",
        "no_generalisation": "say what was found in the README and do not generalise",
    }


def test_analyze_reads_find_and_replace_in_their_own_places():
    result = t1.analyze(_both(replace={"correct": {"E": 40, "GN+": 20}}))
    assert result["families"]["find"]["verdict"] == TIE
    assert result["reading"]["id"] == "engmem_value_is_replacement"


def _without_one(rows):
    rows.pop(5)


def _duplicate(rows):
    rows.append(dict(rows[5]))


def _duplicate_in_place_of_another(rows):
    rows[4] = dict(rows[0])


def _other_instance(rows):
    rows[0]["instance"] = "find-99"


def _short_block_count(rows):
    del rows[:4]


def _extra_block(rows):
    rows.extend(dict(row, instance="find-99") for row in rows[:4])


def _no_family(rows):
    del rows[:160]


def _set(key, value):
    def change(rows):
        rows[0][key] = value
    return change


def _drop(key):
    def change(rows):
        del rows[0][key]
    return change


@pytest.mark.parametrize(("change", "message"), [
    (_without_one, "find-01.*GN"), (_duplicate, "find-01.*duplicate"),
    (_duplicate_in_place_of_another, "duplicate"), (_other_instance, "find-00.*E"),
    (_short_block_count, "find.*39"), (_extra_block, "find.*41"), (_no_family, "find.*0"),
    (_set("arm", "G+"), "arm"), (_set("family", "stale"), "family"),
    (_set("instance", ""), "instance"), (_set("instance", 7), "instance"),
    (_set("correct", None), "correct"), (_set("correct", 1), "correct"),
    (_set("cost_usd", math.nan), "cost_usd"), (_set("cost_usd", math.inf), "cost_usd"),
    (_set("cost_usd", -1.0), "cost_usd"), (_set("cost_usd", 0.0), "cost_usd"),
    (_set("cost_usd", True), "cost_usd"), (_set("cost_usd", "1.0"), "cost_usd"),
    (_drop("cost_usd"), "cost_usd"), (_drop("correct"), "correct"), (_drop("arm"), "arm"),
])
def test_an_incomplete_or_malformed_run_is_refused(change, message):
    rows = _both()
    change(rows)
    with pytest.raises(ValueError, match=message):
        t1.analyze(rows)


def test_an_empty_run_is_refused():
    with pytest.raises(ValueError, match="find.*0"):
        t1.analyze([])


@pytest.mark.parametrize(("engmem", "folder", "expected"), [
    (0.8, 1.0, BETTER), (0.08, 0.1, BETTER), (0.56, 0.7, BETTER),
    (0.8000000000000002, 1.0, TIE), (0.8000001, 1.0, TIE),
    (1.25, 1.0, FOLDER), (0.125, 0.1, FOLDER), (0.7, 0.56, FOLDER),
    (1.2499999999999998, 1.0, TIE), (1.2499999, 1.0, TIE),
])
def test_equal_pairs_land_exactly_on_the_cost_thresholds(engmem, folder, expected):
    """Forty equal costs must not drift off 0.80 or 1.25 in the sum, nor may a cost just past the
    threshold be taken for it."""
    cost = {"E": engmem, "GN+": folder}
    result = t1.analyze(_both(find={"cost": cost}, replace={"cost": cost}))
    for family in result["families"].values():
        assert family["verdict"] == expected, family["cost_ratio"]
        ratio = family["cost_ratio"]
        assert ratio["low"] == ratio["estimate"] == ratio["high"]


def test_the_interval_bounds_are_exact_on_the_tie_edges():
    """A resample without the one dearer pair is forty equal pairs at 0.80."""
    ratio = t1.analyze(_both(find={"cost": {
        "E": lambda i: 0.8 if i < 39 else 1.25, "GN+": 1.0,
    }}))["families"]["find"]["cost_ratio"]
    assert ratio["low"] == 0.8


@pytest.mark.parametrize(("engmem", "folder"), [(0.95, 1.0), (1.0, 0.95)])
def test_a_bound_exactly_at_the_cheaper_limit_is_not_below_it(engmem, folder):
    assert t1.analyze(_both(find={"cost": {"E": engmem, "GN+": folder}}))["families"]["find"]["verdict"] == TIE


def test_ordinary_data_give_what_the_layer_2_analysis_gives():
    rows = _both(
        find={"correct": {"E": 31, "GN+": 25}, "cost": {"E": lambda i: 1 + i % 7, "GN+": lambda i: 1 + i % 5}},
        replace={"correct": {"E": 20, "GN+": 33}, "cost": {"E": lambda i: None if i % 9 == 0 else 2 + i % 3}},
    )
    expected = {f.family: f for f in decision.analyse([dict(r, usd=r["cost_usd"]) for r in rows], "E", "GN+")}
    for family, found in t1.analyze(rows)["families"].items():
        want = expected[family]
        assert found["accuracy_difference_points"] == {
            "estimate": want.diff, "low": want.diff_low, "high": want.diff_high}
        assert (found["p"], found["p_holm"]) == (want.p, want.p_holm)
        ratio = found["cost_ratio"]
        assert (ratio["estimate"], ratio["low"], ratio["high"]) == pytest.approx(
            (want.ratio, want.ratio_low, want.ratio_high))
