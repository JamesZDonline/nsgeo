# SDD ledger — plan: docs/superpowers/plans/2026-12-02-nsgeo-wheel-ruler.md

Spec: docs/superpowers/specs/2026-12-02-nsgeo-wheel-ruler-design.md (approved 2026-12-02).
Worktree .worktrees/nsgeo-m17c-wheel-ruler, branch nsgeo-m17c-wheel-ruler, from origin/main 1f43136a.
Implementer and reviewer: Opus (as for Plan C). Briefs, reports and this ledger live here and are committed;
review packages go to the git-ignored .superpowers/sdd/ workspace.

## Setup (2026-12-02)

- Real-data links: every entry of the main checkout's tests/data/local linked in (33 entries); real-data spacing tests 7 passed.
- .venv-tools made with ruff 0.17.1, mypy 2.4.0 (CI's pins). Lint baseline clean.

## Pre-flight scan

| Tasks | Shared | Found |
|---|---|---|
| 1 → 2 | `Line.measuring_axis()`: `metres`, `carries` (n−1) into `line_record` | consistent |
| 1 → 3 | `carries` (n−1) into `refit`/`fit_at_zero` | consistent; Task 3 checks crossing itself from the flags |
| 1 → 4, 5 | `measuring_axis`, `by_gps`, `crosses_carry` | consistent |
| 3 → 4, 5 | `fit_at_zero(..., carries=)`, `CROSSES_CARRY_FIT` | consistent |
| 4 ↔ 5 | copy strings; both show a saved fit across a carry | consistent: both use `CROSSES_CARRY_FIT` |
| 1 ↔ 4 | `trace_axis.py` (Task 1 moves `wheel_with_carries`), Trim mode drawing | Task 4 does not touch it; consistent |
| 1 | tests vs code | consistent |
| 2 | Even test "as before" vs spec §4.1 plain wheel | consistent: Even already migrates at the header's 1/tpm |
| 3 | "always refits" vs existing identity tests | expected churn, noted in the step |
| 4 | `_fit_t0_at_line_zero` shortcut dropped | consistent with Task 3 |
| 5 | `fits_at_line_zero` returns stored fits unmeasured when the line's zero is unknown | see ruling R1 |
| 6 | real-data test location | consistent |

- Ruling R1: when a line's time zero is unknown, `fits_at_line_zero` keeps returning the stored fits as they are (GPS-measured for old GPS fits) — a line whose zero cannot be found cannot be loaded or processed either, so there is nothing to apply it to — cost if wrong: an old GPS fit shows its GPS velocity in that rare case.

## Tasks

- Task 1: dispatched (BASE 9aa01719), Opus implementer.
- Task 1: implementer DONE_WITH_CONCERNS (0584729f). Concerns accepted: public API/README table additions (required by boundary tests); trace_axis re-exports wheel_with_carries; reversed test uses a flipping TrackPlacement subclass. Ruling R2: an Even GPS line with no traces per metre falls back to its GPS distance with by_gps=True — spec §4.1's no-calibration rule applies to every GPS line — cost if wrong: one message wording. Review dispatched (Opus).
- Task 1 review (Opus): ✅ spec, Approved, 0 Critical/Important, 4 Minor. Controller sent Minor 1 (by_gps true on degenerate lines with valid tpm; Task 4's message depends on it) and Minor 2 (Even branch, duplicated sign rule) back to the implementer; Minor 3 (fixture is a lag, not a squeeze) optional; Minor 4 (nested clamps) parked as cosmetic.
- Task 1 fix round 1 (a0eb3829): re-review (Sonnet) Approved, all 3 fixed, no new issues.
- Task 1: complete (commits 9aa0171..a0eb382, review clean; Minor 4 cosmetic parked)
- Task 2: dispatched (BASE a0eb3829), Opus implementer.
- Task 2: implementer DONE_WITH_CONCERNS (e1b356cf). Concerns accepted: QGIS test test_plugin_session_gps_grids.py updated to the measuring axis (intended); huge-jump plain path ignores gaps (pre-existing); Even lines get no gap_after (spec §4.1). Review dispatched (Opus).
- Task 2 review (Opus): ✅ spec, Approved, 0 Critical/Important, 4 Minor. Parked for the final fix wave: Minor 1 (two test_gate tests still assert distance_along under old names; pass only because that fixture's GPS equals the wheel — repoint at measuring_axis), Minor 3 (test_gate imports test_measuring_axis privates; spy helper duplicated). Minor 2 (gap_after dtype unchecked, consistent with siblings) and Minor 4 (pre-existing plain paths) accepted.
- Task 2: complete (commits 71d3a04..e1b356c, review clean; 2 Minor parked for the final wave)
- Task 3: dispatched (BASE d807567a), Opus implementer.
- Task 3: implementer DONE_WITH_CONCERNS (030a95fe). Tests in test_velocity_fit.py (test_fit.py is the grid fit). Ruling R3: the 36 velocity-dialog test failures (fake straight-line `_stored` points no longer refit to their stored numbers) are the intended contract change and are Task 5's to fix — Task 5 rebuilds `_stored` from real hyperbola points before its RED step — cost if wrong: the branch has red QGIS dialog tests between Task 3 and Task 5. Ruling R4: the import cycle (fresh `import nsgeo.velocity_fit` fails) dates from Plan A's ae83d64a and is on main; `import nsgeo` works and is how everything loads — out of scope; mention to the author as a follow-up issue — cost if wrong: none for users. Concern 3 (tracer fits refit from the first click as apex guess) left to the reviewer. Review dispatched (Opus).
- Task 3 review (Opus): ✅ spec, Approved, 0 Critical/Important, 5 Minor. Tracer concern refuted with a round-trip script (tracer fits are saved from the same x[0]-guess fit refit makes; bit-identical over 15 cases) — the report's "may show slightly different numbers" is wrong. Carried to Task 4: Minor 2 (always refitting costs ~15 ms per saved fit per click in `_saved_velocity_curves`; cache the remeasured fits per repaint inputs). Carried to Task 5: dialog's fallback shows stored numbers beside a failure text; for a carry-crossing fit they must not read as usable. Parked for the final wave: Minor 3 (`carries` length unchecked in refit), Minor 4 (slice rule written twice; comment), Minor 5 (thin renamed test). R4 confirmed: ae83d64a is on origin/main (via #260).
- Task 3: complete (commits d807567..030a95f, review clean; 3 Minor parked, 1 carried to Task 4, 1 to Task 5)
- Task 4: dispatched (BASE after this ledger commit), Opus implementer.
- Task 4: implementer DONE_WITH_CONCERNS (9fab832d). Concern 1: grid dialog's 13 failures are under R3 too (R3's 36 = 23 velocity_dialog + 13 grid_velocity_dialog; Task 5 names both files). Concern 2 (two existing tests updated to the contract; `_velocity_axis` refuses a closed site) accepted. Concern 3 (the just-saved fit refit each repaint, one fit) accepted. Concern 4 (`_fit_t0_at_line_zero` label shows stored t0 for a carry-crossing applied fit) carried to Task 5 with the dialog flagging. Review dispatched (Opus).
- Task 4 review (Opus): ✅ spec, Needs fixes — Important 1: `test_the_remeasured_saved_fits_follow_a_new_fit_and_a_trim` is vacuous (the just-saved state refits outside the cache every repaint; a trim-ignoring cache still passed, proven by probe). Fix round 1 → implementer.
- Task 4: minor (deferred): axis rebuilt up to 4× per repaint; the "once per repaint" comment is untrue — pass the axis through.
- Task 4: minor (deferred): `_saved_fit_state` matches the carry failure by `str(exc) == CROSSES_CARRY_FIT`; a ValueError subclass in core would be sturdier.
- Task 4: minor (deferred): `_curve_traces` docstring stale (GPS lines now get wheel metres).
- Task 4: minor (deferred): the override label shows a carry-crossing applied fit's stored t0 unflagged → Task 5 (dialog flagging).
- Task 4: minor (deferred): `axis = self._velocity_axis(); fit_at_zero(..., axis.metres, ..., axis.carries)` repeated 4×; a `_measure(fit, zero)` helper.
- Task 4: fix round 1/5 (1 addressed, 0 open — vacuous cache test now counts only the cache's calls and fails with trims left out of the key; commits 9fab832..fa3d347). Re-review (Sonnet) Approved.
- Task 4: complete (commits a124e08..fa3d347, review clean; 5 Minor deferred, 1 of them to Task 5)
- Task 5: dispatched, Opus implementer. Carried in: R3 (both dialog test files' 36 failures; rebuild `_stored` from real hyperbola points first), the dialog's fallback must not show a carry-crossing fit's stored numbers as usable, the override label's stored t0 for a carry-crossing applied fit.
- Task 5: implementer DONE_WITH_CONCERNS (40418319 fixtures, b240a023 dialog). 39 pre-existing failures, not 36 (3 more in the line dialog file); zero-σ test now injects a measured σ of 0. Concern 2 (unknown zero: stored fit shown/appliable) is R1. Concern 1 (core `applied_fit_note` says "measured from the current time zero") left to the reviewer against spec §4.3's "neutral about the cause". Review dispatched (Opus).
- Task 5 review (Opus): ✅ spec, Needs fixes — Important 1: the flag cell's core `applied_fit_note` ("measured from the current time zero") names the wrong cause when only the ruler changed. Ruling R5: fix it in core velocity_fit.py (outside the brief's files) — spec §4.3 says neutral about the cause — cost if wrong: one string.
- Ruling R1 revised (R6): even when a line's time zero is unknown, a saved fit whose points span a carry is marked unusable (`crosses a carry, so it cannot be measured`) in the dialog and dock label — the carry check needs no zero, and §4.3 says "cannot be applied" without exception — cost if wrong: one more branch. Stored numbers of other fits stay as they are when the zero is unknown.
- Task 5: minor (deferred): disagreement-exclusion branch, carry delete-prompt wording and the rms "—" cell untested.
- Task 5: minor (deferred): stale comments at velocity_dialog.py ~443, ~684 ("belong to another time zero").
- Task 5: minor (deferred): sorting by v/rms orders a carry fit by its hidden stored numbers.
- Task 5: minor (deferred): `synthetic_metres` relies on fixtures' GridPlacement matching, unasserted.
- Task 5: fix round 1/5 (2 addressed, 0 open — applied-fit note neutral ("now measures"); carry found without a zero via core `fit_crosses_carry`, shared with refit; commits b240a02..be30501). Re-review (Sonnet) Approved.
- Task 5: minor (deferred): the dock's read-out right after Save fit shows the stored fit when the zero is unknown (outside R6's dialog + label scope).
- Controller check after Task 5's fix: core + pure 2408 passed, 11 skipped, 3 xfailed.
- Task 5: complete (commits 222bbd0..be30501, review clean; 5 Minor deferred)
- Task 6: dispatched, Opus implementer.
- Task 6: implementer DONE (07191530). FILE__034 (grid2) 1204–1365: axis 2.6833 m, all steps 1/60; GPS 1.0667 m (0.398). Only carry at step 1203. Review dispatched (Sonnet; small docs + one test).
- Task 6 review (Sonnet): ✅ spec, Approved, 0 Critical/Important; 2 Minor (placeholder dialog label in the guide; real-data helper assumes a quality-4 fix) deferred.
- Task 6: complete (commits 2b5b2d4..0719153, review clean)
- Final whole-branch review: dispatched (Opus), package 1f43136a..HEAD.
- Final review (Opus): Ready to merge with fixes; 0 Critical/Important, 4 Minor; deferred-minor triage done. Fix wave (one fixer, Opus): Task 2 Minor 1 (two gate tests on old contract), Minor 1 (neutral unusable-fit wording + stale comments), Minor 2 (tracer on a squeezed line test), Task 4 stale comment/docstring. Left for later, to tell the author: survey-tree tooltip shows old GPS fits' stored v "as measured when saved"; grid dialog refits every fit on open (~16 ms each). Rest of the deferred minors: can wait (per triage).
- Final fix wave (0c6cd2f..93b0f47): re-review (Sonnet) Approved, items 1–4 addressed. Tracer test uses HARD_SQUEEZED (0.2): at 0.4 it could not fail (the GPS-measured 0.04 m/ns is inside the tracer's range). Minor (deferred): the test's dependence on V_MIN_M_NS = 0.03 is stated only in words.
