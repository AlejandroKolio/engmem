# A2.2 Strict Repository Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Enforce one repository selection across a search's graph, generated metadata, diagnostics and recorded evidence.

**Architecture:** Keep the existing ranking corpus. Restrict link resolution before walking edges, pass the strict scope with the outcome, and share the eligible related IDs between output and version retention. Preserve original records for grouping, provenance, caches and version copies.

**Tech Stack:** Python 3.11+, dataclasses, pytest, engmem's existing Markdown fixtures and isolated filesystem tests.

---

## Boundary and verification

Read the [approved design](../specs/2026-12-26-strict-repo-search-design.md).
Start on `feat/strict-repo-search` in the isolated clone, with the locked
development environment active. Work in the repository root. This plan covers
the internal policy in A2.2. The public switches and transport wiring belong
to A2.3. Keep them unavailable until all internal checks pass. A2.4 covers
user documentation and acceptance. Do not merge an intermediate step.

| Files | Responsibility |
| --- | --- |
| `src/engmem/scoring.py` | Validate strict scopes, restrict graph targets and draft suggestions |
| `src/engmem/output.py` | Safe redirect text, related IDs, repository and snapshot display |
| `src/engmem/search_report.py` | Reuse the visible graph for citations and filter diagnostics before formatting |
| `src/engmem/telemetry.py` | Mark strict scope while retaining existing caps |
| `tests/test_strict_repo.py` | New tests with one fresh synthetic store per case |

- [x] Verify the baseline with the commands below. Expect a clean tree and
  passing tests. Stop on unrelated failures and record the failing node.

```bash
git status -sb
git merge-base --is-ancestor 647274a HEAD
python -m pytest -q tests/test_repo_scope.py tests/test_multi_repo_scope.py tests/test_search_report.py
```

For each task run its new test before production edits. A collection error,
missing dependency or broken fixture is not the expected failure. After each
green run check `git diff --check` and stage only the listed files.

### Task 1 · Close the successor graph at the selected repositories

**Files:** Create `tests/test_strict_repo.py`. Modify `src/engmem/scoring.py`
at `Scope`, `SearchOutcome`, `search`, `matching_drafts` and `_draft_candidate`.

- [x] Write the fixture and first graph test. The final alpha note deliberately
  lacks the query so crossing beta cannot be mistaken for an independent hit.

```python
import json
from dataclasses import replace
from unittest.mock import Mock

import pytest

from engmem import output, scoring, search_report
from engmem.provenance import Checkout
from engmem.spine import Problem, load_store
from support.docs import write_file
from test_repo_scope import ALPHA, BETA, _doc


def note(root, key, repo=ALPHA, *, status="active", successor="", word="Settings",
         heading="Decision Log", related=(), entities=None):
    sessions = root / "sessions"
    sessions.mkdir(exist_ok=True)
    text = _doc(
        key, f"## {heading}\n\n{word}.\n",
        repos=f"[{repo}]" if repo else None, status=status,
        entities=entities if entities is not None else f"[{word}]",
    )
    text = text.replace("superseded_by:", f"superseded_by: {successor}")
    text = text.replace("related: []", f"related: [{', '.join(related)}]")
    return write_file(sessions, key + ".md", text)


def strict(*names):
    return scoring.Scope(repos=names or (ALPHA,), strict_repo=True)


@pytest.mark.parametrize("exact", [False, True])
def test_stop_before_beta(tmp_path, exact):
    note(tmp_path, "2701-old", status="superseded", successor="2702-new")
    note(tmp_path, "2702-new", BETA, status="superseded", successor="2703-current")
    note(tmp_path, "2703-current", word="Other")
    docs = load_store(tmp_path / "sessions").docs
    result = scoring.search(docs, "Settings", strict(), exact=exact)
    redirect, = result.superseded_notes
    assert redirect.successor is None and not redirect.onward
    assert not result.hits and result.n_searched == 2
    assert result.strict_scope == strict()
    assert output.surfaced_ids(result) == ["2701-old"]
    ordinary = scoring.search(docs, "Settings", scoring.Scope(repos=(ALPHA,)), exact=exact)
    assert ordinary.superseded_notes[0].onward[0].id == "2703-current"
    assert ordinary.strict_scope is None
```

- [x] Run `python -m pytest -q tests/test_strict_repo.py -k stop_before_beta`.
  Expect an unexpected `strict_repo` keyword. Add these additional tests
  before changing production code.

```python
@pytest.mark.parametrize("mode", [{"unscoped": True}, {"all_repos": True}, {}])
def test_strict_requires_names(mode):
    with pytest.raises(ValueError):
        scoring.Scope(strict_repo=True, **mode)


def test_draft_links(tmp_path):
    note(tmp_path, "2711-alpha", status="draft")
    note(tmp_path, "2712-beta", BETA, status="draft")
    note(tmp_path, "2713-free", None, status="draft")
    docs = load_store(tmp_path / "sessions").docs
    assert {d.id for d in scoring.matching_drafts(docs, "Settings", strict())} == {"2711-alpha"}
    assert {d.id for d in scoring.matching_drafts(
        docs, "Settings", scoring.Scope(repos=(ALPHA,))
    )} == {"2711-alpha", "2713-free"}
```

- [x] Append `strict_repo: bool = False` after `Scope.all_repos`. Immediately
  after building `names` in `__post_init__`, insert the guard. Keep the
  existing blank-name and exactly-one-mode checks.

```python
if not isinstance(self.strict_repo, bool):
    raise TypeError("strict_repo must be a boolean")
if self.strict_repo and not names:
    raise ValueError("strict_repo requires a named repository")
```

- [x] Append `strict_scope: Scope | None = None` to `SearchOutcome`. Define
  this helper after `in_scope`. Keep drafts among link targets. The full
  list still goes into `_build_section_index` for cache retention.

```python
def link_documents(docs: list[Doc], scope: Scope | None) -> list[Doc]:
    if scope is None or not scope.strict_repo:
        return docs
    return [doc for doc in docs if in_scope(doc, scope)]
```

- [x] Replace the `_search_core` call in `search` with these lines. Leave
  the following assignments and word-form fallback in place.

```python
outcome = _search_core(corpus, link_documents(docs, scope), query, entries, exact=exact)
outcome.strict_scope = scope if scope is not None and scope.strict_repo else None
```

- [x] In `matching_drafts` use the same call for the private draft pass,
  without exporting its outcome. In `_draft_candidate` replace the existing
  repository check. Keep its status, exclusion and decisions-section guards.

```python
outcome = _search_core(corpus, link_documents(docs, scope), query, entries, exact=exact)
```

```python
if scope is not None and (scope.strict_repo or linked_repos(doc)) and not in_scope(doc, scope):
    return False
```

- [x] Run the following tests. Expect both new modes and ordinary draft and
  successor behavior to pass. Commit only after checking the diff.

```bash
python -m pytest -q tests/test_strict_repo.py tests/test_unsaved_drafts.py tests/test_supersession.py tests/test_repo_scope.py
git add src/engmem/scoring.py tests/test_strict_repo.py
git commit -m "feat: restrict successor traversal and draft suggestions in strict scopes"
```

### Task 2 · Distinguish an unavailable successor from an absent edge

**Files:** Modify `src/engmem/output.py` in `scope_line` and
`render_search_results`, and `tests/test_strict_repo.py`.

- [x] Add these cases. They inspect output as well as the resolved graph.

```python
@pytest.mark.parametrize("heading", ["Decision Log", "Cold-start primer"])
@pytest.mark.parametrize("exists", [False, True])
def test_unavailable(tmp_path, heading, exists):
    note(tmp_path, "2701-old", status="superseded", successor="2702-new")
    if exists:
        note(tmp_path, "2702-new", BETA, heading=heading, word="BetaOnly", entities="[Settings]")
    docs = load_store(tmp_path / "sessions").docs
    text = search_report.render_result(docs, "Settings", None, strict()).text
    assert text.startswith("scope: strict repo svc-alpha ")
    assert "2701-old: superseded (successor unavailable)" in text
    assert all(value not in text for value in ("2702-new", BETA, "BetaOnly"))


@pytest.mark.parametrize(("end", "marker"), [
    ("2701-old", "the chain loops back to 2701-old"),
    ("", "no successor recorded"),
    ("2709-missing", "successor unavailable"),
])
def test_visible_prefix(tmp_path, end, marker):
    note(tmp_path, "2701-old", status="superseded", successor="2704-mid")
    note(tmp_path, "2704-mid", status="superseded", successor=end, word="Other")
    docs = load_store(tmp_path / "sessions").docs
    text = search_report.render_result(docs, "Settings", None, strict()).text
    assert "2701-old: superseded by 2704-mid" in text
    assert marker in text and "2709-missing" not in text
```

- [x] Run `python -m pytest -q tests/test_strict_repo.py -k 'unavailable or visible_prefix'`.
  Expect the missing strict marker and a raw missing ID. The visible loop
  and no-edge controls should already pass.
- [x] In `scope_line` insert this after the singular/plural label assignment.

```python
if scope.strict_repo:
    label = "strict " + label
```

- [x] After the absent-edge guard and before escaping the raw ID, insert
  the unavailable branch. In the later chain-tail test add the second
  branch after the loop and absent-edge cases, before the final else.

```python
if note.successor is None and outcome.strict_scope is not None:
    blocks.append(f"{safe_id}: superseded (successor unavailable)")
    continue
```

```python
elif outcome.strict_scope is not None:
    tail = " (itself superseded, successor unavailable)"
```

- [x] Verify strict output and the ordinary missing-ID controls. Expect green.

```bash
python -m pytest -q tests/test_strict_repo.py tests/test_supersession.py tests/search/test_output.py
git add src/engmem/output.py tests/test_strict_repo.py
git commit -m "feat: preserve supersession without disclosing unavailable targets"
```

### Task 3 · Render and retain the same eligible related targets

**Files:** Modify `src/engmem/output.py` (`_related_line`, `_hit_block`,
`render_search_results`), `src/engmem/search_report.py` (`_related_paths_shown`,
`_shown_docs`), `src/engmem/telemetry.py` (`scope_row`) and `tests/test_strict_repo.py`.

- [x] Add a test with two unavailable edges before the three eligible ones.
  Exercise version retention on a fresh store, including a positive control.

```python
@pytest.mark.parametrize("writable", [True, False])
def test_related_versions(tmp_path, writable):
    links = ("2702-new", "2709-missing", "2704-mid", "2705-first", "2706-last")
    note(tmp_path, "2701-hit", related=links)
    note(tmp_path, "2702-new", BETA, word="BetaOnly")
    note(tmp_path, "2704-mid", status="superseded", successor="2702-new", word="Other")
    for key in links[-2:]:
        note(tmp_path, key, word="Other")
    loaded = load_store(tmp_path / "sessions")
    text = search_report.compose(
        tmp_path, loaded, [], [], "Settings", None, None, "mcp", strict(),
        retain_versions=writable, record_cost=writable, name_drafts=writable,
    )
    row = json.loads((tmp_path / "telemetry.jsonl").read_text(encoding="utf-8"))
    assert "2704-mid (superseded)" in text and "2706-last.md" in text
    assert "+2 more" not in text
    for value in ("2702-new", BETA, "BetaOnly", "2709-missing"):
        assert value not in text and value not in json.dumps(row)
    assert row["scope"] == {"repos": [ALPHA], "n_searched": 4, "strict_repo": True}
    versions = {p.parent.name for p in (tmp_path / "versions").glob("*/*.md")}
    assert versions == ({"2701-hit", "2705-first", "2706-last"} if writable else set())
    assert ("2706-last@" in text) == writable
    assert ("cite as" in text) == writable
    assert (tmp_path / "cost.jsonl").exists() == writable
```

- [x] Run `python -m pytest -q tests/test_strict_repo.py -k related_versions`.
  Expect the result to contain beta’s path and omit the last permitted link.
- [x] Import `link_documents` from scoring in both modules. In `output.py`
  add this helper and replace the start of `_related_line` through the loop
  header. Preserve its loop body, including ordinary missing targets.

```python
def related_ids(doc: Doc, by_id: dict[str, Doc], strict: bool) -> list[str]:
    if not strict:
        return doc.related
    return [key for key in doc.related if key in by_id]


def _related_line(doc: Doc, docs_by_id: dict[str, Doc], strict: bool = False) -> str:
    ids = related_ids(doc, docs_by_id, strict)
    if not ids:
        return ""
    parts = []
    for rid in ids[:RELATED_MAX]:
```

- [x] Replace the remainder count and the `docs_by_id` construction in
  `render_search_results` respectively.

```python
if len(ids) > RELATED_MAX:
    parts.append(f"+{len(ids) - RELATED_MAX} more")
```

```python
strict_scope = outcome.strict_scope
docs_by_id = {d.id: d for d in link_documents(docs, strict_scope)}
```

- [x] Append `strict_scope: Scope | None = None` to `_hit_block`. Replace
  the related-line assignment and both calls to `_hit_block` within the
  existing block appends.

```python
related = _related_line(doc, docs_by_id, strict_scope is not None)
```

```python
_hit_block(
    hit.doc, docs_by_id, header, _why_matched(hit), hit.section_hits, show_repos,
    checkout, hit.strength, strict_scope=strict_scope,
)
```

```python
_hit_block(
    current, docs_by_id, header, show_repos=show_repos, checkout=checkout,
    strict_scope=strict_scope,
)
```

- [x] Import `related_ids` from output in `search_report.py`. Add a final
  `strict: bool` argument to `_related_paths_shown`. Replace its loop header,
  the initial lookup in `_shown_docs` and the call inside its active branch.

```python
for related_id in related_ids(doc, by_id, strict)[:RELATED_MAX]:
```

```python
scope = rendered.outcome.strict_scope
by_id = {doc.id: doc for doc in link_documents(docs, scope)}
```

```python
ids += _related_paths_shown(doc, by_id, scope is not None)
```

- [x] In `telemetry.scope_row` replace the final return. Keep query, session,
  aggregate counts, name truncation and the ordinary row shape intact.

```python
fields = _repos_fields(scope.repos, n_searched)
if scope.strict_repo:
    fields["strict_repo"] = True
return fields
```

- [x] Verify cited paths, retained versions, read-only behavior and old
  telemetry dictionaries. Expect green.

```bash
python -m pytest -q tests/test_strict_repo.py tests/test_search_report.py tests/test_versioned_citations.py tests/test_multi_repo_scope.py tests/search/test_output.py
git add src/engmem/output.py src/engmem/search_report.py src/engmem/telemetry.py tests/test_strict_repo.py
git commit -m "feat: share strict link selection across output and recorded evidence"
```

### Task 4 · Project shared records after establishing provenance

**Files:** Modify `src/engmem/output.py` (`_repos_line`, `_snapshot_line`,
both hit blocks and the role renderer) and `tests/test_strict_repo.py`.
Use `src/engmem/provenance.py` unchanged for attribution and file ownership.

- [x] Add a test for a mismatched checkout whose own name is outside the
  scope. Exercise the same loaded objects in strict and ordinary calls.

```python
@pytest.mark.parametrize("role", [None, "decisions"])
def test_shared_snapshot(tmp_path, role):
    note(tmp_path, "2707-shared", f"{ALPHA}, {BETA}")
    original, = load_store(tmp_path / "sessions").docs
    doc = replace(original, verified_at={ALPHA: "a" * 40, BETA: "b" * 40})
    checkout = Mock()
    checkout.lookup.return_value = Checkout(name=BETA, head="b" * 40, path="/work/svc-beta")
    text = search_report.render_result([doc], "Settings", role, strict(), checkout).text
    assert text.count("### 2707-shared") == 1
    assert "repos: svc-alpha\n" in text and "snapshot: svc-alpha" in text
    assert BETA not in text and "bbbbbbb" not in text
    both = strict(ALPHA, ALPHA.upper(), " svc-beta ")
    for scope in (both, scoring.Scope(repos=(ALPHA,))):
        ordinary = search_report.render_result([doc], "Settings", role, scope, checkout)
        assert "repos: svc-alpha, svc-beta" in ordinary.text
        assert ordinary.text.count("### 2707-shared") == 1
    assert doc.repos == [ALPHA, BETA]
    assert doc.verified_at == {ALPHA: "a" * 40, BETA: "b" * 40}


def test_original_ownership(tmp_path):
    note(tmp_path, "2707-shared", f"{ALPHA}, {BETA}")
    original, = load_store(tmp_path / "sessions").docs
    legacy = replace(original, verified_at_commit="c" * 40)
    text = search_report.render_result([legacy], "Settings", None, strict()).text
    assert "ccccccc" not in text and BETA not in text
    shared = replace(original, verified_at={ALPHA: "a" * 40}, covers_files=["private.py"])
    checkout = Mock()
    checkout.lookup.return_value = Checkout(name=ALPHA, head="d" * 40)
    text = search_report.render_result([shared], "Settings", None, strict(), checkout).text
    assert "covered files not checked" in text and "private.py" not in text
    checkout.covered.assert_not_called()
```

- [x] Run `python -m pytest -q tests/test_strict_repo.py -k 'shared_snapshot or original_ownership'`.
  Expect both repository names or the unattributed anchor to appear.
- [x] Import `replace` beside `dataclass` in output. Append
  `strict_scope: Scope | None = None` to `_repos_line`, `_snapshot_line` and
  `_role_hit_block`. Filter names in `_repos_line` immediately after
  `names = linked_repos(doc)`.

```python
if strict_scope is not None:
    names = [name for name in names if repo_key(name) in strict_scope.repo_keys]
```

- [x] In `_snapshot_line` keep `snapshots(doc, checkout)` on the original
  record. Insert this at the start of the loop, before grouping. Generic
  unknown reasons prevent a Git error or mismatched checkout from naming
  an unselected path. Keep the existing covered-file ambiguity decision.

```python
if strict_scope is not None:
    if repo_key(snapshot.repo) not in strict_scope.repo_keys:
        continue
    if snapshot.state is SnapshotState.UNKNOWN:
        anchor = snapshot.anchor if snapshot.anchor and is_commit_id(snapshot.anchor) else None
        snapshot = replace(snapshot, anchor=anchor, reason="verification unavailable")
    if snapshot.covered and snapshot.covered.state is CoveredState.UNKNOWN:
        snapshot = replace(snapshot, covered=replace(snapshot.covered, reason="verification unavailable"))
```

- [x] Change the two calls in each block and pass the scope to the role
  block in `render_role_search_results`. Keep the original grouping key
  in `_subject` so projecting two different link sets cannot merge them.

```python
if show_repos:
    lines.append(_repos_line(doc, strict_scope))
snapshot = _snapshot_line(doc, checkout, strict_scope)
```

```python
if show_repos:
    lines.append(_repos_line(role_hit.doc, strict_scope))
snapshot = _snapshot_line(role_hit.doc, checkout, strict_scope)
```

```python
blocks = [lead] + [
    _role_hit_block(rh, role, show_repos, checkout, outcome.strict_scope)
    for rh in kept
]
```

- [x] Verify old snapshot text, including precise reasons in ordinary mode.
  Expect green.

```bash
python -m pytest -q tests/test_strict_repo.py tests/test_snapshot.py tests/search/test_output.py tests/test_repo_scope.py
git add src/engmem/output.py tests/test_strict_repo.py
git commit -m "feat: show only selected repository metadata after anchor attribution"
```

### Task 5 · Prepare diagnostics before either transport can print them

**Files:** Modify `src/engmem/search_report.py` near `warning_messages`
and `tests/test_strict_repo.py`. Keep the original loader result for
non-search consumers. A2.3 will call these helpers before emitting stderr.

- [x] Add mixed warnings, an unreadable path and an untrusted message on
  a permitted document. Verify both summary and detailed forms.

```python
def test_diagnostics(tmp_path):
    allowed = note(tmp_path, "2710-first", entities="[]")
    note(tmp_path, "2711-second", entities="[]")
    note(tmp_path, "2702-new", BETA, entities="[]")
    (tmp_path / "sessions" / "2708-broken.md").mkdir()
    loaded = load_store(tmp_path / "sessions")
    loaded.warnings.append(Problem(allowed, "invalid reference 2702-new.md"))
    visible = search_report.search_diagnostics(loaded, strict())
    assert len(visible.errors) == len(loaded.errors) == 1
    assert visible.docs is loaded.docs
    for channel in ("cli", "mcp", None):
        messages = list(search_report.warning_messages(visible.warnings, channel))
        text = "\n".join(messages + [e.message for e in visible.errors])
        assert "2702-new" not in text and "2708-broken" not in text
        assert "2710-first.md" in text
        assert "document warning" in text
        if channel is None:
            assert "2711-second.md" in text
        else:
            assert "in 2 files" in text
    assert search_report.search_diagnostics(loaded, None) is loaded
    assert "2702-new" in loaded.warnings[-1].message


def test_scan_failure(tmp_path):
    issue = Problem(tmp_path, "cannot list 2702-new")
    loaded = search_report.LoadResult(errors=[issue], scan_error=issue)
    visible = search_report.search_diagnostics(loaded, strict())
    assert visible.scan_error is not None
    assert "2702-new" not in visible.scan_error.message
    assert search_report.stray_errors([issue.message], strict()) == ["incomplete stray file scan"]
    assert search_report.stray_errors([issue.message], None) == [issue.message]
```

- [x] Run `python -m pytest -q tests/test_strict_repo.py -k 'diagnostics or scan_failure'`.
  Expect the missing `search_diagnostics` attribute.
- [x] Import `replace` beside `dataclass` in search_report. Use accepted
  document paths to select warnings. Only the typed empty-entities warning
  has a known payload here. Rebuild that line, keeping its category.
  Give other eligible warnings a safe basename and a generic message.
  Preserve the number of failures and the scan flag. Never print the
  original exception or rejected filename in strict mode.

```python
def search_diagnostics(loaded: LoadResult, scope: Scope | None) -> LoadResult:
    if scope is None or not scope.strict_repo:
        return loaded
    paths = {d.path for d in link_documents(loaded.docs, scope)}
    warnings = []
    for problem in loaded.warnings:
        if problem.path not in paths:
            continue
        name = _escape_controls(problem.path.name)
        detail = "entities is empty" if problem.category == "empty_entities" else "document warning"
        warnings.append(replace(problem, message=f"{name}: {detail}"))
    errors = [replace(p, message="incomplete document load") for p in loaded.errors]
    scan = loaded.scan_error
    if scan is not None:
        scan = replace(scan, message="could not list sessions, document count unknown")
    return replace(loaded, warnings=warnings, errors=errors, scan_error=scan)


def stray_errors(errors: list[str], scope: Scope | None) -> list[str]:
    if scope is not None and scope.strict_repo and errors:
        return ["incomplete stray file scan"]
    return errors
```

- [x] Verify ordinary A1 warning counts and strict filtering. Expect green.

```bash
python -m pytest -q tests/test_strict_repo.py tests/test_search_warnings.py tests/test_stray_docs.py tests/test_search_report.py
git add src/engmem/search_report.py tests/test_strict_repo.py
git commit -m "feat: prepare scoped diagnostics without exposing hidden paths"
```

### Task 6 · Check independent hits, grouping and stored evidence

**Files:** Modify `tests/test_strict_repo.py` only. These are regression
controls for the preceding tasks. Investigate unexpected failures before
adding another production change.

- [x] Add the two controls below. Equal titles and entities with different
  original repository sets must remain separate after metadata projection.

```python
def test_independent_return_and_existing_copy(tmp_path):
    note(tmp_path, "2701-old", status="superseded", successor="2702-new")
    note(tmp_path, "2702-new", BETA, status="superseded", successor="2703-current")
    note(tmp_path, "2703-current")
    hidden = tmp_path / "versions" / "2702-new"
    hidden.mkdir(parents=True)
    prior = write_file(hidden, "existing.md", "previous search")
    loaded = load_store(tmp_path / "sessions")
    text = search_report.compose(tmp_path, loaded, [], [], "Settings", None, None, "cli", strict())
    assert "2701-old: superseded (successor unavailable)" in text
    assert "### 2703-current (score:" in text and "2703-current@" in text
    assert "2702-new" not in text and BETA not in text
    assert list(hidden.iterdir()) == [prior] and prior.read_bytes() == b"previous search"
    row = json.loads((tmp_path / "telemetry.jsonl").read_text(encoding="utf-8"))
    assert set(row["surfaced"]) == {"2701-old", "2703-current"}


def test_groups_and_unknown_names(tmp_path):
    note(tmp_path, "2710-local")
    note(tmp_path, "2711-both", f"{ALPHA}, {BETA}")
    note(tmp_path, "2712-other", BETA)
    docs = [replace(d, title="Settings") for d in load_store(tmp_path / "sessions").docs]
    before = [(d.id, list(d.repos or [])) for d in docs]
    result = search_report.render_result(docs, "Settings", None, strict(ALPHA, "unseen"))
    assert result.n_searched == 2 and result.text.startswith("scope: strict repos ")
    assert "### 2710-local" in result.text and "### 2711-both" in result.text
    assert "2712-other" not in result.text and BETA not in result.text
    miss = search_report.render_result(docs, "Settings", None, strict("unseen"))
    assert miss.n_searched == 0 and "none found" in miss.text
    assert [(d.id, d.repos) for d in docs] == before
```

- [x] Run the internal suite and compatibility checks. Expect zero failures.
  Compare the scoped tests against the baseline. Inspect changed paths to
  confirm that no public argument has been enabled yet.

```bash
python -m pytest -q tests/test_strict_repo.py tests/test_repo_scope.py tests/test_multi_repo_scope.py tests/test_search_report.py tests/test_supersession.py tests/test_snapshot.py tests/test_search_warnings.py tests/test_semantic.py tests/test_versioned_citations.py tests/search/test_output.py
git diff --check 647274a
git diff --name-only 647274a
git add tests/test_strict_repo.py
git commit -m "test: verify strict search preserves independent hits and original group identity"
git status -sb
```

## A2.2 verification

The six implementation steps finished at `d38793c`. On macOS, 4,807 tests
passed on Python 3.11 and two Windows-only cases were skipped. The focused
suite passed all 594 cases on Python 3.11, 3.12 and 3.13. The internal
checks include 22 new cases. Public CLI and MCP options remain pending.

## Next checkpoints after reviewing A2.2

The internal helpers alone do not enable strict search. Keep the approved
interface and acceptance criteria attached to these follow-up steps.

| Stage | Required checks before advancing |
| --- | --- |
| A2.3 · CLI | In `src/engmem/cli.py` and `src/engmem/commands.py`, preserve `--st`, validate named scopes before load, reject invalid requests with exit 2 and no writes. Call `search_diagnostics` before stderr and pass its result to `compose`. In strict mode omit stray basenames and use `stray_errors` before printing. Verify exact, role, `--all-warnings`, semantic IDs and incomplete-scan refusal in `src/engmem/semantic.py`. |
| A2.3 · MCP | In `src/engmem/mcp_tools.py` and `src/engmem/mcp_server.py`, advertise the boolean on both tools, validate before loading and return -32602 for malformed or incompatible scopes. Apply the same diagnostics before stderr and composition, including the stray scan exception. Alternate strict and ordinary calls in one process. Check both channels, both headings, fresh stores, read-only telemetry, absent versions and preserved old versions. |
| A2.4 · Compatibility | Keep ordinary output, diagnostics and recorded evidence stable. Run `python -m pytest -q`. Update `ENGMEM-SPEC.md`, `docs/guide.md`, `docs/design/contracts/scoring.md`, `docs/design/contracts/output.md` and `docs/design/contracts/mcp-server.md`. Cover old-server schema checks, output budgets, direct reads, unchanged document content and the limits of repository filtering. |
