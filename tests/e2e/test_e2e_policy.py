"""The declared policy that replaces an agent's reasoning: mechanical, and blind to the answer."""

from __future__ import annotations

import dataclasses
import json

import pytest

from agentsim import corpus, policy
from agentsim.mcp import McpSession
from agentsim.profiles import BY_NAME, Agent, GrepAgent, install
from agentsim.sandbox import ENGMEM_BIN, Sandbox
from agentsim.trace import Transcript

pytestmark = pytest.mark.e2e

SEARCH_OUTPUT = """### 20260521-pool-cap (score: 18.1)
path: /store/sessions/20260521-pool-cap.md
matched: entities=reportstore,report,store; id=pool
  §8-decision-log   0.2 KB   - Decision: cap the ReportStore pool at 64 connections per instance.
ReportStore pool is capped at 64 connections per instance.
related: 20251104-pool (superseded by 20260521-pool-cap, /store/sessions/20260521-pool-cap.md), 20260101-other (/store/sessions/20260101-other.md)

### 20260113-unrelated (score: 6.4)
path: /store/sessions/20260113-unrelated.md
matched: id=size
  §3-flow   0.2 KB   caller -> TokenMinter -> store

20251104-pool: superseded by 20260521-pool-cap

cite as (Reuse Log prior-doc): 20260521-pool-cap@8082adb42e5311e3, 20260113-unrelated@a3e7f107936eb8c2
docs: 71 | drafts: 0 | last doc: 16d ago
"""


def test_key_terms_drop_stopwords_and_repeats_and_keep_identifiers():
    terms = policy.key_terms("Set the connection pool size for the ReportStore client and the pool")
    assert terms == ["ReportStore", "connection", "pool", "size", "client"]


def test_key_terms_are_capped():
    assert len(policy.key_terms(" ".join(f"word{i}x" for i in range(20)))) == policy.MAX_KEY_TERMS


def test_component_terms_are_the_touched_file_names():
    assert policy.component_terms(("src/map/MapWidget.ts", "TileCache.ts")) == ["MapWidget", "TileCache"]


def test_e_reads_primer_and_decisions_first_as_the_daily_template_says():
    assert policy.READ_ROLES == ("primer", "decisions")


@pytest.mark.parametrize(
    ("description", "primer", "roles"),
    [
        ("Tune the IntakeQueue consumer", "IntakeQueue batching: the pitfalls are in Lessons Learned.", ["lessons"]),
        ("Tune PageComposer", "PageComposer: see Production Considerations and Lessons Learned for the details.",
         ["lessons", "production"]),
        ("What pitfall did we hit with DigestMailer?", "DigestMailer batching: one run a day.", ["lessons"]),
        ("Why did the export fail last night?", "", ["lessons"]),
        ("What caused the duplicate rows?", "", ["lessons"]),
        ("What limit is configured for ExportThrottle?", "", ["production"]),
        ("Which production setting does TileWarmer use?", "TileWarmer: see Lessons Learned.", ["lessons", "production"]),
        ("What is the GatewayBreaker trip threshold?", "The GatewayBreaker trip threshold is 11 failures.", []),
    ],
    ids=["primer-lessons", "primer-both", "task-pitfall", "task-fail", "task-cause", "task-limit", "both-ways",
         "neither"],
)
def test_e_also_reads_the_section_the_primer_points_to_or_the_task_asks_about(description, primer, roles):
    assert policy.asked_roles(description, primer) == roles


@pytest.mark.parametrize(
    ("description", "first"),
    [
        ("What is ingest.backpressure.high_watermark set to?", "ingest.backpressure.high_watermark"),
        ("Replay stops with ERR_SEAL_DIGEST_MISMATCH again", "ERR_SEAL_DIGEST_MISMATCH"),
        ("What does `E4417 cursor token expired` mean here?", "E4417 cursor token expired"),
        ("tune the ReadingCollector window", "ReadingCollector"),
    ],
    ids=["dotted", "snake", "backticked", "camel"],
)
def test_an_identifier_goes_first_and_verbatim_into_the_query(description, first):
    assert policy.key_terms(description)[0] == first


def test_identifiers_do_not_count_toward_the_word_cap():
    description = "ReportStore " + " ".join(f"word{i}x" for i in range(20))
    terms = policy.key_terms(description)
    assert terms[0] == "ReportStore" and len(terms) == policy.MAX_KEY_TERMS + 1


@pytest.mark.parametrize(
    ("term", "text", "visible"),
    [
        ("IntakeQueue", "matched: intake,queue", True),
        ("IntakeQueue", "matched: intake", False),
        ("pool", "Pool size", True),
        ("console", "no such word", False),
    ],
)
def test_a_term_is_visible_whole_or_as_all_its_camel_parts(term, text, visible):
    assert policy.term_visible(term, text) is visible


def test_reading_a_search_response():
    view = policy.read_search(SEARCH_OUTPUT)
    assert view.order == ["20260521-pool-cap", "20260113-unrelated"]
    assert view.citations["20260521-pool-cap"] == "20260521-pool-cap@8082adb42e5311e3"
    assert view.redirects == {"20251104-pool": "20260521-pool-cap"}
    assert view.related["20260521-pool-cap"] == ["20260521-pool-cap", "20260101-other"]


def test_documents_to_load_skip_irrelevant_results_and_follow_related_once():
    view = policy.read_search(SEARCH_OUTPUT)
    chosen = policy.documents_to_load(view, ["ReportStore", "pool", "connection"])
    assert chosen == ["20260521-pool-cap", "20260101-other"]


def test_none_found_loads_nothing():
    view = policy.read_search("prior context: none found\ndocs: 3 | drafts: 0\n")
    assert policy.documents_to_load(view, ["anything", "else"]) == []
    assert not policy.any_relevant(view, ["anything", "else"])


THREE_RELEVANT = """### a-pool (score: 9.0)
matched: pool,size
### b-pool (score: 8.0)
matched: pool,size
### c-pool (score: 7.0)
matched: pool,size
cite as (Reuse Log prior-doc): a-pool@0000000000000001, b-pool@0000000000000002, c-pool@0000000000000003
"""


def test_every_relevant_found_result_is_loaded_in_rank_order_up_to_five():
    view = policy.read_search(THREE_RELEVANT)
    assert policy.documents_to_load(view, ["pool", "size"]) == ["a-pool", "b-pool", "c-pool"]


def test_the_component_query_needs_only_one_visible_component():
    view = policy.read_search("### d-tile (score: 3.0)\nmatched: tilecache\n")
    assert policy.documents_to_load(view, ["MapWidget", "TileCache"]) == []
    assert policy.documents_to_load(view, ["MapWidget", "TileCache"], policy.RELEVANT_COMPONENTS) == ["d-tile"]


def _doc(sessions, doc_id: str, body: str, superseded_by: str = "") -> None:
    status = f"status: superseded\nsuperseded_by: {superseded_by}" if superseded_by else "status: active\nsuperseded_by:"
    (sessions / f"{doc_id}.md").write_text(f"---\nid: {doc_id}\n{status}\n---\n\n{body}\n", encoding="utf-8")


def test_grep_follows_a_successor_only_from_a_file_that_passes_the_relevance_gate(tmp_path):
    box = Sandbox.create(tmp_path / "box")
    _doc(box.sessions, "a-irrelevant", "a pool of workers", superseded_by="b-successor")
    _doc(box.sessions, "b-successor", "unrelated")
    _doc(box.sessions, "c-relevant", "pool size is 64", superseded_by="d-successor")
    _doc(box.sessions, "d-successor", "unrelated too")
    task = dataclasses.replace(corpus.tasks()[0], description="pool size", files=("x/Nothing.kt",))
    transcript = Transcript()
    GrepAgent(box, task, transcript).run()
    reads = [s.action for s in transcript.steps if s.action.startswith("Read ")]
    assert "Read a-irrelevant.md" in reads and "Read b-successor.md" not in reads
    assert "Read c-relevant.md" in reads and "Read d-successor.md" in reads
    assert policy.worth_following(["pool", "size"], "pool size") and not policy.worth_following(["pool", "size"], "pool")


@pytest.mark.parametrize("task", corpus.tasks(), ids=lambda t: t.id)
def test_the_scope_gate_skips_only_the_non_engineering_task(task):
    assert policy.engineering_task(task.description) is (task.scenario_class != policy.OUT_OF_SCOPE_CLASS)


def test_the_scope_gate_continues_when_no_word_says_otherwise():
    assert policy.engineering_task("Tidy the export module")
    assert not policy.engineering_task("Draft a blog post about our release")


CHAIN_OUTPUT = """### 20260103-other (score: 5.1)
matched: id=window

20250210-old-r1  [weak candidate]: superseded by 20250211-old-r2 → 20260520-renamed-hold

### 20260520-renamed-hold (successor)
snapshot: x: unknown, no anchor recorded
The renamed hold is 4 minutes.
"""


def test_a_successor_block_is_read_with_the_redirect_that_leads_to_it_and_the_chain_end():
    view = policy.read_search(CHAIN_OUTPUT)
    assert view.order == ["20260103-other", "20260520-renamed-hold"]
    assert view.redirects == {"20250210-old-r1": "20260520-renamed-hold"}
    assert "20250210-old-r1" in view.blocks["20260520-renamed-hold"]
    assert "20250210-old-r1" not in view.blocks["20260103-other"]
    assert policy.documents_to_load(view, ["old", "hold"]) == ["20260520-renamed-hold"]


def test_the_store_path_of_a_result_is_not_judged_for_relevance():
    block = (
        "### 20260314-walletlocker-lock-timeout (score: 9.0)\n"
        "path: /tmp/a-much-longer-wait/store/sessions/20260314-walletlocker-lock-timeout.md\n"
        "WalletLocker lock timeout of 8 seconds.\n"
    )
    assert not policy.relevant(["long", "wait"], block)
    assert policy.relevant(["walletlocker", "timeout"], block)


@pytest.mark.parametrize("footer", [
    "(9 more document(s) matched below the top 3 — narrow the query to see them.)",
    "cite as (Reuse Log prior-doc): invoice-renderer@a, other@b",
    "docs: 55 | drafts: 0 | last doc: 1d ago",
    "docs: 55 (3 partial spine, 1 failed to load) | drafts: 0 | last doc: 1d ago",
])
def test_search_summary_is_not_evidence_for_the_last_document(footer):
    response = f"""### invoice-renderer (score: 8.0)
Invoice renderer

### other (score: 1.0)
Unrelated decision
related: companion (/store/companion.md)

{footer}
"""
    view = policy.read_search(response)
    assert footer not in view.blocks["other"]
    assert "Unrelated decision" in view.blocks["other"]
    assert view.related["other"] == ["companion"]
    assert policy.documents_to_load(view, ["InvoiceRenderer"], minimum=1) == ["invoice-renderer"]
    if footer.startswith("cite"):
        assert view.citations == {"invoice-renderer": "invoice-renderer@a", "other": "other@b"}


def _hits(*ids: str, **related: str) -> str:
    return "\n".join(
        f"### {doc_id} (score: 9.0)\nmatched: pool,size"
        + (f"\nrelated: {related[doc_id]}" if doc_id in related else "")
        for doc_id in ids
    )


@pytest.mark.parametrize(
    ("first", "second", "loaded"),
    [
        (_hits("a", "b", "c"), _hits("d", "e", "f"), ["a", "b", "c", "d", "e"]),
        (_hits("a", "b", "c"), _hits("c", "a", "d"), ["a", "b", "c", "d"]),
        (_hits("a", "b", a="b, r, s, t"), _hits("b", "c", "d"), ["a", "b", "c", "d", "r"]),
        (_hits("a", a="r, s"), _hits("b", b="s, r, t"), ["a", "b", "r", "s", "t"]),
        (_hits("a", a="r, s, t, u, v, w"), "prior context: none found", ["a", "r", "s", "t", "u"]),
    ],
    ids=["six-hits", "repeated-hits", "hits-before-related", "repeated-related", "related-alone"],
)
def test_two_searches_share_five_unique_documents_and_hits_go_before_related(first, second, loaded):
    terms = ["pool", "size"]
    views = [(policy.read_search(text), terms, policy.RELEVANT_TERMS) for text in (first, second)]
    assert policy.documents_across(views) == loaded


def _pool_doc(sessions, doc_id: str, words: str, related: str = "") -> None:
    (sessions / f"{doc_id}.md").write_text(
        f"---\nid: {doc_id}\ntitle: {words}\ndate: 2026-01-01\ntask_date: 2026-01-01\nstatus: active\n"
        f"superseded_by:\ntags: []\nentities: [{words.replace(' ', ', ')}]\nrelated: [{related}]\n---\n\n"
        f"## Cold-start primer\n\n{words} is recorded here.\n\n## Decision Log\n\n- Decision: keep {words}.\n",
        encoding="utf-8",
    )


@pytest.mark.parametrize("mode", ["daily", "research"])
@pytest.mark.parametrize("profile", ["shell-claude", "mcp-shell"])
def test_a_start_reads_five_unique_documents_from_two_real_searches(tmp_path, profile, mode):
    box = Sandbox.create(tmp_path / "box")
    first = {"20260101-pool-one": "20260102-pool-two, 20260105-far-one, 20260106-far-two", "20260102-pool-two": ""}
    for doc_id, related in first.items():
        _pool_doc(box.sessions, doc_id, "quorum lease" + (" TileCache" if doc_id.endswith("two") else ""), related)
    _pool_doc(box.sessions, "20260103-tile-one", "TileCache eviction")
    _pool_doc(box.sessions, "20260104-tile-two", "TileCache warmup")
    _pool_doc(box.sessions, "20260105-far-one", "unrelated alpha", "20260107-further")
    _pool_doc(box.sessions, "20260106-far-two", "unrelated beta")
    _pool_doc(box.sessions, "20260107-further", "unrelated gamma")
    box.setup_engmem("store", "set", str(box.store))
    box.setup_engmem("mode", "set", mode)
    agent = dataclasses.replace(BY_NAME[profile], saves=False)
    task = dataclasses.replace(
        corpus.tasks()[0], description="quorum lease", files=("x/TileCache.kt",), always_second_search=True,
    )
    checkout = box.ensure_checkout(task.repo)
    install(box, agent, checkout)
    transcript = Transcript()
    state = Agent(agent, box, task, checkout, transcript).run()

    searches = [s for s in transcript.steps if s.phase == "search"]
    reads = [s for s in transcript.steps if s.phase == "load"]
    found = [set(policy.read_search(s.text).order) for s in searches]
    assert state.mode == mode and len(searches) == 2 and all(s.ok for s in [*searches, *reads])
    assert found[0] & found[1] == {"20260102-pool-two"}
    assert len(reads) == 5
    assert all("## Cold-start primer" in s.text and "## Decision Log" in s.text for s in reads)
    loaded = list(dict.fromkeys(s.source for s in reads))
    assert set(loaded[:4]) == {*first, "20260103-tile-one", "20260104-tile-two"}
    assert loaded[4:] == ["20260105-far-one"]


@pytest.mark.parametrize("profile", ["shell-claude", "mcp-shell", "mcp-read-only"])
@pytest.mark.parametrize(
    ("description", "always_second", "results"),
    [("quorum lease", False, ["hit"]), ("absent wording", False, ["miss", "hit"]), ("quorum lease", True, ["hit", "hit"])],
    ids=["useful-first", "miss-then-useful", "second-search-variant"],
)
def test_every_search_tool_call_of_a_run_fits_the_two_search_budget(
    tmp_path, profile, description, always_second, results,
):
    box = Sandbox.create(tmp_path / "box")
    _pool_doc(box.sessions, "20260101-pool-one", "quorum lease")
    _pool_doc(box.sessions, "20260102-tile-one", "TileCache eviction")
    box.setup_engmem("store", "set", str(box.store))
    agent = dataclasses.replace(BY_NAME[profile], saves=False)
    task = dataclasses.replace(
        corpus.tasks()[0], description=description, files=("x/TileCache.kt",), always_second_search=always_second,
    )
    checkout = box.ensure_checkout(task.repo)
    install(box, agent, checkout)
    transcript = Transcript()
    Agent(agent, box, task, checkout, transcript).run()

    rows = [json.loads(line) for line in (box.store / "telemetry.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(row["result"], row.get("role")) for row in rows] == [(result, None) for result in results]
    assert any(s.phase == "load" for s in transcript.steps) is not agent.read_only


@pytest.mark.parametrize("channel", ["cli", "mcp"])
def test_the_cap_is_the_agents_rule_and_engmem_serves_and_costs_a_sixth_read(tmp_path, channel):
    box = Sandbox.create(tmp_path / "box")
    ids = [f"2026010{i}-pool" for i in range(1, 7)]
    for doc_id in ids:
        _pool_doc(box.sessions, doc_id, "quorum lease")
    _doc(box.sessions, "20260201-task", "the session that reads")
    box.setup_engmem("store", "set", str(box.store))
    if channel == "cli":
        served = [
            box.engmem("read", doc_id, "--role", "primer", "--session", "20260201-task").returncode == 0
            for doc_id in ids
        ]
    else:
        with McpSession([str(ENGMEM_BIN), "mcp"], box.env, box.root) as session:
            served = [
                not session.tool("engmem_read", {"id": i, "role": "primer", "session_id": "20260201-task"})[1]
                for i in ids
            ]
    assert served == [True] * 6
    assert "document reads: 6 " in box.setup_engmem("cost", "summary", "--session", "20260201-task").stdout
