import json
import sys

import pytest

from support.home import claude_desktop_config_path

from engmem.cli import main
from engmem.mcp_clients import CODEX_MCP_BEGIN, CODEX_MCP_END, mcp_wiring
from engmem.user_files import SetupError


@pytest.fixture(params=["codex", "claude-desktop"])
def pinned_client(home, tmp_path, capsys, request):
    agent = request.param
    for name in ("personal", "work"):
        assert main(["workspace", "create", name, "--store", str(tmp_path / name)]) == 0
    assert main(["workspace", "use", "work"]) == 0
    capsys.readouterr()
    assert main(["workspace", "mcp", "personal", "--read-only"]) == 0
    entry = json.loads(capsys.readouterr().out)
    if agent == "codex":
        path = home / ".codex" / "config.toml"
        config = (
            f"{CODEX_MCP_BEGIN}\n[mcp_servers.engmem]\n"
            f"command = {json.dumps(entry['command'])}\n"
            f"args = {json.dumps(entry['args'])}\n{CODEX_MCP_END}\n"
        )
    else:
        path = claude_desktop_config_path(home)
        config = json.dumps({"mcpServers": {"engmem": entry}})
    path.parent.mkdir(parents=True)
    path.write_text(config, encoding="utf-8")
    return agent


def _assert_kept_workspace(out):
    [notice] = [line for line in out.splitlines() if line.startswith("The MCP server kept")]
    assert "--workspace" in notice and "personal" not in notice


def test_reinstall_keeps_the_workspace_name_and_refreshes_the_launcher(pinned_client, tmp_path, capsys):
    for _ in range(2):
        assert main(["install", "--agent", pinned_client]) == 0
        server = mcp_wiring(pinned_client)
        assert server.workspace == "personal"
        assert server.store == tmp_path / "personal"
        assert server.read_only
        assert server.command == sys.executable
        assert server.args[:3] == ("-m", "engmem.cli", "mcp")
        assert "--store" not in server.args
        out = capsys.readouterr().out
        assert f"CLI store={tmp_path / 'work'}" in out
        _assert_kept_workspace(out)
        assert "launches the server with --store" not in out
    assert (tmp_path / "work" / ".git").is_dir()
    assert not (tmp_path / "personal" / ".git").exists()


def test_blank_store_does_not_redirect_a_missing_workspace(pinned_client, capsys):
    assert main(["workspace", "remove", "personal"]) == 0
    capsys.readouterr()
    assert main(["install", "--agent", pinned_client, "--store", "  "]) == 0
    with pytest.raises(SetupError, match="unknown workspace 'personal'"):
        mcp_wiring(pinned_client)
    out = capsys.readouterr().out
    _assert_kept_workspace(out)


@pytest.mark.parametrize("target", ["personal", "work"])
def test_explicit_store_replaces_the_name_even_for_the_same_path(pinned_client, tmp_path, target, capsys):
    store = tmp_path / target
    assert main(["install", "--agent", pinned_client, "--store", str(store)]) == 0
    server = mcp_wiring(pinned_client)
    assert server.workspace is None
    assert server.store == store
    assert server.read_only
    assert "--workspace" not in capsys.readouterr().out


def test_reinstall_keeps_a_writable_workspace_from_an_abbreviated_option(home, tmp_path):
    assert main(["workspace", "create", "work", "--store", str(tmp_path / "work")]) == 0
    assert main(["workspace", "use", "work"]) == 0
    path = claude_desktop_config_path(home)
    path.parent.mkdir(parents=True)
    entry = {"command": "engmem", "args": ["mcp", "--wo=work"]}
    path.write_text(json.dumps({"mcpServers": {"engmem": entry}}), encoding="utf-8")

    assert main(["install", "--agent", "claude-desktop"]) == 0

    server = mcp_wiring("claude-desktop")
    assert server.workspace == "work"
    assert not server.read_only


@pytest.mark.parametrize("agent", ["codex", "claude-desktop"])
def test_reinstall_without_a_workspace_pin_refreshes_the_absolute_path(home, tmp_path, agent, capsys):
    assert main(["install", "--agent", agent, "--store", str(tmp_path / "old")]) == 0
    work = tmp_path / "work"
    assert main(["workspace", "create", "work", "--store", str(work)]) == 0
    assert main(["workspace", "use", "work"]) == 0
    capsys.readouterr()

    assert main(["install", "--agent", agent]) == 0

    server = mcp_wiring(agent)
    assert server.workspace is None
    assert server.store == work
    assert "--workspace" not in capsys.readouterr().out
