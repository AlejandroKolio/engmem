import pytest

from support import rpc
from support.docs import write_file

from engmem.cli import main


def _note(store, name, repo, aliases):
    return write_file(
        store / "sessions", f"{name}.md",
        f"---\nid: {name}\ntitle: Clock alignment\nstatus: active\nrepos: [{repo}]\n"
        f"aliases: {aliases}\n---\n\n## Decision Log\n\nCalibrate the beacon at dawn.\n",
    )


@pytest.fixture
def catalog(store):
    for name, repo in [("signal-one", "North"), ("signal-two", "South")]:
        _note(store, name, repo, "[синхронизация часов, CLK]")
    return store


@pytest.mark.parametrize("role", [False, True])
def test_alias_search_cli_and_mcp_respect_scope_and_exact(catalog, capsys, role):
    query = "СИНХРОНИЗАЦИЯ   часов"
    tool = "engmem_search_by_role" if role else "engmem_search"
    options = ["--role", "decisions"] if role else []
    args = {"query": query, "repo": "north"}
    if role:
        args["role"] = "decisions"
    for exact in (False, True):
        flags = ["--exact"] if exact else []
        assert main(["search", query, "--store", str(catalog), "--repo", "north",
                     *options, *flags]) == 0
        cli = capsys.readouterr().out
        result, error = rpc.call(catalog, name=tool, arguments={**args, "exact": exact})
        assert not error
        for output in (cli, rpc.text(result)):
            assert "signal-two" not in output
            assert ("signal-one" in output) == (not exact)
            if not exact:
                expected = "Calibrate the beacon" if role else "aliases=синхронизация,часов"
                assert expected in output


def test_changing_only_aliases_refreshes_live_mcp(store):
    _note(store, "signal-one", "north", "[CLK]")
    client = rpc.McpClient(store)
    try:
        def search(query):
            result = client.tool_call("engmem_search", {"query": query})
            assert not result.get("isError")
            return rpc.text(result)

        assert "signal-one" in search("CLK")
        _note(store, "signal-one", "north", "[SYNC]")
        assert "signal-one" not in search("CLK")
        assert "signal-one" in search("SYNC")
    finally:
        client.close()


@pytest.mark.parametrize("aliases", ["[false, 31, {}, SYNC]", "{bad: value}"])
def test_malformed_aliases_warn_and_keep_searchable_content(store, capsys, aliases):
    _note(store, "signal-one", "north", aliases)
    for query in ("Clock", "SYNC", "false", "31"):
        assert main(["search", query, "--store", str(store)]) == 0
        out, err = capsys.readouterr()
        assert "aliases" in err
        expected = query == "Clock" or (query == "SYNC" and "SYNC" in aliases)
        assert ("signal-one" in out) == expected


@pytest.mark.parametrize("role", [False, True])
def test_shared_alias_is_marked_on_both_surfaces(store, capsys, role):
    for name in ("signal-one", "signal-two"):
        _note(store, name, "North", "[CLK]")
    options = ["--role", "decisions"] if role else []
    assert main(["search", "CLK", "--repo", "North", "--store", str(store), *options]) == 0
    cli = capsys.readouterr().out
    tool = "engmem_search_by_role" if role else "engmem_search"
    args = {"query": "CLK", "repo": "North"}
    if role:
        args["role"] = "decisions"
    result, error = rpc.call(store, name=tool, arguments=args)
    assert not error
    for output in (cli, rpc.text(result)):
        assert output.count("[ambiguous]") == 2
