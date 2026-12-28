"""Command-line arguments shared by CLI and MCP diagnostics."""

import shlex
import subprocess
import sys
from pathlib import Path


def shell_argument(value: str) -> str:
    if sys.platform != "win32":
        return shlex.quote(value)
    argument = subprocess.list2cmdline([value])
    if not argument.startswith('"') and any(char in value for char in "&|<>()^;"):
        trailing = len(value) - len(value.rstrip("\\"))
        return '"' + argument + "\\" * trailing + '"'
    return argument


def store_install_hint(store: Path) -> str:
    return f"run `engmem install --store {shell_argument(str(store))}` to create the store"
