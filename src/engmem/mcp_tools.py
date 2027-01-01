"""What the MCP server offers: each tool's name, description and input schema (contracts/mcp-server.md).

Data only, so a description can be read and reviewed apart from the code that serves it."""

from __future__ import annotations

from engmem import cost, drafts, feedback
from engmem.identity import NONCE_PATTERN
from engmem.sections import CANONICAL_ROLES

_SEARCH_POLICY = (
    "If this task has a draft, pass its id as `session_id`. "
    "Retry once unless exact, and only if the first search succeeds but finds nothing useful. "
    "On retry, change only `query`. Use a synonym or expanded acronym in the project language and keep identifiers. "
    "Two searches total."
)

TOOL_NAME = "engmem_search"
TOOL_DESCRIPTION = (
    "Search prior work before you plan a change to a codebase or system, with key terms as `query`. "
    "Returns matches or 'prior context: none found' and store counts. "
    + _SEARCH_POLICY
)

ROLE_TOOL_NAME = "engmem_search_by_role"
ROLE_TOOL_DESCRIPTION = (
    "Use when the question names a kind of section, not a topic (for a topic, use `engmem_search`). "
    "Rank as in `engmem_search` and return each match's `role` section. "
    "Missing sections are skipped, never replaced. "
    + _SEARCH_POLICY
)

CREATE_DRAFT_TOOL_NAME = "engmem_create_draft"
CREATE_DRAFT_TOOL_DESCRIPTION = (
    "Start research or a daily save. Only for engineering work. "
    "Write `sessions/<id>.md` with `status: draft`, matching `id` and configured `mode` "
    "(daily or research, shown in prompt or refusal). "
    "Research needs `## Pre-reg` or `baseline_unavailable: <reason>`. "
    "It never overwrites. Pass its version as `expected_version` to `engmem_complete_draft`. "
    f"{drafts.REUSE_LOG_SHAPE}. Lists or another column order do not count."
)

COMPLETE_DRAFT_TOOL_NAME = "engmem_complete_draft"
COMPLETE_DRAFT_TOOL_DESCRIPTION = (
    "Publish a save. Requires `status: draft` on disk, `status: active` and matching `id` in `content`. "
    "For a draft not in `daily` mode, also refused for unquoted Reuse Log spans, "
    f"classification outside {drafts.CLASSIFICATION_CHOICES}, columns out of order "
    f"`{drafts.REUSE_LOG_TABLE_HEADER}`, or neither rows nor `Prior docs used: none.`. "
    "If that line triggers a warning about reads, tell the user which documents it names. "
    "Do not rewrite. For confirmed replacement put the earlier `<id>@<version>` in "
    "`supersedes`. Only after publication call `engmem_mark_superseded`. "
    "Pass `expected_version` from `engmem_create_draft`. If stale or missing, nothing is written. "
    "Merge the returned draft changes into `content` and call again with that version."
)

MARK_SUPERSEDED_TOOL_NAME = "engmem_mark_superseded"
MARK_SUPERSEDED_TOOL_DESCRIPTION = (
    "Only after user confirmation. A new link needs distinct documents already published "
    "with `status: active`. Set `id` to the earlier id and `superseded_by` to the new one. "
    "Only the earlier status and link change. Repeating the same link is a no-op. "
    "Pass the earlier document's original `cite as` version as `expected_version`. If stale or missing, "
    "nothing is written. Read the returned text and version, verify replacement and call again with that version."
)

RECORD_FEEDBACK_TOOL_NAME = "engmem_record_feedback"
RECORD_FEEDBACK_TOOL_DESCRIPTION = (
    "Record only the USER's assessment stated in this conversation, never your own judgement. "
    "An unassessed find is not a failure. Requires a session document (`session_id`) and a "
    "search with that id showing `doc_id`. Changes no session document."
)

READ_TOOL_NAME = "engmem_read"
READ_TOOL_DESCRIPTION = (
    "Read id or `<id>@<version>` in full, by `role` or ordered `roles`. "
    "Load at most 5 unique ids across both searches: hits, then `related` at depth 1 "
    "(your limit, not the server's). Each read counts once toward observed cost. "
    "Old copies are labeled. Drafts are not reviewed or citable. "
    "Fails on unknown id or no matching roles. Pass the draft id, if any, as `session_id`."
)

RECORD_BASELINE_TOOL_NAME = "engmem_record_baseline"
RECORD_BASELINE_TOOL_DESCRIPTION = (
    "Record tokens and/or seconds the runtime REPORTED for the Pre-reg sub-agent's no-memory "
    "call, never an estimate. Without figures, do not call it. Requires an existing session "
    "document (`session_id`) and leaves it unchanged."
)

RUNTIME_INFO_TOOL_NAME = "engmem_runtime_info"
RUNTIME_INFO_TOOL_DESCRIPTION = (
    "Check the live server with a fresh nonce. Compare the returned JSON (version, build, "
    "store_key, nonce) with `engmem doctor --check-runtime`. Reads no notes or logs."
)


_STORE_KEY_SCHEMA = {
    "type": "string",
    "description": (
        "Before sending text, match the original `engmem capture show` key "
        "to live `engmem_runtime_info`. Stop on failure."
    ),
}

_SESSION_ID_SCHEMA = {
    "type": "string",
    "description": "Pass draft ID or search is unattributed.",
}

_REPO_SCHEMA = {
    "type": "string",
    "description": "Filter by repos, ignoring case.",
}
_REPOS_SCHEMA = {
    "type": "array",
    "items": {"type": "string"},
    "minItems": 1,
    "description": "Several repos only on user request.",
}
_UNSCOPED_SCHEMA = {
    "type": "boolean",
    "description": "Only records without repos. Use alone.",
}
_ALL_REPOS_SCHEMA = {
    "type": "boolean",
    "description": "Show repos for all records. Use alone.",
}
_EXACT_SCHEMA = {
    "type": "boolean",
    "description": "Whole phrase or ID, ignoring case and whitespace differences.",
}

_SCOPE_PROPERTIES = {
    "repo": _REPO_SCHEMA,
    "repos": _REPOS_SCHEMA,
    "unscoped": _UNSCOPED_SCHEMA,
    "all_repos": _ALL_REPOS_SCHEMA,
    "strict_repo": {
        "type": "boolean",
        "default": False,
        "description": "Keep links within `repo` or `repos`.",
    },
}


def tools_list() -> dict:
    """The `tools/list` result: every tool, in order; a new object on each call."""
    return {
        "tools": [
            {
                "name": TOOL_NAME,
                "description": TOOL_DESCRIPTION,
                "inputSchema": {
                    "additionalProperties": False,
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Task keywords.",
                        },
                        "session_id": _SESSION_ID_SCHEMA,
                        "exact": _EXACT_SCHEMA,
                        **_SCOPE_PROPERTIES,
                    },
                    "required": ["query"],
                },
            },
            {
                "name": ROLE_TOOL_NAME,
                "description": ROLE_TOOL_DESCRIPTION,
                "inputSchema": {
                    "additionalProperties": False,
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Task keywords.",
                        },
                        "role": {
                            "type": "string",
                            "enum": list(CANONICAL_ROLES),
                            "description": (
                                "The section role, e.g. 'decisions' (Decision Log), "
                                "'lessons' (Lessons Learned)."
                            ),
                        },
                        "session_id": _SESSION_ID_SCHEMA,
                        "exact": _EXACT_SCHEMA,
                        **_SCOPE_PROPERTIES,
                    },
                    "required": ["query", "role"],
                },
            },
            {
                "name": CREATE_DRAFT_TOOL_NAME,
                "description": CREATE_DRAFT_TOOL_DESCRIPTION,
                "inputSchema": {
                    "additionalProperties": False,
                    "type": "object",
                    "properties": {
                        "id": {
                            "type": "string",
                            "description": (
                                "<story-id>-<slug> or <YYYYMMDD>-<slug>: lowercase letters, "
                                "digits and hyphens only."
                            ),
                        },
                        "content": {
                            "type": "string",
                            "description": "The complete file: YAML front matter, then the body.",
                        },
                        "expected_store_key": _STORE_KEY_SCHEMA,
                    },
                    "required": ["id", "content"],
                },
            },
            {
                "name": COMPLETE_DRAFT_TOOL_NAME,
                "description": COMPLETE_DRAFT_TOOL_DESCRIPTION,
                "inputSchema": {
                    "additionalProperties": False,
                    "type": "object",
                    "properties": {
                        "id": {
                            "type": "string",
                            "description": "The id of the draft to finish.",
                        },
                        "content": {
                            "type": "string",
                            "description": (
                                "Full file with `status: active` and unchanged `id` in front matter."
                            ),
                        },
                        "expected_version": {
                            "type": "string",
                            "description": "Version from engmem_create_draft or the last refusal.",
                        },
                        "expected_store_key": _STORE_KEY_SCHEMA,
                    },
                    "required": ["id", "content", "expected_version"],
                },
            },
            {
                "name": MARK_SUPERSEDED_TOOL_NAME,
                "description": MARK_SUPERSEDED_TOOL_DESCRIPTION,
                "inputSchema": {
                    "additionalProperties": False,
                    "type": "object",
                    "properties": {
                        "id": {
                            "type": "string",
                            "description": "Earlier active document id.",
                        },
                        "superseded_by": {
                            "type": "string",
                            "description": "Active successor id.",
                        },
                        "expected_version": {
                            "type": "string",
                            "description": "Version from `cite as` or the last refusal.",
                        },
                        "expected_store_key": _STORE_KEY_SCHEMA,
                    },
                    "required": ["id", "superseded_by", "expected_version"],
                },
            },
            {
                "name": RECORD_FEEDBACK_TOOL_NAME,
                "description": RECORD_FEEDBACK_TOOL_DESCRIPTION,
                "inputSchema": {
                    "additionalProperties": False,
                    "type": "object",
                    "properties": {
                        "session_id": {
                            "type": "string",
                            "description": "Session id from the search.",
                        },
                        "doc_id": {
                            "type": "string",
                            "description": "Document id from that search.",
                        },
                        "assessment": {
                            "type": "string",
                            "enum": list(feedback.Assessment),
                            "description": "As the user gave it.",
                        },
                        "decision": {
                            "type": "string",
                            "description": (
                                "Optional: the decision it changed, in the user's words, at "
                                f"most {feedback.TEXT_MAX} characters."
                            ),
                        },
                        "source": {
                            "type": "string",
                            "description": (
                                "Optional: where that shows (commit, PR, review), at most "
                                f"{feedback.TEXT_MAX} characters."
                            ),
                        },
                    },
                    "required": ["session_id", "doc_id", "assessment"],
                },
            },
            {
                "name": READ_TOOL_NAME,
                "description": READ_TOOL_DESCRIPTION,
                "inputSchema": {
                    "additionalProperties": False,
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "role": {"type": "string", "enum": list(CANONICAL_ROLES)},
                        "roles": {
                            "type": "array",
                            "items": {"$ref": "#/properties/role"},
                            "description": "Omit `role`.",
                            "minItems": 1,
                            "uniqueItems": True,
                        },
                        "session_id": {"type": "string"},
                    },
                    "required": ["id"],
                },
            },
            {
                "name": RECORD_BASELINE_TOOL_NAME,
                "description": RECORD_BASELINE_TOOL_DESCRIPTION,
                "inputSchema": {
                    "additionalProperties": False,
                    "type": "object",
                    "properties": {
                        "session_id": {
                            "type": "string",
                            "description": "Baseline session document id.",
                        },
                        "tokens": {
                            "type": "integer",
                            "minimum": 1,
                            "description": "Reported token count.",
                        },
                        "seconds": {
                            "type": "number",
                            "exclusiveMinimum": 0,
                            "description": "Reported duration in seconds.",
                        },
                        "call_id": {
                            "type": "string",
                            "description": (
                                "Optional: the runtime's id for the call, at most "
                                f"{cost.CALL_ID_MAX} characters; a later report with the same "
                                "id replaces this one."
                            ),
                        },
                    },
                    "required": ["session_id"],
                },
            },
            {
                "name": RUNTIME_INFO_TOOL_NAME,
                "description": RUNTIME_INFO_TOOL_DESCRIPTION,
                "inputSchema": {
                    "additionalProperties": False,
                    "type": "object",
                    "properties": {
                        "nonce": {
                            "type": "string",
                            "pattern": NONCE_PATTERN,
                            "description": "Fresh value to echo.",
                        },
                    },
                    "required": ["nonce"],
                },
            },
        ]
    }
