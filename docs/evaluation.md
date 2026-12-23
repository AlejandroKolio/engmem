# How well did engmem recover past decisions?

We tested whether a coding agent could answer questions about a synthetic engineering
history. The agent got 90 of 100 questions right with engmem and 91 with guided grep.
The pre-registered rules classified all three question families as **inconclusive**.

## What we compared

A separate model wrote 100 questions from the underlying facts. Claude Code ran each
question four times on Claude Opus (`claude-opus-5-5`), once per setup.

| Setup | What the agent could use |
| --- | --- |
| engmem | The notes through engmem |
| Guided grep | A folder of the same notes, grep and engmem's reading instructions |
| Grep | The same folder and grep without the instructions |
| No history | No earlier notes |

The remaining four runs tested a handoff, bringing the total to 404. One session left a
decision for a later one. The engmem run and the run that wrote plain notes succeeded.
The other two did not. This single handoff is separate from the accuracy results below.

## Correct answers

| Task | engmem | Guided grep | Grep | No history |
| --- | ---: | ---: | ---: | ---: |
| Find a past decision | 38/40 | 38/40 | 38/40 | 0/40 |
| Recognize a superseded decision | 36/40 | 36/40 | 36/40 | 10/40 |
| Read the section with the answer | 16/20 | 17/20 | 15/20 | 0/20 |
| **Total** | **90/100** | **91/100** | **89/100** | **10/100** |

A separate model (`claude-sonnet-5-5`) judged 41 answers that mentioned both the
current and outdated values. The judge could not see which setup produced each answer.

Access to the notes made a large difference in this test. The results leave open how much
the retrieval method matters. The 95% intervals still allow engmem to trail guided grep
by 10 percentage points on the first two tasks and 25 on the third. The protocol allows
a deficit of at most 5 points before a cost reduction can count as a win.

## What the runs cost

For the answering step alone, the ratios of engmem cost to guided grep cost were 0.55,
0.53 and 0.58, in the order shown above. The engmem runs also invoked
`/engmem.save.quick` after each answer. Those calls cost $4.86 in total, including $2.96
for 84 calls that found nothing new to save and $1.90 for 16 that wrote a document.

| Setup | Recorded cost for the 100 questions |
| --- | ---: |
| engmem, including saves | $17.42 |
| Guided grep | $22.89 |
| Grep | $18.52 |
| No history | $10.48 |

The grep runs received ready-made notes. We did not measure the cost of writing those
notes, so these totals cannot establish an end-to-end saving.

**Cost correction.** An earlier report put the saves at $20.43. A resumed session
reports a running total, so the calculation counted the cost of each answer twice.
[The correction](https://github.com/AlejandroKolio/engmem/pull/93) subtracts the prior
total and leaves the answering step unchanged.

See [the evaluation run](https://github.com/AlejandroKolio/engmem/pull/91) and
[the protocol and its limits](design/contracts/e2e.md) for the setup, grading and
decision rules.
