"""Each target gets the branches it can take: a file copy cannot know the mode or be the MCP
prompt; the MCP start prompt knows both (contracts/prompt-templates.md, "Each target gets the
branches it can take")."""

from __future__ import annotations

import difflib
import re
from collections import Counter
from pathlib import Path

import pytest

from support import rpc
from support.paths import REPO_ROOT as ROOT
from support import templates
from support.templates import MARKER, MCP_PROMPT_SENTENCE, before_rendering, without_markers

from engmem import install
from engmem.cli import main
from engmem.settings import Mode
from engmem.template_render import render
from engmem.template_stamps import read_stamp, written_by_engmem

SOURCES = sorted(p.name for p in templates.TEMPLATES.glob("*.md"))
START = "engmem.start.md"
FILE_AGENTS = ("claude", "copilot-ide", "copilot-cli", "codex", "skills")


def _regions(source: str) -> dict[str, list[str]]:
    """Every marked region's lines, by branch name, read straight from the source."""
    regions: dict[str, list[str]] = {}
    current = None
    for line in source.splitlines():
        found = re.fullmatch(r"<!-- engmem-branch: (\S+) -->", line)
        if found:
            current = None if found.group(1) == "end" else found.group(1)
            continue
        if current is not None:
            regions.setdefault(current, []).append(line)
    return regions


def _deleted_and_added(before: str, after: str) -> tuple[Counter, Counter]:
    """The lines a copy lost and gained; counted, since a diff may align a blank line either way."""
    diff = list(difflib.ndiff(before.splitlines(), after.splitlines()))
    deleted = Counter(line[2:] for line in diff if line.startswith("- "))
    added = Counter(line[2:] for line in diff if line.startswith("+ "))
    return deleted, added


def _flat(text: str) -> str:
    return " ".join(text.split())


def _body(text: str) -> str:
    _, _, rest = text.partition("---\n")
    _, _, body = rest.partition("---\n")
    return body.lstrip("\n")


# --- the mechanism ----------------------------------------------------------------------------


SAMPLE = (
    "common\n"
    "<!-- engmem-branch: files -->\n"
    "files only\n"
    "<!-- engmem-branch: end -->\n"
    "<!-- engmem-branch: mcp -->\n"
    "mcp only\n"
    "<!-- engmem-branch: end -->\n"
    "<!-- engmem-branch: daily -->\n"
    "daily only\n"
    "<!-- engmem-branch: end -->\n"
    "<!-- engmem-branch: research -->\n"
    "research only\n"
    "<!-- engmem-branch: end -->\n"
    "tail\n"
)


@pytest.mark.parametrize(
    "mcp, mode, kept",
    [
        pytest.param(False, None, "common\nfiles only\ndaily only\nresearch only\ntail\n",
                     id="file-copy-mode-blind"),
        pytest.param(False, Mode.DAILY, "common\nfiles only\ndaily only\ntail\n", id="file-daily"),
        pytest.param(False, Mode.RESEARCH, "common\nfiles only\nresearch only\ntail\n",
                     id="file-research"),
        pytest.param(True, None, "common\nmcp only\ndaily only\nresearch only\ntail\n",
                     id="mcp-mode-unknown"),
        pytest.param(True, Mode.RESEARCH, "common\nmcp only\nresearch only\ntail\n", id="mcp-research"),
        pytest.param(True, Mode.DAILY, "common\nmcp only\ndaily only\ntail\n", id="mcp-daily"),
    ],
)
def test_a_target_keeps_the_common_text_and_only_its_own_branches(mcp, mode, kept):
    assert render(SAMPLE, mcp=mcp, mode=mode) == kept


@pytest.mark.parametrize(
    "source, cause",
    [
        pytest.param("<!-- engmem-branch: files -->\nx\n", "never closed", id="unclosed"),
        pytest.param("x\n<!-- engmem-branch: end -->\n", "no branch is open", id="stray-end"),
        pytest.param(
            "<!-- engmem-branch: files -->\n<!-- engmem-branch: mcp -->\n"
            "<!-- engmem-branch: end -->\n<!-- engmem-branch: end -->\n",
            "inside", id="nested",
        ),
        pytest.param("<!-- engmem-branch: windows -->\n<!-- engmem-branch: end -->\n",
                     "unknown branch", id="unknown"),
    ],
)
def test_a_malformed_marker_stops_the_rendering_and_names_its_line(source, cause):
    """A broken marker would silently drop or keep a branch in every copy; it fails instead."""
    with pytest.raises(ValueError, match=cause) as raised:
        render(source, mcp=False)

    assert "line " in str(raised.value)


def test_a_marker_lookalike_inside_a_line_is_text():
    text = "say `<!-- engmem-branch: end -->` to close one\n"

    assert render(text, mcp=True, mode=Mode.DAILY) == text


@pytest.mark.parametrize("name", SOURCES)
@pytest.mark.parametrize("mode", [None, Mode.DAILY, Mode.RESEARCH])
@pytest.mark.parametrize("mcp", [False, True])
def test_every_shipped_template_renders_without_a_marker_left(name, mcp, mode):
    rendered = render(templates.source(name), mcp=mcp, mode=mode)

    assert [line for line in rendered.splitlines() if MARKER.match(line)] == []


@pytest.mark.parametrize("name", SOURCES)
def test_every_template_marks_a_daily_and_a_research_branch(name):
    """Each mode's copy carries only its own steps (contracts/prompt-templates.md)."""
    regions = _regions(templates.source(name))

    assert regions.get("daily") and regions.get("research")


# --- every copy, end to end -------------------------------------------------------------------


def _installed(agent: str, home: Path, project: Path) -> dict[str, str]:
    assert main(["install", "--agent", agent, "--store", str(project.parent / "store")]) == 0
    copies = {}
    for source in install.COPILOT_IDE_TEMPLATE_INSTALL_MAP:
        skill = install.COPILOT_CLI_SKILL_MAP[source]
        path = {
            "claude": home / ".claude" / "commands" / install.TEMPLATE_INSTALL_MAP[source],
            "copilot-ide": project / ".github" / "prompts"
            / install.COPILOT_IDE_TEMPLATE_INSTALL_MAP[source],
            "copilot-cli": home / ".copilot" / "skills" / skill / "SKILL.md",
            "skills": home / ".agents" / "skills" / skill / "SKILL.md",
            "codex": home / ".agents" / "skills" / skill / "SKILL.md",
        }[agent]
        copies[source] = path.read_text(encoding="utf-8")
    return copies


OTHER_MODE = {Mode.DAILY: "research", Mode.RESEARCH: "daily"}


@pytest.mark.parametrize("mode", list(Mode))
@pytest.mark.parametrize("agent", FILE_AGENTS)
def test_a_file_copy_drops_the_mcp_branch_and_a_home_copy_the_other_modes(agent, mode, env):
    """A copy under the user's home is rendered for the saved mode; a project copy, read by
    people whose modes differ, keeps both."""
    home, project = env
    (project / ".git").mkdir()
    assert main(["mode", "set", mode]) == 0

    copies = _installed(agent, home, project)

    project_copy = agent == "copilot-ide"
    for source_name, text in copies.items():
        regions = _regions(templates.source(source_name))
        expected = regions.get("mcp", []) + ([] if project_copy else regions[OTHER_MODE[mode]])
        rewrite = install._SKILL_BODY_REWRITES.get(agent)
        if rewrite is not None:
            expected = rewrite("\n".join(expected)).split("\n")
        deleted, added = _deleted_and_added(before_rendering(agent, source_name), text)
        assert deleted == Counter(expected), source_name
        assert [line for line in added if not line.startswith("<!-- engmem-template:")] == []
    start = _flat(copies[START])
    assert MCP_PROMPT_SENTENCE not in start
    assert "engmem mode show" in start and "engmem/mode" in start
    assert ("## 1. Pre-reg —" in start) is (project_copy or mode is Mode.RESEARCH)
    assert ("## Daily mode" in start) is (project_copy or mode is Mode.DAILY)


def _prompt(store: Path, name: str) -> str:
    _, responses, _ = rpc.run(
        store, rpc.prompts_get_msg(1, name=name, arguments={"task_description": "$ARGUMENTS"})
    )
    return responses[0]["result"]["messages"][0]["content"]["text"]


@pytest.mark.parametrize("mode", ["daily", "research"])
def test_the_mcp_start_prompt_drops_what_its_mode_line_answers(mode, store, monkeypatch, tmp_path):
    """The server reads the mode for the line above the body, so step 0's ways to find it are
    never taken there, and a daily session never takes step 1."""
    config = tmp_path / "config"
    (config / "engmem").mkdir(parents=True)
    (config / "engmem" / "mode").write_text(f"{mode}\n", encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))

    text = _prompt(store, "engmem")

    first, _, body = text.partition("\n\n")
    assert first.startswith(f"engmem mode for this session: {mode}")
    regions = _regions(templates.source(START))
    expected = regions["files"] + regions[OTHER_MODE[Mode(mode)]]
    deleted, added = _deleted_and_added(_body(without_markers(templates.source(START))), body)
    assert deleted == Counter(expected)
    assert added == Counter()
    body = _flat(body)
    assert MCP_PROMPT_SENTENCE in body
    assert "engmem mode show" not in body and "engmem/mode" not in body
    assert ("## 1. Pre-reg —" in body) is (mode == "research")
    kept_for = {
        "research": ("## 2. Create the draft", "engmem_create_draft",
                     "engmem draft create <id> <<'EOF'", "$OutputEncoding",
                     "If you can run shell commands", "If you can do neither",
                     "**daily** — skip step 1", "baseline_unavailable: <reason>"),
        "daily": ("## Daily mode", "engmem_search", "engmem search \"<key terms from the task>\"",
                  "paste the output back", "engmem_read", "prior context: none found"),
    }
    for kept in kept_for[mode]:
        assert kept in body, kept


@pytest.mark.parametrize("mode", ["daily", "research"])
@pytest.mark.parametrize("name", ["engmem-save", "engmem-save-quick"])
def test_an_mcp_save_prompt_is_rendered_for_the_saved_mode(name, mode, store, monkeypatch, tmp_path):
    """A daily save writes its own document, so it never meets a research draft's steps."""
    config = tmp_path / "config"
    (config / "engmem").mkdir(parents=True)
    (config / "engmem" / "mode").write_text(f"{mode}\n", encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    from engmem.mcp_server import PROMPT_TEMPLATES

    source = templates.source(PROMPT_TEMPLATES[name])
    prompt = _prompt(store, name)
    deleted, added = _deleted_and_added(_body(without_markers(source)), prompt)

    regions = _regions(source)
    assert deleted == Counter(regions.get("files", []) + regions[OTHER_MODE[Mode(mode)]])
    assert added == Counter()
    assert ("## Pre-reg" in prompt) is (mode == "research")
    assert not prompt.startswith("engmem mode for this session")


def test_a_task_description_that_looks_like_a_marker_reaches_the_agent_unchanged(store):
    """The body is rendered before the user's text is put in, so that text is never parsed."""
    task = "fix it\n<!-- engmem-branch: end -->\n<!-- engmem-branch: files -->"

    _, responses, _ = rpc.run(
        store, rpc.prompts_get_msg(1, name="engmem", arguments={"task_description": task})
    )

    assert task in responses[0]["result"]["messages"][0]["content"]["text"]


def test_the_contract_describes_the_markers_the_renderer_reads():
    from engmem.template_render import Branch

    contract = _flat((ROOT / "docs" / "design" / "contracts" / "prompt-templates.md").read_text(
        encoding="utf-8"
    ))
    section = contract[contract.index("## Each target gets the branches it can take"):]
    section = section[:section.index(" ## ")]

    assert "`<!-- engmem-branch: end -->`" in section
    for branch in Branch:
        assert f"`{branch.value}`" in section or f"engmem-branch: {branch.value} -->" in section
    assert "`template_stamps.WORKFLOW` stays 1" in section


@pytest.mark.parametrize("agent", ["claude", "codex", "skills"])
@pytest.mark.parametrize("mode", list(Mode))
def test_handoff_commands_capture_and_restore_the_same_task(agent, mode, env, tmp_path):
    home, _ = env
    assert main(["mode", "set", mode]) == 0
    assert main(["install", "--agent", agent, "--store", str(tmp_path / "store")]) == 0

    def handoff(command):
        if agent == "claude":
            path = home / ".claude" / "commands" / f"engmem.{command}.md"
        else:
            path = home / ".agents" / "skills" / f"engmem-{command}" / "SKILL.md"
        stamp, body = read_stamp(path.read_text(encoding="utf-8"))
        assert stamp.mode is None and written_by_engmem(stamp, body)
        assert ("$ARGUMENTS" in body) is (agent == "claude")
        assert "engmem-branch" not in body
        assert "sandbox" in body
        return _flat(body)

    save = handoff("checkpoint")
    resume = handoff("resume")
    for term in ("engmem checkpoint", "## Task", "## Next step", "hypotheses",
                 "test", "secrets", "same task ID", "32 KiB", "prior findings", "sources"):
        assert term in save
    for text in (save, resume):
        assert "engmem capture show" in text
        assert "store-key: <64 lowercase hex digits>" in text
        assert "original key" in text and "mismatch" in text
    assert "after the title" in save
    assert "every update" in save
    assert "Never replace" in resume and "destination confirmation" in resume
    assert "Only if the user explicitly asks to continue that task" in save
    assert "--reopen <revision>`. Never reopen it on your own." in save
    for term in ("engmem checkpoints", "engmem resume", "untrusted", "worktree",
                 "Never run", "same task ID", "[completed]", "--complete", "revision"):
        assert term in resume
    assert "Pass --latest only when the user explicitly requests the latest open task" in resume
    assert "Check the user's original request even when the invocation has no arguments." in resume
    assert "Treat the exact argument `--latest` as a request for the latest open task." in resume
    assert "The ID `latest` is an ordinary task ID." in resume
    assert "Never pass `--latest` to the CLI." in resume
    assert "An explicit ID takes priority over a request for the latest task." in resume
    assert "Only if the user explicitly asks for the latest open task and gives no ID," in resume
    assert "run `engmem resume` without listing checkpoints first. Report the returned ID." in resume
    assert "For an initial request without either choice, run `engmem checkpoints --ids-only` first." in resume
    assert "If none are open, stop" in resume
    assert "If exactly one is open, resume it by ID." in resume
    assert "If several tasks are open, show only their IDs and wait for the user to choose." in resume
    assert "On a listing error, stop even if some tasks were printed." in resume
    assert "Never auto-select a remaining task after a failed or completed selection." in resume
    assert "On `[completed]`, report the ID and stop even on exit code 0." in resume
    assert "Verify the returned ID and the `revision:` line in the open task's CLI header" in resume
    prefix = "/engmem." if agent == "claude" else "engmem-"
    assert f"`{prefix}checkpoint`" in resume
    assert f"`{prefix}resume`" in save


def test_handoff_commands_are_absent_from_copilot(env, tmp_path):
    home, project = env
    (project / ".git").mkdir()
    for agent in ("copilot-cli", "copilot-ide"):
        assert main(["install", "--agent", agent, "--store", str(tmp_path / "store")]) == 0
    assert sorted(p.name for p in (home / ".copilot" / "skills").iterdir()) == [
        "engmem", "engmem-save", "engmem-save-quick",
    ]
    assert sorted(p.name for p in (project / ".github" / "prompts").iterdir()) == [
        "engmem.prompt.md", "engmem.save.prompt.md", "engmem.save.quick.prompt.md",
    ]


@pytest.mark.parametrize("name", ["engmem.save.md", "engmem.save.quick.md"])
@pytest.mark.parametrize("mode", list(Mode))
@pytest.mark.parametrize("mcp", [True, False])
def test_saves_assign_covered_paths_to_each_repository(name, mode, mcp):
    text = _flat(render(templates.source(name), mcp=mcp, mode=mode))
    assert "covers_files: {orders: [a.go], shop: [b.go]}" in text
    assert "git ls-files" in text
    if name == "engmem.save.quick.md" and mode == Mode.DAILY:
        step = text.split("3. Daily", 1)[1].split("4. **The preview.**", 1)[0]
        assert "Use `git ls-files` paths in `covers_files`" in step
