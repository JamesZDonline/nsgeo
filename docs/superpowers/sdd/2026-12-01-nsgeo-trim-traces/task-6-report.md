# Task 6 report: finding the spin traces (core)

## Implemented
`packages/nsgeo-core/src/nsgeo/suggest.py` (pure numpy, new public module `nsgeo.suggest`): `REPEAT_FACTOR`, `REPEAT_MIN_TRACES`, `REPEAT_BRIDGE`, `MARK_SNAP`, `SKIP_BELOW_BREAK = 10`, `Suggestion`, `step_change`, `find_repeats`, `skip_rows_for` (raw first-break row + 10, via `first_break_row`; the data is cast to float first, because `abs` on raw unsigned ints gave a wrong break).
README public-API section added; `suggest` added to `EXPECTED_PUBLIC` in `test_public_api.py`.

Method: quiet step = change < 0.35 x median; each run needs >= 10 quiet steps on its own, THEN runs at most 2 loud steps apart merge (the other order found false runs, e.g. 26-41 on FILE__011). A run of steps i..j covers traces i..j+1. Squeezes that overlap/touch a run fold in; others stand alone ("squeezed by the GPS"; adjacent squeeze stretches are joined).

## Real-data suggestions (skip_rows = first break + 10, marks from DZX)
- FILE__016 (skip 54): 355-421, "67 near-identical traces; operator marks at 354 and 421". Single run, no bridge needed.
- FILE__028 (skip 55): 842-921, "80 near-identical traces; operator mark at 841". Only suggestion by content. Mark 836 is 7 away; 841 is 2 away from 843.
- FILE__011 (skip 54): 31-41, "11 near-identical traces". Nothing near mark 652.
- FILE__028 second spin (1283-1352): NOT found by content at 0.35 (at 0.5 only 1283-1294 and 1339-1349 appear). With Plan A's `squeezed()` from the GPS it gives 1282-1353, "squeezed by the GPS". Test asserts exactly that.

## Constants
None changed. Two deviations from the brief, for your decision:
1. FILE__011 gives 31-41, not 31-42: with skip = break+10 (54) the 42nd trace's step is no longer quiet (rows 40-54 included it). Pinned 31-41. Break+10 kept because skip 40-49 adds false runs at the end of FILE__028 (1656-1671).
2. Mark snapping: the start edge snaps to mark+1, the end edge to the mark itself. The brief wants Suggestion(355, 421) with marks 354 and 421 named; snapping the start to 354 would contradict that. 842 on FILE__028 is the same rule.
Also: "ten repeated traces" boundary is taken as 10 quiet steps (11 traces), matching the measured reference; 9 quiet steps are not found.

## Results
- New: 19 tests (14 synthetic, 5 real) + public API: 38 passed in those three files.
- Full core+pure: 2350 passed, 11 skipped, 3 xfailed (358 s). ruff check/format clean; mypy clean.
- TDD: RED = `ModuleNotFoundError: nsgeo.suggest` at collection. First GREEN pass had 5 failures (two wrong synthetic test numbers; the unsigned-int first break; merge-before-filter producing extra runs), fixed, then all green.

## Files
suggest.py, test_suggest.py, test_suggest_real_files.py, README.md, test_public_api.py, this report.

## Self-review / concerns
- Mark+1 start rule and FILE__011 31-41 (above) are judgment calls.
- A snap that would invert a stretch is ignored.
- A zero median (flat record) returns no content suggestions.
- Marks list is unsorted-safe; two marks could both be near one edge: nearest used.
- progress.md was already modified before this task; not committed by me.

## Fix round 1: nothing outside the line
Problem: a mark past the end (or below 0) could snap an edge outside `[0, n_traces-1]` (e.g. run 35-49, mark 51 gave 35-51).
Change: `find_repeats` drops marks outside `[0, n-1]` before snapping (no snap, no mention in the reason), and clips squeezed stretches to the line (dropping any wholly outside). The snap's existing "do not invert" guard now also rejects an out-of-line start (mark+1 beyond the end).
Tests first (RED: 3 of the 4 new tests failed; the start-snap guard test is a guard that cannot be reached with a 10-step run): mark beyond the end, negative mark, start snap cannot leave the line, squeezes clipped.
Command: `pytest packages/nsgeo-core/tests/test_suggest.py packages/nsgeo-core/tests/test_suggest_real_files.py packages/nsgeo-core/tests/test_public_api.py -q` -> `42 passed in 0.59s`. ruff check: all passed; ruff format: 337 files already formatted; mypy: no issues in 60 source files. Real-data results unchanged.
