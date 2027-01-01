import re
import shlex

import pytest

from engmem import cli
from support.docs import ACTIVE_CONTENT, replaced, write_file
from support.paths import REPO_ROOT


README = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
GUIDE = (REPO_ROOT / "docs" / "guide.md").read_text(encoding="utf-8")


def _help(capsys, *args):
    with pytest.raises(SystemExit) as result:
        cli.main([*args, "--help"])
    out, err = capsys.readouterr()
    assert result.value.code == 0
    assert not err
    return " ".join(out.split())


def test_root_help_offers_valid_first_steps_before_the_command_list(capsys, monkeypatch):
    monkeypatch.setenv("COLUMNS", "80")
    intro, separator, _ = _help(capsys).partition("save unfinished work from stdin")
    assert separator
    parser = cli.build_parser()
    for command in ("walkthrough retry", "install --agent codex", "doctor --agent codex"):
        assert f"engmem {command}" in intro
        parser.parse_args(command.split())
    task = re.search(r"\$engmem(?![\w-])", intro)
    assert task
    assert intro.index("engmem doctor") < task.start() < intro.index("$engmem-save-quick")
    assert intro.index("$engmem-save-quick") < intro.index("engmem search")


def test_readme_chooses_demo_by_capability_and_pins_the_release_checkout(capsys):
    demo = README.split("## Try the demo")[1].split("\n## ")[0]
    assert "retry" in _help(capsys, "walkthrough")
    assert demo.index("engmem walkthrough --help") < demo.index("engmem walkthrough retry")
    clone = "git clone --depth 1 --branch v0.5.0 https://github.com/AlejandroKolio/engmem.git"
    assert demo.index(clone) < demo.index("uv run --isolated --locked --no-dev scripts/demo.py")


def test_first_run_explains_empty_memory_and_how_to_check_the_store():
    for text in (README, GUIDE):
        assert "no documents" in text
        assert "engmem store show" in text
    assert "uv tool dir --bin" in GUIDE
    assert "type -a engmem" in GUIDE
    assert "pipx ensurepath" in GUIDE
    first_save = GUIDE.split("### First save")[1].split("\n### ")[0]
    assert "[mcp_servers.engmem]" in first_save
    assert "engmem install --agent codex --store" in first_save


def test_quick_start_commands_recover_a_saved_reason_and_source(
    store, monkeypatch, capsys, new_process
):
    quick = README.split("## Quick start")[1].split("\n## ")[0]
    shell = re.findall(r"^```bash\n(.*?)^```", quick, re.MULTILINE | re.DOTALL)
    commands = [shlex.split(line) for block in shell for line in block.splitlines()]
    assert not any(line and line[0].startswith(("$engmem", "/engmem")) for line in commands)
    search, read = [
        line[1:] for line in commands if line[:2] in (["engmem", "search"], ["engmem", "read"])
    ]
    assert read[2:] == ["--role", "decisions"]
    monkeypatch.setenv("ENGMEM_HOME", str(store))
    assert cli.main(search) == 0
    assert "prior context: none found" in capsys.readouterr().out

    note = replaced(ACTIVE_CONTENT, "## Landmines", "- Source: WidgetCache.java\n\n## Landmines")
    write_file(store / "sessions", "20260101-widget-cache.md", note)
    new_process()
    assert cli.main(search) == 0
    assert f"{read[1]}@" in capsys.readouterr().out
    assert cli.main(read) == 0
    result = capsys.readouterr().out
    assert "cold start latency" in result
    assert "Source: WidgetCache.java" in result
    assert "## Landmines" not in result


def test_first_save_asks_again_after_edits():
    first_save = " ".join(GUIDE.split("### First save")[1].split("\n### ")[0].split())
    assert "also approve the save" not in first_save
    assert "After any edit, review the new preview and approve it separately" in first_save
