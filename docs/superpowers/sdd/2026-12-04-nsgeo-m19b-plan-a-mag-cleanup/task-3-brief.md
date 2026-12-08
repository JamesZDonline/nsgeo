### Task 3: The Processing panel's mag page

**Files:**
- Create: `packages/nsgeo-qgis/nsgeo_qgis/ui/mag_steps_page.py` (`MagStepsPage(QWidget)`)
- Modify:
  - `packages/nsgeo-qgis/nsgeo_qgis/ui/processing_dock.py`: a `QStackedWidget` holding today's widgets as page 0 and `MagStepsPage` as page 1;
  - `session.py`: `current_mag_grid`, `open_mag_grid` and `processing_target_changed`;
  - `ui/mag_dock.py`: signal `grid_chosen(str)` from a user's This grid pick (`_on_grid_changed`), never from `show_grid`;
  - `plugin.py`: connect Survey's `mag_grid_selected` and MagDock's `grid_chosen` to `session.open_mag_grid`;
  - `packages/nsgeo-qgis/tests/pure/test_no_orphan_signals.py`.
- Modify: `docs/guide/getting-started.md`, Step 11, with a "Clean up a grid" paragraph:
  - the three steps and their defaults;
  - where they are;
  - presets;
  - Apply to mag grids….
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_mag_steps_page.py`

**Interfaces:**
- Consumes (Task 2): the session mag-step API and `mag_steps_changed`.
- Produces:
  - `SiteSession.current_mag_grid: str | None`.
  - `SiteSession.open_mag_grid(grid_id: str) -> None`: KeyError unless a mag grid. Emits `processing_target_changed()`.
  - `open_line(key)` sets `current_mag_grid = None` and, if it was set, emits `processing_target_changed()`. That includes the early-return branch for a key already open.
  - `ProcessingDock.mag_page: MagStepsPage`. The dock shows page 1 while `session.current_mag_grid` is set, otherwise page 0.
  - `MagStepsPage`:
    - attributes `label`, `list` (one checkable row per step, reorderable as on the GPR page), `add_button` ("Add step", menu from `grouped_steps("mag")`), `remove_button`, `up_button`, `down_button`, `form` (`ParamForm`), `diff_button` ("Difference", checkable), `presets_button` ("Presets", menu: "Save as preset…", "Apply preset", "Delete preset"), `apply_button` ("Apply to mag grids…") and `status`;
    - signal `difference_toggled(int)`, with −1 for off.
  - Copy:
    - label `f"Mag grid {grid_id} · {file_name}"`;
    - no file: `"Grid {id} has no magnetometer file yet."`;
    - a row is `f"{title} · {note}"` when the step is on and ran, and `title` when off;
    - the confirmation is titled `"Apply to mag grids"`, with text `f"Replace the steps on {n} other magnetometer grid(s) with this grid's steps?"`;
    - after it, `f"Applied to {n} magnetometer grid(s)."`;
    - with no other grid holding a file, the button is greyed, with the tooltip `"No other magnetometer grid holds a file."`.

- [ ] **Step 1: Write the failing tests** in `test_plugin_mag_steps_page.py`:
  - `test_clicking_a_mag_grid_in_survey_shows_its_steps`: page 1; rows "Zero the grid · moved …", "Destripe", "Despike"; Zero checked.
  - `test_picking_this_grid_in_the_mag_panel_shows_its_steps` and `test_show_grid_alone_does_not_switch_the_panel`.
  - `test_opening_a_line_switches_back`, including reopening the line already open.
  - `test_unticking_a_row_turns_the_step_off`: the session's step is off, and `mag_steps_changed` is emitted once.
  - `test_add_remove_and_move_steps`:
    - Add step's menu holds exactly "Zero the grid", "Destripe" and "Despike";
    - adding a second Despike makes four rows;
    - ↑ moves it above Destripe;
    - Remove deletes the selected row;
    - each change emits `mag_steps_changed` once, and the map redraws.
  - `test_editing_despike_in_the_form_saves_it`: `ParamForm.committed` leads to `set_mag_step_params`. A refused value leaves the step unchanged and puts the reason on `status`.
  - `test_a_grid_without_a_file_disables_everything`: Review Focus 5.
  - `test_apply_to_mag_grids_confirms_then_copies`: No leaves the steps unchanged. Yes copies them to every other mag grid holding a file, never to a GPR grid, and the status reads `"Applied to 2 magnetometer grid(s)."`.
  - `test_mag_presets_save_apply_delete`: and the GPR page's presets menu does not list them.
  - `test_a_step_that_refuses_marks_its_row`: a raising step, monkeypatched, shows "⛔" on its row and its reason under the list, as the GPR page does.

- [ ] **Step 2: Run them.** Expected: FAIL.

- [ ] **Step 3: Implement.** The page reads everything from the session and keeps nothing of its own except the selected row. Its notes come from `mag_stack_for(grid).intermediate(i).notes[-1]` for each enabled row `i`. Every slot is guarded.

- [ ] **Step 4: Run** the new file, `test_plugin_processing_dock.py`, `test_plugin_mag_dock.py`, `test_plugin_survey_dock.py`, the pure tier and lint. Expected: PASS.

- [ ] **Step 5: Commit and push.** Message: `feat(mag): the Processing panel shows a mag grid's steps, with presets and Apply to mag grids (M19b)`.

---

