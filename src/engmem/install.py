"""`engmem install` / `uninstall` — writes and removes an agent's templates and trigger rule."""

from __future__ import annotations

import argparse
import enum
import re
import subprocess
import sys
from collections.abc import Iterable
from contextlib import nullcontext
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from engmem import __version__, shared_skills
from engmem.claude_hooks import install_hook, reject_hooks_flag, uninstall_hook
from engmem.mcp_clients import (
    CODEX_MCP_NOTES,
    MCP_CONFIGS,
    CodexMcpOutcome,
    Kept,
    claude_desktop_config_path,
    claude_desktop_entry_present,
    codex_config_path,
    codex_home,
    codex_mcp_block_present,
    install_claude_desktop,
    install_codex_mcp,
    print_chatgpt_steps,
    shell_argument,
    uninstall_claude_desktop,
    uninstall_codex_mcp,
)
from engmem.runtime import (
    StoreSettingError,
    StoreSource,
    fail,
    locate_store,
    resolve_store,
)
from engmem.settings import Mode, ModeSettingError, effective_mode
from engmem.staging import newline_of, read_document
from engmem.template_render import render
from engmem.template_stamps import digest, read_stamp, stamp_line, written_by_engmem
from engmem.user_files import SetupError, ensure_directory, read_user_file, replace_user_file


_HANDOFF_TEMPLATES = ("engmem.checkpoint.md", "engmem.resume.md")


# source filename -> installed filename; engmem.start.md installs as engmem.md
# so the agent command is /engmem, not /engmem.start
TEMPLATE_INSTALL_MAP = {
    "engmem.start.md": "engmem.md",
    "engmem.save.md": "engmem.save.md",
    "engmem.save.quick.md": "engmem.save.quick.md",
    **{name: name for name in _HANDOFF_TEMPLATES},
}


# Copilot IDE only reads .github/prompts/ files with the double extension
# .prompt.md; a plain .md there is silently ignored
COPILOT_IDE_TEMPLATE_INSTALL_MAP = {
    "engmem.start.md": "engmem.prompt.md",
    "engmem.save.md": "engmem.save.prompt.md",
    "engmem.save.quick.md": "engmem.save.quick.prompt.md",
}


# Copilot CLI ignores .github/prompts/ (github/copilot-cli#1113); it reads personal skills from
# ~/.copilot/skills/<name>/SKILL.md instead. Codex reads the same layout from ~/.agents/skills
COPILOT_CLI_SKILL_MAP = {
    "engmem.start.md": "engmem",
    "engmem.save.md": "engmem-save",
    "engmem.save.quick.md": "engmem-save-quick",
}


CODEX_SKILL_MAP = {
    **COPILOT_CLI_SKILL_MAP,
    **{name: name.removesuffix(".md").replace(".", "-") for name in _HANDOFF_TEMPLATES},
}


# template bodies reference the dotted Claude command names; rewritten to the hyphenated skill
# names for Copilot CLI. Longest pattern first, or /engmem.save.quick would decay into
# /engmem-save.quick
COPILOT_CLI_COMMAND_RENAMES = (
    ("/engmem.save.quick", "/engmem-save-quick"),
    ("/engmem.save", "/engmem-save"),
)


CODEX_COMMAND_REFERENCE = re.compile(
    r"(?<![\w.~/-])/engmem((?:\.save(?:\.quick)?|\.checkpoint|\.resume)?)\b"
)
# `$ARGUMENTS` is a Claude placeholder; under Codex the `$` would read as a skill mention
CODEX_ARGUMENTS_PLACEHOLDER = ('"$ARGUMENTS"', "the user's message that invoked this skill")


VALID_AGENTS = ("claude", "copilot-ide", "copilot-cli", "claude-desktop", "codex", "skills", "chatgpt")
_SHARED = ("codex", "skills")


# the skill-based and MCP-only agents are absent — see _agent_command_dir
_AGENT_TEMPLATE_MAPS = {
    "claude": TEMPLATE_INSTALL_MAP,
    "copilot-ide": COPILOT_IDE_TEMPLATE_INSTALL_MAP,
}


_PRE_CAPTURE_TRIGGER_RULE = (
    "Before proposing a plan for engineering work in a repository (not study, writing or "
    'personal tasks), run `engmem search "<key terms for the task>"`, adding '
    "`--session <draft-id>` only when `/engmem` created a draft for this task (research mode; "
    "without it that search is unattributed)"
)
_PRE_EXPANSION_TRIGGER_RULE = _PRE_CAPTURE_TRIGGER_RULE + (
    ". For the same engineering tasks with shell access, run `engmem capture show` at task "
    "start and milestones. Follow its mode instructions only for the same store. "
    "If the store changes or the check fails, skip capture. Never publish automatically."
)
_PRE_READ_LIMIT_TRIGGER_RULE = _PRE_EXPANSION_TRIGGER_RULE + (
    " Only if the first search succeeds with no relevant result, retry once (never for exact "
    "searches or errors). Change only the query, using a project synonym or the notes' language. "
    "Keep identifiers. Two searches total per lookup across CLI, MCP and `/engmem`."
)
TRIGGER_RULE = _PRE_READ_LIMIT_TRIGGER_RULE + (
    " Read at most 5 unique documents in all across both searches: the found ones first, then "
    "their `related` ones at depth 1."
)
LEGACY_TRIGGER_RULES = (
    _PRE_READ_LIMIT_TRIGGER_RULE,
    _PRE_EXPANSION_TRIGGER_RULE,
    _PRE_CAPTURE_TRIGGER_RULE,
    'Before proposing a plan, run `engmem search "<key terms for the task>"`',
    'Before proposing a plan, run `engmem search "<key terms for the task>" --session '
    "<draft-id>` (the draft `/engmem` just created; without it the search is unattributed)",
    "Before proposing a plan for engineering work in a repository (not study, writing or "
    'personal tasks), run `engmem search "<key terms for the task>" --session <draft-id>` (the '
    "draft `/engmem` just created; without it the search is unattributed)",
)
_EVERY_TRIGGER_RULE = frozenset((TRIGGER_RULE, *LEGACY_TRIGGER_RULES))


class TriggerRuleOutcome(enum.StrEnum):
    ADDED = "added"
    UPDATED = "updated"
    PRESENT = "present"


_TRIGGER_RULE_NOTES = {
    TriggerRuleOutcome.PRESENT: " (trigger rule already present — not added)",
    TriggerRuleOutcome.UPDATED: " (trigger rule updated to the current wording)",
}

# install's permissive skip-check: matches even a user's own unrelated sentence, safe only because
# it decides "leave alone", never "delete" — uninstall must never key removal off this
TRIGGER_MARKER = "`engmem search"

# the precise marker written just above the rule line, so uninstall removes
# exactly that line; _remove_trigger_rule also recognises the bare
# pre-sentinel TRIGGER_RULE line as a migration fallback for older installs
TRIGGER_SENTINEL = "<!-- engmem-trigger-rule -->"


def _validate_agent(command: str, agent: str) -> int:
    # not argparse choices= — see --role's identical reasoning in cli.py
    if agent in VALID_AGENTS:
        return 0
    fail(f"engmem {command}: unknown agent {agent!r} — valid agents: {', '.join(VALID_AGENTS)}")
    return 2


def _write_template(path: Path, text: str) -> None:
    # staged and replaced, never written in place: a torn template no longer matches its digest,
    # so the next install would keep it as the user's edit instead of repairing it
    replace_user_file(path, text)


def _ensure_store(store: Path) -> None:
    ensure_directory(store / "sessions", "store directory")
    _git_init(store, "the store")


def _git_init(directory: Path, what: str) -> None:
    """`git init` in `directory` unless it already has a `.git`; `what` names it in the error."""
    if (directory / ".git").exists():
        return
    try:
        subprocess.run(
            ["git", "init"], cwd=directory, check=True, capture_output=True, text=True,
            # decoded as UTF-8 whatever the locale; `replace` so a byte in another charset cannot
            # raise before the failure is reported
            encoding="utf-8", errors="replace",
        )
    except FileNotFoundError as exc:
        raise SetupError(
            f"`git` not found on PATH — {what} must be a git repository. "
            "Install git and re-run."
        ) from exc
    except OSError as exc:
        # a `git` on PATH that cannot be executed at all: exec raises PermissionError here,
        # not FileNotFoundError, and it is still the user's environment, not a bug
        raise SetupError(f"cannot run `git init` in {directory}: {exc}") from exc
    except subprocess.CalledProcessError as exc:
        raise SetupError(f"`git init` failed in {directory}: {exc.stderr.strip()}") from exc


def _stamp_after_front_matter(content: str, stamp: str) -> str:
    # must not precede the YAML front matter: Claude Code only parses it when
    # --- is the file's very first line
    lines = content.splitlines(keepends=True)
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                return "".join(lines[: i + 1]) + stamp + "\n" + "".join(lines[i + 1 :])
    return stamp + "\n" + content


# where install puts its new version of a template the user edited, for them to compare; not
# `.md`, so no client loads it as a command or a skill
PENDING_SUFFIX = ".engmem-new"


def pending_path(path: Path) -> Path:
    return path.with_name(path.name + PENDING_SUFFIX)


def _is_replaceable(path: Path, content: str) -> bool:
    """`path` is absent, or holds a body engmem wrote or is about to write: replacing it loses
    nothing of the user's."""
    try:
        existing, _bom = read_document(path)
    except FileNotFoundError:
        return True
    except UnicodeDecodeError:
        return False
    except OSError as exc:
        raise SetupError(f"cannot read the template {path}: {exc}") from exc
    stamp, body = read_stamp(existing)
    return written_by_engmem(stamp, body) or digest(body) == digest(content)


def pending_is_engmems(pending: Path) -> bool:
    """`pending` is absent, or as an install wrote it: nobody has carried an edit into it."""
    try:
        text, _bom = read_document(pending)
    except FileNotFoundError:
        return True
    except UnicodeDecodeError:
        return False
    except OSError as exc:
        raise SetupError(f"cannot read {pending}: {exc}") from exc
    return written_by_engmem(*read_stamp(text))


@dataclass(frozen=True)
class Conflict:
    pending: Path
    # the user is carrying edits into `pending`, so this install left it as it was too
    merging: bool


def _place_template(
    path: Path, content: str, source_name: str, mode: Mode | None, *, shared: bool = False
) -> Conflict | None:
    """Writes the stamped template over `path`, or, when the user edited `path`, beside it,
    never over a `.engmem-new` the user is editing."""
    if source_name in _HANDOFF_TEMPLATES:
        mode = None
    text = _stamp_after_front_matter(
        content, stamp_line(source_name, __version__, content, mode)
    )
    pending = pending_path(path)
    if shared:
        unedited = shared_skills.matches(pending, source_name, missing_ok=True)
        replaceable = shared_skills.matches(path, source_name, missing_ok=True)
    else:
        unedited = pending_is_engmems(pending)
        replaceable = _is_replaceable(path, content)
    if not replaceable:
        if not unedited:
            return Conflict(pending, merging=True)
        _write_template(pending, text)
        return Conflict(pending, merging=False)
    _write_template(path, text)
    if unedited:
        try:
            # left by an earlier install whose conflict the user has since resolved
            pending.unlink(missing_ok=True)
        except OSError as exc:
            raise SetupError(
                f"cannot remove {pending}, left by an earlier install: {exc}"
            ) from exc
    return None


def _template_source(source_name: str) -> str:
    folder = resources.files("engmem") / "templates"
    if source_name in _HANDOFF_TEMPLATES:
        folder = folder / "handoff"
    return (folder / source_name).read_text(encoding="utf-8")


def _file_copy(source_name: str, mode: Mode | None) -> str:
    """The template as a file copy, never the MCP prompt; `mode` None keeps both modes."""
    return render(_template_source(source_name), mcp=False, mode=mode)


def copy_mode(agent: str, local: bool) -> Mode | None:
    """The mode a copy is rendered for: the saved one for a copy under the user's home, None for
    a project copy other people read, or when the saved mode cannot be read."""
    if _repo_scoped(agent, local):
        return None
    try:
        return effective_mode()
    except ModeSettingError:
        return None


def _install_templates(
    dest_dir: Path, install_map: dict[str, str], mode: Mode | None
) -> list[Conflict]:
    ensure_directory(dest_dir, "templates directory")
    placed = (
        _place_template(
            dest_dir / installed_name, _file_copy(source_name, mode), source_name, mode
        )
        for source_name, installed_name in install_map.items()
    )
    return [pending for pending in placed if pending is not None]


def _to_skill_front_matter(content: str, skill_name: str) -> str:
    # Copilot and Codex skills require a name: field and have no argument-hint concept
    lines = content.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise ValueError(f"template for skill '{skill_name}' does not open with YAML front matter")
    closing = next(
        (i for i in range(1, len(lines)) if lines[i].strip() == "---"), None
    )
    if closing is None:
        raise ValueError(f"template for skill '{skill_name}' has an unclosed front matter block")
    body = [line for line in lines[1:closing] if not line.startswith("argument-hint:")]
    front_matter = ["---\n", f"name: {skill_name}\n", *body, "---\n"]
    return "".join(front_matter) + "".join(lines[closing + 1 :])


def _copilot_cli_skill_body(content: str) -> str:
    for dotted, hyphenated in COPILOT_CLI_COMMAND_RENAMES:
        content = content.replace(dotted, hyphenated)
    return content


def _shared_skill_body(content: str) -> str:
    content = content.replace(*CODEX_ARGUMENTS_PLACEHOLDER)
    content = CODEX_COMMAND_REFERENCE.sub(
        lambda match: "engmem" + match.group(1).replace(".", "-"), content
    )
    return re.sub(
        r"^# (engmem[\w-]*).*", r"\g<0>\n\nIn Codex, use `$\1` to invoke this skill.",
        content, count=1, flags=re.MULTILINE,
    )


_SKILL_BODY_REWRITES = {
    "copilot-cli": _copilot_cli_skill_body,
    "codex": _shared_skill_body,
    "skills": _shared_skill_body,
}


def _template_body(agent: str, source_name: str, mode: Mode | None) -> str:
    content = _file_copy(source_name, mode)
    if agent not in _SKILL_AGENTS:
        return content
    return _to_skill_front_matter(
        _SKILL_BODY_REWRITES[agent](content), _SKILL_AGENTS[agent][source_name]
    )


def _install_skill_templates(skills_root: Path, agent: str, mode: Mode | None) -> list[Conflict]:
    conflicts = []
    for source_name, skill_name in _SKILL_AGENTS[agent].items():
        content = _template_body(agent, source_name, mode)
        skill_dir = skills_root / skill_name
        ensure_directory(skill_dir, "skill directory")
        pending = _place_template(
            skill_dir / "SKILL.md", content, source_name, mode, shared=agent in _SHARED
        )
        if pending is not None:
            conflicts.append(pending)
    return conflicts


def _with_current_trigger_rule(text: str) -> tuple[str, bool]:
    lines = text.splitlines(keepends=True)
    updated = False
    for i, line in enumerate(lines):
        if line.strip() not in LEGACY_TRIGGER_RULES:
            continue
        body = line.rstrip("\r\n")
        indent = body[: len(body) - len(body.lstrip())]
        lines[i] = indent + TRIGGER_RULE + line[len(body):]
        updated = True
    return "".join(lines), updated


def _append_trigger_rule(instructions_file: Path) -> TriggerRuleOutcome:
    """Updates a wording engmem itself wrote, adds the sentinel-anchored rule, or leaves a file
    already carrying `TRIGGER_MARKER` alone — see contracts/install.md."""
    existing, bom = read_user_file(instructions_file) if instructions_file.exists() else ("", b"")
    migrated, updated = _with_current_trigger_rule(existing)
    if updated:
        replace_user_file(instructions_file, migrated, bom)
        return TriggerRuleOutcome.UPDATED
    if TRIGGER_MARKER in existing:
        return TriggerRuleOutcome.PRESENT
    ensure_directory(instructions_file.parent, "instructions directory")
    # the file's own line ending, not this platform's: LF appended to a CRLF file leaves it
    # with both, and the whole file then reads as changed under `core.autocrlf`
    newline = newline_of(existing) or "\n"
    prefix = existing if not existing or existing.endswith(("\n", "\r")) else existing + newline
    replace_user_file(
        instructions_file,
        prefix + TRIGGER_SENTINEL + newline + TRIGGER_RULE + newline,
        bom,
    )
    return TriggerRuleOutcome.ADDED


def _unlink_reporting_failure(path: Path) -> bool:
    # one locked/unreadable file must not abort the whole uninstall
    try:
        path.unlink()
        return True
    except OSError as exc:
        print(f"error: could not remove {path}: {exc}", file=sys.stderr)
        return False


def _remove_pending(path: Path) -> None:
    """The new version an install left beside `path`: engmem's file, gone with the rest, unless
    the user has been carrying edits into it."""
    pending = pending_path(path)
    if not pending.is_file():
        return
    try:
        unedited = pending_is_engmems(pending)
    except SetupError as exc:
        print(f"error: could not check {pending}: {exc}", file=sys.stderr)
        return
    if not unedited:
        print(f"kept {pending}: it holds edits you made, not engmem's text")
        return
    _unlink_reporting_failure(pending)


def _keep_foreign_handoff(path: Path, source: str) -> bool:
    if source not in _HANDOFF_TEMPLATES:
        return False
    try:
        stamp, _ = read_stamp(read_document(path)[0])
    except (OSError, ValueError):
        stamp = None
    if stamp and stamp.name == source.removesuffix(".md"):
        return False
    print(f"kept {path}: no matching engmem template stamp")
    return True


def _remove_files(paths: Iterable[Path]) -> tuple[int, int]:
    removed = failed = 0
    for path in paths:
        _remove_pending(path)
        if not path.is_file() or _keep_foreign_handoff(path, path.name):
            continue
        if _unlink_reporting_failure(path):
            removed += 1
        else:
            failed += 1
    return removed, failed


def _remove_skill_dirs(skills_root: Path, agent: str) -> tuple[int, int]:
    removed = failed = 0
    for source, skill_name in _SKILL_AGENTS[agent].items():
        skill_dir = skills_root / skill_name
        skill_file = skill_dir / "SKILL.md"
        _remove_pending(skill_file)
        if not skill_file.is_file() or _keep_foreign_handoff(skill_file, source):
            continue
        if not _unlink_reporting_failure(skill_file):
            failed += 1
            continue
        # prune only if now empty — a user may keep their own files alongside
        try:
            if not any(skill_dir.iterdir()):
                skill_dir.rmdir()
        except OSError:
            pass
        removed += 1
    return removed, failed


def _remove_trigger_rule(instructions_file: Path) -> int:
    """Drops exactly the lines engmem wrote, keyed off the sentinel rather than the broader
    `TRIGGER_MARKER`."""
    if not instructions_file.is_file():
        return 0
    existing, bom = read_user_file(instructions_file)
    lines = existing.splitlines(keepends=True)
    kept: list[str] = []
    dropped = 0
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if stripped == TRIGGER_SENTINEL:
            dropped += 1
            i += 1
            if i < len(lines) and lines[i].strip() in _EVERY_TRIGGER_RULE:
                dropped += 1
                i += 1
            continue
        if stripped in _EVERY_TRIGGER_RULE:
            dropped += 1
            i += 1
            continue
        kept.append(lines[i])
        i += 1
    if dropped:
        replace_user_file(instructions_file, "".join(kept), bom)
    return dropped


def _remove_trigger_rule_reporting_failure(instructions_file: Path | None) -> tuple[int, bool]:
    # an unwritable instructions file must not abort the uninstall and take the summary of what
    # was already removed with it
    if instructions_file is None:
        return 0, False
    try:
        return _remove_trigger_rule(instructions_file), False
    except SetupError as exc:
        fail(str(exc))
        return 0, True


def _repo_scoped(agent: str, local: bool) -> bool:
    return agent == "copilot-ide" or local


def _cwd_is_repo_scoped(args: argparse.Namespace) -> bool:
    return _repo_scoped(args.agent, args.local)


def _reject_non_repo_cwd(command: str) -> int:
    fail(
        f"engmem {command}: {Path.cwd()} is not a git repository root — "
        f"expected a `.git` directory here. Run this command from the root "
        f"of the repository you want to configure."
    )
    return 2


# agents whose artifacts always live under $HOME; --local cannot be honoured for these
_HOME_SCOPED_AGENTS = {
    "claude-desktop": "its config file always lives under the user's home directory",
    "copilot-cli": "Copilot CLI loads skills only from ~/.copilot/skills",
    "codex": "engmem wires Codex through ~/.agents/skills and $CODEX_HOME",
    "skills": "shared skills live under ~/.agents/skills",
    "chatgpt": "ChatGPT's connector lives in the ChatGPT workspace",
}

# agents whose installed artifacts are SKILL.md directories, not flat template files
_SKILL_AGENTS = {"copilot-cli": COPILOT_CLI_SKILL_MAP, **dict.fromkeys(_SHARED, CODEX_SKILL_MAP)}
# agents wired through an MCP server entry; the first two write no templates at all
_MCP_ONLY_AGENTS = ("claude-desktop", "chatgpt")
_MCP_AGENTS = tuple(MCP_CONFIGS)


def _reject_local_home_scoped(command: str, agent: str) -> int:
    fail(
        f"engmem {command}: --local has no effect with --agent {agent} — "
        f"{_HOME_SCOPED_AGENTS[agent]}, never inside a project. Drop --local."
    )
    return 2


def _agent_command_dir(agent: str, local: bool) -> Path | None:
    """An agent mode's template directory, or None for the MCP-only agents."""
    if agent == "claude":
        return (Path.cwd() if local else Path.home()) / ".claude" / "commands"
    if agent == "copilot-ide":
        return Path.cwd() / ".github" / "prompts"
    if agent == "copilot-cli":
        return Path.home() / ".copilot" / "skills"
    if agent in _SHARED:
        return Path.home() / ".agents" / "skills"
    return None


def _agent_instructions_file(agent: str, local: bool) -> Path | None:
    """The trigger-rule file for an agent mode, or None where the mode writes none."""
    if agent == "claude":
        # --local puts it at the project root, which is where Claude Code reads a
        # project's CLAUDE.md from; the global one lives inside ~/.claude
        return Path.cwd() / "CLAUDE.md" if local else Path.home() / ".claude" / "CLAUDE.md"
    if agent == "copilot-ide":
        return Path.cwd() / ".github" / "copilot-instructions.md"
    if agent == "codex":
        return codex_home() / "AGENTS.md"
    return None


def _agent_targets(args: argparse.Namespace) -> tuple[list[Path], Path | None]:
    instructions = _agent_instructions_file(args.agent, args.local)
    dest_dir = _agent_command_dir(args.agent, args.local)
    install_map = _AGENT_TEMPLATE_MAPS.get(args.agent)
    if dest_dir is None or install_map is None:
        return [], instructions
    return [dest_dir / name for name in install_map.values()], instructions


def _template_paths_for_agent(agent: str, local: bool) -> dict[Path, str]:
    """Installed path to bundled source, independent of the installed file's stamp."""
    dest = _agent_command_dir(agent, local)
    if dest is None:
        return {}
    if agent in _SKILL_AGENTS:
        return {dest / name / "SKILL.md": src for src, name in _SKILL_AGENTS[agent].items()}
    return {dest / name: src for src, name in _AGENT_TEMPLATE_MAPS[agent].items()}


def _shared_files() -> dict[Path, str]:
    files = _template_paths_for_agent("skills", local=False)
    return {**files, **{pending_path(path): src for path, src in files.items()}}


def _shared_agents() -> tuple[str, ...]:
    root = _agent_command_dir("skills", local=False)
    try:
        owners = shared_skills.read_owners(root)
        if owners is None:
            files = _template_paths_for_agent("skills", local=False)
            return ("codex",) if any(shared_skills.matches(p, s) for p, s in files.items()) else ()
        if "skills" in owners:
            return ("skills",)
        return ("codex",)
    except SetupError:
        return ()


def _remove_shared(agent: str) -> tuple[int, int, bool]:
    root = _agent_command_dir(agent, local=False)
    if not root.exists():
        return 0, 0, False
    files = _shared_files()
    owners = shared_skills.inspect_owners(root, files, TRIGGER_SENTINEL)
    owner = shared_skills.owner(agent, owners)
    if owner not in owners:
        return 0, 0, False
    owners.remove(owner)
    if owners:
        shared_skills.save_owners(root, owners)
        return 0, 0, True
    removed = failed = 0
    for path, source in files.items():
        if not path.is_file():
            continue
        if not shared_skills.matches(path, source):
            print(f"kept {path}: no matching unedited engmem template")
            continue
        if not _unlink_reporting_failure(path):
            failed += 1
            continue
        removed += 1
        try:
            path.parent.rmdir()
        except OSError:
            pass
    if not failed:
        shared_skills.save_owners(root, owners)
    return removed, failed, False


def agents_installed_for_another_mode(mode: Mode) -> list[str]:
    """The agents whose copies under the user's home were rendered for a mode other than `mode`;
    a copy keeping both modes, or one engmem cannot read, names none."""
    found = []
    for agent in ("claude", "copilot-cli", *_shared_agents()):
        for path in _template_paths_for_agent(agent, local=False):
            try:
                text, _bom = read_document(path, depth=4 if agent in _SHARED else None)
            except (OSError, UnicodeDecodeError):
                continue
            stamp, _body = read_stamp(text)
            if stamp is not None and stamp.mode is not None and stamp.mode != mode:
                found.append(agent)
                break
    return found


def _other_agents_with_files_present(args: argparse.Namespace) -> list[str]:
    present = [
        agent
        for agent in ("claude", "copilot-ide", "copilot-cli", *_shared_agents())
        if agent != args.agent
        and any(p.is_file() for p in _template_paths_for_agent(agent, args.local))
    ]
    if args.agent != "claude-desktop" and claude_desktop_entry_present():
        present.append("claude-desktop")
    if args.agent != "codex" and "codex" not in present and codex_mcp_block_present():
        present.append("codex")
    return present


def cmd_uninstall(args: argparse.Namespace) -> int:
    invalid = _validate_agent("uninstall", args.agent)
    if invalid:
        return invalid
    if args.local and args.agent in _HOME_SCOPED_AGENTS:
        return _reject_local_home_scoped("uninstall", args.agent)
    if _cwd_is_repo_scoped(args) and not (Path.cwd() / ".git").is_dir():
        return _reject_non_repo_cwd("uninstall")

    try:
        with shared_skills.installation_lock() if args.agent in _SHARED else nullcontext():
            return _run_uninstall(args)
    except SetupError as exc:
        fail(f"engmem uninstall: {exc}")
        return 2


def _run_uninstall(args: argparse.Namespace) -> int:
    # resolved before anything is removed: a saved choice that cannot be read stops the command
    # while there is still nothing to report half-done
    store = resolve_store(args.store)
    template_paths, instructions = _agent_targets(args)

    entries_removed = entries_failed = hooks_removed = hooks_failed = 0
    hook_notes: list[str] = []
    retained = False
    if args.agent in _SHARED:
        removed, failed, retained = _remove_shared(args.agent)
    elif args.agent in _SKILL_AGENTS:
        removed, failed = _remove_skill_dirs(
            _agent_command_dir(args.agent, args.local), args.agent
        )
    elif args.agent in ("claude-desktop", "chatgpt"):
        removed = failed = 0
    else:
        removed, failed = _remove_files(template_paths)
    if args.agent == "claude-desktop":
        entries_removed, entries_failed = uninstall_claude_desktop()
    elif args.agent == "codex":
        entries_removed, entries_failed = uninstall_codex_mcp()
    elif args.agent == "claude":
        hooks_removed, hooks_failed, hook_notes = uninstall_hook(args.local)

    rule_lines, rule_failed = _remove_trigger_rule_reporting_failure(instructions)

    incomplete = bool(failed or entries_failed or hooks_failed) or rule_failed
    # the verb itself must carry the outcome for a reader who stops at line one
    summary_verb = "engmem uninstall incomplete" if incomplete else "engmem uninstalled"
    removed_parts = [
        *([f"{removed} template file(s) removed"] if args.agent not in _MCP_ONLY_AGENTS else []),
        *([f"{entries_removed} config entry(ies) removed"] if args.agent in _MCP_AGENTS else []),
        f"{rule_lines} trigger rule line(s) removed",
        *([f"{hooks_removed} hook(s) removed"] if hooks_removed else []),
    ]
    print(f"{summary_verb}: {', '.join(removed_parts)}, agent={args.agent}")
    if failed:
        print(f"{failed} template file(s) could not be removed — see stderr; re-run to retry")
    if entries_failed:
        print(f"{entries_failed} config entry(ies) could not be removed — see stderr; re-run to retry")
    if rule_failed:
        print(
            f"the trigger rule could not be removed from {instructions} — "
            f"see stderr; re-run to retry"
        )
    if hooks_failed:
        print("the SessionStart hook could not be removed — see stderr; re-run to retry")
    for note in hook_notes:
        print(note)
    if args.agent == "chatgpt":
        print(
            "the ChatGPT connector lives in your ChatGPT workspace: stop `tunnel-client` and "
            "delete the engmem app under Settings -> Apps & Connectors"
        )
    elif retained:
        print("kept shared skills for another installation")
    elif removed + entries_removed + hooks_removed == 0 and not incomplete:
        # nothing found for the requested agent — worth a nudge before the
        # user concludes engmem was never installed
        other_agents = _other_agents_with_files_present(args)
        if other_agents:
            print(
                f"note: no {args.agent} files were found, but files for "
                f"{', '.join(other_agents)} are present — pass --agent to match "
                f"the mode you installed with if this wasn't what you meant"
            )
    print(f"store left untouched: {store}  (your documents — remove it yourself if you want)")
    return 2 if incomplete else 0


def cmd_install(args: argparse.Namespace) -> int:
    invalid = _validate_agent("install", args.agent)
    if invalid:
        return invalid
    if args.local and args.agent in _HOME_SCOPED_AGENTS:
        return _reject_local_home_scoped("install", args.agent)
    hooks_refusal = reject_hooks_flag(args.agent) if args.hooks else None
    if hooks_refusal:
        fail(f"engmem install: {hooks_refusal}")
        return 2
    if _cwd_is_repo_scoped(args) and not (Path.cwd() / ".git").is_dir():
        return _reject_non_repo_cwd("install")

    try:
        with shared_skills.installation_lock() if args.agent in _SHARED else nullcontext():
            return _run_install(args)
    except SetupError as exc:
        fail(f"engmem install: {exc}")
        return 2


def _profile_snapshot(agent: str, local: bool) -> dict[Path, tuple[int, int, int] | None]:
    paths = set(_template_paths_for_agent(agent, local))
    paths.update(pending_path(path) for path in list(paths))
    if instructions := _agent_instructions_file(agent, local):
        paths.add(instructions)
    if agent == "codex":
        paths.add(codex_config_path())
    if agent == "claude-desktop":
        paths.add(claude_desktop_config_path())
    if agent in _SHARED:
        paths.add(_agent_command_dir(agent, local) / shared_skills.RECEIPT)
    snapshot = {}
    for path in sorted(paths):
        try:
            info = path.lstat()
        except FileNotFoundError:
            snapshot[path] = None
        except OSError:
            continue
        else:
            snapshot[path] = (info.st_ino, info.st_size, info.st_mtime_ns)
    return snapshot


def _run_install(args: argparse.Namespace) -> int:
    choice = locate_store(args.store)
    store = choice.path
    explicit_store = choice.source is StoreSource.FLAG
    kept = Kept()
    before = _profile_snapshot(args.agent, args.local)
    _ensure_store(store)

    trigger_outcome: TriggerRuleOutcome | None = None
    codex_outcome: CodexMcpOutcome | None = None
    conflicts: list[Conflict] = []
    # the one step that can refuse goes first, so a refusal leaves nothing (as Codex's config)
    hook_lines = install_hook(args.local) if args.hooks else []
    mode = copy_mode(args.agent, args.local)
    if args.agent in ("claude", "copilot-ide"):
        conflicts = _install_templates(
            _agent_command_dir(args.agent, args.local), _AGENT_TEMPLATE_MAPS[args.agent], mode
        )
        trigger_outcome = _append_trigger_rule(
            _agent_instructions_file(args.agent, args.local)
        )
    elif args.agent == "claude-desktop":
        # no commands directory, no instructions file — only the MCP config entry
        kept = install_claude_desktop(store, explicit_store=explicit_store)
    elif args.agent == "copilot-cli":
        # skills are self-invoked, no global-instructions file to append to
        conflicts = _install_skill_templates(
            _agent_command_dir("copilot-cli", args.local), "copilot-cli", mode
        )
    elif args.agent in _SHARED:
        root = _agent_command_dir(args.agent, args.local)
        owners = shared_skills.inspect_owners(root, _shared_files(), TRIGGER_SENTINEL)
        if args.agent == "codex":
            codex_outcome, kept = install_codex_mcp(store, explicit_store=explicit_store)
        owners.add(shared_skills.owner(args.agent, owners))
        shared_skills.save_owners(root, owners)
        conflicts = _install_skill_templates(root, args.agent, mode)
        if args.agent == "codex":
            trigger_outcome = _append_trigger_rule(_agent_instructions_file("codex", args.local))

    trigger_note = _TRIGGER_RULE_NOTES.get(trigger_outcome, "")
    # the verb itself carries the outcome for a reader who stops at line one
    verb = "engmem install incomplete" if conflicts else "engmem installed"
    label = "CLI store" if kept.route else "store"
    print(f"{verb}: {label}={store}, agent={args.agent}{trigger_note}")
    for path, state in _profile_snapshot(args.agent, args.local).items():
        if path in before and state is not None and before[path] != state:
            action = "created" if before[path] is None else "updated"
            print(f"{action}: {path}")
    if kept.workspace:
        print(
            "The MCP server kept its --workspace setting. "
            f"Run `engmem install --agent {args.agent} --store PATH` to replace it."
        )
    if kept.client_route:
        print(
            "The MCP server kept its store selection, which depends on the client environment. "
            f"Run `engmem install --agent {args.agent} --store PATH` to replace it."
        )
    if kept.launcher:
        print(
            "The MCP server kept its launcher. Install changed only the engmem options after it "
            "and did not check the program it starts."
        )
    for conflict in conflicts:
        print(_conflict_note(conflict))
    for line in hook_lines:
        print(line)
    if codex_outcome is not None:
        print(f"{CODEX_MCP_NOTES[codex_outcome]} in {codex_config_path()}")
        override = codex_home() / "AGENTS.override.md"
        if override.exists():
            print(
                f"note: Codex reads {override} instead of AGENTS.md, so the trigger rule will "
                f"not load — copy it there by hand"
            )
        print(
            f"note: under Codex's default workspace-write sandbox `engmem` cannot write to "
            f"{store} — add it to [sandbox_workspace_write] writable_roots, or approve each write "
            f"when Codex asks"
        )
    if args.agent == "chatgpt":
        print_chatgpt_steps(store)
        return 0
    note = None if kept.route else _store_note(store, args.agent, codex_outcome)
    if note is not None:
        print(note)
    return 2 if conflicts else 0


def _conflict_note(conflict: Conflict) -> str:
    pending = conflict.pending
    edited = pending.with_name(pending.name.removesuffix(PENDING_SUFFIX))
    if conflict.merging:
        return (
            f"conflict: {edited} was edited after engmem installed it, and {pending} holds "
            f"edits you are carrying into it, so both were left as they are. Move "
            f"{pending.name} over {edited.name} when it is ready; to start again from this "
            f"version's template, delete {pending.name} and re-run install"
        )
    return (
        f"conflict: {edited} was edited after engmem installed it, so it was left as it is; "
        f"this version's template is beside it, {pending}. Compare the two, carry any edit "
        f"you want to keep into {pending.name}, then move it over {edited.name}. Until then "
        f"{edited.name} keeps the workflow it was installed with; a file you keep editing is "
        f"compared again on every install"
    )


def _store_note(store: Path, agent: str, codex_outcome: CodexMcpOutcome | None) -> str | None:
    who = (
        "engmem commands run without --store"
        if agent == "claude-desktop"
        else "The installed templates and engmem commands run without --store"
    )
    try:
        later = locate_store(None)
    except StoreSettingError as exc:
        return f"note: {who} will stop with an error until the store selection is fixed: {exc}"
    if store.resolve() == later.path.resolve():
        return None

    if codex_outcome is CodexMcpOutcome.FOREIGN:
        effect = "Codex's existing MCP entry is unchanged"
    elif codex_outcome is not None or agent == "claude-desktop":
        client = "Claude Desktop" if agent == "claude-desktop" else "Codex"
        effect = f"{client}'s MCP entry launches the server with --store {store}"
    else:
        effect = "--store is used by this install only"

    if later.source is StoreSource.WORKSPACE:
        action = "Check `engmem workspace list` and the current project binding"
    elif later.source is StoreSource.ENV:
        action = f"Set ENGMEM_HOME to {store} to use this store"
    else:
        action = f"Run `engmem store set {shell_argument(str(store))}` to make it their store"
    return f"note: {effect}. {who} use {later.path} ({later.source}). {action}."
