# A3 · Local checks for new sensitive input

## Goal and scope

A developer may paste a credential into a session or use it in a query.
Check newly supplied text locally, before its first persistent copy, on
both CLI and MCP. Keep search and reading available. A3.1 observed that
a refused draft can already have reached a flushed temporary file, and
that even the search-only MCP bridge writes telemetry.

We chose to check new input. Scanning prior notes on every read would
change retrieval of the existing corpus. Rewriting a suspected value
would silently change a decision, a version or a query. Preserve the
original bytes for accepted input. Do not upload, log, hash for later
comparison or save suspected values. No override or new dependency.

## Detection policy

Use one deterministic checker in the Python package. Scan complete fields
before clipping or serialization. Report a fixed category, a developer-
supplied field label and a one-based line where applicable. A finding
contains no matched text, excerpts, path, digest or exception detail.
Return one actionable finding per call. Check one field at a time. Use
bounded patterns with predictable cost on long near misses.

Cover these families with synthetic examples.

- Opening PEM private key markers, including RSA, EC and OpenSSH.
- Recognizable prefixed tokens including GitHub personal access tokens,
  Slack bot tokens and AWS access key IDs. Match plausible lengths.
- Bearer credentials, URI passwords in user information, and literal
  assignments to password, secret, token and API key fields including
  common environment variable names, quoted JSON, YAML and dotenv forms.
- Ignore empty assignments, obvious template references such as
  `${NAME}`, `<placeholder>`, redactions and masked values for contextual
  rules. Standalone UUIDs, hashes, version IDs, ordinary prose and public
  key headers are negative controls. A credential in a code block still
  counts. Tests define the supported syntax and false-positive boundary.

Use no general entropy rule or personal data classification. The policy
is heuristic. Unsupported syntax, split or encoded values and unfamiliar
formats may pass. A realistic fake example can be refused. Provide an
explicit way to correct it with a placeholder.

## Actions

| Operation | Input | On a finding or checker failure |
| --- | --- | --- |
| draft create and complete, including both MCP counterparts | Proposed document, ID and supplied version | Refuse before staging or locking. Never return the old document on this refusal. |
| checkpoint and automatic capture of a note | User task ID and normalized stdin | Refuse before the checkpoint write lock and publication. Keep the existing revision. Respect manual and suggest modes. |
| feedback and baseline, both transports | New text, including decision, source, call ID and supplied identifiers | Refuse before the log append. Preserve assessment and attribution checks on clean input. |
| CLI and MCP search including role, exact, strict and read-only | Full query, session and requested repository names | Run locally with the same scope. Skip both telemetry and cost. Hide sensitive scope labels. Include a safe warning. |
| CLI semantic search | Query and selected names | Same warning and scope rule. Keep the existing absence of delivery logs. |
| read, both transports | Session and requested reference | Preserve local read semantics. Skip cost. Avoid echoing a sensitive reference in diagnostics. |

Use the normal write refusal channels, CLI exit 2 or an MCP tool error.
Malformed protocol requests retain protocol validation. A scanner exception
must produce a generic safe finding. Never include a refused value in
stdout, stderr or a tool error. Suppress stale-version replay when the
new input is refused. A clean stale write still returns the current text
under the existing contract. No automatic masking or retry. Agent save
instructions must not advise printing the rejected payload or writing it
by hand to bypass a refusal.

## Boundaries and acceptance

Keep normal search ranking, exclusions, caching of existing records and
version retention. No blanket disk isolation is implied. Old documents
may themselves contain the same text. Existing content copied by read,
backfill, supersession, export or caches, Git metadata in checkpoints,
client-side transcripts and shell history, setup paths, file imports
outside these commands and manual edits are outside this first policy.
No mass inspection or cleanup. Configuration and transport metadata
are outside scope. Gate newly supplied note data without rechecking
stored checkpoints on resume. Preserve existing locks and version checks.

Use isolated temporary stores with invented markers. Observe the first
write as well as final contents. Exercise refused and corrected attempts,
stale updates and concurrent changes, error streams, protocol replies,
unavailable checks and both MCP modes. Compare unflagged output, logs
and versions with 2c7da49. Run focused and full regressions. Document
any intentionally unprotected copies and changes to attribution.
