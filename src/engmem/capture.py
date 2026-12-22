"""Per-store capture policy for shell-capable agents."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path

from engmem import confined
from engmem.checkpoints import cmd_checkpoint
from engmem.output import _escape_controls
from engmem.runtime import StoreSettingError, fail, resolve_store
from engmem.settings import read_setting, setting_file, write_setting

SAVE = (
    "the installed save command (Claude Code /engmem.save, Codex $engmem-save, "
    "Copilot CLI /engmem-save, shared skill engmem-save)"
)
MODES = ("manual", "suggest", "auto-checkpoint")
EVENTS = ("commit", "decision", "bug-fix", "context-low", "session-end", "task-complete")


def _setting(store: Path) -> Path:
    key = hashlib.sha256(os.fsencode(os.path.normcase(store))).hexdigest()
    path = setting_file(f"capture/{key}.txt")
    if confined.is_link(path) or confined.is_link(path.parent):
        raise StoreSettingError("capture settings must not be links")
    return path


def _mode(path: Path) -> str:
    value = read_setting(path, StoreSettingError, "engmem capture set manual", "the capture mode")
    if value is None:
        return "manual"
    mode = value.rstrip("\r\n")
    if mode not in MODES or len(value.splitlines()) != 1:
        raise StoreSettingError("invalid capture mode — run engmem capture set manual")
    return mode


def _show(mode: str, store: Path, key: str) -> None:
    print(f"capture: {mode}")
    print(f"store: {_escape_controls(store)}")
    print(f"store-key: {key}")
    if mode == "manual":
        return
    print("Keep this store for the task. Stop if it changes. Never publish without confirmation.")
    if mode == "suggest":
        print(
            "After a reusable decision, difficult bug fix or task completion with a decision, "
            f"offer {SAVE} once per decision. Skip routine work and previously declined offers."
        )
        return
    print(
        "For unfinished work after a commit, decision or difficult bug fix, before context "
        "runs low or before the session ends, run engmem capture event EVENT [TASK_ID] "
        f"--expected-store {key} --note-stdin. Keep the original store-key for the task. EVENT is commit, decision, bug-fix, context-low or session-end. "
        "Skip unchanged progress. Completed work takes priority over all events: do not checkpoint it. "
        "Reuse the resumed or returned task ID. Omit it only on the first save of a new task. "
        "Pipe a brief UTF-8 Markdown note under 32 KiB using literal stdin without shell expansion. "
        "Include ## Task, ## Progress, ## Findings, ## Checks and ## Next step. "
        "In ## Findings, review and carry forward decisions, reasons and sources. "
        "Preserve each important one-off check missing from tests, including inherited checks. "
        "Keep the exact safe input, observed outcome and original source on every update. "
        "If relevant code or conditions changed or the result is uncertain, mark it for recheck until rerun. "
        "In ## Checks, list only checks run in this session and their results. "
        "For every update add --revision REVISION from the last successful save or resume. "
        "On completion of a checkpointed task run "
        f"engmem capture event task-complete TASK_ID --revision REVISION --expected-store {key}. "
        "Never substitute a newer revision. Offer to save reusable decisions once, after review "
        "and only with confirmation. Skip declined offers. "
        "Omit secrets, raw logs, file contents and transcripts. Respect user opt-outs. "
        "Check for saved on save or completed on completion. On failure report it and never switch stores."
    )


def cmd_capture(args: argparse.Namespace) -> int:
    try:
        store = resolve_store(args.store).resolve()
        path = _setting(store)
        if args.action == "set":
            write_setting(path, args.mode)
            _show(args.mode, store, path.stem)
            return 0
        mode = _mode(path)
        if args.action == "show":
            _show(mode, store, path.stem)
            return 0
        if args.expected_store is not None and args.expected_store != path.stem:
            raise StoreSettingError("store changed since capture show — skipping capture")
        if args.revision is not None and (not args.revision or not args.task_id):
            raise StoreSettingError("--revision requires a task ID and nonempty revision")
        if mode == "suggest" and args.event in {"decision", "bug-fix", "task-complete"}:
            print(f"If a reusable decision was made, offer {SAVE} once and wait for confirmation.")
        if mode != "auto-checkpoint":
            return 0
        if args.event == "task-complete":
            if args.revision is None:
                if args.task_id:
                    print("Task stays open. Use --revision from save or resume and --expected-store.")
                return 0
            if args.note_stdin:
                raise StoreSettingError("omit --note-stdin when closing a revision")
            if not args.expected_store:
                raise StoreSettingError("pass --expected-store with the original capture show store-key")
            result = cmd_checkpoint(argparse.Namespace(
                command="checkpoint", task_id=args.task_id, store=str(store), complete=args.revision
            ))
            if result == 0:
                print(f"If a reusable decision was made, offer {SAVE} once and wait for confirmation.")
            return result
        if not args.note_stdin:
            fail("engmem capture event: supply a checkpoint with --note-stdin")
            return 2
        if not args.expected_store and not (args.store or "").strip():
            raise StoreSettingError("pass --expected-store with the original capture show store-key")
        return cmd_checkpoint(argparse.Namespace(
            command="checkpoint", task_id=args.task_id, store=str(store),
            complete=None, expected_revision=args.revision or ""
        ))
    except (OSError, RuntimeError, ValueError) as exc:
        fail(f"engmem capture: {_escape_controls(exc)}")
        return 2
