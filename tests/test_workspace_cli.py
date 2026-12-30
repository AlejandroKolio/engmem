import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from support import rpc
from support.docs import write_file
from engmem.cli import main


def _ws(*args):
    return main(["workspace", *map(str, args)])


@pytest.fixture
def pair(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    for name in ("work", "study"):
        root = tmp_path / name
        root.mkdir()
        store = tmp_path / f"{name}-memory"
        assert _ws("create", name, "--root", root, "--store", store) == 0
        write_file(store / "sessions", "shared-doc.md",
                   f"---\nid: shared-doc\ntitle: Beacon {name}\nstatus: active\n"
                   f"repos: [one, two]\n---\n## Decision Log\nBeacon {name}-only\n")
    capsys.readouterr()
    return tmp_path


def test_switch_scope_and_override(pair, monkeypatch, capsys):
    work = pair / "work-memory"
    monkeypatch.setenv("ENGMEM_HOME", str(work))
    assert main(["search", "Beacon"]) == 2
    assert "work-only" not in capsys.readouterr().out
    assert _ws("use", "work") == 0
    assert "MCP" in capsys.readouterr().out
    monkeypatch.chdir(pair / "study")
    assert _ws("use", "work") == 0
    assert "study" in capsys.readouterr().out
    for repo in ["one", "two"]:
        assert main(["search", "Beacon", "--repo", repo]) == 0
        out = capsys.readouterr().out
        assert "study-only" in out and "work-only" not in out
    assert main(["read", "shared-doc", "--store", str(work)]) == 0
    assert "work-only" in capsys.readouterr().out
    assert main(["store", "show"]) == 0
    assert "workspace study" in capsys.readouterr().out
    monkeypatch.chdir(pair)
    assert main(["read", "shared-doc"]) == 0
    assert "work-only" in capsys.readouterr().out
    assert _ws("use", "--clear") == 0
    assert main(["read", "shared-doc"]) == 2


def test_manage_without_deleting(pair, monkeypatch, capsys):
    root = pair / "new"
    root.mkdir()
    assert _ws("bind", "study", root) == 0
    monkeypatch.chdir(root)
    assert _ws("list") == 0
    assert str(root.resolve()) in capsys.readouterr().out
    assert main(["read", "shared-doc"]) == 0
    assert _ws("unbind", "study", root) == 0
    assert main(["read", "shared-doc"]) == 2
    assert _ws("remove", "study") == 0
    assert (pair / "study-memory/sessions/shared-doc.md").is_file()
    assert _ws("use", "study") == 2


def _server(pair, args):
    messages = [rpc.initialize_msg(), rpc.tools_call_msg(2, arguments={"query": "Beacon"})]
    return subprocess.run(
        [sys.executable, "-m", "engmem.cli", *args], cwd=pair / "work",
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
        input="".join(json.dumps(m) + "\n" for m in messages),
        capture_output=True, encoding="utf-8", timeout=30,
    )


def test_pinned_server_ignores_cwd_and_fallback(pair, capsys):
    assert _ws("use", "work") == 0
    capsys.readouterr()
    assert _ws("mcp", "study", "--read-only") == 0
    config = json.loads(capsys.readouterr().out)
    assert config["command"] == sys.executable
    assert config["args"][:2] == ["-m", "engmem.cli"] and "--read-only" in config["args"]
    args = config["args"][2:]
    p = _server(pair, args)
    assert p.returncode == 0, p.stderr
    assert "study-only" in p.stdout and "work-only" not in p.stdout
    for args in (["mcp", "--workspace", "absent"], args + ["--store", str(pair)]):
        p = _server(pair, args)
        assert p.returncode == 2 and not p.stdout and p.stderr


def test_demo_shell_does_not_inherit_the_real_workspace(pair, monkeypatch):
    from engmem import handoff, walkthrough
    from engmem.runtime import resolve_store

    assert _ws("use", "work") == 0
    root = pair / "demo"
    demo = handoff.Layout.under(root)
    for env in [demo.codex_env, demo.claude_env, walkthrough.Layout.under(root).env]:
        with monkeypatch.context() as context:
            for name, value in env.items():
                context.setenv(name, value)
            assert resolve_store(None) == root / "store"


def test_workspace_writes_do_not_cross_stores(pair, monkeypatch, capsys):
    from support.docs import DRAFT_CONTENT, piped_stdin

    monkeypatch.chdir(pair / "study")
    monkeypatch.setattr(sys, "stdin", piped_stdin(DRAFT_CONTENT))
    name = "20260101-widget-cache"
    assert main(["draft", "create", name]) == 0
    assert (pair / "study-memory/sessions" / f"{name}.md").is_file()
    assert not (pair / "work-memory/sessions" / f"{name}.md").exists()


def test_demo_prepared_before_registration_keeps_its_store(tmp_path, monkeypatch):
    from engmem.walkthrough import Layout
    from engmem.runtime import resolve_store, StoreSettingError

    layout = Layout.under(tmp_path / "demo")
    layout.store.mkdir(parents=True)
    (layout.root / ".engmem-walkthrough").write_bytes(b"engmem walkthrough codex\n")
    env = layout.env
    assert _ws("create", "work", "--store", tmp_path / "real") == 0
    assert _ws("use", "work") == 0
    monkeypatch.setenv("ENGMEM_HOME", str(layout.store))
    with pytest.raises(StoreSettingError, match="walkthrough"):
        resolve_store(None)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert resolve_store(None) == layout.store


def test_demo_refuses_existing_workspace_registry(pair):
    from engmem.demo import claim, SetupError
    from engmem.walkthrough import Layout, MARKER_TEXT

    layout = Layout.under(pair / "demo")
    claim(layout.root, layout.written_through, MARKER_TEXT)
    config = layout.root / "demo-config" / "engmem"
    config.mkdir(parents=True)
    (config / "workspaces.json").write_bytes(b"{}")
    with pytest.raises(SetupError, match="workspace"):
        claim(layout.root, layout.written_through, MARKER_TEXT)
