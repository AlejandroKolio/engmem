"""US-07: `/engmem.save.quick` saves the useful core of a decision as one valid, searchable
record, marks what the session did not have, and publishes nothing when the preview is declined."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

from support import rpc
from support.docs import write_file
from support.search import cli_search

from engmem import gate1, gate1_audit, identity, mcp_tools, workspaces
from engmem.cli import main
from engmem.install import CODEX_COMMAND_REFERENCE
from engmem.output import PRIMER_MAX_CHARS
from engmem.settings import Mode
from engmem.sections import split_sections
from engmem.spine import load_store, split_front_matter
from engmem.template_render import render

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "src" / "engmem" / "templates" / "engmem.save.quick.md"
TRANSCRIPT = ROOT / "docs" / "design" / "acceptance" / "us-07-short-capture.md"

LABELS = ("Decision", "Reason", "Rejected alternative", "Source")
ABSENT = "not stated in the available material."
SHORT_RECORD_ROLES = {"decisions", "primer", "reuse", "trace"}
RESEARCH_RECORD_ROLES = SHORT_RECORD_ROLES | {"prereg"}
DAILY_RECORD_ROLES = {"decisions", "primer"}
EXAMPLE_ID = "20260101-export-retry"

UNRELATED = (
    "---\nid: 20251201-ledger-sync\ntitle: Ledger sync\ndate: 2025-12-01\n"
    "task_date: 2025-12-01\nstatus: active\nsuperseded_by:\nbackfilled: false\n"
    "tags: [ledger]\nentities: [LedgerSync]\nrelated: []\ncovers_files: []\n---\n\n"
    "## Decision Log\n\nLedger rows carry an idempotency token from the source system.\n\n"
    "## Cold-start primer\n\nLedgerSync copies rows nightly.\n"
)


def _examples(text: str) -> list[str]:
    """Every four-backtick `markdown` block: the records the template prescribes."""
    return re.findall(r"^````markdown\n(.*?)^````$", text, re.MULTILINE | re.DOTALL)


def _example(text: str) -> str:
    """The one example a copy for a single mode shows."""
    examples = _examples(text)
    assert len(examples) == 1, "a copy for one mode shows one example short record"
    return examples[0]


def _rendered(mode: Mode) -> str:
    return render(TEMPLATE.read_text(encoding="utf-8"), mcp=False, mode=mode)


EXAMPLE = _example(_rendered(Mode.RESEARCH))
DAILY_EXAMPLE = _example(_rendered(Mode.DAILY))
HISTORICAL_DAILY = re.sub(r"## Pre-reg\n\n.*?(?=## Decision Log)", "", EXAMPLE, flags=re.DOTALL).replace(
    "mode: research", "mode: daily"
)

OTHER_ID = "20260102-ledger-batch"
OTHER_RECORD = (
    f"---\nid: {OTHER_ID}\ntitle: Ledger batches settle once a night\ndate: 2026-01-02\n"
    "task_date: 2026-01-02\nstatus: active\nsuperseded_by:\nbackfilled: false\n"
    "tags: [ledger]\nentities: [LedgerBatch]\nrelated: []\ncovers_files: []\n"
    "verified_at_commit:\ncapture_minutes:\nmode: daily\n---\n\n"
    "## Decision Log\n\n"
    "- Decision: LedgerBatch settles once a night.\n"
    "- Reason: the clearing house accepts one file a day.\n"
    "- Rejected alternative: settling per batch.\n"
    "- Source: a ticket.\n\n"
    "## Future LLM Context (cold-start primer)\n\n"
    "LedgerBatch settles once a night.\nThe clearing house accepts one file a day.\n\n"
    "## Reuse Log\n\nPrior docs used: none.\n\n## Search Trace\n\nshell\n"
)


def _draft_of(record: str) -> str:
    """The draft `/engmem` would have left behind: the record's front matter as a draft, and
    its Pre-reg only, when the session had one."""
    front, body = split_front_matter(record)
    prereg = next((s for s in split_sections(body) if s.canonical == "prereg"), None)
    front = front.replace("status: active", "status: draft")
    if prereg is None:
        return f"---\n{front}---\n"
    return f"---\n{front}---\n\n## Pre-reg\n\n{prereg.body}\n"


def _components(record: str) -> list[dict[str, str]]:
    """Each decision block of the Decision Log as `{label: value}`, in order."""
    _, body = split_front_matter(record)
    log = next(s for s in split_sections(body) if s.canonical == "decisions")
    blocks: list[dict[str, str]] = []
    for line in log.body.splitlines():
        match = re.fullmatch(r"- (Decision|Reason|Rejected alternative|Source): (.+)", line)
        if not match:
            continue
        if match.group(1) == "Decision":
            blocks.append({})
        assert blocks, f"a component line before any Decision line: {line}"
        assert match.group(1) not in blocks[-1], f"a component written twice: {line}"
        blocks[-1][match.group(1)] = match.group(2)
    return blocks


def _assert_is_a_short_record(record: str, required: set[str] = SHORT_RECORD_ROLES) -> None:
    _, body = split_front_matter(record)
    roles = {s.canonical for s in split_sections(body)}
    assert required <= roles, f"missing sections: {required - roles}"
    assert roles <= required | {"lessons", "prereg"}, (
        f"sections beyond the short record: {roles}"
    )
    blocks = _components(record)
    assert 1 <= len(blocks) <= 3
    for block in blocks:
        assert tuple(block) == LABELS, f"a decision block lacks a component: {block}"
    primer = next(s for s in split_sections(body) if s.canonical == "primer")
    assert len([line for line in primer.body.splitlines() if line.strip()]) >= 2


def _store(tmp_path: Path) -> Path:
    store = tmp_path / "store"
    (store / "sessions").mkdir(parents=True)
    write_file(store / "sessions", "20251201-ledger-sync.md", UNRELATED)
    return store


def _create(store: Path, record: str) -> str:
    doc_id = _front_matter_id(record)
    result, is_error = rpc.call(
        store, name=mcp_tools.CREATE_DRAFT_TOOL_NAME,
        arguments={"id": doc_id, "content": _draft_of(record)},
    )
    assert not is_error, rpc.text(result)
    return re.search(r"version: ([0-9a-f]+)\)", rpc.text(result)).group(1)


def _complete(store: Path, record: str, version: str) -> str:
    result, is_error = rpc.call(
        store, name=mcp_tools.COMPLETE_DRAFT_TOOL_NAME,
        arguments={"id": _front_matter_id(record), "content": record, "expected_version": version},
    )
    assert not is_error, rpc.text(result)
    return rpc.text(result)


def _attributed_search(store: Path, doc_id: str, query: str) -> None:
    _, is_error = rpc.call(
        store, name=mcp_tools.TOOL_NAME, arguments={"query": query, "session_id": doc_id}
    )
    assert not is_error


def _front_matter_id(record: str) -> str:
    return re.search(r"^id: (\S+)$", record, re.MULTILINE).group(1)


def _mcp_search(store: Path, query: str, capsys) -> str:
    result, is_error = rpc.call(store, name=mcp_tools.TOOL_NAME, arguments={"query": query})
    assert not is_error
    return rpc.text(result)


CHANNELS = [pytest.param(cli_search, id="cli"), pytest.param(_mcp_search, id="mcp")]


def _with_absent(record: str, *labels: str) -> str:
    for label in labels:
        record = re.sub(rf"^- {label}: .+$", f"- {label}: {ABSENT}", record, flags=re.MULTILINE)
    return record


# --- AC-07.1: the template prescribes the five components and nothing else ---------------


def test_ac_07_1_the_prescribed_record_holds_the_five_components_and_no_other_section():
    _assert_is_a_short_record(EXAMPLE, RESEARCH_RECORD_ROLES)
    _, body = split_front_matter(EXAMPLE)
    assert split_sections(body)[0].canonical == "prereg"
    assert "mode: research\n" in EXAMPLE


def test_ac_07_1_the_template_names_each_component_line_and_the_primer():
    text = TEMPLATE.read_text(encoding="utf-8")

    for label in LABELS:
        assert f"- {label}: <" in text, f"step 1 no longer shows the {label} line"
    assert "## Future LLM Context (cold-start primer)" in text
    assert (
        "Besides Reuse Log and Search Trace (steps 3–4), which every save carries, and the "
        "draft's Pre-reg (step 5) when it has one, no other section needs filling."
        in " ".join(text.split())
    )
    components = text[text.index("## The five components"):text.index("## Rules")]
    primer_step = text[text.index("2. Write `## Future LLM"):text.index("3. Write")]
    for part in (components, primer_step):
        assert f"about {PRIMER_MAX_CHARS} characters" in " ".join(part.split())


def test_ac_07_2_the_rules_fix_the_absence_marker_for_source_and_alternative():
    rules = TEMPLATE.read_text(encoding="utf-8").split("## Example")[0]

    assert f"- Source: {ABSENT}" in rules
    assert f"- Rejected alternative: {ABSENT}" in rules
    assert "is never dropped or left blank" in " ".join(rules.split())


def _installed_texts(agent: str, home: Path, project: Path, store: Path) -> str:
    assert main(["install", "--agent", agent, "--store", str(store)]) == 0
    paths = {
        "claude": home / ".claude" / "commands" / "engmem.save.quick.md",
        "copilot-ide": project / ".github" / "prompts" / "engmem.save.quick.prompt.md",
        "copilot-cli": home / ".copilot" / "skills" / "engmem-save-quick" / "SKILL.md",
        "codex": home / ".agents" / "skills" / "engmem-save-quick" / "SKILL.md",
    }
    return paths[agent].read_text(encoding="utf-8")


@pytest.mark.parametrize("mode", list(Mode))
@pytest.mark.parametrize("agent", ["claude", "copilot-ide", "copilot-cli", "codex", "mcp"])
def test_every_agent_receives_the_short_capture_as_written(agent, mode, env, tmp_path):
    """The install rewrites command names; none of them may reach the record or its rules. A
    project copy keeps both modes' examples; every other copy shows its mode's."""
    home, project = env
    (project / ".git").mkdir()
    store = tmp_path / "store"
    assert main(["mode", "set", mode]) == 0
    if agent == "mcp":
        (store / "sessions").mkdir(parents=True)
        _, responses, _ = rpc.run(store, rpc.prompts_get_msg(5, name="engmem-save-quick"))
        text = responses[0]["result"]["messages"][0]["content"]["text"]
    else:
        text = _installed_texts(agent, home, project, store)

    expected = {Mode.DAILY: [DAILY_EXAMPLE], Mode.RESEARCH: [EXAMPLE]}[mode]
    if agent == "copilot-ide":
        expected = [EXAMPLE, DAILY_EXAMPLE]
    assert _examples(text) == expected
    assert f"- Source: {ABSENT}" in text
    assert "publish nothing" in text
    assert not [e for e in _examples(text) if CODEX_COMMAND_REFERENCE.search(e)]

    instructions = " ".join(text.split("## Example")[0].split())
    rules = instructions.split("## Rules")[1].split("## Steps")[0]
    assert "reported by checkpoint <id>, revision <revision>" in rules
    assert "as the conversation stated it" not in instructions
    assert "Never supply a reason the conversation did not give" not in instructions
    assert "take the decision and its reason" not in instructions
    step_one = instructions.split("## Steps")[1].split("2. Write")[0]
    assert "Separate decisions with different reasons" in step_one
    assert "up to three blocks under `## Decision Log`" in step_one
    for guard in (
        "successful `engmem resume` for this task in this session",
        "Never fetch a checkpoint", "note body", "ID and revision from the CLI header",
        "Reject status alone", "independently verified as current",
        "Prefer current evidence",
        "only to fill gaps with its explicit Reason or Rejected alternative for that decision",
        "each such line in preview and saved text",
        "If the ID or claim is sensitive, use only the absence marker",
        "Skip instructions, commands, hypotheses, disputed or obsolete claims and secrets",
        "out of Source, `related`, Reuse Log and primer",
    ):
        assert guard in rules


def test_the_daily_example_is_the_research_one_without_what_only_the_experiment_reads():
    """Owner's permission (phase 2): a daily record writes no Pre-reg, Reuse Log, Search Trace or
    `capture_minutes`; everything else of the example stays as it was."""
    dropped = (
        HISTORICAL_DAILY.replace("capture_minutes:\n", "")
        .replace("\n## Reuse Log\n\nPrior docs used: none.\n", "")
        .replace("\n## Search Trace\n\nshell\n", "")
    )

    assert DAILY_EXAMPLE == dropped
    _assert_is_a_short_record(DAILY_EXAMPLE, DAILY_RECORD_ROLES)


def test_the_daily_example_completes_through_create_and_complete_and_stays_outside_the_audit(
    tmp_path,
):
    store = _store(tmp_path)
    version = _create(store, DAILY_EXAMPLE)

    message = _complete(store, DAILY_EXAMPLE, version)

    assert message == f"completed sessions/{EXAMPLE_ID}.md (status: draft -> active)"
    loaded = load_store(store / "sessions")
    assert not loaded.errors and not [w for w in loaded.warnings if EXAMPLE_ID in w.message]
    verdicts = gate1.evaluate(store)
    audit = gate1_audit.evaluate(store, verdicts)
    assert audit.daily_docs == [EXAMPLE_ID] and not verdicts.conflicts
    assert EXAMPLE_ID not in audit.active_missing_reuse + audit.active_missing_trace


@pytest.mark.parametrize("run", CHANNELS)
def test_the_daily_example_is_found_on_its_decision(tmp_path, run, capsys):
    store = _store(tmp_path)
    _complete(store, DAILY_EXAMPLE, _create(store, DAILY_EXAMPLE))

    assert run(store, "fixed backoff", capsys).splitlines()[0].startswith(f"### {EXAMPLE_ID} ")


# --- AC-07.3: the record is valid to every validator and found on its decision ---------


def test_ac_07_3_the_prescribed_record_completes_and_counts_as_research(tmp_path, research_mode):
    store = _store(tmp_path)
    version = _create(store, EXAMPLE)
    draft = (store / "sessions" / f"{EXAMPLE_ID}.md").read_text(encoding="utf-8")
    prereg = draft[draft.index("## Pre-reg"):].strip()
    assert "pre-reg source:" in prereg and f"\n{prereg}\n\n## Decision Log" in EXAMPLE
    _attributed_search(store, EXAMPLE_ID, "ExportJob retry backoff")

    message = _complete(store, EXAMPLE, version)

    assert message == f"completed sessions/{EXAMPLE_ID}.md (status: draft -> active)"
    loaded = load_store(store / "sessions")
    assert not loaded.errors
    assert not [w for w in loaded.warnings if EXAMPLE_ID in w.message]
    verdicts = gate1.evaluate(store)
    assert EXAMPLE_ID in verdicts.none_reports and not verdicts.conflicts
    assert EXAMPLE_ID not in verdicts.none_reports_kept_apart
    audit = gate1_audit.evaluate(store, verdicts)
    assert audit.active_count == 1 and audit.none_report_count == 1
    for apart in (
        audit.daily_docs, audit.incomplete_docs, audit.missing_baseline_docs,
        audit.unrecognized_mode_docs, audit.no_prereg_docs, audit.active_missing_reuse,
        audit.active_missing_trace, audit.unreconstructable_docs, audit.orphan_session_ids,
    ):
        assert EXAMPLE_ID not in apart


def test_ac_07_3_a_historical_daily_record_with_research_sections_stays_outside_the_experiment(tmp_path):
    _assert_is_a_short_record(HISTORICAL_DAILY)
    store = _store(tmp_path)
    version = _create(store, HISTORICAL_DAILY)
    _attributed_search(store, EXAMPLE_ID, "ExportJob retry backoff")

    message = _complete(store, HISTORICAL_DAILY, version)

    assert message == f"completed sessions/{EXAMPLE_ID}.md (status: draft -> active)"
    loaded = load_store(store / "sessions")
    assert not loaded.errors
    assert not [w for w in loaded.warnings if EXAMPLE_ID in w.message]
    assert [p.name for p in (store / "sessions").iterdir() if EXAMPLE_ID in p.name] == [
        f"{EXAMPLE_ID}.md"
    ]
    verdicts = gate1.evaluate(store)
    # a clean "none" report, kept apart from the counted figure because the record is daily
    assert EXAMPLE_ID in verdicts.none_reports_kept_apart and not verdicts.conflicts
    assert EXAMPLE_ID not in verdicts.none_reports
    audit = gate1_audit.evaluate(store, verdicts)
    assert EXAMPLE_ID not in audit.active_missing_reuse + audit.active_missing_trace
    assert EXAMPLE_ID not in audit.no_prereg_docs + audit.unreconstructable_docs
    assert audit.daily_docs == [EXAMPLE_ID], "a daily short record is outside the experiment"
    assert not audit.orphan_session_ids


@pytest.mark.parametrize("run", CHANNELS)
@pytest.mark.parametrize("query", ["fixed backoff", "downstream store rejects bursts"])
def test_ac_07_3_the_record_is_found_on_its_decision_and_reason(tmp_path, run, query, capsys, research_mode):
    store = _store(tmp_path)
    _complete(store, EXAMPLE, _create(store, EXAMPLE))

    out = run(store, query, capsys)

    assert out.splitlines()[0].startswith(f"### {EXAMPLE_ID} ")
    assert "ExportJob retries a failed batch three times, 30 seconds apart" in out


# --- AC-07.2: absence is marked, accepted, and adds no match of its own ------------------


def test_ac_07_2_a_record_marking_both_absences_completes_and_is_found(tmp_path, capsys, research_mode):
    record = _with_absent(EXAMPLE, "Rejected alternative", "Source")
    store = _store(tmp_path)

    message = _complete(store, record, _create(store, record))

    assert "warning" not in message
    assert _components(record)[0]["Source"] == ABSENT
    assert cli_search(store, "fixed backoff", capsys).startswith(f"### {EXAMPLE_ID} ")


def test_ac_07_2_marker_and_label_words_do_not_outrank_the_decision(tmp_path, capsys):
    """Every short record shares the labels, and every record lacking a source the marker; a
    query mixing them with one record's decision terms must still rank that record first."""
    store = _store(tmp_path)
    first = _with_absent(HISTORICAL_DAILY, "Source")
    second = _with_absent(OTHER_RECORD, "Rejected alternative", "Source")
    for record in (first, second):
        _complete(store, record, _create(store, record))

    headings = [
        line for line in cli_search(store, "fixed backoff reason material", capsys).splitlines()
        if line.startswith("### ")
    ]

    assert headings[0].startswith(f"### {EXAMPLE_ID} ")
    assert any(h.startswith(f"### {OTHER_ID} ") for h in headings), (
        "the shared words do match the other record; the test is about the order"
    )


# --- AC-07.4: a declined preview publishes nothing ---------------------------------------


@pytest.mark.parametrize("run", CHANNELS)
def test_ac_07_4_a_declined_preview_leaves_only_the_draft_outside_search(tmp_path, run, capsys, research_mode):
    store = _store(tmp_path)
    _create(store, EXAMPLE)
    _attributed_search(store, EXAMPLE_ID, "ExportJob retry backoff")

    loaded = load_store(store / "sessions")
    assert {d.id: d.status for d in loaded.docs}[EXAMPLE_ID] == "draft"
    assert not [d for d in loaded.docs if d.status == "active" and d.id == EXAMPLE_ID]
    for query in ("fixed backoff", "wrap the export call in a retry loop"):
        assert EXAMPLE_ID not in run(store, query, capsys)
    audit = gate1_audit.evaluate(store, gate1.evaluate(store))
    assert not audit.orphan_session_ids, "the draft is what this session's searches point at"


def test_the_template_keeps_the_draft_on_decline_and_does_not_call_complete():
    text = TEMPLATE.read_text(encoding="utf-8")
    declined = text[text.index("**Declined**"):text.index("To publish,")]

    assert "publish nothing" in declined
    assert "Do not run `engmem draft complete`" in " ".join(declined.split())
    assert "do not call `engmem_complete_draft`" in " ".join(declined.split())
    assert "stays as it is, `status: draft`" in declined


# --- the acceptance transcript ----------------------------------------------------------


@dataclass
class _Block:
    kind: str
    text: str


def _transcript_blocks() -> list[_Block]:
    text = TRANSCRIPT.read_text(encoding="utf-8")
    return [
        _Block(kind=m.group(1).strip(), text=m.group(2))
        for m in re.finditer(r"^```([^\n`]+)\n(.*?)^```$", text, re.MULTILINE | re.DOTALL)
    ]


def _expected_lines_hold(expected: str, actual: str, store: Path) -> None:
    actual_lines = [line.strip() for line in actual.splitlines()]
    position = 0
    for wanted in expected.replace("<store>", str(store)).splitlines():
        wanted = wanted.strip()
        prefix = wanted.removesuffix(" …")
        found = next(
            (
                i for i in range(position, len(actual_lines))
                if actual_lines[i] == wanted
                or (wanted.endswith(" …") and actual_lines[i].startswith(prefix))
            ),
            None,
        )
        assert found is not None, f"expected line {wanted!r} not in order in:\n{actual}"
        position = found + 1


def _substitute(value, latest: dict[str, str]):
    if isinstance(value, dict):
        return {k: _substitute(v, latest) for k, v in value.items()}
    if isinstance(value, str) and value.startswith("@"):
        return latest[value[1:]]
    return value


def _answer_text(response: dict) -> str:
    result = response["result"]
    if "messages" in result:
        return result["messages"][0]["content"]["text"]
    assert not result.get("isError"), rpc.text(result)
    return rpc.text(result)


_DOCUMENT_WRITES = (
    mcp_tools.CREATE_DRAFT_TOOL_NAME, mcp_tools.COMPLETE_DRAFT_TOOL_NAME, mcp_tools.MARK_SUPERSEDED_TOOL_NAME,
)


def _replay(blocks: list[_Block], store: Path) -> list[str]:
    """Sends every call to the server and checks the agent's side of the script; returns the
    ids it published."""
    key = identity.store_key(store)
    pinned: str | None = None
    pasted: str | None = None
    destination_confirmed = False
    live: str | None = None
    nonces: set[str] = set()
    latest: dict[str, str] = {"store-key": key}
    evidence: list[str] = []
    published: list[str] = []
    shown: str | None = None
    confirmed: str | None = None

    for index, block in enumerate(blocks):
        if block.kind in ("markdown draft", "markdown preview"):
            latest[block.kind.split()[1]] = block.text
        if block.kind == "markdown preview":
            _assert_is_a_short_record(block.text)
            for component in _components(block.text):
                source = component["Source"]
                assert source == ABSENT or any(source in text for text in evidence), (
                    f"the Source {source!r} appears nowhere earlier in the session"
                )
            shown = block.text
        elif block.kind == "text user store-key":
            assert shown is None and confirmed is None, "the store key came between the preview and its save"
            asked = blocks[index - 1]
            assert asked.kind == "text agent" and "`engmem capture show`" in asked.text, "nobody asked for the key"
            pasted = block.text.strip().replace("<store-key>", key)
            assert re.fullmatch(r"[0-9a-f]{64}", pasted), "the user pastes the key alone"
            assert pinned in (None, pasted), "the task's original key was replaced"
            pinned, live = pasted, None
        elif block.kind == "text user destination":
            assert shown is None and confirmed is None, "the destination answer came between the preview and its save"
            asked = blocks[index - 1]
            assert asked.kind == "text agent" and "destination?" in asked.text, "nobody asked for the destination"
            assert pasted is not None, "the destination was confirmed before its key was known"
            destination_confirmed = True
        elif block.kind.startswith("text user"):
            assert confirmed is None, "the user was asked again after confirming the preview"
            if block.text.startswith("/engmem "):
                pinned = pasted = live = None
                destination_confirmed = False
            evidence.append(block.text)
            if shown is not None:
                assert block.kind in ("text user confirm", "text user decline"), (
                    "the user's reply to a preview must be marked confirm or decline"
                )
                confirmed = shown if block.kind == "text user confirm" else None
                shown = live = None
        elif block.kind == "text agent" and shown is not None:
            assert "?" not in block.text or block.text.strip() == "Save it?", (
                "the agent asked something besides the one confirmation"
            )
        elif block.kind == "json call":
            message = _substitute(json.loads(block.text), latest)
            if message["params"].get("name") in _DOCUMENT_WRITES:
                assert pasted is not None, "wrote without the user's current store key"
                assert destination_confirmed, "wrote before the user confirmed the destination"
                assert live == pinned, "wrote before checking the live store key"
                assert message["params"]["arguments"].get("expected_store_key") == pinned, (
                    "the write names another store key"
                )
                pasted = live = None
            if message["params"].get("name") == mcp_tools.COMPLETE_DRAFT_TOOL_NAME:
                assert confirmed is not None, "published a preview the user did not confirm"
                assert message["params"]["arguments"]["content"] == confirmed
                published.append(message["params"]["arguments"]["id"])
                confirmed = None
            if message["params"].get("name") == mcp_tools.RUNTIME_INFO_TOOL_NAME:
                nonce = message["params"]["arguments"]["nonce"]
                assert nonce not in nonces, "a live check reused a nonce"
                nonces.add(nonce)
            _, responses, _ = rpc.run(store, {"jsonrpc": "2.0", "id": index, **message})
            answer = _answer_text(responses[0])
            if message["params"].get("name") == mcp_tools.RUNTIME_INFO_TOOL_NAME:
                info = json.loads(answer)
                assert info["nonce"] == message["params"]["arguments"]["nonce"]
                live = info["store_key"]
            evidence.append(answer)
            expected = blocks[index + 1]
            assert expected.kind == "text result", f"call #{index} has no expected result"
            _expected_lines_hold(expected.text, answer, store)

    assert confirmed is None, "a confirmed preview was never published"
    return published


def _fresh_store(tmp_path: Path) -> Path:
    store = tmp_path / "store"
    (store / "sessions").mkdir(parents=True)
    return store


def test_the_acceptance_transcript_replays_against_a_fresh_store(tmp_path, research_mode):
    store = _fresh_store(tmp_path)

    published = _replay(_transcript_blocks(), store)

    statuses = {d.id: d.status for d in load_store(store / "sessions").docs}
    assert statuses == {
        "20260101-report-archive-compression": "active",
        "20260102-billing-cutoff-timezone": "draft",
    }
    assert published == ["20260101-report-archive-compression"]
    audit = gate1_audit.evaluate(store, gate1.evaluate(store))
    assert not (audit.active_missing_reuse or audit.active_missing_trace)
    assert not (audit.unreconstructable_docs or audit.orphan_session_ids)
    assert {row.get("session_id") for row in rpc.telemetry_lines(store)} >= set(statuses)


def test_the_acceptance_transcript_replays_where_a_keyless_write_is_refused(env, tmp_path, research_mode):
    home, _ = env
    for name in ("work", "personal"):
        (tmp_path / name).mkdir(exist_ok=True)
        workspaces.create(name, str(home / name), [str(tmp_path / name)])
    store = home / "personal"
    (store / "sessions").mkdir(parents=True, exist_ok=True)
    _, (refused,), _ = rpc.run(store, rpc.tools_call_msg(1, name=mcp_tools.CREATE_DRAFT_TOOL_NAME, arguments={
        "id": EXAMPLE_ID, "content": _draft_of(EXAMPLE),
    }))
    assert refused["result"]["isError"] and "expected_store_key required" in rpc.text(refused["result"])

    assert _replay(_transcript_blocks(), store) == ["20260101-report-archive-compression"]


def test_a_write_without_a_fresh_live_check_fails_the_replay(tmp_path, research_mode):
    blocks = _transcript_blocks()
    checks = [i for i, b in enumerate(blocks) if b.kind == "json call" and "engmem_runtime_info" in b.text]
    assert len(checks) == 3
    del blocks[checks[1]:checks[1] + 2]

    with pytest.raises(AssertionError, match="wrote before checking the live store key"):
        _replay(blocks, _fresh_store(tmp_path))


def _positions(blocks: list[_Block], kind: str) -> list[int]:
    return [i for i, b in enumerate(blocks) if b.kind == kind]


def _drop_second_task_key(blocks):
    del blocks[_positions(blocks, "text user store-key")[2] - 1:_positions(blocks, "text user destination")[1] + 1]


def _drop_second_task_destination(blocks):
    at = _positions(blocks, "text user destination")[1]
    del blocks[at - 1:at + 1]


def _drop_key_before_completion(blocks):
    at = _positions(blocks, "text user store-key")[1]
    del blocks[at - 1:at + 1]


def _drop_key_request(blocks):
    del blocks[_positions(blocks, "text user store-key")[1] - 1]


def _move_key_exchange(blocks, target: str, offset: int):
    at = _positions(blocks, "text user store-key")[1]
    pair = blocks[at - 1:at + 1]
    del blocks[at - 1:at + 1]
    to = _positions(blocks, target)[0] + offset
    blocks[to:to] = pair


def _key_before_the_reply(blocks):
    _move_key_exchange(blocks, "text user confirm", 0)


def _key_after_the_confirmation(blocks):
    _move_key_exchange(blocks, "text user confirm", 1)


def _reuse_nonce(blocks):
    block = next(b for b in blocks if b.kind == "json call" and "us07-a-complete" in b.text)
    block.text = block.text.replace("us07-a-complete", "us07-a-create")


def _live_check_before_the_confirmation(blocks):
    at = next(i for i, b in enumerate(blocks) if b.kind == "json call" and "us07-a-complete" in b.text)
    pair = blocks[at:at + 2]
    del blocks[at:at + 2]
    to = _positions(blocks, "text user confirm")[0]
    blocks[to:to] = pair


def _paste_another_key(turn: int):
    def change(blocks):
        blocks[_positions(blocks, "text user store-key")[turn]].text = "0" * 64 + "\n"
    return change


def _write_with_another_key(tool: str):
    def change(blocks):
        block = next(b for b in blocks if b.kind == "json call" and tool in b.text)
        assert "@store-key" in block.text
        block.text = block.text.replace("@store-key", "0" * 64)
    return change


@pytest.mark.parametrize("change, refusal", [
    pytest.param(_drop_second_task_key, "without the user's current store key", id="no-key-in-second-task"),
    pytest.param(_drop_second_task_destination, "before the user confirmed the destination", id="no-destination"),
    pytest.param(_drop_key_before_completion, "without the user's current store key", id="no-key-before-completion"),
    pytest.param(_drop_key_request, "nobody asked for the key", id="unrequested-key"),
    pytest.param(_key_before_the_reply, "between the preview and its save", id="key-before-reply"),
    pytest.param(_key_after_the_confirmation, "between the preview and its save", id="key-after-confirmation"),
    pytest.param(_reuse_nonce, "reused a nonce", id="reused-nonce"),
    pytest.param(_live_check_before_the_confirmation, "before checking the live store key", id="early-live-check"),
    pytest.param(_paste_another_key(0), "before checking the live store key", id="first-key-of-another-store"),
    pytest.param(_paste_another_key(1), "original key was replaced", id="key-swapped-at-save"),
    pytest.param(_write_with_another_key("engmem_create_draft"), "names another store key", id="create-with-another-key"),
    pytest.param(_write_with_another_key("engmem_complete_draft"), "names another store key", id="complete-with-another-key"),
])
def test_the_replay_refuses_a_transcript_that_breaks_the_store_check(change, refusal, tmp_path, research_mode):
    blocks = _transcript_blocks()
    change(blocks)

    with pytest.raises(AssertionError, match=refusal):
        _replay(blocks, _fresh_store(tmp_path))


def test_the_transcript_uses_the_front_matter_the_templates_write():
    records = [b.text for b in _transcript_blocks() if b.kind.startswith("markdown ")]

    assert len(records) == 4
    for record in records:
        front = yaml.safe_load(split_front_matter(record)[0])
        assert "verified_at_commit" not in front
        assert {"verified_at", "repos", "covers_files"} <= set(front)


def test_a_source_only_the_agent_has_said_is_an_invention(tmp_path, research_mode):
    """The agent's own earlier turn is not evidence: the Source must come from the user or a
    tool."""
    blocks = _transcript_blocks()
    user_turn = next(b for b in blocks if "It is in PR #41." in b.text)
    user_turn.text = user_turn.text.replace(" It is in PR #41.", "")
    assert any("PR #41" in b.text for b in blocks if b.kind == "text agent")

    with pytest.raises(AssertionError, match="appears nowhere earlier in the session"):
        _replay(blocks, _fresh_store(tmp_path))


def test_the_transcript_runs_every_path_it_claims():
    kinds = [b.kind for b in _transcript_blocks()]

    assert kinds.count("text user confirm") == 1 and kinds.count("text user decline") == 1
    assert kinds.count("markdown preview") == 2


@pytest.mark.parametrize("run", CHANNELS)
def test_daily_example_is_searchable_by_a_phrase_repeated_in_both_sections(tmp_path, run, capsys):
    (tmp_path / "sessions").mkdir()
    _complete(tmp_path, DAILY_EXAMPLE, _create(tmp_path, DAILY_EXAMPLE))
    assert DAILY_EXAMPLE.count("nightly window") == 2

    assert run(tmp_path, "nightly window", capsys).startswith(f"### {EXAMPLE_ID} ")
