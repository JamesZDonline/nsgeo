### Task 4: Difference on the mag map

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/mag_dock.py` (`set_difference(grid_id: str | None, index: int)`), `plugin.py` (connect `MagStepsPage.difference_toggled`)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_mag_steps_page.py`

**Interfaces:**
- Consumes: `MagEngine.grid_map(..., difference=)` (Task 2), `MagStepsPage.difference_toggled` (Task 3).
- Produces: `MagDock.set_difference(grid_id, index)`:
  - with a grid and `index >= 0`, the Mag layer shows that grid alone, drawn from `difference(index)`, on a grey ramp symmetric about 0;
  - the status reads `f"Difference: {title} on grid {grid_id} (before − after)."`;
  - `set_difference(None, -1)` restores the panel's own view.

- [ ] **Step 1: Write the failing tests:**
  - `test_difference_shows_what_zero_removed`: Difference on row 0 draws a constant equal to the grid's raw median, wherever finite.
  - `test_difference_follows_the_selected_row_and_turns_off`: selecting row 2 with Despike on draws non-zero only where readings were replaced. Turning it off redraws the Whole site view if that was the scope.
  - `test_difference_on_a_step_that_is_off_is_all_zero_and_says_so`: the status ends `" The step is off."`.

- [ ] **Step 2: Run them.** Expected: FAIL.

- [ ] **Step 3: Implement.** A line or grid switch, a site close, or the step list changing under the selection all turn Difference off. That keeps the Mag layer from being left showing a difference no one asked for.

- [ ] **Step 4: Run** the touched QGIS files and the pure tier. Expected: PASS.

- [ ] **Step 5: Commit and push.** Message: `feat(mag): Difference shows a step's before minus after on the mag map (M19b)`.

---

