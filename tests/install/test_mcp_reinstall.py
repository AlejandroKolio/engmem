import json
import subprocess

import pytest

from support import rpc
from support.docs import DRAFT_CONTENT

from engmem.cli import main
from engmem.mcp_clients import mcp_wiring


@pytest.mark.parametrize("agent", ["codex", "claude-desktop"])
def test_reinstalled_read_only_server_still_refuses_drafts(home, tmp_path, agent):
    install = ["install", "--agent", agent, "--store"]
    assert main([*install, str(tmp_path / "original")]) == 0
    config = mcp_wiring(agent).config
    text = config.read_text(encoding="utf-8")
    config.write_text(text.replace('"mcp",', '"mcp", "--read-only",'), encoding="utf-8")
    assert mcp_wiring(agent).read_only

    target = tmp_path / "new store"
    assert main([*install, str(target)]) == 0
    server = mcp_wiring(agent)
    assert server.store == target
    listing = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    draft = rpc.tools_call_msg(
        2, name="engmem_create_draft", arguments={"id": "20260102-new", "content": DRAFT_CONTENT}
    )
    reply = subprocess.run(
        [server.command, *server.args], input=json.dumps(listing) + "\n" + json.dumps(draft) + "\n",
        capture_output=True, text=True, encoding="utf-8", check=True, timeout=30,
    )
    tools, refusal = map(json.loads, reply.stdout.splitlines())
    assert {tool["name"] for tool in tools["result"]["tools"]} == {"engmem_search", "engmem_search_by_role"}
    assert "--read-only" in refusal["error"]["message"]
    assert not list((target / "sessions").glob("*.md"))


@pytest.mark.parametrize("entry", [
    {"command": "sh", "args": ["-c", 'exec "$@" --read-only', "sh", "engmem", "mcp"]},
    {"command": "powershell.exe", "args": ["-Command", "Run-Server", "engmem", "mcp"]},
    {"command": "sh", "args": ["-c", 'exec engmem mcp "$@"', "--", "--read-only"]},
    {"command": "sh", "args": ["-c", "exec engmem mcp --read-only"]},
    ["mcp", "--read-only"],
    None,
])
def test_install_does_not_replace_an_opaque_desktop_launch(home, tmp_path, entry):
    from support.home import claude_desktop_config_path

    config = claude_desktop_config_path(home)
    config.parent.mkdir(parents=True)
    original = json.dumps({"mcpServers": {"engmem": entry}}).encode()
    config.write_bytes(original)

    assert main(["install", "--agent", "claude-desktop", "--store", str(tmp_path / "store")]) == 2

    assert config.read_bytes() == original
