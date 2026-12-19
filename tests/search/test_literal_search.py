import pytest

from support import rpc
from support.docs import write_file
from support.search import run_search

from engmem import scoring, section_index
from engmem.scoring import Scope, search
from engmem.spine import load_store


def _write(root, name, body, *, repo="harbor", status="active", successor=""):
    write_file(root, f"{name}.md", (
        f"---\nid: \"{name}\"\ntitle: Report {name}\nstatus: {status}\nsuperseded_by: {successor}\n"
        f"repos: [{repo}]\ndate: 2026-01-01\ntask_date: 2026-01-01\n"
        f"entities: [Lantern]\ntags: []\n---\n\n{body}\n"
    ))


@pytest.mark.parametrize("size", [1, 2, 5, 10, 50])
@pytest.mark.parametrize("query", ["moonrise", "nightly window", "request_id"])
def test_a_unique_literal_survives_repetition_and_scope(tmp_path, size, query):
    text = "At moonrise the nightly window closes. Keep request_id."
    _write(tmp_path, "target", f"## Decision Log\n{text}\n## Lessons Learned\n{text}")
    for n in range(size - 1):
        _write(tmp_path, f"other-{n}", "## Notes\nHandle fog.", repo="beacon")
    docs = load_store(tmp_path).docs
    assert len(docs) == size
    for scope in (None, Scope(repos=("harbor",))):
        (hit,) = search(docs, query, scope).hits
        assert hit.doc.id == "target" and not hit.weak
        assert [s.section.index for s in hit.section_hits] == [1, 2]


def test_one_section_and_no_heading_still_has_searchable_body(tmp_path):
    _write(tmp_path, "target", "At first light the semaphore opens.")
    (hit,) = search(load_store(tmp_path).docs, "semaphore").hits
    assert hit.matched_fields == {"§1-body": ["semaphore"]}


@pytest.mark.parametrize("role", [None, "decisions"])
def test_both_channels_recover_the_phrase_under_repo_filter(tmp_path, capsys, role):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    _write(sessions, "local", "## Decision Log\nTrack the nightly window.")
    _write(sessions, "remote", "## Decision Log\nTrack the nightly window.", repo="beacon")
    flags = ["--role", role] if role else []
    code, out, _ = run_search(tmp_path, "nightly window", "--repo", "harbor", *flags, capsys=capsys)
    args = {"query": "nightly window", "repo": "harbor"}
    if role:
        args["role"] = role
    result, error = rpc.call(
        tmp_path, name="engmem_search_by_role" if role else "engmem_search", arguments=args,
    )
    assert code == 0 and not error
    for text in (out, rpc.text(result)):
        assert "local" in text and "remote" not in text and "nightly window" in text


def test_exact_order_beats_equal_term_frequencies_below_the_ceiling(tmp_path):
    _write(tmp_path, "a", "## Notes\nwindow nightly closes")
    _write(tmp_path, "z", "## Notes\nnightly window closes")
    _write(tmp_path, "extra", "## One\nFog\n## Two\nMist")
    docs = load_store(tmp_path).docs
    for query, winner in (("nightly window", "z"), ("window nightly", "a")):
        first, second = search(docs, query).hits
        assert first.doc.id == winner and first.score > second.score


def test_only_the_complete_phrase_recovers_terms_shared_across_documents(tmp_path):
    _write(tmp_path, "yes", "## Notes\nThe NIGHTLY nightly\nwindow closes.")
    _write(tmp_path, "shorter", "## Notes\nThe nightly window closes.")
    _write(tmp_path, "partial", "## Notes\nnightly nightly windows and a window")
    _write(tmp_path, "other", "## nightly nightly\nwindow")
    _write(tmp_path, "split", "## A\nnightly nightly\n## B\nwindow")
    docs = load_store(tmp_path).docs
    (hit,) = search(docs, "nightly nightly window").hits
    assert hit.doc.id == "yes"
    assert hit.section_hits[0].matched_tokens == ["nightly", "window"]
    assert not search(docs, "nightly nightly").hits


@pytest.mark.parametrize("query", ["window", "Nightly Window", "nl", "123", "Verified"])
def test_fallback_does_not_infer_a_literal_from_heading_fragment_or_marker(tmp_path, query):
    _write(tmp_path, "other", "## Window\n[Verified] NightlyWindow, NorthernLights, 1234")
    assert not search(load_store(tmp_path).docs, query).hits


def test_redirect_and_draft_never_become_primary_results(tmp_path):
    _write(tmp_path, "old", "## Notes\nночное окно", status="superseded", successor="current")
    _write(tmp_path, "current", "## Notes\nокно ночное")
    _write(tmp_path, "draft", "## Decision Log\nночное окно", status="draft")
    outcome = search(load_store(tmp_path).docs, "НОЧНОЕ ОКНО")
    assert not outcome.hits
    (note,) = outcome.superseded_notes
    assert note.doc.id == "old" and note.successor.id == "current"


def test_repeated_search_uses_the_cache_without_tokenizing_the_body(tmp_path, monkeypatch):
    for n in range(5):
        _write(tmp_path, f"entry-{n}", "## Notes\nAt midnight, the nightly window closes.")
    docs = load_store(tmp_path).docs
    cold = search(docs, "nightly window")
    assert len(cold.hits) == 5
    original = scoring.tokenize_raw

    def guard(text):
        assert "midnight" not in text
        return original(text)

    for module in (scoring, section_index):
        monkeypatch.setattr(module, "tokenize_raw", guard)
    section_index._KEPT_ENTRIES.retain([])
    assert search(docs, "nightly window").hits == cold.hits


@pytest.mark.parametrize(("word", "noise"), [
    ("moonrise", "## Moonrise\nOther topic."),
    ("open", "## Status\n[Open] Other topic."),
])
def test_unrelated_heading_or_marker_does_not_hide_the_only_body_match(tmp_path, word, noise):
    _write(tmp_path, "target", f"## Notes\n{word} today\n## Details\n{word} tomorrow")
    _write(tmp_path, "other", noise)
    (hit,) = search(load_store(tmp_path).docs, word).hits
    assert hit.doc.id == "target"


@pytest.mark.parametrize(("query", "body", "other"), [
    ("/v1/orders", "GET https://example.org/v1/orders", "Check /v1/ordersExtra for orders"),
    ("charge.retry(", "Call charge.retry(event)", "surcharge.retry(event) and charge"),
])
def test_punctuation_can_supply_its_own_word_boundary(tmp_path, query, body, other):
    _write(tmp_path, "target", body)
    _write(tmp_path, "other", other)
    (hit,) = search(load_store(tmp_path).docs, query).hits
    assert hit.doc.id == "target"
