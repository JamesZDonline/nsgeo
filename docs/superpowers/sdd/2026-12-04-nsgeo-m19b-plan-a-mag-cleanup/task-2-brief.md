### Task 2: Steps saved per grid, run by the mag engine

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/model/survey.py`:
  - `Site.mag_stacks: dict[str, list[dict]]`, keyed by grid id;
  - `Site.mag_presets: dict[str, list[dict]]`;
  - `validate` checks every `mag_stacks` key is a mag grid.
- Modify: `packages/nsgeo-core/src/nsgeo/project.py`:
  - save `doc["mag_steps"]` and `doc["mag_presets"]`;
  - load both through `_repair_steps`;
  - `_repair_steps(..., instrument="gpr")`.
- Modify: `packages/nsgeo-core/src/nsgeo/mag/map.py`: `grid_map(..., readings: np.ndarray | None = None)`, which reaches `MagFile.local_points(grid, readings=None)` in `mag/file.py`.
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/session.py`, `mag_engine.py`, `mag_export.py` and `ui/mag_dock.py`.
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/processing_dock.py:216-237` (Add step from `grouped_steps("gpr")`) and `slices_plan.py:387-392` (Transform combo, GPR steps only).
- Modify: `packages/nsgeo-qgis/tests/pure/test_no_orphan_signals.py`, for `mag_steps_changed`.
- Test:
  - `packages/nsgeo-core/tests/test_project.py`;
  - `packages/nsgeo-core/tests/test_mag_map.py`;
  - `packages/nsgeo-qgis/tests/qgis/test_plugin_session_mag.py`;
  - `packages/nsgeo-qgis/tests/qgis/test_plugin_mag_dock.py`;
  - `packages/nsgeo-qgis/tests/qgis/test_plugin_mag_export.py`.

**Interfaces:**
- Consumes (Task 1): `MagReadings`, `default_mag_stack()`, `step_instrument`, `grouped_steps(instrument)`.
- Produces, on `SiteSession`:
  - Signal `mag_steps_changed(str)`, carrying the grid id.
  - `mag_stack_for(grid_id: str) -> StepStack`:
    - KeyError for a grid that is not a mag grid;
    - the default stack when none is saved;
    - the source is `MagReadings(mag.readings(), mag.setup)` for the grid's current file, re-attached whenever the file object changed;
    - the source is `None` when the grid has no file.
  - `mag_steps(grid_id: str) -> list[dict]`: the saved dicts, or `default_mag_stack()`.
  - `set_mag_step_enabled(grid_id: str, index: int, enabled: bool) -> None` and `set_mag_step_params(grid_id: str, index: int, params: dict) -> None`. Both validate through `build_step`, set dirty, and emit `mag_steps_changed`.
  - `append_mag_step(grid_id: str, name: str) -> None`: the step with its default parameters, switched on. `remove_mag_step(grid_id: str, index: int) -> None` and `move_mag_step(grid_id: str, src: int, dst: int) -> None`. These follow the same rules, and a GPR step name raises ValueError. An empty stack is allowed, and maps the raw readings.
  - `apply_mag_steps_to(source_grid: str, grid_ids: Sequence[str]) -> list[str]`: returns the grids changed.
  - Presets: `mag_preset_names() -> list[str]`, `save_mag_preset(name: str, grid_id: str)`, `apply_mag_preset(name: str, grid_id: str)`, `delete_mag_preset(name: str)`. Presets emit `presets_changed` as GPR presets do.
  - `remove_grid` drops the grid's `mag_stacks` entry.
  - On MagEngine and the dock:
    - `MagEngine.grid_map(mag, grid, settings, steps: str = "", difference: int | None = None)`. `steps` is the canonical JSON (`json.dumps(dicts, sort_keys=True)`) of the grid's step dicts, `""` for none. The cache key includes `steps` and `difference`.
    - `MagEngine.mosaic(items: Sequence[tuple[MagFile, Grid, str]], ...)`.
    - `MagDock._items()` returns triples with `json.dumps(session.mag_steps(grid.id), sort_keys=True)`.
    - MagDock redraws on `mag_steps_changed`. While closed it marks itself stale, as `_drawn_changed` does for `mag_changed`.

- [ ] **Step 1: Write the failing tests:**
  - `test_project.py::test_mag_steps_and_presets_round_trip`: a site with a mag grid, a changed stack and a mag preset saves at schema 5 and reloads equal.
  - `test_project.py::test_a_step_of_the_other_instrument_is_left_out_with_a_note`:
    - `mag_zero` in a line's stack and in a GPR preset, and `dewow` in a mag stack, all load;
    - the wrong step is gone;
    - `load_notes` holds `f"{where}: {title} is a magnetometer step and was left out."`, or `"… a GPR step …"`.
  - `test_project.py::test_mag_steps_on_a_gpr_grid_are_refused`: validate raises `ValueError` naming the grid.
  - `test_mag_map.py::test_grid_map_draws_the_readings_it_is_given`: `grid_map(..., readings=mag.readings() - 5.0)` equals the plain map minus 5 wherever finite.
  - `test_plugin_session_mag.py`:
    - `test_a_new_mag_grid_has_the_default_steps`: Zero on, Destripe and Despike off.
    - `test_changing_a_step_dirties_and_announces`: one emit per change, and `set_mag_step_params` with a refused value raises without emitting.
    - `test_steps_can_be_added_repeated_moved_and_removed`:
      - `append_mag_step(grid, "mag_despike")` twice gives two Despikes;
      - `move_mag_step` reorders them, and `remove_mag_step` down to an empty stack maps the raw readings;
      - `append_mag_step(grid, "dewow")` raises ValueError and emits nothing.
    - `test_steps_stay_when_the_file_is_replaced_or_its_setup_changes`: Review Focus 2. After `set_mag_file` and `change_mag_setup`, `mag_steps` is unchanged and `mag_stack_for(...).source` is the new file's readings.
    - `test_removing_a_mag_grid_drops_its_steps`: Review Focus 3. `mag_stacks` loses the key, and `save()` validates.
    - `test_apply_mag_steps_to_and_presets_touch_only_mag_grids`: a GPR grid id in `grid_ids` raises KeyError, and `preset_names()` (GPR) never lists a mag preset.
  - `test_plugin_mag_dock.py::test_the_map_follows_the_grids_steps`: after `set_mag_step_enabled(grid, 0, False)`, the drawn array's median moves from about 0 back to the raw level.
  - `test_plugin_mag_export.py::test_an_export_writes_the_cleaned_map`: the exported band's median is about 0 with Zero on.
  - `test_plugin_processing_dock.py::test_add_step_lists_no_mag_step`.

- [ ] **Step 2: Run them.** Use the core command from Task 1, and `packages/nsgeo-qgis/scripts/qgis_tests.sh <the four QGIS files>`. Expected: FAIL.

- [ ] **Step 3: Implement.** The engine builds the processed readings with `StepStack.from_dicts(json.loads(steps))`, source `MagReadings(mag.readings(), mag.setup)`, then `.result().data`. With `difference=i` it uses `.difference(i).data` instead. Pass the result to `grid_map(..., readings=)`. `missing_footprints` stays correct because no step adds NaN. Never write into a cached array.

- [ ] **Step 4: Run** the touched files, the core + pure tier, `qgis_tests.sh packages/nsgeo-qgis/tests/qgis -m real_data`, `ruff check`, `ruff format --check`, and the CI mypy set. Expected: PASS.

- [ ] **Step 5: Commit and push.** Message: `feat(mag): each mag grid saves its steps; the map and export run them (M19b)`.

---

