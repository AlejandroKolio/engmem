import json
import sys

import pytest

from support.home import claude_desktop_config_path

from engmem import workspaces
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


@pytest.mark.parametrize("explicit", [False, True])
def test_desktop_refresh_keeps_the_client_environment_and_other_settings(home, tmp_path, explicit):
    store = tmp_path / "work"
    assert main(["workspace", "create", "work", "--store", str(store)]) == 0
    assert main(["workspace", "use", "work"]) == 0
    path = claude_desktop_config_path(home)
    path.parent.mkdir(parents=True)
    settings = {
        "env": {"XDG_CONFIG_HOME": str(home / "other"), "TOKEN": "client-secret-value"},
        "disabled": False,
    }
    entry = {"command": "engmem", "args": ["mcp", "--workspace", "personal", "--read-only"], **settings}
    path.write_text(json.dumps({"mcpServers": {"engmem": entry}}), encoding="utf-8")
    override = ["--store", str(store)] if explicit else []
    route = override or ["--workspace", "personal"]

    for _ in range(2):
        assert main(["install", "--agent", "claude-desktop", *override]) == 0
        assert json.loads(path.read_text(encoding="utf-8"))["mcpServers"]["engmem"] == {
            "command": sys.executable,
            "args": ["-m", "engmem.cli", "mcp", "--read-only", *route],
            **settings,
        }


@pytest.mark.parametrize("agent,setting", [
    ("claude-desktop", "XDG_CONFIG_HOME"),
    ("codex", "XDG_CONFIG_HOME"),
    ("codex", "env_vars"),
])
def test_workspace_with_client_environment_is_unverified(
    home, tmp_path, monkeypatch, capsys, agent, setting
):
    store = tmp_path / "personal"
    assert main(["workspace", "create", "personal", "--store", str(store)]) == 0
    assert main(["workspace", "use", "personal"]) == 0
    client = tmp_path / "client-secret-value"
    args = ["-m", "engmem.cli", "mcp", "--read-only", "--workspace", "personal"]
    if agent == "codex":
        path = home / ".codex" / "config.toml"
        env = (
            'env_vars = ["HOME"]' if setting == "env_vars"
            else f"env = {{ XDG_CONFIG_HOME = {json.dumps(str(client))} }}"
        )
        config = (
            f"[mcp_servers.engmem]\ncommand = {json.dumps(sys.executable)}\n"
            f"args = {json.dumps(args)}\n{env}\n"
        )
    else:
        path = claude_desktop_config_path(home)
        entry = {"command": sys.executable, "args": args, "env": {setting: str(client)}}
        config = json.dumps({"mcpServers": {"engmem": entry}})
    path.parent.mkdir(parents=True)
    path.write_text(config, encoding="utf-8")
    capsys.readouterr()
    load = workspaces._load

    def load_shell_registry(path):
        assert not path.is_relative_to(client)
        return load(path)

    monkeypatch.setattr(workspaces, "_load", load_shell_registry)
    lookups, logs = [], []
    monkeypatch.setattr("engmem.workspace_cli.named_store", lambda name: lookups.append(name) or store)
    monkeypatch.setattr("engmem.doctor._newest_mcp_row", lambda *args: logs.append(args))

    assert main(["store", "show"]) == 0
    show = capsys.readouterr().out
    main(["doctor", "--agent", agent])
    doctor = capsys.readouterr().out

    [line] = [row for row in show.splitlines() if f"{agent}:" in row]
    [entry] = [row for row in doctor.splitlines() if "mcp entry:" in row]
    for row in (line, entry):
        assert "unverified" in row and "--workspace personal" in row and "--read-only" in row
        assert "environment" in row and "check" in row.lower()
        assert "matches" not in row and "mismatch" not in row and str(store) not in row
    assert "client-secret-value" not in show + doctor
    assert "unverified: mcp runtime:" in doctor and "No runtime logs were read" in doctor
    assert not lookups and not logs


@pytest.mark.parametrize("key", [
    "HOME", "XDG_CONFIG_HOME", "APPDATA", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "Home", "TOKEN",
])
def test_registry_environment_only_affects_workspace_resolution(home, tmp_path, key):
    store = tmp_path / "work"
    assert main(["workspace", "create", "work", "--store", str(store)]) == 0
    path = claude_desktop_config_path(home)
    path.parent.mkdir(parents=True)
    affected = key != "TOKEN" and (key != "Home" or sys.platform == "win32")
    for route, expected in [
        (["--workspace", "work"], None if affected else store),
        (["--store", str(store)], store),
    ]:
        entry = {"command": "engmem", "args": ["mcp", *route], "env": {key: "client-secret-value"}}
        path.write_text(json.dumps({"mcpServers": {"engmem": entry}}), encoding="utf-8")
        assert mcp_wiring("claude-desktop").store == expected


@pytest.mark.parametrize("name,error", [
    ("", "a workspace name is required"),
    ("  ", "a workspace name is required"),
    ("work\nspoofed", "invalid workspace name"),
    ("../other", "invalid workspace name"),
])
def test_client_environment_does_not_hide_invalid_workspace_names(home, name, error):
    path = claude_desktop_config_path(home)
    path.parent.mkdir(parents=True)
    entry = {"command": "engmem", "args": ["mcp", "--workspace", name], "env": {"HOME": "other"}}
    path.write_text(json.dumps({"mcpServers": {"engmem": entry}}), encoding="utf-8")
    with pytest.raises(SetupError, match=error):
        mcp_wiring("claude-desktop")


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


@pytest.mark.parametrize("ro", [True, False])
def test_workspace_entry_runs_without_path_and_ignores_cwd(home, tmp_path, capsys, ro):
    import os
    import subprocess

    for name in ("personal", "work"):
        assert main(["workspace", "create", name, "--store", str(tmp_path / name)]) == 0
    assert main(["workspace", "use", "work"]) == 0
    capsys.readouterr()
    assert main(["workspace", "mcp", "personal", *(["--read-only"] if ro else [])]) == 0
    entry = json.loads(capsys.readouterr().out)
    assert entry["command"] == sys.executable
    assert ("--read-only" in entry["args"]) is ro
    (tmp_path / "personal/sessions/only-personal.md").write_text(
        "# Personal\n\nPersonalBeacon\n", encoding="utf-8"
    )
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": "engmem_search", "arguments": {"query": "PersonalBeacon"}}}
    result = subprocess.run(
        [entry["command"], *entry["args"]], cwd=tmp_path / "work", env={**os.environ, "PATH": ""},
        input=json.dumps(message) + "\n", text=True, capture_output=True, check=True, timeout=15,
    )
    assert "only-personal" in result.stdout, result
