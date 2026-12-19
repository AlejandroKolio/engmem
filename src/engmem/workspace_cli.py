"""Manage per-user workspaces without changing installed MCP profiles."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from engmem import workspaces
from engmem.runtime import StoreSettingError, fail


def add_workspace(subparsers) -> None:
    parser = subparsers.add_parser("workspace", help="isolate memory by project directory")
    parser.set_defaults(func=cmd_workspace)
    actions = parser.add_subparsers(dest="action", required=True)
    create = actions.add_parser("create", help="create a separate store or register an existing one")
    create.add_argument("name")
    create.add_argument("--store", help="store directory to register")
    create.add_argument("--root", action="append", default=[], help="project root (repeatable)")
    for action, description in (("bind", "associate a project root"), ("unbind", "forget a project root")):
        binding = actions.add_parser(action, help=description)
        binding.add_argument("name")
        binding.add_argument("root")
    use = actions.add_parser("use", help="select the fallback outside bound roots")
    choice = use.add_mutually_exclusive_group(required=True)
    choice.add_argument("name", nargs="?")
    choice.add_argument("--clear", action="store_true", help="require a matching project root")
    actions.add_parser("list", help="list stores, roots and the fallback")
    remove = actions.add_parser("remove", help="forget a workspace without deleting files")
    remove.add_argument("name")
    mcp = actions.add_parser("mcp", help="print a pinned MCP server entry as JSON")
    mcp.add_argument("name")
    mcp.add_argument("--read-only", action="store_true", help="expose only search tools")


def named_store(name: str) -> Path:
    if not name.strip():
        raise StoreSettingError("a workspace name is required")
    selected = workspaces.select(name)
    if selected is None:
        raise StoreSettingError(f"unknown workspace {name!r}")
    return selected[1]


def _show_selection() -> None:
    try:
        selected = workspaces.select()
    except StoreSettingError as exc:
        print(f"current directory: unavailable ({exc})")
    else:
        print(f"current directory: {selected[0] if selected else 'legacy store settings'}")
    print("MCP servers keep their launch store. Check existing --store pins and restart with a separate profile.")


def cmd_workspace(args: argparse.Namespace) -> int:
    try:
        if args.action == "mcp":
            named_store(args.name)
            argv = ["mcp", "--workspace", args.name]
            if args.read_only:
                argv.append("--read-only")
            print(json.dumps({"command": "engmem", "args": argv}))
            return 0
        if args.action == "list":
            entries, fallback = workspaces.list_workspaces()
            for name, entry in sorted(entries.items()):
                print(f"{name}{' (fallback)' if name == fallback else ''}: {entry.store}")
                for root in entry.roots:
                    print(f"  root: {root}")
            if not entries:
                print("No workspaces registered.")
        elif args.action == "create":
            workspaces.create(args.name, args.store, args.root)
            print(f"registered {args.name}")
        elif args.action == "use":
            workspaces.use(args.name)
            print(f"fallback: {args.name or 'none'}")
        elif args.action == "remove":
            workspaces.remove(args.name)
            print(f"forgot {args.name}, files retained")
        elif args.action == "bind":
            workspaces.bind(args.name, args.root)
        elif args.action == "unbind":
            workspaces.unbind(args.name, args.root)
        _show_selection()
    except OSError as exc:
        fail(f"engmem workspace: {exc}")
        return 2
    return 0
