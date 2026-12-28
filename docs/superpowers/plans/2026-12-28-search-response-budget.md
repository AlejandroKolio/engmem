# Search response size and cost coverage · A5

**Goal** — Give integrations an accurate byte budget and make incomplete cost records
visible. Keep the search format, ranking, log schemas and calculations unchanged.

## Measurements at ea80e29

- [x] Compare ordinary CLI, MCP and read-only MCP with identical synthetic stores before
  and after warning aggregation. Measure UTF-8 bytes before replacing temporary paths.
  Compare decoded text separately from stderr, the CLI newline and the JSON-RPC frame.
- [x] Block writes to each log and version storage in disposable profiles. Verify
  individual responses against actual appended rows and the session summary. Reproduce
  a cost failure followed by a telemetry failure and reverse the order.

A ranked result of 3968 bytes plus 117 bytes of version references and a 40-byte
scoreboard produced 4125 bytes of text and 4126 bytes on CLI stdout. When different
writes failed on two searches, both logs had one row. The summary counted 442 of
874 delivered bytes. Equal counts cannot establish completeness.

## Implementation and verification

- [x] Exercise the trim boundary, including the withheld line. Test the coverage message
  when log counts agree after opposite failures. Check documented sizes against constants.
- [x] Explain the limitation in the cost summary. Document the ranked result budget,
  trim signal, preserved notes, version references and transport boundaries across
  the README, guide, specification, design documents and both anatomy translations.
- [x] Run focused tests on Python 3.11–3.13, the full suite with 3000 documents,
  and replay the failure matrix against the installed wheel. Compare all search
  bytes and accounting values to the baseline. Review changes before delivery.

A hard cap on the entire message would need an overflow format for citations and
errors. Keep that a separate decision. Cutting a completed message could remove
the very warning that tells a reader which source or log is incomplete.

## Verification

The final tests on ea80e29 found nine mismatches in documentation and cost wording.
The three boundary cases already passed. On the candidate all twelve checks passed.
The installed wheel reproduced 37 search responses, 24 summary totals and seven log
read errors. The 196 measurements across four revisions reproduced the earlier sizes.

At f805c11 the full suite on macOS and Python 3.11 passed 5093 tests with two
Windows-only skips. Use an environment installed from this checkout for doctor
to compare the same builds. With parallel workers use a short unique base directory
under the system temp root outside Git. Set TMPDIR to that short root and use
a fresh child as --basetemp. This keeps the 160-byte end-to-end path invariant
and lets the snapshot tests exercise a directory outside a checkout.
