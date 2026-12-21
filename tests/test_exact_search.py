import pytest

from support import rpc
from support.docs import write_file

from engmem.cli import main


@pytest.fixture
def catalog(store):
    for name, title, repo in [
        ("signal-one", "Beacon Delay", "north"),
        ("signal-two", "Delay for Beacon", "north"),
        ("signal-three", "Beacon Delay", "south"),
    ]:
        write_file(
            store / "sessions", f"{name}.md",
            f"---\nid: {name}\ntitle: {title}\nstatus: active\nrepos: [{repo}]\n"
            f"---\n\n## Decision Log\n\nUse the calibrated clock for {name}.\n",
        )
    return store


def test_cli_exact_filters_before_role_projection(catalog, capsys):
    assert main(["search", "Ｂeacon   DELAY", "--exact", "--repo", "north",
                 "--role", "decisions", "--store", str(catalog)]) == 0
    out = capsys.readouterr().out
    assert "calibrated clock for signal-one" in out
    assert "signal-two" not in out and "signal-three" not in out
    assert rpc.telemetry_lines(catalog)[0]["exact"] is True


@pytest.fixture(params=["engmem_search", "engmem_search_by_role"])
def tool(request):
    return request.param, ({"role": "decisions"} if request.param.endswith("_by_role") else {})


def test_mcp_lists_optional_exact_boolean(store, tool):
    name, _ = tool
    _, frames, _ = rpc.run(store, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    tools = frames[0]["result"]["tools"]
    schema = next(t["inputSchema"] for t in tools if t["name"] == name)
    assert schema["properties"]["exact"]["type"] == "boolean"
    assert "exact" not in schema["required"]


def test_mcp_exact_is_opt_in_and_respects_scope(catalog, tool):
    name, role = tool
    args = {"query": "beacon delay", "repo": "north", **role}
    outputs = []
    for option in ({}, {"exact": False}, {"exact": True}):
        result, error = rpc.call(catalog, name=name, arguments={**args, **option})
        assert not error, rpc.text(result)
        outputs.append(rpc.text(result))
    plain, disabled, exact = outputs
    assert plain == disabled
    assert "signal-two" in plain and "signal-two" not in exact
    assert "signal-one" in exact and "signal-three" not in exact
    first, second, third = rpc.telemetry_lines(catalog)
    assert "exact" not in first and "exact" not in second
    assert third["exact"] is True


@pytest.mark.parametrize("value", [None, "false", 1, 0, [], {}])
def test_mcp_exact_refuses_non_booleans(store, tool, value):
    name, role = tool
    args = {"query": "beacon", "exact": value, **role}
    _, frames, _ = rpc.run(store, rpc.tools_call_msg(1, name=name, arguments=args))
    assert frames[0]["error"]["code"] == rpc.INVALID_PARAMS
    assert not rpc.telemetry_lines(store)


@pytest.mark.parametrize("query", [" \t", "___", "!!!", "\u0301"])
def test_query_without_letters_or_numbers_is_refused_before_logging(store, capsys, query):
    assert main(["search", query, "--exact", "--store", str(store)]) == 2
    assert "error:" in capsys.readouterr().out
    msg = rpc.tools_call_msg(1, arguments={"query": query, "exact": True})
    _, frames, _ = rpc.run(store, msg)
    assert frames[0]["error"]["code"] == rpc.INVALID_PARAMS
    assert not rpc.telemetry_lines(store)


def test_exact_query_accepts_normalized_number_and_escapes_control_characters(store, capsys):
    write_file(store / "sessions", "light-plan.md",
               '---\nid: light-plan\nstatus: active\ntitle: "7\\x1b[2J"\n---\n\nExample.\n')
    assert main(["search", "⑦\x1b[2J", "--exact", "--store", str(store)]) == 0
    out = capsys.readouterr().out
    assert "### light-plan " in out and "\x1b" not in out


def test_exact_accepts_a_number_without_letters(store, capsys):
    write_file(store / "sessions", "light-plan.md",
               "---\nid: light-plan\nstatus: active\ntitle: Frame 7\n---\n\nExample.\n")
    assert main(["search", "⑦", "--exact", "--store", str(store)]) == 0
    assert "### light-plan " in capsys.readouterr().out
