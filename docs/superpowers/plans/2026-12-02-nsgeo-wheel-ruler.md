# The Wheel as the Ruler (M17c Plan D) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On GPS lines, velocity fits, the velocity-box tracer and migration measure along-line distance by the wheel, with carries as breaks.

**Architecture:** One measuring axis per line, built in core (`Line.measuring_axis()`): the wheel with carries for a GPS line on True distance, the plain wheel for an Even GPS line, `distance_along()` for everything else. The plugin's velocity work reads it in one place (`ProfileDock._velocity_axis`), the gate hands it (with its carry flags) to migration, and saved fits are always measured from their clicked traces with it.

**Tech Stack:** Python 3.9+, numpy (core is numpy-only), PyQt via QGIS for the plugin, pytest.

**Spec:** `docs/superpowers/specs/2026-12-02-nsgeo-wheel-ruler-design.md` (approved 2026-12-02). Read it first; this plan argues from it.

## Global Constraints

- **Before Task 1 (controller).** Link every entry of the main checkout's
  `packages/nsgeo-core/tests/data/local/` into this worktree's (only `README.md` is there now), or every
  real-data test silently skips. Make `.venv-tools` (ruff, mypy) as the laptop memory note says. Never
  commit either.
- **Privacy:** "I'm fine with it as long as there are no coordinates and the site name isn't added."
  No real coordinate and no site name in any committed file, test, docstring, commit message or report.
  Real-data tests read `tests/data/local/` (gitignored) and assert only on trace indices, counts, steps
  and metres along a line. Synthetic GPS uses the existing made-up place (lat 45.2, lon 10.5,
  EPSG:32632; `tests/dzg_data.py`).
- **Trace numbers never change.** Fits store and show original 0-based trace numbers.
- **What stays on the GPS** (spec §2): placing the line, finding carries (`gap_steps`), drawing at true
  distance, the hover read-out's "m along", "X m selected", a pick's `distance_m`, line lengths,
  destagger's Measure. Do not route any of these through the measuring axis.
- **Applied velocities are never rewritten** (`VelocitySource`, `SourceFit`): only flagged.
- **Copy, verbatim:**
  - Dots across a carry (read-out): `These points cross a carry, where the cart was lifted; a fit stays on one side of it.`
  - Traced box across a carry (box note): `This box crosses a carry, where the cart was lifted; draw it on one side.`
  - Saved fit across a carry (dialog and dock): `crosses a carry, so it cannot be measured`
  - GPS line with no traces per metre (velocity note): `Measured by the GPS: this line has no traces per metre.`
  - The velocity dialog's changed-fit note: `{who} now gives {v:.4f}` (the old ` (time zero changed)` suffix goes).
- **Platforms and tools:** commands from the worktree root.
  - Core + pure: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv/bin/python -m pytest packages/nsgeo-core/tests packages/nsgeo-qgis/tests/pure -q -p no:cacheprovider -p no:xonsh`
  - QGIS files: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src packages/nsgeo-qgis/scripts/qgis_tests.sh <files> -q -p no:cacheprovider`. Add `-m real_data` for that tier. **Never run the whole QGIS tier.**
  - Lint: `.venv-tools/bin/ruff check . && .venv-tools/bin/ruff format --check .`
  - Types: `.venv-tools/bin/mypy --config-file packages/nsgeo-core/pyproject.toml --follow-imports=silent packages/nsgeo-core/src/nsgeo`
  - Core stays numpy-only. CI runs the QGIS tier under `QT_QPA_PLATFORM=offscreen` with smaller fonts
    than the laptop: never assert on pixel sizes that depend on font metrics.
- **Git:** add files by name, never `.venv-tools`. Never bare `git stash`. Commit messages in the style
  of `git log`, ending with `(#262)`, with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`;
  commit with `git -c user.name=JamesZDonline -c user.email=jameszim.dau@gmail.com`. Do not push.

## Review Focus

1. **A GPS line set to Even whose GPS is squeezed.** Its fit reads the wheel's velocity, not the GPS's
   (spec §4.1). Test in Task 1 (axis) and Task 4 (dock read-out).
2. **Low traces per metre** (below 18) with a 0.5 m carry: migration still leaves the carry empty, not
   interpolated (spec §4.4). Test in Task 2.
3. **Trimmed traces next to a carry.** The record is compacted; the carry flag must survive compaction
   onto the step between the kept neighbours, alongside `trace_index`'s trim gap. Test in Task 2.
4. **A saved fit made before this, across a carry.** It is shown, flagged, and cannot be applied; it is
   not deleted (spec §4.3). Tests in Task 3 (core), Task 4 (dock) and Task 5 (dialog).
5. **A reversed GPS line** (distance falling). The axis runs the same way as `distance_along()`, so
   fits on reversed lines read the same velocity as forwards. Test in Task 1.

---

### Task 1: The measuring axis in core

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/geometry/spacing.py` (gains `wheel_with_carries`, `MeasuringAxis`)
- Modify: `packages/nsgeo-core/src/nsgeo/model/survey.py` (`Line.measuring_axis`)
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/trace_axis.py` (import `wheel_with_carries` from core; delete its copy)
- Test: `packages/nsgeo-core/tests/test_measuring_axis.py` (new); `packages/nsgeo-qgis/tests/pure/test_pure_trace_axis.py` (keeps passing, imports adjusted if needed)

**Interfaces:**
- Produces:
  - `nsgeo.geometry.spacing.wheel_with_carries(distance, traces_per_metre) -> tuple[np.ndarray, np.ndarray] | None`, moved unchanged from `trace_axis.py`.
  - `@dataclass(frozen=True) class MeasuringAxis` in `spacing.py`: `metres: np.ndarray` (n,), `carries: np.ndarray` (n−1,) bool, True where the step from trace i to i+1 is a carry; `by_gps: bool`, True only for a GPS line measured by its GPS for want of traces per metre. Method `crosses_carry(self, first: int, last: int) -> bool`: any carry between traces `min(first,last)` and `max(first,last)` (indices clamped to the line).
  - `Line.measuring_axis() -> MeasuringAxis`. Raises `ValueError` exactly where `distance_along()` does.

- [ ] **Step 1: Write the failing tests** in `test_measuring_axis.py`, using the synthetic GPS helpers (`tests/dzg_data.py`, `tests/synthetic.py`) and the existing Plan A / Plan C carry fixtures as models:
  - `test_a_gps_line_on_true_distance_is_measured_by_the_wheel_with_carries`: a GPS line at 60 traces/m whose GPS covers 0.4 of the wheel over traces 100–260 and has one carry; `axis.metres` steps are `1/60` (to 1e-9) everywhere but the carry step, which equals the carry's `distance_along()` step; `axis.carries` is True only there; `by_gps is False`.
  - `test_an_even_gps_line_is_measured_by_the_plain_wheel`: the same line with `even=True`; every step is `1/60`, `carries` all False, `metres[0] == distance_along()[0]`.
  - `test_a_reversed_gps_line_runs_the_same_way`: distance falling; `metres` falls; step sizes as forwards.
  - `test_a_gps_line_with_no_traces_per_metre_is_measured_by_its_gps`: `metres` equals `distance_along()`, `by_gps is True`, `carries` from `gap_steps`.
  - `test_a_tape_line_is_measured_as_before`: `metres` equals `distance_along()`, no carries, `by_gps is False`.
  - `test_crosses_carry`: carry after trace 300 → `crosses_carry(290, 310)` True, `crosses_carry(310, 290)` True, `crosses_carry(301, 320)` False, `crosses_carry(280, 300)` False.

- [ ] **Step 2: Run them; expect FAIL** (no `measuring_axis`).

- [ ] **Step 3: Implement.** Move `wheel_with_carries` into `spacing.py`; `trace_axis.py` imports it (Trim traces' drawing unchanged). Add `MeasuringAxis`. `Line.measuring_axis()` branches on `isinstance(placement, TrackPlacement)` and `placement.even`. The Even wheel starts at `distance_along()[0]` and runs its way (same sign rule as `wheel_with_carries`). A `None` from `wheel_with_carries` falls back to `distance_along()` with `gap_steps` carries and `by_gps=True`.

- [ ] **Step 4: Run core + pure; expect PASS.** Lint and mypy clean.

- [ ] **Step 5: Commit** `Core: the measuring axis, the wheel for GPS lines with carries as breaks (#262)`.

### Task 2: Migration by the wheel, carries carried

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/processing/base.py` (`Radargram.gap_after`)
- Modify: `packages/nsgeo-core/src/nsgeo/model/gate.py` (`line_record`, `kept_radargram`)
- Modify: `packages/nsgeo-core/src/nsgeo/processing/migration.py` (`MigrateFk.apply`)
- Test: `packages/nsgeo-core/tests/test_gate.py`, the migration test file (`grep -l MigrateFk packages/nsgeo-core/tests`), `packages/nsgeo-core/tests/test_processing_base.py`

**Interfaces:**
- Consumes: `Line.measuring_axis()`, `MeasuringAxis` (Task 1).
- Produces: `Radargram.gap_after: np.ndarray | None` — (n_traces−1,) bool, True where the step after trace i is a carry. Validated like `trace_x_m`. `compact(keep)` maps it so the step between two kept neighbours is True if any original step between them was; `expanded()` drops it (as it drops `trace_x_m`). `kept_radargram(line, profile, *, trace_x_m=None, gap_after=None)`.

- [ ] **Step 1: Write the failing tests:**
  - `test_a_gps_line_record_carries_the_wheel_and_its_carries` (test_gate): `line_record` of the Task 1 GPS line has `trace_x_m == line.measuring_axis().metres` and `gap_after == axis.carries`.
  - `test_an_even_gps_line_record_is_as_before` (test_gate): no `trace_x_m`, no `gap_after`.
  - `test_compact_keeps_a_carry_between_kept_neighbours` (test_processing_base): carry after trace 5, keep all but 4–7 → the step between kept traces 3 and 8 is flagged; other steps not.
  - `test_migration_keeps_a_carry_at_low_traces_per_metre`: a record at 10 traces/m whose `trace_x_m` is the wheel with one 0.5 m carry after trace 20, and `gap_after` flagged there. First assert the hazard: `gap_steps(trace_x_m)` finds no gap. Then monkeypatch `nsgeo.processing.migration.resample_even` with a wrapper that records its `gap_after` argument and calls through; after `MigrateFk(0.1).apply(rg)` the recorded flags are True at step 20 and False elsewhere.
  - `test_a_squeezed_gps_line_migrates_as_a_tape_line`: a GPS line with no carries whose GPS is squeezed; `MigrateFk().apply(line_record(line))` equals (allclose) the same data migrated as a plain record at `dx_m = 1/tpm`.

- [ ] **Step 2: Run them; expect FAIL.**

- [ ] **Step 3: Implement.** `line_record`: for a `TrackPlacement` not `even`, `axis = line.measuring_axis()` and pass `trace_x_m=axis.metres, gap_after=axis.carries`. `MigrateFk.apply` forces gaps where `rg.gap_after` is True, OR-ed with the existing `trace_index` jump flags, into `resample_even(..., gap_after=...)`. `resample_even` itself is unchanged.

- [ ] **Step 4: Run core + pure; expect PASS.** The gate invariant test (`tests/pure/test_pure_gate_invariant.py`) still passes.

- [ ] **Step 5: Commit** `Migration: GPS lines migrate by the wheel; carries reach the resample (#262)`.

### Task 3: Saved fits measured with the axis

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/velocity_fit.py` (`refit`, `fit_at_zero`)
- Test: `packages/nsgeo-core/tests/test_fit.py`

**Interfaces:**
- Consumes: `MeasuringAxis` (Task 1).
- Produces:
  - `refit(fit, distance_m, zero_ns, left_out=(), carries=None)` and `fit_at_zero(fit, distance_m, zero_ns, left_out=(), carries=None)`. `carries` is the axis's flags or None. Both raise `ValueError(CROSSES_CARRY_FIT)` when the fit's remaining points span a carry.
  - `CROSSES_CARRY_FIT = "crosses a carry, so it cannot be measured"` in `velocity_fit.py`.
  - `fit_at_zero` **always** refits (the shortcut that returned the stored fit unchanged goes): a saved fit is a record of clicked traces, measured each time with the ruler it is given. Remeasured values are not saved back.

- [ ] **Step 1: Write the failing tests:**
  - `test_a_saved_gps_fit_reads_the_wheel_velocity`: a `StoredFit` whose points were made on a squeezed GPS distance (v stored ≈ 0.4 × true); `fit_at_zero(fit, wheel_metres, fit.zero_ns)` gives `v_m_ns` within 1% of the true velocity.
  - `test_a_tape_fit_is_unchanged`: `fit_at_zero` on the distance it was made on gives `v_m_ns`, `t0_ns`, `apex_trace` equal (to 1e-9 / exactly) to the stored ones.
  - `test_a_saved_fit_across_a_carry_cannot_be_measured`: points on both sides of a carry → `pytest.raises(ValueError, match="crosses a carry")`.

- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run core + pure; expect PASS** (other `fit_at_zero` tests may rely on the identity return: keep their intent, compare values).
- [ ] **Step 5: Commit** `Saved fits: always measured from their points, refused across a carry (#262)`.

### Task 4: The profile's fits and tracer use the axis

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py` (`_velocity_axis` and its callers; `_fit_t0_at_line_zero`; `_saved_fit_now`; `_stored_twin_record`; `_trace_box`; `_update_velocity_fit`; Apply/Save enabling)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_fit.py`, `test_plugin_velocity_box.py`

**Interfaces:**
- Consumes: `Line.measuring_axis()` (Task 1), `fit_at_zero(..., carries=)` and `CROSSES_CARRY_FIT` (Task 3).
- Produces: `ProfileDock._velocity_axis() -> MeasuringAxis` (was a tuple; every caller moves to `.metres`). Module constants `CROSSES_CARRY_POINTS` and `CROSSES_CARRY_BOX` with the Global Constraints copy, and `MEASURED_BY_GPS`.

- [ ] **Step 1: Write the failing tests** (QGIS tier, synthetic GPS lines as in `test_plugin_profile_true_distance.py`):
  - `test_dots_on_a_squeezed_gps_line_read_the_wheel_velocity`: dots placed on a synthetic hyperbola made at 0.1 m/ns by the wheel, on a line whose GPS is squeezed to 0.4 there; the read-out's v is within 2% of 0.1. Repeat for the Even version of the line.
  - `test_dots_across_a_carry_are_refused`: read-out text equals `CROSSES_CARRY_POINTS`; Apply to line, Apply to grid and Save fit are disabled.
  - `test_a_box_across_a_carry_is_refused`: tracing a box spanning the carry leaves the dots as they were and the box note equals `CROSSES_CARRY_BOX`.
  - `test_a_saved_fit_across_a_carry_is_shown_flagged`: a line with such a stored fit; the dock's saved-fit read-out names it as crossing a carry and Apply is disabled; the fit is still in `line.velocity_fits`.
  - `test_a_gps_line_with_no_traces_per_metre_says_it_is_measured_by_gps`: velocity note contains `MEASURED_BY_GPS`.

- [ ] **Step 2: Run them; expect FAIL.**
- [ ] **Step 3: Implement.** `_velocity_axis` returns `line.measuring_axis()` (keep its existing refusals for no open line, a cut, fewer than two traces). Every `distance_along()` used for velocity work in the dock goes through it, including `_fit_t0_at_line_zero` (drop its own zero-equal shortcut) and the three `fit_at_zero` callers, which pass `carries`. Dots: before fitting, refuse when `axis.crosses_carry(min trace, max trace)`. Box: refuse in `_trace_box` the same way, before tracing. Drawn curves sample `axis.metres`.
- [ ] **Step 4: Run** the two velocity test files plus `test_plugin_velocity_shortcut.py`, `test_plugin_preset_box.py`, `test_plugin_profile_true_distance.py`, `test_plugin_trim_mode.py`; expect PASS. Lint clean.
- [ ] **Step 5: Commit** `Profile: velocity fits and the tracer measure by the wheel, not across a carry (#262)`.

### Task 5: The velocity dialog

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/velocity_dialog.py` (`fits_at_line_zero`, the members note)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_dialog.py`, `test_plugin_grid_velocity_dialog.py`

**Interfaces:**
- Consumes: `Line.measuring_axis()`, `fit_at_zero(..., carries=)`, `CROSSES_CARRY_FIT`.

- [ ] **Step 1: Write the failing tests:**
  - `test_a_gps_fit_is_listed_at_its_wheel_velocity`: the dialog's row for a stored squeezed-GPS fit shows the wheel velocity.
  - `test_an_applied_velocity_whose_fit_changed_is_flagged_not_changed`: a `VelocitySource` applied from that fit at the old GPS value; the note contains `{label}'s fit at {t0} ns now gives {new:.4f}` with no "(time zero changed)"; the line's or grid's applied `v_m_ns` is unchanged.
  - `test_a_fit_across_a_carry_is_listed_and_cannot_be_applied`: the row says `crosses a carry, so it cannot be measured`; it cannot be selected for Apply.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.** `fits_at_line_zero` measures with `line.measuring_axis()` and passes `carries`; its reasons dict carries the `ValueError` text, which the dialog shows for an unusable fit instead of the fixed "cannot be measured at the current time zero" when the reason is a carry. The changed-fit note drops its cause.
- [ ] **Step 4: Run** the two dialog files plus Task 4's files; expect PASS.
- [ ] **Step 5: Commit** `Velocity dialog: fits by the wheel; changed applied velocities flagged (#262)`.

### Task 6: Real data and the words

**Files:**
- Test: `packages/nsgeo-core/tests/test_spacing_real_files.py` (or a new `test_measuring_axis_real_files.py`)
- Modify: `docs/guide/getting-started.md` (velocity section), `README.md` (M17c entry), the spec's status line

- [ ] **Step 1: Real-data test** `test_file034_is_measured_by_the_wheel` (skips without the second GPS survey; `tests/real_data.py` `GPS_LINES` or `GRID2_LINES`, whichever holds FILE__034): over traces 1204–1365 the measuring axis's steps are all `1/tpm` and its length is about 2.68 m where `distance_along()` covers about 1.07 m (assert ratio < 0.5 for the GPS, = 1 for the axis to 1e-9). Indices and metres only.
- [ ] **Step 2: Run** core real-data; expect PASS (or SKIP with the reason if the data is absent: report which).
- [ ] **Step 3: Words.** Guide: on a GPS line, velocity fits, the tracer and migration measure by the wheel; a fit or box does not cross a carry; the drawing stays at true distance, so a hyperbola can look squeezed where the GPS lags while its velocity is right. README: M17c gains **Plan D: the wheel as the ruler** ([#262]), built here and awaiting its walkthrough; add the `[#262]` link reference beside `[#261]`.
- [ ] **Step 4: Run** core + pure, lint.
- [ ] **Step 5: Commit** `Guide and README: GPS lines measure by the wheel (#262)`.
