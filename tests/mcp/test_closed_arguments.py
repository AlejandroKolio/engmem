import pytest

from engmem.mcp_tools import tools_list
from support import rpc


@pytest.mark.parametrize("tool", tools_list()["tools"], ids=lambda t: t["name"])
def test_unknown_argument_rejected_before_dispatch(tmp_path, tool):
    name = tool["name"]
    schema = tool["inputSchema"]
    args = dict.fromkeys(schema["required"], "example")
    if "role" in args:
        args["role"] = "decisions"
    key = "strictRepo" if "query" in args else "rolle"
    args[key] = "private-value"
    for read_only in ([False, True] if "query" in args else [False]):
        request = rpc.tools_call_msg(1, name=name, arguments=args)
        _, frames, _ = rpc.run(tmp_path, request, read_only=read_only)
        error = frames[0]["error"]
        assert error["code"] == -32602
        assert key in error["message"]
        assert "private-value" not in error["message"]
        assert not list(tmp_path.iterdir())
    assert schema["additionalProperties"] is False


def test_long_unknown_argument_does_not_amplify_response(tmp_path):
    request = rpc.tools_call_msg(1, arguments={"query": "example", "unexpected" * 5000: False})
    _, frames, _ = rpc.run(tmp_path, request)
    assert frames[0]["error"]["code"] == -32602
    assert len(frames[0]["error"]["message"]) < 200
