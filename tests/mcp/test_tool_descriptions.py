"""The `tools/list` result is paid for in every turn of a client that loads tools eagerly, so its
size is capped, while each tool keeps the instructions a model needs to call it safely."""

from __future__ import annotations

import json

import pytest

from support.paths import TESTS_DIR

from engmem import drafts, mcp_tools

TOOLS_LIST_BYTES_AFTER_CUT = 9628
CORRECTION_MARGIN_BYTES = 400
TOOLS_LIST_BYTES_CAP = TOOLS_LIST_BYTES_AFTER_CUT + CORRECTION_MARGIN_BYTES
SCHEMA_SNAPSHOT = TESTS_DIR / "fixtures" / "mcp-tool-schemas.json"


def _without_descriptions(node):
    if isinstance(node, dict):
        return {k: _without_descriptions(v) for k, v in node.items() if k != "description"}
    if isinstance(node, list):
        return [_without_descriptions(v) for v in node]
    return node


def _wire_bytes(message: dict) -> int:
    return len(json.dumps(message).encode("utf-8"))


def test_tools_list_is_at_most_its_size_after_the_cut_plus_a_400_byte_correction_margin():
    """A correction spends the margin; past it, a new sentence costs a cut elsewhere, and the
    cap is never raised to fit (contracts/mcp-server.md)."""
    assert _wire_bytes(mcp_tools.tools_list()) <= TOOLS_LIST_BYTES_CAP


def test_the_schema_part_matches_the_snapshot_byte_for_byte():
    """Names, types, required lists and enums: clients and saved prompts call them."""
    snapshot = json.loads(SCHEMA_SNAPSHOT.read_text(encoding="utf-8"))

    assert json.dumps(_without_descriptions(mcp_tools.tools_list())) == json.dumps(snapshot)


_INSTRUCTIONS = {
    mcp_tools.TOOL_NAME: [
        "before you plan a change to a codebase or system",
        "key terms as `query`",
        "prior context: none found",
        "pass its id as `session_id`",
    ],
    mcp_tools.ROLE_TOOL_NAME: [
        "names a kind of section, not a topic",
        "for a topic, use `engmem_search`",
        "skipped, never replaced",
        "pass its id as `session_id`",
    ],
    mcp_tools.CREATE_DRAFT_TOOL_NAME: [
        "Only for engineering work",
        "`status: draft`",
        "`mode`",
        "`## Pre-reg`",
        "`baseline_unavailable: <reason>`",
        "never overwrites",
        "`expected_version`",
        drafts.REUSE_LOG_TABLE_HEADER,
        drafts.CLASSIFICATION_CHOICES,
        "column order",
    ],
    mcp_tools.COMPLETE_DRAFT_TOOL_NAME: [
        "For a draft not in `daily` mode, also refused",
        "`status: draft`",
        "`status: active`",
        "`engmem_mark_superseded`",
        "`supersedes`",
        "`expected_version`",
        "`Prior docs used: none.`",
        "tell the user",
        drafts.REUSE_LOG_TABLE_HEADER,
        drafts.CLASSIFICATION_CHOICES,
        "nothing is written",
        "call again with that version",
    ],
    mcp_tools.MARK_SUPERSEDED_TOOL_NAME: [
        "already published",
        "same link",
        "`status: active`",
        "`superseded_by`",
        "`expected_version`",
        "`cite as`",
        "nothing is written",
        "call again with that version",
    ],
    mcp_tools.RECORD_FEEDBACK_TOOL_NAME: ["USER", "never your own judgement", "`doc_id`"],
    mcp_tools.READ_TOOL_NAME: [
        "`<id>@<version>`",
        "`role`",
        "`roles`",
        "observed cost",
        "not reviewed",
        "`session_id`",
    ],
    mcp_tools.RECORD_BASELINE_TOOL_NAME: [
        "REPORTED",
        "never an estimate",
        "do not call it",
        "`session_id`",
    ],
    mcp_tools.RUNTIME_INFO_TOOL_NAME: [
        "fresh nonce",
        "version",
        "build",
        "store_key",
        "JSON",
        "engmem doctor --check-runtime",
        "no notes or logs",
    ],
}


@pytest.mark.parametrize("name, phrases", sorted(_INSTRUCTIONS.items()))
def test_each_tool_description_keeps_the_instructions_a_client_needs(name, phrases):
    tool = next(t for t in mcp_tools.tools_list()["tools"] if t["name"] == name)

    missing = [p for p in phrases if p not in tool["description"]]
    assert not missing, f"{name} lost: {missing}"


def test_every_tool_has_an_instruction_checklist():
    assert set(_INSTRUCTIONS) == {t["name"] for t in mcp_tools.tools_list()["tools"]}


@pytest.mark.parametrize("name", [mcp_tools.TOOL_NAME, mcp_tools.ROLE_TOOL_NAME])
def test_search_tools_share_the_two_search_budget(name):
    tool = next(t for t in mcp_tools.tools_list()["tools"] if t["name"] == name)
    description = tool["description"]
    assert "If this task has a draft, pass its id as `session_id`" in description
    assert "first search succeeds but finds nothing useful" in description
    assert "unless exact" in description
    assert "change only `query`" in description
    assert "project language" in description
    assert "keep identifiers" in description
    assert "Two searches total" in description
