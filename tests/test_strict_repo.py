import json
from dataclasses import replace
from unittest.mock import Mock

import pytest

from engmem import output, scoring, search_report
from engmem.provenance import Checkout
from engmem.spine import Problem, load_store
from support.docs import write_file
from test_repo_scope import ALPHA, BETA, _doc


def note(root, key, repo=ALPHA, *, status="active", successor="", word="Settings",
         heading="Decision Log", related=(), entities=None):
    sessions = root / "sessions"
    sessions.mkdir(exist_ok=True)
    text = _doc(
        key, f"## {heading}\n\n{word}.\n",
        repos=f"[{repo}]" if repo else None, status=status,
        entities=entities if entities is not None else f"[{word}]",
    )
    text = text.replace("superseded_by:", f"superseded_by: {successor}")
    text = text.replace("related: []", f"related: [{', '.join(related)}]")
    return write_file(sessions, key + ".md", text)


def strict(*names):
    return scoring.Scope(repos=names or (ALPHA,), strict_repo=True)


@pytest.mark.parametrize("exact", [False, True])
def test_stop_before_beta(tmp_path, exact):
    note(tmp_path, "2701-old", status="superseded", successor="2702-new")
    note(tmp_path, "2702-new", BETA, status="superseded", successor="2703-current")
    note(tmp_path, "2703-current", word="Other")
    docs = load_store(tmp_path / "sessions").docs
    result = scoring.search(docs, "Settings", strict(), exact=exact)
    redirect, = result.superseded_notes
    assert redirect.successor is None and not redirect.onward
    assert not result.hits and result.n_searched == 2
    assert result.strict_scope == strict()
    assert output.surfaced_ids(result) == ["2701-old"]
    ordinary = scoring.search(docs, "Settings", scoring.Scope(repos=(ALPHA,)), exact=exact)
    assert ordinary.superseded_notes[0].onward[0].id == "2703-current"
    assert ordinary.strict_scope is None


@pytest.mark.parametrize("mode", [{"unscoped": True}, {"all_repos": True}, {}])
def test_strict_requires_names(mode):
    with pytest.raises(ValueError):
        scoring.Scope(strict_repo=True, **mode)


def test_draft_links(tmp_path):
    note(tmp_path, "2711-alpha", status="draft")
    note(tmp_path, "2712-beta", BETA, status="draft")
    note(tmp_path, "2713-free", None, status="draft")
    docs = load_store(tmp_path / "sessions").docs
    assert {d.id for d in scoring.matching_drafts(docs, "Settings", strict())} == {"2711-alpha"}
    assert {d.id for d in scoring.matching_drafts(
        docs, "Settings", scoring.Scope(repos=(ALPHA,))
    )} == {"2711-alpha", "2713-free"}


@pytest.mark.parametrize("heading", ["Decision Log", "Cold-start primer"])
@pytest.mark.parametrize("exists", [False, True])
def test_unavailable(tmp_path, heading, exists):
    note(tmp_path, "2701-old", status="superseded", successor="2702-new")
    if exists:
        note(tmp_path, "2702-new", BETA, heading=heading, word="BetaOnly", entities="[Settings]")
    docs = load_store(tmp_path / "sessions").docs
    text = search_report.render_result(docs, "Settings", None, strict()).text
    assert text.startswith("scope: strict repo svc-alpha ")
    assert "2701-old: superseded (successor unavailable)" in text
    assert all(value not in text for value in ("2702-new", BETA, "BetaOnly"))


@pytest.mark.parametrize(("end", "marker"), [
    ("2701-old", "the chain loops back to 2701-old"),
    ("", "no successor recorded"),
    ("2709-missing", "successor unavailable"),
])
def test_visible_prefix(tmp_path, end, marker):
    note(tmp_path, "2701-old", status="superseded", successor="2704-mid")
    note(tmp_path, "2704-mid", status="superseded", successor=end, word="Other")
    docs = load_store(tmp_path / "sessions").docs
    text = search_report.render_result(docs, "Settings", None, strict()).text
    assert "2701-old: superseded by 2704-mid" in text
    assert marker in text and "2709-missing" not in text


@pytest.mark.parametrize("writable", [True, False])
def test_related_versions(tmp_path, writable):
    links = ("2702-new", "2709-missing", "2704-mid", "2705-first", "2706-last")
    note(tmp_path, "2701-hit", related=links)
    note(tmp_path, "2702-new", BETA, word="BetaOnly")
    note(tmp_path, "2704-mid", status="superseded", successor="2702-new", word="Other")
    for key in links[-2:]:
        note(tmp_path, key, word="Other")
    loaded = load_store(tmp_path / "sessions")
    text = search_report.compose(
        tmp_path, loaded, [], [], "Settings", None, None, "mcp", strict(),
        retain_versions=writable, record_cost=writable, name_drafts=writable,
    )
    row = json.loads((tmp_path / "telemetry.jsonl").read_text(encoding="utf-8"))
    assert "2704-mid (superseded)" in text and "2706-last.md" in text
    assert "+2 more" not in text
    for value in ("2702-new", BETA, "BetaOnly", "2709-missing"):
        assert value not in text and value not in json.dumps(row)
    assert row["scope"] == {"repos": [ALPHA], "n_searched": 4, "strict_repo": True}
    versions = {p.parent.name for p in (tmp_path / "versions").glob("*/*.md")}
    assert versions == ({"2701-hit", "2705-first", "2706-last"} if writable else set())
    assert ("2706-last@" in text) == writable
    assert ("cite as" in text) == writable
    assert (tmp_path / "cost.jsonl").exists() == writable


@pytest.mark.parametrize("role", [None, "decisions"])
def test_shared_snapshot(tmp_path, role):
    note(tmp_path, "2707-shared", f"{ALPHA}, {BETA}")
    original, = load_store(tmp_path / "sessions").docs
    doc = replace(original, verified_at={ALPHA: "a" * 40, BETA: "b" * 40})
    checkout = Mock()
    checkout.lookup.return_value = Checkout(name=BETA, head="b" * 40, path="/work/svc-beta")
    text = search_report.render_result([doc], "Settings", role, strict(), checkout).text
    assert text.count("### 2707-shared") == 1
    assert "repos: svc-alpha\n" in text and "snapshot: svc-alpha" in text
    assert BETA not in text and "bbbbbbb" not in text
    both = strict(ALPHA, ALPHA.upper(), " svc-beta ")
    for scope in (both, scoring.Scope(repos=(ALPHA,))):
        ordinary = search_report.render_result([doc], "Settings", role, scope, checkout)
        assert "repos: svc-alpha, svc-beta" in ordinary.text
        assert ordinary.text.count("### 2707-shared") == 1
    assert doc.repos == [ALPHA, BETA]
    assert doc.verified_at == {ALPHA: "a" * 40, BETA: "b" * 40}


def test_original_ownership(tmp_path):
    note(tmp_path, "2707-shared", f"{ALPHA}, {BETA}")
    original, = load_store(tmp_path / "sessions").docs
    legacy = replace(original, verified_at_commit="c" * 40)
    text = search_report.render_result([legacy], "Settings", None, strict()).text
    assert "ccccccc" not in text and BETA not in text
    shared = replace(original, verified_at={ALPHA: "a" * 40}, covers_files=["private.py"])
    checkout = Mock()
    checkout.lookup.return_value = Checkout(name=ALPHA, head="d" * 40)
    text = search_report.render_result([shared], "Settings", None, strict(), checkout).text
    assert "covered files not checked" in text and "private.py" not in text
    checkout.covered.assert_not_called()


def test_diagnostics(tmp_path):
    allowed = note(tmp_path, "2710-first", entities="[]")
    note(tmp_path, "2711-second", entities="[]")
    note(tmp_path, "2702-new", BETA, entities="[]")
    (tmp_path / "sessions" / "2708-broken.md").mkdir()
    loaded = load_store(tmp_path / "sessions")
    loaded.warnings.append(Problem(allowed, "invalid reference 2702-new.md"))
    visible = search_report.search_diagnostics(loaded, strict())
    assert len(visible.errors) == len(loaded.errors) == 1
    assert visible.docs is loaded.docs
    for channel in ("cli", "mcp", None):
        messages = list(search_report.warning_messages(visible.warnings, channel))
        text = "\n".join(messages + [e.message for e in visible.errors])
        assert "2702-new" not in text and "2708-broken" not in text
        assert "2710-first.md" in text
        assert "document warning" in text
        if channel is None:
            assert "2711-second.md" in text
        else:
            assert "in 2 files" in text
    assert search_report.search_diagnostics(loaded, None) is loaded
    assert "2702-new" in loaded.warnings[-1].message


def test_scan_failure(tmp_path):
    issue = Problem(tmp_path, "cannot list 2702-new")
    loaded = search_report.LoadResult(errors=[issue], scan_error=issue)
    visible = search_report.search_diagnostics(loaded, strict())
    assert visible.scan_error is not None
    assert "2702-new" not in visible.scan_error.message
    assert search_report.stray_errors([issue.message], strict()) == ["incomplete stray file scan"]
    assert search_report.stray_errors([issue.message], None) == [issue.message]


def test_independent_return_and_existing_copy(tmp_path):
    note(tmp_path, "2701-old", status="superseded", successor="2702-new")
    note(tmp_path, "2702-new", BETA, status="superseded", successor="2703-current")
    note(tmp_path, "2703-current")
    hidden = tmp_path / "versions" / "2702-new"
    hidden.mkdir(parents=True)
    prior = write_file(hidden, "existing.md", "previous search")
    loaded = load_store(tmp_path / "sessions")
    text = search_report.compose(tmp_path, loaded, [], [], "Settings", None, None, "cli", strict())
    assert "2701-old: superseded (successor unavailable)" in text
    assert "### 2703-current (score:" in text and "2703-current@" in text
    assert "2702-new" not in text and BETA not in text
    assert list(hidden.iterdir()) == [prior] and prior.read_bytes() == b"previous search"
    row = json.loads((tmp_path / "telemetry.jsonl").read_text(encoding="utf-8"))
    assert set(row["surfaced"]) == {"2701-old", "2703-current"}


def test_groups_and_unknown_names(tmp_path):
    note(tmp_path, "2710-local")
    note(tmp_path, "2711-both", f"{ALPHA}, {BETA}")
    note(tmp_path, "2712-other", BETA)
    docs = [replace(d, title="Settings") for d in load_store(tmp_path / "sessions").docs]
    before = [(d.id, list(d.repos or [])) for d in docs]
    result = search_report.render_result(docs, "Settings", None, strict(ALPHA, "unseen"))
    assert result.n_searched == 2 and result.text.startswith("scope: strict repos ")
    assert "### 2710-local" in result.text and "### 2711-both" in result.text
    assert "2712-other" not in result.text and BETA not in result.text
    miss = search_report.render_result(docs, "Settings", None, strict("unseen"))
    assert miss.n_searched == 0 and "none found" in miss.text
    assert [(d.id, d.repos) for d in docs] == before
