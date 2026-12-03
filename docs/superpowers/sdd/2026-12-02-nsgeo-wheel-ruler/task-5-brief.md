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

