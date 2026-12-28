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

- [ ] Exercise the trim boundary, including the withheld line. Test the coverage message
  when log counts agree after opposite failures. Check documented sizes against constants.
- [ ] Explain the limitation in the cost summary. Document the ranked result budget,
  trim signal, preserved notes, version references and transport boundaries across
  the README, guide, specification, design documents and both anatomy translations.
- [ ] Run focused tests on Python 3.11–3.13, the full suite with 3000 documents,
  and replay the failure matrix against the installed wheel. Compare all search
  bytes and accounting values to the baseline. Review changes before delivery.

A hard cap on the entire message would need an overflow format for citations and
errors. Keep that a separate decision. Cutting a completed message could remove
the very warning that tells a reader which source or log is incomplete.
