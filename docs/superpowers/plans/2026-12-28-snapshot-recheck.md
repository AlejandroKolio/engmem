# Acting on search evidence

The guide should tell a reader when to inspect a local change, check another
checkout or follow a successor. Preserve the existing search output and the
restriction to committed data. Inspecting a working tree with Git can run a
repository-configured file monitor.

- [x] Compare CLI and MCP stdio on synthetic checkouts. Include matching commits,
  unstaged and staged edits, moved commits, missing evidence, replacements,
  strict scope, exact queries and a result too large for the ranked budget.
- [x] Extend the covered-file test to stage a change before searching through
  both channels. Check that the guide connects the displayed signals to the
  decisions a reader has to make.
- [x] Document the limits of each signal and give next steps. Recheck the
  covered-file, snapshot, search report and documentation tests.

The two channels agreed in 17 paired cases after accounting for channel-specific
diagnostics and session hints. Staging a change did not change the recorded
commit. With a long list of repositories the result header survived,
followed by the trim marker. The `snapshot:` and `matched:` lines were omitted.
A missing comparison cannot establish that a record still applies.
