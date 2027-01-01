"""The MCP clients engmem wires up: the server entry in Claude Desktop's JSON config and Codex's
TOML config, the verdict on whether an entry still launches this engmem with this store, and the
shell quoting of engmem's command lines (contracts/install.md)."""

from __future__ import annotations

import argparse
import copy
import enum
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import NamedTuple

from engmem.mcp_args import MODULE_LAUNCH, is_direct, launch_options, server_options, server_start
from engmem.runtime import StoreSettingError, fail, store_path_of
from engmem.shell import shell_argument
from engmem.staging import newline_of
from engmem.user_files import SetupError, ensure_directory, read_user_file, replace_user_file


# TOML has no writer in the standard library, so the Codex entry is a line block engmem owns
# between these two comments; uninstall removes exactly that span
CODEX_MCP_BEGIN = "# engmem-mcp-server: begin (managed by `engmem install --agent codex`)"


CODEX_MCP_END = "# engmem-mcp-server: end"


class CodexMcpOutcome(enum.StrEnum):
    ADDED = "added"
    UPDATED = "updated"
    PRESENT = "present"
    FOREIGN = "foreign"


CODEX_MCP_NOTES = {
    CodexMcpOutcome.ADDED: "MCP server entry added",
    CodexMcpOutcome.UPDATED: "MCP server entry updated",
    CodexMcpOutcome.PRESENT: "MCP server entry already current",
    CodexMcpOutcome.FOREIGN: "an [mcp_servers.engmem] engmem did not write is left untouched",
}


def claude_desktop_config_path() -> Path:
    # Windows keeps config under %APPDATA%, not the POSIX Application Support tree
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / "Claude" / "claude_desktop_config.json"
    return (
        Path.home()
        / "Library"
        / "Application Support"
        / "Claude"
        / "claude_desktop_config.json"
    )


def load_json_object(path: Path) -> dict:
    """`{}` for an absent file, the parsed object for a valid one, else `SetupError`."""
    if not path.is_file():
        return {}
    # the BOM is dropped, not carried: engmem re-serialises the whole document, and RFC 8259
    # forbids emitting one
    text, _ = read_user_file(path)
    if not text.strip():
        return {}
    return _parse_json_object(path, text)


def _parse_json_object(path: Path, text: str) -> dict:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SetupError(
            f"{path} is not valid JSON: {exc} — fix or remove the file by hand and "
            f"re-run (refusing to overwrite a config engmem cannot parse)"
        ) from exc
    if not isinstance(data, dict):
        raise SetupError(
            f"{path} does not contain a JSON object at the top level — fix or remove "
            f"the file by hand and re-run (refusing to overwrite it)"
        )
    return data


def stdio_mcp_entry(
    store: Path, *, read_only: bool = False, workspace: str | None = None
) -> dict:
    # a bare "engmem" is often not on PATH under an MCP client's minimal launch
    # environment, and relative paths are a documented failure mode
    mode = ["--read-only"] if read_only else []
    route = ["--workspace", workspace] if workspace is not None else ["--store", str(store)]
    return {
        "command": sys.executable,
        "args": ["-m", "engmem.cli", "mcp", *mode, *route],
    }


class Kept(NamedTuple):
    """What a refresh left as the client's entry had it."""

    workspace: bool = False
    launcher: bool = False
    # a `~` store or no pin at all, which only the client's own environment can resolve
    client_route: bool = False

    @property
    def route(self) -> bool:
        return self.workspace or self.client_route


def _install_entry(
    agent: str, path: Path, current: object, store: Path, *, explicit_store: bool
) -> tuple[dict, Kept]:
    if not isinstance(current, dict):
        raise SetupError(f"{path}: invalid engmem server entry — check its command and args")
    command, args = _command_line(path, current)
    if not command and not args:
        return {**current, **stdio_mcp_entry(store)}, Kept()
    start = server_start(command, args)
    if start is None:
        raise SetupError(
            f"{path}: cannot keep this launcher — update the engmem server by hand to keep its options"
        )
    options = _options(path, args[start:])
    workspace = None if explicit_store else options.workspace
    client_route = (
        not explicit_store and workspace is None
        and _client_resolves(agent, current, options, is_direct(command, args))
    )
    fresh = stdio_mcp_entry(store, read_only=options.read_only, workspace=workspace)
    server_args = fresh["args"][len(MODULE_LAUNCH):]
    if client_route:
        mode = ["--read-only"] if options.read_only else []
        server_args = [*mode, *(["--store", options.store] if _named(options.store) else [])]
    launcher = not is_direct(command, args)
    entry = {
        "command": command if launcher else fresh["command"],
        "args": [*(args[:start] if launcher else MODULE_LAUNCH), *server_args],
    }
    return {**current, **entry}, Kept(workspace is not None, launcher, client_route)


def install_claude_desktop(store: Path, *, explicit_store: bool) -> Kept:
    """Merges the `engmem` key into whatever is already on disk, never overwriting wholesale."""
    config_path = claude_desktop_config_path()
    config = load_json_object(config_path)
    mcp_servers = config.get("mcpServers", {})
    if not isinstance(mcp_servers, dict):
        raise SetupError(
            f"{config_path} has a `mcpServers` key that is not a JSON object — "
            f"fix it by hand and re-run (refusing to overwrite it)"
        )
    entry, kept = _install_entry(
        "claude-desktop", config_path, mcp_servers.get("engmem", {}), store, explicit_store=explicit_store
    )
    mcp_servers["engmem"] = entry
    config["mcpServers"] = mcp_servers
    ensure_directory(config_path.parent, "Claude Desktop config directory")
    replace_user_file(config_path, json.dumps(config, indent=2) + "\n")
    return kept


def uninstall_claude_desktop() -> tuple[int, int]:
    """`(removed, failed)`; removes exactly `mcpServers.engmem` and nothing else."""
    config_path = claude_desktop_config_path()
    try:
        config = load_json_object(config_path)
        mcp_servers = config.get("mcpServers")
        if not isinstance(mcp_servers, dict) or "engmem" not in mcp_servers:
            return 0, 0
        del mcp_servers["engmem"]
        replace_user_file(config_path, json.dumps(config, indent=2) + "\n")
    except SetupError as exc:
        # duplicated to stdout: fail() reaches the stdout-only consumer too
        fail(str(exc))
        return 0, 1
    return 1, 0


def _discovery_text(path: Path) -> str | None:
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(mode):
        raise SetupError(f"cannot read {path}: not a regular file")
    return read_user_file(path)[0]


def _has_desktop_entry(config: dict) -> bool:
    mcp_servers = config.get("mcpServers")
    return isinstance(mcp_servers, dict) and "engmem" in mcp_servers


def detect_claude_desktop() -> bool:
    path = claude_desktop_config_path()
    text = _discovery_text(path)
    if text is None:
        return False
    try:
        return _has_desktop_entry(_parse_json_object(path, text))
    except (ValueError, RecursionError) as exc:
        raise SetupError(f"cannot decode {path}: {exc}") from exc


def claude_desktop_entry_present() -> bool:
    try:
        return _has_desktop_entry(load_json_object(claude_desktop_config_path()))
    except SetupError:
        return False


def codex_home() -> Path:
    configured = os.environ.get("CODEX_HOME")
    return Path(configured) if configured else Path.home() / ".codex"


def codex_config_path() -> Path:
    return codex_home() / "config.toml"


def toml_string(value: str) -> str:
    # JSON's escapes are a subset of a TOML basic string's; ensure_ascii stays off because TOML
    # rejects the surrogate pairs json would write for an astral character. DEL is the one
    # character TOML forbids raw that json leaves alone
    if any(0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise SetupError(f"{value!r} is not valid Unicode and cannot be written to a TOML file")
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


_CODEX_HEADER = "[mcp_servers.engmem]"
# `\n` only: `str.splitlines` also splits on U+0085, U+2028 and U+2029, which `toml_string`
# leaves raw in a store path
_LINES_RE = re.compile(r"[^\n]*\n|[^\n]+")


def _codex_entry_lines(entry: dict) -> tuple[str, str, str]:
    """The three lines of engmem's block it owns: the header, `command` and `args`."""
    args = ", ".join(toml_string(arg) for arg in entry["args"])
    return _CODEX_HEADER, f"command = {toml_string(entry['command'])}", f"args = [{args}]"


def _codex_mcp_block(entry: dict, newline: str) -> str:
    lines = (CODEX_MCP_BEGIN, *_codex_entry_lines(entry), CODEX_MCP_END)
    return newline.join(lines) + newline


def _ending(line: str) -> str:
    return "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""


def _is_one_line(line: str, key: str, kind: type) -> bool:
    """`line` alone is exactly `key = <kind>`: a value continued on the next line is not."""
    try:
        parsed = tomllib.loads(line.rstrip("\r\n"))
    except tomllib.TOMLDecodeError:
        return False
    return list(parsed) == [key] and isinstance(parsed[key], kind)


def _refreshed_block(path: Path, block: str, entry: dict) -> str:
    """`block` with its header, `command` and `args` lines regenerated and every later line kept
    byte for byte: Codex writes per-tool approvals below them (contracts/install.md)."""
    lines = _LINES_RE.findall(block)
    if (
        len(lines) < 5
        or lines[1].strip() != _CODEX_HEADER
        or not _is_one_line(lines[2], "command", str)
        or not _is_one_line(lines[3], "args", list)
    ):
        raise SetupError(
            f"{path}: engmem's block must start with {_CODEX_HEADER}, then `command` and "
            f"`args` on one line each — restore that order, or remove the block and re-run"
        )
    owned = "".join(new + _ending(old) for new, old in zip(_codex_entry_lines(entry), lines[1:4]))
    return lines[0] + owned + "".join(lines[4:])


def parse_toml(path: Path, text: str) -> dict:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise SetupError(
            f"{path} is not valid TOML: {exc} — fix the file by hand and re-run "
            f"(refusing to rewrite a config engmem cannot parse)"
        ) from exc


def engmem_mcp_server(config: dict) -> object:
    mcp_servers = config.get("mcp_servers")
    return mcp_servers.get("engmem") if isinstance(mcp_servers, dict) else None


def _split_codex_block(path: Path, text: str) -> tuple[str, str, str] | None:
    """`(before, block, after)` around engmem's managed block, or None when there is none."""
    lines = _LINES_RE.findall(text)
    begin = next((i for i, line in enumerate(lines) if line.strip() == CODEX_MCP_BEGIN), None)
    if begin is None:
        return None
    end = next(
        (i for i in range(begin + 1, len(lines)) if lines[i].strip() == CODEX_MCP_END), None
    )
    if end is None:
        raise SetupError(
            f"{path} has an engmem MCP block with no `{CODEX_MCP_END}` line — remove the "
            f"[mcp_servers.engmem] block by hand and re-run"
        )
    return "".join(lines[:begin]), "".join(lines[begin : end + 1]), "".join(lines[end + 1 :])


def install_codex_mcp(
    store: Path, path: Path | None = None, *, explicit_store: bool
) -> tuple[CodexMcpOutcome, Kept]:
    """Adds or refreshes engmem's own block in `path` (default: $CODEX_HOME's config); an entry
    the user wrote is never rewritten."""
    path = path or codex_config_path()
    existing, bom = read_user_file(path) if path.is_file() else ("", b"")
    config = parse_toml(path, existing)
    if not isinstance(config.get("mcp_servers", {}), dict):
        raise SetupError(
            f"{path} has an `mcp_servers` key that is not a table — fix it by hand and re-run "
            f"(refusing to rewrite it)"
        )
    split = _split_codex_block(path, existing)
    current = engmem_mcp_server(config)
    if split is None and current is not None:
        return CodexMcpOutcome.FOREIGN, Kept()
    newline = newline_of(existing) or "\n"
    entry, kept = _install_entry(
        "codex", path, {} if current is None else current, store, explicit_store=explicit_store
    )
    block = _codex_mcp_block(entry, newline)
    if split is None:
        prefix = existing if not existing or existing.endswith(("\n", "\r")) else existing + newline
        composed, outcome = prefix + block, CodexMcpOutcome.ADDED
    else:
        before, current_block, after = split
        # a block whose lines were commented out holds no entry, so nothing in it is kept
        refreshed = _refreshed_block(path, current_block, entry) if current is not None else block
        composed = before + refreshed + after
        if composed == existing:
            return CodexMcpOutcome.PRESENT, kept
        outcome = CodexMcpOutcome.UPDATED
    expected = copy.deepcopy(config)
    # only the two values engmem writes may change; whatever else the table holds is kept
    expected.setdefault("mcp_servers", {})["engmem"] = entry
    if _parsed_or_none(composed) != expected:
        # an inline `mcp_servers = {}` cannot be extended by a later table header
        fix = "update the engmem server in mcp_servers by hand"
        if not kept.launcher:
            fix = (
                f"add an `engmem` server to mcp_servers by hand, with command = "
                f"{json.dumps(entry['command'])} and args = {json.dumps(entry['args'])}"
            )
        raise SetupError(
            f"adding [mcp_servers.engmem] would not leave {path} a valid config with that entry — {fix}"
        )
    ensure_directory(path.parent, "Codex config directory")
    replace_user_file(path, composed, bom)
    return outcome, kept


def _parsed_or_none(text: str) -> dict | None:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None


def _other_codex_tables(block: str) -> str:
    lines = _LINES_RE.findall(block)[1:-1]
    kept = []
    start = 0
    keep = False
    for index, line in enumerate(lines):
        if not line.lstrip().startswith("["):
            continue
        header = _parsed_or_none(line)
        if not header or _parsed_or_none("".join(lines[start:index])) is None:
            continue
        next_keep = engmem_mcp_server(header) is None
        if next_keep and not keep:
            while index > start and (not lines[index - 1].strip() or lines[index - 1].lstrip().startswith("#")):
                index -= 1
        if keep:
            kept.extend(lines[start:index])
        start = index
        keep = next_keep
    if keep:
        kept.extend(lines[start:])
    return "".join(kept)


def uninstall_codex_mcp() -> tuple[int, int]:
    """`(removed, failed)`; removes the managed entry and keeps unrelated tables."""
    path = codex_config_path()
    if not path.is_file():
        return 0, 0
    try:
        existing, bom = read_user_file(path)
        # a config engmem has no block in is not engmem's to diagnose, broken or not
        split = _split_codex_block(path, existing)
        if split is None:
            return 0, 0
        config = parse_toml(path, existing)
        before, block, after = split
        remaining = before + _other_codex_tables(block) + after
        _require_only_engmem_removed(path, config, remaining)
        replace_user_file(path, remaining, bom)
    except SetupError as exc:
        fail(str(exc))
        return 0, 1
    return 1, 0


def _require_only_engmem_removed(path: Path, config: dict, remaining: str) -> None:
    # keys below engmem's header belong to its table; without the header they fall into the
    # table above it, which parses fine and silently changes what that table means
    # a block whose lines were commented out holds no entry, and cutting it changes nothing
    expected = copy.deepcopy(config)
    servers = expected.get("mcp_servers")
    if isinstance(servers, dict):
        servers.pop("engmem", None)
    if _without_empty_servers(_parsed_or_none(remaining)) != _without_empty_servers(expected):
        raise SetupError(
            f"removing engmem's [mcp_servers.engmem] block would change the rest of {path} — "
            f"remove the block, and whatever you added under it, by hand"
        )


def _without_empty_servers(config: dict | None) -> dict | None:
    # `[mcp_servers.engmem]` creates `mcp_servers` implicitly, so its removal may take an
    # otherwise empty table with it
    if config is None or config.get("mcp_servers") != {}:
        return config
    return {key: value for key, value in config.items() if key != "mcp_servers"}


def detect_codex() -> bool:
    path = codex_config_path()
    text = _discovery_text(path)
    return text is not None and _split_codex_block(path, text) is not None


def codex_mcp_block_present() -> bool:
    try:
        return codex_config_path().is_file() and detect_codex()
    except SetupError:
        return False


@dataclass(frozen=True)
class McpWiring:
    """One installed MCP entry for engmem: the `--store` it launches the server with, and the
    command line that launches it."""

    agent: str
    config: Path
    store: Path | None
    managed: bool
    command: str | None = None
    args: tuple[str, ...] = ()
    workspace: str | None = None
    read_only: bool = False
    # started by engmem's own command, so install can regenerate `command` and `args`
    direct: bool = True
    # the store also depends on an environment this entry changes, or whose launcher may
    client_environment: bool = False
    # the launcher may change the server's options, so none of them is known
    opaque: bool = False
    # `--store` as the entry spells it, set when only the client can expand it
    client_store: str | None = None

    @property
    def mode_note(self) -> str:
        return " (configured with --read-only, search tools only)" if self.read_only else ""

    @property
    def table(self) -> str:
        return "[mcp_servers.engmem]" if self.agent == "codex" else "mcpServers.engmem"


class WiringVerdict(enum.StrEnum):
    MATCHES = "matches"
    MISMATCH = "mismatch"
    AT_LAUNCH = "resolved at launch"
    CLIENT_REGISTRY = "client workspace registry"
    CLIENT_HOME = "client home"
    OPAQUE = "opaque launcher"
    NO_FIXED_BASE = "no fixed base"
    INVALID = "invalid"


def wiring_verdict(wiring: McpWiring, store: Path) -> WiringVerdict:
    """How the entry's `--store` compares with `store`, the one this shell resolves."""
    if wiring.opaque:
        return WiringVerdict.OPAQUE
    if wiring.client_store is not None:
        return WiringVerdict.CLIENT_HOME
    if wiring.store is None:
        if wiring.workspace is not None:
            return WiringVerdict.CLIENT_REGISTRY
        return WiringVerdict.AT_LAUNCH
    # a NUL byte, which a JSON or TOML string can carry and no path can; checked in the string
    # because Windows' non-strict realpath returns such a path unchanged instead of raising
    if "\0" in str(wiring.store):
        return WiringVerdict.INVALID
    if not wiring.store.is_absolute():
        return WiringVerdict.NO_FIXED_BASE
    if os.path.realpath(wiring.store) == os.path.realpath(store):
        return WiringVerdict.MATCHES
    return WiringVerdict.MISMATCH


def rewire_action(wiring: McpWiring, store: Path) -> str:
    """What points the entry at `store`: install for an entry install owns, a hand edit else."""
    target = shell_argument(str(store))
    if wiring.read_only:
        return f"edit --store in {wiring.config} by hand to use {target} and keep --read-only"
    if wiring.managed and wiring.direct:
        return f"run `engmem install --agent {wiring.agent} --store {target}` to rewire it"
    return f"edit {wiring.table} in {wiring.config} by hand to pass --store {target}"


def store_argument(args: object) -> Path | None:
    """The store the entry's `engmem mcp` will be handed, read the way the server reads it: the
    last `--store` wins, as in argparse, and a blank one counts as none."""
    if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
        return None
    try:
        value = launch_options(tuple(args)).store
        return None if value and "\0" in value else store_path_of(value)
    except argparse.ArgumentError:
        return None


def _command_line(path: Path, entry: dict) -> tuple[str | None, tuple[str, ...]]:
    command = entry.get("command")
    args = entry.get("args", [])
    if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
        raise SetupError(f"{path}: MCP args must be a list of strings")
    if args[:2] == ["-m", "engmem.cli"] and args[2:3] != ["mcp"]:
        raise SetupError(f"{path}: invalid MCP args — check `engmem mcp --help`")
    return (command if isinstance(command, str) else None), tuple(args)


def _options(path: Path, args: tuple[str, ...]) -> argparse.Namespace:
    try:
        return server_options(args)
    except argparse.ArgumentError as exc:
        raise SetupError(f"{path}: invalid MCP args — check `engmem mcp --help`") from exc


CLIENT_REGISTRY_NOTE = (
    "the client environment or launcher may select a different workspace registry. "
    "Check the client profile and run `engmem workspace list` in that environment."
)
OPAQUE_NOTE = (
    "its launcher may change the server's options, so the store and mode are unknown. "
    "Check the client profile by hand."
)
CLIENT_HOME_NOTE = (
    "the client environment or launcher may expand ~ to a different home directory. "
    "Record an absolute path to make the store checkable."
)
_HOME_ENV = {"HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH"}
_REGISTRY_ENV = _HOME_ENV | {"XDG_CONFIG_HOME", "APPDATA"}


def _changes_environment(agent: str, entry: dict, names: set[str]) -> bool:
    env = entry.get("env")
    keys = set(env) if isinstance(env, dict) else set()
    forwarded = entry.get("env_vars")
    if agent == "codex" and isinstance(forwarded, list):
        keys.update(key for key in forwarded if isinstance(key, str))
    if sys.platform == "win32":
        keys = {key.upper() for key in keys}
    return not keys.isdisjoint(names)


def _workspace_store(name: str, client_environment: bool) -> Path | None:
    from engmem.workspace_cli import named_store
    from engmem.workspaces import check_name

    if not client_environment:
        return named_store(name)
    if not name.strip():
        raise StoreSettingError("a workspace name is required")
    check_name(name)
    return None


def _named(value: str | None) -> bool:
    return bool(value and value.strip())


def _under_home(value: str) -> bool:
    # the component `expanduser` looks at: `./~/work` is `~/work` once it is a path
    return Path(value).parts[:1] != () and Path(value).parts[0].startswith("~")


def _client_resolves(agent: str, entry: dict, options: argparse.Namespace, direct: bool) -> bool:
    """Whether the route depends on an environment this entry changes, or whose launcher may."""
    if _named(options.store):
        if not _under_home(options.store):
            return False
        names = _HOME_ENV
    elif options.workspace is not None:
        names = _REGISTRY_ENV
    else:
        names = _REGISTRY_ENV | {"ENGMEM_HOME"}
    return not direct or _changes_environment(agent, entry, names)


def _wiring(agent: str, path: Path, entry: dict, managed: bool) -> McpWiring:
    command, args = _command_line(path, entry)
    start = server_start(command, args)
    if start is None:
        return McpWiring(agent, path, None, managed, command, args, direct=False, opaque=True)
    options = _options(path, args[start:])
    direct = is_direct(command, args)
    client_environment = _client_resolves(agent, entry, options, direct)
    value, name, client_store = options.store, options.workspace, None
    if value and "\0" in value:
        store = Path(value)
    elif value and client_environment and _named(value):
        store, client_store = None, value
    else:
        store = store_path_of(value)
    if name is not None:
        try:
            store = _workspace_store(name, client_environment)
        except StoreSettingError as exc:
            raise SetupError(f"{path}: {exc}") from exc
    return McpWiring(
        agent, path, store, managed, command, args, name, options.read_only,
        direct, client_environment, client_store=client_store,
    )


def _desktop_wiring() -> McpWiring | None:
    path = claude_desktop_config_path()
    mcp_servers = load_json_object(path).get("mcpServers")
    entry = mcp_servers.get("engmem") if isinstance(mcp_servers, dict) else None
    if not isinstance(entry, dict):
        return None
    # install refreshes `mcpServers.engmem` whoever wrote it
    return _wiring("claude-desktop", path, entry, True)


def _codex_wiring() -> McpWiring | None:
    path = codex_config_path()
    if not path.is_file():
        return None
    text, _ = read_user_file(path)
    entry = engmem_mcp_server(parse_toml(path, text))
    if not isinstance(entry, dict):
        return None
    managed = _split_codex_block(path, text) is not None
    return _wiring("codex", path, entry, managed)


# the clients whose MCP entry lives in a config on this machine, and where that config is
MCP_CONFIGS = {
    "claude-desktop": (claude_desktop_config_path, _desktop_wiring),
    "codex": (codex_config_path, _codex_wiring),
}


def mcp_wiring(agent: str) -> McpWiring | None:
    """`agent`'s engmem MCP entry, None when there is none; `SetupError` names a config that
    cannot be read. Reading only."""
    return MCP_CONFIGS[agent][1]()


def installed_mcp_wirings() -> tuple[list[McpWiring], list[str]]:
    """Every engmem MCP entry found, plus one line per config that could not be read; reading
    only — `engmem store show` reports, and never rewrites or migrates (AC-05.4)."""
    wirings: list[McpWiring] = []
    problems: list[str] = []
    for agent in MCP_CONFIGS:
        try:
            wiring = mcp_wiring(agent)
        except SetupError as exc:
            problems.append(f"{agent}: cannot check the MCP entry: {exc}")
            continue
        if wiring is not None:
            wirings.append(wiring)
    return wirings, problems


def shell_quoted_mcp_command(store: Path) -> str:
    """The launch line as one shell argument, quoted for the shell the user will paste it into."""
    entry = stdio_mcp_entry(store, read_only=True)
    argv = [entry["command"], *entry["args"]]
    if sys.platform == "win32":
        return subprocess.list2cmdline([subprocess.list2cmdline(argv)])
    return shlex.quote(shlex.join(argv))


# engmem never observes who reaches either bridge, so neither line may call a setup protected:
# contracts/install.md, "ChatGPT: which bridge, and what it protects"
TUNNEL_BRIDGE_STATUS = (
    "OpenAI's Secure MCP Tunnel is the one supported bridge; OpenAI decides who may reach it, "
    "and engmem did not verify that"
)
PUBLIC_BRIDGE_STATUS = (
    "a public bridge (supergateway plus ngrok or cloudflared) is not protected: whoever holds "
    "its URL reads the store's documents, titles and search snippets; `engmem mcp --read-only` "
    "only refuses writes and does not make the store private"
)


def print_chatgpt_steps(store: Path) -> None:
    mcp_command = shell_quoted_mcp_command(store)
    print(
        "ChatGPT runs no local MCP server itself; it reaches `engmem mcp` through OpenAI's "
        "Secure MCP Tunnel:\n"
        "  1. create a tunnel at https://platform.openai.com/settings/organization/tunnels\n"
        "  2. export CONTROL_PLANE_API_KEY=<the tunnel's runtime key>\n"
        "     tunnel-client init --sample sample_mcp_stdio_local --profile engmem "
        f"--tunnel-id <tunnel-id> --mcp-command {mcp_command}\n"
        "     tunnel-client run --profile engmem\n"
        "  3. in ChatGPT: Settings -> Apps & Connectors -> Advanced -> Developer mode, then "
        "Create app, Connection: Tunnel"
    )
    print("Search only. To enable writes, explicitly remove --read-only from the tunnel command.")
    print(f"bridge: {TUNNEL_BRIDGE_STATUS}")
    print(f"public bridge: {PUBLIC_BRIDGE_STATUS}")
