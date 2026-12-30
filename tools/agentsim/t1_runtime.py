"""Bind a local T1 tool report to its controller, files and outbound request."""

import json
import os
import platform
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

from agentsim import t1, t1_bundle, t1_macos
from agentsim.sandbox import REPO_ROOT
from agentsim.t1_evidence import PROGRAMS, validate_report


def required():
    return sys.platform == "darwin"


def system_tools():
    return t1_macos._apple_git(), Path("/bin/date")


def _paths(report):
    paths = report.get("paths")
    if not isinstance(paths, dict) or paths.keys() != PROGRAMS | {"target", "wheel"}:
        raise ValueError("the tool report must include the six runtime paths")
    found = {}
    for key, raw in paths.items():
        path = Path(raw)
        if not path.is_absolute() or str(path.resolve(strict=True)) != raw or path.is_relative_to(REPO_ROOT):
            raise ValueError(f"expected a canonical {key} path outside the controller")
        found[key] = path
    if found["engmem"] != found["target"] / "bin/engmem" or found["rg"].name != "rg":
        raise ValueError("unexpected launcher or ripgrep path")
    return found


def check_files(report):
    paths = _paths(report)
    for name in sorted(PROGRAMS):
        binary = paths[name]
        if (not binary.is_file() or not os.access(binary, os.X_OK)
                or t1_bundle._digest(binary) != report["executable_sha256"][name]):
            raise ValueError(f"runtime executable changed: {name}")
    manifest = report["runtime"]
    if not paths["wheel"].is_file() or t1_bundle._digest(paths["wheel"]) != manifest["wheel_sha256"]:
        raise ValueError("runtime wheel changed")
    t1_bundle.verify(paths["target"], manifest)


def admit(report, revision):
    if not required():
        if report is not None:
            raise ValueError("the macOS tool report cannot authorize this platform")
        return
    if report is None:
        raise ValueError("macOS execution requires a registration with --runtime-report")
    validate_report(report, revision)
    if report["macos"] != platform.mac_ver()[0]:
        raise ValueError("tool check was performed on a different macOS version")
    paths = _paths(report)
    if (paths["git"], paths["date"]) != system_tools():
        raise ValueError("unexpected Git or date executable")
    check_files(report)
    with tempfile.TemporaryDirectory(prefix="engmem-recheck-") as temp:
        expected = t1_bundle.build(paths["wheel"], Path(temp) / "product")
        if report["runtime"] != expected:
            raise ValueError("runtime differs from a fresh build of the frozen product")


def prepare(report, box, request):
    allowed = {run.tools(step) for run in t1.plan("pilot") for step in run.steps}
    if request.tools not in allowed:
        raise ValueError("unregistered client tool list")
    check_files(report)
    tools = {}
    for name in sorted(PROGRAMS):
        if f"Bash({name}:*)" not in request.tools.split(","):
            continue
        entry = dict(path=report["paths"][name], sha256=report["executable_sha256"][name])
        if name == "engmem":
            entry.update(files_sha256=report["runtime"]["files_sha256"], interpreter=report["runtime"]["interpreter"])
        tools[name] = entry
    return replace(box, env=dict(box.env, ENGMEM_T1_PROGRAMS=json.dumps(tools, sort_keys=True)))
