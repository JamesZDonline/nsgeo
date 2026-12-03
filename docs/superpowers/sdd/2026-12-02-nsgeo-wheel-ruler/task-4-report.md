# Task 4 report: the profile's fits and tracer use the axis

## Implemented (`packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py`)

- Module constants `CROSSES_CARRY_POINTS`, `CROSSES_CARRY_BOX`, `MEASURED_BY_GPS`, copy verbatim
  from global-constraints.md.
- `ProfileDock._velocity_axis() -> MeasuringAxis` (`line.measuring_axis()`); keeps its refusals (no
  open line, a cut, fewer than two traces) and now also refuses a closed site with the same
  "no line is open" `ValueError` (needed because the repaint now asks for the axis up front; see
  "Regressions found and fixed").
- Every velocity caller moved to the axis: `velocity_points_in_metres` (new optional `axis=`),
  the live fit and its curve, `velocity_curve_points` (its `distance` arg is now the axis's metres),
  `_saved_velocity_curves`, Save fit's `apex_trace`, `_saved_fit_now`, `_stored_twin_record`, and the
  module-level `_fit_t0_at_line_zero` (via `line.measuring_axis()`; its zero-equal shortcut is gone).
  All three dock `fit_at_zero` callers (plus `_fit_t0_at_line_zero` and the new cache) pass
  `carries=axis.carries`.
- Dots: `velocity_points_in_metres` raises `ValueError(CROSSES_CARRY_POINTS)` when
  `axis.crosses_carry(min trace, max trace)`, before any fit; the repaint shows it verbatim and
  Apply to line / Apply to grid / Save fit stay disabled (no fit).
- Box: `_trace_box` raises `ValueError(CROSSES_CARRY_BOX)` before tracing when the box spans a carry;
  `_on_velocity_box_drawn` puts it in the box note and leaves the dots as they were.
- Velocity note: `MEASURED_BY_GPS` joins the box and time-zero notes when `axis.by_gps`.
- Saved-fit read-out: new `_saved_fit_state() -> (fit | None, reason)`; `_saved_fit_now()` wraps it.
  A just-saved fit that now crosses a carry (e.g. saved on Even, line then set to True distance)
  keeps the saved state and the read-out says
  "The saved fit crosses a carry, so it cannot be measured. Find it in the line's Set velocity
  override… dialog (right-click the line in the Survey panel). Click the profile to start the next
  hyperbola." No stored numbers are shown; Apply stays disabled and `_saved_record` returns None so
  nothing is applied; the fit stays in `line.velocity_fits`. Other unmeasurable fits end the state as
  before.
- Cache (controller decision): `_remeasured_fits(axis, zero)` keeps the saved fits measured by
  `fit_at_zero` (None where not measurable) keyed on (line key, `velocity_fits` items, trimmed
  traces, zero, `axis.metres.tobytes()`, `axis.carries.tobytes()`). A repaint with unchanged inputs
  refits nothing; a line switch, a new/removed fit, a trim, a new zero or a changed axis (Even/True,
  header) refits.
- Drawn curves sample `axis.metres` (`_curve_traces` unchanged in logic, fed the axis).

## Tests

New (QGIS tier):
- `test_plugin_velocity_fit.py`:
  - `test_dots_on_a_squeezed_gps_line_read_the_wheel_velocity[False|True]` (synthetic line, 60 tpm,
    GPS at 0.4 of the wheel over traces 20-100; hyperbola at 0.1 m/ns by the wheel; v within 2%)
  - `test_dots_across_a_carry_are_refused` (one side fits and enables Apply/Apply grid; across: read-out
    == `CROSSES_CARRY_POINTS`, no curve, all three buttons disabled)
  - `test_a_saved_fit_across_a_carry_is_shown_flagged` (real path: save on Even across the carry, set the
    line to True distance with `edit_lines(TrackEdit(..., even=False))`; read-out names
    `CROSSES_CARRY_FIT`, no "v = "/"±", Apply disabled, apply slots apply nothing, fit still stored)
  - `test_a_gps_line_with_no_traces_per_metre_says_it_is_measured_by_gps`
  - `test_a_wheel_measured_gps_line_says_nothing_of_the_gps`
  - `test_a_repaint_with_unchanged_inputs_does_not_measure_the_saved_fits_again` (monkeypatched counter on
    `profile_dock.fit_at_zero`: second repaint 0 calls, curves identical; a new zero refits both)
  - `test_the_remeasured_saved_fits_follow_a_new_fit_and_a_trim` (cache invalidation guard)
- `test_plugin_velocity_box.py`: `test_a_box_across_a_carry_is_refused` (dots unchanged, `_box_note` ==
  `CROSSES_CARRY_BOX`, note starts with it).
- Helper `walked_gps_line` in `tests/plugin_testing.py` (made-up place, lat 45.2 / lon 10.5, EPSG:32632).

Changed:
- `test_plugin_velocity_fit.py::test_a_saved_curve_is_drawn_on_the_shown_clock`: `_velocity_axis().metres`.
- `test_plugin_profile_dock.py::test_the_velocity_fit_on_a_gps_line_measures_along_the_walked_distance`
  renamed `..._measures_by_the_wheel`: it pinned the old "decision 11 interim, until M17b" GPS-distance
  behaviour, which this plan replaces; it now asserts x = first distance + trace / tpm.

### TDD evidence

RED (after adding only the three constants so the module imports; before that, collection failed with
`ImportError: cannot import name 'CROSSES_CARRY_BOX'`):

```
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src packages/nsgeo-qgis/scripts/qgis_tests.sh \
  .../test_plugin_velocity_fit.py .../test_plugin_velocity_box.py -q -p no:cacheprovider \
  -k "squeezed or carry or measured_by_gps or says_nothing_of_the_gps or repaint_with_unchanged or remeasured_saved or shown_clock"
E       AttributeError: 'tuple' object has no attribute 'metres'
E       assert 0.03995800479258603 == 0.1 ± 0.002            (x2: True distance and Even)
E       - These points cross a carry, where the cart was lifted; a fit stays on one side of it.
E       + The fitted velocity, 0.594 m/ns, exceeds the speed of light in air ...
E       assert False  (save_fit_button.isEnabled() on the Even line: GPS ruler)
E       assert 'Measured by the GPS: ...' in "Times are from the radar's own zero; ..."
E       assert [1, 1] == []                                   (repaint refits both saved fits)
E       - This box crosses a carry, ...  + No hyperbola was found in the box.
8 failed, 3 passed, 96 deselected
```

GREEN (same command): `11 passed, 96 deselected in 9.02s`.

### Verification runs

- Brief's list + touched coverage (test_plugin_velocity_fit, _velocity_box, _velocity_shortcut,
  _preset_box, _profile_true_distance, _trim_mode, _profile_trims): **197 passed** (3:02).
- `test_plugin_profile_dock.py` + `test_plugin_session_gps_grids.py`: **211 passed**.
- `test_plugin_profile_true_distance.py -m real_data`: **6 passed**.
- `test_plugin_grid_velocity_dialog.py`: 13 failed / 15 passed — identical failing ids at HEAD (see Concerns).
- `test_plugin_velocity_dialog.py`: not run here (Task 5's; 36 known failures from Task 3).
- Core + pure: **2407 passed, 11 skipped, 3 xfailed**.
- Lint: `ruff check` all passed; `ruff format --check` 343 files formatted. mypy (core): no issues in 60 files.

## Commit

9fab832d Profile: velocity fits and the tracer measure by the wheel, not across a carry (#262)

## Files changed

- packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py
- packages/nsgeo-qgis/tests/plugin_testing.py
- packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_fit.py
- packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_box.py
- packages/nsgeo-qgis/tests/qgis/test_plugin_profile_dock.py

## Regressions found and fixed during verification

1. `test_refresh_velocity_returns_silently_once_the_site_is_closed`: the repaint now asks for the axis
   up front, and with the site closed `line_for_key` raised `ProjectError` (logged Critical).
   `_velocity_axis` now refuses a closed site with `ValueError("no line is open")`.
2. `test_the_velocity_fit_on_a_gps_line_measures_along_the_walked_distance`: pinned the old behaviour
   (see "Changed").

## Self-review

- Copy strings verbatim (asserted by equality in tests).
- What stays on the GPS is untouched: `_safe_distance` (drawing), hover read-out, picks, Trim mode,
  `_line_has_no_distance_calibration` (a check only; `measuring_axis` raises where `distance_along` does).
- `velocity_dialog.py` not edited.
- Applied velocities are never rewritten: the carry case only stops Apply.
- Trace numbers unchanged; the box check runs on original trace numbers before compaction.

## Concerns

1. `test_plugin_grid_velocity_dialog.py` has 13 failures, identical at HEAD (a124e085) and after this
   task (checked in a temporary worktree at HEAD; same test ids). Same cause as the 36 velocity-dialog
   failures (fake straight-line `_stored` points no longer refit to their stored numbers since Task 3),
   but the ledger's ruling R3 names only the velocity dialog. Whoever fixes `_stored` in Task 5 should
   fix this file's `_stored` (line 77) too, or the controller should assign it.
2. `_saved_fit_state` still refits the one just-saved fit on each repaint while the saved state lasts
   (not cached; ~15 ms). The cache covers the per-fit loop in `_saved_velocity_curves`, which was the
   cost the review raised.
3. `_fit_t0_at_line_zero` (the "line override (fit at X ns)" label) falls back to the stored t0 when
   the applied fit now crosses a carry, as it does for any unmeasurable fit. The applied velocity is
   unchanged by rule; flagging an applied fit is the velocity dialog's job (Task 5). Noting it in case
   the label should say more.
4. Test fixtures that need a GPS line use a bare `ProfileDock` + `SiteSession` (the plugin fixtures sit
   on a 32616 grid of tape lines); the carry/squeeze dots are emitted through the view's
   `velocity_point_requested` / `velocity_box_drawn` signals, the path after a click or drag.

## Fix round 1 (review Important 1)

**Finding:** `test_the_remeasured_saved_fits_follow_a_new_fit_and_a_trim` left `_just_saved` set, so
`_saved_fit_state`'s own `fit_at_zero` call satisfied `assert calls` whatever the cache did.

**Change** (commit fa3d347c, test only): both fits saved, then `_clear_velocity_points()` ends the saved
state before counting. Asserts exact counts of the curves' `fit_at_zero` calls: an unchanged repaint
0; after `Trim(0, 6)` (drops trace 5 from the first fit) plus a repaint, exactly 2; after adding a
third fit plus a repaint, exactly 3.

**RED against a cache that ignores trims** (`trimmed` removed from `_remeasured_fits`'s inputs,
then restored with `git checkout`):
```
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src packages/nsgeo-qgis/scripts/qgis_tests.sh \
  packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_fit.py -q -p no:cacheprovider -k remeasured_saved
E       assert 0 == 2
E        +  where 0 = len([])
1 failed, 85 deselected in 3.88s
```

**GREEN** (real code, whole file): `86 passed in 119.81s`. ruff check / format --check clean.
