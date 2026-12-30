import hashlib
import json
from dataclasses import replace

import pytest

from agentsim import live, t1, t1_report
from test_t1_records import logs

pytestmark = pytest.mark.e2e


@pytest.fixture(autouse=True)
def committed_instructions(monkeypatch):
    data = (live.REPO_ROOT / live.INSTRUCTIONS_PATH).read_bytes()
    monkeypatch.setattr(live, "committed_instructions", lambda sha: data if sha == t1.PRODUCT_REVISION else None)


def dataset():
    data = logs("confirmatory")
    idx = next(i for i, log in enumerate(data) if log.run.case.family == "replace" and log.run.arm == "E")
    entry = data[idx]
    a, b, c = entry.sessions
    mixed = replace(c, answer=c.answer + f" or {entry.run.case.initial.minutes} minutes")
    data[idx] = replace(entry, sessions=(replace(a, wrote_record=True),
                                         replace(b, wrote_record=True, mentioned_change=True), mixed),
                        current_records=2)
    return data


def submit(directory, *, model="claude-sonnet-5-5", alter=False):
    audit = directory / live.AUDIT_FILE
    original = audit.read_bytes()
    answers = [dict(json.loads(row), human_verdict=True) for row in original.splitlines()]
    if alter:
        answers[0]["answer"] = "rewritten"
    audit.write_text("".join(json.dumps(row) + "\n" for row in answers))
    record = dict(model=model, instructions_commit=t1.PRODUCT_REVISION, rows=len(answers),
                  instructions_sha256=hashlib.sha256((live.REPO_ROOT / live.INSTRUCTIONS_PATH).read_bytes()).hexdigest(),
                  input_sha256=hashlib.sha256(original).hexdigest(),
                  output_sha256=hashlib.sha256(audit.read_bytes()).hexdigest())
    (directory / live.ADJUDICATION_FILE).write_text(json.dumps(record))


def test_blinded_split_refuses_early_metrics_and_overwrite(tmp_path):
    data = dataset()
    folder = tmp_path / "blind"
    t1_report.prepare(data, folder)
    rows = [json.loads(row) for row in (folder / live.AUDIT_FILE).read_text().splitlines()]
    assert len(rows) == 33
    assert len({r["id"] for r in rows}) == len(rows)
    assert all(set(r) == {"id", "task", "question", "required", "stale", "answer", "human_verdict"} for r in rows)
    assert sum(" or " in r["answer"] for r in rows) == 1
    with pytest.raises(FileExistsError):
        t1_report.prepare(data, folder)
    with pytest.raises(ValueError):
        t1_report.report(data, folder)
    submit(folder)
    report = t1_report.report(data, folder)
    assert report["families"]["replace"]["correct"]["E"]["count"] == 40
    assert report["observations"]["replace"]["E"]["multiple_current"] == 1
    assert report["observations"]["replace"]["E"]["marked_previous"] == 0
    assert report["audit"]["flagged"] == 1 and report["audit"]["sampled"] == 32
    json.dumps(report, allow_nan=False)


@pytest.mark.parametrize("error", ["wrong_model", "edited", "swapped_key", "different_batch"])
def test_error_prevents_unblinding(error, tmp_path):
    data = dataset()
    folder = tmp_path / "blind"
    t1_report.prepare(data, folder)
    submit(folder, model="other" if error == "wrong_model" else "claude-sonnet-5-5", alter=error == "edited")
    if error == "swapped_key":
        key = folder / live.AUDIT_KEY_FILE
        rows = [json.loads(line) for line in key.read_text().splitlines()]
        rows[0]["run_id"], rows[1]["run_id"] = rows[1]["run_id"], rows[0]["run_id"]
        key.write_text("".join(json.dumps(row) + "\n" for row in rows))
    if error == "different_batch":
        data[4] = replace(data[4], current_records=10)
    with pytest.raises(ValueError):
        t1_report.report(data, folder)


def test_audit_controls_compare_regex_not_forced_failures_and_only_return_public_files(tmp_path):
    data = [replace(log, violations=("write",)) if log.run.arm == "N" else log for log in dataset()]
    directory = tmp_path / "audit"
    t1_report.prepare(data, directory)
    public = directory / "judge"
    assert sorted(p.name for p in public.iterdir()) == ["adjudicator.md", live.AUDIT_FILE]
    assert (public / live.AUDIT_FILE).read_bytes() == (directory / live.AUDIT_FILE).read_bytes()
    submit(directory)
    result = t1_report.report(data, directory)
    assert result["audit"]["disagreements"] == 0
    assert result["families"]["find"]["correct"]["N"]["count"] == 0


def test_wrong_or_missing_judge_instructions_stop_before_export(monkeypatch, tmp_path):
    monkeypatch.setattr(live, "committed_instructions", lambda sha: None)
    with pytest.raises(ValueError):
        t1_report.prepare(dataset(), tmp_path / "blind")
    assert not (tmp_path / "blind").exists()


def test_one_priced_pair_is_visible_beside_the_fixed_reading(tmp_path):
    data = dataset()
    changed = 0
    for i, log in enumerate(data):
        if log.run.case.family == "find" and log.run.arm == "GN+" and changed < 39:
            session = log.sessions[0]
            unpriced = replace(session, calls=(replace(session.calls[0], usage={}),))
            data[i] = replace(log, sessions=(unpriced, *log.sessions[1:]))
            changed += 1
    folder = tmp_path / "blind"
    t1_report.prepare(data, folder)
    submit(folder)
    result = t1_report.report(data, folder)
    assert result["incomplete_cost_coverage"] == {"find": {"priced_pairs": 1, "instances": 40}}
    assert result["families"]["find"]["instances"] == 40
