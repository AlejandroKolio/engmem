import json

import pytest

from agentsim.t1_evidence import validate_report

pytestmark = pytest.mark.e2e

REVISION = "ab" * 20
CONTROLLER = ["controller", "editable", "generator"]
OUTSIDE = [*CONTROLLER, "package", "store"]


def row(passed, denied_exec, policy):
    product = "engmem" in passed
    return dict(passed=passed, denied_exec=denied_exec, denied_reads=CONTROLLER if product else OUTSIDE,
                product_write_denied=True if product else None, policy_sha256=policy * 64)


def valid():
    engmem = row(["date", "engmem", "git"], ["rg"], "a")
    writer = row(["date", "git", "rg"], ["engmem"], "b")
    reader = row(["git", "rg"], ["date", "engmem"], "c")
    rows = {"E/A": engmem, "E/B": engmem, "E/C": engmem, "GN+/A": writer, "GN+/B": writer, "GN+/C": reader,
            "GN/A": writer, "GN/B": writer, "GN/C": reader, "N/C": row(["git"], ["date", "engmem", "rg"], "d")}
    return json.loads(json.dumps(dict(
        mode="offline", provider_calls=0, macos="27.0", rows=rows, revision=REVISION,
        executable_sha256={name: digit * 64 for name, digit in zip(("git", "rg", "date", "engmem"), "1234")},
        runtime={"product": "611b94195582b60ed2f105bdc083dd2adab6c601",
                 "wheel_sha256": "31509b14d4bdab53eb58efecca9c16ea30503554fca16d0b5f513aa5173c656b"},
    )))


def test_a_complete_report_is_accepted_and_left_unchanged():
    report = valid()
    assert len(report["rows"]) == 10
    before = json.dumps(report)
    assert validate_report(report, REVISION) is None
    assert json.dumps(report) == before
    validate_report(json.loads(before), REVISION)


def test_fields_the_caller_checks_itself_are_left_to_it():
    report = valid()
    report["paths"] = {"wheel": "/w", "engmem": None}
    report["runtime"].update(files_sha256="unchecked", interpreter=None)
    validate_report(report, REVISION)


MISSING = object()


@pytest.mark.parametrize("path,value", [
    ("mode", "live"), ("mode", MISSING),
    ("provider_calls", 1), ("provider_calls", False), ("provider_calls", 0.0), ("provider_calls", "0"),
    ("provider_calls", None), ("provider_calls", MISSING),
    ("macos", ""), ("macos", " "), ("macos", None), ("macos", 27), ("macos", MISSING),
    ("revision", "ab" * 19 + "ac"), ("revision", REVISION[:12]), ("revision", MISSING),
    ("runtime", None), ("runtime", MISSING), ("runtime product", "0" * 40), ("runtime product", MISSING),
    ("runtime wheel_sha256", "0" * 64), ("runtime wheel_sha256", MISSING),
    ("executable_sha256", None), ("executable_sha256", []), ("executable_sha256 rg", MISSING),
    ("executable_sha256 python", "5" * 64), ("executable_sha256 git", "1" * 63),
    ("executable_sha256 git", "A" * 64), ("executable_sha256 git", "1" * 64 + "\n"), ("executable_sha256 git", None),
    ("unknown", 1),
    ("rows", None), ("rows", []), ("rows", {}), ("rows N/C", MISSING), ("rows N/C", None), ("rows N/A", {}),
    ("rows N/C passed", []), ("rows N/C passed", ["git", "rg"]), ("rows N/C passed", "git"),
    ("rows E/A passed", ["date", "git"]), ("rows GN/C passed", ["date", "git", "rg"]),
    ("rows GN/A passed", ["date", "git", "git", "rg"]), ("rows GN/A passed", MISSING),
    ("rows N/C denied_exec", ["date", "engmem"]), ("rows E/B denied_exec", []), ("rows E/B denied_exec", MISSING),
    ("rows N/C denied_reads", CONTROLLER), ("rows E/C denied_reads", CONTROLLER[:2]),
    ("rows E/C denied_reads", OUTSIDE), ("rows GN/B denied_reads", MISSING),
    ("rows E/A product_write_denied", None), ("rows E/A product_write_denied", False),
    ("rows E/A product_write_denied", 1), ("rows E/A product_write_denied", MISSING),
    ("rows GN/A product_write_denied", True), ("rows GN/A product_write_denied", False),
    ("rows GN/A product_write_denied", MISSING),
    ("rows N/C policy_sha256", ""), ("rows N/C policy_sha256", "D" * 64), ("rows N/C policy_sha256", None),
    ("rows N/C policy_sha256", ["d" * 64]), ("rows N/C policy_sha256", MISSING),
    ("rows N/C policy_sha256", "a" * 64), ("rows E/B policy_sha256", "e" * 64),
    ("rows N/C skipped", True),
])
def test_one_wrong_missing_or_extra_value_is_refused(path, value):
    report = valid()
    *parents, last = path.split(" ")
    place = report
    for name in parents:
        place = place[name]
    if value is MISSING:
        del place[last]
    else:
        place[last] = value
    with pytest.raises(ValueError):
        validate_report(report, REVISION)


def test_two_policy_errors_cannot_cancel_out():
    report = valid()
    report["rows"]["N/C"]["policy_sha256"] = report["rows"]["E/A"]["policy_sha256"]
    report["rows"]["E/B"]["policy_sha256"] = "e" * 64
    with pytest.raises(ValueError, match="policy"):
        validate_report(report, REVISION)


@pytest.mark.parametrize("report", [None, [], "offline", 0])
def test_something_other_than_an_object_is_refused(report):
    with pytest.raises(ValueError):
        validate_report(report, REVISION)


@pytest.mark.parametrize("revision", ["", None, "ab" * 6, "AB" * 20, "ab" * 20 + "\n", "HEAD"])
def test_only_a_full_commit_id_can_be_matched(revision):
    report = valid()
    report["revision"] = revision
    with pytest.raises(ValueError, match="revision"):
        validate_report(report, revision)
