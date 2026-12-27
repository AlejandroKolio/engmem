import json
import sys
from contextlib import contextmanager

import pytest

from engmem import checkpoints, confined, drafts, sensitive, staging
from engmem.cli import main
from support import rpc
from support.docs import ACTIVE_CONTENT, DRAFT_CONTENT, piped_stdin
from support.git import git, requires_git

DOC = "20260101-widget-cache"
MARKER = "ghp_" + "Z" * 36
TASK = "ghp_" + "z" * 36
NOTE = "## Task\nCheck cache\n\n## Next step\nRetry\n"


@pytest.fixture
def cli(store, capsys, monkeypatch):
    def run(*args, stdin="", error=False):
        monkeypatch.setattr(sys, "stdin", piped_stdin(stdin))
        code = main([*args, "--store", str(store)])
        out, err = capsys.readouterr()
        assert code == (2 if error else 0), (out, err)
        return out + err

    return run


@pytest.fixture(params=["cli", "mcp"])
def write(request, store, cli, capsys):
    def run(tool, args, argv, *, error=False):
        if request.param == "cli":
            return cli(*argv, stdin=args.get("content", ""), error=error)
        call = rpc.tools_call_msg(1, name=f"engmem_{tool}", arguments=args)
        code, replies, raw = rpc.run(store, call)
        out, err = capsys.readouterr()
        assert code == 0
        assert bool(replies[0]["result"].get("isError")) is error
        return raw + out + err

    return run


def _files(store):
    return {path: path.read_bytes() if path.is_file() else None for path in store.rglob("*")}


@contextmanager
def _no_write(store, monkeypatch):
    before = _files(store)

    def unexpected(*args, **kwargs):
        pytest.fail("reached a write operation before refusal")

    with monkeypatch.context() as patch:
        for module, name in (
            (drafts, "resolve_write_target"), (drafts, "stage"),
            (checkpoints, "snapshot"), (staging, "_take_lock"), (checkpoints, "_publish"),
            (confined, "append_line"),
        ):
            patch.setattr(module, name, unexpected)
        yield
    assert _files(store) == before


def _refused(reply, field):
    assert MARKER not in reply and TASK not in reply
    assert "sensitive input" in reply and f"in {field}, line " in reply and "<placeholder>" in reply


@pytest.mark.parametrize("field", ["content", "id"])
def test_create_refuses_before_resolving_or_staging_then_accepts_correction(
    store, write, monkeypatch, field
):
    args = {"id": DOC, "content": DRAFT_CONTENT + "token=<placeholder>\n"}
    unsafe = {**args, field: DRAFT_CONTENT + MARKER if field == "content" else MARKER}
    with _no_write(store, monkeypatch):
        reply = write("create_draft", unsafe, ["draft", "create", unsafe["id"]], error=True)
        _refused(reply, field)

    write("create_draft", args, ["draft", "create", DOC])
    assert (store / "sessions" / f"{DOC}.md").read_bytes() == args["content"].encode()


@pytest.mark.parametrize("field", ["content", "id", "expected_version", "stale"])
def test_complete_refuses_before_lock_or_replaying_current_document(store, write, monkeypatch, field):
    target = store / "sessions" / f"{DOC}.md"
    target.write_bytes((DRAFT_CONTENT + "historical-marker\n").encode())
    version = staging.version_of(target.read_bytes())

    def complete(args, error):
        return write("complete_draft", args, [
            "draft", "complete", args["id"], "--expected-version", args["expected_version"],
        ], error=error)

    clean = {"id": DOC, "content": ACTIVE_CONTENT, "expected_version": version}
    unsafe = clean.copy()
    if field == "stale":
        unsafe["expected_version"] = "0" * 16
        field = "content"
    unsafe[field] = ACTIVE_CONTENT + MARKER if field == "content" else MARKER
    with _no_write(store, monkeypatch):
        reply = complete(unsafe, True)
        _refused(reply, field)
        assert "historical-marker" not in reply

    assert "historical-marker" in complete({**clean, "expected_version": "0" * 16}, True)
    complete(clean, False)
    assert target.read_bytes() == ACTIVE_CONTENT.encode()


@pytest.mark.parametrize("field", ["id", "superseded_by", "expected_version"])
def test_supersede_checks_new_fields_only(store, write, monkeypatch, field):
    target = store / "sessions" / f"{DOC}.md"
    target.write_bytes((ACTIVE_CONTENT + MARKER).encode())
    successor = "20260102-replacement"
    version = staging.version_of(target.read_bytes())
    text = ACTIVE_CONTENT.replace(DOC, successor).replace("superseded_by:", f"supersedes: {DOC}@{version}")
    (target.parent / f"{successor}.md").write_bytes(text.encode())
    clean = {"id": DOC, "superseded_by": successor, "expected_version": version}

    def supersede(args, error):
        return write("mark_superseded", args, [
            "supersede", args["id"], "--by", args["superseded_by"],
            "--expected-version", args["expected_version"],
        ], error=error)

    with _no_write(store, monkeypatch):
        _refused(supersede({**clean, field: MARKER}, True), field)
    supersede(clean, False)
    assert target.read_bytes().endswith(MARKER.encode())


@pytest.mark.parametrize("field", ["session_id", "doc_id", "assessment", "decision", "source"])
def test_feedback_checks_all_fields_before_validation_or_append(store, write, monkeypatch, field):
    (store / "sessions" / f"{DOC}.md").write_bytes(DRAFT_CONTENT.encode())
    row = {"session_id": DOC, "surfaced": ["prior-doc"]}
    (store / "telemetry.jsonl").write_bytes(json.dumps(row).encode() + b"\n")
    clean = dict(session_id=DOC, doc_id="prior-doc", assessment="helped", decision="retry", source="user")

    def record(args, error):
        return write("record_feedback", args, [
            "feedback", "record", args["session_id"], args["doc_id"], args["assessment"],
            "--decision", args["decision"], "--source", args["source"],
        ], error=error)

    with _no_write(store, monkeypatch):
        unsafe = {**clean, field: MARKER}
        _refused(record(unsafe, True), field)
        if field == "decision":
            _refused(record({**clean, field: "long " * 300 + MARKER}, True), field)
    record(clean, False)
    assert json.loads((store / "feedback.jsonl").read_bytes())["decision"] == "retry"


@pytest.mark.parametrize("field", ["session_id", "call_id"])
def test_baseline_checks_both_ids_before_validation_or_append(store, write, monkeypatch, field):
    (store / "sessions" / f"{DOC}.md").write_bytes(DRAFT_CONTENT.encode())
    clean = dict(session_id=DOC, call_id="example", tokens=3)

    def record(args, error):
        return write("record_baseline", args, [
            "cost", "record-baseline", args["session_id"], "--tokens", str(args["tokens"]),
            "--call-id", args["call_id"],
        ], error=error)

    with _no_write(store, monkeypatch):
        _refused(record({**clean, field: MARKER}, True), field)
    record(clean, False)
    assert json.loads((store / "cost.jsonl").read_bytes())["call_id"] == "example"


@pytest.fixture
def checkout(env, hermetic_git):
    git(env[1], "init", "-q")
    git(env[1], "commit", "--allow-empty", "-qm", "start")


@requires_git
@pytest.mark.parametrize("automatic", [False, True])
def test_checkpoint_checks_normalized_note_before_snapshot_and_keeps_revision(
    store, cli, checkout, monkeypatch, automatic
):
    first = cli("checkpoint", "cache", stdin=NOTE)
    revision = first.split("revision: ")[1].splitlines()[0]
    args = ["checkpoint", "cache"]
    if automatic:
        cli("capture", "set", "auto-checkpoint")
        args = ["capture", "event", "decision", "cache", "--revision", revision, "--note-stdin"]
    with _no_write(store, monkeypatch):
        body = "\ufeff" + NOTE.replace("\n", "\r\n") + MARKER
        reply = cli(*args, stdin=body, error=True)
        _refused(reply, "note")
        assert "line 6" in reply
    assert revision in cli("resume", "cache")
    cli(*args, stdin=NOTE + "token=<placeholder>\n")
    assert len(list((store / "checkpoints").glob("*.md"))) == 2


@requires_git
@pytest.mark.parametrize("extra", [[], ["--complete", "revision"]])
def test_checkpoint_task_id_checked_before_lock(store, cli, checkout, monkeypatch, extra):
    with _no_write(store, monkeypatch):
        _refused(cli("checkpoint", TASK, *extra, stdin=NOTE, error=True), "task_id")


@pytest.mark.parametrize("mode", ["manual", "suggest"])
def test_nonwriting_capture_modes_ignore_note(store, cli, monkeypatch, mode):
    cli("capture", "set", mode)
    with _no_write(store, monkeypatch):
        reply = cli("capture", "event", "decision", TASK, "--note-stdin", stdin=NOTE + MARKER)
        assert MARKER not in reply and TASK not in reply and "sensitive input" not in reply
        assert ("offer" in reply) is (mode == "suggest")


@requires_git
def test_previous_checkpoint_can_still_be_read_and_updated(store, cli, checkout):
    cli("checkpoint", "cache", stdin=NOTE)
    path = next((store / "checkpoints").glob("*.md"))
    path.write_bytes(path.read_bytes() + MARKER.encode() + b"\n")
    assert MARKER in cli("resume", "cache")
    cli("checkpoint", "cache", stdin=NOTE)
    assert MARKER not in cli("resume", "cache")


def test_unavailable_check_refuses_without_exposing_exception(store, write, monkeypatch):
    def unavailable(line):
        raise RuntimeError(MARKER)

    monkeypatch.setattr(sensitive, "_detect", unavailable)
    with _no_write(store, monkeypatch):
        args = {"id": DOC, "content": DRAFT_CONTENT}
        reply = write("create_draft", args, ["draft", "create", DOC], error=True)
        assert "sensitive input check unavailable" in reply
        assert MARKER not in reply
