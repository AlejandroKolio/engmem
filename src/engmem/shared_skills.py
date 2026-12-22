from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from engmem.confined import is_link
from engmem.mcp_clients import codex_home, codex_mcp_block_present
from engmem.staging import DocumentLockedError, document_lock, read_document
from engmem.template_stamps import read_stamp, written_by_engmem
from engmem.user_files import SetupError, ensure_directory, read_user_file, replace_user_file


RECEIPT = ".engmem-owners.json"


def owner(agent: str, owners: set[str]) -> str:
    if agent == "skills":
        return agent
    try:
        home = codex_home().resolve()
    except (OSError, RuntimeError) as exc:
        raise SetupError(f"cannot resolve {codex_home()}: {exc}") from exc
    for saved in owners:
        if saved == "skills":
            continue
        profile = Path(saved.removeprefix("codex:"))
        try:
            if home == profile or home.samefile(profile):
                return saved
        except OSError:
            continue
    return f"codex:{home}"


def _check_path(path: Path) -> None:
    if is_link(path):
        raise SetupError(f"refusing a link or junction in the shared skills path: {path}")


def _valid_owner(item: object) -> bool:
    if not isinstance(item, str) or "\0" in item:
        return False
    return item == "skills" or (item.startswith("codex:") and Path(item[6:]).is_absolute())


def read_owners(root: Path) -> set[str] | None:
    receipt = root / RECEIPT
    try:
        fields = json.loads(read_document(receipt, depth=3)[0], object_pairs_hook=tuple)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError) as exc:
        raise SetupError(f"cannot read {receipt}: {exc}") from exc
    if isinstance(fields, tuple) and len(fields) == 1 and fields[0][0] == "owners":
        owners = fields[0][1]
        if isinstance(owners, list) and owners and all(map(_valid_owner, owners)):
            if len(set(owners)) == len(owners):
                return set(owners)
    raise SetupError(f"invalid shared skill ownership in {receipt}")


def matches(path: Path, source: str, *, missing_ok: bool = False) -> bool:
    try:
        stamp, body = read_stamp(read_document(path, depth=4)[0])
    except FileNotFoundError:
        return missing_ok
    except ValueError:
        return False
    except OSError as exc:
        raise SetupError(f"cannot read {path}: {exc}") from exc
    return bool(stamp and stamp.name == source.removesuffix(".md") and written_by_engmem(stamp, body))


def inspect_owners(root: Path, files: dict[Path, str], sentinel: str) -> set[str]:
    _check_path(root.parent)
    _check_path(root)
    owners = read_owners(root)
    for path in files:
        _check_path(path.parent)
        if path.parent.exists() and not path.parent.is_dir():
            raise SetupError(f"expected a skill directory at {path.parent}")
        _check_path(path)
        if path.exists() and not path.is_file():
            raise SetupError(f"expected a regular file at {path}")
    if owners is not None:
        return owners
    if not any(matches(p, src) for p, src in files.items()):
        return set()
    instructions = codex_home() / "AGENTS.md"
    if codex_mcp_block_present() or (
        instructions.is_file() and sentinel in read_user_file(instructions)[0].splitlines()
    ):
        return {owner("codex", set())}
    raise SetupError(
        f"cannot identify the Codex profile for older skills in {root}. "
        "Run `engmem install --agent codex` with the original CODEX_HOME first. "
        "If the profile no longer exists, move the old engmem skill folders aside and retry."
    )


@contextmanager
def installation_lock() -> Iterator[None]:
    try:
        with document_lock(Path.home() / "engmem-shared-skills"):
            yield
    except (OSError, DocumentLockedError) as exc:
        raise SetupError(f"cannot update shared skills under {Path.home()}: {exc}") from exc


def save_owners(root: Path, owners: set[str]) -> None:
    receipt = root / RECEIPT
    _check_path(receipt)
    if owners:
        ensure_directory(root, "shared skills directory")
        replace_user_file(receipt, json.dumps({"owners": sorted(owners)}) + "\n")
    else:
        receipt.unlink(missing_ok=True)
