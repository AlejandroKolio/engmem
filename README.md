<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/AlejandroKolio/engmem/main/docs/brand/engmem-dark.svg">
    <img alt="engmem" src="https://raw.githubusercontent.com/AlejandroKolio/engmem/main/docs/brand/engmem-light.svg" width="300">
  </picture>
</h1>

<p align="center"><strong>Engineering decisions that follow you across agents and repositories</strong></p>

engmem keeps engineering decisions in **local Markdown files**. Save a decision with Codex in
the orders repository. Later, Claude Code can find that decision, its rationale and its source
before suggesting a change in the storefront repository.

[![PyPI](https://img.shields.io/pypi/v/engmem.svg)](https://pypi.org/project/engmem/)
[![CI](https://github.com/AlejandroKolio/engmem/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/AlejandroKolio/engmem/actions/workflows/ci.yml?query=branch%3Amain)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/AlejandroKolio/engmem/blob/main/LICENSE)

[Try it](https://github.com/AlejandroKolio/engmem#quick-start) · [Connect an agent](https://github.com/AlejandroKolio/engmem#supported-agents) · [What’s new in 0.7.0](https://github.com/AlejandroKolio/engmem/blob/main/docs/releases/0.7.0.md) · [Guide](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md) · [Privacy](https://github.com/AlejandroKolio/engmem/blob/main/docs/privacy.md)

## One timeout, two agents, one order

An order goes through, but the reply never arrives. **Should a retry use a new `request_id`?**

An early design used a fresh ID for each attempt to make requests easy to trace. After a
retry created a duplicate order, the team replaced that rule and linked the old note to
the new one. A search from the storefront now leads to the current decision.
[Run this example locally](https://github.com/AlejandroKolio/engmem#try-the-demo).

![Terminal excerpt. Search follows the old decision to order-retries. The current note says to reuse one request_id per order and points to OrderBook.place_order.](https://raw.githubusercontent.com/AlejandroKolio/engmem/main/docs/brand/engmem-retry.svg)

The order service returns the existing order for a repeated ID. The agent now has a reason
to generate the ID **once per order**, outside the retry loop.

```diff
+ request_id = str(uuid.uuid4())
  for attempt in range(attempts):
      try:
-         return service.place_order(str(uuid.uuid4()), item)
+         return service.place_order(request_id, item)
      except TimeoutError:
          if attempt + 1 == attempts:
              raise
```

## Quick start

Try the order retry example before connecting an agent. With
[uv](https://docs.astral.sh/uv/) installed, this command ignores any engmem you
already have and runs a published release that includes the demo. It creates a
temporary store and leaves your agent profiles alone. It needs no API key.

```bash
uvx --isolated --from 'engmem>=0.6.0' engmem walkthrough retry
```

Look for `order-attempts: superseded by order-retries`, then the current decision
and its source, `OrderBook.place_order`. The demo removes its notes on exit.
For a local checkout, run `engmem walkthrough retry` with that environment active.

In a terminal with Git, Python 3.11+ and [uv](https://docs.astral.sh/uv/), run

```bash
uv tool install engmem
```

Skip this step if you already have engmem. Alternatives include `pipx install engmem`
and `brew install alejandrokolio/tap/engmem` from the [Homebrew tap](https://github.com/AlejandroKolio/homebrew-tap).
If your shell can't find `engmem`, [check your PATH](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#install-and-connect-an-agent).

**Want to try it without an agent?** [Run the order retry demo](https://github.com/AlejandroKolio/engmem#try-the-demo).
When you're ready to use your own project, [return to Connect Codex](https://github.com/AlejandroKolio/engmem#connect-codex).

### Connect Codex

Run these commands in your project directory. Installation lists created and
updated profile files. Codex uses `~/.agents/skills`, `$CODEX_HOME/AGENTS.md`
and `$CODEX_HOME/config.toml` (default home `~/.codex`). A workspace-write
sandbox can prevent saves outside the project. Verify the store path and
grant access only to the project’s intended store.

```bash
engmem install --agent codex
engmem doctor --agent codex
```

For Claude Code, use `engmem install --agent claude` and `engmem doctor --agent claude` instead.

A `no documents` warning is normal before your first save. Check the path with
`engmem store show` before allowing writes outside your project. If you see an error
or different stores, [check the setup](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#first-save) first.

### Save a decision and find it again

Restart your client and open your project. **In the agent chat**, review a change you
know well. For example, if the latest commit contains a decision you made, send

```text
$engmem Review the latest commit with me. What changed and why?
Cite the file and commit. Leave the code unchanged.
```

Discuss the trade-off and correct any guesses. Once you agree on a decision and its
reason, send `$engmem-save-quick`. In Claude Code, start with `/engmem` and use
`/engmem.save.quick` for the preview.

Check the decision, reason and source against the change. Reply **yes** to save or
**no** to cancel. After edits, review the new preview and confirm again. After a successful save, keep the note's
`id` and a distinctive name from the preview.

**Open a fresh session** in the same project. Replace `WidgetCache` with that name
in both the chat question and the terminal check.

```text
What did we decide about WidgetCache and why? Search engmem. Cite the source.
```

In your project terminal, check the answer yourself.

```bash
engmem search "WidgetCache"
```

Find your note in the results. Use the ID before `@` in place of `20260101-widget-cache`.

```bash
engmem read 20260101-widget-cache --role decisions
```

Compare the answer with **Reason** and **Source**
in the Decision Log and open the cited file or commit to verify it.

When replacing an earlier rule, choose the full save and confirm which record it replaces.

For a full task record with lessons and pitfalls, use `$engmem-save` or `/engmem.save`.
For a guided example with separate demo repositories, follow the
[Codex walkthrough](https://github.com/AlejandroKolio/engmem/blob/main/docs/walkthrough-codex.md)
or [hand a task from Codex to Claude Code and back](https://github.com/AlejandroKolio/engmem/blob/main/docs/walkthrough-handoff.md).

## Try the demo

[Install engmem](https://github.com/AlejandroKolio/engmem#quick-start) if needed. No agent or API key is required.
Engmem 0.6.0 and later include the retry demo. Check which demos your installation offers.

```bash
engmem walkthrough --help
```

**If it lists `retry`**, run this from any directory.

```bash
engmem walkthrough retry
```

**If it lists only `codex` and `handoff`** (release 0.5.0), run the
[tagged example](https://github.com/AlejandroKolio/engmem/blob/v0.5.0/scripts/demo.py)
in Bash or Zsh with Git and uv. Start outside your project in a directory with
no `engmem-demo-0.5.0` folder.

```bash
(
git clone --depth 1 --branch v0.5.0 https://github.com/AlejandroKolio/engmem.git engmem-demo-0.5.0 &&
cd engmem-demo-0.5.0 &&
uv run --isolated --locked --no-dev scripts/demo.py
)
```

Look for `order-attempts: superseded by order-retries`. The current note explains why
a retry must reuse the original `request_id` and points to `OrderBook.place_order`.

**You can stop here.** The demo removes its temporary notes and cache. The 0.5.0 fallback
leaves its checkout on disk. To [save your own decision](https://github.com/AlejandroKolio/engmem#connect-codex),
open your project in a terminal.

## Where engmem fits

Keep instructions that apply to every task, such as how to run tests, in `AGENTS.md` or
`CLAUDE.md`. The reason for reusing an order ID matters when someone changes the retry logic.
Save that decision with its source so the next agent can find it from either repository.

A text search for `request_id` finds both notes. engmem follows the link from the old decision
to its replacement and gives the agent a version it can cite. The Markdown files are
still yours to edit, search with grep or keep under version control.

## How it works

**Search before planning.** Default search ranks up to three matches for display.
The ranked section uses up to 3968 UTF-8 bytes of its 4096-byte budget. References,
warnings and the store summary get up to 4224 additional bytes. The
[full response](https://github.com/AlejandroKolio/engmem/blob/main/docs/design/contracts/output.md#the-line-explaining-a-trim-must-survive-the-trim)
fits in 8,192 bytes before the CLI line ending or MCP framing. If a result is trimmed,
narrow the query, search by full ID or open a note with `engmem read <id>`.
The agent can read just the sections it needs. In the demo, `--role decisions` limits
the second command to the decision log.

**Check the source.** A note can point to the files and commit it describes. If those files
have changed, engmem can flag them for review. You can also [trace one decision](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#replace-one-decision)
or [review possible conflicts](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#review-possible-conflicts).

**Pick up unfinished work.** If the retry test is still missing, run
`/engmem.checkpoint retry` in Claude Code. Open the same Git worktree in Codex with the same
store and run `$engmem-resume retry`. Codex can check the working tree and pick up the test
where you left off. Simulate a lost response and verify that only one order exists.

[Checkpoints](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#continue-unfinished-work)
require shell access and stay out of decision search. In manual mode, saving a decision
leaves the task open. Close it with `engmem checkpoint retry --complete REVISION`, using
the latest revision printed by checkpoint or resume.

**Inspect reuse.** In [research mode](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#daily-or-research-mode),
the agent first sketches a plan without consulting the store. A saved Reuse Log quotes the
passages that changed a decision and cites the versions the agent saw. You can check a
citation even after the original note changes.

## Supported agents

| Client | Setup | Integration |
| --- | --- | --- |
| Claude Code | `engmem install --agent claude` | Slash commands and a trigger rule |
| Codex | `engmem install --agent codex` | Skills, a trigger rule and MCP |
| OpenCode and clients that load `~/.agents/skills` | `engmem install --agent skills` (0.3.0+) | Ask the agent to use the `engmem-resume` skill for task `retry` |
| Any agent with a shell | Use the CLI in the same worktree | Ask the agent to run `engmem resume retry` and verify the note against the code |
| Copilot CLI | `engmem install --agent copilot-cli` | Skills |
| Copilot in the IDE | `engmem install --agent copilot-ide` | Prompt files and a trigger rule in the repository |
| Claude Desktop | `engmem install --agent claude-desktop` | MCP tools and prompts |
| ChatGPT | `engmem install --agent chatgpt` | Instructions for a [tunnel you configure](https://github.com/AlejandroKolio/engmem/blob/main/docs/remote-access.md) |

MCP search works without a shell. For a write, run `engmem capture show` in the
task directory if the agent has no shell and paste only the `store-key` value.
On a first save with no prior key, confirm the destination separately from the
document. [Check the MCP store](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#pin-a-client-to-one-workspace)
if the keys differ or you moved the store.

The [shared skills setup](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#shared-skills) needs a shell and works without Codex. If you used Codex with 0.2.0 or earlier, [refresh each profile first](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#shared-skills).

**Upgrading?** Refresh each client with your original install options and restart it. The [upgrade guide](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#install-and-connect-an-agent) explains how to preserve customized instructions.

Use [the CLI handoff guide](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#continue-unfinished-work) for unfinished tasks. MCP-only clients can work with saved decisions. To disconnect a client, follow the [uninstall guide](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#uninstall). Your notes stay in place.

## Privacy and limitations

By default, your notes live in `~/Developer/engmem/sessions/`. You can read and edit them
with any text editor. engmem runs locally without a database or background service.
**Your coding agent may send what it reads to its model provider.** Keep the store out of
public repositories and protect it like the source code it describes.

Saving is manual by default. Optional [capture modes](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#capture-at-milestones)
can suggest a save or checkpoint unfinished work. Neither publishes a decision.

With the templates from engmem 0.6.0 or later, the agent asks whether to publish the final document
at the end of a full save. The published 0.5.0 templates omit this final question.
After upgrading, refresh each client's instructions and restart it. The 0.6.0 quick save
treats edits as approval. Templates from 0.7.0 ask again after edits. [Direct CLI and writable MCP calls](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#who-can-write)
can publish without checking consent.

[Workspaces](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#workspaces) route projects to separate stores.
They cannot restrict what an agent with shell access can read. There is no built-in sync.

CLI and MCP searches match words by default. The [search guide](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#search)
covers exact identifiers, aliases and repository filters. The optional CLI-only
[local semantic search](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#local-semantic-search)
requires a separate model and dependencies. See [what engmem stores](https://github.com/AlejandroKolio/engmem/blob/main/docs/privacy.md)
for cache files and local logs.

## Does it help?

In a test with 100 questions about a synthetic project history, Claude Code answered
**90** correctly with engmem, **91** with guided grep over the same notes, **89** with
grep alone and **10** without history. The pre-registered analysis found no clear
accuracy or cost advantage over grep. Developer time was outside the scope of the test.

[Results and limitations](https://github.com/AlejandroKolio/engmem/blob/main/docs/evaluation.md) ·
[Evaluation protocol](https://github.com/AlejandroKolio/engmem/blob/main/docs/design/contracts/e2e.md)

## Development

From a source checkout, run the test suite with `uv`. The two required runtime dependencies are `pyyaml` and `markdown-it-py`.

```bash
uv sync --group dev
uv run pytest -q
```

[Contributing](https://github.com/AlejandroKolio/engmem/blob/main/CONTRIBUTING.md) ·
[Anatomy of engmem](https://alejandrokolio.github.io/engmem/engmem-anatomy.html) ·
[Specification](https://github.com/AlejandroKolio/engmem/blob/main/ENGMEM-SPEC.md) ·
[Design contracts](https://github.com/AlejandroKolio/engmem/tree/main/docs/design/contracts)

## License

[MIT](https://github.com/AlejandroKolio/engmem/blob/main/LICENSE) © Alexander Shakhov
