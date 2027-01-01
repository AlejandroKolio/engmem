"""Daily mode pays only for the product, and research mode keeps the protocol byte for byte
(contracts/prompt-templates.md, "Daily mode pays only for the product")."""

from __future__ import annotations

import re

import pytest

from support import rpc, templates
from support.templates import MARKER
from support.docs import ACTIVE_CONTENT
from support.paths import REPO_ROOT

from agentsim import policy
from engmem import gate1, gate1_audit, install, mcp_tools
from engmem.cli import main
from engmem.settings import Mode
from engmem.template_render import render

GOLDEN = REPO_ROOT / "tests" / "fixtures" / "research-renders"
START, SAVE, QUICK = "engmem.start.md", "engmem.save.md", "engmem.save.quick.md"
SOURCES = (START, SAVE, QUICK)
CHANNELS = {"files": False, "mcp": True}
GIT_FACTS = "git rev-parse --show-toplevel --git-dir HEAD --abbrev-ref HEAD; git config user.name"
TARGET_BYTES = {(START, "files"): 4500, (START, "mcp"): 4000, (QUICK, "files"): 6500, (SAVE, "files"): 11000}


def _daily(name: str, channel: str = "files") -> str:
    return render(templates.source(name), mcp=CHANNELS[channel], mode=Mode.DAILY)


def _flat(text: str) -> str:
    return " ".join(text.split())


@pytest.mark.parametrize("channel", sorted(CHANNELS))
@pytest.mark.parametrize("name", SOURCES)
def test_every_research_render_is_byte_for_byte_the_one_before_the_daily_split(name, channel):
    golden = (GOLDEN / f"{name.removesuffix('.md')}.{channel}.md").read_bytes()
    rendered = render(templates.source(name), mcp=CHANNELS[channel], mode=Mode.RESEARCH)

    assert rendered.encode("utf-8") == golden.replace(b"\r\n", b"\n")


@pytest.mark.parametrize("name, channel", sorted(TARGET_BYTES))
def test_a_daily_render_stays_within_its_target(name, channel):
    size = len(_daily(name, channel).replace("\r\n", "\n").encode("utf-8"))

    assert size <= TARGET_BYTES[name, channel] - 125, f"{size} bytes before the stamp and skill name"


@pytest.mark.parametrize("channel", sorted(CHANNELS))
def test_the_daily_start_writes_nothing_and_passes_no_session_id(channel):
    text = _daily(START, channel)

    for absent in ("engmem draft create", "engmem_create_draft", "--session", "session_id",
                   "engmem store show", "## Search Trace", "\n## 1. Pre-reg", "answer_steps",
                   "record-baseline"):
        assert absent not in text, absent
    assert "no draft, no Pre-reg, and no session id" in _flat(text)


@pytest.mark.parametrize("channel", sorted(CHANNELS))
def test_the_daily_start_keeps_the_search_budget_the_reads_by_role_and_the_answer(channel):
    text = _flat(_daily(START, channel))

    assert text.index("## Scope") < text.index("## 0. Mode") < text.index("## Daily mode")
    assert "Two searches at most" in text
    assert "`engmem read <id> --role primer --role decisions`" in text
    assert '`engmem_read` with `id` and `roles: ["primer","decisions"]`' in text
    assert "paste the output back" in text
    assert "Keep the `cite as` line of each search and read" in text
    assert "`prior context: none found`" in text and "in the same message" in text


@pytest.mark.parametrize("channel", sorted(CHANNELS))
def test_the_daily_start_reads_the_section_the_primer_points_to_or_the_task_asks_about(channel):
    text = _flat(_daily(START, channel))
    read = text[text.index("2. **Read.**"):text.index("3. **Report")]

    assert read.index("--role decisions`") < read.index("the section the primer points to or the task asks about")
    assert "Lessons Learned (`lessons`) for pitfalls, failures, causes and lessons" in read
    assert "Production Considerations (`production`) for production settings, limits and config keys" in read
    assert read.startswith(
        "2. **Read.** Load at most 5 documents in all: the found ones first, then their `related` "
        "documents at depth 1. Deduplicate by document ID across both searches. Read sections only, "
    )
    assert read.count("Load") == 1


DAILY_LOAD_RULE = (
    r"\*\* Load at most (\d+) documents in all: the found ones first, then their `related` documents at "
    r"depth 1\. Deduplicate by document ID across both searches\."
)
RESEARCH_LOAD_RULE = (
    r"measure what it cost From the search results, load at most (\d+) documents in all, `related` "
    r"documents included\. Take the found documents first\. Then take their `related` documents at depth 1,"
)
LOAD_RULES = {
    **{f"daily start, {channel}": (_daily(START, channel), DAILY_LOAD_RULE) for channel in CHANNELS},
    **{
        f"research start, {channel}": (
            render(templates.source(START), mcp=mcp, mode=Mode.RESEARCH), RESEARCH_LOAD_RULE,
        )
        for channel, mcp in CHANNELS.items()
    },
    "trigger": (
        install.TRIGGER_RULE,
        r"\. Read at most (\d+) unique documents in all across both searches: the found ones first, then "
        r"their `related` ones at depth 1\.$",
    ),
    "engmem_read": (
        mcp_tools.READ_TOOL_DESCRIPTION,
        r"\. Load at most (\d+) unique ids across both searches: hits, then `related` at depth 1 "
        r"\(your limit, not the server's\)\.",
    ),
}


@pytest.mark.parametrize("surface", sorted(LOAD_RULES))
def test_every_surface_states_the_load_rule_the_simulated_agent_follows(surface):
    text, rule = LOAD_RULES[surface]

    assert re.findall(rule, _flat(text)) == ["5"] == [str(policy.MAX_DOCS_LOADED)]


@pytest.mark.parametrize("name", [SAVE, QUICK])
@pytest.mark.parametrize("channel", sorted(CHANNELS))
def test_a_daily_save_writes_none_of_what_only_the_experiment_reads(name, channel):
    text = _daily(name, channel)

    for absent in ("## Reuse Log", "## Search Trace", "## Pre-reg", "date -u", "feedback summary",
                   "engmem cost summary", "navigation_miss", "engmem_record_feedback",
                   "baseline_tokens", "prior-doc"):
        assert absent not in text, absent


@pytest.mark.parametrize("name", [SAVE, QUICK])
@pytest.mark.parametrize("mode", list(Mode))
@pytest.mark.parametrize("channel", sorted(CHANNELS))
def test_a_save_requires_commit_evidence_before_the_primer_and_keeps_it_at_publication(
    name, mode, channel,
):
    text = _flat(render(templates.source(name), mcp=CHANNELS[channel], mode=mode))
    before, after = text.split("Show the full YAML" if name == SAVE else "2. Write", 1)

    assert "Clear inherited `verified_at` and omit `verified_at_commit`" in before
    assert "For each repo" in before
    assert (
        "only if evidence shows every recorded decision there was checked at that exact commit"
        in before
    )
    assert "HEAD alone or a later clean tree is insufficient" in before
    assert "Keep verified commit A if HEAD moves to B or unrelated files change" in before
    assert "local-only or uncertain checks" in before and "omit that SHA" in before
    assert "Keep `repos` and `covers_files`" in before
    assert "For each omitted SHA, explain why in the first two primer lines" in before
    assert "without a shell or checkout" in before
    assert text.count(GIT_FACTS if mode == Mode.DAILY else "rev-parse HEAD") == 1
    assert "verified_at: {platform-core: <sha>}" in text
    assert "the sha for `verified_at`" not in text and "the sha `verified_at`" not in text
    assert "from step 1's git call" not in after and "the sha from" not in after
    if name == SAVE:
        close = after.split("## 4. Close out")[1]
        assert (
            "Keep step 1's `verified_at` entries only if still proven for all final decisions in that repo"
            in close
        )
        assert "Add no new SHA" in close
    else:
        assert "Commit unknown" in after.split("## Example")[1]


def test_a_mode_blind_full_save_limits_the_per_checkout_git_call_to_research():
    text = _flat(render(templates.source(SAVE), mcp=False, mode=None))
    front = text.split("## 1. Front-matter draft")[1].split("Show the full YAML")[0]
    research, daily = front.split("Daily mode:")

    assert "Research only: with a shell, `git -C <its checkout> rev-parse HEAD`" in research
    assert GIT_FACTS in daily and "rev-parse HEAD" not in daily


@pytest.mark.parametrize("name", [SAVE, QUICK])
def test_a_daily_save_creates_then_completes_after_one_git_call(name):
    text = _flat(_daily(name))

    assert text.count(GIT_FACTS) == 1
    create = text.index("engmem draft create <id>")
    assert create < text.index("engmem draft complete <id> --expected-version")
    assert text.index("engmem_create_draft") < text.index("engmem_complete_draft")
    assert "`status: draft`" in text and "mode: daily" in text
    assert "<<'EOF'" in text and "quoted delimiter" in text
    assert "$OutputEncoding = [System.Text.UTF8Encoding]::new($false)" in text
    assert "`@'` … `'@ |" in text
    assert "`sessions/<id>.md` yourself" in text or "never as a plain file write" in text
    assert "`related`" in text and "prior documents this work used" in text


def test_the_daily_quick_save_publishes_only_after_the_one_confirmation():
    text = _flat(_daily(QUICK))

    preview = text.index("**The preview.**")
    assert preview < text.index("**Publish**")
    assert "Declined, or a reply you cannot read as either: publish nothing" in text
    assert "show it again and publish only after a new confirmation" in text


def test_the_daily_full_save_skips_16_and_supersedes_by_the_kept_cite_as_version():
    text = _flat(_daily(SAVE))

    assert "## 16. Reuse Log" not in text and "## 17. Status at a Glance" in text
    assert "Write every section below but 16" in text
    assert "in daily mode, the `<version>` the `cite as` line you kept gives." in text
    assert "usefulness" in text and "ask no usefulness question" in text


def test_a_daily_start_leaves_nothing_the_research_audit_reads(fixture_store, capsys):
    """Searches and reads with no session id: no attributed row, no orphan, no draft."""
    before = gate1_audit.evaluate(fixture_store, gate1.evaluate(fixture_store))

    assert main(["search", "widget cache", "--store", str(fixture_store)]) == 0
    assert main(["read", "1000001-response-cache", "--role", "primer",
                 "--store", str(fixture_store)]) == 0
    rpc.call(fixture_store, name=mcp_tools.TOOL_NAME, arguments={"query": "widget cache"})
    capsys.readouterr()
    after = gate1_audit.evaluate(fixture_store, gate1.evaluate(fixture_store))

    assert after.telemetry_rows_with_session == before.telemetry_rows_with_session == 0
    assert after.orphan_session_ids == [] and after.orphan_row_count == 0
    assert after.unreconstructable_docs == before.unreconstructable_docs
    assert after.draft_count == before.draft_count


def test_a_daily_save_document_completes_without_a_reuse_log(store):
    """What the daily save writes is accepted as is: no Reuse Log refusal, no citation note."""
    content = ACTIVE_CONTENT.replace("## Reuse Log\n\nPrior docs used: none.\n\n", "")
    front = content[: content.index("\n---\n", 4) + 5].replace("status: active", "status: draft")
    doc_id = next(line for line in front.splitlines() if line.startswith("id: ")).removeprefix("id: ")

    created, is_error = rpc.call(
        store, name=mcp_tools.CREATE_DRAFT_TOOL_NAME, arguments={"id": doc_id, "content": front}
    )
    assert not is_error, rpc.text(created)
    version = rpc.text(created).split("version: ", 1)[1][:16]
    completed, is_error = rpc.call(
        store, name=mcp_tools.COMPLETE_DRAFT_TOOL_NAME,
        arguments={"id": doc_id, "content": content, "expected_version": version},
    )

    assert not is_error, rpc.text(completed)
    assert rpc.text(completed) == f"completed sessions/{doc_id}.md (status: draft -> active)"


FENCES = ("ends here", "research mode's", "reads no clock")
STEP = re.compile(r"^(\d+\. |#+ |\*\*)")


def _regions(source: str) -> list[tuple[str, str, str]]:
    """The source's `daily` and `research` regions in order: kind, text, and the text outside any
    branch that comes before it."""
    regions, current, lines, between = [], None, [], []
    for line in source.splitlines(keepends=True):
        marker = MARKER.match(line.rstrip("\r\n"))
        if marker is None:
            (lines if current is not None else between).append(line)
            continue
        name = line.split(": ", 1)[1].split(" ", 1)[0]
        if name != "end":
            current = name
            continue
        if current in ("daily", "research"):
            regions.append((current, "".join(lines), "".join(between)))
            between = []
        current, lines = None, []
    return regions


def _steps(text: str) -> list[str]:
    outside_examples = re.sub(r"^````markdown\n.*?^````$", "", text, flags=re.MULTILINE | re.DOTALL)
    return [line for line in outside_examples.splitlines() if STEP.match(line.strip())]


@pytest.mark.parametrize("name", SOURCES)
def test_a_mode_blind_copy_fences_every_research_step_a_daily_reader_would_meet(name):
    """A daily agent reading a project copy meets research steps only after its own path ends, or
    right before the daily text that replaces them."""
    regions = _regions(templates.source(name))
    unfenced = []
    for index, (kind, text, _) in enumerate(regions):
        if kind != "research" or not _steps(text):
            continue
        before = [t for k, t, _ in regions[:index] if k == "daily"]
        replaced = (
            index + 1 < len(regions) and regions[index + 1][0] == "daily"
            and not regions[index + 1][2].strip()
        )
        if before and not replaced and not any(f in _flat(before[-1]) for f in FENCES):
            unfenced.append(_steps(text)[0])
    assert unfenced == []


@pytest.mark.parametrize("name", [SAVE, QUICK])
def test_a_daily_save_says_how_a_failed_completion_is_finished_later(name):
    text = _flat(_daily(name))

    assert "If complete fails after create" in text and "stays" in text
    assert "finishes it later" in text and "`engmem_complete_draft`" in text


@pytest.mark.parametrize("name", [START, SAVE, QUICK])
def test_daily_related_entries_are_ids_without_the_version(name):
    assert "(the part before `@`)" in _flat(_daily(name)) or "(before `@`)" in _flat(_daily(name))


def test_the_daily_full_save_leaves_out_capture_minutes_and_the_reuse_log_row_version():
    text = _flat(_daily(SAVE))

    assert "leave out `capture_minutes`" in text
    assert "row in your Reuse Log" not in text


def test_the_daily_pointer_names_the_pre_reg_section_a_daily_copy_lacks():
    assert "a copy with no `## 1. Pre-reg` section" in _flat(_daily(START))


@pytest.mark.parametrize("channel", sorted(CHANNELS))
@pytest.mark.parametrize("mode", [None, *Mode])
@pytest.mark.parametrize("name", SOURCES)
def test_route_check_precedes_task_text_and_pins_every_document_write(name, mode, channel):
    text = _flat(render(templates.source(name), mcp=CHANNELS[channel], mode=mode))
    check = text.index("engmem capture show")
    first = {
        START: "engmem_search" if mode == Mode.DAILY else "engmem_create_draft",
        SAVE: "## 1. Front-matter",
        QUICK: "engmem conflicts",
    }[name]
    guard = text[check:text.index(first)]
    for term in ("store-key", "engmem_runtime_info", "fresh nonce", "store_key",
                 "original", "unavailable", "mismatch", "stop", "no fallback", "each write", "resume"):
        assert term in guard, term
    if name == START:
        if mode != Mode.DAILY:
            assert check < text.index("engmem_create_draft")
            assert "expected_store_key" in text.split("engmem_create_draft", 1)[1].split("- Otherwise")[0]
        return
    if mode != Mode.RESEARCH:
        publish = text.split("**Publish**" if name == QUICK else "Daily mode prefers MCP")[1]
        create, complete = publish.split("engmem_create_draft", 1)[1].split("engmem_complete_draft", 1)
        assert "expected_store_key" in create
        assert "expected_store_key" in complete.split("engmem draft complete")[0]
    if mode != Mode.DAILY:
        research = text.split("call the `engmem_complete_draft` MCP tool")[1]
        assert "expected_store_key" in research.split("Otherwise")[0]
    if name == SAVE:
        mark = text.split("engmem_mark_superseded")[1].split("engmem supersede")[0]
        assert "expected_store_key" in mark


@pytest.mark.parametrize("channel", sorted(CHANNELS))
@pytest.mark.parametrize("mode", [None, *Mode])
@pytest.mark.parametrize("name", SOURCES)
def test_shell_free_route_and_first_destination_confirmation(name, mode, channel):
    text = _flat(render(templates.source(name), mcp=CHANNELS[channel], mode=mode))
    guard = text[text.index("engmem capture show"):].split("## ", 1)[0]
    assert "Without a shell, ask the user" in guard
    assert "paste only `store-key`" in guard
    assert "fresh nonce" in guard and "echo" in guard
    assert "stop engmem with no fallback" not in text
    if name == START:
        assert "search without a key" in guard
        assert "stop writes" in guard
        assert "Keep the original" in guard
        assert "Never query a known mismatched store" in guard
        if mode != Mode.DAILY:
            assert text.index("skip creation and search without a session ID") < text.index("engmem_create_draft")
        return
    assert "Never replace the original key on retry or resume" in guard
    assert "If none was set" in guard
    assert guard.index("show the key") < guard.index("explicit destination confirmation") < guard.index("pin it")
    assert "before sending text" in guard and "before each write" in guard
