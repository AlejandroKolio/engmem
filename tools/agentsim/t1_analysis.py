"""The writing protocol's statistics and decision rules (contracts/e2e.md, "Pre-registered protocol:
writing, engmem against a notes folder"), applied to graded chains."""

from __future__ import annotations

import math
import random
from collections import Counter
from fractions import Fraction

from agentsim import decision

PRIMARY, REFERENCE = "E", "GN+"
ARMS = (PRIMARY, REFERENCE, "GN", "N")
FAMILIES = ("find", "replace")
INSTANCES = 40
FIELDS = ("family", "instance", "arm", "correct", "cost_usd")

ENGMEM_BETTER = decision.ENGMEM_BETTER
FOLDER_BETTER = "notes folder better"
TIE = decision.TIE
ENGMEM_CHEAPER = "same accuracy, engmem cheaper"
FOLDER_CHEAPER = "same accuracy, notes folder cheaper"
INCONCLUSIVE = decision.INCONCLUSIVE

READINGS = {
    "folder_as_well_or_better":
        "a notes folder with a one-paragraph instruction does as well or better at this scale",
    "engmem_value_is_replacement": "engmem's value is keeping replaced decisions straight",
    "engmem_worth_its_cost": "engmem's writing is worth its cost",
    "no_generalisation": "say what was found in the README and do not generalise",
}


def verdict(diff: float, diff_low: float, diff_high: float, p_holm: float,
            ratio: float, ratio_low: float, ratio_high: float) -> str:
    """Rules 1 to 5 in the recorded order; `decision.verdict` holds the first three."""
    first = decision.verdict(diff, diff_low, diff_high, p_holm, ratio, ratio_low, ratio_high)
    if first == decision.GREP_BETTER:
        return FOLDER_BETTER
    if first != INCONCLUSIVE:
        return first
    if diff_low < -decision.TIE_POINTS or diff_high > decision.TIE_POINTS:
        return INCONCLUSIVE
    if ratio_high < decision.CHEAPER_UPPER:
        return ENGMEM_CHEAPER
    if ratio_low > 1 / decision.CHEAPER_UPPER:
        return FOLDER_CHEAPER
    return INCONCLUSIVE


def reading(find: str, replace: str) -> dict:
    """The fixed reading of the two families' verdicts."""
    both = {find, replace}
    if both <= {FOLDER_BETTER, TIE, FOLDER_CHEAPER}:
        key = "folder_as_well_or_better"
    elif both <= {ENGMEM_BETTER, ENGMEM_CHEAPER}:
        key = "engmem_worth_its_cost"
    elif replace == ENGMEM_BETTER:
        key = "engmem_value_is_replacement"
    else:
        key = "no_generalisation"
    return {"id": key, "text": READINGS[key]}


def _row_problem(row: dict) -> str | None:
    if missing := [name for name in FIELDS if name not in row]:
        return f"no {', '.join(missing)}"
    if row["family"] not in FAMILIES:
        return f"family {row['family']!r} is not one of {', '.join(FAMILIES)}"
    if row["arm"] not in ARMS:
        return f"arm {row['arm']!r} is not one of {', '.join(ARMS)}"
    if not isinstance(row["instance"], str) or not row["instance"].strip():
        return "instance is not a name"
    if not isinstance(row["correct"], bool):
        return "correct is not true or false"
    cost = row["cost_usd"]
    if cost is None:
        return None
    if isinstance(cost, bool) or not isinstance(cost, (int, float)) or not math.isfinite(cost) or cost <= 0:
        return "cost_usd is neither null nor a positive finite number"
    return None


def _check(rows: list[dict]) -> None:
    """Refuses anything but one row per arm for 40 instances of each family."""
    for number, row in enumerate(rows):
        if problem := _row_problem(row):
            raise ValueError(f"row {number}: {problem}")
    counts = Counter((row["family"], row["instance"], row["arm"]) for row in rows)
    problems = [
        f"{family} {instance} {arm}: duplicate, {n} rows"
        for (family, instance, arm), n in sorted(counts.items()) if n > 1
    ]
    for family in FAMILIES:
        instances = sorted({instance for f, instance, _ in counts if f == family})
        if len(instances) != INSTANCES:
            problems.append(f"{family}: {INSTANCES} instances expected, found {len(instances)}")
        problems += [
            f"{family} {instance}: no row for {arm}"
            for instance in instances for arm in ARMS if not counts[family, instance, arm]
        ]
    if problems:
        raise ValueError("incomplete run: " + "; ".join(problems))


def _number(value: float) -> float | None:
    return value if math.isfinite(value) else None


def _correct(rows: list[dict]) -> dict:
    count = sum(row["correct"] for row in rows)
    return {"count": count, "percent": 100 * count / len(rows)}


def _pairs(rows: list[dict]) -> list[decision._Pair]:
    """E against GN+ by instance. Costs become whole multiples of one unit, taken from the decimal
    each was written as: binary fractions add up to 0.8000000000000004 where the ratio is 0.80, and
    the rules compare with that threshold exactly."""
    arms = {(row["instance"], row["arm"]): row for row in rows}
    costs = {
        key: None if row["cost_usd"] is None else Fraction(str(row["cost_usd"]))
        for key, row in arms.items()
    }
    unit = math.lcm(*(cost.denominator for cost in costs.values() if cost is not None))
    whole = {key: None if cost is None else int(cost * unit) for key, cost in costs.items()}
    return [
        decision._Pair(
            float(arms[instance, PRIMARY]["correct"] - arms[instance, REFERENCE]["correct"]),
            whole[instance, PRIMARY], whole[instance, REFERENCE],
        )
        for instance in sorted({instance for instance, _ in arms})
    ]


def _statistics(rows: list[dict]) -> dict[str, dict]:
    """`decision.analyse`'s steps and random draws in its order, over exact costs."""
    rng = random.Random(decision.SEED)
    found = {}
    for family in FAMILIES:
        pairs = _pairs([row for row in rows if row["family"] == family])
        diffs, ratios = decision._bootstrap(pairs, rng)
        found[family] = {
            "diff": 100 * sum(pair.diff for pair in pairs) / len(pairs),
            "diff_low": decision._percentile(diffs, 0.025),
            "diff_high": decision._percentile(diffs, 0.975),
            "p": decision.sign_flip_p([pair.diff for pair in pairs], rng),
            "ratio": decision._ratio(pairs),
            "ratio_low": decision._percentile(ratios, 0.025),
            "ratio_high": decision._percentile(ratios, 0.975),
        }
    for stats, adjusted in zip(found.values(), decision.holm([s["p"] for s in found.values()])):
        stats["p_holm"] = adjusted
    return found


def _family_result(rows: list[dict], stats: dict) -> dict:
    unpriced = sorted({
        row["instance"] for row in rows
        if row["arm"] in (PRIMARY, REFERENCE) and row["cost_usd"] is None
    })
    return {
        "instances": INSTANCES,
        "correct": {arm: _correct([row for row in rows if row["arm"] == arm]) for arm in ARMS},
        "accuracy_difference_points": {
            "estimate": stats["diff"], "low": stats["diff_low"], "high": stats["diff_high"],
        },
        "p": stats["p"],
        "p_holm": stats["p_holm"],
        "cost_ratio": {
            "estimate": _number(stats["ratio"]), "low": _number(stats["ratio_low"]),
            "high": _number(stats["ratio_high"]),
            "priced_pairs": INSTANCES - len(unpriced), "unpriced_instances": unpriced,
        },
        "verdict": verdict(**{name: value for name, value in stats.items() if name != "p"}),
    }


def analyze(rows: list[dict]) -> dict:
    """Per family, E against GN+ over the 40 instances, the verdict and the fixed reading, as plain
    JSON values. GN and N are described by their correct rates only. An unknown cost removes that
    instance from the cost ratio and nothing else. Raises ValueError on an incomplete run."""
    _check(rows)
    families = {
        family: _family_result([row for row in rows if row["family"] == family], stats)
        for family, stats in _statistics(rows).items()
    }
    return {
        "contrast": {"primary": PRIMARY, "reference": REFERENCE},
        "method": {
            "instances_per_family": INSTANCES, "bootstrap_resamples": decision.RESAMPLES,
            "sign_flips": decision.FLIPS, "interval": 0.95, "alpha": decision.ALPHA,
            "seed": decision.SEED,
        },
        "families": families,
        "reading": reading(*(families[family]["verdict"] for family in FAMILIES)),
    }
