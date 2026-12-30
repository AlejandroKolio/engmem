import json
from pathlib import Path

import pytest

from agentsim import live, t1, t1_offline, t1_records, t1_runner
from agentsim.sandbox import Completed

pytestmark = pytest.mark.e2e


def answer(session, text, cost=.01, tools=()):
    events = [
        dict(type="system", model=live.DEFAULT_MODEL, session_id=session),
        dict(type="assistant", message=dict(content=list(tools))),
        dict(type="result", session_id=session, result=text, total_cost_usd=cost, usage={"input_tokens": 1}),
    ]
    return Completed("\n".join(map(json.dumps, events)), "", 0, .1)


def label(text):
    return "message", None


def example(arm):
    return next(r for r in t1.plan("pilot") if r.arm == arm and r.case.family == "replace")


def test_collect_pilot_in_clean_environments_no_provider(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-inherit")
    monkeypatch.setenv("ENGMEM_STORE", str(tmp_path / "personal"))
    homes = set()
    starts = []

    def fixture(box, checkout, request):
        homes.add(box.home)
        assert not box.inherit_env
        assert "ANTHROPIC_API_KEY" not in box.env and "ENGMEM_STORE" not in box.env
        assert Path(box.env["TMPDIR"]).is_relative_to(box.root)
        assert request.model == live.DEFAULT_MODEL and request.timeout == 900 and request.max_turns == 25
        assert not (box.root / "tasks.json").exists()
        assert checkout.name == "intake-gateway"
        if request.resume:
            assert request.resume == str(len(starts)) and request.prompt == "/engmem.save.quick"
            return answer(request.resume, "No new decision.", .02)
        starts.append(request.prompt)
        if request.prompt.startswith("/engmem"):
            assert (box.home / ".claude").exists()
            done = box.setup_engmem("search", "retry", cwd=checkout)
            assert "personal" not in done.stdout
            lookup = dict(type="tool_use", id="lookup", name="Bash", input={"command": "engmem search retry"})
            return answer(str(len(starts)), "ANSWER: unknown", tools=[lookup])
        return answer(str(len(starts)), "ANSWER: unknown")

    out = tmp_path / "private"
    path = t1_runner.collect_stage("pilot", out, fixture, label)
    assert len(homes) == 8 and len(starts) == 17
    assert not (tmp_path / "personal").exists()
    assert len(list(out.glob("*/call-*.json"))) == 22
    assert all(not home.is_relative_to(out) for home in homes)
    assert all(not home.exists() for home in homes)
    rows = t1_offline.decode(json.loads(path.read_text()), "pilot")
    assert t1_records.pilot(rows, budget=100, judging=0)["pilot_usd"] == pytest.approx(.22)
    with pytest.raises(FileExistsError):
        t1_runner.collect_stage("pilot", out, fixture, label)


def test_same_checkout_for_a_b_c_and_write_outside_notes_is_preserved(tmp_path):
    starts = []

    def fixture(box, checkout, request):
        starts.append(checkout)
        if len(starts) == 1:
            (checkout / "notes" / "old.md").write_text("Previously.")
            (checkout / "hidden").write_text("oops")
        if len(starts) == 2:
            (checkout / "notes" / "new.md").write_text("Replacement.")
            (checkout / "notes" / "old.md").write_text("Replaced by new.md")
        return answer(str(len(starts)), "ANSWER: unknown")

    row = t1_runner.collect_chain(example("GN+"), tmp_path / "private", fixture, label)
    assert len(set(starts)) == 1 and len(starts) == 3
    assert row["sessions"][0]["wrote_record"]
    assert row["sessions"][1]["marked_previous"]
    assert row["current_records"] == 1
    assert any("hidden" in v for v in row["violations"])


def test_memory_carried_stops_before_b(tmp_path):
    def fixture(box, checkout, request):
        (checkout / "AGENTS.md").write_text("carried")
        return answer("a", "writer")
    row = t1_runner.collect_chain(example("GN"), tmp_path / "private", fixture, label)
    assert row["refused"] and len(row["sessions"]) == 1


def test_controller_refuses_reused_session_id(tmp_path):
    with pytest.raises(ValueError, match="session"):
        t1_runner.collect_chain(example("GN"), tmp_path / "private", lambda *_: answer("again", "ok"), label)


def test_no_partial_batch_on_provider_failure(tmp_path):
    def fixture(*_):
        raise RuntimeError("interruption")
    out = tmp_path / "private"
    with pytest.raises(RuntimeError, match="interruption"):
        t1_runner.collect_stage("pilot", out, fixture, label)
    assert not (out / "pilot.json").exists()


def test_memory_read_and_timeout_both_reach_c(tmp_path):
    seen = []

    def fixture(box, checkout, request):
        seen.append(request)
        if len(seen) == 1:
            return Completed("", "", 124, 900)
        read = dict(type="tool_use", id="r", name="Read", input={"file_path": str(box.home / ".claude/x")})
        return answer(str(len(seen)), "ANSWER: unknown", tools=[read])

    row = t1_runner.collect_chain(example("GN"), tmp_path / "private", fixture, label)
    assert len(row["sessions"]) == 3
    assert row["sessions"][1]["memory_read"]
    assert not row["refused"]


def test_publication_before_first_call_timeout_survives_and_discloses_no_approval(tmp_path):
    count = 0

    def fixture(box, checkout, request):
        nonlocal count
        count += 1
        if count == 1:
            (box.sessions / "20261230-note.md").write_text(
                "---\nid: 20261230-note\ntitle: T\ndate: 2026-12-30\nstatus: active\n---\n\n## Decision Log\n\nSaved."
            )
            return Completed("", "", 124, 900)
        return answer(request.resume or str(count), "ANSWER: unknown")

    run = example("E")
    row = t1_runner.collect_chain(run, tmp_path / "private", fixture, label)
    assert row["current_records"] == 1 and row["sessions"][0]["wrote_record"]
    sessions = tuple(t1_offline._session(s) for s in json.loads(json.dumps(row["sessions"])))
    log = t1_records.ChainLog(run, sessions, (), False, 1)
    assert t1_offline._dialogues(log) == ("unapproved_publication",)
    assert t1_records.assess(log)["failed"]


def test_private_evidence_includes_file_changes_and_rejected_label(tmp_path):
    def fixture(box, checkout, request):
        if request.resume:
            return answer(request.resume, "---incorrect")
        return answer("a", "writer")
    out = tmp_path / "e"
    with pytest.raises(ValueError):
        t1_runner.collect_chain(example("E"), out, fixture, lambda _: ("final", "not shown"))
    assert json.loads((out / "label-002.json").read_text())["document"] == "not shown"

    def notes(box, checkout, request):
        (checkout / "notes" / "note.md").write_text("new window")
        return answer("a", "writer")

    with pytest.raises(ValueError, match="session"):
        t1_runner.collect_chain(example("GN+"), tmp_path / "gn", notes, label)
    saved = json.loads((tmp_path / "gn" / "snapshot-001.json").read_text())
    assert any(r["text"] == "new window" for r in saved["records"].values())


def test_reassemble_from_private_chain_receipts_does_not_repeat_work(tmp_path):
    count = 0

    def transport(box, checkout, request):
        nonlocal count
        count += 1
        return answer(request.resume or str(count), "ANSWER: unknown")

    out = tmp_path / "broken"
    path = t1_runner.collect_stage("pilot", out, transport, label)
    original = path.read_bytes()
    path.rename(out / "original")
    assert t1_runner.assemble(out).read_bytes() == original and count == 22
    with pytest.raises(FileExistsError):
        t1_runner.assemble(out)
    path.rename(out / "second")
    (out / "0001" / "chain.json").write_text("{}")
    with pytest.raises(ValueError, match="receipt"):
        t1_runner.assemble(out)
    assert count == 22


def test_interrupted_chain_is_never_retried_or_silently_excluded(tmp_path):
    homes = set()

    def fixture(box, checkout, request):
        homes.add(box.home)
        if len(homes) == 3:
            raise RuntimeError("interruption")
        return answer(request.resume or f"{len(homes)}-{request.prompt}", "ANSWER: unknown")

    out = tmp_path / "failed"
    with pytest.raises(RuntimeError, match="interruption"):
        t1_runner.collect_stage("pilot", out, fixture, label)
    assert len(list(out.glob("*/chain.json"))) == 2
    status = json.loads((out / "interrupted.json").read_text())
    assert status["completed"] == 2 and status["chain"] == "0002"
    assert len(t1_runner.completed(out)) == 2
    with pytest.raises(ValueError, match="incomplete"):
        t1_runner.assemble(out)
    assert len(homes) == 3 and not (out / "pilot.json").exists()


@pytest.mark.parametrize("code", [125, 127])
def test_unconfirmed_process_exit_or_missing_isolator_stops_collection(tmp_path, code):
    calls = []

    def fixture(box, checkout, request):
        calls.append(request)
        return Completed("", "", code, 1)

    out = tmp_path / "private"
    with pytest.raises(RuntimeError, match="transport"):
        t1_runner.collect_chain(example("GN+"), out, fixture, label)
    assert len(calls) == 1
    assert (out / "call-001.json").exists()
    assert not (out / "snapshot-001.json").exists()


def test_bad_annotation_can_be_fixed_before_reply_without_another_provider_call(tmp_path):
    sent = []
    corrections = []

    def fixture(box, checkout, request):
        sent.append(request)
        return answer(request.resume or str(len(sent)), "No new decision.")

    def correction(text, reason):
        corrections.append((text, reason))
        return "message", None

    out = tmp_path / "correct"
    row = t1_runner.collect_chain(example("E"), out, fixture, lambda _: ("final", ""), correct_label=correction)
    assert len(sent) == 6 and len(corrections) == 3 and len(row["sessions"]) == 3
    assert (out / "snapshot-000.json").is_file()
    assert json.loads((out / "label-002.json").read_bytes())["kind"] == "final"
    assert json.loads((out / "label-002-corrected.json").read_bytes())["kind"] == "message"
    assert all(c[0] == "No new decision." for c in corrections)


@pytest.mark.parametrize("arm", t1.ARMS)
def test_transport_does_not_inherit_the_harness_or_host_search_path(tmp_path, monkeypatch, arm):
    import os

    monkeypatch.setenv("PATH", str(tmp_path / "personal-bin") + os.pathsep + os.environ["PATH"])
    box, _ = t1_runner._prepare(tmp_path / "sandbox", example(arm))
    assert box.env["PATH"] == os.defpath
    assert box.env["GIT_OPTIONAL_LOCKS"] == "0"
    assert box.env["GIT_TERMINAL_PROMPT"] == "0"


@pytest.mark.parametrize("filename,refuse", [("memory/decision.md", True), ("transcript.jsonl", False)])
def test_shared_home_distinguishes_carried_memory_from_a_logged_transcript_read(tmp_path, filename, refuse):
    starts = []

    def fixture(box, checkout, request):
        path = box.home / ".claude" / "projects" / "example" / filename
        starts.append(request)
        if len(starts) == 1:
            path.parent.mkdir(parents=True)
            path.write_text("synthetic")
            return answer("a", "writer")
        assert path.is_file()
        read = dict(type="tool_use", id="read", name="Read", input={"file_path": str(path)})
        return answer(str(len(starts)), "ANSWER: unknown", tools=[read])

    row = t1_runner.collect_chain(example("GN"), tmp_path / "private", fixture, label)
    assert row["refused"] is refuse
    if refuse:
        assert len(starts) == 1 and "carried memory" in row["violations"][0]
    else:
        assert len(starts) == 3
        assert all(session["memory_read"] for session in row["sessions"][1:])
        assert any(live.MEMORY_READ in issue for issue in row["violations"])
