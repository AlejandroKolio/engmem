import pytest
from support import rpc

from engmem.cli import main
from engmem.doctor import Status, _sessions_findings
from engmem.runtime import StoreChoice, StoreSource


@pytest.fixture
def damaged(store):
    (store / "sessions" / "broken.md").write_bytes(b"\xff")
    return store


def test_doctor_verifies_document_loading(damaged):
    choice = StoreChoice(damaged, StoreSource.FLAG)
    sessions, _ = _sessions_findings(choice, "codex", False)
    assert sessions.status == Status.ERROR
    assert "broken.md" in sessions.detail and "incomplete" in sessions.detail


@pytest.mark.parametrize("strict", [False, True])
def test_both_channels_disclose_partial_results_without_external_names(damaged, capsys, strict):
    args = ["--strict-repo", "--repo", "orders"] if strict else []
    main(["search", "absent", "--store", str(damaged), *args])
    cli = capsys.readouterr()
    options = {"strict_repo": True, "repo": "orders"} if strict else {}
    msg = rpc.tools_call_msg(1, arguments={"query": "absent", **options})
    _, frames, _ = rpc.run(damaged, msg)
    for result in (cli.out, rpc.text(frames[0]["result"])):
        assert "incomplete" in result and "1 document" in result
        assert ("broken.md" in result) is not strict
    if strict:
        assert "broken.md" not in cli.err + capsys.readouterr().err


def test_read_only_never_names_an_unparseable_file(damaged):
    msg = rpc.tools_call_msg(1, arguments={"query": "absent"})
    _, frames, _ = rpc.run(damaged, msg, read_only=True)
    text = rpc.text(frames[0]["result"])
    assert "incomplete" in text and "broken.md" not in text
