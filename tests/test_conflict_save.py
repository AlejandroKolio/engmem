import io
import sys

import pytest

from support import rpc
from support.docs import ACTIVE_CONTENT, DRAFT_CONTENT

from engmem import drafts
from engmem.cli import main
from engmem.mcp_tools import COMPLETE_DRAFT_TOOL_NAME
from engmem.staging import version_of


DOC_ID = "20260101-widget-cache"
COMPLETED = f"completed sessions/{DOC_ID}.md (status: draft -> active)"


@pytest.fixture(params=["cli", "mcp"])
def complete(request, tmp_path, monkeypatch, capsys):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    target = sessions / f"{DOC_ID}.md"
    target.write_bytes(DRAFT_CONTENT.encode())

    def publish(content=ACTIVE_CONTENT, *, stale=False):
        version = "0" * 16 if stale else version_of(target.read_bytes())
        if request.param == "cli":
            monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(content.encode())))
            code = main([
                "draft", "complete", DOC_ID, "--expected-version", version, "--store", str(tmp_path)
            ])
            text = capsys.readouterr().out.rstrip()
            assert code == (2 if stale else 0), text
        else:
            result, error = rpc.call(
                tmp_path, name=COMPLETE_DRAFT_TOOL_NAME,
                arguments={"id": DOC_ID, "content": content, "expected_version": version},
            )
            text = rpc.text(result).rstrip()
            assert error == stale, text
        assert target.read_bytes() == (DRAFT_CONTENT if stale else content).encode()
        return text

    return publish


def _prior(store, name):
    path = store / "sessions" / f"{name}.md"
    path.write_bytes(ACTIVE_CONTENT.replace(DOC_ID, name).encode())


def test_completion_suggests_at_most_three_comparisons_after_publication(tmp_path, complete):
    names = [f"prior-widget-{i}" for i in range(5)]
    for name in names:
        _prior(tmp_path, name)
    text = complete()
    assert text.startswith(COMPLETED)
    _, marker, review = text.partition("Potential conflicts")
    assert marker and DOC_ID in review
    assert sum(name in review for name in names) == 3
    assert "confirm" in review.lower()


def test_no_other_document_keeps_completion_unchanged(complete):
    assert complete() == COMPLETED


def test_stale_completion_never_reports_a_review(tmp_path, complete):
    _prior(tmp_path, "prior-widget")
    text = complete(stale=True)
    assert COMPLETED not in text
    assert "Potential conflicts" not in text and "prior-widget" not in text


def test_review_failure_preserves_success_and_snapshot_warning(complete, monkeypatch):
    writes = []
    commit = drafts.commit

    def counted_commit(source, target):
        commit(source, target)
        writes.append(target.name)

    monkeypatch.setattr(drafts, "commit", counted_commit)

    def unavailable(*args, **kwargs):
        raise OSError("store unavailable")

    monkeypatch.setattr("engmem.conflicts.load_store", unavailable)
    text = complete(ACTIVE_CONTENT.replace("mode: daily", "verified_at: invalid\nmode: daily"))
    assert text.startswith(COMPLETED)
    assert writes == [f"{DOC_ID}.md"]
    assert "warning:" in text and "verified_at" in text
    assert "conflict review unavailable" in text.lower()
