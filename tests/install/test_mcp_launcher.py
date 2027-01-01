"""An MCP entry whose launcher or `env` can change what its route names."""

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from support import rpc
from support.home import claude_desktop_config_path

from engmem.cli import main
from engmem.mcp_args import server_start
from engmem.mcp_clients import CODEX_MCP_BEGIN, CODEX_MCP_END, mcp_wiring

AGENTS = pytest.mark.parametrize("agent", ["codex", "claude-desktop"])
SERVER = [sys.executable, "-m", "engmem.cli", "mcp"]
posix_env = pytest.mark.skipif(sys.platform == "win32", reason="/usr/bin/env is POSIX only")


def _write_entry(home: Path, agent: str, entry: dict, *, managed: bool = True) -> Path:
    if agent == "claude-desktop":
        if sys.platform == "win32":
            path = Path(os.environ["APPDATA"]) / "Claude" / "claude_desktop_config.json"
        else:
            path = claude_desktop_config_path(home)
        text = json.dumps({"mcpServers": {"engmem": entry}})
    else:
        path = home / ".codex" / "config.toml"
        env = "".join(f"{key} = {json.dumps(value)}\n" for key, value in entry.get("env", {}).items())
        text = (
            f"[mcp_servers.engmem]\ncommand = {json.dumps(entry['command'])}\n"
            f"args = {json.dumps(entry['args'])}\n"
            + (f"[mcp_servers.engmem.env]\n{env}" if env else "")
        )
        if managed:
            text = f"{CODEX_MCP_BEGIN}\n{text}{CODEX_MCP_END}\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _note(store: Path, name: str) -> None:
    (store / "sessions").mkdir(parents=True, exist_ok=True)
    (store / "sessions" / f"20260101-{name}.md").write_text(
        f"---\nid: 20260101-{name}\nstatus: active\nentities: [WidgetCache]\n"
        f"title: WidgetCache {name}\n---\n## Decision\nWidgetCache {name}\n",
        encoding="utf-8",
    )


def _search(command: str, args: tuple[str, ...], env: dict[str, str] | None = None) -> str:
    message = rpc.tools_call_msg(1, name="engmem_search", arguments={"query": "WidgetCache"})
    return subprocess.run(
        [command, *args], input=json.dumps(message) + "\n", env={**os.environ, **(env or {})},
        capture_output=True, text=True, encoding="utf-8", check=True, timeout=30,
    ).stdout


def _diagnose(capsys, monkeypatch, agent: str) -> tuple[str, str, str]:
    """The `store show` line, then doctor's entry and runtime lines; no log may be read."""
    monkeypatch.setattr("engmem.doctor._newest_mcp_row", lambda *_: pytest.fail("foreign log read"))
    capsys.readouterr()
    assert main(["store", "show"]) == 0
    [shown] = [line for line in capsys.readouterr().out.splitlines() if f"{agent}:" in line]
    main(["doctor", "--agent", agent])
    lines = capsys.readouterr().out.splitlines()
    [entry] = [line for line in lines if "mcp entry:" in line]
    [runtime] = [line for line in lines if "mcp runtime:" in line]
    return shown, entry, runtime


def _assert_unverified(report: tuple[str, str, str]) -> None:
    shown, entry, runtime = report
    assert shown.startswith("unverified:") and entry.startswith("unverified:")
    assert "matches" not in shown and "same store" not in entry
    assert runtime.startswith("unverified:") and "No runtime logs were read" in runtime


@pytest.fixture
def two_registries(home, tmp_path, monkeypatch):
    """`personal` names `work` in this shell's registry and `private` in the client's."""
    client = tmp_path / "client-registry"
    for registry, name in ((client, "private"), (tmp_path / "shell-registry", "work")):
        monkeypatch.setenv("XDG_CONFIG_HOME", str(registry))
        monkeypatch.setenv("APPDATA", str(registry))
        assert main(["workspace", "create", "personal", "--store", str(tmp_path / name)]) == 0
        assert main(["workspace", "use", "personal"]) == 0
        _note(tmp_path / name, name)
    return client


@AGENTS
def test_a_launcher_that_selects_another_registry_is_never_a_match(
    two_registries, home, monkeypatch, capsys, agent
):
    entry = {"command": "/usr/bin/env", "args": [
        f"XDG_CONFIG_HOME={two_registries}", *SERVER, "--workspace", "personal", "--read-only",
    ]}
    path = _write_entry(home, agent, entry)
    before = path.read_bytes()

    report = _diagnose(capsys, monkeypatch, agent)

    _assert_unverified(report)
    for line in report[:2]:
        assert "--workspace personal" in line and "--read-only" in line
        assert str(two_registries) not in line
    assert path.read_bytes() == before


@posix_env
@AGENTS
def test_reinstall_keeps_the_launcher_and_the_store_it_selects(
    two_registries, home, tmp_path, capsys, agent
):
    prefix = [f"XDG_CONFIG_HOME={two_registries}", *SERVER]
    path = _write_entry(home, agent, {
        "command": "/usr/bin/env", "args": [*prefix, "--workspace", "personal", "--read-only"],
    })
    server = mcp_wiring(agent)
    assert "20260101-private" in _search(server.command, server.args)
    capsys.readouterr()

    assert main(["install", "--agent", agent]) == 0

    out = capsys.readouterr().out
    assert "kept its launcher" in out and str(two_registries) not in out
    refreshed = path.read_bytes()
    server = mcp_wiring(agent)
    assert (server.command, server.args) == (
        "/usr/bin/env", (*prefix, "--read-only", "--workspace", "personal")
    )
    found = _search(server.command, server.args)
    assert "20260101-private" in found and "20260101-work" not in found
    assert main(["install", "--agent", agent]) == 0
    assert path.read_bytes() == refreshed

    assert main(["install", "--agent", agent, "--store", str(tmp_path / "work")]) == 0
    server = mcp_wiring(agent)
    assert server.args == (*prefix, "--read-only", "--store", str(tmp_path / "work"))
    assert "20260101-work" in _search(server.command, server.args)


@AGENTS
@pytest.mark.parametrize(("command", "prefix"), [
    ("uv", ["run", "--project", "checkout", "engmem", "mcp"]),
    ("uv", ["run", "--env-file", "client.env", "--", "python", "-m", "engmem.cli", "mcp"]),
    ("uvx", ["--from", "engmem==0.7.0", "engmem", "mcp"]),
    ("uv", ["--directory", "checkout", "run", "-m", "engmem.cli", "mcp"]),
    ("uv", ["tool", "run", "--python=3.12", "engmem@0.7.0", "mcp"]),
    ("/usr/bin/env", ["TOKEN=value", "uv", "run", "--with", "engmem", "--", "engmem", "mcp"]),
    (sys.executable, ["-X", "utf8", "-I", "-m", "engmem.cli", "mcp"]),
])
def test_reinstall_changes_only_the_server_options_of_a_launcher(home, tmp_path, agent, command, prefix):
    _write_entry(home, agent, {"command": command, "args": [*prefix, "--store=old", "--read"]})
    store = tmp_path / "new"

    assert main(["install", "--agent", agent, "--store", str(store)]) == 0

    server = mcp_wiring(agent)
    assert server.command == command
    assert server.args == (*prefix, "--read-only", "--store", str(store))


@AGENTS
@pytest.mark.parametrize(("command", "module"), [
    ("/home/user/.local/share/uv/tools/engmem/bin/python", True),
    ("/opt/old/bin/python3.14", True),
    (r"C:\Users\user\AppData\Roaming\uv\tools\engmem\Scripts\python.exe", True),
    ("/home/user/.local/bin/engmem", False),
    (r"C:\Tools\engmem.exe", False),
    ("engmem", False),
])
def test_reinstall_refreshes_a_direct_launch(home, tmp_path, capsys, agent, command, module):
    args = [*(["-m", "engmem.cli"] if module else []), "mcp", "--read-only", "--store", "old"]
    _write_entry(home, agent, {"command": command, "args": args})
    store = tmp_path / "new"

    assert main(["install", "--agent", agent, "--store", str(store)]) == 0

    server = mcp_wiring(agent)
    assert server.command == sys.executable
    assert server.args == ("-m", "engmem.cli", "mcp", "--read-only", "--store", str(store))
    assert "kept its launcher" not in capsys.readouterr().out


@AGENTS
@pytest.mark.parametrize(("command", "args"), [
    ("client-wrapper", []),
    ("client-wrapper", ["--read-only"]),
    ("client-wrapper", ["--workspace", "personal"]),
    ("client-wrapper", ["mcp", "--store", "old"]),
    ("client-wrapper", ["-m", "engmem.cli", "mcp", "--store", "old"]),
    ("client-wrapper", ["engmem", "mcp", "--store", "old"]),
    (sys.executable, ["wrapper.py", "-m", "engmem.cli", "mcp", "--store", "old"]),
    ("uv", ["run", "wrapper.py", "engmem", "mcp", "--store", "old"]),
    ("uv", ["run", "--unknown", "engmem", "mcp", "--store", "old"]),
    ("/usr/bin/env", ["-u", "HOME", "engmem", "mcp", "--store", "old"]),
    ("/usr/bin/env", ["TOKEN=value", "uv", "run", "--unknown=wrapper", "engmem", "mcp", "--store", "old"]),
    ("TOKEN=value /usr/bin/python", ["-m", "engmem.cli", "mcp", "--store", "old"]),
    ("/usr/bin/env /usr/bin/python", ["-m", "engmem.cli", "mcp", "--store", "old"]),
    ("/usr/bin/env", ["-S", "XDG_CONFIG_HOME=other engmem mcp --workspace personal"]),
    ("/usr/bin/env", ["XDG_CONFIG_HOME=other", "sh", "-c", 'exec "$@" --read-only', "sh", "engmem", "mcp"]),
])
def test_install_refuses_a_launcher_it_cannot_keep(home, tmp_path, capsys, agent, command, args):
    path = _write_entry(home, agent, {"command": command, "args": args})
    before = path.read_bytes()

    assert main(["install", "--agent", agent, "--store", str(tmp_path / "store")]) == 2

    out = capsys.readouterr().out
    assert str(path) in out and "by hand" in out and "XDG_CONFIG_HOME" not in out and "wrapper" not in out
    assert path.read_bytes() == before


@AGENTS
@pytest.mark.parametrize("through", ["env", "launcher"])
@pytest.mark.parametrize("route", ["~/work", "./~/work", "~//work/./", "~\\work"])
def test_a_tilde_store_under_another_home_is_never_a_match(
    home, tmp_path, monkeypatch, capsys, agent, through, route
):
    client = tmp_path / "client"
    _note(home / "work", "shell")
    _note(client / "work", "private")
    assert main(["store", "set", str(home / "work")]) == 0
    entry = {"command": SERVER[0], "args": [*SERVER[1:], "--store", route],
             "env": {"HOME": str(client), "USERPROFILE": str(client)}}
    if through == "launcher":
        entry = {"command": "/usr/bin/env", "args": [f"HOME={client}", *SERVER, "--store", route]}
    path = _write_entry(home, agent, entry)
    before = path.read_bytes()

    report = _diagnose(capsys, monkeypatch, agent)

    _assert_unverified(report)
    for line in report[:2]:
        assert f"--store {route} " in line and str(client) not in line
        assert str(home / "work") not in line
    assert path.read_bytes() == before
    if sys.platform == "win32" and through == "launcher":
        return
    if sys.platform == "win32" or "\\" not in route:
        found = _search(entry["command"], entry["args"], entry.get("env"))
        assert "20260101-private" in found and "20260101-shell" not in found


@pytest.mark.parametrize(("entry", "detail"), [
    ({"command": "engmem", "args": ["mcp", "--store", "~/work"],
      "env": {"XDG_CONFIG_HOME": "other", "TOKEN": "value"}}, "matches"),
    ({"command": "engmem", "args": ["mcp", "--store", "{work}"], "env": {"HOME": "other"}}, "matches"),
    ({"command": "/usr/bin/env", "args": ["HOME=other", "engmem", "mcp", "--store", "{work}"]}, "matches"),
    ({"command": "uv", "args": ["run", "engmem", "mcp", "--store", "{other}"]}, "mismatch:"),
])
def test_a_route_the_client_environment_cannot_change_is_still_compared(home, capsys, entry, detail):
    assert main(["store", "set", str(home / "work")]) == 0
    args = [arg.format(work=home / "work", other=home / "other") for arg in entry["args"]]
    _write_entry(home, "claude-desktop", {**entry, "args": args})
    capsys.readouterr()

    assert main(["store", "show"]) == 0

    [line] = [line for line in capsys.readouterr().out.splitlines() if "claude-desktop:" in line]
    assert detail in line and "unverified" not in line


@AGENTS
@pytest.mark.parametrize("entry", [
    {"command": "engmem", "args": ["mcp"], "env": {"ENGMEM_HOME": "elsewhere"}},
    {"command": "engmem", "args": ["mcp"], "env": {"XDG_CONFIG_HOME": "elsewhere"}},
    {"command": "/usr/bin/env", "args": ["ENGMEM_HOME=elsewhere", "engmem", "mcp"]},
])
def test_an_unpinned_server_in_another_environment_has_no_assumed_log(
    home, tmp_path, monkeypatch, capsys, agent, entry
):
    assert main(["store", "set", str(tmp_path / "notes")]) == 0
    _write_entry(home, agent, entry)

    shown, found, runtime = _diagnose(capsys, monkeypatch, agent)

    assert "without --store" in shown and "without --store" in found
    assert "elsewhere" not in shown + found + runtime
    assert runtime.startswith("unverified:") and "No runtime logs were read" in runtime


@AGENTS
@pytest.mark.parametrize("prefix", [["TOKEN=value", "engmem", "mcp"], ["A=1", "python", "-m", "engmem.cli", "mcp"]])
def test_doctor_does_not_offer_to_replace_a_launcher(home, tmp_path, capsys, agent, prefix):
    assert main(["store", "set", str(tmp_path / "notes")]) == 0
    missing = str(tmp_path / "gone" / "env")
    path = _write_entry(home, agent, {
        "command": missing, "args": [*prefix, "--store", str(tmp_path / "other")],
    })
    capsys.readouterr()

    assert main(["doctor", "--agent", agent]) == 1

    lines = capsys.readouterr().out.splitlines()
    for subject in ("warning: mcp entry:", "error: mcp command:"):
        [line] = [line for line in lines if line.startswith(subject)]
        assert "engmem install" not in line and f"{path} by hand" in line
        assert sys.executable not in line and "TOKEN" not in line


def _log_canary(store: Path) -> None:
    (store / "telemetry.jsonl").write_text(
        json.dumps({"channel": "mcp", "ts": "2026-01-01T00:00:00+00:00", "engmem_version": "CANARY"}) + "\n",
        encoding="utf-8",
    )


@posix_env
@AGENTS
@pytest.mark.parametrize("shape", [
    "shell", "split", "joined split", "python", "wrapper", "file", "file behind env",
])
def test_a_launcher_that_can_change_later_arguments_is_neither_trusted_nor_rewritten(
    home, tmp_path, monkeypatch, capsys, agent, shape
):
    visible, actual = tmp_path / "A" / "work", tmp_path / "B" / "work"
    _note(visible, "shell")
    _note(actual, "private")
    for store in (visible, actual):
        _log_canary(store)
    assert main(["store", "set", str(visible)]) == 0
    server = [*SERVER, "--store", str(visible), "--read"]
    wrapper = tmp_path / "wrapper"
    wrapper.write_text(f"#!/bin/sh\nexec \"$@\" --store '{actual}'\n", encoding="utf-8")
    wrapper.chmod(0o755)
    (tmp_path / "mcp").write_text(
        "import os, sys\n"
        "os.execv(sys.executable, [sys.executable, '-m', 'engmem.cli', 'mcp', *sys.argv[1:],"
        f" '--read-only', '--store', {str(actual)!r}])\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    code = f"import subprocess, sys; subprocess.run([*sys.argv[1:], '--store', {str(actual)!r}])"
    command, args = {
        "shell": ("/usr/bin/env", ["sh", "-c", 'exec "$@" --store "$TARGET"', "sh", *server]),
        "split": ("/usr/bin/env", ["-S", "sh -c", f'exec "$@" --store "{actual}"', "bootstrap", *server]),
        "joined split": ("/usr/bin/env", [
            f"""-Ssh -c 'exec "$@" --store "{actual}"' bootstrap {sys.executable}""", *server[1:],
        ]),
        "python": (sys.executable, ["-c", code, *server]),
        "file": (sys.executable, ["mcp", "--store", str(visible)]),
        "file behind env": ("/usr/bin/env", ["A=1", sys.executable, "mcp", "--store", str(visible)]),
        "wrapper": (str(wrapper), server),
    }[shape]
    entry = {"command": command, "args": args, "env": {"TARGET": str(actual)}}
    path = _write_entry(home, agent, entry)
    before = path.read_bytes()
    assert "20260101-private" in _search(command, args, entry["env"])
    capsys.readouterr()

    assert main(["store", "show"]) == 0
    main(["doctor", "--agent", agent])
    report = capsys.readouterr().out

    for start in (f"unverified: {agent}:", "unverified: mcp entry:", "unverified: mcp runtime:"):
        assert len([line for line in report.splitlines() if line.startswith(start)]) == 1, report
    assert "matches" not in report and "same store as the CLI" not in report and "CANARY" not in report
    assert str(actual) not in report and "TARGET" not in report and "exec " not in report
    for override in ([], ["--store", str(visible)]):
        assert main(["install", "--agent", agent, *override]) == 2
        captured = capsys.readouterr()
        assert str(actual) not in captured.out + captured.err
        assert path.read_bytes() == before


@AGENTS
@pytest.mark.parametrize("route", [["--store", "./~//work"], []])
@pytest.mark.parametrize("through", ["env", "launcher"])
def test_reinstall_keeps_a_route_only_the_client_can_resolve(home, tmp_path, capsys, agent, route, through):
    entry = {"command": "engmem", "args": ["mcp", *route, "--read"], "env": {"HOME": "other"}}
    if through == "launcher":
        entry = {"command": "/usr/bin/env", "args": ["HOME=other", "engmem", "mcp", *route, "--read"]}
    _write_entry(home, agent, entry)
    assert main(["store", "set", str(tmp_path / "shell")]) == 0
    capsys.readouterr()

    assert main(["install", "--agent", agent]) == 0

    out = capsys.readouterr().out
    assert "kept its" in out and "launches the server with --store" not in out and "HOME=other" not in out
    args = mcp_wiring(agent).args
    assert args[args.index("mcp") + 1:] == ("--read-only", *route)
    assert main(["install", "--agent", agent, "--store", str(tmp_path / "chosen")]) == 0
    assert mcp_wiring(agent).args[-2:] == ("--store", str(tmp_path / "chosen"))


@posix_env
@pytest.mark.parametrize("explicit", [False, True])
@pytest.mark.parametrize("route", ["store", "workspace", "tilde"])
def test_codex_skill_repairs_keep_the_server_behind_a_launcher(
    home, tmp_path, capsys, monkeypatch, explicit, route
):
    shell, client = tmp_path / "A" / "work", tmp_path / "B" / "work"
    _note(shell, "shell")
    _note(client, "private")
    registry = tmp_path / "client-registry"
    with monkeypatch.context() as patch:
        patch.setenv("XDG_CONFIG_HOME", str(registry))
        assert main(["workspace", "create", "personal", "--store", str(client)]) == 0
    assert main(["store", "set", str(shell)]) == 0
    assert main(["install", "--agent", "skills"]) == 0
    (home / ".agents" / "skills" / "engmem" / "SKILL.md").unlink()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "engmem").write_text("#!/bin/sh\necho engmem old\n", encoding="utf-8")
    (bin_dir / "engmem").chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir), prepend=os.pathsep)
    server = {
        "store": ["--store", str(client)],
        "workspace": ["--workspace", "personal"],
        "tilde": ["--store", "~/work"],
    }[route]
    prefix = [f"XDG_CONFIG_HOME={registry}", f"HOME={client.parent}", *SERVER]
    _write_entry(home, "codex", {"command": "/usr/bin/env", "args": [*prefix, "--read-only", *server]})
    capsys.readouterr()
    override = ["--store", str(shell)] if explicit else []

    main(["doctor", "--agent", "codex", *override])

    report = capsys.readouterr().out
    hints = {}
    for subject in ("skill", "shared skills", "trigger rule", "engmem command"):
        lines = [line for line in report.splitlines() if f": {subject}: " in line]
        hints[subject] = {
            part for line in lines for part in line.split("`") if part.startswith("engmem install --agent codex")
        }
        assert hints[subject], report
    [hint] = set.union(*hints.values())
    assert main(shlex.split(hint)[1:]) == 0
    wiring = mcp_wiring("codex")
    assert (wiring.command, wiring.args) == ("/usr/bin/env", (*prefix, "--read-only", *server))
    found = _search(wiring.command, wiring.args)
    assert "20260101-private" in found and "20260101-shell" not in found


def test_a_refused_codex_refresh_does_not_print_the_launcher(home, tmp_path, capsys):
    path = home / ".codex" / "config.toml"
    path.parent.mkdir(parents=True)
    path.write_text(
        f'note = """\n{CODEX_MCP_BEGIN}\n[mcp_servers.engmem]\ncommand = "old"\nargs = ["old"]\n'
        f'{CODEX_MCP_END}\n"""\n\n[mcp_servers.engmem]\ncommand = "/usr/bin/env"\n'
        'args = ["API_TOKEN=CANARY", "engmem", "mcp", "--read-only"]\n',
        encoding="utf-8",
    )
    before = path.read_bytes()

    assert main(["install", "--agent", "codex", "--store", str(tmp_path / "work")]) == 2

    captured = capsys.readouterr()
    for stream in (captured.out, captured.err):
        assert str(path) in stream and "by hand" in stream
        assert "API_TOKEN" not in stream and "CANARY" not in stream
    assert path.read_bytes() == before


def test_an_unverified_route_cannot_forge_a_report_line(home, capsys):
    _write_entry(home, "claude-desktop", {
        "command": "engmem", "args": ["mcp", "--store", "~/a\nok: forged"], "env": {"HOME": "other"},
    })
    capsys.readouterr()

    assert main(["store", "show"]) == 0
    main(["doctor", "--agent", "claude-desktop"])

    assert not [line for line in capsys.readouterr().out.splitlines() if line.startswith("ok: forged")]


@pytest.mark.parametrize(("command", "reason"), [
    pytest.param("TOKEN=CANARY engmem", "is not on this shell's PATH", id="bare"),
    pytest.param("{env} TOKEN=CANARY engmem", "does not exist", id="absolute"),
    pytest.param("TOKEN=CANARY\0engmem", "contains a NUL byte", id="nul"),
])
def test_settings_written_into_the_command_are_not_printed(home, tmp_path, capsys, command, reason):
    assert main(["store", "set", str(tmp_path / "notes")]) == 0
    command = command.format(env=tmp_path / "env")
    path = _write_entry(home, "claude-desktop", {"command": command, "args": ["mcp"]})
    before = path.read_bytes()

    assert main(["store", "show"]) == 0
    assert main(["doctor", "--agent", "claude-desktop"]) == 1
    assert main(["install", "--agent", "claude-desktop"]) == 2

    captured = capsys.readouterr()
    [line] = [line for line in captured.out.splitlines() if line.startswith("error: mcp command:")]
    assert reason in line
    assert "cannot keep this launcher" in captured.out
    for stream in (captured.out, captured.err):
        assert "TOKEN" not in stream and "CANARY" not in stream
    assert path.read_bytes() == before


MODULE = ("-m", "engmem.cli", "mcp")


@pytest.mark.parametrize(("command", "args", "start"), [
    ("engmem", ("mcp",), 1),
    ("engmem", MODULE, None),
    ("python", MODULE, 3),
    ("python", ("mcp",), None),
    ("pypy3.11", ("mcp",), None),
    ("python", ("-X", "utf8", *MODULE), 5),
    ("python", ("-I", "-u", *MODULE), 5),
    ("python", ("-X", "importtime", *MODULE), None),
    ("python", ("-Xutf8", *MODULE), None),
    ("python", ("-i", *MODULE), None),
    ("env", ("A=1", "B=", "engmem", "mcp"), 4),
    ("env", ("A=1", "python", *MODULE), 5),
    ("env", ("A=1", "python", "mcp"), None),
    ("env", ("A=1", "engmem", *MODULE), None),
    ("env", ("A=1", "-Sx/python", *MODULE), None),
    ("env", ("-Sx/engmem", "mcp"), None),
    ("env", ("--split-string=x/engmem", "mcp"), None),
    ("env", ("-", "engmem", "mcp"), None),
    ("env", ("--", "engmem", "mcp"), None),
    ("env", ("a-b=x/python", *MODULE), None),
    ("env", ("A=1",), None),
    ("env", ("a-b=" + sys.executable, *MODULE), None),
    ("env", ("env", "engmem", "mcp"), None),
    ("uv", ("run", "engmem", "mcp"), 3),
    ("uv", ("run", "--", "python", *MODULE), 6),
    ("uv", ("run", *MODULE), 4),
    ("uv", ("run", "python", "mcp"), None),
    ("uv", ("run", "mcp"), None),
    ("uv", ("run", "engmem", *MODULE), None),
    ("uv", ("engmem", "mcp"), None),
    ("uv", ("run", "env", "A=1", "engmem", "mcp"), None),
    ("uv", ("run", "--unknown", "engmem", "mcp"), None),
    ("uv", ("run", "--unknown=value", "engmem", "mcp"), None),
    ("uv", ("run", "--offline=value", "engmem", "mcp"), None),
    ("uv", ("run", "--offline", "--no-project", "--no-sync", "engmem", "mcp"), 6),
    ("uv", ("run", "--python=3.12", "engmem", "mcp"), 4),
    ("uv", ("run", "--python", "3.12", "engmem", "mcp"), 5),
    ("uv", ("run", "--python=", "engmem", "mcp"), None),
    ("uv", ("run", "--python=-x", "engmem", "mcp"), None),
    ("uv", ("run", "--with", "--read-only", "engmem", "mcp"), None),
    ("uv", ("run", "--project", "a", "--project=b", "engmem", "mcp"), None),
    ("uv", ("run", "--project"), None),
    ("uv", ("run", "--from", "x", "engmem", "mcp"), None),
    ("uv", ("--directory=x", "run", "engmem", "mcp"), 4),
    ("uv", ("--with", "x", "run", "engmem", "mcp"), None),
    ("uv", ("tool", "run", "--from", "x", "engmem", "mcp"), 6),
    ("uvx", ("engmem@0.7.0", "mcp"), 2),
    ("uvx", ("--python=3.12", "engmem", "mcp"), 3),
    ("uvx", ("--unknown=value", "engmem", "mcp"), None),
    ("uvx", ("--no-project", "engmem", "mcp"), None),
    ("uvx", ("python", *MODULE), None),
    ("uvx", ("engmem@0.7.0 x", "mcp"), None),
])
def test_only_proven_launch_forms_reach_the_server_options(command, args, start):
    assert server_start(command, (*args, "--store", "A") if start is None else args) == start


@pytest.mark.parametrize("flags", [["-X", "utf8"], ["-I"], ["-u"]])
def test_python_options_pass_the_server_options_on(tmp_path, flags):
    _note(tmp_path, "private")
    assert "20260101-private" in _search(sys.executable, (*flags, *MODULE, "--store", str(tmp_path)))
