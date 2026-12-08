# Final fix wave report: the wheel as the ruler (#262)

Status: DONE_WITH_CONCERNS (item 3's fixture differs from the brief's: see item 3 and Concerns)

Commits, on `nsgeo-m17c-wheel-ruler`, after ba0ce269. Not pushed.

| Commit | Item |
|---|---|
| 0c6cd2fb | 1. Gate tests: a GPS line's record follows the wheel, not its GPS |
| c9375ac8 | 2. Unusable fits: "cannot be measured", with no time zero named |
| 8832375b | 3. Velocity fit tests: a box on a squeezed GPS line traces the wheel's velocity |
| 93b0f47f | 4. Profile dock: comment on how often a repaint builds the axis, and the `_curve_traces` docstring |

## 1. Gate tests now test the measuring axis

File: `packages/nsgeo-core/tests/test_gate.py`.

- `test_line_record_gps_not_even_carries_distance` became `test_line_record_gps_not_even_carries_the_measuring_axis`.
  It uses the squeezed GPS line from `test_measuring_axis` (`_axis_line(tmp_path, _lagging_gps())`), first checks
  `not np.allclose(line.distance_along(), line.measuring_axis().metres)`, and asserts
  `rg.trace_x_m == line.measuring_axis().metres`. It still passes the profile to `line_record`.
- `test_line_record_gps_with_trims_compacts_distance` became `test_line_record_gps_with_trims_compacts_the_wheel`.
  It uses the same line with `Trim(150, 159)`, inside the squeeze, and the same guard on the kept traces. It asserts
  `rg.trace_x_m == line.measuring_axis().metres[line.kept_index()]` and that `trace_index == kept_index()`.
- The gate's local `_gps()` fixture stays, because `test_line_record_gps_even_is_plain` still uses it.

RED evidence: I first wrote both tests on the squeezed fixture still asserting the old contract. Both failed at the
`trace_x_m` assertion:
- `test_gate.py:136`: `assert_allclose(rg.trace_x_m, line.distance_along())` raised AssertionError (max absolute
  difference 2.13 m).
- `test_gate.py:189`: `assert_allclose(rg.trace_x_m, line.distance_along_kept())` raised AssertionError.

I then repointed both at the measuring axis, and `test_gate.py` passed 20 of 20.

## 2. Neutral wording for an unusable fit

- Core `unusable_fit_note` (`packages/nsgeo-core/src/nsgeo/velocity_fit.py`) now returns `"cannot be measured: {reason}"`.
  Its docstring says why the wording is neutral.
- `packages/nsgeo-qgis/nsgeo_qgis/ui/velocity_dialog.py`:
  - The source note now reads `"{who}: cannot be measured"`.
  - The two stale "belong to another time zero" comments now say that an unusable fit's stored numbers no longer
    measure, so it is never ticked and never applied.
- `packages/nsgeo-core/README.md`: the `unusable_fit_note` row no longer mentions time zero.
- Tests updated:
  - `packages/nsgeo-core/tests/test_velocity_fit.py` (`test_unusable_fit_note_carries_the_reason`).
  - `test_plugin_grid_velocity_dialog.py`: the note test now asserts the whole line ends with
    `"...'s fit at 20.0 ns: cannot be measured"`; the flag-text test checks `"cannot be measured: "`.
  - `test_plugin_velocity_dialog.py` (flag text).
  - A comment in `test_plugin_velocity_fit.py`.
- `CROSSES_CARRY_FIT` and the Global Constraints copy are unchanged. Historical plans, specs and SDD documents that
  quote the old strings are also unchanged.

RED: after the tests were updated and before the source was changed, the core test failed
(`'cannot be fitted at this time zero: too flat' == 'cannot be measured: too flat'`). The 3 QGIS tests also failed:
`test_grid_dialog_the_note_names_a_member_that_cannot_be_measured`,
`test_grid_dialog_an_unusable_fit_on_one_line_leaves_another_lines_fit_1_usable` and
`test_an_unrefittable_fit_is_listed_but_never_applied`. After the source change all of them passed (1 core, 3 QGIS).

## 3. The tracer on a squeezed GPS line

File: `packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_fit.py`. The new test sits beside
`test_dots_on_a_squeezed_gps_line_read_the_wheel_velocity`.

- New helper `_planted_walked_line`: a DZT with the wheel's hyperbola planted on noise (apex at trace 60, `TRUE_T0`,
  `TRUE_V`, `tests.planted.plant` with `dx_m=WHEEL`, padded 51 rows as the velocity-box tests do), plus a DZG walked
  due north at the made-up place (`LAT0`, `LON0`). It opens with `open_gps(grid_id="G")`.
- New test `test_a_box_on_a_squeezed_gps_line_traces_the_wheel_velocity`:
  1. Emits `velocity_box_drawn(30, 90, 15.0, 32.0)`.
  2. Asserts at least 4 dots.
  3. Asserts the read-out's parsed `v` is within 2% of `TRUE_V`. It reads 0.1002.

The fixture differs from the brief: with `SQUEEZED` (GPS covers 0.4 of the wheel) the test cannot go RED, so the test
uses a new `HARD_SQUEEZED` (0.2 of the wheel, the same ratio as the core's lagging fixture), defined next to `SQUEEZED`.
There are two reasons:
- The read-out always refits the dots on the measuring axis, whichever ruler the tracer used to place them. The tracer's
  ruler therefore shows only in which dots it finds.
- Within a uniform squeeze, a GPS ruler only scales x. That is the same as a hyperbola at 0.4 × 0.1 = 0.04 m/ns, which
  is inside the tracer's scan range (`V_MIN_M_NS = 0.03` to `V_MAX_M_NS = 0.30`). The GPS-ruled tracer then finds the
  same dots.

I measured both rulers by temporarily making `_trace_box` use `self.session.line_for_key(...).distance_along()`. Under
the GPS ruler:
- Squeezes of 0.4 and 0.3 gave v = 0.1002, and so did apexes at the squeeze's edges with 0.4. It does not go RED.
- 0.25 was refused as too flat.
- 0.2 was refused with "No hyperbola was found in the box."
- 0.15 oddly traced again.

Under the wheel ruler, every squeeze read 0.1002. 0.2 is the RED case, and the test's comment says why.

RED evidence: with `_trace_box` temporarily taking `distance_along()` (marked `# TEMP RED`), the test failed at
`assert len(dock.velocity_points()) >= 4` (`assert 0 >= 4`; box note "No hyperbola was found in the box."). With the
original `profile_dock.py` copied back from a scratch backup it passed. `git diff` on `profile_dock.py` was empty
before item 4.

## 4. Comment and docstring in `profile_dock.py`

- In `_update_velocity_fit`, the axis comment `# once per repaint too` was wrong. It now says the axis is built again
  below by the saved-fit state or the radar-clock note, and by the saved curves: up to three times a repaint. I count
  three, not the review's ~4:
  - the build at the top;
  - one of `_saved_fit_state` (no points) or `_velocity_time_zero_note` → `velocity_points_in_metres(zero)` (points
    present);
  - `_saved_velocity_curves`.

  The `zero` comment ("once per repaint") is true and unchanged. No restructuring.
- `_curve_traces` docstring: on a GPS line it samples evenly in `distance`, the measuring axis's metres. Those step by
  the wheel, so the samples are even in traces except at a carry, whose one step holds as many samples as its metres.

## Verification (after all four commits)

- Core + pure: `2409 passed, 11 skipped, 3 xfailed in 382.31s`.
- QGIS (`test_plugin_velocity_dialog.py`, `test_plugin_grid_velocity_dialog.py`, `test_plugin_velocity_box.py`,
  `test_plugin_velocity_fit.py`, `test_plugin_profile_dock.py`): `425 passed in 408.82s`.
- Lint: `ruff check .`: All checks passed. `ruff format --check .`: 344 files already formatted.
- mypy: `Success: no issues found in 60 source files`.
- The working tree is clean apart from the uncommitted `progress.md`, `final-fix-brief.md` and this report.

## Concerns

1. Item 3 uses `HARD_SQUEEZED` (0.2), not `SQUEEZED` (0.4), because the 0.4 squeeze cannot show the tracer's ruler.
   The RED case also depends on the tracer's `V_MIN_M_NS` (0.03): if that floor is lowered below 0.02, the test would
   stop discriminating. The test's comment names this.
2. Pre-existing, out of scope: `import nsgeo.velocity_fit` as the first nsgeo import fails with a circular
   ImportError. The cycle is velocity_fit → processing.base → processing/__init__ → migration → geometry → grid →
   velocity_source → velocity_fit. It is already present at the plan's base 1f43136a and absent on main. It is noted in
   `plugin_testing.fit_saved_on` ("nsgeo.velocity_fit cannot be imported first"). The effect is that
   `pytest packages/nsgeo-core/tests/test_velocity_fit.py` alone errors at collection, while the full core suite passes.
