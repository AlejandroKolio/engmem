# Contract: `engmem mcp` stdio server

Source: `src/engmem/mcp_server.py` (transport, dispatch, search and the non-document tools),
`mcp_tools.py` (each tool's name, description and input schema) and `mcp_documents.py` (the
tools that write a session document). Author-approved addition beyond `ENGMEM-SPEC.md` §9
(see §5 `engmem mcp`): Claude Desktop cannot run shell commands, so the CLI alone is
unreachable from it. Codex launches the same server from `config.toml`; ChatGPT reaches it
through OpenAI's `tunnel-client`, which spawns this stdio process and carries the frames
itself.

stdio is the only transport, and that is decided, not deferred (2026-10-04). ChatGPT calls only
servers it can reach, and the alternative to the tunnel was an HTTP transport here, exposed
through ngrok or similar: a listening socket in a tool whose contract is "no server, no
network calls" (`tests/test_no_network.py`), with the write tools open to whoever holds the
URL. The tunnel keeps both outside engmem.

## Sensitive input

Protocol validation still applies. On valid calls, the CLI and server share
the [same field checks](../../privacy.md#sensitive-input). A finding or unavailable
check returns `isError` on a draft, supersession, feedback or baseline write.
The refusal omits the value and takes precedence over stale-version replay.
A clean stale call can still return current document text. Supersession checks
the two supplied IDs and expected version, leaving stored content unscanned.

Both search tools in either server mode and `engmem_read` on the full server
follow the [retrieval exceptions](output.md#sensitive-input). A warning in the
tool text replaces logging for that call. The warning alone never sets `isError`.
A later clean request logs normally in the same server.

## `--read-only`: a server someone else can reach

A ChatGPT plan without Secure MCP Tunnel can only reach the server through a public bridge
(`supergateway` plus `ngrok` or `cloudflared`), and ChatGPT's developer mode connects such a URL
without authentication. Whoever learns the URL then holds every tool. `--read-only` limits the
damage of that leak to reading: `tools/list` returns the two search tools only, and a call to a
write tool is the `-32602 unknown tool` every unlisted name gets, with `--read-only` named in the
message so a caller can tell the cause. Both `tools/list` and `tools/call` allow only
`_SEARCH_TOOL_NAMES`. A new tool stays unreachable here until added to that list.

A URL holder can still read document excerpts and grow `telemetry.jsonl` with
searches that pass the input check. A read-only search keeps no
copy under `versions/` and prints no `cite as` line, because a client behind a bridge cannot save
a Reuse Log. For the same reason it records no delivery in `cost.jsonl` and offers neither
`engmem_read` nor `engmem_record_baseline`. A logged read-only search attributed to a session
can increase its `search count gap` in `engmem cost summary`. A missing telemetry row on
another search can mask that difference (US-16, `contracts/output.md`, "Observed cost").
Offering
`engmem_read` there would hand a URL holder every published document whole, not the excerpts a
search shows. `serve` binds `read_only=True` on `_handle_tools_call`, which reaches
`search_report.compose` as `retain_versions=False, record_cost=False, name_drafts=False`
(`contracts/gate1.md`, "Versioned citations"). The last keeps the `unsaved drafts also match`
line off a read-only result (owner decision, 2026-10-12): it would name draft ids to a URL
holder, who before saw only the `drafts: N` count, and point to an `engmem_read` this server
does not offer. It also leaves a draft's path out of a `related:` line, and the server's stderr
names no draft it has read (`contracts/output.md`). `prompts/list` returns only the search-only `engmem` prompt. Requests for save
prompts return `-32602` before any publication workflow starts. A
bridge stays a test setup. The tunnel is the supported way to limit who reads a store, and that
limit is OpenAI's, not engmem's.

`--read-only` is not privacy (US-19, AC-19.4). Behind a public bridge, whoever holds the URL
still reads documents, titles and search snippets through the two search tools. Install and
doctor call such a bridge not protected (`contracts/install.md`, "ChatGPT: which bridge, and what
it protects"). Who may read is decided only by the bridge's own authorization, and the one
supported bridge is OpenAI's Secure MCP Tunnel (owner decision D1, 2026-10-10).

Since 0.7.0 the printed tunnel command includes `--read-only`. The server does not switch to
it on its own. Who the tunnel lets in is decided by OpenAI, and engmem does not verify it; the
owner checks it with `docs/remote-access.md`. The flag does not change who reads: every client
the tunnel admits still searches the store. It withholds the write tools until the owner has
decided that those clients may save. To enable them the owner removes `--read-only` from
`--mcp-command`. The acceptance procedure for AC-19.2 keeps the flag. The server cannot
tell whether it was spawned by `tunnel-client` or by a public bridge, since both speak stdio to
it, so no behaviour here keys on the bridge.

## Live runtime identity

On the full server, `engmem_runtime_info` takes exactly one argument, `nonce`,
matching `[A-Za-z0-9_][A-Za-z0-9_-]{0,63}` in full. Malformed arguments return -32602 without
echoing the input. The one text item contains a JSON object with `nonce`,
`version`, `build` and `store_key`. The version comes from the running package.
Each invocation of `serve` captures the build before reading the first frame.
An upgrade on disk therefore cannot relabel a running server. This fingerprint
describes the package files at startup. It cannot attest to the process memory.

The store key fingerprints the resolved root path, as in `engmem capture show`.
An unavailable build is JSON null. No document scan, telemetry, delivery record,
write probe or client path is needed. The public `--read-only` allowlist excludes
this diagnostic.

## Store binding and document writes

Before reading the first frame, `serve` records the resolved root and its device
and inode. Both server modes check the path and directory identity on every tool
call, including searches and runtime checks. A moved, redirected or inaccessible
root returns `isError` before the handler can read notes or log the request.
Check the destination and restart the server. An initially absent root can still
report its key. The first call that finds the directory at that same resolved
path pins its identity. This check covers changes between calls. It cannot
exclude a concurrent filesystem change during an operation.

`engmem_create_draft`, `engmem_complete_draft` and `engmem_mark_superseded` accept
`expected_store_key` as a string. Send the original task key on every call.
A non-string including null is invalid params. A different or blank string
returns `isError` before document access, including stale-version replies.
A matching key leaves all ID, status, version and input checks in force.

For compatibility the schemas allow omission. The server checks its local
routing configuration on each omission. A nonempty registry must contain
exactly one workspace pointing to the pinned store. The registry and the saved
choice pass the same validation as in the CLI, so an invalid field, version, name,
path or fallback requires a key, as does a redirected project root or a missing or
redirected `sessions` directory. Without workspaces the effective environment, saved or
default store must match, except that an absent unconfigured default leaves a
server started with an explicit nonblank `--store` as the only store. A server that
chose its store from a workspace, `--workspace NAME`, the environment or the saved choice
gets no such exception, so removing that setting while it runs requires a key.
A match compares the directory the operating system reaches through the configured
path with the pinned one, not only the normalized path. An environment, saved or
default path with a missing or inaccessible component therefore requires a key, even
if normalizing `..` would name the pinned store. If neither path exists yet, the write
reports the store as not found.
A default that is not a directory, cannot be inspected or sits behind a dangling link
is unavailable, not absent, and requires a key. Unreadable routing settings require a
key. Each call checks again, so a repaired configuration needs no restart.
This check reads settings only to establish compatibility. It never selects
another store or imports the CLI failure reporter into the stdio server.
The server cannot inspect a separate shell's configuration or retract text
already sent. The [prompt check](prompt-templates.md#checking-the-store-before-sending-text)
must happen on the client first.

## Tool descriptions: instructions, not reasons

A client that loads tools eagerly sends the whole `tools/list` result in every turn of every
session, not only during `/engmem`. Before this rule the `tools/list` result was 16,087 bytes
as JSON (`json.dumps(tools_list())`, without the JSON-RPC envelope). The cut in #80 brought it
to 9,628 bytes.

**The cap is the size after the cut plus a 400-byte margin.**
`tests/mcp/test_tool_descriptions.py` caps the result at 10,028 bytes
(`TOOLS_LIST_BYTES_AFTER_CUT` plus `CORRECTION_MARGIN_BYTES`), and the test's name states the
rule. A correction may spend the margin. Once it is spent, a new sentence has to be paid for by
a cut somewhere else, and the cap is never raised to fit one. #80 capped the result at 60 % of
16,087, which is 9,652 bytes and left 24 bytes of room, so a one-word correction would already
fail the test. The owner asked for this policy to be decided with the rest of these questions.
These were the other two options:

- Keep the ratchet. It blocks even a needed correction, so the cap would get raised every time
  one comes along, and a cap that is raised with every change stops holding anything.
- Give each tool its own budget. That means one number for each of the
  descriptions, and a correction in one tool could not use room another tool no longer needs.
  The total is what a client pays every turn, so the total is what is capped.

400 bytes is about four sentences of the size the descriptions use, 4 % of the total. That is
enough for a real correction and too little for the reasons to come back.

The first corrections spent 103 bytes of it, bringing the result to 9,731 bytes. `engmem_search`
is called "before you plan a change to a codebase or system", not before "a non-trivial task",
and `engmem_create_draft` is "only for engineering work on a codebase or system".
`engmem_complete_draft` states its Reuse Log refusals "for a draft not in `daily` mode", since a
daily completion makes none ("Daily sessions skip both tiers", below). The owner
narrowed engmem's triggers to engineering work. Most abandoned drafts came over MCP, from Claude
Desktop and Codex, where no client hook and no installed trigger rule reach, so the
descriptions are where an MCP-only client learns the limit. The same test checks all three phrases.

Each description keeps what a model needs to call the tool correctly: what the tool does, when
to use it, what each argument means, the refusals to expect, and what the result contains. The
same test keeps a checklist of these phrases for each tool. A reason gets one sentence at most,
and the longer reasons stay in this contract. The schema part (names, types, `required`, enums,
`minItems`) is compared with `tests/fixtures/mcp-tool-schemas.json`, because clients and saved
prompts call these names. Both search schemas include `strict_repo` within the
same 10,028-byte cap. The [client check](#strict-repository-search) uses the
chosen tool's schema.

Both search descriptions share the same two-search budget as the installed
trigger and start templates. The agent may rephrase once in the project's
language when the first ordinary search succeeds without a useful result.
Keep identifiers, the tool, store, scope, role and session attribution fixed.
Only the query changes. Skip expansion on errors and exact searches. The
agent judges relevance and makes the extra call. The server runs one search
per call and does not send terms to a translation service.

`engmem_read` states the load rule of the start templates: at most five unique ids across both
searches, hits before their `related` documents, at depth 1. It says the limit is the agent's,
because the server applies no quota of unique ids and serves a sixth one. A logged read, the sixth
included, still counts toward observed cost. The search descriptions leave it
out: a `--read-only` connection offers only those, and it cannot load a document.

The write tools keep their refusal rules and the Reuse Log shape, although the save templates
state them too. A prompt is optional for a client, so a model can call a tool with no template
in its context. Without the rules in the description, that model learns them only from a
refusal.

Reasons that the descriptions no longer give:

- `engmem_search_by_role` is a separate tool because a keyword search misses role questions.
  The sections that answer "what did we reject" discuss different subjects and share only
  their role in the document.
- `engmem_complete_draft` changes only a draft, so a confused or repeated call cannot destroy a
  finished document.
- A Reuse Log list or a different column order is not counted because the count reads cells by
  position ("`engmem_complete_draft`: Reuse Log rows — refuse, then warn", below).
- What reads the feedback and cost logs is in `contracts/gate1.md` ("Usefulness feedback") and
  `contracts/output.md` ("Observed cost"), not in the tool descriptions.

## One process, many calls: the store is kept, never trusted

After validating the arguments, each search loads the store through
`_load_store_for_tool`, which passes the process's
`_KEPT_DOCS`: a document whose file reads exactly as on the last call is not parsed again, and
its section entries are not rebuilt. Every file is still read on every call, so each answer is
the one a fresh server would give (`contracts/cache.md`, "Kept between searches").
Both search tools summarize [repeated warnings about empty `entities`](output.md#search-load-warnings)
per call on server stderr. Ordinary searches count warnings across the store.
Strict searches filter warnings to eligible paths before counting and use generic
messages for other warnings and load failures. CLI `--all-warnings` expands the
same selection when run against the same store and scope.

## Transport and the stdout-purity rule

Newline-delimited JSON-RPC 2.0 on stdio. `serve()` is the only writer of `stdout`, through
`_write`, whose `json.dumps` keeps a multi-line tool result on one line. `stdout` carries the
protocol and nothing else; diagnostics go to `sys.stderr`. This is the opposite of the CLI,
where `runtime.fail` writes to both streams — a dual-stream write on this path corrupts the
frame stream.

Both directions are UTF-8. Outbound needs nothing: `json.dumps` defaults to
`ensure_ascii=True`, so every frame is ASCII whatever encoding `stdout` has. Inbound is pinned
by `_use_utf8_transport` (`utf-8`/`surrogateescape`) because `sys.stdin`'s error handler
depends on the host locale, and under `strict` one undecodable byte raised out of the read
loop and ended the session for every request still coming. Under `surrogateescape` the byte
becomes a surrogate the envelope check below refuses by name, identically on every host.

## Protocol-level fault vs. tool-level failure

All nine tools reject unknown argument keys with `-32602` before dispatch.
The message names the first unknown key and omits its value. Clients must
send only properties advertised by the selected tool.

A malformed request — missing or wrong-typed required field, unknown method or tool, wrong
`jsonrpc` — is a JSON-RPC error (`_ProtocolError`, codes per the 2.0 spec). A request that
conforms to its schema but fails at runtime — a missing store, a write tool's refusal — is a
tool result with `isError: true` (`_ToolError`). Conflating them either shows a normal "store
not found" as a protocol fault the client cannot render, or coerces a malformed request (a
non-string `session_id`) into something that looks like it worked.

One runtime fault is deliberately a `-32603` and not a tool result: an `OSError` out of
`staging.stage`, `staging.commit` or `staging.commit_new` (full disk, revoked permission). The
document's state is known — `os.replace` is the atomic last statement of `commit`, and
`commit_new` publishes in one `os.link` or `os.replace`, so the target is untouched — but `isError` is for what the model can restate and retry, and a host fault would invite a
retry that cannot succeed. The one `OSError` that is a tool result is `commit_new`'s
`FileExistsError`: the id is taken, which the model can act on by choosing another. The
boundary is otherwise `stage`/`commit`/`commit_new` only: an `OSError` re-parsing the
staged file is a tool result. Either way the staged file is discarded; `discard` is
best-effort, so what actually keeps a leftover out of the store is its `.tmp` suffix —
`load_store` and `stray_documents` select on `.md`.

## Envelope checks before any handler runs

- **An unpaired surrogate anywhere in the message** (`_has_unpaired_surrogate`) is `-32600`
  with a null `id`. `\ud800` is valid JSON syntax and `json.loads` accepts it, but the `str`
  cannot be encoded as UTF-8, and each consumer downstream fails differently: `content.encode`
  in a write tool raises into a `-32603`, `json.dumps` echoes the escape into a frame a strict
  client rejects. One check on the whole decoded message covers `id`, `method`, every argument
  and every key, so a field added later cannot miss it. The `id` is null because the `id` may
  be the offending string. The walk is iterative: the decoder accepted this nesting depth, and
  a recursive walk could raise `RecursionError` where it did not. A valid surrogate *pair* is
  one astral code point and passes.
- **A non-conforming `id`** is `-32600` with a null `id`. Booleans are excluded by name:
  `isinstance(True, int)` holds, so a plain `(str, int, float)` check would echo `id: true`
  back.

An id-less message whose method is not in `_NOTIFICATION_METHODS` is unanswerable, so its
handler is skipped rather than doing work whose result is discarded. `_dispatch`'s `except
Exception` is the last-resort guard: one handler bug reports `-32603` instead of killing the
loop for every request still coming.

## `session_id`: optional to the schema, asked for in every wording

`session_id` is the only field joining a retrieval to the session document that later cites
it (`contracts/gate1.md`); a row without one is invisible to the Gate 1 analysis. It stays out
of `inputSchema["required"]` for both search tools because a search before any draft exists
is legitimate, and requiring it would turn that case into a protocol error instead of an
unattributed row. Absent, blank and whitespace-only all log `null` (`commands._session_id`'s rule,
mirrored so both channels write the same key); a non-string is `-32602`, not a stringified
value.

The wording carries the requirement instead, because at call time the schema is what the
model reads while the template's instruction has scrolled out of the transcript:
`_SESSION_ID_SCHEMA["description"]` is imperative and names the consequence of omitting it
(the rejected wording opened with "Optional:" and produced a store with no attributed row);
`TOOL_DESCRIPTION` and `ROLE_TOOL_DESCRIPTION` each ask once; `drafts.create_draft`'s success
text for a research draft names the id and what to do with it, since nothing else carries the id
from the call that produced it to the call that needs it. A daily draft is created after the last
search, so its text asks for nothing.

Recorded reversal. Two measurements a week apart (2026-09-11 and 2026-09-18: 0 of 33, then
2 of 44 rows attributed) showed the three wordings were not enough, so a search without an id
now ends with `telemetry.UNATTRIBUTED_MCP_NOTE`, appended by `search_report.compose` after
the telemetry write (`contracts/output.md`, "One composed result for both channels"), never
`isError`. Blank ids earn the
note too — they log `null`. While the saved mode is daily there is no note: the owner allowed
daily sessions to drop session-id attribution, and no figure reads a daily session
(`contracts/output.md`, "One composed result for both channels"). The earlier decision never to append to a search result
protected `context_bytes`, which measures exactly the rendered text; the note is added after
`context_bytes` is computed, and `tests/mcp/test_mcp_server.py` / `tests/test_cli.py` pin that a
search with and without an id logs the same value.

## Exact search

Both `engmem_search` and `engmem_search_by_role` accept an optional boolean `exact`.
Omission or `false` keeps ordinary ranking. With `true`, use the same literal
matching as `engmem search --exact`. A normalized exact query needs at least one
letter or number. Reject invalid parameters before running a search. Repository
scope and role projection work as in the CLI.

## `repo` / `unscoped`: the CLI's scope, refused rather than widened (US-09)

Both search tools take the same optional scope as `engmem search --repo` / `--unscoped` /
`--all-repos` (`_SCOPE_PROPERTIES`, read by `_search_scope`) and hand it to
`search_report.compose`, so the scope rules, the `scope:` line and the telemetry row are the
CLI's (`contracts/scoring.md`, `contracts/output.md`). The `--read-only` server lists and
honours them unchanged: it filters tools, not arguments.

- For `repo`, `repos`, `unscoped` and `all_repos`, the server treats JSON `null` as
  omission. A `false` flag leaves that mode off. With no scope the default is the
  whole store.
- For supplied values, require a nonblank string for `repo` and booleans for
  `unscoped` and `all_repos`. A malformed argument or `repo` together with
  `unscoped: true` returns `-32602` before any search or write.
  Reading a blank name as absent could silently widen a search to every
  repository. The CLI refuses `--repo ""` with exit 2 for the same reason.

### `repos` and `all_repos` (US-10)

- `repos` is a list of names, the MCP form of a repeated `--repo`; `repo` keeps US-09's
  single string unchanged, and both together are joined into one union. A separate list
  argument, not `repo` widened to "string or list": a `type` union or `anyOf` is the schema
  shape MCP clients handle least consistently, while a plain string and a plain array of
  strings are understood by all of them, and a call written for US-09 still reads the same.
- `repos` that is not a list of strings, an empty `repos`, or a blank name inside it is
  `-32602`, for the reason a blank `repo` is: read as absent or dropped, it would search more,
  or other, repositories than the caller listed. The schema says `"minItems": 1` so a client
  that validates never sends the empty list, and the server still refuses it for a client that
  does not. Repeated and case-variant names collapse in
  `Scope`, so `["a", "A"]` is the scope `repo: "a"` is.
- `all_repos: true` is `--all-repos`; `false` and `null` mean "not passed". It, `unscoped: true`
  and any repository name are three different scopes: two at once is `-32602` naming both.
  The message names only the arguments that carry a value: a `repo: null` next to `repos` is
  absent, so it is not quoted as one of the clashing scopes.
- A scope applies to one call. A subsequent call without scope arguments searches
  the whole store even when the server reuses parsed documents (AC-10.4).

### Strict repository search

In both full and `--read-only` mode, `engmem_search` and `engmem_search_by_role`
advertise an optional boolean `strict_repo` with default `false`. Omission and
`false` preserve ordinary ranking, whole-store link resolution, diagnostics
and recording. This `engmem_search` example selects only `svc-alpha`.

```json
{"query":"Settings","repo":"svc-alpha","strict_repo":true}
```

**Before sending the query**, clients requiring strict scope must call
`tools/list` and check the chosen tool's
`inputSchema.properties.strict_repo.type`. Stop unless it is `"boolean"`.
Older servers may silently ignore unknown fields. Confirm that the result's
scope line begins with `scope: strict repo` or `scope: strict repos`, even on
a miss. Reject a result without that marker. Never retry with a broader scope.

Reject every non-boolean `strict_repo`, including explicit `null`. With `true`,
require at least one name from `repo`, `repos` or both. Reject `unscoped: true`
and `all_repos: true`. A malformed type, empty array, blank name anywhere or
conflicting scope fails the entire request with JSON-RPC Invalid params
(`-32602`) before loading the store, emitting results or writing any records.
Process `repo` first and then `repos`, trim and deduplicate case-insensitively
in input order, and rank the union once. An unseen name contributes no matches.

Use the [strict selection](scoring.md#strict-repository-search) for word and
exact searches, including role projection. Keep redirects out of role results.
Both server modes record `scope.strict_repo` as `true` only when enabled.
The full server follows the CLI's [citation rules](output.md#one-composed-result-for-both-channels).
Read-only searches can record only telemetry and omit draft suggestions, citations,
retained versions and cost rows. The scope leaves direct reads and file access
unchanged.

## One writer for every surface (US-24)

`engmem_create_draft`, `engmem_complete_draft` and `engmem draft create|complete` are one
writer, `src/engmem/drafts.py`. The MCP handlers and the CLI commands only unpack arguments and
turn `drafts.WriteRefused` into their own refusal: an `isError` result, or exit 2 with the
reason on both streams. Before US-24 the CLI had no write command. An agent with a shell was
told to write `sessions/<id>.md` with its own file tools, which skipped every rule below:
containment, the configured mode, exclusive create, the lock, the version check, and the Reuse
Log rows. The same agent then saved with weaker guarantees than one that happened to have only
MCP. A second implementation of the CLI side would drift from the first, so there is one.

A refusal tells the caller what to do in its own terms. `drafts.Surface` names the steps:
`engmem_complete_draft` and `expected_version: "<v>"` over MCP, `engmem draft complete` and
`--expected-version <v>` on the CLI. An agent reading a CLI refusal is never sent to a tool it
does not have.

`engmem_mark_superseded` and `engmem supersede` share the writer in `mcp_documents.py`.
The full save publishes the new decision first. Its optional `supersedes` reference
records the earlier document's id and the version the agent actually used. This
reference lets `engmem doctor --integrity` detect an interrupted save. It never
triggers a write.

## Write tools: security contract

Every write target MUST resolve inside the resolved store's `sessions/`. Order matters:

1. `doc_id` is validated by `spine.validate_doc_id` before it touches a `Path` — that check
   alone rejects `..`, an absolute path, a NUL byte and every reserved device name.
2. `_resolve_sessions_dir` resolves both the store root and `sessions/` and rejects a
   mismatch, which catches `sessions/` itself being a symlink out of the store; a string
   comparison would not.
3. `drafts.resolve_write_target` refuses to write through an existing target that is itself a
   symlink, checked before `Path.resolve()` would follow it and compare the wrong location.

Points 2 and 3 are `engmem backfill`'s rules too (`commands._sessions_is_contained`,
`apply_backfill`; `contracts/backfill.md`, "What the replaced file inherits"). CLI and MCP writers validate
caller-supplied ids. Backfill edits only files found by `load_store` and checks
both ids before adding a replacement link.

Every write is staged through `engmem/staging.py` (shared with `backfill`) to a hidden
sibling `.<target>.<hex>.tmp`, parsed with the same `spine.parse_document` `load_store` uses,
and published over the target only after every handler-specific check passes — by
`os.replace` for the two tools that rewrite a document, by `commit_new` for the one that
creates it (below). The uuid is
what lets a leftover from a crashed run never block or collide with a later write to the same
document: `stage` opens with `O_EXCL`, so a fixed name would fail every retry until
hand-deleted. On any failure the staged file is discarded. `engmem_create_draft` is the only
path that creates a document, so it alone sets a new document's mode: it keeps the staged
`0600`, and `engmem_complete_draft` restores whatever it finds, so an MCP-authored document
stays `0600` for life.

The three document tools' own rules (`engmem_record_feedback` writes no document, below):
- `engmem_create_draft` never overwrites: fails if the target exists, including when another
  creator takes the id while the call is running. If the draft declares `supersedes`, the named
  document must be the unique active record at exactly that version, with no other published
  successor. Otherwise nothing is created. `engmem_complete_draft` repeats the check under the
  predecessor's lock just before publishing, since that document can change after the create.
  Copies that share an id but disagree still count as published successors. The refusal names
  none of them. A conflict that does not involve the predecessor stops nothing.
- A draft keeps the `supersedes` it was created with. Completion refuses content that drops it,
  names another document or names another version, whatever the reason. A draft without the
  field can still declare a replacement at completion. To move to a newer version, the agent
  picks another id, confirms the new pair, then gets separate approval of the complete text, and
  only then creates a new draft. The server compares text only and cannot tell whether the user
  confirmed anything.
- `engmem_complete_draft` requires the existing file to be `status: draft` and the new
  content to be `status: active` with a matching `id` — it can never touch an active or
  superseded document. It also requires `expected_version`, and the draft on disk to be that
  version ("Rewriting a document: the version read", below).
- A new `engmem_mark_superseded` link requires the existing file to be `status: active` and to be the
  `expected_version` the client read (same section), and patches only
  the `status`/`superseded_by` lines (`_patch_front_matter_line`), leaving the rest
  byte-for-byte; retyping the whole document to flip two fields risks silent drift in
  everything else.

### The mode a draft records (US-08)

A session's mode is the condition the Gate 1 count reads (`contracts/gate1.md`, "Modes"), so the
one tool that creates a session checks it, and the one that finishes a session keeps it.

**`engmem_create_draft` takes the configured mode and no other** (`_mode_refusal`). The content's
front matter must state `mode`, and it must equal the mode saved now (`settings.effective_mode`,
read on every call, `daily` when nothing is saved). A missing `mode`, an unknown word, or the
other mode is refused, and the refusal names the configured mode and `engmem mode set` — that is
also how a client that never read the mode learns it, before anything is written or searched. A
missing `mode` is refused rather than accepted as legacy: a daily user's session without one
would otherwise enter the experiment as a legacy story. Its refusal also says that an installed
template or skill may predate modes and names `engmem install --agent <agent>`: a template copied
out before US-08 composes drafts without `mode`, and without the hint every draft it produces is
refused with no pointer to the cause. A `research` draft must also carry the
baseline before the first search: a `## Pre-reg` section, or `baseline_unavailable: <reason>` in
the front matter (AC-08.2, AC-08.5). A `daily` draft needs neither. The success text ends with
the recorded mode, after the version sentence, so the line a client parses for the version is
unchanged.

When the mode file cannot be read, a `daily` draft is still created and a `research` draft is
refused with the file's error. A daily record can never be a wrong observation in the
experiment, so the broken file blocks only the mode it could be hiding (AC-08.1: daily work is
never blocked).

**A hand-written document is unguarded.** Since US-24 a shell agent creates its draft with
`engmem draft create`, which makes this same check ("One writer for every surface"). What
still never reaches engmem is a document written by hand: a legacy one, one the user edits,
or the save templates' explicit-request fallback. Nothing checks its `mode` at write time. The
count guards that path on its own side: the template's
placeholder `mode: <daily|research from step 0>`, copied as is, reads as an unrecognized mode,
and a `mode: research` document with neither a Pre-reg nor `baseline_unavailable` is excluded as
a missing baseline (`contracts/gate1.md`, "Modes"). A wrongly chosen but valid word — `daily`
written by a research user, or the reverse with a Pre-reg — is not detectable afterwards.

**`engmem_complete_draft` keeps the draft's condition** (`_refuse_a_changed_observation`). The
content's `mode` must equal the draft's — both absent for a draft written before modes existed —
and a draft's `baseline_unavailable` may not be dropped: a baseline cannot be supplied after the
search, and dropping the field would move an incomplete observation into the valid group. A
switch of the saved mode between the two calls does not matter here; the draft already
recorded its mode (AC-08.4). Adding `baseline_unavailable` at completion is allowed, since it only
moves the session out of the valid group.

**The `engmem` prompt names the mode on its first line** (`_mode_line`), read on every
`prompts/get`, because a client with no shell has no `engmem mode show` to run and the start
template's step 0 must be answerable before the Pre-reg it decides. Only the start prompt gets
the line. An unreadable file reads there as `daily` with the error quoted, which is what the
template tells a shell agent to do. The mode is not in `initialize`'s result: a server outlives
many sessions, and a value read once at launch would ignore a later `engmem mode set`. The same
read decides how every prompt is rendered: the start prompt leaves out step 0's other ways to
find the mode, and each prompt leaves out the other mode's branch, the save prompts included
(`contracts/prompt-templates.md`, "Each target gets the branches it can take"). A research save
still copies the mode from the draft; a daily save writes `mode: daily` into the draft it
creates.

### `engmem_complete_draft`: Reuse Log rows — refuse, then warn

The Reuse Log is the one section the Gate 1 count reads mechanically (`ENGMEM-SPEC.md` §11,
`contracts/gate1.md`). Its rows are checked in two tiers, split by what decides the verdict.

1. **Refuse — defects visible in the row itself.** `_reuse_log_rejections` runs on the staged
   `doc` after the two transition checks and before `commit`. It walks every
   `canonical == "reuse"` section with the count's own parser (`gate1.reuse_log_rows`) and
   reports, per row, each defect the count would exclude it for without looking at any other
   document: no quoted span in `taken` (`gate1.quotes_in`, the same `QUOTE_RE`), a missing or
   empty classification cell, or one outside `gate1.VALID_CLASSIFICATIONS`
   (`gate1.classification_of`), or a `prior-doc` cell `<id>@<version>` whose version is not 16
   lowercase hex digits (`versions.split_reference`, `versions.is_version` — the same reading
   `gate1.cited_reference` makes when the id does not resolve). One `_ToolError` carries one
   line per defect with the row quoted verbatim, so a row with both defects is fixed in one
   turn, not two. The one store read in this tier spares a cell that names an existing id
   exactly, the rule `gate1.cited_reference` applies, so an id spelled with `@` is not refused:
   `load_store` runs only when a row has such a malformed suffix. Whether a well-formed version
   was retained depends on the store, so that is tier 2; and a row with no version at all is a legacy row the count still reads, so it is
   never refused here. The three
   helpers are public in `gate1` for this reason only: the refusal must agree with the count
   to the character, and a second regex here would be the drift `contracts/gate1.md`
   describes, reintroduced between the gate and the write path. This tier walks every `reuse`
   section while `gate1.evaluate` reads the first, so the rows it refuses are a superset of
   the rows the count verdicts. It never calls `gate1.evaluate`, so it cannot fail for a
   reason outside the content.

   The count reads a row's cells by position — prior-doc first, the quote second,
   classification fourth — whatever the header calls them, so this tier also refuses what
   makes it read a section wrongly or not at all. A table whose header
   `gate1.header_misplaces_cells` flags (fewer than four columns, a first column other than
   `prior-doc`, `taken` anywhere but second, or `classification` anywhere but fourth) is refused once by its header line,
   and that line is not reported again as a bad row; the column names themselves are free,
   because the spec words them at length and the template briefly. A section with neither a
   table row nor the `Prior docs used: none.` line is refused too: a list or prose there was
   the gap this paragraph once recorded as known — `gate1.evaluate` produced no row, no
   none-report and no conflict for it, and `gate1_audit` counted the section as present. A
   live team run lost all four of its reuse events that way, each written in a different
   shape, so the shape is also named before the write: in `engmem_create_draft`'s result,
   the same text `engmem draft create` prints (`drafts.REUSE_LOG_SHAPE`), for a draft that
   is not daily, and in both tool descriptions. Like the row checks, the neither rule walks every `reuse` section, including
   each `###` piece an oversized section is split into, while the count reads only the first:
   a lead-in with no table above `###` tables is refused, and the message names the heading
   so the piece can be found. That keeps the refusal on the side of the loss — rows below the
   first piece are never counted (`gate1.evaluate` reads one section) — but it does not yet
   share the count's choice of section; a refusal can name a piece the count would not read.

2. **Warn — defects that depend on the rest of the store.** `_citation_notes` runs after the
   commit and appends zero or more lines to the success text; the result stays
   `isError: false` and the write is never undone. At most one of the first two checks fires;
   the third follows the second:

   - **No Reuse Log section** (`split_sections(doc.body)` on the committed `doc`, no re-read):
     a present-tense warning that the document is already in
     `gate1_audit.active_missing_reuse`, then return. Present tense because the `status` on
     disk already reads `active`, and a note describing a future condition invites deferring
     the fix. Returning there also keeps a `gate1.evaluate` failure from adding a `citation
     check did not run` note about a check that had nothing to check.
   - **Store-dependent citation problems.** `gate1.evaluate(store)` — the same verdicts
     `tools/verify_citations.py` and `tools/gate1_report.py` use — filtered to rows whose
     `citing.id` is the document just completed. Reported: `cited_missing` (with the fix:
     `prior-doc` wants a document id, not a filename) and `quote_not_found`, each carrying
     `row.source` so a document with several rows names the right one. `no_quote` is
     impossible here by construction: tier 1 refused it with the same parser and regex.
     `version_unavailable` is reported the same way, with `row.version_problem` as its reason
     (the cited version has no intact retained copy, so the quote stays unverified).
     The warning names no command to run next: the store-wide checker,
     `tools/verify_citations.py`, ships in the source checkout and not in the wheel, and each
     listed problem already names its row. It says "tell the user, who can correct them"
     instead, because the document is already active and the agent does not edit it.
     `cited_superseded` and `verdicts.conflicts` are NOT reported: both are a judgement call
     for the reviewing human, and the store-wide tools surface them at the next run.
     Rows `gate1.checked_against_current_text` names — no version, quotes compared with the
     current text — get one `note:` line, not a warning: they count exactly as before US-13,
     and the line only says the evidence can change under them and where the reference comes
     from (the search result's `cite as` line).
     `gate1.evaluate` can raise (`_repos` and `_line_number` call `read_text` unguarded on
     every document, not only this one); that is caught and degraded to `note: citation check
     did not run (<exc>)`, because a read-only diagnostic must not turn a successful commit
     into a `-32603` the caller cannot undo by retrying — the retry trips "not 'draft'".
   - **A none Reuse Log in a session that read citable documents (US-27).**
     `_unlisted_reads_notes` takes the document's none report from the same verdicts
     (`none_reports` or `none_reports_kept_apart`, so the count's own reading of the section),
     reads the session's read ids from `cost.jsonl` (`cost.read_doc_ids`), and only when there
     are some loads the store to keep the citable ones (`feedback.citable_reads`,
     `contracts/gate1.md`, "What the session read"). A non-empty list is one warning naming
     them, ending "tell the user, who can add it". It never refuses: the owner chose a warning
     (2026-10-23), and a refusal would need a new line format that Gate 1 and `export` read.
     The lever is the list both save templates read before the Reuse Log; this is the backstop,
     and the agent relays it rather than editing a document that is already active. Its own
     `try` turns an unreadable `cost.jsonl` into `note: reads check did not run (<exc>)`, since
     `gate1.evaluate` did run. The second store load is not cached outside the MCP server
     (`spine.load_store` caches only with `kept`), so it costs one more parse, once per
     completion, for a none report in a session that read something.

**Conflict review after publication.** Both modes perform a separate, read-only
comparison of the published document against active sessions after releasing
the write lock. CLI and MCP share this step. They report up to three candidate
pairs with matching metadata and ask the agent to read the sources before
proposing a relationship. A partial or failed comparison leaves the success
result and existing notes intact. Never retry a committed write to repeat this
check. Use `engmem conflicts --doc ID` to review the current store again.

**Daily sessions skip both tiers.** The owner allowed daily sessions to drop or relax the
measurement parts (`ENGMEM-SPEC.md` §1). The mode is read from the draft on disk
(`_complete_draft_locked`, after `_refuse_a_changed_observation` has made the content's mode
equal it): a daily draft gets no `_reuse_log_rejections`, and `complete_draft` runs no
`_citation_notes`. So a daily completion makes no store-wide `gate1.evaluate` scan, reads no
`cost.jsonl`, and warns neither about a missing Reuse Log nor about unlisted reads. The
`verified_at` note stays: it is about the record's anchor, not the experiment. A daily document
from an older template that still carries a Reuse Log is published as it is. What protects the
data stays in every mode: the parse, the id, `status`, the kept mode and `baseline_unavailable`,
the version read, and the change-since-read check. `engmem_create_draft`'s result for a daily
draft also leaves out `drafts.REUSE_LOG_SHAPE`, which only teaches the shape these tiers refuse,
and the directive to pass the id on every search: a daily save creates the draft just before it
completes it, after the last search, and a daily start passes no id.
A legacy draft with no `mode` keeps both tiers: it is counted as before (`contracts/gate1.md`,
"Modes").

Why the line falls where it does — a recorded reversal. Before the split every Reuse Log
defect was a warning, on the argument that a defect in content the author chose to publish is
a finding for the human, not a structural fault of the transition. Two measurements a week
apart (2026-09-11 and 2026-09-18) showed the cost: rows kept arriving without a quote or with
a misspelt classification, the warning was read, the document stayed active, and the count
did not move. A defect fixable from the row alone, in the same turn, is a typo the tool can
name, and naming it after the commit names it to a session that has moved on. The
store-dependent defects keep the old argument: whether a cited id resolves depends on
documents the author may not have open (the cited document may be about to land), and
refusing over them would block a save on state the tool cannot prove wrong. The "note, don't
fail" shape is the one `search_report.compose` already uses for its `telemetry not recorded`
note; here the callee's own failure is caught explicitly because `gate1.evaluate` has no
error-return shape.

### `engmem_record_feedback`: the one write outside `sessions/` (US-15)

An MCP-only client has no shell for `engmem feedback record`, so this tool is its way to record
the user's assessment of a find (`contracts/gate1.md`, "Usefulness feedback"). It goes through
the same dispatch as the other write tools: `session_id`, `doc_id` and `assessment` must be
non-empty strings and `decision`/`source` strings when given, or the call is `-32602`. It is
not in `_SEARCH_TOOL_NAMES`, so a `--read-only` server neither lists nor runs it.

It writes no document. It appends one line to `<store>/feedback.jsonl` through
`feedback.record`, the function the CLI calls, with `channel: "mcp"`, so both channels write
the same line except for `channel`. The path is fixed by the store and never taken from the
caller, so the `sessions/` containment rules above have nothing to contain. The file is
appended like `telemetry.jsonl`. A refusal (an assessment
outside the three, a session with no document, a document no search of that session showed,
unreadable telemetry, text over `feedback.TEXT_MAX`) is `isError` and writes nothing. The
description asks for the user's assessment only, never the agent's: the line is marked
`"assessed_by": "user"`, and that marker is only as true as the caller. The summary therefore shows
`via mcp` beside each line this tool wrote. Its success text is `feedback.confirmation`, the
CLI's, with every id escaped. No MCP tool reads finds back; a refusal lists the session's finds.

### `engmem_read` and `engmem_record_baseline`: observed cost (US-16)

An MCP-only client had no way to read a found document in full; `engmem_read` is that way, and
the CLI's `engmem read` twin, both through `read_report.compose_read`. `id` must be a non-empty
string. Pass the draft id as a string in `session_id` when available. Omit both role fields
for the whole document, use `role` for one canonical name, or pass a nonempty array
of distinct canonical names in `roles`. The item schema references the `role` enum.

For compatibility, the server treats a lone `role: null` as an omitted role.
It delivers the whole document and records `role: null` in the cost row.
A null `session_id` also counts as omitted. The server checks for both role
keys before interpreting their values. Supplying both always gives `-32602`,
even if either is null. The `roles` field and its elements cannot be null.
A missing or blank id, an invalid type, a malformed list or an unknown role
also gives `-32602`.

For example, `{"id":"widget-cache","roles":["primer","decisions"]}` returns the
primer and Decision Log in that order, with one header and one measured delivery.
Missing roles are reported alongside available sections. No matching section,
an unknown id or an unavailable cited version gives `isError` without a delivery.
The server groups repeated empty-entities warnings on stderr except for the
requested document, as in [CLI reads](output.md#search-load-warnings).

`id` may be the `<id>@<version>` a `cite as` line names, and a draft is read marked
as not reviewed (`contracts/output.md`, "Observed cost"). It writes no document: only
its row in `<store>/cost.jsonl` and the retained copy of the version it delivered under
`versions/` (none for a draft or a cited older version, whose copy already exists) (the search's `cite as` mechanism, `contracts/gate1.md`), paths fixed by the store. It reads the document the loader
already parsed, so it opens no path the caller names.

`engmem_record_baseline` is `engmem cost record-baseline` for a client with no shell, through
`cost.record_baseline`. `session_id` is a required non-empty string and `call_id` a string when
given; `tokens` must be a JSON integer and `seconds` a number, a boolean being neither, or the
call is `-32602`. A schema-valid call with neither figure, a figure not above zero, or a session
with no document is `isError` and writes nothing. The description asks for figures the runtime
reported, never an estimate; the line is marked `"reported_by": "client"`, and that marker is
only as true as the caller.

Both sit in the `_WRITE_TOOL_*` tables with the other four handlers. `engmem_runtime_info` is handled separately,
before those tables. Neither is in `_SEARCH_TOOL_NAMES` and a `--read-only` server lists and runs neither.

### Publish before superseding

Acquire the write locks for both filenames in sorted order. A new link requires
distinct, unambiguous records with explicit ids and active status. The successor
must have a nonempty body and no outgoing link. If it declares a predecessor, that
id must agree. If the earlier record itself declares a predecessor, finish that
link before replacing it again. The writer scans the store for duplicate ids.
These checks keep two writers attempting opposite links from
creating a cycle. The second writer sees the first writer's result under lock.

The earlier record remains active until the staged patch replaces it. An interruption
before publication leaves that record available. An interruption after publication
can leave both active. Once the patch lands, the new decision is already available.
Replaying the same link with a well-formed version checks the chain through to an
active record without rewriting any file. This also covers a lost reply when a
later save has already replaced the successor. A different link is refused.

### `engmem_mark_superseded` preserves the bytes outside the patch

This is the only write tool that rebuilds a file from what is on disk, and it needs the
document twice: the validating `parse_document` (which strips the BOM and translates line
endings) to confirm `status: active`, and the raw bytes the patch is spliced into. The raw
bytes are the ones `drafts.refuse_unless_version_read` read to check the client's version, so
the file rebuilt is exactly the version the client named. The validating parse runs first and
stats before it reads, so its `Doc.source_identity` covers the raw read as well; it is
compared against a fresh `identity_for(target)` after the patched document is staged, just
before the commit, and a writer landing anywhere in the span is refused. Without this the
failure is silent: the replacing document still carries `status: active`, so the staged
re-parse passes and the newer version is overwritten by the stale copy. It is
`apply_backfill`'s rule (`contracts/backfill.md`, "The proposal has to still describe the
document") applied to a short window — a short window is not a closed one.

The raw read's own failures are properties of the document, refused as `isError` saying
nothing was written: unreadable (`OSError`), or not UTF-8 (`UnicodeDecodeError`, a
`ValueError`) when those are the bytes the client read. Neither may escape as a `-32603` with
codec text in it.

`engmem_complete_draft` has the same window between confirming the file is a draft and
committing its replacement: another writer can activate the draft meanwhile, and the new
content still parses as `active`, so nothing else notices. It runs the same check,
`drafts.refuse_if_changed_since_read`, just before the commit, and the staged file is discarded on
refusal. Between engmem writers both tools hold the document's write lock across the whole
span (next section), so this check is what remains against a writer that does not take it —
a hand edit, a direct file write, another tool.

### Rewriting a document: the version read

Before this, `engmem_complete_draft` checked `status: draft` and then `os.replace`d the
staged file. Two failures followed from that shape. Two clients completing one draft could
both pass the check and both be told they succeeded; the later rename silently replaced the
earlier document. And the check said nothing about *which* draft: a draft another agent had
changed since this client read it was still a draft, so the client's stale copy replaced the
newer text. `engmem_mark_superseded` had the first failure too — two supersedes of one
document, both seeing `status: active`, the later one dropping the earlier's successor.

**Version identity.** A document's version is `staging.version_of` of its bytes on disk: the
first 16 hex digits of their SHA-256, BOM and line endings included. It is derived, never
stored, so every existing document already has one and nothing is migrated. It changes with
any byte, including an edit that keeps `status: draft` and the file's size, which the
`(mtime_ns, size)` identity `drafts.refuse_if_changed_since_read` uses cannot promise on a
filesystem with coarse timestamps. Sixty-four bits make an accidental match negligible; it
is not a security boundary, since any writer that can change the file can do worse than
forge a version. It is short so a model copies it reliably, and a mistyped one is a refusal,
never a wrong write.

**How the client learns and passes it.** `engmem_create_draft` names the version of the
bytes it wrote in its success text. In a shell-less runtime the draft the client knows *is*
the content it passed to that call (`templates/engmem.save.md`), so that version is the one
it read. `engmem_complete_draft` takes it as `expected_version`; under the lock, after the
status check, `drafts.refuse_unless_version_read` reads the file and refuses when its version
differs (surrounding whitespace ignored). The refusal says nothing was written, gives the
current version, tells the client to re-read, and carries the current draft's text — that
is how a client with no file access gets the newer version. No read tool was added for it:
the refusal is the one place the text is needed, and a read tool would be new surface for
`--read-only` to decide about. After the input check, status precedes version. A document that is already
`active` or `superseded` is refused as not a draft whatever version is named.

**The version is required (US-25).** Until US-25 `expected_version` was optional, so that a
client or installed template predating it kept working. Omitted, a draft changed while
staying a draft was overwritten, and a test pinned that path. A guarantee that holds only
when the client remembers to ask for it is not the normal flow's guarantee, so both rewriting
tools now refuse a call without one. Both schemas list it as required. The server still
checks only its type at the protocol layer (`_WRITE_TOOL_OPTIONAL_STRING_ARGS`; a non-string
value is a `-32602`). A missing or blank version goes to the handler and is refused there as
an `isError` that carries the document's current text and version, like a stale one. A
`-32602` would carry neither: a client that lost the version, or an old template that never
passed one, would have no way back in the same turn. With the refusal, the retry is one read
away, and nothing was written either way. The CLI lets `engmem draft complete`
omit `--expected-version` to get the current draft and version with exit code 2.
For `engmem supersede` the flag is required. Pass an empty string to request
a fresh read of the active record without changing it.

**Superseding the version read (US-25).** `engmem_mark_superseded` used to take no version: it
rebuilt the document from the bytes it read under the lock, so no client copy of the file
could go stale. The stale copy is elsewhere. The agent builds the replacing document from its
own earlier read of the one it replaces. If a colleague then added a rule to that document,
the supersede hides the rule from every later search behind a successor that never saw it.
The tool now takes the version the replacing document was built on, the one its Reuse Log row
cites from a search's or `engmem_read`'s `cite as` line (`contracts/gate1.md`, "Versioned
citations"), and refuses a document that is no longer that version. The refusal carries the current text and tells the agent to check that its document
still replaces what the old one now says. The status check runs first, as for completion, and
the document stays `active` until a call naming its current version succeeds.

**Closing the check-to-replace window.** `staging.document_lock` makes a
`.<target>.write-lock` directory with `os.mkdir`, exclusive on every filesystem, and both
rewriting tools hold it from their existence check to their `os.replace`
(`drafts.locked` wraps it). A second engmem writer waits for it, polling for up to
`_LOCK_WAIT_SECONDS` (2.0), then does its own checks against what the first one left: a
second completion finds `status: active` and is refused as not a draft, a second supersede
finds `status: superseded`. On Windows a `PermissionError` from the `mkdir` is a busy lock
when the lock's entry is there, pending delete after another writer released it, as for
`commit_new`. With no entry there, the delete may have just finished, so one more `mkdir`
decides. Refused again with no entry, it is the store refusing the create (a read-only root,
write-protected media), and that `PermissionError` is raised at once instead of being waited
out and reported as a lock. The lock is released in a `finally`; a failed release is ignored, since
by then the write has happened. A lock still held after the wait is refused as an `isError`
that says nothing was written and names the lock to remove if no engmem process is running.
It is never broken automatically: deciding a lock is stale by its age races with a second
breaker, which can remove a lock a live writer has just taken, and a wrongly broken lock is
the silent replace this exists to prevent. A killed process may leave one or both locks.
`engmem doctor --integrity` lists them. Remove empty lock directories only after
confirming that no writer is running.

A lock and not a rename-based compare-and-swap (move the document aside, check it, publish
the new one): between the move and the publish the document is absent from the store, and a
process killed there hides it. The lock's worst case is a refused write with the document
intact.

Limits, recorded rather than closed:

- The guarantee holds between writers that take the lock: `engmem_complete_draft`,
  `engmem draft complete`, `engmem_mark_superseded`, `engmem supersede` and `engmem backfill`
  (`contracts/backfill.md`, "The write lock"). A backfill and a supersede of one document run
  one after the other, and the second one refuses, since the first changed what it read.
  Hand edits, including the explicit-request fallback, bypass the locks. Against them `drafts.refuse_if_changed_since_read`
  runs after the replacement is staged, as late as a check can run before the commit. It
  narrows the window and does not close it: an edit landing between that check and
  `os.replace` is overwritten. That residual race is with writers outside the protocol, and
  closing it would need a compare-and-swap that the filesystem does not offer (see the
  rename-based alternative above).
- `engmem_create_draft` takes no lock on its own document and needs none: its publish step
  cannot replace anything, and both rewriting tools refuse a document that does not exist. When
  the draft declares `supersedes`, create holds the predecessor's write lock from the version
  check until the draft exists. No engmem writer that takes the lock can change the predecessor
  in between. A lock held past the wait refuses the create. Hand edits bypass this lock too.
- The lock relies on `mkdir` being atomic, which holds on local filesystems; a store on a
  network filesystem with weaker semantics is not a supported setup for concurrent writers.

### Creating a document: exclusive, not checked

`engmem_create_draft` used to check `exists()` and then `os.replace` the staged file over the
target. Two clients creating one id could both pass the check, both be told they succeeded,
and the later rename silently replaced the earlier writer's draft. The check still runs first,
so an id that is plainly taken is refused before anything is staged, but it is no longer what
the guarantee rests on. The publish step is `staging.commit_new`, which cannot replace
anything:

- **`os.link(staged, target)`** is the primary path. It fails with `FileExistsError` on any
  existing entry, a dangling symlink included, and it is atomic: the name appears already
  holding the whole staged, fsynced, parsed document, so no reader ever sees a partial one.
  The staged name is then discarded; if that fails, the leftover is a second name for the
  same bytes, and inert, because no scan loads a `.tmp`. The new document shares the staged file's inode,
  so it keeps the staged `0600`. POSIX filesystems, APFS and NTFS all support it, which
  covers the CI matrix.
- **A `mkdir` lock** is the fallback when `os.link` fails in a way that means the
  filesystem has no hard links (FAT, exFAT) or a sandbox forbids them: `EPERM`, `ENOTSUP`,
  `EOPNOTSUPP` or `ENOSYS`, and on Windows `ERROR_INVALID_FUNCTION` or `ERROR_NOT_SUPPORTED`
  (`_hard_links_unavailable`). Every other `OSError` from the link — `EIO`, `ENOSPC`,
  `EACCES` — propagates as the `-32603` above. Falling back on those would be a data-loss
  bug, not a retry: the lock excludes other lock holders only, so a creator that fell back
  on a transient error could check, find nothing, and replace a document another creator
  had just linked. `os.mkdir` is exclusive on every filesystem, so creating
  `.<target>.create-lock` serialises the check (`os.path.lexists`) and the `os.replace`
  between engmem creators. The lock is removed in a `finally`. On Windows, NTFS can deny
  `mkdir` while a released lock is pending deletion. A visible lock means contention. If
  the lock name is not visible, retry once. If access is still denied, a published target
  establishes a create conflict. With neither entry visible, propagate the permission error.
  A failed release is ignored,
  because by then the document is published and an error would report a create that happened
  as one that did not. A lock left by a killed process fails closed: later creates of that one
  id are refused with a message naming the lock to remove. Neither file name ends in `.md`,
  so `load_store` and `stray_documents` never see one.

A `FileExistsError` from either path becomes the same `isError` refusal the up-front check
gives, naming the id and saying to choose another; the staged file is discarded. It is not a
`-32603`: a taken id is the model's to act on.

An interrupted create never leaves a document behind. Before the publish step, all that
exists is the staged `.tmp`, which no scan loads; the publish step is a single link or rename;
and an exception or Ctrl-C anywhere in between discards the staged file and propagates, so no
success text is produced.

Limits, recorded rather than closed:

- The guarantee covers writers that go through `commit_new`: `engmem_create_draft` and, since
  US-24, `engmem draft create`, which the `/engmem` template now uses instead of telling a
  runtime with file access to write `sessions/<id>.md` itself. A file written by hand, through
  the save templates' explicit-request fallback, is outside it.
- The lock path is not exclusive against the link path. The case left open is two creators
  in one directory where one is refused hard links (a sandbox that forbids `link`, say) and
  the other is not — an agent in a sandbox and an unsandboxed host sharing one store. The
  refused creator checks, finds nothing, and its `os.replace` can land over the document the
  other creator linked a moment before; both are told they succeeded. This holds for as long
  as that setup does, not for one unlucky window. Closing it would mean taking the lock on
  the link path too, which costs every create a lock that a killed process leaves behind;
  not done while no supported setup mixes the two.
- `engmem_complete_draft` and `engmem_mark_superseded` still rewrite with `os.replace`;
  between engmem writers their read-to-commit window is closed by the document's write lock,
  against any other writer only narrowed ("Rewriting a document: the version read").

### `_patch_front_matter_line`: what it refuses

The patcher composes the front matter with PyYAML rather than matching a regex
(`contracts/backfill.md`, "Writing into front matter the author already started": a column-0
`key:` is not a declaration test). It runs once per patched key, so the second call composes
what the first rewrote, and it refuses whenever the key is not a line it can own:

- a root flow mapping (`{status: active}`), where no key has a line;
- more than one `key:` line;
- a present key that is indented, or whose value spans lines;
- front matter that no longer composes — rewriting `status: &st active` drops the anchor and
  leaves a `*st` elsewhere undefined, so the second compose raises. A property of the
  document, refused as an `isError` naming the anchor, never a `-32603` with parser text in
  it.

Every refusal happens before anything is staged: the document stays byte-identical and no
`.tmp` is created.

## Broken pipe handling

A `BrokenPipeError` on `stdout` means the client is gone: reported on stderr, exit 0, a clean
teardown. Catching it is not enough — the failed flush leaves the frame in the buffer, the
interpreter flushes `sys.stdout` once more at shutdown, that flush hits the same dead pipe,
and CPython turns a returned 0 into exit status 120. `_mute_broken_stdout()` points the
stream's descriptor at `os.devnull` first so the shutdown flush has somewhere harmless to
land. Best effort by design: a stream with no descriptor is left alone, and a failed redirect
must not replace a clean teardown with a crash. The redirect outlives `serve()`, which is safe
only because the reader of that descriptor is already gone.

Recorded reversal: this redirect was once removed on a measurement showing no difference with
and without it. The measurement ran under `PYTHONUNBUFFERED=1`, where nothing is left to flush
and the path is never entered; CI, block-buffered, exited 120. Anything measuring this path
must spawn the child without `PYTHONUNBUFFERED`, which
`test_a_block_buffered_stdout_leaves_nothing_for_the_interpreter_shutdown_flush` does;
`test_broken_pipe_on_the_real_process_stdout_exits_cleanly_without_a_traceback` holds the
guarantee under whatever environment the suite inherits.

## Decision publication order

Completion takes the individual document lock first. For a nonempty
`decisions` list it then takes `sessions/.publication-graph.write-lock`,
checks the combined graph, verifies the draft identity and commits under both
locks. The graph check reads published files without taking other document
locks. Manual editors do not participate. An invalid graph blocks new
decisions while ordinary notes and repairs remain possible.
