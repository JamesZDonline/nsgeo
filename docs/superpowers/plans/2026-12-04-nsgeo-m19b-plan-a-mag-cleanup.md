# M19b Plan A: Mag Cleanup Steps Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each magnetometer grid gets its own cleanup steps in the Processing panel: Zero the grid, Destripe and Despike, with presets, Apply to mag grids… and a Difference view on the mag map.

**Architecture:**
- The three steps are ordinary registered steps, tagged `instrument = "mag"`. They run in a `StepStack` whose source is a new `MagReadings` record: the file's readings plus its setup.
- Every grid's stack is saved in the survey file. The mag engine runs a grid's steps before binning. The Mag panel and the export therefore show cleaned readings, and the raw file is never touched.
- The Processing panel gains a second page for a mag grid. The GPR page is left as it is, apart from filtering mag steps out of its menus.

**Tech Stack:** Python 3.9+, numpy, PyQt via `qgis.PyQt`, pytest; the QGIS tier through `packages/nsgeo-qgis/scripts/qgis_tests.sh`.

**Spec:** `docs/superpowers/specs/2026-11-12-nsgeo-magnetometer-design.md`:
- §4: decisions 4 and 11, calls 9–12 and 21;
- §6.3;
- §8: anti-goals;
- §10: real-data tests.

M19a is merged on main (cb2b4643). Its plans and decision records are under `docs/superpowers/plans/2026-11-13-nsgeo-m19a-*` and `docs/superpowers/sdd/2026-11-13-nsgeo-m19a-*`.

**Plan B** (written after this plan is built) covers Measure on a magnetometer grid and the additive normalisation across grids. Both read the cleaned readings this plan produces.

## Global Constraints

- Despike and Destripe are off by default; **Zero the grid is on by default**. Zero each traverse is never the default (spec decision 11, calls 10–11, anti-goals).
- Missing readings (NaN) are never filled or moved by any step (M19a Q13). Steps use NaN-aware statistics and keep every NaN where it was.
- Raw `.dat` files are never rewritten. The steps are a saved list, re-run on the readings each time.
- GPR menus never list a mag step, and mag menus never list a GPR step (anti-goal: "GPR panels that start listing mag grids, or the reverse").
- Real files only from `packages/nsgeo-core/tests/data/local/mag-data/` (linked into the worktree, gitignored). Never `git add -f` there; no coordinates or pictures of real data in commits, issues or PRs.
- Real-data tests must be seen to run, not skip, before a task is called green (spec §10).
- A slot never raises: it catches, logs and reports on a status line (the plugin's existing rule).
- The survey file stays at **schema 5**. M19a's version 5 has not been released (0.4.0 reads only 1–2), so new keys can join it without a bump (Q5).

## Calls made in this plan (the author reviews these)

- **Q1: A mag grid's steps are an ordinary stack, as for a GPR line** (spec call 9). A new grid starts with the three steps in the author's order, so they are there to tick: Zero the grid on, Destripe and Despike off. **Add step** lists mag steps only, and **Remove**, **↑** and **↓** work as on the GPR page. A step can be added twice, for example a narrow Despike for glitches and then a wide one for iron, and later steps (clip, deslope, high-pass, a periodic filter) can go anywhere in the list. For these three the order changes little: Destripe sets each group's median to 0, which also zeroes the grid, and Despike looks only along a traverse, so a constant added to a traverse does not change which readings it replaces. *(The author asked on 2026-12-04 why the order was fixed. It was fixed only because §6.3 lists the steps in order.)*
- **Q2: Mag presets are their own list** (`Site.mag_presets`), not the GPR `Site.presets`. GPR presets show in six GPR places (Slices sources, Whole site, ParaView, Surfaces, the preset box, the Survey panel's Apply preset), and a mag preset there would break the anti-goal.
- **Q3: The Processing panel shows whichever was chosen last,** a line or a mag grid. A mag grid is chosen by clicking its row in nsgeo Survey, or by picking it in the Mag panel's This grid. Opening a line switches back.
- **Q4: Difference draws the current grid alone on the Mag layer,** showing that step's before minus after, whatever the Mag panel's scope. Turning it off redraws the panel's own view.
- **Q5:** no schema bump (see Global Constraints).
- **Q6: Help is in each setting's tooltip** (`ParamSpec.help`), as for the GPR steps. The per-step help pages of spec §9 wait for the help pages work, which is not on main (branch `nsgeo-help-pages`).
- **Q7: Despike is a Hampel filter.** A reading is replaced by the median of its window when it lies further from that median than `threshold` × the window's own scaled median absolute deviation. The local spread is what spares the clipped anomaly peaks (spec §3): across a steep 1 m peak the window's MAD is large, while across a flat stretch a lone glitch stands out. The starting window and threshold are set from the six real files in Task 1 and recorded there.
- **Q8: Each step says what it did in its row:** "Zero the grid · moved −3.68 nT", "Destripe · 4 groups moved −0.71 to +0.62 nT", "Despike · 5 readings replaced". The spec's "Each step shows what it did" (§6.3) is met in the list itself, where it is seen without a click.
- **Q9: Apply to mag grids… replaces the steps on every other magnetometer grid holding a file,** after one confirmation. To share steps with only some grids, save a preset and apply it per grid.

## Review Focus

1. **A partly walked grid** (example3: every row ends in 82–222 NaN, and some groups may hold almost no readings). Each step skips a group or traverse with no finite reading, leaves it unshifted, and says so ("; 1 left alone (no readings)"). No numpy warning is raised. Pinned in Task 1.
2. **A file replaced on its grid, or its setup changed** (Change setup…, or Add data onto a grid that has a file). The grid keeps its steps. Destripe's groups come from the new setup, and the panel and map redraw. Pinned in Task 2.
3. **Removing a mag grid** removes its steps, and the site still saves and reopens. Pinned in Task 2.
4. **A hand-edited survey file with a mag step in a GPR stack or preset, or a GPR step in a mag stack.** The wrong-instrument step is left out with a load note, not a crash. Pinned in Task 2.
5. **A mag grid with no file yet,** chosen in Survey or the Mag panel. The mag page says "Grid {id} has no magnetometer file yet." and every control is off. Pinned in Task 3.

---

### Task 1: The three mag steps in core

**Files:**
- Create: `packages/nsgeo-core/src/nsgeo/mag/steps.py`
- Modify: `packages/nsgeo-core/src/nsgeo/mag/__init__.py` (import `steps` so they register; export the names below)
- Modify: `packages/nsgeo-core/src/nsgeo/processing/base.py` (`STEP_GROUPS` gains `"Magnetometer"`; `step_instrument(name: str) -> str`; `grouped_steps(instrument: str = "gpr")`)
- Modify: `packages/nsgeo-core/src/nsgeo/processing/stack.py` only if a mag stack trips over a time-axis read (see Step 3)
- Test: `packages/nsgeo-core/tests/test_mag_steps.py` (synthetic), `packages/nsgeo-core/tests/test_mag_real_files.py` (real)
- Modify: any core test that sweeps every registered step and applies it to a `Radargram` (`test_processing_base.py`, `test_schema.py`, `test_step_titles.py`, `test_gate.py`). It sweeps GPR steps only, and the mag steps get their own sweep in `test_mag_steps.py`.

**Interfaces:**
- Produces:
  - `MagReadings` (frozen dataclass), with `replace(**changes) -> MagReadings`:
    - `data: np.ndarray`, float, `(n_rows, n_readings)` in stored row order, NaN for missing;
    - `setup: MagSetup`;
    - `notes: tuple[str, ...] = ()`.
  - The step classes, each with `instrument = "mag"`, `group = "Magnetometer"`, and `apply(rec: MagReadings) -> MagReadings` returning `rec.replace(data=new, notes=rec.notes + (note,))`:
    - `ZeroGrid`: name `"mag_zero"`, title `"Zero the grid"`, no parameters.
    - `Destripe`: name `"mag_destripe"`, title `"Destripe"`. One parameter `by`, kind `choice`, choices `("groups", "traverses")`, default `"groups"`, label `"Balance"`.
    - `Despike`: name `"mag_despike"`, title `"Despike"`. Parameters `window_m` (float, unit `"m"`, min 0.25) and `threshold` (float, label `"Threshold (MADs)"`, min 1.0). Both defaults are set in Step 5.
  - `sensor_direction_groups(setup: MagSetup, n_rows: int) -> np.ndarray`: an int group id per row. Rows share an id when they share a sensor, `(row % (setup.sensors * k)) // k` with `k = setup.passes_apart()`, and a walked direction, `walked_direction(setup, row)` from `nsgeo.mag.traverses`.
  - `MAG_STEPS: tuple[str, ...] = ("mag_zero", "mag_destripe", "mag_despike")`, the order a new grid starts in (Q1).
  - `default_mag_stack() -> list[dict]`: `[{"step": "mag_zero", "params": {}, "enabled": True}, {"step": "mag_destripe", "params": {"by": "groups"}, "enabled": False}, {"step": "mag_despike", "params": {<defaults>}, "enabled": False}]`.
  - `step_instrument(name: str) -> str`: `getattr(get_step(name), "instrument", "gpr")`.
  - `grouped_steps(instrument="gpr")`: today's output by default, and the mag group alone for `"mag"`.

- [ ] **Step 1: Write the failing synthetic tests** in `test_mag_steps.py`:
  - `test_zero_the_grid_moves_the_median_to_zero_and_keeps_nan`: data `5.0 + ramp` with two NaN. After the step, `np.nanmedian == 0` within 1e-12, the NaN mask is identical, and the note is `f"moved {-median:+.2f} nT"`.
  - `test_groups_follow_sensor_and_direction`: for `MagSetup()` (2 sensors, zigzag) and 8 rows, `sensor_direction_groups` puts rows into exactly 4 classes equal to `row % 4`. For `MagSetup(sensors=1, zigzag=False)`, one class. For `MagSetup(sensors=1)` (zigzag), `row % 2`.
  - `test_destripe_groups_sets_each_group_median_to_zero`: four groups at exactly 3.68, 4.08, 4.24 and 2.90 nT, with no noise, so the note is exact. Afterwards each group's nanmedian is 0 within 1e-9. The note is `"4 groups moved -4.24 to -2.90 nT"`, formatted as `f"{n} groups moved {lo:+.2f} to {hi:+.2f} nT"`.
  - `test_destripe_traverses_zeros_each_row`: `by="traverses"` gives each row a nanmedian of 0, and the note reads `"8 traverses moved …"`.
  - `test_a_group_with_no_readings_is_left_alone`: one group all NaN. That group stays NaN, there are no warnings (`pytest.warns` not raised, using `warnings.simplefilter("error")`), and the note ends `"; 1 left alone (no readings)"`.
  - `test_despike_replaces_a_lone_glitch_and_spares_a_wide_peak`:
    - a smooth row with one +30 nT reading, and another row with an 8-reading −100 nT peak shaped like spec §3 (−20.5, −72.5, −100, −92.2, −45.9 …);
    - at the default window and threshold, the glitch becomes its window median, and every peak reading is unchanged;
    - the note is `"1 reading replaced"` (singular) or `f"{n} readings replaced"`.
  - `test_despike_never_touches_nan`: NaN in and around a glitch stay NaN, and a NaN never counts toward the window statistics.
  - `test_mag_steps_are_mag_only_in_menus`:
    - `"mag_zero"` is not in any group of `grouped_steps()`;
    - `grouped_steps("mag") == [("Magnetometer", ["mag_zero", "mag_destripe", "mag_despike"])]`;
    - `step_instrument("dewow") == "gpr"`.
  - `test_a_mag_stack_runs_through_stepstack`:
    - `StepStack.from_dicts(default_mag_stack())`, with source `MagReadings(data, MagSetup())`;
    - `result()`, `intermediate(1)`, `result_bypassing(0)` and `difference(0)` all run;
    - `difference(0).data` equals `data - result().data` while only Zero is on.

- [ ] **Step 2: Run them.** `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv/bin/python -m pytest packages/nsgeo-core/tests/test_mag_steps.py -q -p no:cacheprovider`. Expected: FAIL on import.

- [ ] **Step 3: Implement** `steps.py` and the `base.py` changes:
  - Despike: the window in readings is `max(3, round(window_m * setup.readings_per_metre) | 1)`, centred. The scale is `max(1.4826 * window MAD, MIN_SCALE_NT)`, with `MIN_SCALE_NT = 0.05` (the files' 2-decimal step). The test is `|x − window median| > threshold * scale`, and NaN-aware throughout.
  - If `StepStack.zero_ns`, `difference` or another path reads a Radargram-only attribute on the mag stack, guard it with `getattr` there. Don't give `MagReadings` a fake time axis.
  - Update the GPR sweeps named under Files to iterate `[n for n in available_steps() if step_instrument(n) == "gpr"]`.

- [ ] **Step 4: Run** the new file and the whole core + pure tier. Expected: PASS, with the skip count unchanged.

- [ ] **Step 5: Set Despike's starting values from the real files.** Add these real-data tests to `test_mag_real_files.py`:
  - `test_real_zero_the_grid_centres_every_grid`: nanmedian 0 for all six, NaN counts equal to `MISSING`.
  - `test_real_destripe_groups_are_row_mod_4`: for `MagSetup()` the groups equal `row % 4`. After Destripe, the four group medians are 0 within 1e-9 and the spread of example1's row-mod-4 means drops below 0.3 nT (raw 1.34 nT).
  - `test_real_despike_defaults_spare_every_clipped_peak`. At the default window and threshold:
    - example3 row 14, example6 row 32 and example2 row 24 are unchanged within ±5 readings of each row's pinned reading (its `argmin` or `argmax` of |value|);
    - example5 rows 48–51, columns 220–232, are unchanged;
    - the total replaced over all six files is between 1 and 10 (spec §3: about 5 genuine glitches).
  - `test_real_wide_despike_removes_example5s_dipole`: at a wide window (the smallest of 2, 3 or 4 m that works, keeping the default threshold), no reading with |v| ≥ 99 is left in example5 rows 48–51, columns 220–232.

  Sweep `window_m` ∈ {0.375, 0.625, 0.875} and `threshold` ∈ {3, 4, 6, 8}. Choose the smallest window, then the smallest threshold, that passes the first two tests. Put the chosen values in `Despike.schema()` defaults and the module docstring with the counts seen per file, and report them in the task report.

- [ ] **Step 6: Run the real-data tests** and confirm they ran: `-rs` shows no skip for `test_mag_real_files.py`. Expected: PASS.

- [ ] **Step 7: Commit and push.** Message: `feat(mag): Zero the grid, Destripe and Despike as mag steps (M19b)`.

---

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

### Task 5: Review, deploy and walkthrough (coordinator and author; a human gate)

- [ ] Run the full QGIS tier, the whole-branch review (opus), and a fix wave if needed.
- [ ] **Before touching any profile:** run `pgrep -a qgis.bin` as its own step. Then make a fresh profile `ns_geo_m19b` linked to this worktree.
- [ ] Publish a walkthrough Artifact with a `db` capability, collection `checks`. It covers:
  - the defaults on a fresh import;
  - Zero's moved value on each of the six;
  - Destripe groups on example1, and Zero each traverse on a striped grid;
  - Despike's starting values on example2, example3, example5 and example6, and a wide window on example5's dipole;
  - presets;
  - Apply to mag grids…;
  - Difference;
  - the guide paragraph;
  - a GPR line's Processing panel unchanged.
- [ ] Stop and wait for the author's results. Fold them in, update the README roadmap (committed straight to main) and the memory. Merging asks first.
- [ ] Then write Plan B: Measure on a magnetometer grid and the additive normalisation.
