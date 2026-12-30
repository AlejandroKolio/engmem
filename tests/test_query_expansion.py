"""Contract for the agent's optional second call. The test supplies the rewrite."""

import pytest

from support import rpc, templates
from support.docs import write_file

from engmem.cli import main
from engmem.settings import Mode
from engmem.template_render import render


@pytest.mark.parametrize("mode", [Mode.DAILY, Mode.RESEARCH])
@pytest.mark.parametrize("mcp", [True, False])
def test_one_budget_and_one_query_change_across_entry_points(mode, mcp):
    prompt = render(templates.source("engmem.start.md"), mode=mode, mcp=mcp)
    text = " ".join(prompt.split())
    for clause in (
        "first successful non-exact search",
        "language of the notes",
        "expand an abbreviation",
        "Keep identifiers verbatim",
        "change only the query",
        "same store, scope and role",
        "including trigger and MCP calls",
        "No retry on errors",
        "Deduplicate by document ID",
    ):
        assert clause in text
    assert "for that one search" not in text


@pytest.mark.parametrize("mcp", [True, False])
@pytest.mark.parametrize("session", [None, "signal-task"])
def test_two_queries_keep_scope_and_attribution_without_external_translation(store, capsys, mcp, session):
    for name, repo in [("signal-one", "north"), ("signal-two", "south")]:
        write_file(
            store / "sessions", f"{name}.md",
            f"---\nid: {name}\ntitle: Duplicate notification prevention\n"
            f"status: active\nrepos: [{repo}]\n---\n\n## Decision Log\n\nReuse the delivery key.\n",
        )

    def search(query):
        if mcp:
            args = {"query": query, "repo": "north", "role": "decisions"}
            if session:
                args["session_id"] = session
            result, error = rpc.call(store, name="engmem_search_by_role", arguments=args)
            assert not error
            return rpc.text(result)
        flags = ["--session", session] if session else []
        assert main(["search", query, "--store", str(store), "--repo", "north",
                     "--role", "decisions", *flags]) == 0
        return capsys.readouterr().out

    original = "как не отправить оповещение дважды"
    rewrite = "duplicate notification prevention"
    assert "prior context: none found" in search(original)
    assert len(rpc.telemetry_lines(store)) == 1
    second = search(rewrite)
    assert "Reuse the delivery key" in second and "signal-two" not in second
    rows = rpc.telemetry_lines(store)
    log = (store / "telemetry.jsonl").read_text(encoding="utf-8")
    assert not [word for word in (original, "duplicate notification") if word in log]
    assert [r["result"] for r in rows] == ["miss", "hit"]
    for row in rows:
        assert row["session_id"] == session and row["role"] == "decisions"
        assert row["scope"] == {"repos": ["north"], "n_searched": 1}
