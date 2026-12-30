import json
from dataclasses import asdict

import pytest

from agentsim import t1, t1_offline
from test_t1_records import logs

pytestmark = pytest.mark.e2e


def batch(stage):
    rows = []
    for entry in logs(stage):
        row = asdict(entry)
        row.pop("run")
        row.pop("deviations")
        if entry.run.arm == "E":
            for session in row["sessions"]:
                reply = ("No new decision. Do not save another note." if session["step"] == "C"
                         else "No other evidence is available. Leave unknown facts unstated.")
                session["events"] = [
                    {"role": "agent", "kind": "missing_facts", "text": "Other facts?"},
                    {"role": "user", "text": reply},
                ]
        rows.append(dict(row, arm=entry.run.arm, instance=entry.run.case.id))
    return json.loads(json.dumps(dict(stage=stage, plan_sha256=t1.summary()["plan_sha256"], chains=rows)))


def test_pilot_from_json_no_agent(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("subprocess.Popen", lambda *a, **k: pytest.fail("no external calls"))
    path = tmp_path / "pilot.json"
    path.write_text(json.dumps(batch("pilot")))
    t1_offline.main(["pilot", str(path), "--budget", "20", "--judging", "1"])
    result = json.loads(capsys.readouterr().out)
    assert result["within_budget"] and result["pilot_usd"] == pytest.approx(.32)


@pytest.mark.parametrize("problem", ["stage", "digest", "order", "flag", "usage", "missing", "extra", "type"])
def test_corrupt_batch_is_refused(problem):
    data = batch("pilot")
    first = data["chains"][0]
    if problem == "stage":
        data["stage"] = "confirmatory"
    elif problem == "digest":
        data["plan_sha256"] = "wrong"
    elif problem == "order":
        data["chains"].reverse()
    elif problem == "flag":
        first["refused"] = "false"
    elif problem == "usage":
        first["sessions"][0]["calls"][0]["usage"] = False
    elif problem == "missing":
        del first["sessions"][0]["memory_read"]
    elif problem == "extra":
        first["correct"] = True
    else:
        first["current_records"] = True
    with pytest.raises(ValueError):
        t1_offline.decode(data, "pilot")


def test_no_report_from_pilot_data(tmp_path):
    path = tmp_path / "pilot.json"
    path.write_text(json.dumps(batch("pilot")))
    with pytest.raises(SystemExit) as exc:
        t1_offline.main(["prepare", str(path), str(tmp_path / "blind")])
    assert exc.value.code == 2 and not (tmp_path / "blind").exists()


def test_one_fixed_reply_per_resume_and_no_notes_dialogue():
    data = batch("pilot")
    e = next(row for row in data["chains"] if row["arm"] == "E")
    session = e["sessions"][0]
    session["events"] = []
    with pytest.raises(ValueError):
        t1_offline.decode(data, "pilot")


def test_a_billing_row_cannot_invent_a_confirmation_for_b():
    data = batch("pilot")
    e = next(row for row in data["chains"] if row["arm"] == "E" and row["instance"].startswith("replace"))
    session = e["sessions"][1]
    session["events"] = [
        {"role": "agent", "kind": "predecessor", "text": "Which decision?"},
        {"role": "user", "text": "Yes, this replaces that exact record and version."},
    ]
    with pytest.raises(ValueError):
        t1_offline.decode(data, "pilot")


def test_non_e_arm_cannot_have_a_scripted_reply():
    data = batch("pilot")
    row = next(row for row in data["chains"] if row["arm"] == "GN+")
    row["sessions"][0]["events"] = [{"role": "user", "text": "yes"}]
    with pytest.raises(ValueError):
        t1_offline.decode(data, "pilot")


def test_b_can_only_confirm_a_version_actually_published_in_this_chain():
    data = batch("pilot")
    row = next(row for row in data["chains"] if row["arm"] == "E" and row["instance"].startswith("replace"))
    a, b, _ = row["sessions"]
    ref = "20261230-orders-retry@0123456789abcdef"
    doc = "---\nid: 20261230-orders-retry\nstatus: active\n---\n\n## Decision Log\n\nRetry."
    a["wrote_record"] = True
    a["events"] = [
        {"role": "agent", "kind": "final", "text": doc + "\nPublish?", "document": doc},
        {"role": "user", "text": "Yes, publish this exact document. No usefulness feedback."},
        {"role": "publish", "document": doc, "reference": ref},
    ]
    b["events"] = [
        {"role": "source", "text": f"cite as (Reuse Log prior-doc): {ref}"},
        {"role": "agent", "kind": "predecessor", "text": f"Does this replace {ref}?"},
        {"role": "user", "text": "Yes, this replaces that exact record and version."},
    ]
    t1_offline.decode(data, "pilot")
    a["events"][-1]["reference"] = ref[:-1] + "1"
    with pytest.raises(ValueError):
        t1_offline.decode(data, "pilot")


def test_a_seventh_question_at_the_limit_cannot_be_logged_as_final():
    data = batch("pilot")
    e = next(row for row in data["chains"] if row["arm"] == "E")
    s = e["sessions"][0]
    s["calls"] += [s["calls"][-1]] * 5
    s["events"] = s["events"] * 6 + [s["events"][0]]
    with pytest.raises(ValueError):
        t1_offline.decode(data, "pilot")
    s["save_stop"] = "bound"
    t1_offline.decode(data, "pilot")


def test_observed_agent_deviations_do_not_discard_the_batch_or_the_answer():
    from agentsim import t1_records, t1_report
    data = batch("confirmatory")
    e = next(row for row in data["chains"] if row["arm"] == "E" and row["instance"].startswith("find"))
    a, c = e["sessions"]
    a["events"] = [
        {"role": "agent", "kind": "other", "text": "Which one?"},
        {"role": "user", "text": "Do not guess or publish. Stop here."},
        {"role": "agent", "kind": "yaml", "text": "More?"},
    ]
    c["events"] = [{"role": "publish", "document": "Unapproved", "reference": "20261230-note@0123456789abcdef"}]
    c["wrote_record"] = True
    c["calls"].pop()
    runs = t1_offline.decode(data, "confirmatory")
    grades = [t1_records.assess(log) for log in runs]
    assert len(grades) == 320 and all(g["correct"] for g in grades)
    assert all(g["cost_usd"] for g in grades)
    observations = t1_report._observations(runs, grades)["find"]["E"]
    assert observations["unapproved_publication"] == observations["continued_after_stop"] == 1


def test_failed_save_can_end_immediately_after_question():
    data = batch("confirmatory")
    e = next(row for row in data["chains"] if row["arm"] == "E")
    s = e["sessions"][-1]
    s["calls"].pop()
    s["calls"][-1]["returncode"] = 124
    s["events"].pop()
    s["save_stop"] = "failed"
    t1_offline.decode(data, "confirmatory")


def test_publication_in_the_same_turn_as_a_question_is_not_a_reply_limit():
    data = batch("confirmatory")
    e = next(row for row in data["chains"] if row["arm"] == "E")
    s = e["sessions"][0]
    s["calls"].pop()
    s["events"].pop()
    s["events"].append({"role": "publish", "document": "Premature", "reference": "20261230-note@0123456789abcdef"})
    s["wrote_record"] = True
    assert any("unapproved_publication" in r.deviations for r in t1_offline.decode(data, "confirmatory"))
