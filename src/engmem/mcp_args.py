"""MCP options shared by the server and read-only client configuration checks."""

import argparse
import re
import sys
from pathlib import PureWindowsPath
from typing import NoReturn

STORE_HELP = (
    "explicit store path (overrides workspaces, then $ENGMEM_HOME, then the store saved by "
    "`engmem store set`, else ~/Developer/engmem)"
)


def add_mcp_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--read-only",
        action="store_true",
        help=(
            "expose only the search tools, for a server reachable from outside this machine; "
            "refuses writes, does not limit who reads"
        ),
    )
    route = parser.add_mutually_exclusive_group()
    route.add_argument("--store", help=STORE_HELP)
    route.add_argument("--workspace", help="pin this server to one registered workspace")


class _ConfigParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise argparse.ArgumentError(None, message)


def _parser() -> argparse.ArgumentParser:
    parser = _ConfigParser(prog="engmem mcp", add_help=False, exit_on_error=False)
    add_mcp_arguments(parser)
    return parser


def server_options(args: tuple[str, ...]) -> argparse.Namespace:
    """The options of `engmem mcp` itself, with nothing before them."""
    return _parser().parse_args(args)


def launch_options(args: tuple[str, ...]) -> argparse.Namespace:
    parser = _parser()
    if args[:1] == ("mcp",):
        return parser.parse_args(args[1:])
    if args[:2] == ("-m", "engmem.cli") and args[2:3] != ("mcp",):
        parser.error("expected mcp after -m engmem.cli")
    for i in range(1, len(args)):
        if args[i] != "mcp":
            continue
        executable = PureWindowsPath(args[i - 1]).name.casefold()
        module = i >= 2 and args[i - 2:i] == ("-m", "engmem.cli")
        if module or executable in ("engmem", "engmem.exe"):
            return parser.parse_args(args[i + 1:])
    options, _ = parser.parse_known_args(args)
    return options


MODULE_LAUNCH = ("-m", "engmem.cli", "mcp")
_ENGMEM_RE = re.compile(r"engmem(\.(exe|bat|cmd))?")
_PYTHON_RE = re.compile(r"(python|pypy)w?[\d.]*t?(\.(exe|bat|cmd))?")
_PYTHON_OPTIONS = (("-X", "utf8"), ("-I",), ("-u",))
_ASSIGNMENT_RE = re.compile(r"[A-Za-z_]\w*=.*", re.ASCII | re.DOTALL)
_UV_TOOL_RE = re.compile(r"engmem(@[\w.+!-]+)?", re.ASCII)
# option -> whether it takes a value; checked against the real uv, not meant to be complete
_UV_GLOBAL = {"--offline": False, "--project": True, "--directory": True}
_UV_SHARED = {**_UV_GLOBAL, "--python": True, "--with": True, "--env-file": True}
_UV_RUN = {**_UV_SHARED, "--no-project": False, "--no-sync": False}
_UV_TOOL = {**_UV_SHARED, "--from": True}


def _name(command: str) -> str:
    """The program `command` names, or "" when it may hold a whole command line."""
    if command != sys.executable and re.search(r"^-|=|\s[/\\]", command):
        return ""
    return PureWindowsPath(command).name.casefold()


def _program_start(command: str, args: tuple[str, ...]) -> int | None:
    if _ENGMEM_RE.fullmatch(_name(command)):
        return 1 if args[:1] == ("mcp",) else None
    if command != sys.executable and not _PYTHON_RE.fullmatch(_name(command)):
        return None
    at = 0
    while option := next((o for o in _PYTHON_OPTIONS if args[at:at + len(o)] == o), None):
        at += len(option)
    return at + 3 if args[at:at + 3] == MODULE_LAUNCH else None


def _after_uv_options(args: tuple[str, ...], at: int, known: dict[str, bool]) -> int | None:
    seen = set()
    while at < len(args) and args[at].startswith("--") and args[at] != "--":
        option, equals, value = args[at].partition("=")
        if option not in known or option in seen:
            return None
        seen.add(option)
        if not known[option] and equals:
            return None
        if known[option]:
            if not equals:
                at += 1
                value = args[at] if at < len(args) else ""
            if not value or value.startswith("-"):
                return None
        at += 1
    return at


def _uv_start(name: str, args: tuple[str, ...]) -> int | None:
    at = 0
    if name == "uv":
        at = _after_uv_options(args, 0, _UV_GLOBAL)
        if at is None:
            return None
        if args[at:at + 1] == ("run",):
            at = _after_uv_options(args, at + 1, _UV_RUN)
            if at is None:
                return None
            if args[at:at + 3] == MODULE_LAUNCH:
                return at + 3
            at += args[at:at + 1] == ("--",)
            start = _program_start(args[at], args[at + 1:]) if at < len(args) else None
            return None if start is None else at + 1 + start
        if args[at:at + 2] != ("tool", "run"):
            return None
        at += 2
    at = _after_uv_options(args, at, _UV_TOOL)
    if at is None or args[at + 1:at + 2] != ("mcp",) or not _UV_TOOL_RE.fullmatch(args[at]):
        return None
    return at + 2


def server_start(command: str | None, args: tuple[str, ...]) -> int | None:
    """Where the options of `engmem mcp` begin, or None unless every word before them is a known
    form that passes them on unchanged: anything else may add or replace some."""
    if not command:
        prefixes = (("mcp",), MODULE_LAUNCH)
        return next((len(prefix) for prefix in prefixes if args[:len(prefix)] == prefix), None)
    at = 0
    if _name(command) in ("env", "env.exe"):
        while at < len(args) and _ASSIGNMENT_RE.fullmatch(args[at]):
            at += 1
        if at == len(args) or "=" in args[at]:
            return None
        command, at = args[at], at + 1
    name = _name(command).removesuffix(".exe")
    find = _uv_start if name in ("uv", "uvx") else _program_start
    start = find(name if find is _uv_start else command, args[at:])
    return None if start is None else at + start


def is_direct(command: str | None, args: tuple[str, ...]) -> bool:
    """Whether the entry starts engmem itself, with nothing that regenerating it would lose."""
    start = server_start(command, args)
    return start is not None and args[:start] in (("mcp",), MODULE_LAUNCH)
