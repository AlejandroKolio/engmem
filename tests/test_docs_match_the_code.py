"""Two documentation claims are checkable without guessing at prose: a private name must exist, a
quoted constant must match."""

from __future__ import annotations

import argparse
import ast
import html
import re
import tomllib
from pathlib import Path

import pytest

from support import rpc
from support.docs import ACTIVE_CONTENT, DRAFT_CONTENT, write_file

from engmem.cli import main
from engmem.install import (
    CODEX_SKILL_MAP,
    COPILOT_CLI_SKILL_MAP,
    COPILOT_IDE_TEMPLATE_INSTALL_MAP,
    TEMPLATE_INSTALL_MAP,
)
from engmem.mcp_server import PROMPT_TEMPLATES
from engmem.settings import Mode
from engmem.template_render import render

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "src" / "engmem"
DOCS = (
    [ROOT / "README.md", ROOT / "ENGMEM-SPEC.md", ROOT / "docs" / "engmem-anatomy.html"]
    + [ROOT / "docs" / "guide.md", ROOT / "docs" / "privacy.md"]
    + sorted((ROOT / "docs" / "design").rglob("*.md"))
)

_CODE_SPAN = re.compile(r"<code>([^<]+)</code>|`([^`\n]+)`")
_PRIVATE = re.compile(r"^_[A-Za-z_][A-Za-z0-9_]*$")


def _defined_names() -> set[str]:
    names: set[str] = set()
    for path in PACKAGE.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(node.name)
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                names.add(node.id)
    return names


def _cited_private_names(text: str) -> set[str]:
    spans = (a or b for a, b in _CODE_SPAN.findall(text))
    return {s.strip().removesuffix("()") for s in spans if _PRIVATE.match(s.strip().removesuffix("()"))}


DEFINED = _defined_names()


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.name)
def test_private_names_in_the_docs_still_exist(doc):
    """Prose cannot produce a leading underscore, so anything carrying one is a claim about the
    code."""
    stale = sorted(_cited_private_names(doc.read_text(encoding="utf-8")) - DEFINED)

    assert not stale, (
        f"{doc.relative_to(ROOT)} names {stale}, which no longer exist in engmem. "
        "Rename in the docs, or the reader is sent looking for something gone."
    )


def _constant(module: str, name: str):
    tree = ast.parse((PACKAGE / f"{module}.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{module}.{name} not found")


def _kb(value: int) -> list[str]:
    """How a byte count is spelled in prose, in both languages."""
    return [str(value), f"{value // 1024} KB", f"{value // 1024} КБ"]


# constant -> the documents that state its value and must keep matching it
# A constant whose value a contract states in prose, with the exact spelling that document uses.
# Prose cannot be diffed, and a document arguing for a tuned value the code no longer holds sends
# the reader to a conclusion the engine does not implement.
STATED_VALUES = [
    ("scoring", "PHRASE_BONUS", None, "`PHRASE_BONUS = {value}`", "scoring.md"),
    ("scoring", "BM25_K1", None, "`k1 = {value}`", "scoring.md"),
    ("scoring", "BM25_B", None, "`b = {value}`", "scoring.md"),
    ("scoring", "MIN_COVERED_WORDS", None, "`MIN_COVERED_WORDS` ({value})", "scoring.md"),
    ("scoring", "SHORT_WORD_MAX_CHARS", None, "`SHORT_WORD_MAX_CHARS` ({value})", "scoring.md"),
    ("scoring", "FIELD_WEIGHTS", "entities", "returns `{value}.0,", "scoring.md"),
    ("scoring", "FIELD_WEIGHTS", "id", "caps a token at {value}", "scoring.md"),
    ("staging", "_LOCK_WAIT_SECONDS", None, "`_LOCK_WAIT_SECONDS` ({value})", "mcp-server.md"),
    ("staging", "_VERSION_HEX_DIGITS", None, "first {value} hex digits", "mcp-server.md"),
    ("doctor", "_PROBE_SECONDS", None, "`_PROBE_SECONDS` ({value})", "doctor.md"),
    ("provenance", "GIT_LOOKUP_SECONDS", None, "`GIT_LOOKUP_SECONDS` ({value})", "provenance.md"),
    ("provenance", "COMMIT_DISPLAY_CHARS", None, "`COMMIT_DISPLAY_CHARS` characters ({value}",
     "provenance.md"),
    ("output", "COVERED_DISPLAY_MAX", None, "`COVERED_DISPLAY_MAX` ({value})", "provenance.md"),
    ("provenance", "MAX_COVERED_FILES", None, "`MAX_COVERED_FILES` ({value})", "provenance.md"),
    ("provenance", "_COVERED_OUTPUT_BYTES", None, "`_COVERED_OUTPUT_BYTES` ({value} bytes",
     "provenance.md"),
    ("feedback", "TEXT_MAX", None, "≤ {value} characters", "data-model.md"),
    ("feedback", "TEXT_MAX", None, "a text over {value} characters", "ENGMEM-SPEC.md"),
]


@pytest.mark.parametrize(
    "module,name,key,template,doc_name",
    STATED_VALUES,
    ids=[f"{row[1]}{'[' + row[2] + ']' if row[2] else ''}" for row in STATED_VALUES],
)
def test_a_contract_that_argues_for_a_value_states_the_one_the_code_holds(
    module, name, key, template, doc_name
):
    value = _constant(module, name)
    if key is not None:
        value = value[key]
    doc = next(d for d in DOCS if d.name == doc_name)

    stated = template.format(value=value)

    assert stated in doc.read_text(encoding="utf-8"), (
        f"{doc_name} no longer states {stated!r} for {module}.{name}"
        f"{'[' + key + ']' if key else ''}, which the code now sets to {value}"
    )


QUOTED_CONSTANTS = [
    ("output", "MAX_OUTPUT_BYTES", [
        "README.md", "guide.md", "ENGMEM-SPEC.md", "engmem-anatomy.html", "data-model.md",
    ]),
]


@pytest.mark.parametrize("module,name,doc_names", QUOTED_CONSTANTS, ids=lambda a: a if isinstance(a, str) else "")
def test_documents_that_state_a_constant_state_the_current_one(module, name, doc_names):
    """Asserted positively: banning only the old spelling left the docs quoting a dead number
    while staying green."""
    value = _constant(module, name)
    spellings = _kb(value)

    for doc in DOCS:
        if doc.name not in doc_names:
            continue
        text = doc.read_text(encoding="utf-8")
        assert any(s in text for s in spellings), (
            f"{doc.relative_to(ROOT)} documents {module}.{name} but states none of "
            f"{spellings} — the module says {value}"
        )
        # and no other plausible cap is left lying around from a previous value
        for other in (1024, 2048, 8192, 16384):
            if other == value:
                continue
            for stale in _kb(other):
                hits = list(re.finditer(rf"(?<![\d.]){re.escape(stale)}", text))
                assert not hits, (
                    f"{doc.relative_to(ROOT)} still states {stale!r} for {module}.{name}, "
                    f"which is now {value}"
                )


@pytest.mark.parametrize("name", ["README.md", "guide.md", "ENGMEM-SPEC.md", "data-model.md", "output.md"])
def test_ranked_result_budget_in_docs_excludes_the_reserve(name):
    budget = _constant("output", "MAX_OUTPUT_BYTES") - _constant("output", "SCOREBOARD_RESERVE")
    text = next(d for d in DOCS if d.name == name).read_text(encoding="utf-8")
    assert f"{budget} UTF-8 bytes" in text


def test_the_role_vocabulary_the_docs_quote_is_the_one_the_code_defines():
    """Nineteen is asserted in several places, and the number moved once already."""
    from engmem.sections import CANONICAL_ROLES

    n = len(CANONICAL_ROLES)
    anatomy = (ROOT / "docs" / "engmem-anatomy.html").read_text(encoding="utf-8")
    spelled = {19: ["nineteen", "девятнадцат"]}.get(n)

    assert spelled, f"CANONICAL_ROLES is now {n}; teach this test the new spelling"
    for word in spelled:
        assert word in anatomy.lower(), f"the page no longer says {word!r} for {n} roles"

def test_cli_commands_and_flags_named_in_the_docs_exist():
    """A renamed flag leaves the page telling the reader to type something the CLI rejects."""
    import re

    from engmem.cli import build_parser

    parser = build_parser()
    subcommands = set(next(
        a.choices for a in parser._actions if hasattr(a, "choices") and a.choices
    ))
    # nested subcommands (`feedback record`, `cost record-baseline`) own their flags too
    flags: set[str] = set()
    pending = [parser]
    while pending:
        current = pending.pop()
        for action in current._actions:
            flags |= set(action.option_strings)
            if isinstance(action, argparse._SubParsersAction):
                pending.extend(action.choices.values())

    anatomy = (ROOT / "docs" / "engmem-anatomy.html").read_text(encoding="utf-8")
    cited_subs = set(re.findall(r"engmem (search|roles|install|uninstall|mcp|telemetry|backfill)\b", anatomy))
    nested = {
        name: set(action.choices)
        for name, sub in next(
            a for a in parser._actions if isinstance(a, argparse._SubParsersAction)
        ).choices.items()
        for action in sub._actions
        if isinstance(action, argparse._SubParsersAction)
    }
    # every `<code>engmem word [word]` invocation, minus the prompt line the server prints
    invocations = re.findall(
        r"<code>engmem ([a-z][a-z-]*)(?=[ <])(?: ([a-z][a-z-]*)(?=[ <]))?",
        anatomy.replace("engmem mode for this session", ""),
    )
    cited_subs |= {first for first, _ in invocations}
    unknown_nested = sorted(
        f"{first} {second}"
        for first, second in invocations
        if first in nested and second and second not in nested[first]
    )
    assert not unknown_nested, f"the page names subcommands the CLI lacks: {unknown_nested}"
    # only flags written next to an engmem invocation — the page's CSS custom
    # properties (`--accent`, `--bg`) look identical to a long flag
    cited_flags = {
        flag
        for line in anatomy.splitlines()
        if "engmem " in line
        for flag in re.findall(r"(--[a-z][a-z-]+)", line)
    }

    assert cited_subs <= subcommands, f"the page names subcommands the CLI lacks: {cited_subs - subcommands}"
    unknown = cited_flags - flags
    assert not unknown, f"the page names flags the CLI lacks: {sorted(unknown)}"


def _cli_names():
    from engmem.cli import build_parser

    parser = build_parser()
    top = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    flags: set[str] = set()
    pending = [parser]
    while pending:
        current = pending.pop()
        for action in current._actions:
            flags |= set(action.option_strings)
            if isinstance(action, argparse._SubParsersAction):
                pending.extend(action.choices.values())
    return set(top.choices), flags


def _markdown_code(text: str) -> list[str]:
    """Fenced blocks and inline code spans: where a reader is told what to type."""
    fenced = re.findall(r"^```[^\n]*\n(.*?)^```", text, re.MULTILINE | re.DOTALL)
    prose = re.sub(r"^```[^\n]*\n.*?^```", "", text, flags=re.MULTILINE | re.DOTALL)
    return [line for block in fenced for line in block.splitlines()] + re.findall(r"`([^`\n]+)`", prose)


@pytest.mark.parametrize("doc", [ROOT / "README.md", ROOT / "docs" / "guide.md"], ids=lambda p: p.name)
def test_the_commands_and_flags_a_markdown_doc_teaches_are_the_cli_s(doc):
    """The README's tables and the guide are what a reader types from; a renamed flag there is a
    refusal at the prompt."""
    subcommands, flags = _cli_names()
    # the guide also teaches the checkout's own scripts, `tools/gate1_report.py --since`
    flags |= {
        flag for script in (ROOT / "tools").glob("*.py")
        for flag in re.findall(r"[\"'](--[a-z][a-z-]+)[\"']", script.read_text(encoding="utf-8"))
    }
    unknown_subs, unknown_flags = set(), set()
    for code in _markdown_code(doc.read_text(encoding="utf-8")):
        # a shell comment is prose again: "what engmem delivered" names no subcommand
        code = re.sub(r"\s#.*$", "", code.replace("engmem mode for this session", ""))
        for m in re.finditer(r"(?<![\w/~.-])engmem ([a-z][a-z-]*)([^|\n]*)", code):
            unknown_subs |= {m.group(1)} - subcommands
            unknown_flags |= set(re.findall(r"(?<!\w)(--[a-z][a-z-]+)", m.group(2))) - flags
        # a table cell or a sentence can name a flag in a span of its own: `--role decisions`
        if code.lstrip().startswith("--"):
            unknown_flags |= set(re.findall(r"(?<!\w)(--[a-z][a-z-]+)", code)) - flags

    assert not unknown_subs, f"{doc.name} names subcommands the CLI lacks: {sorted(unknown_subs)}"
    assert not unknown_flags, f"{doc.name} names flags the CLI lacks: {sorted(unknown_flags)}"


_NUMBER_WORDS = {24: ("twenty-four", "двадцать четыре")}


def test_the_subcommand_count_the_docs_state_is_the_one_the_cli_has():
    """The count moved from ten to thirteen without anyone noticing; a stated number is a claim."""
    from engmem.cli import build_parser

    parser = build_parser()
    count = len(next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction)).choices)
    words = _NUMBER_WORDS.get(count)
    assert words, f"the CLI now has {count} subcommands; teach this test the new spelling"
    english, russian = words
    spec = (ROOT / "ENGMEM-SPEC.md").read_text(encoding="utf-8")

    assert f"{english} subcommands" in spec
    assert f"{english} subcommands" in ANATOMY_EN, "the English page states another count"
    assert f"{russian} подкоманды" in ANATOMY_RU, "the Russian page states another count"


def test_the_spec_parking_section_exists_and_is_not_empty():
    """An empty parking section means the next proposal argues against nothing."""
    spec = (ROOT / "ENGMEM-SPEC.md").read_text(encoding="utf-8")
    start = spec.index("## 9. Deliberately cut")
    end = spec.index("## 10.", start)
    body = spec[start:end]

    assert len(body.split()) > 80, "the parking section has lost its content"
    assert "Built after all" in body, "entries that left the list must stay recorded with their reason"


def test_spec_schema_shows_aliases_as_search_terms():
    import yaml

    spec = (ROOT / "ENGMEM-SPEC.md").read_text(encoding="utf-8")
    schema = spec.split("## 4. Document schema", 1)[1].split("```yaml", 1)[1].split("```", 1)[0]
    fields = next(yaml.safe_load_all(schema))
    aliases = fields["aliases"]
    assert isinstance(aliases, list) and aliases
    assert all(isinstance(alias, str) and alias.strip() for alias in aliases)
    assert "there is no aliases field" not in schema
    assert "an aliases field" not in SPEC_PARKING
    assert "docs/design/contracts/scoring.md#document-aliases" in SPEC_PARKING


def test_spec_distinguishes_external_homebrew_upgrades_from_install():
    commands, _ = _cli_names()
    assert "install" in commands and "upgrade" not in commands
    for command in ("brew install alejandrokolio/tap/engmem", "brew upgrade engmem"):
        assert command in SPEC_PARKING and command in USER_DOCS
    assert "· brew ·" not in SPEC_PARKING


def test_spec_covers_the_optional_semantic_search_flag():
    from engmem.cli import build_parser

    args = build_parser().parse_args(["search", "cache", "--semantic", "MODEL_DIR"])
    assert args.semantic == "MODEL_DIR"
    constraints = SPEC.split("## 2.", 1)[1].split("## 3.", 1)[0]
    assert "--semantic" in constraints
    assert "--semantic MODEL_DIR" in SPEC_PARKING


def test_spec_keeps_freshness_verdicts_separate_from_snapshot_comparisons():
    assert "FRESH/STALE" in SPEC_PARKING
    assert "docs/guide.md#repository-snapshots" in SPEC_PARKING


def _start_template() -> str:
    return (ROOT / "src" / "engmem" / "templates" / "engmem.start.md").read_text(
        encoding="utf-8"
    )


def _start_step(heading: str, next_heading: str) -> str:
    template = _start_template()
    return template[template.index(heading) : template.index(next_heading)]


def test_the_start_template_asks_for_the_session_id_inside_each_search_bullet():
    """An agent acts on the bullet matching its runtime and stops reading, so the requirement
    has to be part of the call instruction, not a paragraph after the bullets."""
    step3 = _start_step("## 3. Search for prior context", "## 4.")
    bullets = ["- " + b for b in step3.split("\n- ")[1:]]

    cli = next(b for b in bullets if b.startswith("- If you can run shell commands"))
    mcp = next(b for b in bullets if b.startswith("- If your runtime exposes"))

    assert "--session" in cli and "Always" in cli
    assert "`session_id`" in mcp and "Always" in mcp


def test_the_start_template_does_not_excuse_a_search_without_a_session_id():
    """A draft that could not be created is a thing to report; it is never a sanctioned way to
    log a row nothing can attribute."""
    step2 = _start_step("## 2. Create the draft", "## 3.")
    fallback = step2[step2.index("- If you can do neither") :]

    assert "session_id" not in fallback


def test_the_start_template_tells_an_agent_without_a_draft_not_to_pass_an_id():
    """The id is composed in step 2 before the draft is written, so a failed write leaves the
    agent holding one while step 3 says to always pass it. Passing it then attributes the row to
    a document that does not exist -- what the audit reports as an orphan."""
    from engmem.gate1_audit import AuditReport

    step3 = _start_step("## 3. Search for prior context", "## 4.")
    no_draft = next(
        b for b in ("- " + s for s in step3.split("\n- ")[1:])
        if "could not create the draft" in b
    )

    assert "Never pass" in no_draft, "the no-draft branch must forbid passing an id, not sanction it"
    assert "orphan" in no_draft, "and name what such a row becomes in the audit"
    assert "orphan_session_ids" in AuditReport.__dataclass_fields__, (
        "the template's 'orphan' is a claim about gate1_audit, which must still report it"
    )


def test_the_start_templates_read_step_tells_an_agent_without_a_draft_not_to_pass_an_id():
    """Step 4's read instruction carries the session id like step 3's search does, and the same
    exception: with no draft written, an id names a document that does not exist (US-16)."""
    step4 = _start_step("## 4. Load what was found", "## 5.")

    assert "engmem read" in step4 and "--session" in step4
    assert "could not create the" in step4 and "never pass an id" in step4


def test_the_start_templates_opening_counts_the_mode_step_in_the_ritual():
    """Step 0 (mode) is part of the ritual and step 6 is the answer itself, so the opening names 0-5."""
    template = _start_template()
    opening = " ".join(template[: template.index("## 0.")].split())

    assert "steps 0–5 exist to serve that request" in opening
    assert "steps 1–5" not in opening


def test_the_save_templates_cite_a_quote_by_the_response_it_came_from():
    """A read can deliver a later version than the search showed; citing the search's version for
    a quote taken from the read fails its check (US-16, ARCH-001)."""
    root = ROOT / "src" / "engmem" / "templates"
    for name in ("engmem.save.md", "engmem.save.quick.md"):
        text = " ".join((root / name).read_text(encoding="utf-8").split())
        assert "read the quote came from" in text or "quote a read" in text, name


def test_the_save_template_asks_about_a_superseded_citation():
    """A row citing a superseded document is indistinguishable from honest reuse once the session
    is over."""
    template = (ROOT / "src" / "engmem" / "templates" / "engmem.save.md").read_text(
        encoding="utf-8"
    )
    rules_start = template.index("### Reuse Log rules")
    rules = template[rules_start : template.index("## 3.", rules_start)]

    assert "superseded" in rules, "the Reuse Log rules must address citing a stale document"
    assert "harmful" in rules, "and say how such a row is classified"


def test_the_save_template_defines_anti_reuse():
    """The discriminator must be agreement-vs-departure, not impact-cell polarity, which
    inverts when the prior document's own decision was itself a rejection."""
    template = (ROOT / "src" / "engmem" / "templates" / "engmem.save.md").read_text(
        encoding="utf-8"
    )
    rules_start = template.index("### Reuse Log rules")
    rules = template[rules_start : template.index("## 3.", rules_start)]
    normalized = " ".join(rules.split())

    assert "deliberately go the other way" in normalized, (
        "anti-reuse must be defined, not just listed alongside reuse and harmful"
    )
    assert "followed the prior document or went against it" in normalized, (
        "the discriminator must be agreement-vs-departure, stated explicitly"
    )
    assert 'never "so we did X"' not in normalized, (
        "the impact-cell polarity rule inverts when the prior document's own decision was "
        "a rejection -- it must not reappear"
    )


# ---------------------------------------------------------------------------
# claims an agent or contributor acts on literally
# ---------------------------------------------------------------------------

TEMPLATES = ROOT / "src" / "engmem" / "templates"
ANATOMY = (ROOT / "docs" / "engmem-anatomy.html").read_text(encoding="utf-8")
ANATOMY_RU = ANATOMY[ANATOMY.index('<div class="lang-ru"'):ANATOMY.index('<div class="lang-en"')]
ANATOMY_EN = ANATOMY[ANATOMY.index('<div class="lang-en"'):]


@pytest.mark.parametrize(
    "doc", [
        ROOT / "SECURITY.md", ROOT / ".github" / "pull_request_template.md", ROOT / "README.md",
        ROOT / "docs" / "privacy.md",
    ],
    ids=lambda p: p.name,
)
def test_the_runtime_dependencies_named_are_the_two_the_wheel_requires(doc):
    text = doc.read_text(encoding="utf-8")

    assert "pyyaml" in text and "markdown-it-py" in text, doc.name
    assert "one runtime dependency" not in text.lower() and "pyyaml` only" not in text, doc.name


def test_the_anatomy_page_states_two_dependencies_in_both_languages():
    assert "Две зависимости" in ANATOMY_RU and "Одна зависимость" not in ANATOMY_RU
    assert "Two dependencies" in ANATOMY_EN


@pytest.mark.parametrize("template", sorted(TEMPLATES.rglob("*.md")), ids=lambda p: p.name)
def test_no_template_step_needs_a_file_outside_the_installed_package(template):
    """The wheel ships `src/engmem` only, so a user installed from PyPI has no `tools/` to run."""
    text = template.read_text(encoding="utf-8")
    shipped = {path.name for path in PACKAGE.rglob("*.py")}

    assert "<engmem-checkout>" not in text
    assert "uv run" not in text
    assert "tools/" not in text
    assert [p for p in re.findall(r"[\w./<>-]+\.py\b", text) if Path(p).name not in shipped] == []


_UNSHIPPED_REFERENCES = {
    "the spec": re.compile(r"ENGMEM-SPEC\.md"),
    "a smoke id": re.compile(r"\bS7\b"),
    "a story id": re.compile(r"\bUS-\d+"),
}


@pytest.fixture(params=["daily", "research"])
def installed_copies(env, tmp_path, request) -> dict[str, str]:
    """Every installed copy of every template in each saved mode, keyed `<agent>/<source>` or
    `mcp/<prompt>`."""
    home, project = env
    (project / ".git").mkdir()
    assert main(["mode", "set", request.param]) == 0
    store = tmp_path / "store"
    (store / "sessions").mkdir(parents=True)
    for agent in ("claude", "copilot-ide", "copilot-cli", "codex"):
        assert main(["install", "--agent", agent, "--store", str(store)]) == 0
    copies = {}
    for source, target in TEMPLATE_INSTALL_MAP.items():
        copies[f"claude/{source}"] = home / ".claude" / "commands" / target
    for source, skill in COPILOT_CLI_SKILL_MAP.items():
        copies[f"copilot-ide/{source}"] = (
            project / ".github" / "prompts" / COPILOT_IDE_TEMPLATE_INSTALL_MAP[source]
        )
        copies[f"copilot-cli/{source}"] = home / ".copilot" / "skills" / skill / "SKILL.md"
    for source, skill in CODEX_SKILL_MAP.items():
        copies[f"codex/{source}"] = home / ".agents" / "skills" / skill / "SKILL.md"
    texts = {name: path.read_text(encoding="utf-8") for name, path in copies.items()}
    for msg_id, name in enumerate(PROMPT_TEMPLATES, start=1):
        _, responses, _ = rpc.run(store, rpc.prompts_get_msg(msg_id, name=name))
        texts[f"mcp/{name}"] = responses[0]["result"]["messages"][0]["content"]["text"]
    return texts


def test_no_installed_template_cites_a_file_the_package_does_not_ship(installed_copies):
    """The spec, the smoke list and the stories stay in the repository; an installed agent
    cannot open them."""
    copies = installed_copies

    assert len(copies) == 19
    found = [
        f"{name}: {kind} {match.group()!r}"
        for name, text in copies.items()
        for kind, pattern in _UNSHIPPED_REFERENCES.items()
        for match in pattern.finditer(text)
    ]
    assert found == []


_WRITING_RULE = (
    "Write in plain technical English, following ASD-STE100 principles: one idea per sentence; "
    "sentences of 20 words or fewer; active voice; one term for one concept, used the same way "
    "throughout. No filler and no marketing tone."
)


def test_the_full_save_template_states_the_ste100_writing_rule():
    assert _WRITING_RULE in _flat((TEMPLATES / "engmem.save.md").read_text(encoding="utf-8"))


def test_no_template_or_installed_copy_carries_the_owners_register(installed_copies):
    """A public template states a published writing standard, not one person's register."""
    texts = {path.name: path.read_text(encoding="utf-8") for path in TEMPLATES.rglob("*.md")}
    texts |= installed_copies

    assert len(texts) == 24
    assert [name for name, text in texts.items() if "british" in text.lower()] == []


_SAVE_TEMPLATES = {
    "engmem.save.md": ("## 1. Front-matter draft", "## 4. Close out", None),
    "engmem.save.quick.md": ("1. From the", None, "7. **The preview.**"),
}
_CLOCK_READINGS = ("`date -u +%Y-%m-%dT%H:%M:%SZ`", "`(Get-Date).ToUniversalTime().ToString('o')`")
_SECOND_READING = "read the UTC time again with the same command"


def _assert_the_save_reads_the_clock(name: str, text: str, source: str) -> None:
    first_step, second_after, second_before = _SAVE_TEMPLATES[source]
    text = _flat(text)
    assert [command for command in _CLOCK_READINGS if command not in text] == [], name
    first_reading = min(text.index(command) for command in _CLOCK_READINGS)

    assert first_reading < text.index(first_step), f"{name}: the clock is not read first"
    assert text.count(_SECOND_READING) == 1, name
    second_reading = text.index(_SECOND_READING)
    assert second_reading > first_reading, name
    if second_after:
        assert text.index(second_after) < second_reading, f"{name}: read again before {second_after}"
    if second_before:
        assert second_reading < text.index(second_before), f"{name}: read again after {second_before}"
    assert "the whole minutes between the two readings" in text, name
    assert "Without a shell, leave `capture_minutes` blank." in text, name
    assert "Without both readings, leave it blank" in text, name


@pytest.mark.parametrize("template", sorted(_SAVE_TEMPLATES))
def test_a_save_template_measures_capture_minutes_with_the_shell_clock(template):
    """The agent has no clock of its own, so a minute count it did not read twice is a guess."""
    text = (TEMPLATES / template).read_text(encoding="utf-8")

    _assert_the_save_reads_the_clock(template, text, template)


def _holds_the_research_steps(name: str, copies: dict[str, str]) -> bool:
    """A project copy keeps both modes; every other copy holds the saved mode's steps only."""
    return name.startswith("copilot-ide/") or "\n## 1. Pre-reg" in copies["claude/engmem.start.md"]


def test_every_installed_save_copy_with_the_research_steps_measures_capture_minutes(
    installed_copies,
):
    prompts = {f"mcp/{name}": source for name, source in PROMPT_TEMPLATES.items()}
    sources = {name: prompts.get(name, name.split("/", 1)[1]) for name in installed_copies}
    saves = [name for name, source in sources.items() if source in _SAVE_TEMPLATES]

    assert len(saves) == 10
    for name in saves:
        if _holds_the_research_steps(name, installed_copies):
            _assert_the_save_reads_the_clock(name, installed_copies[name], sources[name])
        else:
            text = _flat(installed_copies[name])
            assert [c for c in _CLOCK_READINGS if c in text] == [], f"{name}: daily reads no clock"


def test_the_spec_does_not_claim_the_templates_cite_its_section_list():
    """The installed templates cannot open the spec, so they name the sections themselves."""
    body_sections = _flat((ROOT / "ENGMEM-SPEC.md").read_text(encoding="utf-8")).split(
        "**Body sections.**", 1
    )[1][:400]

    assert "the templates and `docs/design/data-model.md` cite" not in body_sections
    assert "The templates name the same sections themselves" in body_sections


def test_the_data_model_cites_the_spec_for_its_sections():
    text = (ROOT / "docs" / "design" / "data-model.md").read_text(encoding="utf-8")

    assert "ENGMEM-SPEC.md` §4" in text


@pytest.mark.parametrize(
    "doc",
    [TEMPLATES / "engmem.save.md", TEMPLATES / "engmem.save.quick.md",
     ROOT / "docs" / "design" / "data-model.md"],
    ids=lambda p: p.name,
)
def test_the_section_list_states_no_stale_count(doc):
    text = doc.read_text(encoding="utf-8")

    for count in ("16-section", "six-section", "all 17"):
        assert count not in text, f"{doc.name} restates a section count: {count!r}"


_FULL_SAVE_BYTES_BEFORE_THE_CUT = 26511
_FULL_SAVE_CUT = 0.30
_FULL_SAVE_MAX_BYTES = int(_FULL_SAVE_BYTES_BEFORE_THE_CUT * (1 - _FULL_SAVE_CUT))


def _full_save_line(start: str) -> str:
    text = (TEMPLATES / "engmem.save.md").read_text(encoding="utf-8")
    bullet = text[text.index(start):]
    return _flat(re.split(r"\n(?:- |\n)", bullet, maxsplit=1)[0])


def test_the_full_save_leaves_pr_blank_only_when_no_pr_exists():
    """A merged or closed PR is no longer open but still belongs in the record."""
    line = _full_save_line("- `pr`")

    assert "if no PR exists yet" in line
    assert "is open" not in line


def test_the_full_save_scopes_covered_paths_for_multiple_repositories():
    line = _full_save_line("- `covers_files`")

    assert "a list for one repo" in line
    assert "For several use `covers_files: {orders: [a.go], shop: [b.go]}`" in line


def test_the_full_save_says_a_supersede_refusal_carries_the_current_version():
    """Without it, "call again with that version" names no version the agent holds."""
    text = _flat((TEMPLATES / "engmem.save.md").read_text(encoding="utf-8"))
    step = text[text.index("## 3. Supersede check"):text.index("## 4. Close out")]

    assert "the refusal carries its current text and version" in step


_MODE_BLIND_FULL_SAVE_MAX_BYTES = 21644


def test_the_mode_blind_full_save_does_not_grow_past_its_size_at_the_daily_split():
    """An interim ceiling for project copies until the owner sets one (contracts/prompt-templates.md)."""
    source = (TEMPLATES / "engmem.save.md").read_text(encoding="utf-8")
    size = len(render(source, mcp=False).replace("\r\n", "\n").encode("utf-8"))

    assert size <= _MODE_BLIND_FULL_SAVE_MAX_BYTES, f"{size} bytes, limit {_MODE_BLIND_FULL_SAVE_MAX_BYTES}"


@pytest.mark.parametrize("mode", list(Mode))
@pytest.mark.parametrize("mcp", [False, True], ids=["files", "mcp"])
def test_the_full_save_template_stays_at_least_thirty_percent_below_its_old_size(mode, mcp):
    """The copy for one mode is loaded on every `/engmem.save`; its rationale lives in the contracts."""
    source = (TEMPLATES / "engmem.save.md").read_text(encoding="utf-8")
    size = len(render(source, mcp=mcp, mode=mode).replace("\r\n", "\n").encode("utf-8"))

    assert size <= _FULL_SAVE_MAX_BYTES, f"{size} bytes, limit {_FULL_SAVE_MAX_BYTES}"


@pytest.mark.parametrize(
    "template", ["engmem.start.md", "engmem.save.md", "engmem.save.quick.md"]
)
def test_the_search_trace_instructions_show_a_bare_value_line(template):
    """The audit reader matches a whole line equal to `shell`, `paste` or `miss`; `- shell` or
    `Trace: shell` escapes it, so the writer has to be shown the exact shape."""
    text = (TEMPLATES / template).read_text(encoding="utf-8")

    # the example may sit indented inside a list item; the lines themselves carry nothing else
    assert re.search(r"^( *)```\n\1## Search Trace\n\n\1shell\n\1```$", text, re.MULTILINE), template


# ---------------------------------------------------------------------------
# US-17..US-21: walkthroughs, the ChatGPT bridge, export, the cache key
# ---------------------------------------------------------------------------


def _flat(text: str) -> str:
    """Prose with its line breaks folded, so a phrase wrapped across two lines still reads whole."""
    return " ".join(text.split())


# the README is the landing page; the reference it used to carry is the guide and the privacy page
USER_DOCS = _flat(
    (ROOT / "docs" / "guide.md").read_text(encoding="utf-8")
    + "\n" + (ROOT / "docs" / "privacy.md").read_text(encoding="utf-8")
)
SPEC = _flat((ROOT / "ENGMEM-SPEC.md").read_text(encoding="utf-8"))
SPEC_PARKING = SPEC.partition("## 9.")[2].partition("## 10.")[0]
STORE_README = _flat((ROOT / "docs" / "store-readme.md").read_text(encoding="utf-8"))
_PROSE = {
    "guide and privacy": USER_DOCS, "ENGMEM-SPEC.md": SPEC,
    "anatomy RU": _flat(ANATOMY_RU), "anatomy EN": _flat(ANATOMY_EN),
}


def test_every_walkthrough_the_docs_name_is_a_demo_the_cli_runs():
    """The demo is a positional argument, not a subparser, so the subcommand check above cannot
    see `engmem walkthrough <demo>` naming one the CLI refuses."""
    from engmem.walkthrough import DEMOS, DEMO_NAMES

    for name, text in _PROSE.items():
        cited = set(re.findall(r"engmem walkthrough ([a-z][a-z-]*)", text))
        assert cited == set(DEMO_NAMES), name
        missing = {demo for demo in DEMOS if f"engmem walkthrough {demo} --dir" not in text}
        assert not missing, f"{name} does not show how to start {sorted(missing)}"
        assert not re.search(r"engmem walkthrough retry --(?:dir|verify)", text), name


def test_readme_distinguishes_the_checkout_demo_from_the_installed_command():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    demo = readme.split("## Try the demo", 1)[1].split("\n## ", 1)[0]
    assert "engmem walkthrough retry" in _markdown_code(demo)
    assert "uv run --isolated --locked --no-dev scripts/demo.py" in _markdown_code(demo)
    assert "0.5.0" in demo


def test_the_demo_paths_the_docs_name_are_the_ones_the_walkthrough_builds():
    from engmem import handoff, walkthrough

    root = Path("demo")
    codex = walkthrough.Layout.under(root)
    pair = handoff.Layout.under(root)
    in_spec = [
        f"`{codex.store.name}/`", f"`{codex.codex_home.name}/`", f"`{pair.orders.name}/`",
        f"`{pair.storefront.name}/`", f"`{handoff.MCP_CONFIG}`", f"`{handoff.CLAUDE_SETTINGS}`",
    ]
    in_readme = [f"`{pair.storefront.name}/`", f"`{handoff.MCP_CONFIG}`", f"`{handoff.CLAUDE_SETTINGS}`"]

    assert [p for p in in_spec if p not in SPEC] == []
    assert [p for p in in_readme if p not in USER_DOCS] == []
    for half in (ANATOMY_RU, ANATOMY_EN):
        assert f"<code>{pair.storefront.name}/</code>" in half


def _export_parser() -> argparse.ArgumentParser:
    from engmem.cli import build_parser

    subparsers = next(a for a in build_parser()._actions if isinstance(a, argparse._SubParsersAction))
    return subparsers.choices["export"]


def test_the_export_flags_the_docs_show_are_the_ones_the_cli_takes():
    """Two steps the docs teach by heart: a renamed flag leaves every reader typing a refusal."""
    actions = {
        a.option_strings[-1]: a for a in _export_parser()._actions if a.option_strings
    }
    out, confirm = actions["--out"], actions["--confirm"]

    assert set(actions) == {"--help", "--out", "--confirm", "--store"}
    assert f"engmem export DOC_ID [--out {out.metavar} --confirm {confirm.metavar}]" in SPEC
    assert re.search(r"engmem export \S+ --out \S+ --confirm <fingerprint>", USER_DOCS)
    assert "--out FILE --confirm <fingerprint>" in STORE_README
    assert "--out &lt;файл&gt; --confirm &lt;отпечаток&gt;" in ANATOMY_RU
    assert "--out &lt;file&gt; --confirm &lt;fingerprint&gt;" in ANATOMY_EN


def test_the_export_preview_ends_the_way_the_docs_say(tmp_path):
    """The spec quotes the preview's last lines and the fingerprint's length; both are output."""
    from engmem.export import MARKER, prepare_export, render_preview
    from engmem.spine import load_store

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    (sessions / "1000001-widget-cache.md").write_text(
        "---\nid: 1000001-widget-cache\ntitle: Widget cache\ndate: 2026-09-01\nstatus: active\n"
        "related: [1000002-widget-warmup]\n---\n\n## Decision Log\n\nKept the cache.\n",
        encoding="utf-8",
    )
    preview = render_preview(prepare_export(tmp_path, load_store(sessions), "1000001-widget-cache"))
    lines = preview.splitlines()
    fingerprint = next(line for line in lines if line.startswith("fingerprint: ")).split()[1]

    assert lines[-1] == "nothing was written."
    assert "It ends `nothing was written.`" in SPEC and "a `fingerprint:` line" in SPEC
    assert f"the first {len(fingerprint)} hex digits of the SHA-256" in SPEC
    for name, text in _PROSE.items():
        assert MARKER in text, f"{name} no longer names the marker a cut leaves"


def test_no_mcp_tool_takes_a_document_out_of_the_store_as_the_docs_say(tmp_path):
    from engmem.mcp_server import _handle_tools_list

    names = [tool["name"] for tool in _handle_tools_list({}, tmp_path)["tools"]]

    assert not [n for n in names if "export" in n or "walkthrough" in n], names
    assert "There is no MCP tool for it" in USER_DOCS
    assert "There is no MCP tool, so an agent connected over MCP cannot take a document" in SPEC
    assert "There is no MCP tool for export" in ANATOMY_EN
    assert "MCP-инструмента для экспорта нет" in ANATOMY_RU


def test_the_bridge_lines_the_docs_describe_are_the_ones_install_and_doctor_print(tmp_path, capsys):
    """The docs promise that engmem names the public bridge unprotected and `--read-only` not
    privacy; that promise is only as true as the lines install and doctor print."""
    from engmem.doctor import Status, _bridge_findings
    from engmem.mcp_clients import print_chatgpt_steps

    print_chatgpt_steps(tmp_path)
    printed = capsys.readouterr().out.splitlines()
    bridge = next(line for line in printed if line.startswith("bridge: "))
    public = next(line for line in printed if line.startswith("public bridge: "))
    findings = {f.subject: f for f in _bridge_findings()}

    assert "engmem did not verify" in bridge
    assert "is not protected" in public and "only refuses writes" in public
    assert set(findings) == {"tunnel", "public bridge"}
    assert {f.status for f in findings.values()} == {Status.UNVERIFIED}
    assert "Install then prints a `bridge:` line" in SPEC and "`public bridge:` line" in SPEC
    assert "two `unverified` lines" in SPEC and "`tunnel`" in SPEC
    for name, text in (("guide", USER_DOCS), ("anatomy EN", ANATOMY_EN), ("store-readme", STORE_README)):
        assert "not protected" in text, f"{name} no longer says a public bridge is not protected"
    assert "не защищён" in ANATOMY_RU
    assert "it is not privacy" in USER_DOCS and "is not privacy" in ANATOMY_EN
    assert "приватности он не даёт" in ANATOMY_RU


def test_the_cache_key_the_docs_describe_is_the_one_the_search_uses():
    """US-21 keyed an entry by its body's sha256; a doc still keying it by size and mtime would
    send a reader hunting for a staleness the code no longer has."""
    import hashlib

    from engmem import cache

    index = ast.parse((PACKAGE / "section_index.py").read_text(encoding="utf-8"))
    entries_for_doc = next(
        n for n in ast.walk(index) if isinstance(n, ast.FunctionDef) and n.name == "entries_for_doc"
    )
    keyed_by = {
        ast.unparse(call.args[0])
        for call in ast.walk(entries_for_doc)
        if isinstance(call, ast.Call) and ast.unparse(call.func) == "cache.content_key"
    }

    assert keyed_by == {"doc.body"}
    assert cache.content_key("body") == hashlib.sha256(b"body").hexdigest()
    for name, text in _PROSE.items():
        assert "sha256" in text, f"{name} no longer says what the cache is keyed by"
        for stale in ("st_mtime_ns", "st_size", "(mtime_ns, size)"):
            assert stale not in text, f"{name} still keys the cache by {stale!r}"


def test_demo_clients_share_a_cache_directory_but_prune_separately(tmp_path, monkeypatch):
    import json

    from engmem import cache, handoff, walkthrough

    root = tmp_path / "demo"
    pair = handoff.Layout.under(root)
    project = handoff._claude_project_files(pair.store)
    environments = [
        walkthrough.Layout.under(root).env, pair.codex_env, pair.claude_env,
        json.loads(project[handoff.CLAUDE_SETTINGS])["env"],
        json.loads(project[handoff.MCP_CONFIG])["mcpServers"]["engmem"].get("env", {}),
    ]
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    roots = set()
    entries = set()
    for store in (tmp_path / "yours", pair.store):
        monkeypatch.setenv("ENGMEM_HOME", str(store))
        roots.add(cache.cache_root())
        entries.add(cache._entry_path(store / "sessions" / "note.md")[0].name.split("-")[0])

    assert len(entries) == 2
    assert [env for env in environments if "XDG_CACHE_HOME" in env] == []
    assert len(roots) == 1
    assert "uses the same `~/.cache/engmem` as your store" in USER_DOCS
    assert "Поиск в демо сохраняет кэш ваших документов" in _flat(ANATOMY_RU)
    assert "Demo searches preserve your documents’ cache entries" in _flat(ANATOMY_EN)


@pytest.mark.parametrize("doc", [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))],
                         ids=lambda p: p.name)
def test_every_relative_link_names_a_file_that_exists(doc):
    """The README's reference moved into docs/; a link left pointing at the old place is a 404.
    The README links this repository absolutely, since PyPI shows it and resolves no relative link."""
    text = doc.read_text(encoding="utf-8")
    relative = re.findall(r"\]\((?!https?://|#|mailto:)([^)#\s]+)", text)
    own = re.findall(r"\]\(https://github\.com/AlejandroKolio/engmem/(?:blob|tree)/main/([^)#\s]+)", text)

    assert [t for t in relative if not (doc.parent / t).exists()] == []
    assert [t for t in own if not (ROOT / t).exists()] == []
    if doc.name == "README.md":
        assert relative == []


# ---------------------------------------------------------------------------
# the start template: budget, measured values, plain words
# ---------------------------------------------------------------------------

_START = "engmem.start.md"
_PROMPT_SOURCES = {f"mcp/{name}": source for name, source in PROMPT_TEMPLATES.items()}
_CONTRACT = _flat(
    (ROOT / "docs" / "design" / "contracts" / "prompt-templates.md").read_text(encoding="utf-8")
)
_SESSION = "20260101-widget-cache"


def _start_copies(installed_copies: dict[str, str]) -> dict[str, str]:
    copies = {
        name: text for name, text in installed_copies.items()
        if _PROMPT_SOURCES.get(name, name.split("/", 1)[1]) == _START
    }
    assert len(copies) == 5
    return {_START: _start_template()} | copies


def _draft_line(field: str) -> str:
    return next(line for line in _start_template().splitlines() if line.startswith(f"{field}:"))


def _save_text(name: str = "engmem.save.md") -> str:
    return _flat((TEMPLATES / name).read_text(encoding="utf-8"))


_REMOVED_FROM_START = {
    "S1 the placeholder is accepted": "counts nowhere",
    "S2 related reads uncounted": "plus each of their `related` documents",
    "S3 a hand count of bytes": "Count it; do not estimate",
    "S3 the agent's own byte count": "your own count",
    "S4 a number kept in memory": "remember it for",
    "S5 a spelling the agent cannot know yet": "as documents name it",
    "S7 a second baseline path": "`baseline_tokens: <n>`",
    "S9 an id shape the template never uses": "<story-id>-<slug>",
    "S9 a file the agent never writes": "must equal the filename stem",
    "S9 internal jargon": "Gate 1",
}


def test_no_start_copy_carries_a_claim_the_review_removed(installed_copies):
    found = [
        f"{name}: {why}"
        for name, text in _start_copies(installed_copies).items()
        for why, phrase in _REMOVED_FROM_START.items()
        if phrase in _flat(text)
    ]

    assert found == []


def test_the_drafts_mode_comment_says_engmem_refuses_the_placeholder(store):
    """S1: create refuses the literal placeholder and names the configured mode."""
    from engmem import drafts

    placeholder, _, comment = _draft_line("mode").partition("#")
    content = DRAFT_CONTENT.replace("mode: daily", placeholder.strip())

    assert "engmem refuses this placeholder" in comment and "left as is" not in comment
    with pytest.raises(drafts.WriteRefused) as refused:
        drafts.create_draft(store, _SESSION, content, drafts.CLI)
    assert "the configured mode is daily" in str(refused.value)


def test_the_start_template_caps_the_documents_it_loads_related_ones_included():
    """S2: a related list has no length limit, so a per-document allowance has no total."""
    step4 = _flat(_start_step("## 4. Load what was found", "## 5."))

    assert "load at most 5 documents in all, `related` documents included" in step4
    assert "Take the found documents first" in step4
    assert "in the order the found documents list them" in step4
    assert step4.count("at most") == 1, "the cap is stated once"
    assert "at most 5 documents in all" in _CONTRACT


@pytest.mark.parametrize("template", sorted(p.name for p in TEMPLATES.glob("*.md")))
def test_no_template_asks_the_agent_to_count_bytes(template):
    """S3: a model cannot count bytes; engmem measures what its searches and reads deliver."""
    text = _flat((TEMPLATES / template).read_text(encoding="utf-8"))

    assert "Count it" not in text and "your own count" not in text
    assert "count, do not estimate" not in text


def test_the_start_template_leaves_the_bytes_to_engmem():
    step4 = _flat(_start_step("## 4. Load what was found", "## 5."))

    assert "engmem measures the bytes each search and read delivers; do not count them" in step4
    assert "context_bytes" not in step4


def test_the_full_save_takes_its_measured_numbers_from_the_cost_summary():
    """S3, S7: the save copies the figures engmem holds; it never asks for a recollection."""
    step6 = _save_text()[_save_text().index("## 6. Cost of this session"):]

    assert "take the first two from `engmem cost summary --session <id>`" in step6
    assert "without one, omit them" in step6
    assert (
        "baseline_tokens: # research mode: the sum of the tokens on the lines under `baseline call`"
    ) in step6
    section = _CONTRACT[_CONTRACT.index("## What the save takes from engmem"):]
    assert "sum of the tokens on the lines under its `baseline call` line" in section[
        :section.index(" ## ")
    ]
    assert "context_bytes: # the bytes its `total:` line shows" in step6


def test_the_cost_summary_shows_the_lines_the_save_takes_its_numbers_from(store, capsys):
    """S3, S4, S7: the labels the save templates name are the ones `engmem cost summary` prints."""
    write_file(store / "sessions", f"{_SESSION}.md", DRAFT_CONTENT)
    summary = ["cost", "summary", "--session", _SESSION, "--store", str(store)]

    assert main(summary) == 0
    before = capsys.readouterr().out
    assert main(["search", "widget rollout", "--session", _SESSION, "--store", str(store)]) == 0
    assert main(["cost", "record-baseline", _SESSION, "--tokens", "1840", "--store", str(store)]) == 0
    capsys.readouterr()
    assert main(summary) == 0
    after = capsys.readouterr().out

    assert "  search responses: 0 delivery(ies)" in before
    searched = re.search(r"^  search responses: 1 delivery\(ies\), (\d+) bytes$", after, re.MULTILINE)
    total = re.search(r"^  total: 1 delivery\(ies\), (\d+) bytes", after, re.MULTILINE)
    assert searched and total and int(total.group(1)) == int(searched.group(1)) > 0
    assert re.search(r"^baseline call .*\n  a call with no id: 1840 tokens", after, re.MULTILINE)
    for name in ("engmem.save.md", "engmem.save.quick.md"):
        assert "`search responses`" in _save_text(name), name
    assert "`baseline call`" in _save_text() and "`total:`" in _save_text()


@pytest.mark.parametrize(
    "template, start, end",
    [(_START, "## 4. Load what was found", "## 6."), ("engmem.save.md", "## 6. Cost", None)],
)
def test_a_number_only_the_agent_knows_is_omitted_when_lost_never_reconstructed(template, start, end):
    """S4: compaction, a crash or another conversation loses what was never written down."""
    text = _flat((TEMPLATES / template).read_text(encoding="utf-8"))
    part = text[text.index(start):text.index(end) if end else None]

    assert "only if you still have" in part and "omit" in part
    assert "never reconstruct" in part
    assert "remember" not in part


@pytest.mark.parametrize("template", ["engmem.save.md", "engmem.save.quick.md"])
def test_a_save_takes_the_search_trace_from_engmem_and_marks_one_it_cannot_tell(template):
    """S4: with a shell the trace is read back from this session's own records."""
    text = _save_text(template)

    assert "a `search responses` count above 0 means `shell`" in text
    assert "or `paste` if the user pasted the output" in text
    assert (
        "Otherwise write the value you still know, else `not stated in the available material.`"
    ) in text
    assert "value `/engmem` recorded" not in text and "recorded by `/engmem`" not in text


@pytest.mark.parametrize("template", ["engmem.save.md", "engmem.save.quick.md"])
def test_a_save_never_infers_miss_from_a_zero_count(template):
    """ARCH-101: no attributed delivery also follows a failed cost write or a read-only server."""
    text = _save_text(template)
    start = text.index("cost summary --session")
    rule = text[start:text.index("```", start)]

    assert (
        "Otherwise write the value you still know, else `not stated in the available material.`"
    ) in rule
    assert "`miss`" not in rule and " miss" not in rule


def test_the_contract_says_a_zero_count_proves_nothing():
    section = _CONTRACT[_CONTRACT.index("## What the save takes from engmem"):]
    section = section[:section.index(" ## ")]

    assert "A count of 0 proves nothing" in section
    assert "it never infers `miss` from the count" in section
    for case in ("without `--session`", "`note: cost not recorded`", "`--read-only` MCP server"):
        assert case in section, case


def test_the_contract_names_the_values_engmem_derives_and_the_ones_only_the_agent_knows():
    section = _CONTRACT[_CONTRACT.index("## What the save takes from engmem"):]
    section = section[:section.index(" ## ")]

    for value in ("`context_bytes`", "`baseline_tokens`", "Search Trace", "`answer_steps`",
                  "`answer_tokens`", "`paste`"):
        assert value in section, value
    assert "The cost record is authoritative" in section


def test_the_draft_and_the_full_save_spell_repos_by_the_same_rule():
    """S5: `engmem search --repo` filters on the spelling, so both templates use one."""
    line = _draft_line("repos")

    assert line.startswith("repos: [<repository>]")
    assert "this checkout's top-level directory name (a linked worktree: the main checkout's); [] if unknown" in line
    assert "Spell each as its directory name, every time" in _save_text()


def test_the_start_template_runs_one_more_search_when_the_first_misses():
    """S6: one retry with other words, so a vocabulary gap is not a miss, and no more."""
    step3 = _flat(_start_step("## 3. Search for prior context", "## 4."))

    assert "If no result is relevant, run one more search with other terms" in step3
    assert "Pass the same session id" in step3
    assert "Run at most two searches before step 4" in step3


def test_the_start_template_records_the_baseline_one_way():
    """S7: `engmem cost record-baseline` is the one path; the save copies its figure."""
    text = _start_template()

    assert "baseline_tokens" not in text
    assert text.count("engmem cost record-baseline") == 1
    assert text.count("engmem_record_baseline") == 1


def test_the_self_written_baseline_says_what_was_already_in_context():
    """S8: instruction files, memory and the conversation can already be in context."""
    step1 = _flat(_start_step("\n## 1. Pre-reg", "## 2."))

    assert "Write them from the task description only" in step1
    assert "whether project instructions or memory files were already in your context" in step1
    assert "`pre-reg source: sub-agent`" in step1
    assert "`pre-reg source: self (no sub-agent available)`" in step1


def test_the_audit_counts_a_self_baseline_that_names_its_context(tmp_path):
    """S8: the source line keeps its prefix, so the Pre-reg still counts as one."""
    from engmem import gate1, gate1_audit

    step1 = _flat(_start_step("\n## 1. Pre-reg", "## 2."))
    example = re.search(r"`(pre-reg source: self \(no sub-agent available\)[^`]+)`", step1).group(1)
    plain = ACTIVE_CONTENT.replace("mode: daily", "mode: research")
    named = plain.replace(_SESSION, "20260102-widget-cache").replace(
        "pre-reg source: self (no sub-agent available)", example
    )
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    write_file(sessions, f"{_SESSION}.md", plain)
    write_file(sessions, "20260102-widget-cache.md", named)

    verdicts = gate1.evaluate(tmp_path)
    audit = gate1_audit.evaluate(tmp_path, verdicts)

    assert example.startswith("pre-reg source: self (no sub-agent available); ")
    assert sorted(verdicts.none_reports) == [_SESSION, "20260102-widget-cache"]
    assert (audit.active_count, audit.no_prereg_docs, audit.missing_baseline_docs) == (2, [], [])


def test_the_drafts_comments_and_steps_use_words_an_installed_agent_can_act_on():
    """S9: the agent writes no file, and a contributor's internal name tells it nothing."""
    assert _draft_line("id").partition("#")[2].strip() == "lowercase letters, digits and hyphens"
    assert "differs only in a backfilled record" in _draft_line("task_date")
    step5 = _flat(_start_step("## 5. Record the Search Trace", "## 6."))
    assert "`shell` is the value for both the CLI and the `engmem_search` MCP tool" in step5


def test_the_no_draft_branch_stays_first_in_step_3_and_the_contract_says_why():
    """S10: an agent stops at the bullet for its runtime, so a branch after it goes unread."""
    step3 = _start_step("## 3. Search for prior context", "## 4.")
    bullets = step3.split("\n- ")[1:]

    assert "could not create the draft" in bullets[0]
    assert "The no-draft branch stays first" in _CONTRACT


def test_the_start_templates_scoping_line_names_every_option_and_keeps_the_miss_warning():
    """S11: read on every `/engmem` and used only on request, so one line names the options."""
    from engmem import mcp_tools

    step3 = _flat(_start_step("## 3. Search for prior context", "## 4."))
    scoping = step3[step3.index("Search the whole store"):]
    _, flags = _cli_names()
    params = mcp_tools.tools_list()["tools"][0]["inputSchema"]["properties"]

    for flag in ("--repo", "--unscoped", "--all-repos"):
        assert f"`{flag}" in scoping and flag in flags, flag
    for param in ("repo", "repos", "unscoped", "all_repos"):
        assert f"`{param}`" in scoping and param in params, param
    assert "`engmem search --help`" in scoping
    assert scoping.endswith(
        "A scoped result opens with a `scope:` line, and a miss under it says nothing about the "
        "rest of the store."
    )
    assert len(scoping.encode("utf-8")) <= 600


def _anatomy_step(half: str, opening: str) -> str:
    start = half.index(opening)
    return _flat(half[start:half.index('class="step-body"', half.index('class="step-body"', start) + 1)])


@pytest.mark.parametrize(
    "half, opening, cap, stale, limit",
    [
        pytest.param(ANATOMY_RU, "Самый дорогой шаг пути", "не больше пяти документов",
                     "До трёх путей", "пределом в пять документов", id="ru"),
        pytest.param(ANATOMY_EN, "The most expensive step on the path", "at most five documents",
                     "Up to three paths", "five-document cap", id="en"),
    ],
)
def test_the_anatomy_read_step_states_the_five_document_cap(half, opening, cap, stale, limit):
    """S2: the start loads at most 5 documents in all, related ones included."""
    step = _anatomy_step(half, opening)

    assert cap in step and "related" in step
    assert stale not in step
    assert limit in step
    assert "топ-3" not in step and "top 3" not in step


@pytest.mark.parametrize(
    "half, item, opening, limits",
    [
        pytest.param(ANATOMY_RU, "<li><strong>триггер-правило</strong>", "начинается так: <code>",
                     "не больше двух поисков и пяти разных документов на оба", id="ru"),
        pytest.param(ANATOMY_EN, "<li><strong>the trigger rule</strong>", "it begins: <code>",
                     "at most two searches and five distinct documents across both", id="en"),
    ],
)
def test_the_anatomy_quotes_the_trigger_rule_as_an_opening_and_names_its_limits(half, item, opening, limits):
    from engmem.install import TRIGGER_RULE

    start = half.index(item)
    text = _flat(half[start:half.index("</li>", start)])
    quote = html.unescape(text.partition(opening)[2].partition("</code>")[0])

    assert quote and TRIGGER_RULE.startswith(quote) and quote != TRIGGER_RULE
    assert limits in text and "<code>docs/guide.md</code>" in text


def test_the_spec_counts_the_daily_start_in_documents_not_reads():
    daily = SPEC.partition("**Daily mode** (the default)")[2].partition("### `/engmem.save`")[0]

    assert "up to five unique document IDs in all across both" in daily
    assert "found ones first, then their direct `related` ones" in daily
    assert "Several sections of one document still count once" in daily
    assert "no session id" in daily and "five reads" not in daily


def test_full_save_does_not_infer_a_store_without_workspace_resolution():
    text = _flat((TEMPLATES / "engmem.save.md").read_text(encoding="utf-8"))
    assert "Without a shell or if resolution fails, never write by hand" in text
    assert "Never infer a workspace from" in text
    assert "Without a shell: `$ENGMEM_HOME`" not in text


def test_workspace_guide_teaches_isolated_mcp_and_fallback_behavior():
    guide = _flat((ROOT / "docs" / "guide.md").read_text(encoding="utf-8"))
    for command in ("workspace create", "workspace bind", "workspace use --clear",
                    "workspace mcp", "mcp --workspace", "workspace unbind", "workspace remove"):
        assert f"engmem {command}" in guide


def test_capture_guide_describes_the_modes_and_the_publication_boundary():
    guide = _flat((ROOT / "docs" / "guide.md").read_text(encoding="utf-8"))
    for mode in ("manual", "suggest", "auto-checkpoint"):
        assert f"engmem capture set {mode}" in guide
    assert "engmem capture show" in guide
    assert "engmem capture event commit timer --note-stdin" in guide
    assert "never publishes a session document" in guide
    assert "task-complete" in guide


def test_decision_history_guide_shows_a_partial_replacement():
    guide = _flat((ROOT / "docs" / "guide.md").read_text(encoding="utf-8"))
    assert "engmem history beacon-retry" in guide
    assert "engmem history --document cache-warmup" in guide
    assert "not confirmed as current" in guide
    assert "superseded_by: beacon-backoff" in guide
    assert "id: beacon-backoff status: active" in guide
    assert "engmem doctor --integrity" in guide


def test_conflict_review_guide_explains_scope_and_confirmation():
    guide = _flat((ROOT / "docs" / "guide.md").read_text(encoding="utf-8"))
    assert "engmem conflicts --repo beacon-service" in guide
    assert "engmem conflicts --doc beacon-plan --limit 5" in guide
    assert "ask for confirmation before changing" in guide


def test_snapshot_guide_covers_search_signals_and_both_kinds_of_local_edits():
    from engmem.output import TRIM_MARKER

    guide = (ROOT / "docs" / "guide.md").read_text(encoding="utf-8")
    section = _flat(guide.split("### Repository snapshots", 1)[1].split("\n##", 1)[0])

    for signal in ("matched:", "snapshot:", "verification unavailable", "superseded by", TRIM_MARKER):
        assert signal in section
    assert {"staged", "unstaged"} <= set(re.findall(r"\w+", section.lower()))


def test_exact_search_guide_and_protocol_describe_the_same_opt_in():
    guide = _flat((ROOT / "docs" / "guide.md").read_text(encoding="utf-8"))
    assert 'engmem search "cache_key" --exact' in guide
    assert 'engmem search "cache eviction" --exact --role decisions' in guide
    assert '"exact": true' in guide
    contract = _flat((ROOT / "docs/design/contracts/mcp-server.md").read_text(encoding="utf-8"))
    assert "optional boolean `exact`" in contract


def test_search_alias_example_keeps_yaml_strings():
    import yaml

    guide = (ROOT / "docs" / "guide.md").read_text(encoding="utf-8")
    block = re.search(r"```yaml\n(aliases:\n.*?)\n```", guide, re.DOTALL)
    assert block
    aliases = yaml.safe_load(block.group(1))["aliases"]
    assert all(isinstance(alias, str) for alias in aliases)
    for alias in ("защита от повторной обработки", "DDP"):
        assert alias in aliases
        assert f'engmem search "{alias}"' in guide


def test_word_form_examples_explain_the_fallback_and_its_limits():
    guide = _flat((ROOT / "docs" / "guide.md").read_text(encoding="utf-8"))
    for query, source in (("повторная обработка", "повторной обработки"), ("retry", "retries")):
        assert f'engmem search "{query}"' in guide
        assert f"`{source}`" in guide
    assert "weak candidate: word forms" in guide
    assert "`--exact` disables this fallback" in guide


def test_readme_links_to_the_release_notes_for_the_package_version():
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    notes = f"docs/releases/{version}.md"
    assert f"[What’s new in {version}](https://github.com/AlejandroKolio/engmem/blob/main/{notes})" in readme
    assert (ROOT / notes).read_text(encoding="utf-8").startswith(f"# engmem {version} ")
