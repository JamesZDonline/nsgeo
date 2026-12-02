# Task 10 report: guide, README, walkthrough checks

Status: DONE_WITH_CONCERNS.

## What I wrote
- `docs/guide/getting-started.md`: a "Trimming traces" section before Step 7 (what spin filler is, the button, exclusivity, outlines, strip, Trim/Keep/Undo, drag to mark and to move an edge, off-state behaviour, the where-it-goes table, saving, the field tip). A sentence on the button in the Profile panel bullet links to it. Task 4's carry passage already points at Trim traces and still fits; I did not change it.
- `README.md`: in the M17c "In progress" bullet, "Planning, probably in two plans." stays (Plan A is not on this branch), and a "Plan C: Trim traces (#241)" sentence follows, with the link reference.
- Spec: FILE__011 is 31-41 in the §1 table, §7.1 and the §9 walkthrough line, with a note that rows skipped = first break + 10.
- `walkthrough-checks.md`: T1-T30, including all five flagged items.

## Tape-line search
Ran the spin finder (with DZX marks) over FILE__001-010. Nine give nothing. FILE__008 gives traces 39-49 (11 traces, no mark), near the start, most likely a pause, not a carry. FILE__007 has one mark at 634. No tape line has a clear carry-and-spin. T16 says this and asks the author to judge 39-49.

## Checks against the code
- UI strings checked: strip title, foot, states, kinds, "all decided", `{n} to check`, chip, trimmed and suggested read-outs. All match.
- Spec said FILE__028's first spin is 843-921; the code gives 842-921 (the mark at 841 starts it; progress ruling). The checks use 842. I left the spec's 843 alone (the brief did not ask).
- Facts not read from code, taken from the spec: Trim traces greyed while a cut is open; Undo on a kept row brings the suggestion back; slice rebuild after a trim. T30 (0.4.0 refuses) is untried.

## Verification
Lint clean (ruff check and format). `test_public_api`, `test_release_docs`, `test_plugin_boundary`: 32 passed. I did not run core+pure or QGIS tiers: this task changes only docs.

## Concerns
- The README sentence says "built here and awaiting its walkthrough"; reword at merge.
- The walkthrough names no survey 2 lines, since the Task 4 report does not list them.

## Fix round 1
The spec said FILE__028's first spin was 843–921 in §1 and §7.1, while the code and T11 say 842–921. I changed both spec places to 842–921, each with a note that the operator mark at 841 starts it: the start snaps to the mark plus one (the Task 6 ruling). The walkthrough checks already said 842, so they are unchanged.
