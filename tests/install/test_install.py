from pathlib import Path

import pytest

from support.home import (
    INSTALLED_NAMES,
    INSTALLED_NAMES_COPILOT_IDE,
    INSTRUCTIONS_BYTE_CASES,
    ENGINEERING_TRIGGER_RULE,
    LEGACY_TRIGGER_RULE,
    PRE_CAPTURE_TRIGGER_RULE,
    PRE_EXPANSION_TRIGGER_RULE,
    PRE_READ_LIMIT_TRIGGER_RULE,
    SESSION_TRIGGER_RULE,
    TRIGGER_RULE,
    claude_desktop_config_path,
)
from support.platform import (
    requires_permission_enforcement,
    requires_posix_modes,
    requires_symlinks,
)

from engmem import __version__
from engmem.cli import main
from engmem.install import TRIGGER_SENTINEL
from engmem.template_stamps import WORKFLOW, read_stamp, written_by_engmem

SOURCE_TEMPLATE_NAMES = ("engmem.start.md", "engmem.save.md", "engmem.save.quick.md")
def _stamp(template: str, mode: str | None = None) -> str:
    """The stamp's fixed part; the digest after it is checked against the body."""
    mode_token = "" if mode is None else f"mode {mode} "
    workflow = 2 if template == "engmem.save" else WORKFLOW
    return f"<!-- engmem-template: {template} v{__version__} workflow {workflow} {mode_token}sha256:"


def _assert_stamped(path: Path, line: str, expected: str) -> None:
    assert line.startswith(expected), (
        f"{path.name}: version stamp must be the first line after front matter; got {line!r}"
    )
    stamp, body = read_stamp(path.read_text(encoding="utf-8"))
    assert written_by_engmem(stamp, body), f"{path.name}: the stamp's digest must cover its body"


COPILOT_CLI_SKILLS = {
    "engmem": _stamp("engmem.start", "daily"),
    "engmem-save": _stamp("engmem.save", "daily"),
    "engmem-save-quick": _stamp("engmem.save.quick", "daily"),
}
STAMPED_NAMES = {
    "engmem.md": "engmem.start",
    "engmem.save.md": "engmem.save",
    "engmem.save.quick.md": "engmem.save.quick",
    "engmem.checkpoint.md": "engmem.checkpoint",
    "engmem.resume.md": "engmem.resume",
    "engmem.prompt.md": "engmem.start",
    "engmem.save.prompt.md": "engmem.save",
    "engmem.save.quick.prompt.md": "engmem.save.quick",
}


def _run_install(*args):
    return main(["install", *args])


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and ".git" not in p.parts
    }


def _assert_installed_template(path: Path, installed_name: str, mode: str | None) -> None:
    assert path.is_file(), f"{installed_name} not installed"
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "---", (
        f"{installed_name}: YAML front matter must open on the very first line "
        f"(Claude Code ignores it otherwise); got {lines[0]!r}"
    )
    closing = lines.index("---", 1)
    if installed_name in ("engmem.checkpoint.md", "engmem.resume.md"):
        mode = None
    _assert_stamped(path, lines[closing + 1], _stamp(STAMPED_NAMES[installed_name], mode))


def _assert_installed_skill(skills_root: Path, skill_name: str) -> None:
    path = skills_root / skill_name / "SKILL.md"
    assert path.is_file(), f"{skill_name}/SKILL.md not installed"
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "---", f"{skill_name}/SKILL.md: front matter must open on line 1"
    closing = lines.index("---", 1)
    front_matter = lines[1:closing]
    assert f"name: {skill_name}" in front_matter, (
        f"{skill_name}/SKILL.md: front matter must declare name: {skill_name} "
        f"(Copilot CLI requires it); got {front_matter!r}"
    )
    assert not any(line.startswith("argument-hint:") for line in front_matter), (
        f"{skill_name}/SKILL.md: argument-hint is not a Copilot skill field and "
        f"must be stripped"
    )
    _assert_stamped(path, lines[closing + 1], COPILOT_CLI_SKILLS[skill_name])


_SOURCE_FILENAME_REASON = (
    "the start template must install under its user-facing command name, not the "
    "source template's own filename"
)
_COPILOT_IDE_DOUBLE_EXTENSION_REASON = (
    "the Copilot IDE plugin only reads .prompt.md — a plain .md in .github/prompts is "
    "silently ignored"
)

FRONT_END_INSTALL_CASES = [
    pytest.param(
        ["--agent", "claude"],
        False,
        lambda home, project: home / ".claude" / "commands",
        lambda home, project: home / ".claude" / "CLAUDE.md",
        INSTALLED_NAMES,
        "engmem.start.md",
        _SOURCE_FILENAME_REASON,
        None,
        "daily",
        id="claude-global",
    ),
    pytest.param(
        ["--agent", "claude", "--local"],
        True,
        lambda home, project: project / ".claude" / "commands",
        lambda home, project: project / "CLAUDE.md",
        INSTALLED_NAMES,
        "engmem.start.md",
        _SOURCE_FILENAME_REASON,
        lambda home, project: home / ".claude" / "commands",
        None,
        id="claude-local",
    ),
    pytest.param(
        ["--agent", "copilot-ide"],
        True,
        lambda home, project: project / ".github" / "prompts",
        lambda home, project: project / ".github" / "copilot-instructions.md",
        INSTALLED_NAMES_COPILOT_IDE,
        "engmem.md",
        _COPILOT_IDE_DOUBLE_EXTENSION_REASON,
        None,
        None,
        id="copilot-ide",
    ),
]


@pytest.mark.parametrize(
    (
        "agent_args",
        "needs_git_repo",
        "commands_dir_fn",
        "instructions_file_fn",
        "installed_names",
        "unwanted_old_name",
        "unwanted_old_name_reason",
        "unwanted_commands_dir_fn",
        "copy_mode",
    ),
    FRONT_END_INSTALL_CASES,
)
def test_fresh_install_creates_templates_stamp_and_trigger(
    env,
    tmp_path,
    agent_args,
    needs_git_repo,
    commands_dir_fn,
    instructions_file_fn,
    installed_names,
    unwanted_old_name,
    unwanted_old_name_reason,
    unwanted_commands_dir_fn,
    copy_mode,
):
    home, project = env
    if needs_git_repo:
        (project / ".git").mkdir()
    store = tmp_path / "store"

    exit_code = _run_install(*agent_args, "--store", str(store))

    assert exit_code == 0
    assert (store / "sessions").is_dir()
    assert (store / ".git").is_dir()

    commands_dir = commands_dir_fn(home, project)
    for name in installed_names:
        _assert_installed_template(commands_dir / name, name, copy_mode)

    assert not (commands_dir / unwanted_old_name).exists(), unwanted_old_name_reason

    if unwanted_commands_dir_fn is not None:
        assert not unwanted_commands_dir_fn(home, project).exists(), (
            "--local must scope templates to the project, never HOME as well"
        )

    instructions_file = instructions_file_fn(home, project)
    assert instructions_file.is_file()
    assert instructions_file.read_text(encoding="utf-8").count(TRIGGER_RULE) == 1


SECOND_INSTALL_CASES = [
    pytest.param("claude", lambda home, project: home / ".claude" / "CLAUDE.md", id="claude"),
    pytest.param("copilot-cli", None, id="copilot-cli"),
    pytest.param("claude-desktop", None, id="claude-desktop"),
]


@pytest.mark.parametrize(("agent", "instructions_file_fn"), SECOND_INSTALL_CASES)
def test_a_second_install_changes_nothing(env, tmp_path, agent, instructions_file_fn):
    """Install is the command a user re-runs after an upgrade, so a second run must leave both
    engmem's own files and the store byte-identical."""
    home, project = env
    store = tmp_path / "store"

    _run_install("--agent", agent, "--store", str(store))

    # a document written between the two runs must survive the second
    (store / "sessions" / "existing-doc.md").write_text("---\nid: existing-doc\n---\n")

    before_home = _snapshot(home)
    before_store = _snapshot(store)

    exit_code = _run_install("--agent", agent, "--store", str(store))

    assert exit_code == 0
    assert _snapshot(home) == before_home
    assert _snapshot(store) == before_store

    if instructions_file_fn is not None:
        instructions = instructions_file_fn(home, project)
        assert instructions.read_text(encoding="utf-8").count(TRIGGER_RULE) == 1


def test_reworded_trigger_rule_is_not_duplicated(env, tmp_path):
    home, project = env
    store = tmp_path / "store"

    claude_md = home / ".claude" / "CLAUDE.md"
    claude_md.parent.mkdir(parents=True)
    claude_md.write_text(
        "# My rules\n\n- Always start by running `engmem search` on the key terms of "
        "the task, then propose a plan.\n",
        encoding="utf-8",
    )

    _run_install("--agent", "claude", "--store", str(store))

    content = claude_md.read_text(encoding="utf-8")
    assert content.count("`engmem search") == 1, (
        "a user-reworded trigger rule mentioning `engmem search` must not be "
        "duplicated by install"
    )


@pytest.mark.parametrize(
    "legacy",
    [LEGACY_TRIGGER_RULE, SESSION_TRIGGER_RULE, ENGINEERING_TRIGGER_RULE,
     PRE_CAPTURE_TRIGGER_RULE, PRE_EXPANSION_TRIGGER_RULE, PRE_READ_LIMIT_TRIGGER_RULE],
    ids=["no-session", "any-task", "draft-in-every-mode", "before-capture", "before-expansion",
         "before-read-limit"],
)
def test_install_updates_a_legacy_trigger_rule_in_place(env, tmp_path, capsys, legacy):
    """Re-running install used to skip on the marker the old rule contains, so the new wording
    never reached a file engmem itself had written."""
    home, project = env
    store = tmp_path / "store"
    claude_md = home / ".claude" / "CLAUDE.md"
    claude_md.parent.mkdir(parents=True)
    before = "# My rules\n\n- Prefer small commits.\n"
    after = "- Keep going.\n"
    claude_md.write_text(
        before + TRIGGER_SENTINEL + "\n" + legacy + "\n" + after, encoding="utf-8"
    )

    exit_code = _run_install("--agent", "claude", "--store", str(store))
    out = capsys.readouterr().out

    assert exit_code == 0
    assert claude_md.read_text(encoding="utf-8") == (
        before + TRIGGER_SENTINEL + "\n" + TRIGGER_RULE + "\n" + after
    )
    assert "updated" in out.lower()
    assert claude_md.read_text(encoding="utf-8").count("`engmem search") == 1

    snapshot = _snapshot(home)
    assert _run_install("--agent", "claude", "--store", str(store)) == 0
    assert _snapshot(home) == snapshot


LEGACY_RULE_REWRITE_CASES = [
    # a pre-sentinel install: the bare line is updated in place, and no sentinel is added,
    # so the file changes by exactly one line either way
    pytest.param(b"# My rules\n", b"\n", "", False, id="bare-line-no-sentinel"),
    pytest.param(b"# My rules\n\n", b"\n", "  ", True, id="indented-with-spaces"),
    pytest.param(b"# My rules\n\n", b"\n", "\t", True, id="indented-with-a-tab"),
    # CRLF and a BOM are exactly what `read_text` rewrites silently; a caller that rebuilt the
    # file from what it read would hand a Windows user a whole-file diff for a one-line edit
    pytest.param(b"# My rules\r\n- Prefer small commits.\r\n", b"\r\n", "", True, id="crlf"),
    pytest.param(b"\xef\xbb\xbf# My rules\n", b"\n", "", True, id="utf-8-bom"),
    # `_with_current_trigger_rule` walks every line on purpose: a file carrying the legacy
    # wording twice — a hand-merged dotfiles repo, an install run under two HOMEs — must come
    # back with both rewritten, not only the last one the loop happened to reach
    pytest.param(
        b"# My rules\n" + LEGACY_TRIGGER_RULE.encode("utf-8") + b"\n- Prefer small commits.\n",
        b"\n",
        "",
        True,
        id="two-legacy-lines",
    ),
]


@pytest.mark.parametrize(
    ("head", "newline", "indent", "with_sentinel"), LEGACY_RULE_REWRITE_CASES
)
def test_a_legacy_trigger_rule_is_rewritten_with_everything_around_it_kept(
    env, tmp_path, head, newline, indent, with_sentinel
):
    """Same position, same leading indent, same line ending, sentinel (if any) untouched, BOM
    written back."""
    home, project = env
    store = tmp_path / "store"
    claude_md = home / ".claude" / "CLAUDE.md"
    claude_md.parent.mkdir(parents=True)
    indent_bytes = indent.encode("utf-8")
    sentinel = (
        indent_bytes + TRIGGER_SENTINEL.encode("utf-8") + newline if with_sentinel else b""
    )
    original = head + sentinel + indent_bytes + LEGACY_TRIGGER_RULE.encode("utf-8") + newline
    claude_md.write_bytes(original)

    assert _run_install("--agent", "claude", "--store", str(store)) == 0

    # every legacy line swapped for the current wording, and not one other byte touched
    assert claude_md.read_bytes() == original.replace(
        LEGACY_TRIGGER_RULE.encode("utf-8"), TRIGGER_RULE.encode("utf-8")
    )


def test_repo_scoped_install_without_git_repo_fails_loudly(env, tmp_path, capsys):
    home, project = env
    store = tmp_path / "store"

    exit_code = _run_install("--agent", "claude", "--local", "--store", str(store))

    assert exit_code == 2
    assert not (project / ".claude").exists()
    assert not store.exists()

    stderr = capsys.readouterr().err
    assert str(project) in stderr, "error must name the CWD that was rejected"
    assert ".git" in stderr, "error must name what was expected (a .git directory)"


def test_bare_copilot_agent_value_is_rejected(env, capsys):
    # D14: argparse `choices=` would reject this via `parser.error()`, which raises SystemExit
    # before `cmd_install` ever runs — an exit code, never a return, and never this message.
    exit_code = _run_install("--agent", "copilot")

    assert exit_code == 2
    stdout = capsys.readouterr().out
    assert "unknown agent" in stdout and "'copilot'" in stdout
    assert "copilot-ide" in stdout and "copilot-cli" in stdout, (
        "bare `copilot` must be rejected pointing users at the explicit mode names"
    )


def test_copilot_cli_agent_installs_personal_skills(env, tmp_path):
    home, project = env
    store = tmp_path / "store"

    exit_code = _run_install("--agent", "copilot-cli", "--store", str(store))

    assert exit_code == 0

    skills_root = home / ".copilot" / "skills"
    for skill_name in COPILOT_CLI_SKILLS:
        _assert_installed_skill(skills_root, skill_name)

    assert not (project / ".github").exists(), (
        "copilot-cli skills are HOME-scoped personal skills, not a repo file"
    )


def test_copilot_cli_skill_bodies_use_hyphenated_command_names(env, tmp_path):
    """Skill names cannot contain dots, so installed files must carry the names a Copilot CLI user
    can actually type."""
    home, project = env
    store = tmp_path / "store"

    _run_install("--agent", "copilot-cli", "--store", str(store))

    skills_root = home / ".copilot" / "skills"
    texts = {
        name: (skills_root / name / "SKILL.md").read_text(encoding="utf-8")
        for name in COPILOT_CLI_SKILLS
    }

    for name, text in texts.items():
        assert "/engmem.save" not in text, (
            f"{name}/SKILL.md still references a dotted command name that does "
            f"not exist in Copilot CLI"
        )

    assert "/engmem-save" in texts["engmem"]  # start template points at the save step
    assert "# /engmem-save " in texts["engmem-save"]  # title carries the real command
    assert "# /engmem-save-quick " in texts["engmem-save-quick"]


def test_claude_and_copilot_ide_installs_keep_dotted_command_names(env, tmp_path):
    home, project = env
    (project / ".git").mkdir()
    store = tmp_path / "store"

    _run_install("--agent", "claude", "--store", str(store))
    _run_install("--agent", "copilot-ide", "--store", str(store))

    claude_start = (home / ".claude" / "commands" / "engmem.md").read_text(encoding="utf-8")
    ide_start = (project / ".github" / "prompts" / "engmem.prompt.md").read_text(
        encoding="utf-8"
    )

    assert "/engmem.save" in claude_start, (
        "the hyphen substitution is copilot-cli-only; Claude commands stay dotted"
    )
    assert "/engmem.save" in ide_start, (
        "the IDE prompt files keep the dotted names their commands actually use"
    )


def test_missing_git_binary_fails_with_named_cause(env, tmp_path, monkeypatch, capsys):
    """Exit code 2, not the 1 a string-valued SystemExit yields. The fragments asserted below
    are the ones only the narrow FileNotFoundError clause emits — both messages say "git"."""
    home, project = env
    store = tmp_path / "store"
    monkeypatch.setenv("PATH", str(tmp_path / "empty-bin"))

    code = _run_install("--agent", "claude", "--store", str(store))
    err = capsys.readouterr().err

    assert code == 2
    assert "not found on PATH" in err and "Install git" in err
    assert "cannot run `git init`" not in err, "the generic OSError clause must not swallow this"
    assert err.startswith("error:")


def test_a_git_that_cannot_be_executed_fails_with_a_named_cause(env, tmp_path, monkeypatch, capsys):
    """A `git` on PATH that cannot be exec'd raises PermissionError, which the branch naming a
    missing binary never sees — and an uncaught OSError here is the traceback §5 rules out."""
    home, project = env
    store = tmp_path / "store"

    def refuse_to_exec(*args, **kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr("engmem.install.subprocess.run", refuse_to_exec)

    code = _run_install("--agent", "claude", "--store", str(store))
    out = capsys.readouterr()

    assert code == 2
    assert out.err.startswith("error:")
    assert "cannot run `git init`" in out.err and str(store) in out.err
    assert "not found on PATH" not in out.err, "an unexecutable `git` is present, not missing"
    assert "Permission denied" in out.out, "the OS reason must reach the stdout-only consumer"


MALFORMED_SKILL_TEMPLATE_CASES = [
    # `assert` is compiled away under `python -O`, leaving a bare StopIteration with no
    # diagnosable cause. Each case asserts the fragment only its own branch produces: both
    # messages contain "front matter", so that word alone cannot tell the two apart.
    pytest.param("no front matter here\n", "does not open", id="no-front-matter"),
    pytest.param(
        "---\ndescription: x\n\nBody with no closing fence\n",
        "unclosed",
        id="unclosed-front-matter",
    ),
]


@pytest.mark.parametrize(("template_text", "expected_substring"), MALFORMED_SKILL_TEMPLATE_CASES)
def test_malformed_skill_template_names_the_cause(template_text, expected_substring):
    from engmem.install import _to_skill_front_matter

    with pytest.raises(ValueError) as excinfo:
        _to_skill_front_matter(template_text, "engmem")

    message = str(excinfo.value)
    assert expected_substring in message
    assert "engmem" in message, "the message must name the skill it failed on"


def test_install_with_no_store_flag_falls_back_to_the_documented_default(env, monkeypatch):
    """The first command every user runs is `engmem install` with no flag, and nothing reached
    the default-store branch."""
    home, _ = env
    monkeypatch.delenv("ENGMEM_HOME", raising=False)

    code = _run_install("--agent", "claude")

    assert code == 0
    store = home / "Developer" / "engmem"
    assert (store / "sessions").is_dir()
    assert (store / ".git").is_dir()


def test_install_reports_on_stdout_when_trigger_rule_already_present(env, tmp_path, capsys):
    """D12: a silent skip left no way to tell an install that added the rule from one that quietly
    did nothing."""
    home, project = env
    store = tmp_path / "store"
    claude_md = home / ".claude" / "CLAUDE.md"
    claude_md.parent.mkdir(parents=True)
    original = (
        "Never run `engmem search` on the production store.\n"
        "Some other unrelated rule.\n"
    )
    claude_md.write_text(original, encoding="utf-8")

    exit_code = _run_install("--agent", "claude", "--store", str(store))
    out = capsys.readouterr().out

    assert exit_code == 0
    assert claude_md.read_text(encoding="utf-8") == original, (
        "install must not touch a file it decided already carries the rule"
    )
    assert "already present" in out.lower() or "not added" in out.lower(), (
        "a skipped trigger rule must be reported on stdout, not left silent"
    )


# D16: an existing regular file at a destination path used to raise NotADirectoryError (or
# exit 1 with a traceback, for the commands path) instead of a clean exit-2 diagnostic. The
# directory checks covered two of the paths install writes; every other one — the template
# files themselves, the copilot-cli skill directories, an instructions file engmem cannot
# decode — still crashed with a traceback, which §5 rules out for all of them.


def _occupy_store(home, project, store):
    store.write_text("not a directory", encoding="utf-8")
    return store


def _occupy_commands_dir(home, project, store):
    blocked = home / ".claude" / "commands"
    blocked.parent.mkdir(parents=True)
    blocked.write_text("not a directory", encoding="utf-8")
    return blocked


def _occupy_template_path(home, project, store):
    blocked = home / ".claude" / "commands" / "engmem.md"
    blocked.mkdir(parents=True)
    return blocked


def _occupy_desktop_config_dir(home, project, store):
    blocked = claude_desktop_config_path(home).parent
    blocked.parent.mkdir(parents=True)
    blocked.write_text("not a directory", encoding="utf-8")
    return blocked


def _occupy_skill_dir(home, project, store):
    blocked = home / ".copilot" / "skills" / "engmem"
    blocked.parent.mkdir(parents=True)
    blocked.write_text("not a directory", encoding="utf-8")
    return blocked


UNUSABLE_DESTINATION_CASES = [
    pytest.param("claude", _occupy_store, id="store-path-is-a-file"),
    pytest.param("claude", _occupy_commands_dir, id="commands-dir-is-a-file"),
    pytest.param("claude", _occupy_template_path, id="template-path-is-a-directory"),
    pytest.param("copilot-cli", _occupy_skill_dir, id="skill-dir-is-a-file"),
    pytest.param(
        "claude-desktop", _occupy_desktop_config_dir, id="desktop-config-dir-is-a-file"
    ),
]


@pytest.mark.parametrize(("agent", "block"), UNUSABLE_DESTINATION_CASES)
def test_a_destination_install_cannot_use_fails_with_exit_2(env, tmp_path, capsys, agent, block):
    home, project = env
    store = tmp_path / "store"

    blocked_path = block(home, project, store)
    exit_code = _run_install("--agent", agent, "--store", str(store))
    out = capsys.readouterr()

    assert exit_code == 2, "a blocked destination must be diagnosed, never a traceback"
    assert out.err.startswith("error:")
    assert str(blocked_path) in out.err
    assert str(blocked_path) in out.out, "the failure must be visible on stdout too (D14)"


UNDECODABLE_USER_FILE_CASES = [
    pytest.param("claude", lambda home: home / ".claude" / "CLAUDE.md", id="instructions"),
    # the config is read through the same helper, and an undecodable one would otherwise reach
    # `json.loads` as a UnicodeDecodeError — a ValueError `cmd_install` does not catch
    pytest.param(
        "claude-desktop", claude_desktop_config_path, id="claude-desktop-config"
    ),
]


@pytest.mark.parametrize(("agent", "path_fn"), UNDECODABLE_USER_FILE_CASES)
def test_a_user_file_engmem_cannot_decode_is_left_untouched(env, tmp_path, capsys, agent, path_fn):
    """Install rewrites both of these files whole; one it could not read would be rewritten from a
    lossy or empty reading of it."""
    home, project = env
    store = tmp_path / "store"
    path = path_fn(home)
    path.parent.mkdir(parents=True)
    original = "# Мои правила\n".encode("cp1251")
    path.write_bytes(original)

    exit_code = _run_install("--agent", agent, "--store", str(store))
    out = capsys.readouterr()

    assert exit_code == 2, "an undecodable file must be diagnosed, never a traceback"
    assert path.read_bytes() == original
    assert "UTF-8" in out.err and str(path) in out.err
    assert "UTF-8" in out.out and str(path) in out.out, (
        "the cause must reach the stdout-only consumer too (D14)"
    )


@pytest.mark.parametrize(("original", "newline"), INSTRUCTIONS_BYTE_CASES)
def test_install_appends_without_rewriting_the_bytes_already_there(
    env, tmp_path, original, newline
):
    r"""`read_text` translates the line endings and hides the BOM, so a caller that rebuilds the
    file from what it read hands the user a whole-file diff for a two-line append."""
    home, project = env
    store = tmp_path / "store"
    claude_md = home / ".claude" / "CLAUDE.md"
    claude_md.parent.mkdir(parents=True)
    claude_md.write_bytes(original)

    exit_code = _run_install("--agent", "claude", "--store", str(store))

    assert exit_code == 0
    appended = TRIGGER_SENTINEL.encode("utf-8") + newline + TRIGGER_RULE.encode("utf-8") + newline
    assert claude_md.read_bytes() == original + appended


@requires_symlinks
def test_a_symlinked_instructions_file_is_written_through_not_replaced(env, tmp_path):
    """A CLAUDE.md symlinked into a dotfiles repo is the common setup; replacing the link with a
    regular file detaches it from the repo that is supposed to track it."""
    home, project = env
    store = tmp_path / "store"
    dotfiles = tmp_path / "dotfiles"
    dotfiles.mkdir()
    real = dotfiles / "CLAUDE.md"
    real.write_text("# My rules\n", encoding="utf-8")
    claude_md = home / ".claude" / "CLAUDE.md"
    claude_md.parent.mkdir(parents=True)
    claude_md.symlink_to(real)

    exit_code = _run_install("--agent", "claude", "--store", str(store))

    assert exit_code == 0
    assert claude_md.is_symlink(), "install must not turn the link into a regular file"
    content = real.read_text(encoding="utf-8")
    assert content.startswith("# My rules\n")
    assert TRIGGER_RULE in content, "the rule belongs in the file the link points at"


# --- claude-desktop: writes one entry into Claude Desktop's own MCP config file,
# no templates and no trigger rule (there is no commands directory or global
# instructions file for this agent) ------------------------------------------------

import json
import os
import shlex
import subprocess
import sys
import tomllib


def test_claude_desktop_install_writes_mcp_server_entry(env, tmp_path):
    home, project = env
    store = tmp_path / "store"

    exit_code = _run_install("--agent", "claude-desktop", "--store", str(store))

    assert exit_code == 0
    config_path = claude_desktop_config_path(home)
    assert config_path.is_file()
    config = json.loads(config_path.read_text(encoding="utf-8"))
    entry = config["mcpServers"]["engmem"]
    assert entry["command"] == sys.executable
    assert entry["args"] == ["-m", "engmem.cli", "mcp", "--store", str(store)]


def test_claude_desktop_config_records_a_relative_store_as_an_absolute_path(env):
    """The entry outlives this process: Claude Desktop launches the server from a working
    directory of its own, where `--store notes` names a different directory, or none."""
    home, project = env

    exit_code = _run_install("--agent", "claude-desktop", "--store", "notes")

    assert exit_code == 0
    config = json.loads(claude_desktop_config_path(home).read_text(encoding="utf-8"))
    args = config["mcpServers"]["engmem"]["args"]
    recorded = Path(args[args.index("--store") + 1])

    assert recorded.is_absolute(), f"a relative store was recorded verbatim: {recorded}"
    assert recorded == project / "notes"


def test_claude_desktop_install_writes_no_templates_and_no_trigger_rule(env, tmp_path):
    """Claude Desktop has no commands directory and no instructions file, so install writes only
    the config entry."""
    home, project = env
    store = tmp_path / "store"

    _run_install("--agent", "claude-desktop", "--store", str(store))

    assert not (home / ".claude" / "commands").exists()
    assert not (home / ".claude" / "CLAUDE.md").exists()


def test_claude_desktop_install_merges_into_existing_config_preserving_other_servers(env, tmp_path):
    """The config belongs to the user and may already list other MCP servers, so install must
    merge, never overwrite."""
    home, project = env
    store = tmp_path / "store"
    config_path = claude_desktop_config_path(home)
    config_path.parent.mkdir(parents=True)
    original = {
        "mcpServers": {
            "some-other-server": {"command": "/usr/bin/other", "args": ["--flag"]}
        },
        "someUnrelatedTopLevelKey": True,
    }
    config_path.write_text(json.dumps(original), encoding="utf-8")

    exit_code = _run_install("--agent", "claude-desktop", "--store", str(store))

    assert exit_code == 0
    config = json.loads(config_path.read_text(encoding="utf-8"))
    assert config["mcpServers"]["some-other-server"] == original["mcpServers"]["some-other-server"]
    assert config["someUnrelatedTopLevelKey"] is True
    assert config["mcpServers"]["engmem"]["command"] == sys.executable


def test_claude_desktop_install_accepts_a_config_that_carries_a_byte_order_mark(env, tmp_path):
    """`json.loads` rejects a leading BOM, so a reading that kept one would refuse the install on a
    config that is perfectly valid."""
    home, project = env
    store = tmp_path / "store"
    config_path = claude_desktop_config_path(home)
    config_path.parent.mkdir(parents=True)
    original = {"mcpServers": {"some-other-server": {"command": "/usr/bin/other", "args": []}}}
    config_path.write_bytes(b"\xef\xbb\xbf" + json.dumps(original).encode("utf-8"))

    exit_code = _run_install("--agent", "claude-desktop", "--store", str(store))

    assert exit_code == 0, "a BOM-prefixed config must be read, not rejected as invalid JSON"
    written = config_path.read_bytes()
    assert not written.startswith(b"\xef\xbb\xbf"), (
        "engmem re-serialises this document whole, and RFC 8259 forbids emitting a BOM"
    )
    config = json.loads(written.decode("utf-8"))
    assert config["mcpServers"]["engmem"]["command"] == sys.executable
    assert config["mcpServers"]["some-other-server"] == original["mcpServers"]["some-other-server"]


def test_claude_desktop_install_rejects_malformed_config_without_discarding_it(env, tmp_path, capsys):
    home, project = env
    store = tmp_path / "store"
    config_path = claude_desktop_config_path(home)
    config_path.parent.mkdir(parents=True)
    original = "{not valid json"
    config_path.write_text(original, encoding="utf-8")

    exit_code = _run_install("--agent", "claude-desktop", "--store", str(store))
    out = capsys.readouterr()

    assert exit_code == 2
    assert out.err.startswith("error:")
    assert config_path.read_text(encoding="utf-8") == original, (
        "a malformed config must never be silently discarded or overwritten"
    )


def test_claude_desktop_install_survives_a_failed_write_without_losing_the_config(
    env, tmp_path, capsys, monkeypatch
):
    """The file holds every other MCP server the user configured, and engmem rewrites it whole —
    a torn write costs them entries engmem cannot put back."""
    home, project = env
    store = tmp_path / "store"
    config_path = claude_desktop_config_path(home)
    config_path.parent.mkdir(parents=True)
    original = json.dumps(
        {"mcpServers": {"some-other-server": {"command": "/usr/bin/other", "args": []}}}
    ).encode("utf-8")
    config_path.write_bytes(original)

    def refuse_to_commit(tmp, target):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("engmem.user_files.commit", refuse_to_commit)

    exit_code = _run_install("--agent", "claude-desktop", "--store", str(store))
    out = capsys.readouterr()

    assert exit_code == 2
    assert config_path.read_bytes() == original, (
        "a failed write must leave the config exactly as it was"
    )
    assert [p.name for p in config_path.parent.iterdir()] == [config_path.name], (
        "the staged temp file must not be left behind"
    )
    assert str(config_path) in out.out


def test_an_interrupt_during_the_commit_leaves_no_staged_copy_behind(env, tmp_path, monkeypatch):
    """The staged file is a full copy of a config that routinely carries other servers' API
    tokens, so an OSError-only cleanup orphans one on every interrupted run."""
    home, project = env
    store = tmp_path / "store"
    config_path = claude_desktop_config_path(home)
    config_path.parent.mkdir(parents=True)
    original = json.dumps(
        {"mcpServers": {"some-other-server": {"command": "/usr/bin/other", "args": []}}}
    ).encode("utf-8")
    config_path.write_bytes(original)

    def interrupted_commit(tmp, target):
        raise KeyboardInterrupt

    monkeypatch.setattr("engmem.user_files.commit", interrupted_commit)

    with pytest.raises(KeyboardInterrupt):
        _run_install("--agent", "claude-desktop", "--store", str(store))

    assert config_path.read_bytes() == original
    assert [p.name for p in config_path.parent.iterdir()] == [config_path.name], (
        "the staged copy must not outlive the interrupt that stopped the commit"
    )


@requires_permission_enforcement
def test_claude_desktop_install_into_an_unwritable_directory_fails_with_exit_2(
    env, tmp_path, capsys
):
    home, project = env
    store = tmp_path / "store"
    config_path = claude_desktop_config_path(home)
    config_path.parent.mkdir(parents=True)
    config_path.write_text("{}", encoding="utf-8")
    os.chmod(config_path.parent, 0o500)
    try:
        exit_code = _run_install("--agent", "claude-desktop", "--store", str(store))
        out = capsys.readouterr()
    finally:
        os.chmod(config_path.parent, 0o700)

    assert exit_code == 2, "an unwritable config directory must be diagnosed, not a traceback"
    assert str(config_path) in out.err
    assert str(config_path) in out.out


@requires_posix_modes
def test_a_claude_desktop_config_engmem_creates_is_private(env, tmp_path):
    """Other servers' entries in this file routinely carry API tokens, and engmem is the one
    creating it when it is absent."""
    import stat

    home, project = env
    store = tmp_path / "store"

    _run_install("--agent", "claude-desktop", "--store", str(store))

    config_path = claude_desktop_config_path(home)
    assert stat.S_IMODE(config_path.stat().st_mode) == 0o600


@requires_posix_modes
def test_installing_into_an_existing_config_keeps_the_mode_the_user_set(env, tmp_path):
    import stat

    home, project = env
    store = tmp_path / "store"
    config_path = claude_desktop_config_path(home)
    config_path.parent.mkdir(parents=True)
    config_path.write_text("{}", encoding="utf-8")
    os.chmod(config_path, 0o640)

    _run_install("--agent", "claude-desktop", "--store", str(store))

    assert stat.S_IMODE(config_path.stat().st_mode) == 0o640


HOME_SCOPED_AGENT_REJECTS_LOCAL_CASES = [
    # claude-desktop always writes under $HOME, so `--local` would silently be a no-op
    pytest.param(
        "claude-desktop", lambda home: claude_desktop_config_path(home), id="claude-desktop"
    ),
    # copilot-cli reads skills only from `~/.copilot/skills`, so `--local` cannot be honoured
    pytest.param("copilot-cli", lambda home: home / ".copilot", id="copilot-cli"),
]


@pytest.mark.parametrize(("agent", "sentinel_path_fn"), HOME_SCOPED_AGENT_REJECTS_LOCAL_CASES)
def test_home_scoped_agent_rejects_local_flag(env, tmp_path, capsys, agent, sentinel_path_fn):
    home, project = env
    store = tmp_path / "store"

    exit_code = _run_install("--agent", agent, "--local", "--store", str(store))
    err = capsys.readouterr().err

    assert exit_code == 2
    assert "--local" in err
    assert agent in err
    assert not sentinel_path_fn(home).exists()


# ---------------------------------------------------------------------------
# Claude Desktop's config lives in a different place per platform, and only one
# of those branches is ever taken on the machine running the suite.
# ---------------------------------------------------------------------------


CLAUDE_DESKTOP_CONFIG_PATH_CASES = [
    pytest.param(
        "win32",
        "Roaming",
        ("Roaming", "Claude", "claude_desktop_config.json"),
        id="windows",
    ),
    # a stripped environment without %APPDATA% must still resolve somewhere sane, not crash
    pytest.param(
        "win32",
        None,
        ("AppData", "Roaming", "Claude", "claude_desktop_config.json"),
        id="windows-without-appdata",
    ),
    pytest.param(
        "darwin",
        None,
        ("Library", "Application Support", "Claude", "claude_desktop_config.json"),
        id="off-windows",
    ),
]


@pytest.mark.parametrize(
    ("platform", "appdata_subdir", "expected_parts"), CLAUDE_DESKTOP_CONFIG_PATH_CASES
)
def test_claude_desktop_config_path_per_platform(
    monkeypatch, tmp_path, platform, appdata_subdir, expected_parts
):
    from engmem.mcp_clients import claude_desktop_config_path

    monkeypatch.setattr("engmem.mcp_clients.sys.platform", platform)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    if appdata_subdir is None:
        monkeypatch.delenv("APPDATA", raising=False)
    else:
        monkeypatch.setenv("APPDATA", str(tmp_path / appdata_subdir))

    path = claude_desktop_config_path()

    assert path == tmp_path.joinpath(*expected_parts)


def test_the_sandbox_home_is_actually_where_the_code_looks(env):
    """`setenv("HOME")` is a no-op on Windows, where `expanduser` reads USERPROFILE, then
    HOMEDRIVE+HOMEPATH."""
    home, _ = env

    assert Path.home() == home
    assert Path(os.path.expanduser("~")) == home
    assert claude_desktop_config_path(home).is_relative_to(home), (
        "the Desktop config must resolve inside the sandbox on every platform"
    )


STORE_NOTE = "engmem commands run without --store"
ONE_OFF_NOTE = "note: --store is used by this install only"


def _store_set_command(store: Path) -> str:
    path = subprocess.list2cmdline([str(store)]) if sys.platform == "win32" else shlex.quote(str(store))
    return f"engmem store set {path}"


@pytest.mark.parametrize("agent", ["claude", "copilot-ide", "copilot-cli", "skills"])
def test_a_store_the_templates_will_not_find_is_named_on_stdout(env, tmp_path, monkeypatch, capsys, agent):
    """The templates resolve $ENGMEM_HOME or the default; an `install --store X` that said nothing
    left every later draft and search in a different store than the one just created."""
    monkeypatch.delenv("ENGMEM_HOME", raising=False)
    _home, project = env
    (project / ".git").mkdir()  # copilot-ide installs into the repository it runs in
    store = tmp_path / "elsewhere"

    assert _run_install("--agent", agent, "--store", str(store)) == 0
    lines = capsys.readouterr().out.splitlines()

    assert lines[0].startswith(f"engmem installed: store={store}, agent={agent}")
    notes = [line for line in lines if STORE_NOTE in line]
    assert len(notes) == 1 and _store_set_command(store) in notes[0], lines
    assert notes[0].startswith(ONE_OFF_NOTE)
    assert "installed templates" in notes[0] and "MCP entry" not in notes[0]


@pytest.mark.parametrize("agent", ["claude", "codex", "claude-desktop"])
def test_a_store_matching_engmem_home_prints_no_store_note(env, tmp_path, monkeypatch, capsys, agent):
    store = tmp_path / "configured"
    monkeypatch.setenv("ENGMEM_HOME", str(store))

    assert _run_install("--agent", agent, "--store", str(store)) == 0

    out = capsys.readouterr().out
    assert STORE_NOTE not in out and "launches the server with --store" not in out


def test_the_default_store_prints_no_store_note(env, monkeypatch, capsys):
    monkeypatch.delenv("ENGMEM_HOME", raising=False)

    assert _run_install("--agent", "claude") == 0

    assert STORE_NOTE not in capsys.readouterr().out


@pytest.mark.parametrize(("agent", "client"), [("codex", "Codex"), ("claude-desktop", "Claude Desktop")])
def test_install_names_both_the_saved_mcp_store_and_the_cli_store(env, tmp_path, capsys, agent, client):
    home, _ = env
    store = tmp_path / "team notes"

    assert _run_install("--agent", agent, "--store", str(store)) == 0

    if agent == "codex":
        config = tomllib.loads((home / ".codex" / "config.toml").read_text(encoding="utf-8"))
        entry = config["mcp_servers"]["engmem"]
    else:
        config = json.loads(claude_desktop_config_path(home).read_text(encoding="utf-8"))
        entry = config["mcpServers"]["engmem"]
    assert entry["args"][-2:] == ["--store", str(store)]
    out = capsys.readouterr().out
    assert ONE_OFF_NOTE not in out
    notes = [line for line in out.splitlines() if STORE_NOTE in line]
    assert len(notes) == 1 and _store_set_command(store) in notes[0], notes
    assert f"{client}'s MCP entry launches the server with --store {store}" in notes[0]
    assert f"{STORE_NOTE} use {home / 'Developer' / 'engmem'} (default)" in notes[0]
    assert ("installed templates" in notes[0]) == (agent == "codex")


def test_install_leaves_a_custom_codex_mcp_entry_and_its_store_alone(env, tmp_path, capsys):
    home, _ = env
    config = home / ".codex" / "config.toml"
    config.parent.mkdir()
    custom = b'[mcp_servers.engmem]\ncommand = "custom"\nargs = ["--store", "other"]\n'
    config.write_bytes(custom)
    store = tmp_path / "elsewhere"

    assert _run_install("--agent", "codex", "--store", str(store)) == 0

    assert config.read_bytes() == custom
    out = capsys.readouterr().out
    assert "launches the server with --store" not in out
    notes = [line for line in out.splitlines() if STORE_NOTE in line]
    assert len(notes) == 1 and "Codex's existing MCP entry is unchanged" in notes[0]
    assert f"{STORE_NOTE} use {home / 'Developer' / 'engmem'} (default)" in notes[0]
    assert _store_set_command(store) in notes[0]


@pytest.mark.parametrize("agent", ["claude", "codex", "claude-desktop"])
def test_a_store_other_than_engmem_home_is_named_on_stdout(env, tmp_path, monkeypatch, capsys, agent):
    configured = tmp_path / "prior notes"
    monkeypatch.setenv("ENGMEM_HOME", str(configured))
    store = tmp_path / "team notes"

    assert _run_install("--agent", agent, "--store", str(store)) == 0

    notes = [line for line in capsys.readouterr().out.splitlines() if STORE_NOTE in line]
    assert len(notes) == 1 and f"Set ENGMEM_HOME to {store}" in notes[0], notes
    assert f"{STORE_NOTE} use {configured} (ENGMEM_HOME)" in notes[0]
    assert "ENGMEM_HOME=" not in notes[0] and "engmem store set" not in notes[0]


def test_a_relative_store_that_resolves_to_engmem_home_prints_no_store_note(env, monkeypatch, capsys):
    _home, project = env
    monkeypatch.setenv("ENGMEM_HOME", str(project / "configured"))

    assert _run_install("--agent", "claude", "--store", "configured") == 0

    assert STORE_NOTE not in capsys.readouterr().out


@requires_symlinks
def test_a_store_reached_through_a_symlink_prints_no_store_note(env, tmp_path, monkeypatch, capsys):
    """`/tmp` and `/private/tmp` on macOS are one directory; naming them apart warned about a
    store the templates will in fact find."""
    real = tmp_path / "real-store"
    real.mkdir()
    link = tmp_path / "linked-store"
    link.symlink_to(real, target_is_directory=True)
    monkeypatch.setenv("ENGMEM_HOME", str(link))

    assert _run_install("--agent", "claude", "--store", str(real)) == 0

    assert STORE_NOTE not in capsys.readouterr().out
