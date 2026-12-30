"""Standalone receiver for the trusted isolator. Requires only the Python standard library."""

import hashlib
import json
import os
import platform
import re
import stat
import sys
import sysconfig
from pathlib import Path

_BASH_ENTRY = re.compile(r"Bash\(([A-Za-z0-9_.+-]+):\*\)")


def bash_tools(tools: str) -> tuple[str, ...]:
    if not isinstance(tools, str) or not tools:
        raise ValueError("empty or invalid T1 tool list")
    programs: list[str] = []
    for entry in tools.split(","):
        if not entry or entry != entry.strip():
            raise ValueError(f"malformed T1 tool entry: {entry!r}")
        if entry.lower().startswith("bash"):
            match = _BASH_ENTRY.fullmatch(entry)
            if match is None:
                raise ValueError(f"malformed T1 Bash tool entry: {entry!r}")
            programs.append(match.group(1))
    if len(programs) != len(set(programs)):
        raise ValueError(f"duplicate T1 Bash tool entry: {programs!r}")
    return tuple(sorted(programs))


def _digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def _tree(root):
    entries = []
    for path in [root, *sorted(root.rglob("*"))]:
        mode = path.lstat().st_mode
        if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
            raise ValueError(f"unsupported runtime entry: {path}")
        entries.append((str(path.relative_to(root)), mode, _digest(path) if stat.S_ISREG(mode) else None))
    return hashlib.sha256(json.dumps(entries).encode()).hexdigest()


def _python_library():
    name = sysconfig.get_config_var("LDLIBRARY")
    directory = sysconfig.get_config_var("LIBDIR")
    if name and directory and not name.endswith(".a"):
        path = (Path(directory) / name).resolve()
        if path.is_file():
            return path
    return None


def interpreter():
    python = Path(sys.executable).resolve()
    if any(c.isspace() for c in str(python)) or len(os.fsencode(python)) > 120:
        raise ValueError("use a short interpreter path without whitespace for the POSIX launcher")
    library = _python_library()
    return dict(python=str(python), python_sha256=_digest(python), python_version=platform.python_version(),
                library=str(library) if library else None, library_sha256=_digest(library) if library else None)


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key in tool bindings")
    return result


def _check_program(name, entry):
    fields = {"path", "sha256"}
    if name == "engmem":
        fields.update(("files_sha256", "interpreter"))
    if not isinstance(entry, dict) or entry.keys() != fields or not isinstance(entry["path"], str):
        raise ValueError(f"invalid binding for {name}")
    path = Path(entry["path"])
    if (path.name != name or not path.is_absolute() or str(path.resolve(strict=True)) != entry["path"]
            or not path.is_file() or not os.access(path, os.X_OK) or _digest(path) != entry["sha256"]):
        raise ValueError(f"unexpected executable for {name}")
    if name == "engmem":
        if path.parent.name != "bin" or _tree(path.parents[1]) != entry["files_sha256"]:
            raise ValueError("product prefix changed")
        expected = interpreter()
        with path.open("rb") as launcher:
            if entry["interpreter"] != expected or launcher.readline() != f"#!{expected['python']} -ISB\n".encode():
                raise ValueError("product interpreter changed")
    return str(path)


def consume(tools):
    """Call once in the isolator before creating any client environment."""
    raw = os.environ.pop("ENGMEM_T1_PROGRAMS", None)
    if not raw:
        raise ValueError("missing tool bindings")
    bindings = json.loads(raw, object_pairs_hook=_unique)
    names = set(bash_tools(tools))
    if "git" not in names or not names <= {"git", "date", "engmem", "rg"}:
        raise ValueError("unexpected shell tool list")
    if not isinstance(bindings, dict) or bindings.keys() != names:
        raise ValueError("programs do not match request tools")
    return {name: _check_program(name, bindings[name]) for name in sorted(names)}


def consume_or_exit(tools):
    """Signal a transport failure before the client starts."""
    try:
        return consume(tools)
    except Exception:
        raise SystemExit(127) from None
