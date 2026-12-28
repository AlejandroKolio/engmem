"""MCP options shared by the server and read-only client configuration checks."""

import argparse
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


def launch_options(args: tuple[str, ...], *, strict: bool = False) -> argparse.Namespace:
    parser = _ConfigParser(prog="engmem mcp", add_help=False, exit_on_error=False)
    add_mcp_arguments(parser)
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
    if strict:
        return parser.parse_args(args)
    options, _ = parser.parse_known_args(args)
    return options
