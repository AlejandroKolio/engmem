"""Claims in the docs checked against rendered templates, a running server and printed commands."""

from __future__ import annotations

import re
import tomllib

import pytest
import yaml

from support import rpc, templates
from support.paths import REPO_ROOT

from engmem.cli import main
from engmem.mcp_clients import shell_quoted_mcp_command
from engmem.settings import Mode
from engmem.template_render import render


def _flat(path: str) -> str:
    return " ".join((REPO_ROOT / path).read_text(encoding="utf-8").split())


def _section_counts(mode: Mode) -> tuple[int, int]:
    full = render(templates.source("engmem.save.md"), mode=mode, mcp=False)
    quick = render(templates.source("engmem.save.quick.md"), mode=mode, mcp=False)
    numbered = len(re.findall(r"^\d+\. \*\*`## \d+\. ", full, re.M))
    unnumbered = len(re.findall(r"^- \*\*`## (?:Pre-reg|Search Trace)`\*\*", full, re.M))
    short = len(re.findall(r"^## ", quick.split("## Example", 1)[1], re.M))
    return numbered + unnumbered, short


@pytest.mark.parametrize("mode", list(Mode))
def test_guide_counts_the_sections_each_rendered_save_writes(mode):
    guide = (REPO_ROOT / "docs/guide.md").read_text(encoding="utf-8")
    row = re.search(rf"^\| {mode.capitalize()} \| (\d+)\b[^|]*\| (\d+)\b[^|]*\|$", guide, re.M)

    assert row, f"the guide states no section counts for {mode}"
    assert tuple(map(int, row.groups())) == _section_counts(mode)


def test_spec_counts_the_daily_sections_and_the_short_replacement():
    spec = _flat("ENGMEM-SPEC.md").partition("**Body sections.**")[2].partition("**Content rule:**")[0]
    full, quick = _section_counts(Mode.DAILY)

    assert (full, quick) == (16, 2)
    assert "the daily full save writes sixteen, 1–15 and 17" in spec
    assert "the daily quick save writes two" in spec
    assert "one replacement writes only the Decision Log and the primer" in spec


@pytest.mark.parametrize("path, claim", [
    ("docs/guide.md", "checks that client's setup without changing it"),
    ("ENGMEM-SPEC.md", "may not see its memory and changes nothing"),
    ("docs/engmem-anatomy.html", "checks that client's setup and changes nothing"),
    ("docs/engmem-anatomy.html", "проверяет установку этого клиента и ничего не меняет"),
])
def test_docs_do_not_call_the_probing_doctor_check_changeless(path, claim):
    assert claim not in _flat(path)


def test_guide_discloses_the_probe_the_doctor_help_names(capsys):
    with pytest.raises(SystemExit):
        main(["doctor", "--help"])
    help_text = " ".join(capsys.readouterr().out.split())
    section = _flat("docs/guide.md").partition("## Check the setup: doctor and walkthroughs")[2]

    assert "creates and removes a probe file in sessions/" in help_text
    assert "creates and removes a probe file in `sessions/`" in section.partition("## Measure")[0]


@pytest.mark.parametrize("path", [
    "docs/guide.md", "ENGMEM-SPEC.md", "docs/remote-access.md",
    "docs/design/contracts/mcp-server.md", "docs/engmem-anatomy.html",
])
def test_docs_separate_read_only_tools_from_its_one_prompt(path, tmp_path):
    listing = [{"jsonrpc": "2.0", "id": i, "method": method, "params": {}}
               for i, method in enumerate(("tools/list", "prompts/list"))]
    _, (tools, prompts), _ = rpc.run(tmp_path, *listing, read_only=True)

    assert [tool["name"] for tool in tools["result"]["tools"]] == ["engmem_search", "engmem_search_by_role"]
    assert [prompt["name"] for prompt in prompts["result"]["prompts"]] == ["engmem"]
    text = re.sub(r"</?code>", "`", _flat(path))
    claims = re.findall(r"`prompts/list` (?:returns only the search-only|отдаёт один) `engmem`", text)
    assert len(claims) == (2 if path.endswith(".html") else 1)


def test_tunnel_contracts_match_the_read_only_command_install_prints(tmp_path):
    assert "--read-only" in shell_quoted_mcp_command(tmp_path)
    contract = _flat("docs/design/contracts/mcp-server.md")

    assert "The tunnel's launch line does not add `--read-only`" not in contract
    for text in (contract, _flat("docs/design/contracts/install.md"), _flat("ENGMEM-SPEC.md")):
        assert "the printed tunnel command includes `--read-only`" in text


def test_no_contract_keeps_edits_as_approval():
    assert "one-round edit rule" not in _flat("docs/design/contracts/prompt-templates.md")
    anatomy = re.sub(r"</?code>", "`", _flat("docs/engmem-anatomy.html"))
    assert "leaves a single `ok`" not in anatomy
    assert "оставляет одно `ok`" not in anatomy


def test_release_notes_explain_the_store_key_to_every_kind_of_client(tmp_path):
    _, (listing,), _ = rpc.run(tmp_path, {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    keyed = [tool["name"] for tool in listing["result"]["tools"]
             if "expected_store_key" in tool["inputSchema"]["properties"]]
    notes = _flat("docs/releases/0.7.0.md").partition("## Confirm the store before a save")[2].partition(" ## ")[0]

    assert len(keyed) == 3
    for term in (*keyed, "expected_store_key", "engmem capture show", "engmem_runtime_info", "store-key", "store_key"):
        assert f"`{term}`" in notes
    for fact in ("Refresh the instructions of every client", "without a shell",
                 "A call without the key is refused", "restart the MCP server",
                 "Search works without a key", "before it sends draft text and before each write"):
        assert fact in notes


def test_security_policy_offers_a_private_route_that_works_while_reporting_is_off():
    policy = _flat("SECURITY.md").partition("## Reporting a vulnerability")[2].partition("## Threat model")[0]

    assert "private-vulnerability-reporting" in policy
    assert "If the button is missing" in policy
    assert "Private security contact request" in policy
    assert "no details" in policy
    assert not re.search(r"[\w.+-]+@[\w-]+\.\w+", policy)
    contact = _flat(".github/ISSUE_TEMPLATE/config.yml")
    assert "SECURITY.md" in contact
    assert "Do not open a public issue for a vulnerability;" not in contact


@pytest.mark.parametrize("name", ["engmem.save.md", "engmem.save.quick.md"])
@pytest.mark.parametrize("mode", list(Mode))
def test_codex_docs_name_the_write_channel_the_installed_saves_prefer(name, mode):
    save = " ".join(render(templates.source(name), mode=mode, mcp=False).split())
    assert re.search(r"[Pp]refer(?:s)? (?:MCP|it to the shell)", save)
    assert "stop with no fallback" in save
    guide = _flat("docs/guide.md").partition("`codex` wires up both channels")[2].partition("`chatgpt` writes")[0]
    contract = _flat("docs/design/contracts/install.md")

    assert "skills reach for the shell first" not in guide
    assert "they choose MCP only when there is no shell" not in contract
    for text in (guide, contract):
        assert "prefer MCP for document writes" in text
        assert "without switching channels" in text
        assert "search through the shell" in text and "read through the shell" not in text
        assert "`engmem read` or `engmem_read`" in text
    for stale in ("MCP server where there is none", "MCP-сервер там, где shell нет"):
        assert stale not in _flat("docs/engmem-anatomy.html")


def test_quick_start_ignores_an_older_installed_tool():
    start = _flat("README.md").partition("## Quick start")[2].partition("### Connect Codex")[0]

    assert "uvx --isolated --from 'engmem>=0.6.0' engmem walkthrough retry" in start
    assert "uvx engmem walkthrough" not in start
    assert "second task" not in start


def test_the_research_start_contract_checks_the_store_and_covers_a_missing_draft():
    steps = _flat("ENGMEM-SPEC.md").partition("2. **Draft** (research mode):")[2].partition("4. Load ≤5 docs")[0]
    draft, search = steps.split("3. **Search:**")

    assert "#checking-the-store-before-sending-text" in draft
    assert "create no draft" in draft and "immediately create" not in draft
    assert "Without a draft, search with no session ID" in search
    assert "Never query a known mismatched store" in search


def test_issue_forms_match_the_package_metadata():
    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    forms = REPO_ROOT / ".github/ISSUE_TEMPLATE"
    config = yaml.safe_load((forms / "config.yml").read_text(encoding="utf-8"))
    feature = yaml.safe_load((forms / "feature_request.yml").read_text(encoding="utf-8"))
    intro = " ".join(feature["body"][0]["attributes"]["value"].split())
    names = [re.split(r"[<>=!~ ]", dependency)[0] for dependency in project["dependencies"]]

    assert all(f"`{name}`" in intro for name in names)
    assert "one runtime dependency" not in intro
    assert config["contact_links"][0]["url"] == project["urls"]["Repository"] + "/blob/main/SECURITY.md"


def test_daily_exceptions_are_stated_per_save():
    contract = _flat("docs/design/contracts/prompt-templates.md")
    daily = contract.partition("**A daily document holds the product.**")[2].partition("- **Documents used")[0]
    feedback = contract.partition("## The usefulness question")[2].partition("## The Reuse Log starts")[0]

    assert "Lessons Learned only for a pitfall hit, and in the full" not in daily
    assert "`None hit.`" in daily and "short path" in daily
    assert "research full save" in feedback and "A daily save ends before" in feedback


def test_mcp_contract_keeps_runtime_info_out_of_the_handler_table():
    from engmem import mcp_server, mcp_tools

    assert mcp_tools.RUNTIME_INFO_TOOL_NAME not in mcp_server._WRITE_TOOL_HANDLERS
    assert len(mcp_server._WRITE_TOOL_HANDLERS) == 6
    contract = _flat("docs/design/contracts/mcp-server.md")
    assert "which list every tool but the two searches" not in contract
    assert "`engmem_runtime_info` is handled separately" in contract
