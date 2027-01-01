"""`engmem mcp --read-only`: the server a remote client such as ChatGPT reaches through a bridge."""

from __future__ import annotations

import pytest

from support import rpc
from support.docs import ACTIVE_CONTENT, DRAFT_CONTENT, write_file

from engmem.mcp_server import INVALID_PARAMS

SEARCH_TOOLS = ["engmem_search", "engmem_search_by_role"]
WRITE_CALLS = [
    pytest.param(
        "engmem_create_draft", {"id": "20260102-new", "content": DRAFT_CONTENT}, id="create_draft"
    ),
    pytest.param(
        "engmem_complete_draft",
        {"id": "20260101-widget-cache", "content": ACTIVE_CONTENT},
        id="complete_draft",
    ),
    pytest.param(
        "engmem_mark_superseded",
        {"id": "20260101-widget-cache", "superseded_by": "20260102-new"},
        id="mark_superseded",
    ),
    pytest.param(
        "engmem_record_feedback",
        {"session_id": "20260101-widget-cache", "doc_id": "20260102-new", "assessment": "helped"},
        id="record_feedback",
    ),
    pytest.param("engmem_read", {"id": "20260101-widget-cache"}, id="read"),
    pytest.param(
        "engmem_record_baseline",
        {"session_id": "20260101-widget-cache", "tokens": 100},
        id="record_baseline",
    ),
]


@pytest.fixture
def store(tmp_path):
    sessions = tmp_path / "store" / "sessions"
    sessions.mkdir(parents=True)
    write_file(sessions, "20260101-widget-cache.md", ACTIVE_CONTENT)
    return tmp_path / "store"


def _snapshot(store):
    return {p.name: p.read_bytes() for p in (store / "sessions").iterdir()}


def test_read_only_lists_only_the_search_tools(store):
    _, responses, _ = rpc.run(store, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, read_only=True)

    assert [tool["name"] for tool in responses[0]["result"]["tools"]] == SEARCH_TOOLS


def test_the_default_server_still_lists_the_write_tools(store):
    _, responses, _ = rpc.run(store, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})

    names = [tool["name"] for tool in responses[0]["result"]["tools"]]
    assert "engmem_runtime_info" in names
    assert len(names) == len(SEARCH_TOOLS) + len(WRITE_CALLS) + 1


@pytest.mark.parametrize(("name", "arguments"), WRITE_CALLS)
def test_read_only_refuses_every_write_tool_and_leaves_the_store_alone(store, name, arguments):
    before = _snapshot(store)

    _, responses, _ = rpc.run(store, rpc.tools_call_msg(1, name=name, arguments=arguments), read_only=True)

    error = responses[0]["error"]
    assert error["code"] == INVALID_PARAMS
    assert "--read-only" in error["message"]
    assert _snapshot(store) == before


def test_read_only_still_searches(store):
    _, responses, _ = rpc.run(
        store,
        rpc.tools_call_msg(1, name="engmem_search", arguments={"query": "WidgetCache"}),
        read_only=True,
    )

    result = responses[0]["result"]
    assert not result.get("isError")
    assert "20260101-widget-cache" in rpc.text(result)


def test_read_only_keeps_the_missing_name_diagnosis(store):
    _, responses, _ = rpc.run(
        store, {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {}}, read_only=True
    )

    assert "missing required 'name'" in responses[0]["error"]["message"]


def test_the_read_only_help_says_it_does_not_limit_who_reads(capsys):
    """US-19, AC-19.4: the flag offered for a reachable server is not offered as privacy."""
    from engmem.cli import main

    with pytest.raises(SystemExit):
        main(["mcp", "--help"])

    help_text = " ".join(capsys.readouterr().out.split())
    assert "refuses writes, does not limit who reads" in help_text


def test_q04_read_only_prompts_match_available_tools(store):
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "prompts/list"},
        rpc.prompts_get_msg(2, name="engmem-save"),
        rpc.prompts_get_msg(3, name="engmem-save-quick"),
        rpc.prompts_get_msg(4, name="engmem", arguments={"task_description": "OrderBook"}),
    ]
    _, frames, _ = rpc.run(store, *messages, read_only=True)
    assert [p["name"] for p in frames[0]["result"]["prompts"]] == ["engmem"]
    assert all(f["error"]["code"] == INVALID_PARAMS for f in frames[1:3])
    body = frames[3]["result"]["messages"][0]["content"]["text"]
    assert "OrderBook" in body and "engmem_search_by_role" in body
    assert "engmem_create_draft" not in body and "engmem_read" not in body
    _, full, _ = rpc.run(store, messages[0])
    assert len(full[0]["result"]["prompts"]) == 3


def _rule(store, name, doc_id, text, *, status="active", repo="orders", extra=""):
    write_file(store / "sessions", f"{name}.md", (
        f"---\nid: {doc_id}\ntitle: {name} title\nstatus: {status}\n{extra}"
        f"entities: [RetryRule]\nrepos: [{repo}]\n---\n\n## Decision Log\n\n{text}\n"
    ))


def _read_only_search(store, query, *, read_only=True, **arguments):
    _, responses, _ = rpc.run(
        store,
        rpc.tools_call_msg(1, name="engmem_search", arguments={"query": query, **arguments}),
        read_only=read_only,
    )
    return rpc.result_text(responses)


def _redirect_to_shared_id(store, *statuses):
    _rule(store, "old-rule", "old-rule", "LedgerWriter appends.", status="superseded",
          extra="superseded_by: new-rule\n")
    for number, status in enumerate(statuses):
        _rule(store, f"{status}-copy-{number}", "new-rule", f"Private text {number}.", status=status)


@pytest.mark.parametrize("query", ["LedgerWriter", "RetryRule"])
def test_read_only_redirect_to_conflicting_drafts_does_not_name_them(store, query):
    _redirect_to_shared_id(store, "draft", "draft")

    out = _read_only_search(store, query)
    assert "old-rule: superseded by new-rule" in out
    assert "conflict:" not in out and "draft-copy" not in out and "Private text" not in out

    full = _read_only_search(store, query, read_only=False)
    assert "draft-copy-0.md, draft-copy-1.md" in full


@pytest.mark.parametrize("query", ["LedgerWriter", "RetryRule"])
@pytest.mark.parametrize("visible", ["active", "superseded"])
def test_read_only_conflict_names_only_the_published_copies(store, query, visible):
    _redirect_to_shared_id(store, "draft", visible)

    out = _read_only_search(store, query)
    line, = [line for line in out.splitlines() if line.startswith("conflict:")]
    assert f"new-rule ({visible}-copy-1.md, and an unpublished copy)" in line
    assert "draft-copy" not in out and "Private text" not in out


def test_read_only_still_names_every_published_copy_of_a_conflict(store):
    _redirect_to_shared_id(store, "active", "superseded")

    assert "(active-copy-0.md, superseded-copy-1.md)" in _read_only_search(store, "LedgerWriter")


def test_read_only_strict_conflict_hides_drafts_and_other_repositories(store):
    _rule(store, "own-copy", "new-rule", "One.")
    _rule(store, "own-draft", "new-rule", "Two.", status="draft")
    _rule(store, "far-copy", "new-rule", "Three.", repo="billing")
    _rule(store, "far-draft", "new-rule", "Four.", status="draft", repo="billing")

    out = _read_only_search(store, "RetryRule", repo="orders", strict_repo=True)
    assert "(own-copy.md, and an unpublished copy, and a copy outside this scope)" in out
    assert "own-draft" not in out and "far-" not in out


DRAFT_NAMES = ("draft-copy", "private-draft", "another-secret", "Private text")


def _read_only_streams(store, capsys, query="LedgerWriter", **arguments):
    """The client's text and the server's stderr, neither of which may name a draft copy."""
    capsys.readouterr()
    text = _read_only_search(store, query, **arguments)
    err = capsys.readouterr().err
    assert not any(name in text + err for name in DRAFT_NAMES), (text, err)
    return text, err


def test_read_only_diagnostics_count_conflicting_drafts_without_naming_them(store, capsys):
    _redirect_to_shared_id(store, "draft", "draft")

    _, err = _read_only_streams(store, capsys)
    assert "engmem-mcp: duplicate id in 2 unpublished copies\n" in err
    assert "new-rule" not in err

    _read_only_search(store, "LedgerWriter", read_only=False)
    assert "draft-copy-0.md and draft-copy-1.md" in capsys.readouterr().err


@pytest.mark.parametrize(("drafts", "hidden"), [
    (1, "an unpublished copy"), (2, "2 unpublished copies"),
])
def test_read_only_diagnostics_name_the_published_side_of_a_conflict(
    store, capsys, drafts, hidden
):
    _redirect_to_shared_id(store, *["draft"] * drafts, "active")

    text, err = _read_only_streams(store, capsys)
    assert f"duplicate id 'new-rule' in active-copy-{drafts}.md and {hidden}\n" in err
    assert f"active-copy-{drafts}.md" in text


def test_read_only_diagnostics_do_not_name_identical_drafts(store, capsys):
    for name in ("another-secret", "private-draft"):
        write_file(store / "sessions", f"{name}.md",
                   "---\nid: hidden-rule\nstatus: draft\nmode: daily\n---\n\nPrivate text.\n")
    for name in ("zz-first", "zz-second"):
        write_file(store / "sessions", f"{name}.md", f"---\nid: {name}\n---\n\nLedgerWriter.\n")

    for scope in ({}, {"repo": "orders", "strict_repo": True}):
        _, err = _read_only_streams(store, capsys, **scope)
        assert "hidden-rule" not in err
    _, err = _read_only_streams(store, capsys)
    assert "engmem-mcp: duplicate id in 2 identical unpublished copies\n" in err
    assert "engmem-mcp: entities is empty in 3 files (e.g. an unpublished draft)" in err


def test_read_only_diagnostics_hide_identical_drafts_in_their_strict_scope(store, capsys):
    for name in ("another-secret", "private-draft"):
        _rule(store, name, "hidden-rule", "Private text.", status="draft")
    text = (store / "sessions/another-secret.md").read_bytes()
    (store / "sessions/private-draft.md").write_bytes(text)

    _, err = _read_only_streams(store, capsys, repo="orders", strict_repo=True)
    assert "duplicate id in 2 identical unpublished copies" in err and "hidden-rule" not in err


def test_read_only_strict_diagnostics_stay_generic(store, capsys):
    _redirect_to_shared_id(store, "draft", "active")

    _, err = _read_only_streams(store, capsys, repo="orders", strict_repo=True)
    assert "engmem-mcp: incomplete document load\n" in err
    assert "new-rule" not in err and "active-copy" not in err


def test_read_only_diagnostics_keep_published_copies_named(store, capsys):
    _rule(store, "first", "new-rule", "One.")
    (store / "sessions/second.md").write_bytes((store / "sessions/first.md").read_bytes())

    _, err = _read_only_streams(store, capsys)
    assert "duplicate id 'new-rule' in identical copies first.md and second.md" in err


def _draft_successor(store, copies, extra=""):
    _rule(store, "legacy-rule", "legacy-rule", "LedgerWriter appends.", status="superseded",
          extra="superseded_by: next-rule\n")
    _rule(store, "private-draft", "next-rule", "Private text.", status="draft", extra=extra)
    if copies == 2:
        (store / "sessions/another-secret.md").write_bytes(
            (store / "sessions/private-draft.md").read_bytes()
        )


SCOPES = [{}, {"repo": "orders"}, {"repo": "orders", "strict_repo": True}]


@pytest.mark.parametrize("copies", [1, 2])
@pytest.mark.parametrize(("link", "shown"), [
    ("legacy-rule", "related: legacy-rule (superseded by next-rule, draft)"),
    ("next-rule", "related: next-rule (draft)"),
])
@pytest.mark.parametrize("exact", [False, True])
@pytest.mark.parametrize("scope", SCOPES)
def test_read_only_related_link_to_a_draft_gives_no_path(
    store, capsys, copies, link, shown, exact, scope
):
    _draft_successor(store, copies)
    _rule(store, "public-note", "public-note", "LedgerWriter.", extra=f"related: [{link}]\n")

    text, _ = _read_only_streams(store, capsys, exact=exact, **scope)
    assert shown in text.splitlines()

    full = _read_only_search(store, "LedgerWriter", read_only=False, exact=exact, **scope)
    line, = [line for line in full.splitlines() if line.startswith("related:")]
    assert line.startswith(shown[:-1] + ", ") and ("private-draft" in line or "another-secret" in line)


@pytest.mark.parametrize("copies", [1, 2])
@pytest.mark.parametrize("link", ["legacy-rule", "next-rule"])
def test_read_only_successor_block_gives_no_path_to_a_related_draft(store, capsys, copies, link):
    _draft_successor(store, copies)
    _rule(store, "old-note", "old-note", "ZuluVerdict.", status="superseded",
          extra="superseded_by: public-note\n")
    _rule(store, "public-note", "public-note", "Other.", extra=f"related: [{link}]\n")

    text, _ = _read_only_streams(store, capsys, query="ZuluVerdict")
    assert "### public-note (successor)" in text and "draft)" in text


@pytest.mark.parametrize("link", ["old-rule", "new-rule"])
def test_read_only_related_link_keeps_the_path_of_a_published_record(store, link):
    _rule(store, "old-rule", "old-rule", "Old.", status="superseded",
          extra="superseded_by: new-rule\n")
    _rule(store, "new-rule", "new-rule", "New.")
    _rule(store, "public-note", "public-note", "LedgerWriter.", extra=f"related: [{link}]\n")

    line, = [line for line in _read_only_search(store, "LedgerWriter").splitlines()
             if line.startswith("related:")]
    assert str(store / "sessions" / "new-rule.md") in line


@pytest.mark.parametrize("read_only", [False, True])
@pytest.mark.parametrize("copies", [1, 2])
@pytest.mark.parametrize("exact", [False, True])
@pytest.mark.parametrize("tool", ["engmem_search", "engmem_search_by_role"])
def test_a_redirect_stops_at_a_draft_whatever_the_draft_links_to(
    store, read_only, copies, exact, tool
):
    _draft_successor(store, copies, extra="superseded_by: hidden-reference\n")
    for name in ("file-one", "file-two"):
        _rule(store, name, "hidden-reference", f"Rule {name}.")
    arguments = {"query": "LedgerWriter", "exact": exact}
    if tool == "engmem_search_by_role":
        arguments["role"] = "decisions"

    _, responses, _ = rpc.run(
        store, rpc.tools_call_msg(1, name=tool, arguments=arguments), read_only=read_only
    )
    text = rpc.result_text(responses)
    assert "hidden-reference" not in text and "conflict:" not in text


def test_read_only_still_names_a_conflict_after_a_published_chain(store):
    _rule(store, "old-rule", "old-rule", "LedgerWriter.", status="superseded",
          extra="superseded_by: mid-rule\n")
    _rule(store, "mid-rule", "mid-rule", "Middle.", status="superseded",
          extra="superseded_by: shared-rule\n")
    for name in ("file-one", "file-two"):
        _rule(store, name, "shared-rule", f"Rule {name}.")

    assert "(file-one.md, file-two.md)" in _read_only_search(store, "LedgerWriter")


def test_read_only_diagnostics_do_not_name_a_single_draft(store, capsys):
    _draft_successor(store, 1)

    for scope in SCOPES:
        _, err = _read_only_streams(store, capsys, **scope)
        assert "engmem-mcp: an unpublished draft: document warning\n" in err
        assert "next-rule" not in err
    _read_only_search(store, "LedgerWriter", read_only=False)
    assert "private-draft.md: id 'next-rule'" in capsys.readouterr().err
