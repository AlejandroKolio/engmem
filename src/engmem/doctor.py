"""Check one agent's setup and probe session writes. See contracts/doctor.md."""

from __future__ import annotations

import argparse
import enum
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from datetime import datetime
from dataclasses import dataclass
from pathlib import Path

from engmem import __version__, cache, confined, shared_skills
from engmem.identity import build_id as _build_id, runtime_info, valid_nonce, valid_reply
from engmem.install import (
    _agent_command_dir,
    _agent_instructions_file,
    copy_mode,
    _HOME_SCOPED_AGENTS,
    LEGACY_TRIGGER_RULES,
    pending_path,
    _reject_local_home_scoped,
    _repo_scoped,
    _SHARED,
    _shared_files,
    _SKILL_AGENTS,
    _template_body,
    _template_paths_for_agent,
    TRIGGER_MARKER,
    TRIGGER_RULE,
    TRIGGER_SENTINEL,
    _validate_agent,
)
from engmem.checkpoints import held_task_locks, probe_checkpoint_write
from engmem.integrity import integrity_errors
from engmem.spine import load_store
from engmem.mcp_clients import (
    CLIENT_HOME_NOTE,
    CLIENT_REGISTRY_NOTE,
    OPAQUE_NOTE,
    codex_config_path,
    codex_home,
    detect_claude_desktop,
    detect_codex,
    MCP_CONFIGS,
    mcp_wiring,
    McpWiring,
    parse_toml,
    PUBLIC_BRIDGE_STATUS,
    rewire_action,
    shell_argument,
    TUNNEL_BRIDGE_STATUS,
    wiring_verdict,
    WiringVerdict,
)
from engmem.user_files import read_user_file, SetupError
from engmem.executables import on_path
from engmem.output import _escape_controls
from engmem.runtime import (
    StoreChoice,
    StoreSettingError,
    StoreSource,
    default_store,
    locate_store,
    saved_store,
    source_description,
)
from engmem.settings import Mode
from engmem.staging import discard, read_document, stage
from engmem.template_stamps import digest, read_stamp, workflow_for, written_by_engmem

_PROBE_SECONDS = 15.0
_PROBE_OUTPUT_BYTES = 64 * 1024
_PROBE_TARGET = "engmem-doctor-probe.md"
# the agents whose templates or skills run `engmem` as a shell command
_SHELL_AGENTS = ("claude", "copilot-ide", "copilot-cli", "codex", "skills")
_CLIENT_NAMES = {
    "claude": "Claude Code",
    "copilot-ide": "Copilot in the IDE",
    "copilot-cli": "Copilot CLI",
    "claude-desktop": "Claude Desktop",
    "codex": "Codex",
    "skills": "your agent",
    "chatgpt": "the ChatGPT bridge's engmem server",
}


MAX_LOCKS_SHOWN = 10


class Status(enum.StrEnum):
    OK = "ok"
    WARNING = "warning"
    ERROR = "error"
    UNVERIFIED = "unverified"


@dataclass(frozen=True)
class Finding:
    status: Status
    subject: str
    detail: str

    def __str__(self) -> str:
        return f"{self.status}: {self.subject}: {self.detail}"


def _cause(exc: OSError) -> str:
    return f"{type(exc).__name__}: {exc.strerror or exc}"


def _install_command(agent: str, local: bool, store: Path | None) -> str:
    command = f"engmem install --agent {agent}{' --local' if local else ''}"
    return command if store is None else f"{command} --store {shell_argument(str(store))}"


def _managed_pin(wiring: McpWiring) -> Path | None:
    store = wiring.store
    if not wiring.managed or wiring.workspace or store is None:
        return None
    return store if store.is_absolute() and "\0" not in str(store) else None


def _unique_fields(pairs: list[tuple]) -> dict:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate field")
    return fields


def _check_runtime(nonce: str, explicit: str | None) -> int:
    if not valid_nonce(nonce):
        print("unverified: mcp runtime: invalid nonce")
        return 2
    if sys.stdin is None or sys.stdin.isatty():
        print("unverified: mcp runtime: pipe the JSON from engmem_runtime_info to stdin")
        return 2
    try:
        text = sys.stdin.read(4097)
        if len(text) > 4096:
            raise ValueError("oversized response")
        reply = json.loads(text, object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError, OSError):
        reply = None
    if not valid_reply(reply):
        print("unverified: mcp runtime: expected the JSON object from engmem_runtime_info")
        return 2
    local = runtime_info(locate_store(explicit).path, _build_id(), nonce)
    for field in ("nonce", "version", "build", "store_key"):
        if not local[field] or not reply[field]:
            print(f"unverified: mcp runtime: {field} unavailable")
            return 1
        if reply[field] != local[field]:
            print(f"error: mcp runtime: {field} mismatch")
            return 1
    print(f"ok: mcp runtime: engmem {__version__} build={local['build']}, nonce and store match")
    return 0


def _report_task_locks(store: Path) -> None:
    try:
        locks = held_task_locks(store)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"warning: checkpoint locks: not checked — {_escape_controls(exc)}")
        return
    if not locks:
        return
    print(
        f"warning: checkpoint locks: {len(locks)} for this worktree in {_escape_controls(store)} — a "
        "save or completion may be running, or one was interrupted. Saves of these tasks wait for "
        "it. Check again, and remove one only if no engmem process is running"
    )
    for name in locks[:MAX_LOCKS_SHOWN]:
        print(f"  {_escape_controls(name)}")
    if len(locks) > MAX_LOCKS_SHOWN:
        print(f"  {len(locks) - MAX_LOCKS_SHOWN} more not shown")


def _agent_hint(store: str | None) -> str | None:
    try:
        clients = [
            agent for agent in ("claude", "copilot-ide", "copilot-cli")
            if any(path.is_file() for path in _template_paths_for_agent(agent, local=False))
        ]
        if detect_claude_desktop():
            clients.append("claude-desktop")
        owners = shared_skills.read_owners(_agent_command_dir("skills", local=False)) or set()
        if "skills" in owners:
            clients.append("skills")
        if detect_codex() or (owners and shared_skills.owner("codex", owners) in owners):
            clients.append("codex")
    except (OSError, SetupError) as exc:
        return f"{exc} — choose the client explicitly with --agent"

    suffix = f" --store {shell_argument(store)}" if store is not None else ""
    if not clients and owners:
        return f"restore the original CODEX_HOME and run `engmem doctor --agent codex{suffix}`"
    if not clients or clients == ["claude"]:
        return None
    choices = " or ".join(f"`engmem doctor --agent {agent}{suffix}`" for agent in clients)
    if len(clients) > 1:
        return f"multiple clients detected — choose one with {choices}"
    return f"detected {clients[0]} — select this client with {choices}"


def cmd_doctor(args: argparse.Namespace) -> int:
    if args.checkpoint:
        if args.agent is not None or args.local or args.integrity or args.check_runtime is not None:
            print("error: --checkpoint accepts only --store")
            return 2
        try:
            folder = probe_checkpoint_write(args.store)
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"error: checkpoint {_escape_controls(exc)}")
            return 1
        print(f"ok: checkpoint write: {_escape_controls(folder)} — lock and file created and removed")
        _report_task_locks(folder.parent)
        return 0
    if args.check_runtime is not None:
        if args.agent is not None or args.local or args.integrity:
            print("error: --check-runtime cannot be combined with --agent, --local or --integrity")
            return 2
        return _check_runtime(args.check_runtime, args.store)
    if args.integrity:
        store = locate_store(args.store).path
        issues = integrity_errors(store)
        print(f"engmem doctor --integrity: {len(issues)} error(s) in {_escape_controls(store)}")
        for issue in issues:
            print(f"error: {_escape_controls(issue)}")
        return 1 if issues else 0
    if args.agent is None and not args.local:
        hint = _agent_hint(args.store)
        if hint:
            print(f"error: engmem doctor: {_escape_controls(hint)}")
            return 2
    agent = args.agent if args.agent is not None else "claude"
    invalid = _validate_agent("doctor", agent)
    if invalid:
        return invalid
    if args.local and agent in _HOME_SCOPED_AGENTS:
        return _reject_local_home_scoped("doctor", agent)
    findings = diagnose(agent, args.local, args.store)
    counts = {status: sum(f.status is status for f in findings) for status in Status}
    print(
        f"engmem doctor --agent {agent}: {counts[Status.ERROR]} error(s), "
        f"{counts[Status.WARNING]} warning(s), {counts[Status.UNVERIFIED]} unverified"
    )
    for finding in findings:
        print(finding)
    return 1 if counts[Status.ERROR] else 0


def diagnose(agent: str, local: bool, explicit: str | None) -> list[Finding]:
    findings, choice = _store_findings(explicit)
    if choice is not None:
        findings += _sessions_findings(choice, agent, local)
        findings += _private_copy_findings(choice.path)
    findings.append(
        Finding(Status.OK, "engmem", f"{__version__}, this command runs from {sys.executable}")
    )
    mcp, repair_store = _mcp_findings_and_repair_store(agent, choice)
    install = _install_command(agent, local, repair_store)
    if agent in _SHELL_AGENTS:
        findings.append(_shell_engmem_finding(agent, install))
    findings += _template_findings(agent, local, install)
    if agent in _SHARED:
        findings += _shared_skill_findings(agent, install)
    findings += _trigger_rule_findings(agent, local, install)
    findings += mcp
    if agent == "chatgpt":
        if choice is not None:
            findings.append(_assumed_runtime(agent, choice.path))
        findings += _bridge_findings()
    else:
        findings.append(_sandbox_finding(agent, choice))
    return findings


def _store_findings(explicit: str | None) -> tuple[list[Finding], StoreChoice | None]:
    try:
        choice = locate_store(explicit)
    except StoreSettingError as exc:
        return [Finding(Status.ERROR, "store", str(exc))], None
    findings = [Finding(Status.OK, "store", f"{choice.path} — source: {source_description(choice)}")]
    if choice.source not in (StoreSource.FLAG, StoreSource.ENV):
        return findings, choice
    without = "without ENGMEM_HOME"
    if choice.source is StoreSource.FLAG:
        try:
            fallback = locate_store(None)
        except StoreSettingError as exc:
            findings.append(Finding(Status.ERROR, "store", f"without --store — {exc}"))
            return findings, choice
        if os.path.realpath(fallback.path) != os.path.realpath(choice.path):
            findings.append(Finding(
                Status.WARNING, "store",
                f"without --store, this shell uses {fallback.path} in this directory, "
                f"source: {source_description(fallback)}",
            ))
        if fallback.source is not StoreSource.ENV:
            return findings, choice
        without = "without --store or ENGMEM_HOME"
    try:
        saved = saved_store()
    except StoreSettingError as exc:
        findings.append(Finding(
            Status.ERROR, "saved choice",
            f"a client launched {without} cannot resolve the store — {exc}",
        ))
        return findings, choice
    fallback = StoreChoice(saved, StoreSource.SAVED) if saved else StoreChoice(
        default_store(), StoreSource.DEFAULT
    )
    if os.path.realpath(fallback.path) != os.path.realpath(choice.path):
        findings.append(Finding(
            Status.WARNING, "store",
            f"a client launched {without} uses {fallback.path}, source: {source_description(fallback)}",
        ))
    return findings, choice


def _private_copy_findings(store: Path) -> list[Finding]:
    if os.name != "posix":
        return []
    findings = []
    for name in ("telemetry.jsonl", "cost.jsonl", "feedback.jsonl"):
        try:
            mode = (store / name).lstat().st_mode
        except FileNotFoundError:
            continue
        except OSError:
            findings.append(Finding(Status.WARNING, name, "cannot verify private log permissions"))
            continue
        if stat.S_ISREG(mode) and mode & 0o077:
            findings.append(Finding(Status.WARNING, name, "shared log permissions, review mode 0600"))
    root = cache.cache_root()
    try:
        mode = root.lstat().st_mode
        if stat.S_ISDIR(mode) and (mode & 0o077 or any(
            item.lstat().st_mode & 0o077 for item in root.iterdir()
            if item.suffix in {".json", ".tmp"} and not item.is_symlink()
        )):
            findings.append(Finding(
                Status.WARNING, "cache", "shared permissions, review directory 0700 and files 0600"
            ))
    except FileNotFoundError:
        pass
    except OSError:
        findings.append(Finding(Status.WARNING, "cache", "cannot verify private cache permissions"))
    return findings


def _sessions_findings(choice: StoreChoice, agent: str, local: bool) -> list[Finding]:
    sessions = choice.path / "sessions"
    elsewhere = {
        StoreSource.FLAG: "pass the correct --store PATH",
        StoreSource.ENV: "correct ENGMEM_HOME",
        StoreSource.WORKSPACE: "check `engmem workspace list`",
    }.get(choice.source, "run `engmem store set PATH`")
    try:
        names = confined.list_names(sessions, confined.SESSIONS_DEPTH)
    except confined.OutsideStoreError:
        return [Finding(
            Status.ERROR, "sessions",
            f"{sessions} is a link or junction — engmem reads nothing behind it, so every "
            f"search finds nothing. Move the documents into a real sessions/ directory, or "
            f"{elsewhere} if your documents are elsewhere",
        )]
    except FileNotFoundError as exc:
        install = _install_command(agent, local, choice.path)
        warning = ""
        if agent in MCP_CONFIGS:
            warning = "only if the managed MCP entry should also use this fixed path, "
        return [Finding(
            Status.ERROR, "sessions",
            f"{sessions} does not exist ({_cause(exc)}) — {warning}run `{install}` "
            f"to create the store, or {elsewhere} if your documents are elsewhere",
        )]
    except OSError as exc:
        return [Finding(
            Status.ERROR, "sessions",
            f"cannot list {sessions} ({_cause(exc)}) — give your user read access to it, or "
            f"{elsewhere} if the store is elsewhere",
        )]
    documents = sum(name.endswith(".md") and not name.startswith(".") for name in names)
    if documents == 0:
        listing = Finding(
            Status.WARNING, "sessions",
            f"{sessions} is readable but holds no documents — the memory is empty, so every "
            f"search finds nothing until a session is saved",
        )
    else:
        loaded = load_store(sessions)
        if loaded.scan_error or loaded.errors:
            names = ", ".join(_escape_controls(p.path.name) for p in loaded.errors[:3])
            detail = f"{loaded.n_failed} failed, {names}" if names else "directory scan failed"
            listing = Finding(Status.ERROR, "sessions", f"incomplete load ({detail}), check the store")
        else:
            listing = Finding(Status.OK, "sessions", f"{sessions} — readable, {documents} document(s)")
    return [listing, _write_probe(sessions)]


def _write_probe(sessions: Path) -> Finding:
    """A real create through `staging.stage`, the step every draft and save takes first."""
    probe: Path | None = None
    try:
        probe = stage(sessions / _PROBE_TARGET, b"engmem doctor write probe\n")
        probe.unlink()
    except OSError as exc:
        if probe is None:
            return Finding(
                Status.ERROR, "sessions write",
                f"cannot create a file in {sessions} ({_cause(exc)}) — drafts and saves fail the "
                f"same way; give your user write access to it",
            )
        return Finding(
            Status.ERROR, "sessions write",
            f"created the probe {probe} but could not remove it ({_cause(exc)}) — delete it by hand",
        )
    except BaseException:
        # `stage` removes its own file when it raises; this covers an interrupt after it returned
        if probe is not None:
            discard(probe)
        raise
    return Finding(
        Status.OK, "sessions write",
        f"{sessions} — a probe file was created and removed. For checkpoints run "
        "`engmem doctor --checkpoint` in the worktree with the same store",
    )


def version_text() -> str:
    text = f"engmem {__version__}"
    if os.environ.get("_ENGMEM_DOCTOR_PROBE") == "1":
        if build := _build_id():
            return f"{text} build={build}"
    return text


def _version_probe(subject: str, argv: list[str], fix: str) -> Finding:
    """Runs `argv`, which must print `engmem <version>`, bounded by `_PROBE_SECONDS`."""
    shown = " ".join(argv)
    try:
        returncode, stdout, stderr = _run_bounded(argv)
    except subprocess.TimeoutExpired:
        return Finding(
            Status.ERROR, subject,
            f"`{shown}` did not answer within {_PROBE_SECONDS:g} s (TimeoutExpired) — {fix}",
        )
    except OSError as exc:
        return Finding(Status.ERROR, subject, f"cannot run {argv[0]} ({_cause(exc)}) — {fix}")
    printed = stdout.strip()
    if returncode != 0 or not printed.startswith("engmem "):
        said = (stderr.strip().splitlines() or [printed or "no output"])[-1]
        return Finding(Status.ERROR, subject, f"`{shown}` exited {returncode}: {said} — {fix}")
    version, _, build = printed.removeprefix("engmem ").partition(" ")
    if version != __version__:
        return Finding(
            Status.WARNING, subject,
            f"{argv[0]} runs engmem {version}, this command runs {__version__} — two installs; "
            f"{fix}",
        )
    local = _build_id()
    if not local or not re.fullmatch(r"build=[0-9a-f]{16}", build):
        return Finding(
            Status.UNVERIFIED, subject,
            f"{argv[0]} runs engmem {version}, but build identity is unavailable — "
            f"check both installations, then {fix}",
        )
    if build != f"build={local}":
        return Finding(
            Status.WARNING, subject,
            f"{argv[0]} runs a different build of engmem {version} "
            f"({build}, this command build={local}) — {fix}",
        )
    return Finding(Status.OK, subject, f"{argv[0]} runs engmem {version} ({build})")


def _run_bounded(argv: list[str]) -> tuple[int, str, str]:
    """`(exit code, stdout, stderr)`; raises `TimeoutExpired` or `OSError`. See
    contracts/doctor.md, "Executables", for the neutral cwd, the environment and the files."""
    # output into files, not pipes: on Windows `run` drains pipes after the kill, and a
    # grandchild holding them would keep doctor waiting past the bound
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        completed = subprocess.run(
            argv, stdin=subprocess.DEVNULL, stdout=out, stderr=err, timeout=_PROBE_SECONDS,
            cwd=os.path.abspath(os.sep),
            env={
                **os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONSAFEPATH": "1",
                "_ENGMEM_DOCTOR_PROBE": "1", "COLUMNS": "120",
            },
        )
        out.seek(0)
        err.seek(0)
        return (
            completed.returncode,
            out.read(_PROBE_OUTPUT_BYTES).decode("utf-8", "replace"),
            err.read(_PROBE_OUTPUT_BYTES).decode("utf-8", "replace"),
        )


def _shell_engmem_finding(agent: str, install: str) -> Finding:
    found = on_path("engmem")
    if found is None:
        return Finding(
            Status.ERROR, "engmem command",
            f"`engmem` is not on this shell's PATH (FileNotFoundError) — the {agent} templates run "
            f"`engmem search`; install engmem as a command (`uv tool install` or `pipx install`, "
            f"see README) or add its directory to PATH",
        )
    return _version_probe(
        "engmem command", [found, "--version"],
        f"put the engmem you use first on PATH, then re-run `{install}`",
    )


def _shared_skill_findings(agent: str, install: str) -> list[Finding]:
    root = _agent_command_dir(agent, local=False)
    try:
        owners = shared_skills.inspect_owners(root, _shared_files(), TRIGGER_SENTINEL)
        if owners and shared_skills.owner(agent, owners) not in owners:
            return [Finding(
                Status.WARNING, "shared skills",
                f"another installation owns these files. Run `{install}` "
                "to keep them if that installation is removed.",
            )]
    except SetupError as exc:
        return [Finding(Status.ERROR, "shared skills", str(exc))]
    return []


def _template_findings(agent: str, local: bool, install: str) -> list[Finding]:
    subject = "skill" if agent in _SKILL_AGENTS else "template"
    mode = copy_mode(agent, local)
    return [
        _template_finding(subject, path, local, agent, source, mode, install)
        for path, source in _template_paths_for_agent(agent, local).items()
    ]


def _template_finding(
    subject: str, path: Path, local: bool, agent: str, source: str, mode: Mode | None, install: str
) -> Finding:
    client = _CLIENT_NAMES[agent]
    try:
        text, _bom = read_document(path, depth=4 if agent in _SHARED else None)
    except FileNotFoundError as exc:
        return Finding(Status.ERROR, subject, f"{path} is missing ({_cause(exc)}) — run `{install}`")
    except UnicodeDecodeError as exc:
        return Finding(
            Status.ERROR, subject, f"{path} is not valid UTF-8 ({exc.reason}) — run `{install}`"
        )
    except OSError as exc:
        return Finding(
            Status.ERROR, subject,
            f"cannot read {path} ({_cause(exc)}) — give your user read access, or run `{install}`",
        )
    stamp, body = read_stamp(text)
    pending = pending_path(path)
    if stamp is None:
        return Finding(
            Status.WARNING, subject,
            f"{path} carries no engmem stamp, so engmem cannot tell which workflow it follows — "
            f"`{install}` leaves it as it is and puts engmem's version beside it to compare",
        )
    edited = not written_by_engmem(stamp, body)
    yours = (
        f"; you edited it, so `{install}` leaves it and puts the new version beside it, "
        f"{pending.name}, to compare" if edited else ""
    )
    restart = f"then start a new {client} session so it loads the new {subject}"
    required = workflow_for(stamp.name)
    if stamp.workflow < required:
        return Finding(
            Status.ERROR, subject,
            f"{path} is incompatible: {client} follows the workflow engmem {stamp.version} "
            f"installed (level {stamp.workflow}), and engmem {__version__} refuses its steps "
            f"(level {required}) — run `{install}`, {restart}{yours}",
        )
    if stamp.workflow > required:
        return Finding(
            Status.ERROR, subject,
            f"{path} is incompatible: engmem {stamp.version} installed it for workflow level "
            f"{stamp.workflow}, newer than this engmem {__version__} (level {required}) runs — "
            f"upgrade the engmem {client} runs, or run `{install}` with this one, {restart}",
        )
    if pending.exists():
        return Finding(
            Status.WARNING, subject,
            f"{path} was left as it is by an install, because you edited it; engmem's version "
            f"waits beside it, {pending} — compare them and keep one",
        )
    if edited:
        return Finding(
            Status.WARNING, subject,
            f"{path} was edited after engmem {stamp.version} installed it — compatible by its "
            f"stamp, but engmem cannot vouch for the edited steps",
        )
    if stamp.mode is not None and mode is not None and stamp.mode != mode:
        return Finding(
            Status.WARNING, subject,
            f"{path} was installed for {stamp.mode} mode, and the saved mode is {mode}, so "
            f"{client} runs the {stamp.mode} steps — run `{install}`, {restart}",
        )
    try:
        if mode is None and stamp.mode and not _repo_scoped(agent, local):
            mode = Mode(stamp.mode)
        current = digest(body) == digest(_template_body(agent, source, mode))
        if not current and stamp.mode is None and mode is not None:
            current = digest(body) == digest(_template_body(agent, source, None))
    except (OSError, ValueError) as exc:
        return Finding(Status.UNVERIFIED, subject, f"{path} cannot compare wording ({_escape_controls(exc)})")
    if not current or stamp.name != source.removesuffix(".md"):
        return Finding(
            Status.WARNING, subject,
            f"{path} differs from the current wording for {client} — run `{install}`, {restart}",
        )
    if stamp.version != __version__:
        return Finding(
            Status.OK, subject,
            f"{path} (installed by engmem {stamp.version}, compatible with {__version__})",
        )
    return Finding(Status.OK, subject, f"{path} (v{__version__})")


# the files the MCP server logs to, each row stamped with the engmem that wrote it
_RUNTIME_LOGS = ("telemetry.jsonl", "cost.jsonl")


def _newest_mcp_row(store: Path) -> dict | None:
    newest: tuple[datetime, dict] | None = None
    for name in _RUNTIME_LOGS:
        try:
            lines = confined.read_log_lines(store / name, confined.LOG_DEPTH)
        except (OSError, ValueError):
            continue
        for line in lines:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict) or row.get("channel") != "mcp":
                continue
            when = _logged_at(row.get("ts"))
            if when is not None and (newest is None or when > newest[0]):
                newest = (when, row)
    return None if newest is None else newest[1]


def _logged_at(ts: object) -> datetime | None:
    """`ts` as the writers format it; anything else cannot be ordered and is not evidence."""
    if not isinstance(ts, str):
        return None
    try:
        when = datetime.fromisoformat(ts)
    except ValueError:
        return None
    return when if when.tzinfo is not None else None


def _assumed_runtime(agent: str, cli_store: Path) -> Finding:
    where = f"{cli_store}, the CLI's store, which the server is assumed to use"
    return _mcp_runtime_finding(agent, cli_store, where)


def _unresolved_runtime() -> Finding:
    return Finding(
        Status.UNVERIFIED, "mcp runtime",
        "Check the MCP entry before verifying the server. No runtime logs were read.",
    )


def _configured_runtime(wiring: McpWiring, choice: StoreChoice, verdict: WiringVerdict) -> Finding:
    if not wiring.command or "\0" in wiring.command:
        return _unresolved_runtime()
    if verdict is WiringVerdict.AT_LAUNCH and not wiring.client_environment:
        return _assumed_runtime(wiring.agent, choice.path)
    if wiring.store is None or verdict not in (WiringVerdict.MATCHES, WiringVerdict.MISMATCH):
        return _unresolved_runtime()
    if verdict is WiringVerdict.MISMATCH and choice.source in (
        StoreSource.FLAG, StoreSource.WORKSPACE
    ):
        return Finding(
            Status.UNVERIFIED, "mcp runtime",
            "MCP uses a different store. Its log was not read. Check the client profile and restart it.",
        )
    where = f"the store its MCP entry names, {wiring.store}"
    return _mcp_runtime_finding(wiring.agent, wiring.store, where)


def _mcp_runtime_finding(agent: str, store: Path, where: str) -> Finding:
    """What the running server reported about itself, never the package on disk: a client
    keeps the server it started until it is restarted."""
    client = _CLIENT_NAMES.get(agent, agent)
    check = f"restart {client}, run one engmem search through it, then run doctor again"
    row = _newest_mcp_row(store)
    if row is None:
        return Finding(
            Status.UNVERIFIED, "mcp runtime",
            f"no MCP call is logged in {where} yet, so the engmem a running server uses is "
            f"unknown — {check}",
        )
    # both come from a file anyone with access to the store can write
    version, ts = row.get("engmem_version"), _escape_controls(row["ts"])
    if not isinstance(version, str):
        return Finding(
            Status.UNVERIFIED, "mcp runtime",
            f"the newest MCP call in {where}, at {ts}, came from an engmem that did not log its "
            f"version (0.1.4 or earlier) — {check}",
        )
    if version != __version__:
        return Finding(
            Status.UNVERIFIED, "mcp runtime",
            f"the newest MCP call in {where}, at {ts}, came from engmem "
            f"{_escape_controls(version)}, and this is "
            f"{__version__}: a client started before an upgrade runs its old server until it "
            f"restarts — {check}",
        )
    return Finding(
        Status.OK, "mcp runtime",
        f"the newest MCP call in {where}, at {ts}, came from engmem {version} (the log does not "
        f"say which client made it or identify the build). Restart {client} after updates",
    )


def _trigger_rule_findings(agent: str, local: bool, install: str) -> list[Finding]:
    path = _agent_instructions_file(agent, local)
    if path is None:
        return []
    findings = [_trigger_rule_finding(path, install)]
    override = codex_home() / "AGENTS.override.md"
    if agent == "codex" and override.exists():
        findings.append(Finding(
            Status.WARNING, "trigger rule",
            f"Codex reads {override} instead of {path}, so the rule does not load — copy it there",
        ))
    return findings


def _trigger_rule_finding(path: Path, install: str) -> Finding:
    try:
        text, _bom = read_document(path)
    except FileNotFoundError:
        return Finding(
            Status.WARNING, "trigger rule",
            f"{path} does not exist, so the agent is never told to search before planning — "
            f"run `{install}`",
        )
    except (OSError, UnicodeDecodeError) as exc:
        return Finding(
            Status.ERROR, "trigger rule", f"cannot read {path} ({type(exc).__name__}: {exc})"
        )
    lines = {line.strip() for line in text.splitlines()}
    if TRIGGER_RULE in lines:
        return Finding(Status.OK, "trigger rule", f"{path}")
    if lines.intersection(LEGACY_TRIGGER_RULES):
        return Finding(
            Status.WARNING, "trigger rule",
            f"{path} has an earlier engmem wording of the rule — run `{install}` to update it",
        )
    if TRIGGER_MARKER in text:
        return Finding(Status.OK, "trigger rule", f"{path} — a rule in your own wording")
    return Finding(
        Status.WARNING, "trigger rule",
        f"{path} has no rule to search before planning — run `{install}`",
    )


def _mcp_findings_and_repair_store(
    agent: str, choice: StoreChoice | None
) -> tuple[list[Finding], Path | None]:
    explicit = choice.path if choice is not None and choice.source is StoreSource.FLAG else None
    if agent not in MCP_CONFIGS:
        return [], explicit
    config_path, _find = MCP_CONFIGS[agent]
    try:
        wiring = mcp_wiring(agent)
    except SetupError as exc:
        return [Finding(Status.ERROR, "mcp entry", f"{agent}: {exc}"), _unresolved_runtime()], None
    if wiring is None:
        fix = "resolve the store error before installing"
        if choice is not None:
            fix = f"run `{_install_command(agent, False, choice.path)}`"
        return [Finding(
            Status.ERROR, "mcp entry",
            f"{agent}: no engmem entry in {config_path()} — {fix}",
        ), _unresolved_runtime()], explicit
    verdict = wiring_verdict(wiring, choice.path) if choice is not None else None
    findings = [_entry_finding(wiring, choice, verdict), _command_finding(wiring)]
    if choice is not None and verdict is not None:
        findings.append(_configured_runtime(wiring, choice, verdict))
    if wiring.managed and (wiring.workspace or wiring.client_environment or wiring.opaque):
        return findings, None
    return findings, _managed_pin(wiring) or explicit


def _entry_finding(
    wiring: McpWiring, choice: StoreChoice | None, verdict: WiringVerdict | None
) -> Finding:
    launches = f"{wiring.agent}: {wiring.config}{wiring.mode_note} launches the MCP server"
    if wiring.opaque:
        return Finding(
            Status.UNVERIFIED, "mcp entry",
            f"{wiring.agent}: {wiring.config} — {OPAQUE_NOTE}",
        )
    if wiring.client_store is not None:
        return Finding(
            Status.UNVERIFIED, "mcp entry",
            f"{launches} with --store {_escape_controls(wiring.client_store)} — {CLIENT_HOME_NOTE}",
        )
    if wiring.workspace is not None:
        launches += f" with --workspace {wiring.workspace}"
        if wiring.store is None:
            return Finding(Status.UNVERIFIED, "mcp entry", f"{launches} — {CLIENT_REGISTRY_NOTE}")
        launches += f" ({wiring.store})"
    elif wiring.store is not None:
        launches += f" with --store {_shown(wiring.store)}"
    else:
        launches += " without --store"
    if choice is None:
        return Finding(
            Status.UNVERIFIED, "mcp entry",
            f"{launches} — the CLI store could not be resolved (see the store error)",
        )
    cli = f"{choice.path} (source: {source_description(choice)})"
    if verdict is WiringVerdict.MATCHES:
        return Finding(Status.OK, "mcp entry", f"{launches} — the same store as the CLI")
    if wiring.workspace:
        return Finding(
            Status.WARNING, "mcp entry",
            f"{launches}, CLI uses {cli}. Check the client profile and restart it.",
        )
    if verdict is WiringVerdict.INVALID:
        return Finding(
            Status.ERROR, "mcp entry",
            f"{launches}, which is not a usable path (it "
            f"contains a NUL byte), so the server cannot start — {rewire_action(wiring, choice.path)}",
        )
    if verdict is WiringVerdict.AT_LAUNCH:
        return Finding(
            Status.UNVERIFIED, "mcp entry",
            f"{launches} — it resolves the store at launch from "
            f"{wiring.agent}'s own environment, which engmem cannot see; this shell resolves {cli}",
        )
    if verdict is WiringVerdict.NO_FIXED_BASE:
        return Finding(
            Status.WARNING, "mcp entry",
            f"{launches}, a relative path that depends on the "
            f"directory the client starts it in — {rewire_action(wiring, choice.path)}",
        )
    actions = "search" if wiring.read_only else "search and write"
    return Finding(
        Status.WARNING, "mcp entry",
        f"CLI and MCP use different stores — CLI {cli}, MCP{wiring.mode_note} {wiring.store} "
        f"(--store in {wiring.config}); not broken by itself, but they {actions} different memories: "
        f"{rewire_action(wiring, choice.path)}, or keep both if that is intended",
    )


def _shown(path: Path) -> str:
    """A path as text, quoted when it holds a NUL byte, which no terminal line should carry."""
    text = str(path)
    return repr(text) if "\0" in text else text


def _command_finding(wiring: McpWiring) -> Finding:
    python_entry = wiring.direct and wiring.args[:2] == ("-m", "engmem.cli")
    pin = _managed_pin(wiring)
    if pin is not None and wiring.direct and not wiring.read_only:
        install = _install_command(wiring.agent, False, pin)
        fix = f"run `{install}` to record this Python's absolute path"
    else:
        target = sys.executable if python_entry else "the absolute path of your server executable"
        fix = f"edit {wiring.table} in {wiring.config} by hand and set command to {target}, keep args unchanged"
    if not wiring.command:
        return Finding(Status.ERROR, "mcp command", f"{wiring.config} records no command — {fix}")
    # a whole command line written into `command` may hold environment settings
    shown = "the configured command" if "=" in wiring.command else wiring.command
    if "\0" in wiring.command:
        return Finding(
            Status.ERROR, "mcp command",
            f"{wiring.config} records {shown!r}, which contains a NUL byte — {fix}",
        )
    command = Path(wiring.command)
    if not command.is_absolute() and os.path.dirname(wiring.command):
        return Finding(
            Status.WARNING, "mcp command",
            f"{shown} is a relative path, so it depends on the directory the client starts "
            f"in — {fix}",
        )
    if not command.is_absolute():
        found = on_path(wiring.command)
        if found is None:
            return Finding(
                Status.ERROR, "mcp command",
                f"{shown} is not on this shell's PATH (FileNotFoundError) — {fix}",
            )
        return Finding(
            Status.UNVERIFIED, "mcp command",
            f"{shown} is {found} on this shell's PATH, but the client launches it with "
            f"its own PATH, which engmem cannot see — {fix}",
        )
    if not command.is_file():
        return Finding(
            Status.ERROR, "mcp command", f"{shown} does not exist (FileNotFoundError) — {fix}"
        )
    if not os.access(command, os.X_OK):
        return Finding(
            Status.ERROR, "mcp command",
            f"{shown} is not executable (PermissionError) — {fix}, or chmod +x it",
        )
    if not python_entry:
        return Finding(
            Status.UNVERIFIED, "mcp command",
            f"{shown} exists and is executable; not run — engmem runs only the "
            f"`<python> -m engmem.cli` entry install writes",
        )
    return _version_probe("mcp command", [str(command), "-m", "engmem.cli", "--version"], fix)


def _sandbox_finding(agent: str, choice: StoreChoice | None) -> Finding:
    store = choice.path if choice is not None else None
    if agent == "codex":
        return _codex_sandbox_finding(store)
    client = _CLIENT_NAMES[agent]
    return Finding(
        Status.UNVERIFIED, "sandbox",
        f"the checks above ran in this shell, outside {client}; whether {client}'s own sandbox "
        f"or permission rules let it read and write {store or 'the store'} is not verified",
    )


def _bridge_findings() -> list[Finding]:
    """Neither line is ever `ok`: engmem sees neither bridge's access control —
    contracts/doctor.md, "ChatGPT: the bridge"."""
    found = on_path("tunnel-client")
    where = (
        f"`tunnel-client` is {found} on this shell's PATH (not run)"
        if found is not None
        else "`tunnel-client` is not on this shell's PATH"
    )
    return [
        Finding(
            Status.UNVERIFIED, "tunnel",
            f"{TUNNEL_BRIDGE_STATUS}. {where}; engmem does not read its profile, so whether "
            f"ChatGPT reaches engmem through it, and the --mcp-command and --store it launches, "
            f"are not verified — compare the profile with the store above",
        ),
        Finding(
            Status.UNVERIFIED, "public bridge",
            f"engmem cannot see whether one is in use; {PUBLIC_BRIDGE_STATUS}",
        ),
    ]


def _codex_sandbox_finding(store: Path | None) -> Finding:
    path = codex_config_path()
    try:
        config = parse_toml(path, read_user_file(path)[0]) if path.is_file() else {}
    except SetupError as exc:
        return Finding(Status.UNVERIFIED, "sandbox", f"cannot read Codex's sandbox settings: {exc}")
    mode = config.get("sandbox_mode")
    if mode == "danger-full-access":
        return Finding(
            Status.UNVERIFIED, "sandbox",
            f'{path} sets sandbox_mode = "danger-full-access", so Codex runs commands without a '
            f"sandbox — but access from inside Codex is not verified",
        )
    if mode == "read-only":
        return Finding(
            Status.WARNING, "sandbox",
            f'{path} sets sandbox_mode = "read-only": shell `engmem` commands Codex runs cannot '
            f"write drafts, saves or telemetry — approve each write when Codex asks, or use "
            f"workspace-write with the store in [sandbox_workspace_write] writable_roots",
        )
    roots = _writable_roots(config)
    unusable = next((root for root in roots if _real(root) is None), None)
    if unusable is not None:
        return Finding(
            Status.WARNING, "sandbox",
            f"{path} lists {unusable!r} in [sandbox_workspace_write] writable_roots, which is not "
            f"a usable path (it contains a NUL byte) — fix it by hand; whether Codex may write to "
            f"the store is not verified",
        )
    if store is not None and _under_writable_root(store, roots):
        return Finding(
            Status.UNVERIFIED, "sandbox",
            f"{store} is under [sandbox_workspace_write] writable_roots in {path} — the host "
            f"checks above passed, but access from inside Codex's sandbox is not verified",
        )
    return Finding(
        Status.WARNING, "sandbox",
        f"{store or 'the store'} is not in [sandbox_workspace_write] writable_roots in {path} — "
        f"unless it is inside the workspace Codex runs in, shell `engmem` commands under "
        f"Codex's workspace-write sandbox cannot write drafts, saves or telemetry there, whatever "
        f"the host checks above say; add it to writable_roots, or approve each write when Codex "
        f"asks",
    )


def _writable_roots(config: dict) -> list[str]:
    table = config.get("sandbox_workspace_write")
    roots = table.get("writable_roots") if isinstance(table, dict) else None
    if not isinstance(roots, list):
        return []
    return [root for root in roots if isinstance(root, str) and root]


def _real(root: str) -> str | None:
    """The root resolved, None when it cannot name a path at all (a NUL byte, checked in the
    string: Windows' non-strict realpath returns such a path unchanged instead of raising)."""
    if "\0" in root:
        return None
    return os.path.realpath(os.path.expanduser(root))


def _under_writable_root(store: Path, roots: list[str]) -> bool:
    real_store = Path(os.path.realpath(store))
    return any(real_store.is_relative_to(_real(root)) for root in roots)
