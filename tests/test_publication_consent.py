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
