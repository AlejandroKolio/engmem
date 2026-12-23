<p align="center">
  <img alt="engmem" src="https://raw.githubusercontent.com/AlejandroKolio/engmem/main/docs/brand/engmem-logo.png" width="124">
</p>

# engmem

**Start in Claude Code. Pick up in Codex. Keep the decision for your next project.**

engmem gives your coding agents a shared memory in local Markdown files. Hand off a half-finished fix with the next test to run, then save the reason behind the fix so another project can use it.

[![PyPI](https://img.shields.io/pypi/v/engmem.svg)](https://pypi.org/project/engmem/)
[![CI](https://github.com/AlejandroKolio/engmem/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/AlejandroKolio/engmem/actions/workflows/ci.yml?query=branch%3Amain)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/AlejandroKolio/engmem/blob/main/LICENSE)

[Try it](https://github.com/AlejandroKolio/engmem#quick-start) · [Connect an agent](https://github.com/AlejandroKolio/engmem#supported-agents) · [What’s new in 0.3.0](https://github.com/AlejandroKolio/engmem/blob/main/docs/releases/0.3.0.md) · [Guide](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md) · [Privacy](https://github.com/AlejandroKolio/engmem/blob/main/docs/privacy.md)

## One timeout, two agents, one order

You're adding retries to checkout. Claude Code finds that the server can create an order even when the response never reaches the client. A retry with a new ID could place a second order. You switch agents before writing the regression test.

| When | What you type | What carries over |
| --- | --- | --- |
| In Claude Code | `/engmem.checkpoint retry` | The duplicate order risk and the missing test |
| In Codex | `$engmem-resume retry` | The saved findings and next step, with a check for changes in your working tree |
| After the test passes | `$engmem-save-quick` | A decision you can review and approve for future searches |
| In the mobile app repo, later | `engmem search "order retry request_id"` | The decision to reuse the ID and any source you recorded |

> **What Codex should check**
>
> Reuse the original `request_id`. Simulate a lost response after the server accepts the order. Retry and check that only one order exists.

A **checkpoint** belongs to the local Git worktree and store where you created it. A **saved decision** is searchable from any project using that store. You choose which findings become decisions.

## Quick start

Install from the [engmem Homebrew tap](https://github.com/AlejandroKolio/homebrew-tap). Homebrew supplies Python.

```bash
brew install alejandrokolio/tap/engmem
```

With Python 3.11+, you can also use [uv](https://docs.astral.sh/uv/) (`uv tool install engmem`) or `pipx install engmem`. Choose one method. You’ll need Git for the handoff.

**Try a handoff without an agent account.** In an existing Git repository, paste this into a POSIX shell. It uses a temporary store and leaves your working files alone.

```bash
store=$(mktemp -d)
engmem checkpoint retry --store "$store" <<'NOTE'
## Task
Retry order submission after a timeout.

## Findings
The first request may have succeeded. Reuse its request_id on retry.

## Next step
Simulate a lost response and check that only one order exists.
NOTE
engmem resume retry --store "$store"
```

Look for the `request_id` finding and the next step. If the comparison is incomplete, check the files yourself. After your next edit to a tracked file, run `engmem resume retry --store "$store"` again in the same shell.

**Connect your agents.** Run the commands for the clients you use, then start fresh sessions.

```bash
engmem install --agent claude
engmem install --agent codex
engmem doctor --agent claude
engmem doctor --agent codex
```

The demo store is separate. To hand off a real task, run `/engmem.checkpoint retry` in Claude Code. Open the same checkout in Codex and run `$engmem-resume retry`. Both agents need a shell and access to the same store. Codex may ask for permission to write outside the repository.

If you have several tasks, run `engmem checkpoints` and resume by ID. With no ID, `engmem resume` opens the newest unfinished task.

When finished, close the task with `engmem checkpoint retry --complete REVISION`, using the latest revision printed by checkpoint or resume. Saving a decision alone leaves the task open in manual mode.

**Upgrading?** Refresh each client with your original install options and restart it. The [upgrade guide](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#install-and-connect-an-agent) explains how to preserve customized instructions.

## What stays useful after the task ends?

- **The reason.** Keep the rejected alternative, the evidence and where to verify it. A later agent can read just the [decision section](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#read-export-and-write-documents).
- **The current answer.** When a decision changes, [link its replacement](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#replace-one-decision). Follow a named decision with `engmem history ID` and review possible contradictions with `engmem conflicts`.
- **The right scope.** Share a store across services or use [workspaces](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#workspaces) to separate work and personal projects.
- **Your vocabulary.** Search an identifier with `engmem search "request_id" --exact`, add aliases or try [optional multilingual search](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#local-semantic-search). Ordinary search needs no model and limits the response to 4 KB.

Saving is manual by default. [Capture modes](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#capture-at-milestones) let an agent suggest a save or checkpoint unfinished work at milestones. A sudden disconnect leaves you with the last successful checkpoint. Publishing a decision still requires your approval.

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

The [shared skills setup](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#shared-skills) needs a shell and works without Codex. If you used Codex with 0.2.0 or earlier, [refresh each profile first](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#shared-skills).

Use [the CLI handoff guide](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#continue-unfinished-work) for unfinished tasks. MCP-only clients can work with saved decisions. To disconnect a client, follow the [uninstall guide](https://github.com/AlejandroKolio/engmem/blob/main/docs/guide.md#uninstall). Your notes stay in place.

## Privacy and limitations

Your store defaults to `~/Developer/engmem`. The Markdown files are readable with any editor. engmem runs locally with two runtime dependencies, `pyyaml` and `markdown-it-py`. It needs no account, database or background service. It does not sync files between machines.

Your agent may send what it reads to its model provider. Keep secrets out of notes and stores out of public repositories. A workspace chooses a store. An agent with shell access can still read other files. [Read the privacy guide](https://github.com/AlejandroKolio/engmem/blob/main/docs/privacy.md).

## Does it help?

In a pre-registered evaluation on synthetic engineering history, Claude Code answered **90 of 100** questions correctly with engmem, **91** with the same notes plus grep and reading guidance, **89** with grep alone and **10** without history. All three question families were inconclusive under the registered rules. The experiment established no general accuracy or cost advantage over grep.

[Evaluation results and limitations](https://github.com/AlejandroKolio/engmem/blob/476e9b358ae034cf01eebc9ab845951534b8e3c5/README.md#does-it-help) · [Evaluation protocol](https://github.com/AlejandroKolio/engmem/blob/main/docs/design/contracts/e2e.md)

## Learn more

- [Codex walkthrough](https://github.com/AlejandroKolio/engmem/blob/main/docs/walkthrough-codex.md) and [cross-project decisions with two agents](https://github.com/AlejandroKolio/engmem/blob/main/docs/walkthrough-handoff.md)
- [How engmem works](https://alejandrokolio.github.io/engmem/engmem-anatomy.html) and [technical specification](https://github.com/AlejandroKolio/engmem/blob/main/ENGMEM-SPEC.md)
- [Contributing and running the tests](https://github.com/AlejandroKolio/engmem/blob/main/CONTRIBUTING.md) · [MIT license](https://github.com/AlejandroKolio/engmem/blob/main/LICENSE) © Alexander Shakhov
