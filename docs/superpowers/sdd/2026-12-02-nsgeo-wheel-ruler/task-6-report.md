# Task 6 report: Real data and the words

Status: DONE. Commit `07191530` "Guide and README: GPS lines measure by the wheel (#262)".

## Implemented

- New `packages/nsgeo-core/tests/test_measuring_axis_real_files.py` with
  `test_file034_is_measured_by_the_wheel` (skips with "no grid2 survey" when `GRID2_LINES` is empty).
  FILE__034 is the second survey's (`grid2`), placed with `track_from_log` + `local_xy` as in
  `test_spacing_real_files.py`, opened with `Line.open` as the measuring-axis tests do. Over traces
  1204-1365 it asserts: every axis step is `1/tpm` (atol 1e-9); no carry in that span; the wheel span
  is 2.68 m (±0.01); axis length / wheel = 1 (abs 1e-9); the GPS span is 1.07 m (±0.01); GPS / wheel
  < 0.5. Indices, steps and metres along the line only.
- Guide (`docs/guide/getting-started.md`, Step 3a, the GPS-line paragraph that held the hyperbola-fit
  sentence): the old "A hyperbola fit measures along the walked distance ... fit hyperbolae away from
  stretches without RTK" is replaced by two paragraphs: fits, the box tracer and migration measure by
  the wheel; a carry is a break a fit's points or box do not cross (both refusal messages quoted
  verbatim); the drawing stays at true distance so a hyperbola can look squeezed where the GPS lags
  while its velocity is right; Even lines use the wheel too. Second paragraph: saved fits remeasured
  from their traces; one across a carry is kept and shown with "crosses a carry, so it cannot be
  measured" and cannot be applied; applied velocities never rewritten, the dialog says
  "`<who>` now gives `<v>`" (example given in the dialog's own `who` format); no traces per metre →
  "Measured by the GPS: this line has no traces per metre." There is no separate velocity-fit section
  in the guide; this paragraph was the only place describing fits on GPS lines, and it had become wrong.
- README M17c entry: **Plan D: the wheel as the ruler** ([#262]), built here and awaiting its
  walkthrough, with a one-sentence summary; `[#262]` link reference (issues/262; #262 is an open
  issue, not a PR) added after `[#261]`.
- Spec status line: "...2026-12-02; built on the branch, awaiting its walkthrough." (rewrapped).

## Measured numbers (FILE__034, grid2)

- 1741 traces, 60 traces/m. Fixes at 1180, 1204, 1365 in that neighbourhood.
- Traces 1204-1365: wheel/axis 2.6833 m; GPS 1.0667 m; GPS ÷ wheel 0.398.
- Axis step max deviation from 1/60 over the span: 5.7e-14.
- One carry on the line, at step 1203 (1203→1204), just before the span; same as `gap_steps`.

## TDD evidence

`measuring_axis()` already existed (Task 1), so the test could not be RED against the code itself. To
show it discriminates, a temporary copy of the test ran with `axis` replaced by `distance_along()`
(no carries): it FAILED on the step assertion (steps 0.006626 m against 1/60 = 0.016667 m), while the
real test PASSED in the same run. The temporary copy was deleted.

## Tests and results

- Real-data + axis: `test_measuring_axis_real_files.py`, `test_spacing_real_files.py`,
  `test_measuring_axis.py`: 20 passed (data present, nothing skipped).
- Core + pure: 2409 passed, 11 skipped, 3 xfailed (6 min).
- Lint: ruff check all passed; ruff format 344 files already formatted.

## Files changed

- `/home/jameszd/Documents/GitHub/nsgeo/.worktrees/nsgeo-m17c-wheel-ruler/packages/nsgeo-core/tests/test_measuring_axis_real_files.py` (new)
- `/home/jameszd/Documents/GitHub/nsgeo/.worktrees/nsgeo-m17c-wheel-ruler/docs/guide/getting-started.md`
- `/home/jameszd/Documents/GitHub/nsgeo/.worktrees/nsgeo-m17c-wheel-ruler/README.md`
- `/home/jameszd/Documents/GitHub/nsgeo/.worktrees/nsgeo-m17c-wheel-ruler/docs/superpowers/specs/2026-12-02-nsgeo-wheel-ruler-design.md`

## Self-review

- Privacy: no coordinates or site name in the test, docs, commit message or this report; `local_xy`
  uses the first fix only to build a local frame, and nothing about it is asserted.
- Copy strings in the guide match the code verbatim (`profile_dock.py` constants,
  `CROSSES_CARRY_FIT`, the dialog's `"{who} now gives {v:.4f}"`).
- "Too low" for a GPS-lag velocity: a squeezed x shortens the hyperbola's horizontal distances, so a
  fit reads a lower velocity; consistent with spec §1.
- The trim-section sentence "Processing still uses the line's Spacing" is left alone: still true
  (True distance → wheel with carries; Even → plain wheel).

## Concerns

- None blocking. The example dialog line in the guide (`L12's fit at 18.0 ns now gives 0.0912`) is
  illustrative; the line label and numbers are made up.
