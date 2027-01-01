import pytest

from support import templates
from support.paths import REPO_ROOT

from engmem.cli import main
from engmem.settings import Mode
from engmem.template_render import render


def _save(name, mode, mcp):
    return " ".join(render(templates.source(name), mode=mode, mcp=mcp).split())


@pytest.mark.parametrize("mode", [Mode.DAILY, Mode.RESEARCH, None])
@pytest.mark.parametrize("mcp", [False, True], ids=["file", "mcp"])
def test_full_save_gets_consent_for_the_finished_document_before_writing(mode, mcp):
    text = _save("engmem.save.md", mode, mcp)
    yaml = text.index("Show the full YAML")
    replace = text.index("## 3. Supersede check")
    close = text.index("## 4. Close out")
    preview = text.index("Show the entire final document")
    assert yaml < replace < close < preview
    preparation = text[close:preview]
    assert "include step 3’s `supersedes` if confirmed" in preparation
    assert "`status: active`" in preparation
    assert "stop asking" not in text[yaml:replace]
    assert "Earlier answers do not authorize publication" in preparation
    if mode != Mode.DAILY:
        assert preparation.index("fields from steps 5 and 6") < preparation.index("Set `capture_minutes`")
        assert "read the UTC time again" in preparation

    ask = text.index("Publish this exact document?")
    stop = text.index("On refusal or ambiguity, stop without writing")
    consent = text.index("Require an explicit yes")
    renew = text.index("After any change, including on retry, show it again and ask again")
    assert preview < ask < stop < consent < renew
    writes = []
    if mode != Mode.RESEARCH:
        writes.extend((
            "call `engmem_create_draft`", "engmem draft create <id>",
            "call `engmem_complete_draft`", "engmem draft complete <id> --expected-version <version>",
        ))
    if mode != Mode.DAILY:
        writes.extend((
            "call the `engmem_complete_draft` MCP tool",
            "engmem draft complete <id> --expected-version <the version create gave>",
        ))
    replacement = text.index("Only after successful publication")
    for write in writes:
        assert renew < text.index(write) < replacement, write


@pytest.mark.parametrize("mode", [Mode.DAILY, Mode.RESEARCH, None])
@pytest.mark.parametrize("mcp", [False, True], ids=["file", "mcp"])
def test_q09_quick_save_requires_fresh_approval_after_edits(mode, mcp):
    text = _save("engmem.save.quick.md", mode, mcp)
    if mode != Mode.RESEARCH:
        assert text.index("**The preview.**") < text.index("After edits show the result and ask again")
        assert text.index("Declined, or a reply you cannot read as either") < text.index("**Publish**")
    if mode != Mode.DAILY:
        assert text.index("7. **The preview.**") < text.index("**Edits**: show the revised document and ask again before publishing")
        assert text.index("**Declined**") < text.index("To publish, call")


@pytest.mark.parametrize("path", [
    "README.md", "docs/guide.md", "ENGMEM-SPEC.md", "docs/design/contracts/prompt-templates.md",
])
def test_docs_distinguish_agent_consent_from_direct_writes(path):
    text = (REPO_ROOT / path).read_text(encoding="utf-8")
    paragraphs = [" ".join(block.split()) for block in text.split("\n\n")]
    assert "Publishing a decision still requires approval." not in " ".join(paragraphs)
    groups = [
        ("agent asks", "publish the final document"),
        ("CLI", "writable MCP", "without checking consent"),
    ]
    if path != "README.md":
        groups.append(("`expected_version`", "current draft", "cannot prove approval"))
    for terms in groups:
        assert any(all(term in paragraph for term in terms) for paragraph in paragraphs), terms


def test_guide_distinguishes_checkpoint_writes_from_publication_and_search_logging():
    guide = (REPO_ROOT / "docs/guide.md").read_text(encoding="utf-8")
    section = guide.partition("### Who can write")[2].partition("### ")[0]
    for term in (
        "manual", "suggest", "auto-checkpoint", "checkpoint TASK_ID --complete REVISION",
        "checkpoint TASK_ID --reopen REVISION",
        "CLI only", "engmem_create_draft", "engmem_complete_draft",
        "--read-only", "search telemetry", "rejects direct calls",
    ):
        assert term in section


@pytest.mark.parametrize("path", ["ENGMEM-SPEC.md", "docs/design/contracts/prompt-templates.md"])
def test_daily_start_creates_no_draft_but_search_can_log(path):
    text = " ".join((REPO_ROOT / path).read_text(encoding="utf-8").lower().split())
    assert "start writes nothing" not in text
    assert "daily start leaves nothing" not in text
    assert "start creates no draft" in text
    assert "search telemetry" in text


@pytest.mark.parametrize("path", ["README.md", "docs/guide.md"])
def test_full_save_consent_depends_on_installed_templates(path):
    text = (REPO_ROOT / path).read_text(encoding="utf-8")
    paragraphs = [" ".join(block.lower().split()) for block in text.split("\n\n")]
    full_save = next(block for block in paragraphs if "publish the final document" in block)
    assert "templates from engmem 0.6.0" in full_save
    assert "0.5.0 templates omit this final question" in full_save
    assert "after upgrading" in full_save and "refresh" in full_save and "instructions" in full_save


@pytest.mark.parametrize("mcp", [False, True], ids=["file", "mcp"])
def test_daily_start_prompt_discloses_possible_search_logging(mcp):
    text = _save("engmem.start.md", Mode.DAILY, mcp)
    assert "writes nothing" not in text
    assert "may log search telemetry" in text


def test_daily_mode_help_distinguishes_drafts_from_search_logging(capsys):
    assert main(["mode", "show"]) == 0
    text = capsys.readouterr().out
    assert "writes nothing" not in text
    assert "no draft, no Pre-reg" in text
    assert "may log search telemetry" in text


@pytest.mark.parametrize("mode", [Mode.DAILY, Mode.RESEARCH, None])
@pytest.mark.parametrize("mcp", [False, True])
def test_q08_route_replacements_before_preview(mode, mcp):
    text = _save("engmem.save.quick.md", mode, mcp)
    rule = "For explicit replacements stop before writing and offer the full save."
    assert text.index(rule) < text.index("**The preview.**")
    assert "Never infer replacement." in text


@pytest.mark.parametrize("mode", [Mode.DAILY, Mode.RESEARCH])
def test_review_overlap_before_writing_and_resume_confirmed_replacement(mode):
    quick = _save("engmem.save.quick.md", mode, False)
    full = _save("engmem.save.md", mode, True)
    assert quick.index("conflicts --entity") < quick.index("**The preview.**")
    assert "multiple decisions" in quick
    assert "complements" in full and "unrelated" in full and "confirm the exact" in full
    assert "never create a third" in full and "re-enter" in full


def test_docs_explain_store_confirmation_and_mcp_compatibility():
    guide = (REPO_ROOT / "docs/guide.md").read_text(encoding="utf-8")
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    pin = guide.split("### Pin a client to one workspace")[1].split("### ")[0]
    table = guide.split("### Who can write")[1].split("### ")[0]
    for text in (readme, pin):
        assert "engmem capture show" in text and "`store-key`" in text
        assert "confirm the destination" in " ".join(text.split())
    for name in ("engmem_create_draft", "engmem_complete_draft", "engmem_mark_superseded"):
        assert "`expected_store_key`" in next(row for row in table.splitlines() if name in row)
    assert "engmem_runtime_info" in pin and "expected_store_key" in pin
    assert "restart" in pin and "move" in pin and "multiple workspaces" in pin


SHORT_PATH = "## Daily short path: one replacement"


@pytest.mark.parametrize("mode", [Mode.DAILY, None])
@pytest.mark.parametrize("mcp", [False, True], ids=["file", "mcp"])
def test_one_daily_replacement_takes_a_short_path_with_two_separate_approvals(mode, mcp):
    text = _save("engmem.save.md", mode, mcp)
    guard, rest = text.split(SHORT_PATH)
    short, full = rest.split("## 1. Front-matter draft")
    assert "On mismatch, store refusal or unavailable checks, stop" in guard
    assert "one new decision replaces one active document that holds only that decision" in short
    assert "several decisions or any doubt" in short and "follow steps 1–4 in full" in short
    compare = short.index("old `<id>@<version>`")
    ask = short.index("Does this replace <id>@<version>?")
    body = short.index("`supersedes`")
    preview = short.index("Go to step 4")
    assert compare < ask < body < preview
    for part in ("new decision, its reason and source", "Without an explicit yes, write nothing",
                 "`## Decision Log`", "`- Decision:`", "`- Reason:`", "`- Source:`",
                 "`## Future LLM Context (cold-start primer)`", "Add no other section"):
        assert part in short, part
    assert "separate yes" in short[preview:] and "edit" in short[preview:]
    create = full.split("call `engmem_create_draft`")[0].rsplit("1. ", 1)[1]
    assert "`supersedes`" in create
    assert "never create a third record" in full


@pytest.mark.parametrize("mcp", [False, True], ids=["file", "mcp"])
def test_research_replacement_keeps_the_full_path(mcp):
    text = _save("engmem.save.md", Mode.RESEARCH, mcp)
    assert SHORT_PATH not in text and "short path" not in text
    assert "short path" not in _save("engmem.save.quick.md", Mode.RESEARCH, mcp)


@pytest.mark.parametrize("mode", [Mode.DAILY, None])
def test_the_daily_quick_save_names_the_short_replacement_before_any_write(mode):
    text = _save("engmem.save.quick.md", mode, False)
    assert text.index("One replacement: `/engmem.save` short path") < text.index("engmem draft create")


def test_the_daily_full_save_keeps_the_writing_and_evidence_rules():
    text = _save("engmem.save.md", Mode.DAILY, False)
    for rule in ("`[Verified]`", "`[Assumed]`", "`[Open]`", "ASD-STE100", "one idea per sentence",
                 "active voice", "ASCII", "No filler", "what the alternative would have cost"):
        assert rule in text, rule


@pytest.mark.parametrize("mode", [Mode.DAILY, None])
@pytest.mark.parametrize("mcp", [False, True], ids=["file", "mcp"])
def test_the_short_path_confirmation_satisfies_the_step_the_link_depends_on(mode, mcp):
    text = _save("engmem.save.md", mode, mcp)
    short, full = text.split(SHORT_PATH)[1].split("## 1. Front-matter draft")
    settled = short.index("That yes and `<id>@<version>` are step 3's confirmation and version")
    assert short.index("Does this replace <id>@<version>?") < settled < short.index("Go to step 4")
    close, finish = full.split("### Finish the replacement")
    assert "include step 3’s `supersedes` if confirmed" in close
    assert "after successful publication and the user's confirmation in step 3" in finish
    assert "`expected_version=<version>` from step 3" in finish


@pytest.mark.parametrize("mode", [Mode.DAILY, None])
def test_a_daily_draft_tied_to_a_stale_predecessor_gets_a_new_id_and_new_approvals(mode):
    create = _save("engmem.save.md", mode, False).split("pipe to `engmem draft create <id>`")[1]
    assert "If the id is taken or the draft's `supersedes` is stale, use a new id" in create
    assert "repeat both questions" in create.split("2. For the whole document")[0]


@pytest.mark.parametrize("mode", list(Mode))
@pytest.mark.parametrize("install, path", [
    (["claude", "--local"], ".claude/commands/engmem.save.md"),
    (["copilot-ide"], ".github/prompts/engmem.save.prompt.md"),
], ids=["claude-local", "copilot-ide"])
def test_a_project_copy_limits_what_daily_skips_to_daily(env, tmp_path, mode, install, path):
    _, project = env
    (project / ".git").mkdir()
    assert main(["mode", "set", mode]) == 0
    assert main(["install", "--agent", *install, "--store", str(tmp_path / "store")]) == 0
    source = (project / path).read_text(encoding="utf-8")
    blocks = [" ".join(block.split()) for block in source.split("\n\n")]

    skips = [block for block in blocks if "skip Pre-reg" in block or "Skip Pre-reg" in block]
    assert len(skips) == 1 and skips[0].startswith("Daily has no draft: skip Pre-reg, Reuse Log (16)")
    assert "No draft exists" not in source
    sections = [block for block in blocks if "every section below but 16" in block.lower()]
    assert len(sections) == 1 and sections[0].startswith("Daily: ")

    text = " ".join(blocks)
    assert text.index("Finish the draft") < text.index(skips[0])
    for kept in ("Write every section below in this order, with the numbered heading exactly as shown",
                 "- **`## Pre-reg`** — first", "16. **`## 16. Reuse Log`**", "- **`## Search Trace`** — last",
                 "Research mode completes the existing draft through engmem."):
        assert kept in text, kept


def test_guide_recovery_gets_both_approvals_before_the_new_draft_is_written():
    guide = (REPO_ROOT / "docs/guide.md").read_text(encoding="utf-8")
    section = guide.split("### Replace a decision")[1].split("\n### ")[0]
    recovery = next(" ".join(block.split()) for block in section.split("\n\n")
                    if block.startswith("A draft keeps the `supersedes`"))
    steps = [recovery.index(step) for step in (
        "read the new version", "picks another ID", "asks you to confirm the new pair",
        "shows the complete text with that ID", "separate approval",
        "Only then does it create and complete the new draft",
    )]
    assert steps == sorted(steps)
    assert "If you decline, no new file appears and the old draft stays" in recovery
