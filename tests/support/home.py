from __future__ import annotations

import sys
from pathlib import Path

import pytest


def redirect_home(monkeypatch, home: Path) -> None:
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("HOMEDRIVE", home.drive or "")
    monkeypatch.setenv("HOMEPATH", str(home)[len(home.drive):])
    # Claude Desktop's config lives under %APPDATA% on Windows
    monkeypatch.setenv("APPDATA", str(home / "AppData" / "Roaming"))
    # Codex reads $CODEX_HOME before ~/.codex; a developer who sets it would otherwise be written to
    monkeypatch.delenv("CODEX_HOME", raising=False)


# the install/uninstall symmetry is itself under test, so these stay literals here rather than
# being imported from engmem.install, which would assert the product's values against themselves
INSTALLED_NAMES = (
    "engmem.md", "engmem.save.md", "engmem.save.quick.md",
    "engmem.checkpoint.md", "engmem.resume.md",
)
INSTALLED_NAMES_COPILOT_IDE = (
    "engmem.prompt.md",
    "engmem.save.prompt.md",
    "engmem.save.quick.prompt.md",
)
PRE_CAPTURE_TRIGGER_RULE = (
    "Before proposing a plan for engineering work in a repository (not study, writing or "
    'personal tasks), run `engmem search "<key terms for the task>"`, adding '
    "`--session <draft-id>` only when `/engmem` created a draft for this task (research mode; "
    "without it that search is unattributed)"
)
PRE_EXPANSION_TRIGGER_RULE = PRE_CAPTURE_TRIGGER_RULE + (
    ". For the same engineering tasks with shell access, run `engmem capture show` at task "
    "start and milestones. Follow its mode instructions only for the same store. "
    "If the store changes or the check fails, skip capture. Never publish automatically."
)
PRE_READ_LIMIT_TRIGGER_RULE = PRE_EXPANSION_TRIGGER_RULE + (
    " Only if the first search succeeds with no relevant result, retry once (never for exact "
    "searches or errors). Change only the query, using a project synonym or the notes' language. "
    "Keep identifiers. Two searches total per lookup across CLI, MCP and `/engmem`."
)
TRIGGER_RULE = PRE_READ_LIMIT_TRIGGER_RULE + (
    " Read at most 5 unique documents in all across both searches: the found ones first, then "
    "their `related` ones at depth 1."
)
ENGINEERING_TRIGGER_RULE = (
    "Before proposing a plan for engineering work in a repository (not study, writing or "
    'personal tasks), run `engmem search "<key terms for the task>" --session <draft-id>` (the '
    "draft `/engmem` just created; without it the search is unattributed)"
)
LEGACY_TRIGGER_RULE = 'Before proposing a plan, run `engmem search "<key terms for the task>"`'
SESSION_TRIGGER_RULE = (
    'Before proposing a plan, run `engmem search "<key terms for the task>" --session '
    "<draft-id>` (the draft `/engmem` just created; without it the search is unattributed)"
)

# a Windows-authored instructions file, as `(original bytes, its line ending)`: CRLF and a BOM
# are exactly what `read_text` rewrites silently, and install and uninstall must both hand the
# bytes back the way they found them — shared so the two halves of the round trip cannot drift
INSTRUCTIONS_BYTE_CASES = [
    pytest.param(b"# My rules\r\n- Prefer small commits.\r\n", b"\r\n", id="crlf"),
    pytest.param(b"\xef\xbb\xbf# My rules\n", b"\n", id="utf-8-bom"),
]


def claude_desktop_config_path(home: Path) -> Path:
    """Hardcoding the macOS tree failed every claude-desktop test on Windows, where the product
    correctly uses %APPDATA%."""
    if sys.platform == "win32":
        return home / "AppData" / "Roaming" / "Claude" / "claude_desktop_config.json"
    return home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"

