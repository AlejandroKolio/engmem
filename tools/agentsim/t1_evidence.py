"""Checks a saved report of the T1 tool probe (`t1_bundle`) against the plan and the pinned product.
It reads only the report: whether the files it names still match is the caller's to check."""

import re

from agentsim import t1, t1_parity, t1_wheel

PROGRAMS = {"git", "rg", "date", "engmem"}
FIELDS = {"mode", "provider_calls", "macos", "rows", "executable_sha256", "runtime", "revision"}


def _require(condition, message):
    if not condition:
        raise ValueError(f"T1 tool report: {message}")


def _hex(value, length):
    return isinstance(value, str) and re.fullmatch(rf"[0-9a-f]{{{length}}}", value) is not None


def _keys(value, expected, name):
    _require(isinstance(value, dict) and value.keys() == expected, f"{name} must hold exactly {sorted(expected)}")


def _expected_row(arm, step):
    tools = t1_parity.required_tools(arm, step)
    product = "engmem" in tools
    outside = [] if product else ["package", "store"]
    return dict(passed=sorted(tools), denied_exec=sorted(PROGRAMS - {*tools}),
                denied_reads=["controller", "editable", "generator", *outside],
                product_write_denied=True if product else None)


def validate_report(report: dict, revision: str) -> None:
    """Raises `ValueError` unless every arm and step passed offline at `revision`, a full commit id.
    `paths` is allowed and, like the rest of `runtime`, left to the caller."""
    _require(isinstance(report, dict), "not an object")
    _keys({name: None for name in report if name != "paths"}, FIELDS, "the report")
    _require(_hex(revision, 40) and report["revision"] == revision, "another or incomplete revision")
    _require(report["mode"] == "offline", "not an offline run")
    _require(type(report["provider_calls"]) is int and report["provider_calls"] == 0, "provider calls were made")
    _require(isinstance(report["macos"], str) and report["macos"].strip(), "no macOS version")
    runtime = report["runtime"]
    _require(isinstance(runtime, dict) and runtime.get("product") == t1.PRODUCT_REVISION
             and runtime.get("wheel_sha256") == t1_wheel.WHEEL_SHA256, "another product or wheel")
    digests = report["executable_sha256"]
    _keys(digests, PROGRAMS, "executable_sha256")
    _require(all(_hex(digest, 64) for digest in digests.values()), "malformed executable digest")

    plan = {f"{run.arm}/{step}": (run.arm, step) for run in t1.plan("pilot") if run.case.family == "replace"
            for step in run.steps}
    _keys(report["rows"], plan.keys(), "rows")
    policies = {}
    for name, place in plan.items():
        expected, row = _expected_row(*place), report["rows"][name]
        _keys(row, {*expected, "policy_sha256"}, name)
        for key, value in expected.items():
            _require(type(row[key]) is type(value) and row[key] == value, f"{name}: unexpected {key}")
        _require(_hex(row["policy_sha256"], 64), f"{name}: malformed policy digest")
        policies.setdefault(tuple(expected["passed"]), set()).add(row["policy_sha256"])
    distinct = len(set.union(*policies.values()))
    _require(all(len(found) == 1 for found in policies.values()) and distinct == len(policies),
             "rows with the same tools must share one policy and others must not")
