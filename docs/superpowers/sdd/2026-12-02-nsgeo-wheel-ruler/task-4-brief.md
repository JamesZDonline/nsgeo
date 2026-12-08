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

