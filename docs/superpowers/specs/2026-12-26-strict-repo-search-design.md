# Strict repository scope for search

## A search across two services

`2701-old` links to `svc-alpha` and contains the decision “Settings v1.”
Its status is `superseded`. Its successor, `2702-new`, links only to
`svc-beta` and contains “BetaOnly.” Both records name the entity `Settings`.

Today `engmem search Settings --repo svc-alpha` ranks one document, then
resolves the successor against the whole store. The response includes
`2702-new`, its path and `svc-beta`. A Cold-start primer also exposes
“BetaOnly.” A Decision Log alone does not. A writable search can cite and
retain the successor in either case. Preserve this behavior by default.

With `engmem search Settings --repo svc-alpha --strict-repo`, show the scope
and preserve the warning that the decision is obsolete. This fixture produces
the following two lines in the response.

```text
scope: strict repo svc-alpha (1 linked document(s) searched; records linked to no repository are left out)
2701-old: superseded (successor unavailable)
```

The search stops at that edge. Even if the next link leads back to
`2703-current` in `svc-alpha`, it cannot reach that record through
`2702-new`. An independent match for `2703-current` remains eligible.

Strict scope limits which records one search presents and cites. It does
not edit an allowed document's text, rewrite its stored version, constrain
direct reads or isolate files. A shared document can mention another
service in its title, path or body. Use separate stores and OS permissions
for isolation.

## Request contract

- Add `--strict-repo` to CLI search. Require at least one `--repo NAME`.
  Preserve repeatable `--repo` and existing abbreviations such as `--st`
  for `--store`. Reject `--unscoped` and `--all-repos` with strict mode.
- Both `engmem_search` and `engmem_search_by_role` advertise an optional
  boolean `strict_repo` defaulting to false in both MCP modes. For example,
  `{"query":"Settings","repo":"svc-alpha","strict_repo":true}`.
  Accept `repo`, a nonempty `repos` array, or their union. Reject
  `unscoped: true` and `all_repos: true` in strict mode. Reject non-boolean
  values for the new field, including explicit null.
- Validate before loading, emitting results or recording a search. A blank
  name anywhere, an empty list, a malformed type or no selected name in
  strict mode produces CLI exit 2 or MCP Invalid params (-32602). Never
  drop an invalid name and retry. A valid name with no linked documents
  contributes zero matches. Preserve other names in that request.
- Use the existing case-insensitive, trimmed repository keys. Deduplicate
  names in input order. Rank the union once. Only an explicit readable
  `repos` link to at least one selected name qualifies. Treat missing,
  empty and unreadable links as outside the selection.
- Scope lasts one call. Use `scope: strict repo` or `scope: strict repos`
  even on a miss, within the current output budget. Omission or false
  preserves ordinary search output, warnings and recording behavior.

On the pre-feature server at 462c012, passing `strict_repo: true` to
`engmem_search` still returns the cross-repository successor. Clients
requiring strict scope must check the chosen tool's `tools/list` schema
before sending the query and refuse if the boolean is missing. Document
the response marker as confirmation. Never retry with a broader scope.

## One visibility rule per request

Build the rule from the validated scope and loaded records. Keep the
original documents and the MCP parse cache unchanged. Use the same rule
for ranking, link resolution, output and recording. Filtering rendered
strings would leave version copies and telemetry untouched. Filtering
only the lookup table would still print unresolved IDs from front matter.

1. **Ranking and links.** Keep the existing ranking corpus and scores in
   `scoring.py`. For strict searches, resolve every successor against the
   eligible records, including eligible drafts for status checks. Represent
   an unavailable edge without carrying its raw target into display or
   recording. Keep the visible prefix of a chain. A missing target and an
   excluded target yield the same marker. Preserve “no successor recorded”
   when no edge exists. Detect cycles among visible records and stop.
2. **Rendering.** In `output.py`, use the same resolution for each
   `related` edge and its existing successor lookup. Omit unavailable
   targets before applying the display limit or counting the remainder.
   Keep an allowed obsolete related ID marked superseded when its successor
   is unavailable. Keep independent allowed siblings. Only eligible hits
   may become a group representative or appear in an older-notes list.
   Preserve group identity and draft display rules. Suppress suggestions
   for unlinked drafts even when ordinary search would suggest them.
3. **Shared records.** Show an eligible document once. For a record linked
   to both services, show only `svc-alpha` in generated repository and
   snapshot fields when only alpha was requested. Show both when both are
   selected. Determine anchor ownership from the original record in
   `provenance.py` before selecting snapshot entries. Never turn an
   ambiguous legacy anchor or shared file list into evidence for alpha by
   dropping beta. Omit unattributed anchors and unrelated repository keys.
4. **Diagnostics.** Apply visibility in `commands.py` and `mcp_server.py`
   before printing loader diagnostics. Summarize empty entities only for
   eligible paths. CLI `--all-warnings` expands only eligible warnings.
   Use a generic diagnostic if a message for an eligible document also
   references an unavailable target.
   Preserve failure status and signal incomplete scans or unreadable files
   generically where ownership cannot be established. Never copy a hidden
   path or ID from an exception, duplicate warning or stray-file diagnostic.
   Keep detailed diagnostics for ordinary searches and other commands.
5. **Recording.** In `search_report.py`, derive displayed IDs, related
   paths, citations and retained versions from the same visible selection.
   Keep hidden IDs out of telemetry hits and surfaced lists. Record strict
   mode as `strict_repo: true` in the scope object only when enabled.
   Keep store-wide aggregate counts separate from the count searched.
   Preserve caller input such as query and session ID. Read-only MCP retains telemetry only.
   Never write a version of a hidden target for this search or remove a
   version retained by another request.

Apply the rule to exact and role searches without adding redirects to
role output. CLI semantic search already ranks active records in scope
and returns candidate IDs and scores. Use the same validated selection, scope
marker and diagnostics there. Keep its complete-scan requirement and
existing restrictions on combinations with other options.

## Verification before merging

- Recreate the two-service example with each heading in fresh stores for
  CLI, MCP and read-only MCP. Assert the superseded notice and absence of
  `2702-new`, `svc-beta`, `BetaOnly` and the beta path from result text,
  stderr, generated metadata and records. Inspect the versions directory
  before and after each call. Check a permitted citation as a positive
  control in writable mode. Repeat with exact matches. Separately verify
  the existing role projection with an active shared record.
- Exercise alpha → beta → alpha with and without an independent final hit,
  visible cycles, a missing target, no recorded successor, an allowed
  prefix ending at a hidden edge, drafts, groups and mixed related links.
  Include a hidden edge ahead of the visible display limit.
- Test one shared record under one and two selected names, mixed case,
  duplicates, unseen names, absent links, legacy anchors, explicit anchors
  and covered files. Check visible and hidden warnings together, expanded
  warnings, partial loads, semantic candidates and formatting budgets.
- Check every invalid combination before side effects. Inspect both tool
  schemas. Alternate strict, ordinary and differently scoped calls in
  the same MCP process. Compare ordinary output and records with the
  baseline, including `test_a_successor_outside_the_scope_shows_where_it_lives`
  and `test_ac_09_2_a_story_linked_to_two_repos_appears_once_with_both_links`.
- Update CLI help, the guide, ENGMEM-SPEC.md and the scoring, output and
  MCP contracts. Run the focused suites and full regression suite.
