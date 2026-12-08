### Task 4: Mag grids apart from GPR grids: session, grid dialog, Survey panel (plugin)

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/session.py`:
  - the `mag_changed` signal;
  - the mag API below;
  - `remove_grid`, `replace_grid` and `add_lines`;
  - `COLOUR_SCOPES` gains `"mag"`.
- Modify: `nsgeo_qgis/ui/grid_dialog.py`:
  - the `instrument` constructor keyword;
  - an `Instrument` combo in `form_top` after Id;
  - `_FORM_LABELS`;
  - `result_grid`;
  - the Velocity row hidden for mag.
- Modify: `nsgeo_qgis/plugin.py`:
  - `open_grid_dialog(grid_id, *, instrument="gpr")`;
  - `open_import_dialog`'s precondition becomes "Add a GPR grid before importing lines." when there is no GPR grid;
  - `_cut_grid_and_vertices` uses GPR grids only.
- Modify, filtering to GPR grids:
  - `ui/import_dialog.py` (`_fill_grid_combo`);
  - `ui/edit_lines_dialog.py` (`_grid_ids`);
  - `ui/slices_dock.py` (the grid combo fill, ~line 868);
  - `ui/site_scope.py` (`included_grids`, `site_rows`, and the grid loops at ~299 and ~413);
  - `site_engine.py` (the site CRS at ~line 758 comes from the first GPR grid);
  - `ui/survey_dock.py` (`_add_move_menu`, `target_grid_id`).
- Modify: `nsgeo_qgis/ui/survey_dock.py`:
  - the mag grid row text, and a `"magfile"` row kind;
  - the menus;
  - the `mag_import_requested(str)` and `mag_grid_selected(str)` signals;
  - `target_mag_grid_id()`;
  - `_identity`, `_item_for_identity`, `_selected_targets` and `_removal_text` extended.
- Modify: `packages/nsgeo-qgis/tests/plugin_testing.py`: `synthetic_grad601(folder, name, rows=8, readings=32, value=5.0, missing=()) -> Path`. Each row ramps by `0.1` per reading, and `missing` holds `(row, col0, n)` zero runs.
- Modify: `tests/qgis/conftest.py`: the `mag_site` fixture, below.
- Test:
  - `tests/qgis/test_plugin_session_mag.py` (new);
  - `tests/qgis/test_plugin_mag_grids_apart.py` (new);
  - `tests/qgis/test_plugin_grid_dialog.py`;
  - `tests/qgis/test_plugin_survey_dock.py`.

**Interfaces:**
- Consumes: Task 2's `Grid.instrument`, `MagFile`, `Site.mag_files`, `.mag_setup` and `.mag_view`.
- Produces (SiteSession):

```python
mag_changed = pyqtSignal()
def gpr_grids(self) -> list[Grid]: ...
def mag_grids(self) -> list[Grid]: ...
def mag_key(self, mag: MagFile) -> str: ...                  # line_key(mag.path, root, allow_absolute=True)
def mag_files(self) -> list[MagFile]: ...
def mag_file_on(self, grid_id: str) -> MagFile | None: ...
def mag_for_key(self, key: str) -> MagFile: ...             # KeyError
def set_mag_file(self, mag: MagFile) -> MagFile | None: ... # grid must exist and be mag (ValueError); replaces
    # and returns the grid's file; ValueError when the same file is already on another grid; dirty; mag_changed
def remove_mag_file(self, key: str) -> None: ...            # dirty; mag_changed
def mag_setup(self) -> MagSetup | None: ...
def remember_mag_setup(self, setup: MagSetup) -> None: ...  # dirty only when changed
def mag_view(self) -> dict[str, Any]: ...                   # a copy
def set_mag_view(self, **fields: Any) -> None: ...          # merge; dirty only when changed
```

- `remove_grid` on a mag grid holding a file treats the file as its lines. It is refused unless `with_lines`, and it emits `mag_changed`. It also drops the grid from `mag_view["grid"]`.
- `replace_grid` raises `ValueError("a grid's instrument cannot change")` when the instrument differs.
- `add_lines` raises `ValueError("grid {id!r} is a magnetometer grid; DZT lines go on GPR grids")`.
- `SurveyDock`:
  - `mag_import_requested(str)` carries the grid id, from `Import magnetometer file…`.
  - `mag_grid_selected(str)` is emitted on a click on a mag grid row or its file row.
  - `target_mag_grid_id() -> str | None` returns the selected mag grid or file row's grid.
- `GridDialog.__init__(..., instrument: str = "gpr")`:
  - For a new grid, the combo starts at `instrument`. With `"mag"`, Size X/Y start at 30 and the spacing at 0.5 (P13).
  - For an existing grid, the combo shows the grid's instrument and is disabled.
- **The `mag_site` fixture** is built like `site3_factory` and opened in a `SiteSession`:
  - GPR grid `G1`, 20 × 20 m, holding two synthetic DZT lines;
  - mag grid `M1`, 4 × 4 m at (100, 100), azimuth 0, holding `synthetic_grad601(…, "m1.dat")` under `MagSetup()`;
  - an empty mag grid `M2`, 4 × 4 m at (104, 100).

  It yields `(session, root)`.

- [ ] **Step 1: Write the failing tests.**
  - `test_plugin_session_mag.py`:
    - `test_set_mag_file_replaces_the_grids_file_and_announces_it`: the old file is returned, `mag_changed` is emitted once, and the site is dirty.
    - `test_a_mag_file_cannot_go_on_a_gpr_grid`.
    - `test_dzt_lines_cannot_go_on_a_mag_grid`.
    - `test_removing_a_mag_grid_holding_a_file_needs_with_lines`.
    - `test_a_grids_instrument_cannot_change`.
    - `test_mag_view_and_setup_merge_and_dirty_only_on_change`.
    - `test_a_saved_mag_site_reopens_with_its_files`.
  - `test_plugin_mag_grids_apart.py`, on `mag_site`:
    - `test_the_dzt_import_dialog_lists_only_gpr_grids`.
    - `test_the_slices_panel_lists_only_gpr_grids`.
    - `test_whole_site_rows_are_only_gpr_grids`.
    - `test_edit_lines_offers_only_gpr_grids`.
    - `test_move_to_grid_offers_only_gpr_grids`.
    - `test_a_cut_cannot_start_on_a_mag_grid`.
  - `test_plugin_grid_dialog.py`:
    - `test_a_new_grid_can_be_a_magnetometer_grid`: `result_grid().instrument == "mag"`, and the Velocity row is hidden.
    - `test_a_new_mag_grid_starts_at_the_usual_setup`: 30, 30 and 0.5.
    - `test_an_existing_grids_instrument_is_shown_and_fixed`.
  - `test_plugin_survey_dock.py`:
    - `test_a_mag_grid_shows_its_file_as_one_row`, with the exact copy.
    - `test_a_mag_grid_menu_offers_mag_import_not_dzt`.
    - `test_clicking_a_mag_row_selects_its_grid`: `mag_grid_selected` is emitted with `"M1"`.
    - `test_removing_a_mag_grid_takes_its_file_after_asking`: `answer_modal` gives the exact prompt. After it, the site saves and validates.
- [ ] **Step 2: Run the new and modified test files and watch them fail.**
- [ ] **Step 3: Implement** the session first, then the grid dialog, the filters and the Survey panel.
- [ ] **Step 4: Run the touched QGIS test files, the core + pure tier, lint and types.** All green.
- [ ] **Step 5: Commit and push.** `feat(mag): magnetometer grids apart from GPR grids in the session, grid dialog and Survey panel (M19a)`.

---

### Checkpoint C1: the import dialog's layout (coordinator and author; a human gate)

- [ ] Build a lavish mockup of the Import magnetometer files dialog from this plan's copy:
  - the file table;
  - the setup group, with a small grid picture showing the origin and the chosen start corner;
  - the buttons.

  Use made-up file names only. Ask the author whether the corner choice and the setup rows read clearly.
- [ ] Fold any changes into this plan's copy before dispatching Task 5. Wait for the author.

---

