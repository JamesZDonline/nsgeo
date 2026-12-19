# Readability plan: splitting the big classes

The goal: a person looking for "where does Add data open its dialog?" can
guess the right file from its name. Each big class is split into pieces
that each do one job, live in a file named for that job and can be read
on their own. Behaviour does not change at all.

The rules for the work (what a good split looks like, what must not
change, which checks to run) are in the gnhf prompt that drives this
run. This file holds the plan and its progress. Each iteration does one
step: the next unticked step of the first unfinished file. It ticks the
step and records the file's line count after it. When every step of a
file is ticked, the next iteration runs the whole QGIS tier, writes that
area's section of `docs/code-map.md`, and marks the file done.

## The files

All paths are under `packages/nsgeo-qgis/nsgeo_qgis/` unless they say
otherwise. Line counts measured 2026-12-17, on main at 677238d2.

| # | File | Lines | Status |
|---|------|------:|--------|
| 1 | plugin.py | 4,668 | **done** (1,151 after the review commits); CI's whole QGIS tier is the check (call 35) |
| 2 | session.py | 2,625 | **done** (1,481, plus six modules in `session_parts/`); whole QGIS tier passed under call 35's rule; code map written |
| 3 | ui/slices_dock.py | 4,403 | not started |
| 4 | ui/profile_dock.py | 4,277 | not started |
| 5 | layers.py | 3,202 | not started |
| 6 | ui/profile_view.py | 2,271 | not started |
| 7 | slices_engine.py | 2,246 | not started |
| 8 | site_engine.py | 1,715 | not started |
| 9 | ui/edit_lines_dialog.py | 1,983 | not started |
| 10 | ui/site_scope.py | 1,706 | not started |
| 11 | ui/grid_dialog.py | 1,558 | not started |
| 12 | ui/survey_dock.py | 1,497 | not started |
| 13 | paraview_export.py | 1,279 | not started |
| 14 | ui/velocity_dialog.py | 1,274 | not started |
| 15 | `packages/nsgeo-core/src/nsgeo/project.py` | 1,321 | not started |
| 16 | slices_plan.py | 1,102 | not started |
| 17 | map_link.py | 1,092 | not started |

No other source file is over 1,000 lines.

## Running the checks from a gnhf worktree

- Real survey data: if `packages/nsgeo-core/tests/data/local/` holds only
  README.md, symlink every other entry of the main checkout's
  `packages/nsgeo-core/tests/data/local/` into it. Never copy or commit it.
- Pure tier: `PYTHONPATH=$PWD/packages/nsgeo-core/src:$PWD/packages/nsgeo-qgis
  /home/jameszd/Documents/GitHub/nsgeo/.venv/bin/python -m pytest
  packages/nsgeo-qgis/tests/pure -q`. Without the PYTHONPATH the shared
  venv tests the main checkout's code.
- QGIS tier: `packages/nsgeo-qgis/scripts/qgis_tests.sh <files>` already
  imports the worktree's own code.
- Every plugin.py step also runs the **smoke set**, which builds and
  unloads the whole plugin: `test_plugin_loads.py`,
  `test_plugin_slot_guards.py`, `test_plugin_panels_menu.py`,
  `test_plugin_survey_dock.py` (all under `packages/nsgeo-qgis/tests/qgis/`),
  then `qgis_tests.sh packages/nsgeo-qgis/tests/qgis -m real_data`.
- One known failure on this laptop (call 35):
  `test_plugin_cut_sections.py::test_an_open_cut_shows_the_message_when_its_engine_goes_away`
  depends on the machine's speed, and fails here on main as well.
  - A whole-tier run where this is the only failure counts as passing.
    Say so in the summary, and mark the file done.
  - Any other failure still means the file is not done.

---

## 1. plugin.py: `NsgeoPlugin`

### What the class does now

`NsgeoPlugin` (4,668 lines, 133 methods) does twenty jobs. The first two
stay in plugin.py; the other eighteen move out.

| Job | Methods and state now in plugin.py | Lines |
|-----|-------------------------------------|------:|
| QGIS entry points: build and tear down the toolbar and docks | `__init__`, `initGui`, `unload`, `_toolbar_action`, `_toolbar_menu_button`, `_build_add_data_button`, `_build_analysis3d_button`, `message`, `show_about` | ~720 |
| Toolbar state, and the Pick / Velocity / Trim / Spectrum modes | `_update_enabled`, `_toggle_pick_mode`, `_toggle_velocity_fit_mode`, `_on_trim_mode_changed`, `_on_spectrum_mode_changed`, `_on_spectrum_off_requested`, `_on_velocity_mode_requested` | ~125 |
| Site files: New, Open, Save, Find moved files, move the map onto the site | `new_site`, `open_site`, `_find_moved_files`, `_open_relocated`, `_after_open`, `_zoom_to_site`, `_zoom_if_pending`, `_drop_pending_zoom`, `save_with_prompt`; `_zoom_pending`, `_relocate_dialog` | 227 |
| Panels menu, layouts, one-time tabbing of the right-hand panels | `_tabify_slices_dock`, `_build_panels_menu`, `_set_panel_open`, `_apply_layout`, `_show_all_panels`, `_right_tab_docks`, `_default_layout`; `_want_tabify*`, `_TABIFIED_KEY`, `_SURFACES_TABIFIED_KEY`; the tabbing comments in `initGui` | ~225 |
| Gain strip: Processing's curve step drawn and edited on the Profile panel | `_curve_param_name`, `_sync_gain_strip`, `_refusal_above`, `_resync_gain_strip`, `_points_on_clock`, `_replace_gain_step`, `_on_gain_points`, `_on_gain_reset`; `_gain_owner`, `_gain_step`, `_gain_generation`; `RESET_TITLE`, `RESET_QUESTION` | 225 |
| The Map panel's slice and mag map drawn on their QGIS layers; own colours, Symbology, live Ramp | `_on_slice_changed`, `_on_own_style_changed`, `_open_slice_symbology`, `_own_slice_layer`, `_shown_slice`, `_refit_own_slice`, `_open_live_ramp`, `_follow_live_ramp`, `_canvas_extent_in`, `_on_mag_map_changed`, `_untick_mag_difference`, `_clear_mag_layer`, `_on_mag_own_style_changed`, `_open_mag_symbology`; `_live_ramp`, `_live_ramp_scope` | 218 |
| What a Survey click shows in the Map and Processing panels | `_open_mag_grid`, `_mag_grid_clicked`, `_gpr_item_clicked`, `_section_clicked` | 53 |
| The Cut tool on the map, and cut mode following the current layer | `_toggle_cut_tool`, `_drop_cut_tool`, `_on_map_tool_set`, `_on_cut_failed`, `_cut_grid_and_vertices`, `_on_cut_drawn`, `_on_current_layer_changed`, `_sync_cut_mode`, `_set_cut_mode_for`; `_cut_tool`; `OUTSIDE_TEXT` … `CUT_HINT_TEXT` | ~170 |
| The one instruction on the message bar during a map pick or Cut | `_say_pick`, `_pop_pick_message`; `_pick_message` | 25 |
| Picks the Profile panel asks to add, delete or undo | `_on_pick_requested`, `_on_pick_delete_requested`, `_on_pick_undo_requested`, `_add_cut_pick` | 66 |
| Picking a grid dialog's corners or polygon on the map | `_start_pick`, `_start_pick_polygon`, `_arm_pick`, `_finish_with_pick_tool` (module function) | 203 |
| The grid dialog: Add grid…, Edit grid…, Fit a grid to tracks | `open_grid_dialog`, `_open_grid_dialog`, `_edited_grid_velocity`, `fit_tracks`, `_moved_into`; `_grid_dialog`, `_grid_dialog_owner` | 329 |
| Add data ▸ GPR… and Magnetometer…, mag setup | `open_add_data_dialog`, `_add_data_from_toolbar`, `_add_data_from_survey`, `_new_gpr_grid`, `_reshow_add_data`, `_adopt_new_grid`, `_add_mag_from_toolbar`, `open_mag_import_dialog`, `_open_mag_import_dialog`, `_new_mag_grid`, `_on_mag_imported`, `open_mag_setup_dialog`, `show_mag_panel`; `_add_data_dialog`, `_mag_import_dialog` | 269 |
| Survey's line edits: Edit lines…, Move to grid, Set destagger… | `open_edit_lines_dialog`, `_open_edit_lines_dialog`, `move_lines`, `open_destagger_dialog`; `_edit_lines_dialogs` | 135 |
| Velocity dialogs: a line's, a grid's, and one velocity for many lines | `open_velocity_dialog`, `open_grid_velocity_dialog`, `_run_velocity_dialog`, `open_bulk_velocity_dialog`; `_velocity_dialog` | 170 |
| Slices' Choose… lines dialog | `open_line_choice_dialog`; `_line_choice_dialog` | 93 |
| Band times and the Temporal Controller for any GeoTIFF added to the project; adding an export's file as a layer | `_on_layers_added`, `_forget_timed_layers`, `_on_project_read`, `_refit_after_open`, `_fit_temporal_controller`, `_timed_layer_ids`; `_add_export_layer`, `_add_exported_layer`, `_norm_path` | 152 |
| Mag page's Export… | `_export_mag` | 87 |
| Slices page's Export… (GeoTIFF task) and Save cube… | `save_cube`, `export_geotiff`, `_export_grid`, `_export_site`, `_export_dialog`, `_export_own_style`, `_clip`, `_offer_export`, `_on_site_closed_for_export`, `_cancel_export`, `_finish_export`, `_finish_half_written`, `_restore_layers`, `_restore_note`, `_ExportJob`; `_export_epoch` | 661 |
| 3D Analysis menu: Surface from picks…, 3D view, Export for ParaView… | `open_view3d`, `_close_view3d`, `export_paraview`, `_export_progress`, `_surface_export`, `_select_picks`, `new_surface`, `build_surfaces`, `_after_surface_build`, `_report_surface_build`, `launch_paraview` (module function), `_PARAVIEW_KEY` | 320 |

None of these has a home yet. The existing helpers it already uses stay
as they are: `export_flow.py` (the export dialog's previews),
`export_task.py` (the background task), `slice_export.py` /
`site_export.py` (the writers), `site_zoom.py`, `ui/live_ramp.py`,
`scene3d.py`, `surfaces.py`, `cut_sections.py`, `maptools/`.

### Where each job goes

A new package, `nsgeo_qgis/plugin_parts/`: the parts `NsgeoPlugin`
builds in `initGui`, one job each. `plugin.py` keeps the QGIS entry
points, the toolbar and the modes.

| Module (under `plugin_parts/`) | Class | What it holds |
|---|---|---|
| `__init__.py` | `Reporter` (a `Protocol`) | The package docstring: what the parts are, who builds them, the two conventions below. |
| `site_files.py` | `SiteFiles` | New site…, Open site…, Save site and the save prompt; Find moved data files; moving the map onto a site just opened. |
| `panel_layout.py` | `PanelLayout` | The Panels menu, its three layouts, and tabbing Map and Surfaces onto Processing once. |
| `gain_curve_link.py` | `GainCurveLink` | Keeps the Profile panel's gain strip on the curve step selected in Processing, and writes its drags and Reset back to the step. |
| `map_drawing.py` | `MapDrawing` | Draws the Map panel's slice and mag map on their QGIS layers; the user's own colours, the Symbology pages, the live Ramp. |
| `survey_clicks.py` | `SurveyClicks` | What a click on a grid or a section in Survey turns the Map panel and Processing to. |
| `map_instruction.py` | `MapInstruction` | The one instruction on the message bar while a map pick or the Cut tool runs. |
| `cut_drawing.py` | `CutDrawing` | The toolbar's Cut tool: draw a path, add the cut to the grid under its first point, open it; cut mode follows the current layer. |
| `profile_picks.py` | `ProfilePicks` | Puts the picks the Profile panel asks for into the session (add, delete, undo) and says why one did not land. |
| `corner_picks.py` | `CornerPicks`, `finish_with_pick_tool` | Picking a grid dialog's corners, or its polygon, on the map. |
| `grid_dialog_flow.py` | `GridDialogFlow` | Add grid…, Edit grid… and Fit a grid to tracks: the modeless grid dialog and what its OK writes. |
| `add_data_flow.py` | `AddDataFlow` | Add data ▸ GPR… and Magnetometer…, New GPR/mag grid… from inside them, mag Change setup…, showing the Map panel after a mag import. |
| `line_edits_flow.py` | `LineEditsFlow` | Survey's Edit lines…, Move to grid and Set destagger…. |
| `velocity_flow.py` | `VelocityFlow` | Set velocity… for a line or a grid (with the fit shown on the profile while it is open) and Set velocity for N lines…. |
| `line_choice_flow.py` | `LineChoiceFlow` | The Slices page's Choose… lines dialog. |
| `exported_layers.py` | `BandTimes`, `ExportedLayers`, `norm_path` | Band times and the Temporal Controller for any GeoTIFF added to the project; adding an export's file to the map with its style. |
| `mag_export_flow.py` | `MagExportFlow` | The Mag page's Export…: the mag map as a GeoTIFF, at once. |
| `export_finish.py` | `ExportFinish`, `ExportJob` | When a Slices export task ends: add its layers, put back the ones it replaced, say what happened; cancelling on site close and unload. |
| `slice_export_flow.py` | `SliceExportFlow` | The Slices page's Export… (This grid or Whole site, asked for then started in the background) and Save cube…. |
| `analysis3d_flow.py` | `Analysis3DFlow`, `launch_paraview` | The 3D Analysis menu: Surface from picks… and building surfaces, the 3D view, Export for ParaView…. |

### What stays in plugin.py

The module docstring's two hazard notes (slot guards, modeless dialogs),
word for word: they are the conventions every part follows. `NsgeoPlugin`
keeps `__init__`, `initGui`, `unload`, the toolbar helpers,
`_update_enabled`, the Pick / Velocity / Trim / Spectrum mode slots,
`_resync_slice_band`, `_surface_export` (the factory `Surfaces` and
`Scene3D` are given before the Slices panel exists), `message` and
`show_about`. The toolbar tips stay too (`PICK_TIP`, `VELOCITY_TIP`,
`CUT_TIP`, `ADD_DATA_TIP`, …). Expected size afterwards: about 1,000
lines, most of it `initGui` and `unload`, which read top to bottom as the
table of contents.

### Conventions for every step

1. **The part's constructor takes what it needs, explicitly**: the
   session, `iface`, the docks and layers it uses, other parts. It keeps
   the attribute names the moved code already uses (`self.session`,
   `self.iface`, `self.slices_dock`, …), so moved code changes as little
   as possible. No `self._plugin`.
2. **Reporting.** Every part takes `reporter: Reporter` (the plugin) and
   calls `self._reporter.message(...)` where the moved code said
   `self.message(...)`. `Reporter` has only `message`. It is looked up at
   each call, so a test that replaces `plugin.message` after `initGui`
   (about 30 places in 15 test files do) still hears every part.
   `plugin.message` stays on `NsgeoPlugin`; the docks' `report` and
   `error` signals and `SiteLayers`' `on_info` stay connected to it.
3. **"See the module docstring".** Moved comments keep those words. Each
   part's module docstring ends with one line saying that its slots guard
   their bodies, and its dialogs are modeless, as plugin.py's module
   docstring explains, and that "the module docstring" in its comments
   means that one.
4. **Connections stay in `initGui`, in their order.** The plugin connects
   each signal to the part's method on the same line it connects it now.
   A part is built just before its first connection. Where a part needs
   a panel that is built later than one of its connections, that
   connection moves down to where the part is built, *only* when the
   signal has no other connection anywhere (grep
   `\.<signal>\.connect` across `nsgeo_qgis`); each step names the
   connections it moves. Nothing runs an event loop inside `initGui`, so
   nothing can fire in between. A signal with several connections (for
   example `session.site_closed`) never has a connection moved.
5. **Teardown order stays.** `unload` keeps every step, in order, and
   every comment. Where it calls or rejects something a part now owns,
   it calls the part's public method or attribute in the same place.
6. **`dispose()`.** A part holding a reference that `unload` sets to
   `None` today gets `dispose()`, which sets its own copies to `None`, so
   a slot that fires late still returns early exactly as before. The
   plugin calls it at the point `unload` used to clear that reference;
   by default right after the docks are set to `None`. Each step checks
   that no slot of the part can fire between the old and new clearing
   point.
7. **Names.** Moved methods keep their names. The ones the plugin now
   calls or connects across the class boundary lose their leading
   underscore (`_sync_gain_strip` → `sync_gain_strip`); tracked dialogs
   become public attributes for the same reason (`_grid_dialog` →
   `grid_dialog`). Nothing else is renamed.
8. **Tests** change only in how they reach the code: `plugin._grid_dialog`
   → `plugin.grid_dialog_flow.grid_dialog`;
   `monkeypatch.setattr(plugin_module, "zoom_to_site", …)` →
   the new module; `from nsgeo_qgis.plugin import OUTSIDE_TEXT` → the new
   module. Never what they assert or how they set up.
9. **Each new module starts with a short docstring**: what it holds, who
   builds it (`NsgeoPlugin.initGui`), what to open next.
10. **No test is left reaching the old home.** After each step, grep
    `packages/nsgeo-qgis/tests` for every name the step moved, in each
    form a test can use: `plugin_module.<name>`,
    `setattr(plugin_module, "<name>"`, `"nsgeo_qgis.plugin.<name>"`,
    `plugin.<name>` and `plugin._<name>`. Point every hit at the new
    home. This matters most for a name that `plugin.py` still imports for
    other code, such as `crs_transform`. A patch on such a name raises no
    error: it quietly stops reaching the moved code, and the test can
    still pass while it tests something else. Name the greps in the
    step's summary.

### Steps

Sizes are the method lines moved. "Tests that reach in" are the tests
that name moved code; update them to the new home. "Run" lists the QGIS
test files to run besides the smoke set and the real-data tests.

- [x] **Step 1. `plugin_parts/` and `SiteFiles`** (~230 lines).
  Create `plugin_parts/__init__.py` (docstring, `Reporter`). Move
  `new_site`, `open_site`, `_find_moved_files`, `_open_relocated`,
  `_after_open`, `_zoom_to_site`, `_zoom_if_pending`,
  `_drop_pending_zoom`, `save_with_prompt`, `_zoom_pending` and
  `_relocate_dialog` (→ public `relocate_dialog`) to
  `plugin_parts/site_files.py`, class `SiteFiles(session, iface,
  reporter)`. Built just before the toolbar; New/Open/Save connect to
  it; `grids_changed`/`lines_changed`/`site_closed` connect to
  `zoom_if_pending`/`drop_pending_zoom` on their current lines. `unload`
  rejects `site_files.relocate_dialog` and calls
  `site_files.save_with_prompt(...)` where it does now; `dispose()`
  where `self.session = None`.
  Tests that reach in: `test_plugin_relocate.py` (`_relocate_dialog`,
  `open_site`, `save_with_prompt`), `test_plugin_site_zoom.py`
  (`new_site`, `open_site`, patches `plugin_module.zoom_to_site`),
  `test_plugin_survey_dock.py` (`new_site`, `open_site`,
  `save_with_prompt`); check `test_plugin_layers.py`'s `open_site`.
  Run: those four. Lines after: **4,439** (site_files.py 282,
  `plugin_parts/__init__.py` 31). Done 2026-12-17: `_zoom_if_pending` and
  `_drop_pending_zoom` became public (`zoom_if_pending`,
  `drop_pending_zoom`), since the plugin connects them; `_zoom_pending`
  and the other helpers kept their names. `unload` checks
  `self.site_files is not None` before rejecting the dialog and before the
  save prompt, and calls `site_files.dispose()` just after
  `self.session = None` (not before it, so the loader comment's "on the
  next line" stays true). Tests repointed: `plugin.new_site`/`open_site`/
  `save_with_prompt`/`_relocate_dialog` → `plugin.site_files.…` in the
  four files; the two `zoom_to_site` patches in `test_plugin_site_zoom.py`
  now patch `nsgeo_qgis.plugin_parts.site_files`, and plugin.py no longer
  imports `zoom_to_site`, so a stale patch would raise rather than pass
  quietly. Greps for every moved name in each form found no other test.
  See call 16 for the one source comment changed.

- [x] **Step 2. `PanelLayout`** (~225 lines). Move `_tabify_slices_dock`,
  `_build_panels_menu`'s menu, `_set_panel_open`, `_apply_layout`,
  `_show_all_panels`, `_right_tab_docks`, `_default_layout`,
  `_want_tabify`, `_want_tabify_surfaces`, `_TABIFIED_KEY`,
  `_SURFACES_TABIFIED_KEY` and the tabbing comments in `initGui` to
  `plugin_parts/panel_layout.py`, class `PanelLayout(iface, docks,
  survey, profile, processing, map, surfaces, reporter)`. Built where
  `_build_panels_menu()` is called, once every dock exists; it builds
  the menu and schedules the one-time tabbing (`initializationCompleted`
  and the zero timer). The plugin adds the separator and the Panels
  button (`_toolbar_menu_button`, tip unchanged) around
  `panel_layout.menu`. This schedules the tabbing about twenty
  statements later in `initGui` than now (after the Mag and Map docks are
  built); see Calls to check. `unload` disconnects
  `panel_layout.tabify_slices_dock`; `panel_layout.dispose()` deletes
  the menu and drops the docks where `panels_menu` is deleted now.
  Tests that reach in: `test_plugin_panels_menu.py` (`_TABIFIED_KEY`,
  `panels_menu`), `test_plugin_loads.py` (`_TABIFIED_KEY`),
  `test_plugin_surfaces_dock.py` (`panels_menu`). `act_panels` stays on
  the plugin. Run: those three, `test_plugin_analysis3d_menu.py`,
  `test_plugin_map_dock.py`. Lines after: **4,228** (panel_layout.py
  296). Done 2026-12-17: `_tabify_slices_dock` became public
  (`tabify_slices_dock`), since `unload` disconnects it; the other
  methods and both settings keys kept their names. The constructor
  builds the menu (`panel_layout.menu`); the reading of the two settings,
  the `initializationCompleted` connection and the zero timer, with their
  comments, are a new method, `schedule_tabbing()`, which `initGui` calls
  next, so the tabbing is visible in `initGui`. That builds the menu
  just before scheduling the tabbing, the other way round from before
  (see call 17). `PanelLayout` holds the plugin's own `docks` list, not a
  copy (call 17). `unload` disconnects
  `panel_layout.tabify_slices_dock` behind `self.panel_layout is not
  None`, and calls `panel_layout.dispose()` where it deleted the menu;
  the menu's "Parented to the main window" comment moved into `dispose()`
  with the `deleteLater()` it describes. One new comment line in
  `initGui` names the part. Tests repointed: `plugin.panels_menu` →
  `plugin.panel_layout.menu` (`test_plugin_panels_menu.py`,
  `test_plugin_surfaces_dock.py`), `_TABIFIED_KEY` imported from
  `nsgeo_qgis.plugin_parts.panel_layout` (`test_plugin_panels_menu.py`,
  `test_plugin_loads.py`). Comments updated as pointers (call 16):
  `conftest.py`'s `FakeIface` (`_tabify_slices_dock`), plugin.py's
  `_PARAVIEW_KEY` ("like the key above", which had moved) and `unload`'s
  "(see `_want_tabify`)". Greps for every moved name in each form found
  no other test or source reference.

- [x] **Step 3. `GainCurveLink`** (~225 lines). Move `_curve_param_name`,
  `_sync_gain_strip`, `_refusal_above`, `_resync_gain_strip`,
  `_points_on_clock`, `_replace_gain_step`, `_on_gain_points`,
  `_on_gain_reset`, the `_gain_*` state with its comment, `RESET_TITLE`
  and `RESET_QUESTION` to `plugin_parts/gain_curve_link.py`, class
  `GainCurveLink(session, iface, processing_dock, profile_dock,
  reporter)`. Built just before `processing_dock.step_selected` is
  connected; the four connections (and their comments) stay where they
  are, pointed at the link. `unload`'s two `_gain_* = None` lines become
  `gain_curve.dispose()`, comment kept.
  Tests that reach in: `test_plugin_gain_strip.py` (every name above);
  `test_plugin_difference_presets.py:272` names
  `NsgeoPlugin._sync_gain_strip` in a docstring. Run: those two,
  `test_plugin_processing_dock.py`, `test_plugin_time_zero_drag.py`,
  `test_plugin_time_cutoff.py`. Lines after: **3,993** (gain_curve_link.py
  305). Done 2026-12-17: the plugin's attribute is `gain_curve_link`, not
  `gain_curve`, so it matches its module as `site_files` and
  `panel_layout` do. The four slots the plugin connects became public
  (`sync_gain_strip`, `resync_gain_strip`, `on_gain_points`,
  `on_gain_reset`); `_curve_param_name`, `_refusal_above`,
  `_points_on_clock`, `_replace_gain_step` and the `_gain_*` state kept
  their names, with the state's comment moved into the constructor. The
  link is built on the line before `step_selected` is first connected;
  the four connections and their comments stay where they were, with
  `_sync_gain_strip` in those comments renamed. `unload` calls
  `gain_curve_link.dispose()` where it set the two `_gain_*` to `None`;
  that line's comment moved into `dispose()` (as call 17 (c)), which also
  drops the two panels and the session (call 18). Tests repointed:
  `plugin._sync_gain_strip`/`_resync_gain_strip`/`_on_gain_points`/
  `_on_gain_reset`/`_gain_owner`/`_gain_step`/`_points_on_clock` →
  `plugin.gain_curve_link.…`, and `RESET_TITLE`/`RESET_QUESTION` read from
  `nsgeo_qgis.plugin_parts.gain_curve_link`, all in
  `test_plugin_gain_strip.py`. Pointer comments renamed (call 16): that
  file's docstrings, `test_plugin_difference_presets.py:272`,
  `test_plugin_loads.py:451`, and in source `ui/gain_strip.py`'s module
  docstring (three places said `plugin.py`) and `ui/profile_dock.py`
  (`handle_spec`'s docstring and two comments in the cutoff drag). Greps
  for every moved name in each form found no other test or source
  reference. Run: the five files above and the smoke set (416 passed),
  real_data (70 passed, 2 skipped). The two ui/ files changed only in
  comments, so their own QGIS tests were not run.

- [x] **Step 4. `MapDrawing`** (~220 lines). Move `_on_slice_changed`,
  `_on_own_style_changed`, `_open_slice_symbology`, `_own_slice_layer`,
  `_shown_slice`, `_refit_own_slice`, `_open_live_ramp`,
  `_follow_live_ramp`, `_canvas_extent_in`, `_on_mag_map_changed`,
  `_untick_mag_difference`, `_clear_mag_layer`,
  `_on_mag_own_style_changed`, `_open_mag_symbology` and the live-ramp
  state to `plugin_parts/map_drawing.py`, class `MapDrawing(iface,
  layers, slices_dock, mag_dock, processing_dock, slice_layer,
  mag_layer, reporter)`, which builds the `LiveRamp`. The plugin keeps
  creating and owning `slice_layer` and `mag_layer` (unload's order, and
  nine test files read them): `self.mag_layer = SliceLayer(...)` moves up
  beside `self.slice_layer = ...`, `MapDrawing` is built right after, and
  every connection then follows in its current order. `unload` cancels
  the ramp through `map_drawing.cancel_live_ramp()` where it does now,
  comment kept; `dispose()` with the docks.
  Tests that reach in: `test_plugin_site_scope.py` (`_live_ramp`,
  `_live_ramp_scope`); `test_plugin_loads.py:378` names
  `plugin._on_slice_changed` in a docstring. Run: those two,
  `test_plugin_own_colours.py`, `test_plugin_slice_layer.py`,
  `test_plugin_mag_dock.py`, `test_plugin_mag_steps_page.py`,
  `test_plugin_ramp_histogram.py`, `test_plugin_fill_flow.py`. Lines
  after: **3,780** (map_drawing.py 308). Done 2026-12-17: the plugin's
  attribute is `map_drawing`. The ten methods the plugin connects or
  hands across lost their underscore (`on_slice_changed`,
  `on_own_style_changed`, `open_slice_symbology`, `on_mag_map_changed`,
  `untick_mag_difference`, `clear_mag_layer`, `on_mag_own_style_changed`,
  `open_mag_symbology`, `open_live_ramp`, and `canvas_extent_in`, which
  `initGui` still sets as each layer's `extent_in`); `_own_slice_layer`,
  `_shown_slice`, `_refit_own_slice`, `_follow_live_ramp`, `_live_ramp` and
  `_live_ramp_scope` kept their names, the last two with their `#:`
  comments moved into the constructor. `MapDrawing` takes no session:
  nothing it does reads one. `initGui` now builds `slice_layer`, then
  `mag_layer`, then the part (which builds the `LiveRamp`), and every
  connection after that is on its old line, in its old order, pointed at
  the part; one new comment line names it. No QObject is created between
  the old and new places of the `LiveRamp`, so it keeps its place among
  the main window's children (call 6). `unload` cancels the ramp through
  `map_drawing.cancel_live_ramp()` where it did, comment kept, and calls
  `map_drawing.dispose()` right after `self.mag_dock = None`; `dispose()`
  drops the three panels, both layers and `layers` (call 19). Tests
  repointed: `plugin._live_ramp`/`_live_ramp_scope` →
  `plugin.map_drawing.…` (`test_plugin_site_scope.py`, 23 places). Pointer
  comments renamed (call 16): `test_plugin_loads.py`'s docstring and
  `ui/slices_dock.py` (one comment) now say `MapDrawing.on_slice_changed`.
  Greps for every moved name in each form found no other test or source
  reference, and no test replaces a layer or panel the part holds after
  `initGui`; no test patches `crs_transform` on the plugin module, which
  plugin.py still imports for the Cut tool. Run: the eight files above,
  `test_plugin_mag_export.py` (it reads `mag_layer`) and the smoke set
  (666 passed, about 17 minutes, most of it `test_plugin_site_scope.py`),
  real_data (70 passed, 2 skipped). `ui/slices_dock.py` changed only in
  one comment, so its own QGIS tests were not run.

- [x] **Step 5. `SurveyClicks`** (~55 lines). Move `_open_mag_grid`,
  `_mag_grid_clicked`, `_gpr_item_clicked`, `_section_clicked` to
  `plugin_parts/survey_clicks.py`, class `SurveyClicks(session,
  map_dock, mag_dock, reporter)`, built right after the Map panel and
  before Survey's `mag_grid_selected` connections, which keep their
  order (`mag_grid_clicked` first, then `open_mag_grid`). `dispose()`
  with the docks. Tests that reach in: none by name. Run:
  `test_plugin_mag_steps_page.py`, `test_plugin_map_dock.py`,
  `test_plugin_mag_grids_apart.py`. Lines after: **3,735**
  (survey_clicks.py 104). Done 2026-12-17: the plugin's attribute is
  `survey_clicks`. All four methods lost their underscore
  (`open_mag_grid`, `mag_grid_clicked`, `gpr_item_clicked`,
  `section_clicked`), since the plugin connects each one; they moved word
  for word apart from `self.message` → `self._reporter.message`. The part
  is built on the line after the Map and Surfaces panels join `docks`, just
  before the five connections, which stay on their lines and in their
  order, pointed at it; one new comment line names it. `unload` calls
  `survey_clicks.dispose()` right after `self.map_dock = None`; it drops
  both panels and the session (call 20). No test names the moved methods,
  emits these signals into anything but the panels, or replaces
  `plugin.session`, `plugin.map_dock` or `plugin.mag_dock` after
  `initGui`; greps for each old name in every form found no test or source
  reference outside `docs/superpowers/` (history, not touched). Run: the
  three files above, `test_plugin_mag_dock.py` (its `grid_chosen` reaches
  `open_mag_grid`) and the smoke set (306 passed, about 2 minutes),
  real_data (70 passed, 2 skipped).

- [x] **Step 6. `MapInstruction` and `CutDrawing`** (~195 lines). Move
  `_say_pick`, `_pop_pick_message` and `_pick_message` to
  `plugin_parts/map_instruction.py`, class `MapInstruction(iface)`
  (`say_pick`, `pop_pick_message`); the corner-pick code still in the
  plugin calls it. Move the Cut tool's nine methods, `_cut_tool` and the
  cut texts (`OUTSIDE_TEXT` … `CUT_HINT_TEXT`; `CUT_TIP` stays with the
  toolbar) to `plugin_parts/cut_drawing.py`, class `CutDrawing(iface,
  session, layers, map_link, instruction, reporter)`. Both are built
  before the toolbar; the Cut action connects to
  `cut_drawing.toggle_cut_tool`, then the plugin sets
  `cut_drawing.action = self.act_cut` (the toggle it unticks when
  another map tool takes the canvas). `_update_enabled` calls
  `cut_drawing.toggle_cut_tool(False)`. `currentLayerChanged`,
  `site_opened`/`site_closed` and `mapToolSet` connect on their current
  lines; `unload` disconnects the same methods and calls
  `cut_drawing.drop_cut_tool()` where it does now; `dispose()` where
  `self.map_link = None`.
  Tests that reach in: `test_plugin_cut_drawing.py` (the cut texts,
  `_cut_tool`, `_on_cut_drawn`, patches `plugin_module.crs_transform`),
  `test_plugin_mag_grids_apart.py` (`OUTSIDE_TEXT`,
  `_cut_grid_and_vertices`), `test_plugin_slot_guards.py` (patches
  `plugin._pop_pick_message` → `plugin.map_instruction`). Run: those
  three, `test_plugin_map_link_cuts.py`, `test_cut_tool.py`,
  `test_plugin_grid_dialog.py`, `test_plugin_analysis3d_menu.py`. Lines
  after: **3,547** (cut_drawing.py 243, map_instruction.py 51). Done
  2026-12-18: the plugin's attributes are `map_instruction` and
  `cut_drawing`, and `CutDrawing` takes and keeps `map_instruction` (not
  `instruction`), so the name is the same in the plugin, the part and the
  module (call 21). `say_pick`, `pop_pick_message`, `toggle_cut_tool`,
  `drop_cut_tool`, `on_map_tool_set`, `on_current_layer_changed` and
  `sync_cut_mode` lost their underscore, since the plugin connects or calls
  each; `_on_cut_drawn`, `_on_cut_failed`, `_cut_grid_and_vertices`,
  `_set_cut_mode_for`, `_cut_tool` and `_pick_message` kept their names,
  the last two with their `#:` comments moved into the constructors. Code
  moved word for word apart from those renames (in one comment too),
  `self.message` → `self._reporter.message`, the two `self._say_pick`/
  `self._pop_pick_message` calls → `self.map_instruction.…`, and
  `on_map_tool_set`'s `self.act_cut` → `self.action`. Both parts are
  built on the lines after `SiteFiles`, before the toolbar, under one new
  comment line; neither creates a QObject there (the `CutTool` is still
  made when the toggle goes on). The Cut action connects to
  `cut_drawing.toggle_cut_tool` on its old line and `initGui` then sets
  `cut_drawing.action`; the four cut-mode connections stay on their lines,
  in their order. `unload` disconnects the part's two slots and calls
  `cut_drawing.drop_cut_tool()` where it did, and calls
  `cut_drawing.dispose()` right after `self.map_link = None` (call 21).
  `_update_enabled` and the four corner-pick call sites call the parts.
  Seven imports plugin.py no longer used were dropped (`math`, `np`,
  `QgsCoordinateReferenceSystem`, `QgsCsException`, `QgsMessageBarItem`,
  `crs_transform`, `CutTool`), so a stale `crs_transform` patch on the
  plugin module would now raise. Tests repointed: the six cut texts
  imported from `nsgeo_qgis.plugin_parts.cut_drawing`
  (`test_plugin_cut_drawing.py`, and `OUTSIDE_TEXT` in
  `test_plugin_mag_grids_apart.py`); `plugin._on_cut_drawn`/`_cut_tool`/
  `_cut_grid_and_vertices` → `plugin.cut_drawing.…`; the two
  `crs_transform` patches and the `real = …` read in
  `test_plugin_cut_drawing.py` now use
  `nsgeo_qgis.plugin_parts.cut_drawing`; `test_plugin_slot_guards.py`
  patches `plugin.map_instruction`'s `pop_pick_message`. Pointer comments
  changed (call 16): `maptools/cut_tool.py`'s module docstring and
  `tests/pure/test_no_orphan_signals.py`'s note on `failed` (call 21).
  Greps for every moved name, bare (so every form), across
  `packages/` and `docs/` outside `docs/superpowers/`, found no other
  reference, and no test replaces `plugin.session`, `layers`, `map_link`,
  `act_cut` or `iface` after `initGui`. Run: the seven files above,
  `test_pick_tool.py` and `test_plugin_add_data_dialog.py` (corner picks
  show their instruction through the new part) and the smoke set (530
  passed, about 2.5 minutes), real_data (70 passed, 2 skipped).

- [x] **Step 7. `ProfilePicks`** (~65 lines). Move `_on_pick_requested`,
  `_on_pick_delete_requested`, `_on_pick_undo_requested`,
  `_add_cut_pick` to `plugin_parts/profile_picks.py`, class
  `ProfilePicks(session, profile_dock, cut_sections, reporter)`, built
  right after `self.cut_sections = CutSections(...)`. The three
  `profile_dock.pick*_requested` connections move down to it (each is
  that signal's only connection; ProfileDock's own `view.pick_requested`
  is a different signal). `dispose()` with the docks.
  Tests that reach in: `test_plugin_cut_picks.py`,
  `test_plugin_cut_refine.py`, `test_plugin_pick_editing.py`
  (`_on_pick_requested`). Run: those three, `test_plugin_loads.py`
  (already in the smoke set). Lines after: **3,489** (profile_picks.py
  116). Done 2026-12-18: the plugin's attribute is `profile_picks`. The
  three slots the plugin connects lost their underscore
  (`on_pick_requested`, `on_pick_delete_requested`,
  `on_pick_undo_requested`); `_add_cut_pick` kept its name. Code moved word
  for word apart from those renames (one in a docstring) and
  `self.message` → `self._reporter.message`. The part is built on the line
  after `map_link.set_sections(...)`, so the three cut-section lines stay
  together, under one new comment line, and the three connections follow
  it in their old order. A grep of `\.pick_requested\.connect`,
  `\.pick_delete_requested\.connect` and `\.pick_undo_requested\.connect`
  across `nsgeo_qgis` found each `profile_dock` signal connected only
  there (the other hits are ProfileView's and GridDialog's own signals).
  The part creates no QObject. `unload` calls `profile_picks.dispose()`
  right after `self.profile_dock = None`, before `gain_curve_link.dispose()`;
  it drops the panel, the cut sections and the session (call 22). Tests
  repointed: `plugin._on_pick_requested(...)` →
  `plugin.profile_picks.on_pick_requested(...)` in
  `test_plugin_cut_picks.py` (5 places, and one docstring),
  `test_plugin_cut_refine.py` (5) and `test_plugin_pick_editing.py` (1).
  Pointer comments renamed (call 16): `ui/profile_dock.py`'s note in
  `_pick` and `tests/pure/test_no_orphan_signals.py` (three notes on
  `pick_requested` and `pick_delete_requested`). Greps for every moved
  name, bare, across `packages/` and `docs/` outside `docs/superpowers/`
  found no other reference; no test replaces `plugin.session`,
  `profile_dock` or `cut_sections` after `initGui` (one mutates the
  `CutSections` object's `section`, which the part shares). Run: the three
  files above, `test_plugin_velocity_shortcut.py` and
  `test_plugin_profile_spectrum.py` (they click picks through the full
  plugin) and the smoke set (372 passed, about 4 minutes), real_data (70
  passed, 2 skipped).

- [x] **Step 8. `CornerPicks`** (~200 lines). Move `_start_pick`,
  `_start_pick_polygon`, `_arm_pick` and the module function
  `_finish_with_pick_tool` (→ `finish_with_pick_tool`) to
  `plugin_parts/corner_picks.py`, class `CornerPicks(iface,
  map_instruction, reporter)`, built beside `MapInstruction`. Then point
  map_instruction.py's module docstring, which names plugin.py's
  `_arm_pick`, at `CornerPicks` (its moved `#:` comment says "see
  `_arm_pick`" and stays word for word). The grid dialog code still
  in the plugin connects the dialog's pick requests to it and imports
  `finish_with_pick_tool`. Tests that reach in: none by name. Run:
  `test_plugin_grid_dialog.py`, `test_pick_tool.py`,
  `test_plugin_add_data_dialog.py`. Lines after: **3,289**
  (corner_picks.py 250). Done 2026-12-18: the plugin's attribute is
  `corner_picks`. `start_pick` and `start_pick_polygon` lost their
  underscore, since the plugin's grid dialog code connects them, and
  `finish_with_pick_tool` lost its, since plugin.py imports it for the
  dialog's `finished`; `_arm_pick` is called only inside the class and kept
  its name. Code moved word for word apart from those renames and
  `self.message` → `self._reporter.message` (seven places); the section
  comment "picking on the map (#63, spec §4.7)" moved with the methods. The
  part is built on the line after `CutDrawing`, before the toolbar, under
  one new comment line; it creates no QObject (each pick still makes its
  own `PickPointTool`). The three lambdas in `_open_grid_dialog` call
  `self.corner_picks.…`, looked up at each emit as `self._start_pick` was.
  No `dispose()` (call 23). Three imports plugin.py no longer used were
  dropped (`sip`, `QgsPointXY`, `CORNER_ROLES`). Pointer comments changed
  (call 16, call 23): map_instruction.py's module docstring as planned;
  `maptools/pick_tool.py` (module docstring, three places, and `dispose()`'s
  docstring); `tests/pure/test_no_orphan_signals.py` (two notes); and
  `_start_pick()` → `CornerPicks.start_pick()` in three plugin.py comments
  (`unload` and two in `_open_grid_dialog`) and three
  `test_plugin_grid_dialog.py` comments. Greps for every moved name, bare,
  across `packages/` and `docs/` outside `docs/superpowers/` found no other
  reference; no test patches `sip`, `QgsPointXY`, `PickPointTool` or
  `CORNER_ROLES` on the plugin module, or replaces `plugin.iface` or
  `plugin.map_instruction` after `initGui` (`test_plugin_slot_guards.py`
  patches the `MapInstruction` object's `pop_pick_message`, which the part
  shares). Run: the three files above and the smoke set (484 passed, about
  1m40s), real_data (70 passed, 2 skipped). Only `test_pick_tool.py` and
  `test_plugin_grid_dialog.py` trigger a map pick.

- [x] **Step 9. `GridDialogFlow`** (~330 lines). Move `open_grid_dialog`,
  `_open_grid_dialog`, `_edited_grid_velocity`, `fit_tracks`,
  `_moved_into`, `_grid_dialog` (→ `grid_dialog`) and
  `_grid_dialog_owner` (→ `owner`) to `plugin_parts/grid_dialog_flow.py`,
  class `GridDialogFlow(session, iface, corner_picks, map_instruction,
  reporter)`, built before the toolbar (Add grid…'s lambda and Survey's
  add/edit grid and fit-tracks requests connect to it on their current
  lines). The Add data code still in the plugin opens grid dialogs
  through it and sets its `owner`. `unload` rejects
  `grid_dialog_flow.grid_dialog` where it does now, comment kept.
  Tests that reach in: `test_plugin_grid_dialog.py` (`_grid_dialog`,
  `fit_tracks`, `open_grid_dialog`), `test_plugin_add_data_dialog.py`,
  `test_plugin_grid_velocity_dialog.py`, `test_plugin_mag_import_dialog.py`
  (`_grid_dialog`; patches `plugin.open_grid_dialog`),
  `test_plugin_slot_guards.py` (`_grid_dialog`, `open_grid_dialog`,
  patches `plugin_module.GridDialog`). Run: those five. Added at step 8:
  plugin.py's `finish_with_pick_tool` import (from corner_picks.py) and
  `PickPointTool` import go with the dialog's `finished` if nothing else in
  plugin.py uses them; the three pick lambdas become
  `self.corner_picks.start_pick…`; and these pointers to plugin.py's
  `open_grid_dialog()` and its `finished` then name grid_dialog_flow.py:
  corner_picks.py's module docstring (three places),
  `maptools/pick_tool.py`'s `dispose()` docstring ("the finalisers in
  `plugin_parts/corner_picks.py` and `plugin.py`") and
  `tests/pure/test_no_orphan_signals.py`'s note on `pick_requested`
  ("plugin.py's open_grid_dialog"). Lines after: **2,966**
  (grid_dialog_flow.py 401). Done 2026-12-18: the plugin's attribute is
  `grid_dialog_flow`. Moved in source order (`open_grid_dialog`,
  `_open_grid_dialog`, `fit_tracks`, `_moved_into`, `_edited_grid_velocity`),
  word for word apart from `self._grid_dialog` → `self.grid_dialog` and
  `self._grid_dialog_owner` → `self.owner` (also in two `clear_if_current`
  comments) and `self.message` → `self._reporter.message` (fifteen places);
  checked by diffing against HEAD, which shows only ruff's rewrapping of six
  calls. Only `open_grid_dialog` and `fit_tracks` are reached from outside,
  and they had no underscore; the other three kept their names. The
  plugin's `__init__` comment on the owner moved into the part's
  constructor, renamed the same way. The "dialogs (provided by later
  tasks)" section comment stays in plugin.py, over the Add data code. The
  part is built on the line after `CornerPicks`, before the toolbar, under
  one new comment line; it creates no QObject. Add grid… and Survey's
  `add_grid_requested`, `edit_grid_requested` and `fit_tracks_requested`
  stay on their lines and in their order (the two lambdas look the part up
  at each emit, as they looked up `self.open_grid_dialog`). `_new_mag_grid`
  and `_new_gpr_grid` reach the dialog, its `owner` and `open_grid_dialog`
  through `self.grid_dialog_flow`. `unload` rejects
  `grid_dialog_flow.grid_dialog` where it rejected `_grid_dialog`, comment
  kept, and calls `grid_dialog_flow.dispose()` right after
  `site_files.dispose()`, which drops the part's session where the plugin's
  is dropped (call 24). Imports plugin.py no longer uses were dropped
  (`dataclasses`, `Grid`, `fit_frame`, `measure_spacing`,
  `CORNER_TABLE_ORDER`, `SizeSuggestion`, `PickPointTool`,
  `finish_with_pick_tool`, `DEFAULT_SPACING`, `GridDialog`). Tests
  repointed (how they reach the code only): `plugin._grid_dialog`,
  `plugin.open_grid_dialog(…)` and `plugin.fit_tracks(…)` →
  `plugin.grid_dialog_flow.…` in the five files above (ruff rewrapped two
  asserts); `monkeypatch.setattr(plugin, "open_grid_dialog", …)` → on
  `plugin.grid_dialog_flow`; `test_plugin_slot_guards.py`'s `GridDialog`
  patch now targets `nsgeo_qgis.plugin_parts.grid_dialog_flow`. Pointer
  comments renamed (call 16): the planned three (corner_picks.py's module
  docstring, three places; `maptools/pick_tool.py`'s `dispose()` docstring,
  rewrapped; `test_no_orphan_signals.py`'s note), plus `ui/import_dialog.py`'s
  module docstring, six plugin.py comments on code that stays (`unload`'s
  "see open_grid_dialog()", and five in the Add data and Choose… lines code)
  and four test comments in `test_plugin_grid_dialog.py` (call 24). Not
  renamed: plugin.py's module docstring (step 19 now covers it, call 24).
  Greps, bare, across `packages/` and `docs/` outside `docs/superpowers/`
  for `_grid_dialog`, `_grid_dialog_owner`, `open_grid_dialog`,
  `fit_tracks`, `_moved_into`, `_edited_grid_velocity`, and for every
  dropped import on the plugin module, found nothing else left at the old
  home; no test replaces `plugin.session`, `plugin.iface`,
  `plugin.corner_picks` or `plugin.map_instruction` after `initGui`. Run:
  the five files above, `test_pick_tool.py`, `test_plugin_import_dialog.py`
  and the smoke set (611 passed, about 3m30s); real_data (70 passed,
  2 skipped).

- [x] **Step 10. `AddDataFlow`** (~270 lines). Move the twelve Add data
  and mag-import methods listed above, `show_mag_panel`,
  `_add_data_dialog` (→ `add_data_dialog`) and `_mag_import_dialog`
  (→ `mag_import_dialog`) to `plugin_parts/add_data_flow.py`, class
  `AddDataFlow(session, iface, grid_dialog_flow, survey_dock, map_dock,
  mag_dock, reporter)`, built once the Map panel exists. Connections
  that move down to it (each the only one on its signal): Add data ▸
  GPR… and Magnetometer… (out of `_build_add_data_button`, which keeps
  building the menu), Survey's `import_requested`,
  `mag_import_requested`, `mag_setup_requested`. `unload` rejects both
  dialogs where it does now, comments kept; `dispose()` with the docks.
  Tests that reach in: `test_plugin_add_data_dialog.py`,
  `test_plugin_gps_formats.py`, `test_plugin_gps_import_dialog.py`,
  `test_plugin_import_dialog.py` (`_add_data_dialog`,
  `open_add_data_dialog`), `test_plugin_mag_import_dialog.py`
  (`_mag_import_dialog`, `open_mag_import_dialog`),
  `test_plugin_mag_setup_dialog.py` (`open_mag_setup_dialog`),
  `test_plugin_panels_menu.py` (`show_mag_panel`),
  `test_plugin_slot_guards.py`. Run: those eight. Added at step 9: the
  Add data code reaches the grid dialog through `self.grid_dialog_flow`
  (`grid_dialog`, `owner`, `open_grid_dialog`), so the moved
  `_new_gpr_grid` and `_new_mag_grid` use `self.grid_dialog_flow.…`; the
  plugin.py comments that now say `GridDialogFlow.open_grid_dialog()` move
  with the Add data code as they are. Lines after: **2,709**
  (add_data_flow.py 347). Done 2026-12-18: the plugin's attribute is
  `add_data_flow`. Moved in source order (`show_mag_panel`, then
  `_add_data_from_toolbar` … `open_add_data_dialog`), word for word apart
  from `_add_data_from_toolbar`, `_add_mag_from_toolbar` and
  `_add_data_from_survey` losing their underscore (the plugin connects
  them), `self._add_data_dialog` → `self.add_data_dialog` and
  `self._mag_import_dialog` → `self.mag_import_dialog` (also in one comment)
  and `self.message` → `self._reporter.message` (eighteen places); a diff
  against HEAD shows only those and ruff's rewrapping of eight calls.
  `open_add_data_dialog`, `open_mag_import_dialog`, `open_mag_setup_dialog`
  and `show_mag_panel` had no underscore; `_open_mag_import_dialog`,
  `_new_mag_grid`, `_new_gpr_grid`, `_reshow_add_data`, `_adopt_new_grid`
  and `_on_mag_imported` are called only inside the class and kept their
  names. The part is built on the line after the Survey click connections
  (`mag_dock.grid_chosen`), before `PanelLayout`, under one new comment
  line; it creates no QObject. The five planned connections moved down to
  it, in their old order: GPR… and Magnetometer… (out of
  `_build_add_data_button`, which still builds the menu and the
  Magnetometer… tooltip), then Survey's `import_requested`,
  `mag_import_requested` and `mag_setup_requested`. A grep of each
  `\.<signal>\.connect` across `nsgeo_qgis` found each connected only
  there. The Mag page's `setup_requested` stays on its line, pointed at the
  part. `unload` rejects `add_data_flow.add_data_dialog` and
  `add_data_flow.mag_import_dialog` where it rejected the plugin's, comment
  kept, each behind `self.add_data_flow is not None`, and calls
  `add_data_flow.dispose()` right after `survey_clicks.dispose()` (call 25).
  Three imports plugin.py no longer uses were dropped (`AddDataDialog` and
  `opening_mode`, `MagImportDialog`, `MagSetupDialog`); no test patched any
  of them on the plugin module. Tests repointed (how they reach the code
  only): `plugin._add_data_dialog`, `plugin._mag_import_dialog`,
  `plugin.open_add_data_dialog`, `plugin.open_mag_import_dialog`,
  `plugin.open_mag_setup_dialog` and `plugin.show_mag_panel` /
  `shown_plugin.show_mag_panel` → `….add_data_flow.…` (154 places in
  `test_plugin_add_data_dialog.py`, `_gps_formats`, `_gps_import_dialog`,
  `_import_dialog`, `_mag_import_dialog`, `_mag_setup_dialog`,
  `_panels_menu` and `_slot_guards`; ruff rewrapped some lines in the
  first). Pointer comments renamed (call 16, call 25): `ui/add_data_dialog.py`'s
  and `ui/mag_import_dialog.py`'s module docstrings,
  `test_no_orphan_signals.py`'s note on `new_grid_requested`, and three
  plugin.py comments on code that stays (Edit lines' "open_add_data_dialog()'s
  shape", and two in Choose… lines). Not renamed: plugin.py's module
  docstring (`self._add_data_dialog`, step 19). Greps, bare, across
  `packages/` and `docs/` outside `docs/superpowers/` for every moved name
  and every dropped import found nothing else left at the old home; no test
  replaces `plugin.session`, `iface`, `survey_dock`, `map_dock`, `mag_dock`
  or `grid_dialog_flow` after `initGui`. Run: the eight files above,
  `test_plugin_mag_dock.py` (its Change setup… reaches the part),
  `test_plugin_grid_dialog.py` and the smoke set (679 passed, about 3m40s);
  real_data (70 passed, 2 skipped).

- [x] **Step 11. `LineEditsFlow`** (~135 lines). Move
  `open_edit_lines_dialog`, `_open_edit_lines_dialog`, `move_lines`,
  `open_destagger_dialog` and `_edit_lines_dialogs`
  (→ `edit_lines_dialogs`) to `plugin_parts/line_edits_flow.py`, class
  `LineEditsFlow(session, iface, reporter)`, built before the Survey
  panel; its connections stay on their lines. `unload` closes
  `line_edits.edit_lines_dialogs` where it does now.
  Tests that reach in: `test_plugin_edit_lines_apply.py`,
  `test_plugin_edit_lines_dialog.py` (`_edit_lines_dialogs`,
  `open_edit_lines_dialog`, `move_lines`), `test_plugin_site_scope.py`
  (`move_lines`), `test_plugin_slot_guards.py`. Run: those four and the
  other `test_plugin_edit_lines_*.py`. Lines after: **2,581**
  (line_edits_flow.py 183). Done 2026-12-18: the plugin's attribute is
  `line_edits_flow`. The four methods moved in source order, word for word
  apart from `self._edit_lines_dialogs` → `self.edit_lines_dialogs` (seven
  places) and `self.message` → `self._reporter.message` (eleven places); a
  diff against HEAD shows only those and ruff's rewrapping of two calls.
  `open_edit_lines_dialog`, `move_lines` and `open_destagger_dialog` had no
  underscore; `_open_edit_lines_dialog` is called only inside the class and
  kept its name. Its comment "AddDataFlow.open_add_data_dialog()'s shape"
  moved with it as it was. The part is built on the line before
  `SurveyDock`, under one new comment line; it creates no QObject. Survey's
  `edit_lines_requested`, `move_lines_requested` and `destagger_requested`
  stay on their lines, in their order, pointed at the part; nothing moved
  down. `unload` closes `line_edits_flow.edit_lines_dialogs` where it
  closed the plugin's, comment kept, now behind `self.line_edits_flow is
  not None` (before initGui the dict was empty, so the loop did nothing
  either way), and calls `line_edits_flow.dispose()` right after
  `grid_dialog_flow.dispose()`, after `self.session = None` (call 26).
  One import plugin.py no longer uses was dropped (`EditLinesDialog`); no
  test patched it on the plugin module. Tests repointed (how they reach
  the code only): `plugin._edit_lines_dialogs`,
  `plugin.open_edit_lines_dialog` and `plugin.move_lines` →
  `plugin.line_edits_flow.…` (24 places in
  `test_plugin_edit_lines_dialog.py`, `_edit_lines_apply`, `_slot_guards`
  and `_site_scope`; ruff rewrapped one assert in the first). Pointer
  comment renamed (call 16): `ui/edit_lines_dialog.py`'s module docstring
  ("plugin.py's open_edit_lines_dialog is the pattern" →
  "plugin_parts/line_edits_flow.py's …", one line, not rewrapped). Greps,
  bare, across `packages/` and `docs/` outside `docs/superpowers/` for
  `_edit_lines_dialogs`, `open_edit_lines_dialog`,
  `_open_edit_lines_dialog`, `move_lines`, `open_destagger_dialog` and
  `EditLinesDialog` found nothing else left at the old home (the other
  `move_lines` hits are `SiteSession.move_lines`); the Set destagger tests
  in `test_plugin_survey_dock.py` reach the part through
  `destagger_requested.emit`, and patch `QInputDialog` on the Qt class.
  No test replaces `plugin.session` or `plugin.iface` after `initGui`.
  Run: the seven `test_plugin_edit_lines_*.py`, `test_plugin_slot_guards.py`
  and the rest of the smoke set (414 passed, about 1m45s);
  `test_plugin_site_scope.py` (203 passed, about 10m30s); real_data
  (70 passed, 2 skipped).

- [x] **Step 12. `VelocityFlow`** (~170 lines). Move
  `open_velocity_dialog`, `open_grid_velocity_dialog`,
  `_run_velocity_dialog`, `open_bulk_velocity_dialog` and
  `_velocity_dialog` (→ `velocity_dialog`) to
  `plugin_parts/velocity_flow.py`, class `VelocityFlow(session, iface,
  profile_dock, reporter)`, built right after the Profile panel. Survey's
  `grid_velocity_requested`, `line_velocity_requested` and
  `bulk_velocity_requested` connections move down to it (each the only
  one). `unload` rejects `velocity.velocity_dialog` where it does now;
  `dispose()` with the docks.
  Tests that reach in: `test_plugin_antsep_dialog.py`,
  `test_plugin_velocity_dialog.py` (`open_velocity_dialog`),
  `test_plugin_fit_review.py` (`_velocity_dialog`,
  `open_velocity_dialog`, `open_grid_velocity_dialog`),
  `test_plugin_grid_velocity_dialog.py`, `test_plugin_slot_guards.py`
  (`_run_velocity_dialog`). Run: those five,
  `test_plugin_velocity_box.py`. Lines after: **2,415**
  (velocity_flow.py 243). Done 2026-12-18: the plugin's attribute is
  `velocity_flow`, like the other flows' (the `velocity.` above was
  shorthand). The four methods moved in source order
  (`open_bulk_velocity_dialog`, `open_velocity_dialog`,
  `open_grid_velocity_dialog`, `_run_velocity_dialog`), word for word
  apart from `self._velocity_dialog` → `self.velocity_dialog` (nine
  places) and `self.message` → `self._reporter.message` (eight places); a
  diff against HEAD shows only those and ruff's rewrapping of six calls.
  `_run_velocity_dialog` is called only inside the class and kept its
  name. The tracked dialog's #185 comment moved with it into the part's
  `__init__`. The part is built right after the Profile panel joins
  `docks`, under one new comment line; it creates no QObject. Survey's
  `grid_velocity_requested`, `line_velocity_requested` and
  `bulk_velocity_requested` connections moved down to it from the Survey
  block, in their old order; grep `\.<signal>\.connect` across
  `nsgeo_qgis` finds one each. `unload` rejects
  `velocity_flow.velocity_dialog` where it rejected the plugin's, comment
  kept, and calls `velocity_flow.dispose()` right after
  `gain_curve_link.dispose()`, just after `self.profile_dock = None`
  (call 27). Eight imports plugin.py no longer uses were dropped
  (`ProjectError`, `VelocityModel`, `VELOCITY_DECIMALS`,
  `velocity_number`, `QInputDialog`, `FitReview`, `InputGate`,
  `VelocityDialog`); no test patched any of them on the plugin module.
  Tests repointed (how they reach the code only):
  `plugin.open_velocity_dialog`, `plugin.open_grid_velocity_dialog`,
  `plugin._velocity_dialog` and `plugin._run_velocity_dialog` →
  `plugin.velocity_flow.…` (77 places in `test_plugin_fit_review.py`,
  `_velocity_dialog`, `_grid_velocity_dialog`, `_antsep_dialog` and
  `_slot_guards`). Two of those calls had a trailing comment that the
  longer path pushed past 100 characters; the comment now sits word for
  word on the line above (call 27). No pointer comment needed renaming:
  the other mentions are bare names that are still the methods' names
  (`test_plugin_survey_dock.py:421`, `test_plugin_slot_guards.py:126`),
  and `ui/input_gate.py`'s "plugin.py's modal-dialog note" means the
  hazard note, which stays. Greps, bare, across `packages/` and `docs/`
  outside `docs/superpowers/` for the five moved names and the eight
  dropped imports found nothing else left at the old home. No test
  replaces `plugin.session`, `iface` or `profile_dock` after `initGui`.
  Run: the five files above, `test_plugin_velocity_box.py`,
  `test_plugin_line_selection.py` (a bulk velocity) and the smoke set
  (459 passed, about 8m); real_data (70 passed, 2 skipped).

- [x] **Step 13. `LineChoiceFlow`** (~95 lines). Move
  `open_line_choice_dialog` and `_line_choice_dialog`
  (→ `line_choice_dialog`) to `plugin_parts/line_choice_flow.py`, class
  `LineChoiceFlow(session, iface, slices_dock, reporter)`, built right
  after the Slices panel and before `choose_lines_requested` is
  connected. `unload` rejects it where it does now; `dispose()` with the
  docks. Tests that reach in: `test_plugin_loads.py`,
  `test_plugin_site_scope.py` (`_line_choice_dialog`,
  `open_line_choice_dialog`). Run: those two,
  `test_plugin_line_choice_dialog.py`. Since step 12, also rename the
  pointer in `VelocityFlow._run_velocity_dialog`'s `clear_if_current`
  ("As open_line_choice_dialog's") to the method's new home (call 27).
  Lines after: **2,331** (line_choice_flow.py 147). Done 2026-12-18: the
  plugin's attribute is `line_choice_flow`. The method moved word for
  word apart from `self._line_choice_dialog` → `self.line_choice_dialog`
  (nine places, one of them in its docstring) and `self.message` →
  `self._reporter.message` (four places); a diff against HEAD shows only
  those and ruff's rewrapping of two calls. It had no underscore, so it
  kept its name. The part is built between the Slices panel's `error`
  and `choose_lines_requested` connections, under one new comment line;
  `choose_lines_requested` stays on its line, pointed at the part, so
  nothing moved down. It creates no QObject. `unload` rejects
  `line_choice_flow.line_choice_dialog` where it rejected the plugin's,
  comment kept, now behind `self.line_choice_flow is not None`, and calls
  `line_choice_flow.dispose()` on the line after `self.slices_dock =
  None` (call 28). One import plugin.py no longer uses was dropped
  (`LineChoiceDialog`); no test patched it on the plugin module. Tests
  repointed (how they reach the code only): `plugin._line_choice_dialog`
  and `plugin.open_line_choice_dialog` → `plugin.line_choice_flow.…`
  (12 places in `test_plugin_loads.py` and `test_plugin_site_scope.py`);
  one trailing comment moved word for word onto the line above its call
  (call 28). Pointer comments renamed (call 16): the one in
  `VelocityFlow._run_velocity_dialog`, two in `ui/slices_dock.py`'s
  `set_included` docstring (`plugin.open_line_choice_dialog` →
  `LineChoiceFlow.open_line_choice_dialog`) and
  `test_no_orphan_signals.py`'s `choose_lines_requested` note; none
  needed rewrapping. Greps across `packages/` and `docs/` outside
  `docs/superpowers/` for `plugin._line_choice_dialog`,
  `plugin.open_line_choice_dialog`, `self._line_choice_dialog`,
  `plugin_module.LineChoiceDialog` and `"nsgeo_qgis.plugin.LineChoiceDialog"`
  found nothing left at the old home; `test_plugin_loads.py`'s "Ruling U:
  open_line_choice_dialog now needs…" names the method bare and stays.
  No test replaces `plugin.session`, `iface` or `slices_dock` after
  `initGui`. Run: `test_plugin_loads.py`,
  `test_plugin_line_choice_dialog.py` and the rest of the smoke set (224
  passed, about 1m); `test_plugin_site_scope.py` (203 passed, about
  10m20s; run in the background with a 30-minute limit, because the
  default 10-minute one stopped the first try at about 95%); real_data
  (70 passed, 2 skipped). `ui/slices_dock.py` and `velocity_flow.py`
  changed only in comments, so their own QGIS tests were not run (as in
  step 4).

- [x] **Step 14. `BandTimes` and `ExportedLayers`** (~150 lines). Move
  `_on_layers_added`, `_forget_timed_layers`, `_on_project_read`,
  `_refit_after_open`, `_fit_temporal_controller` and `_timed_layer_ids`
  to `plugin_parts/exported_layers.py`, class `BandTimes(iface)`, built
  first thing in `initGui`; the three `QgsProject` connections, the
  first call and `unload`'s disconnect loop stay where they are, pointed
  at it. Move `_add_export_layer`, `_add_exported_layer` and `_norm_path`
  (→ `norm_path`) to the same module, class `ExportedLayers(layers,
  mag_layer, band_times)`, built with `MapDrawing`. The export code
  still in the plugin calls them.
  Tests that reach in: `test_plugin_band_times_on_add.py`
  (`_timed_layer_ids`, patches `plugin_module.restore_band_times`),
  `test_plugin_site_zoom.py` (`_on_project_read`),
  `test_plugin_slice_export_dialogs.py` (`_add_export_layer`,
  `_add_exported_layer`, patches `write_style` and
  `fit_temporal_navigation`), `test_plugin_mag_export.py`,
  `test_plugin_site_scope.py` (`_add_export_layer`). Run: those five,
  `test_plugin_temporal_navigation.py`. Lines after: **2,182**
  (exported_layers.py 221). Done 2026-12-18: the plugin's attributes are
  `band_times` and `exported_layers`. Names that cross the class
  boundary lost their underscore: `on_layers_added`, `on_project_read`,
  `forget_timed_layers`, `fit_temporal_controller` (the plugin's
  `_restore_layers` calls it), `add_export_layer`, `add_exported_layer`
  and `norm_path`; `_refit_after_open` and `_timed_layer_ids` stay
  private. The code moved word for word apart from those renames and
  `self._fit_temporal_controller` → `self.band_times.fit_temporal_controller`
  in `add_export_layer`; a line-by-line check against HEAD shows only
  those and the one docstring pointer below. `BandTimes` replaces the
  `self._timed_layer_ids = []` line in `initGui`, right after the
  session, so the three `QgsProject` connections and the first call stay
  on their lines, pointed at it; it creates no QObject, holds only
  `iface` and has no `dispose()`. `unload`'s disconnect loop now sits
  behind `self.band_times is not None` (call 29). `ExportedLayers` is
  built on the line after `MapDrawing(...)` under one new comment line;
  it has no connections. Its `dispose()` drops the site's layers and the
  mag layer right after `self.layers = None` (call 29). The plugin's
  export code (`_export_mag`, `_export_dialog`, `_finish_export`,
  `_finish_half_written`, `_restore_layers`) now calls
  `self.exported_layers.…`, `self.band_times.fit_temporal_controller` and
  `norm_path`. Eight imports plugin.py no longer uses were dropped
  (`QTimer`, `QgsTemporalNavigationObject`, `write_style`,
  `is_mag_export`, `fit_temporal_navigation`, `apply_smooth_resampling`,
  `insert_above`, `insert_below`); `restore_band_times` and
  `QgsRasterLayer` stay for `_restore_layers`. The empty "dialogs
  (provided by later tasks)" section comment that headed
  `_add_exported_layer` was dropped (call 29). Tests repointed (how they
  reach the code only): `plugin_module.restore_band_times` (two tests in
  `test_plugin_band_times_on_add.py`) and `plugin_module.write_style` /
  `fit_temporal_navigation` (three in
  `test_plugin_slice_export_dialogs.py`) now patch
  `nsgeo_qgis.plugin_parts.exported_layers`, which is where the moved code
  looks them up; `plugin._timed_layer_ids` →
  `plugin.band_times._timed_layer_ids` (its trailing comment moved word for
  word onto the line above, as in call 27(d)); `plugin._add_export_layer`
  and `_add_exported_layer` → `plugin.exported_layers.…` in
  `test_plugin_slice_export_dialogs.py`, `test_plugin_site_scope.py` and
  `test_plugin_mag_export.py`. `test_plugin_site_zoom.py`'s
  `_on_project_read` is `SiteLayers`' (layers.py), not the plugin's, so it
  needed nothing. Greps across `packages/` and `docs/` outside
  `docs/superpowers/` for each moved name (and each import dropped) as
  `plugin_module.<name>`, `setattr(plugin_module, "<name>"` (also split
  over two lines), `"nsgeo_qgis.plugin.<name>"`, `plugin.<name>`,
  `plugin._<name>` and `self._<name>` found nothing left at the old home.
  Run: those five, `test_plugin_temporal_navigation.py` and the smoke set
  (484 passed, about 2m20s, `test_plugin_site_scope.py` apart);
  `test_plugin_site_scope.py` (203 passed, about 10m25s, in the background
  with a 30-minute limit); real_data (70 passed, 2 skipped).

- [x] **Step 15. `MagExportFlow`** (~90 lines). Move `_export_mag` to
  `plugin_parts/mag_export_flow.py`, class `MagExportFlow(session, iface,
  layers, mag_dock, mag_layer, exported_layers, reporter)`, built before
  `mag_dock.export_requested` is connected. Tests that reach in:
  `test_plugin_mag_export.py` (patches
  `"nsgeo_qgis.plugin.write_mag_geotiff"`). Run: it,
  `test_plugin_mag_dock.py`. Lines after: **2,108**
  (mag_export_flow.py 154). Done 2026-12-18: the plugin's attribute is
  `mag_export_flow`, its slot `export_mag` (underscore dropped: the plugin
  connects it). The code moved word for word apart from that and
  `self.message` → `self._reporter.message` (5 places); a diff against
  HEAD shows only those and ruff's rewrapping of three calls. The part is
  built on the line after `ExportedLayers(...)` under one new comment
  line, so `mag_dock.export_requested` stays on its line, pointed at it,
  and no connection moved (call 30). Its `dispose()` drops the Mag panel,
  the mag layer, the site's layers and the session on the line after
  `self.mag_dock = None` (call 30). Two imports plugin.py no longer uses
  were dropped (`write_mag_geotiff`, `QMessageBox`); `norm_path`,
  `QFileDialog`, `busy_cursor` and `Path` stay for the Slices export and
  the 3D code. Test repointed (how it reaches the code only):
  `test_plugin_mag_export.py`'s patch of
  `"nsgeo_qgis.plugin.write_mag_geotiff"` now targets
  `"nsgeo_qgis.plugin_parts.mag_export_flow.write_mag_geotiff"`; every other
  test reaches the slot through `plugin.mag_dock.export_requested.emit()`
  and needed nothing. Greps across `packages/` and `docs/` outside
  `docs/superpowers/` for `_export_mag`, `plugin.export_mag`,
  `write_mag_geotiff` and `QMessageBox` as `plugin_module.<name>`,
  `setattr(plugin_module, "<name>"`, `"nsgeo_qgis.plugin.<name>"`,
  `plugin.<name>` and `plugin._<name>`, and for tests patching the moved
  code's other names (`QFileDialog`, `busy_cursor`, `norm_path`) on the
  plugin module, found nothing left at the old home.
  `test_no_orphan_signals.py`'s `export_requested` note ("each connected
  in plugin.py to its own export") is still true. Run: those two and the
  smoke set (268 passed, about 2 minutes); real_data (70 passed, 2
  skipped).

- [x] **Step 16. `ExportFinish`** (~270 lines). Move `_finish_export`,
  `_finish_half_written`, `_restore_layers`, `_restore_note`,
  `_cancel_export`, `_on_site_closed_for_export`, `_export_epoch`
  (→ `epoch`) and `_ExportJob` (→ `ExportJob`) to
  `plugin_parts/export_finish.py`, class `ExportFinish(session,
  slices_dock, exported_layers, band_times, reporter)`. The Export code
  still in the plugin builds `ExportJob`s and calls it.
  `site_closed` connects to `export_finish.on_site_closed` on its current
  line; `unload` calls `export_finish.cancel_export()` where it does now.
  Tests that reach in: `test_plugin_mag_export.py` (`_restore_layers`),
  `test_plugin_slice_export_dialogs.py` (`_export_epoch`). Run: those
  two, `test_plugin_export_task.py`, `test_plugin_site_export.py`,
  `test_plugin_site_scope.py`. Since step 14, `_restore_layers` reaches
  `self.exported_layers.add_exported_layer` and
  `self.band_times.fit_temporal_controller`, and is the last user of
  plugin.py's `restore_band_times` and `QgsRasterLayer` imports; also
  rename the `_restore_layers` pointer in `BandTimes.on_layers_added`'s
  docstring to its new home (call 29). Lines after: **1,853**
  (export_finish.py 322). Done 2026-12-18: the plugin's attribute is
  `export_finish`. Names that cross the class boundary lost their
  underscore: `finish_export`, `restore_layers`, `restore_note`,
  `cancel_export`, `on_site_closed_for_export` (kept whole, not the
  `on_site_closed` this entry named: call 31), `export_epoch` (not
  `epoch`: call 31) and `ExportJob`; `_finish_half_written` stays private.
  The code moved word for word apart from those renames and
  `self.message` → `self._reporter.message` (10 places); a line-by-line
  diff against HEAD shows only those, the `#:` comment over the epoch
  moved from the plugin's `__init__` with its pointer renamed
  (`_finish_export` → `finish_export`), and one docstring pointer
  (`_cancel_export` → `cancel_export`). The part is built on the line
  after `MagExportFlow(...)` under one new comment line, so
  `site_closed` stays on its line, pointed at
  `export_finish.on_site_closed_for_export`, and no connection moved.
  `unload` calls `export_finish.cancel_export()` where it called
  `_cancel_export()`, behind a `None` guard (call 31); its `dispose()`
  drops the Slices panel and the session on the line after
  `line_choice_flow.dispose()` (call 31). The Export code still in the
  plugin builds `ExportJob`s and calls `self.export_finish.finish_export`,
  `restore_note`, `restore_layers` and reads `export_epoch`; the two
  docstring pointers to `_finish_export` in `export_geotiff` and
  `_export_dialog` now say `ExportFinish.finish_export`, and
  `BandTimes.on_layers_added`'s says `ExportFinish.restore_layers`
  (rewrapped over two lines). Six imports plugin.py no longer uses were
  dropped (`Sequence`, `dataclass`, `QgsRasterLayer`, `plain_export_error`,
  `restore_band_times`, `name_list`). Tests repointed (how they reach the
  code only): `plugin._restore_layers` → `plugin.export_finish.restore_layers`
  in `test_plugin_mag_export.py`; `plugin._export_epoch` →
  `plugin.export_finish.export_epoch` in
  `test_plugin_slice_export_dialogs.py`, its trailing comment moved word
  for word onto the line above (call 27(d)). Greps across `packages/` and
  `docs/` outside `docs/superpowers/` for each moved name and each
  dropped import as `plugin_module.<name>`, `setattr(plugin_module,
  "<name>"` (also split over two lines), `"nsgeo_qgis.plugin.<name>"`,
  `plugin.<name>` and `plugin._<name>` found nothing left at the old
  home. `running_export`, which `cancel_export` now looks up in
  export_finish.py, is still patched on the plugin module by
  `test_plugin_surfaces_dock.py` and `test_plugin_paraview_dialog.py`;
  both patch it only around `build_surfaces` and `export_paraview`, which
  stay in plugin.py until step 18, and undo it before `unload`, so they
  never reached the moved code and need nothing.
  `test_plugin_slices_dock.py`'s `test_a_restore_note_goes_…` is about the
  Slices panel's own cube note, not this code. Run:
  `test_plugin_mag_export.py`, `test_plugin_slice_export_dialogs.py`,
  `test_plugin_export_task.py`, `test_plugin_site_export.py`,
  `test_plugin_band_times_on_add.py` (it unloads twice),
  `test_plugin_export_dialog.py` and the smoke set (370 passed, about
  2m30s); `test_plugin_site_scope.py` (203 passed, about 10m25s, in the
  background with a 30-minute limit); real_data (70 passed, 2 skipped).

- [x] **Step 17. `SliceExportFlow`** (~400 lines). Move `save_cube`,
  `export_geotiff`, `_export_grid`, `_export_site`, `_export_dialog`,
  `_export_own_style`, `_clip`, `_offer_export` to
  `plugin_parts/slice_export_flow.py`, class `SliceExportFlow(session,
  iface, layers, slices_dock, slice_layer, export_finish, reporter)`,
  built after `ExportFinish`. The Slices panel's `save_cube_requested`
  and `export_requested` connections move down to it (each the only
  one). Tests that reach in: `test_plugin_slice_export_dialogs.py`
  (`export_geotiff`, `save_cube`), `test_plugin_site_scope.py`
  (`_export_site`); `test_plugin_session.py:177` and
  `test_plugin_slices_dock.py:4568` name `plugin.save_cube` in comments.
  Since step 16, `_export_dialog` reaches `self.export_finish`
  (`finish_export`, `restore_layers`, `restore_note`, `export_epoch`), the
  `build` closures return export_finish.py's `ExportJob`, and the
  docstrings of `export_geotiff` and `_export_dialog` point at
  `ExportFinish.finish_export`. `_offer_export` moves here (the
  `on_done` closure calls it after `finish_export`).
  Run: those four, `test_plugin_export_dialog.py`,
  `test_plugin_export_style.py`, `test_plugin_site_export.py`. Lines
  after: **1,440** (slice_export_flow.py 502). Done 2026-12-18: the
  plugin's attribute is `slice_export_flow`. No name had to lose an
  underscore: the plugin connects `save_cube` and `export_geotiff`, which
  were already public, and `_export_grid`, `_export_site`,
  `_export_dialog`, `_export_own_style`, `_clip` and `_offer_export` are
  called only from inside the part (and `_export_site` by two tests), so
  they stay private. The code moved word for word apart from
  `self.message` → `self._reporter.message` (11 places); a line-by-line
  diff against HEAD shows only those and ruff's rewrapping of three calls.
  The part is built on the line after `ExportFinish(...)` under one new
  comment line, and the Slices panel's `save_cube_requested` and
  `export_requested` connections moved down to it from just after
  `choose_lines_requested`, in their old order. Each is its signal's only
  connection (grep `\.save_cube_requested\.connect` and
  `\.export_requested\.connect`: the other `export_requested` connection
  is the Mag panel's own signal), and `SlicesDock` emits them only from its
  Save cube… and Export GeoTIFF… buttons. `unload` calls
  `slice_export_flow.dispose()` on the line after
  `export_finish.dispose()`; it drops the Slices panel, the slice layer,
  the site's layers and the session there (call 32). Twenty-nine imports
  plugin.py no longer uses were dropped (`time_base_of`, `line_key`,
  `PercentileClip`, `UnipolarClip`, `colormap_names`, `plan_windows`,
  `QFileDialog`, `CountsClip`, `grid_preview`, `site_preview`,
  `ExportResult`, `ExportTask`, `WriterPlan`, `start_export`, `ExportJob`,
  `norm_path`, the four site_export.py names, the seven slice_export.py
  names, `smallest_safe_cell` and `ExportDialog`). Tests repointed (how
  they reach the code only): `plugin.save_cube` / `plugin.export_geotiff`
  → `plugin.slice_export_flow.…` in `test_plugin_slice_export_dialogs.py`
  (3 places); `plugin._export_site` →
  `plugin.slice_export_flow._export_site` in `test_plugin_site_scope.py`
  (2). Pointer comments renamed to the new home: the first line of
  `test_plugin_slice_export_dialogs.py`'s module docstring (`plugin.py`'s
  → `SliceExportFlow`'s), `test_plugin_slices_dock.py:4568`, three in
  ui/slices_dock.py (`refresh_cube_combo`'s docstring twice,
  `view_settings`'s once) and export_finish.py's module docstring ("The
  Export code in plugin.py" → "in slice_export_flow.py
  (`SliceExportFlow`)", rewrapped). Five mentions that tell history were
  left word for word (call 32). Greps across `packages/` and `docs/`
  outside `docs/superpowers/` for each moved name as
  `plugin_module.<name>`, `setattr(plugin_module, "<name>"` (also split
  over two lines), `"nsgeo_qgis.plugin.<name>"`, `plugin.<name>` and
  `plugin._<name>`, and for every name the moved code looks up in its
  module, found nothing left at the old home. `running_export`, which
  `export_geotiff` looks up and plugin.py still imports, is patched on the
  plugin module only by `test_plugin_surfaces_dock.py` and
  `test_plugin_paraview_dialog.py`, around `build_surfaces` and
  `export_paraview` (step 18). No test sets `plugin.slices_dock`,
  `slice_layer`, `layers`, `session` or `export_finish` after `initGui`.
  Run: `test_plugin_slice_export_dialogs.py`, `test_plugin_session.py`,
  `test_plugin_export_dialog.py`, `test_plugin_export_style.py`,
  `test_plugin_site_export.py`, `test_plugin_export_task.py`,
  `test_plugin_band_times_on_add.py` (it unloads twice) and the smoke set
  (524 passed, about 2m45s); `test_plugin_site_scope.py` (203 passed,
  about 10m25s, in the background);
  `test_plugin_slices_dock.py` (249 passed, about 80 s); real_data (70
  passed, 2 skipped).

- [x] **Step 18. `Analysis3DFlow`** (~315 lines). Move `open_view3d`,
  `_close_view3d`, `export_paraview`, `_export_progress`,
  `_select_picks`, `new_surface`, `build_surfaces`,
  `_after_surface_build`, `_report_surface_build`, and the module-level
  `launch_paraview` and `_PARAVIEW_KEY`, to
  `plugin_parts/analysis3d_flow.py`, class `Analysis3DFlow(session,
  iface, layers, slices_dock, surfaces, surface_layers, scene3d,
  export_for, reporter)`, built right after `Scene3D` so that
  `site_closed` still connects to `close_view3d` on its current line.
  The plugin sets `analysis3d.surfaces_dock` once the Surfaces panel is
  built (it is refreshed after a build), and its three request
  connections stay on their lines. The 3D Analysis menu's three entries
  connect to it there (moved out of `_build_analysis3d_button`, which
  keeps building the menu; each the only connection). `_surface_export`
  stays on the plugin and is passed in as `export_for`. `unload`
  disconnects `analysis3d.close_view3d` and calls `analysis3d.dispose()`
  where `self.scene3d = None`.
  Tests that reach in: `test_plugin_paraview_dialog.py`
  (`_PARAVIEW_KEY`, `launch_paraview`, patches `running_export`,
  `_export_progress`), `test_plugin_surfaces_dock.py` (`build_surfaces`,
  `export_paraview`, `_export_progress`, patches `ParaViewExport` and
  `running_export` on the plugin module: these spy on
  `export_paraview` and `build_surfaces`, so they move to the new
  module; check `_surface_export`, which stays, is not also being spied
  on), `test_plugin_scene3d.py` (`open_view3d`, `_close_view3d`). Run:
  those three, `test_plugin_new_surface_dialog.py`,
  `test_plugin_surface_build.py`, `test_plugin_analysis3d_menu.py`,
  `test_plugin_paraview_export.py`. Since step 17, plugin.py's
  `# ---- Task 6: what leaves the plugin` section comment heads only
  `_export_progress` and `export_paraview`; once they move it heads
  nothing (the next line is `# ---- surfaces from picks (M16 B)` over
  `_surface_export`, which stays), so drop it, as step 14 dropped the
  empty "dialogs" section comment. Lines after: **1,117**
  (analysis3d_flow.py 431). Done 2026-12-18: the plugin's attribute is
  `analysis3d_flow`, after the module and the other parts' `*_flow`
  attributes (this entry said `analysis3d`). The part holds the plugin's
  `_surface_export` as `export_for`, the name `Surfaces` and `Scene3D`
  give the same factory, so the one line of `new_surface` that called it
  reads `self.export_for().defaults(...)`. `_close_view3d` and
  `_select_picks` lost their underscore (the plugin connects them);
  `_export_progress`, `_after_surface_build` and `_report_surface_build`
  are called only inside the part (and `_export_progress` by tests), so
  they stay private, and so does `_PARAVIEW_KEY` (only tests read it from
  outside). The code moved word for word apart from those, `self.message`
  → `self._reporter.message` (19 places) and the `export_for` line; a
  line-by-line diff against HEAD shows only those and ruff's rewrapping of
  four calls. The part is built on the line after `Scene3D(...)` under one
  new comment line. The menu's three `triggered` connections moved there
  from `_build_analysis3d_button` (each its signal's only connection;
  nothing in `initGui` between the two places triggers an action), made
  just before `site_closed` connects to `close_view3d`, which keeps its
  place among `site_closed`'s connections. The plugin sets
  `analysis3d_flow.surfaces_dock` on the line after the Surfaces panel is
  built; the panel's three request connections stay on their lines.
  `unload` disconnects `analysis3d_flow.close_view3d` where it
  disconnected `_close_view3d`, and calls `analysis3d_flow.dispose()` on
  the line after the `scene3d` block, behind its own `None` guard (call
  33). The `# ---- Task 6: what leaves the plugin` section comment was
  dropped. Twenty-nine imports plugin.py no longer uses were dropped
  (`os`, `sys`, `Callable`, `Path`, `QgsSettings`, `QCoreApplication`,
  `QProcess`, `QProcessEnvironment`, `QDialog`, `QProgressDialog`,
  `ParaViewExportCancelled`, the four paraview_scene.py names,
  `VIEW_FAILED`, the nine surface_plan.py names, `busy_cursor`,
  `NewSurfaceDialog`, `ParaViewExportDialog`, `source_keys`); plugin.py
  still imports `ParaViewExport` (for `_surface_export`), `running_export`
  (for `unload`), `is_cut_key` and `_log`. Tests repointed (how they
  reach the code only): `test_plugin_scene3d.py` (`plugin.open_view3d` ×7,
  `plugin._close_view3d` → `plugin.analysis3d_flow.…`);
  `test_plugin_surfaces_dock.py` (`build_surfaces` ×7, `export_paraview`
  ×2, `_export_progress` read and patched on the part; its three local
  `from nsgeo_qgis import plugin as plugin_module` imports →
  `from nsgeo_qgis.plugin_parts import analysis3d_flow`, with the
  `ParaViewExport` and `running_export` patches on that module);
  `test_plugin_paraview_dialog.py` (its `plugin_module` import →
  `analysis3d_flow`, for `_PARAVIEW_KEY` ×3, `launch_paraview` ×4 and the
  `running_export` patch; `_export_progress` read and patched on the part
  ×3). One of those patches now reaches a different object than before
  (call 33(f)). Greps across `packages/` and `docs/` outside
  `docs/superpowers/` for each moved name, and for every name the moved
  code looks up in its module, as `plugin_module.<name>`,
  `setattr(plugin_module, "<name>"` (also split over two lines),
  `"nsgeo_qgis.plugin.<name>"`, `plugin.<name>` and `plugin._<name>`,
  found nothing left at the old home. No test sets `plugin.scene3d`,
  `surfaces`, `surface_layers`, `surfaces_dock`, `slices_dock`, `layers`
  or `session` after `initGui`; tests that replace `plugin.scene3d.open`
  or `.close` patch the one `Scene3D` the part shares. Mentions of "the
  plugin" in scene3d_plan.py, surface_plan.py, surfaces.py and
  ui/surfaces_dock.py describe the boundary, not a place in plugin.py,
  and were left word for word. Run: `test_plugin_paraview_dialog.py`,
  `test_plugin_surfaces_dock.py`, `test_plugin_scene3d.py`,
  `test_plugin_new_surface_dialog.py`, `test_plugin_surface_build.py`,
  `test_plugin_analysis3d_menu.py`, `test_plugin_paraview_export.py`, the
  other files that build the plugin over surfaces
  (`test_plugin_surface_layers.py`, `test_plugin_surfaces_after_move.py`,
  `test_plugin_surfaces_membership.py`, `test_plugin_surfaces_walk_site.py`,
  `test_plugin_mag_steps_page.py`), `test_plugin_band_times_on_add.py` (it
  unloads twice) and the smoke set, in one run (548 passed, 2 skipped for
  want of the walk site, about 10m35s); real_data (70 passed, 2 skipped).

- [x] **Step 19. Tidy plugin.py.** Drop imports nothing uses any more,
  and the `__init__` attributes that moved. Rewrite only the first
  paragraph of the module docstring ("Holds no survey state…") to say
  what plugin.py holds now and to point at `plugin_parts/`; the two
  hazard notes stay word for word, apart from their pointers to code
  that has moved: "open_grid_dialog() below" and "`self._grid_dialog`"
  (grid_dialog_flow.py since step 9) and "`self._add_data_dialog`"
  (add_data_flow.py after step 10) name the new homes (call 24). Run: the
  smoke set. Lines after: **1,115**.
  Since step 18, three import statements keep a one-name-per-line layout
  from before the moves (`qgis.core`, `QtWidgets`, `export_task`); the
  `# ---- surfaces from picks (M16 B)` section comment now heads
  `_surface_export` and then the mode slots, `message` and `show_about`,
  which were already below it.
  Done 2026-12-18. No import was unused (ruff's F401 had already caught
  each one as its code moved), and no `__init__` attribute had stayed
  behind: each one left is still set in `initGui` and read again in
  plugin.py (by `initGui` itself, `unload` or the toolbar code). The module docstring's first paragraph now says
  plugin.py keeps the toolbar (which actions are enabled, the Pick and
  Velocity modes kept apart from Trim traces and Spectrum), the
  connections between the panels and `message()`, that every other job is
  a part in `plugin_parts/`, built and connected in `initGui` and taken
  down in `unload`, and to read `initGui` to find which part a button
  reaches. The hazard notes are word for word apart from three pointers:
  "open_grid_dialog() below" → "GridDialogFlow.open_grid_dialog()",
  "`self._grid_dialog`" → "`GridDialogFlow.grid_dialog`" and
  "`self._add_data_dialog`" → "`AddDataFlow.add_data_dialog`" (the lines
  holding them were not rewrapped). The three import statements were
  joined onto one line each, and two section comments were added, so the
  class's sections name what is under them: `# ---- the Pick / Velocity /
  Trim / Spectrum modes` over `_toggle_pick_mode` … `_toggle_velocity_fit_mode`,
  and `# ---- the message bar and About` over `message` and `show_about`
  (call 34). No code moved and no test changed. Run: the smoke set and
  real_data.

Then, as the rules say: the whole QGIS tier (`qgis_tests.sh full`), the
plugin's section of `docs/code-map.md` (one line per `plugin_parts`
module, grouped by area), and plugin.py marked done.

Done 2026-12-18, apart from marking plugin.py done. The plugin's section
of `docs/code-map.md` is written: plugin.py, `plugin_parts/__init__.py`,
then the nineteen parts under seven feature headings. The whole QGIS tier
(`qgis_tests.sh full`, run alone, 57 min) gave 4,626 passed, 2 skipped,
1 failed: `test_plugin_cut_sections.py::test_an_open_cut_shows_the_message_when_its_engine_goes_away`.
It is not caused by the split: it fails the same way at 677238d2, the
commit the run started from (main; CI passed it). The cause is this
machine's speed. Switching the Slices panel to grid B starts B's fill,
and `FillFlow.request` waits at most `FILL_BUDGET_S` (0.2 s, wall clock)
for it to land before it leaves the drawing for later. Here each fill
took 258–282 ms, so `refresh_slice` returns without `slice_changed`. The
cut sections are told nothing until the fill lands, after the test has
already looked. The suite's own slow-fill calibration put this machine at
1.6 times its reference times during the run. With the budget raised to
5 s in a throwaway copy of 677238d2, the test passed. The run's rules
leave no fix to the run: raising the budget changes behaviour, and making
the test wait for the fill changes how it sets up. So plugin.py is not
marked done; call 35 asks the maintainer.

Checked again the same day, in the next iteration: the test still fails
when run on its own (about 4 s), and the slowness has a cause. The
laptop's processor stays at its base speed of 2.2 GHz. A core kept busy
on purpose reads 2,200 MHz although turbo is switched on and allows
4.1 GHz, and the chip is not hot (56 °C, no throttle events counted).
This test's fill (kriging, 60 × 60 cells, a 3 m search radius) is a
Python loop over 2,820 neighbour offsets for 3,360 empty cells, almost
all of it in `_neighbourhoods` (nsgeo-core's slices/interpolate.py).
Replayed outside QGIS with the test's own inputs it takes 255 ms of
processor time, so its time follows the clock speed: at the 3.9–4.1 GHz
this chip normally reaches it would be about 140 ms, inside the budget.
The laptop (an Alienware m15) lists no battery, only the mains adapter.
Dell-made laptops are known to hold the processor at base speed when the
battery is missing or the adapter is not recognised; that may be the
reason here, but it has not been checked. Until the maintainer settles
call 35 there is nothing left for an iteration to do: the split is
finished, and the one failure is not the run's to fix.

---

## 2. session.py: `SiteSession`

### What the class does now

`SiteSession` is the open site. Every panel reads it and follows its
22 signals, and every change to the survey goes through one of its
methods. session.py is 2,625 lines (measured 2026-12-18 at bcd827ce). The
class also inherits `MagSessionMixin` from session_mag.py (311 lines,
#306 item 8), so it really spans 2,936 lines in two files. It does these
jobs:

| Job | Methods and state now | Lines |
|-----|------------------------|------:|
| Signals, `__init__`, the state properties (`site`, `is_open`, `json_path`, `root`, `site_name`, `gpkg_path`, `dirty`, `current_key` … `display_key`) and the guards `_require_site`, `_require_path`, `_set_dirty` | | ~250 |
| Opening, saving and closing a site | `new_site`, `open_site`, `_install`, `save`, `close_site`; `SURVEY_FILE` | ~95 |
| Which file is the site's GeoPackage; adopting one named before I5 | `_sqlite_journals`, `_resolve_package`; `GPKG_FILE`, `_GPKG_SUFFIX`, `_SQLITE_JOURNALS` and their comments | ~170 |
| Lookups: keys, lines, grids, a line's ruler; the site's CRS | `line_key`, `keys`, `gpr_grids`, `keys_on_grid`, `line_for_key`, `grid`, `grid_for_line`, `ruled_for`, `site_crs`, `set_site_crs`; `_lines_by_key`, `_ruled` | ~90 |
| Grids: add; edit, with reversed and fitted lines following the edge; remove, with what hangs on the grid; a grid's velocity | `add_grid`, `replace_grid`, `_replace_line`, `remove_grid`, `apply_grid_velocity` | 143 |
| Lines: add and remove, and the bookkeeping every line write shares | `add_lines`, `remove_line`, `remove_lines`, `is_gps_line`, `_reattach_gps_sources`, `_drop_lines`, `_announce_dropped` | ~135 |
| Corrections to one line's own record: a GPS line's destagger, GPS carry rows (Not a carry, Real carry), trims and kept rows | `set_travel_shift`, `_carry_row_windows`, `set_not_a_carry`, `set_real_carry`, `trim`, `keep`, `undo_trim`, `undo_keep`, `move_trim`, `_edit_trims` | 172 |
| Edit lines… and Move to grid: many placements, and a grid's survey order, as one change | `edit_lines`, `move_lines` | 176 |
| A line's velocity and where it came from, its stored hyperbola fits, its antenna separation; where a velocity record's members stand | `set_lines_velocity`, `apply_line_velocity`, `add_velocity_fit`, `set_antenna_sep`, `remove_velocity_fit`, `member_state`, `member_fit` | 126 |
| Which velocity a line or a cut uses | `resolved_velocity`, `grid_depth_velocity`, `grid_depth_line` | ~40 |
| Cuts: look up, add, rename, remove; resetting the working item when one goes | `cut_keys`, `cut_keys_on_grid`, `_require_key`, `_reset_cuts`, `cut_for_key`, `add_cut`, `rename_cut`, `remove_cut` | ~80 |
| Processing stacks and presets; a saved cube's recipe | `stack_for`, `line_zero`, `_attach_source`, `_touch_stack`, the six step methods (`append_step` … `set_step_enabled`), `apply_stack_to_grid`, `apply_stack_to`, `apply_preset_to`, `_replace_stacks`, `preset_names`, `save_preset`, `apply_preset`, `delete_preset`, `record_cube` | ~196 |
| What the Slices page remembers: per grid (preset, lines, resolution, 3-D settings, view stretch, gain), for Whole site (grids, transform, normalisation, resolution), each scope's colours; the preset an import starts on | `slice_source`, `_update_source`, `set_slice_preset`, `import_preset`, `remember_import_preset`, `import_sets_slice_preset`, `remember_slice_source`, `slice_resolution`, `remember_slice_resolution`, `restore_slice_resolution`, `volume_record`, `remember_volume`, `view_stretch`, `set_view_stretch`, `grid_gain`, `set_grid_gain`, `site_view`, `set_site_view`, `slice_colours`, `set_slice_colours`, `site_resolution`, `remember_site_resolution`, `restore_site_resolution`; `COLOUR_SCOPES`, `_check_colour_scope`, `_merge_resolution` | ~290 |
| The working line, its loaded samples and channel, the trace cursor and selection, the preview | `open_line`, `open_serial`, `profiles_for`, `set_profiles`, `channel`, `set_channel`, `set_trace`, `set_selection`, `clear_selection`, `set_preview`, `clear_preview`; `source_radargram`; `_profiles`, `_channel`, `_current_key`, `_previous_key`, `_preview_key`, … | ~190 |
| The loaded lines' memory budget (#32) | `loaded_bytes`, `_line_bytes`, `_shown`, `_keep_to_budget`; `LOADED_LINES_BUDGET_BYTES`, `_records_nbytes`, `_radargram_arrays` | ~95 |
| Picks: the `Pick` record; adding one on the working line or cut, deleting one, Ctrl+Z; reading a line's picks from the store | `Pick`, `_PickAction`, `NOTHING_TO_UNDO`, `pick_store`, `set_pick_store`, `add_pick`, `derived_pick_fields`, `add_cut_pick`, `derived_cut_pick_fields`, `_pick_distance`, `picks_for`, `picks_with_ids`, `delete_pick`, `undo_pick`, `_pick_place`; `_pick_store`, `_pick_history` | ~410 |
| Magnetometer, in session_mag.py as a mixin: the Processing panel's mag target, mag grids and files, a file's setup and traverse edits, mag steps and presets | all of `MagSessionMixin`; `_mag_live`, `_current_mag_grid` (still set in `SiteSession.__init__`) | 311 |

Homes that already exist and stay as they are: line_edit.py (`LineEdit`,
`TrackEdit`, `EditOutcome`, the placement arithmetic `edit_lines` and
`replace_grid` use), velocity_records.py, scene3d_plan.py
(`scene_stretch`), and the core's project.py (`load_site`, `save_site`,
`line_key`).

### What can move, and what stays

`SiteSession` is not a flow like the plugin's parts. It is the model that
every panel reads, so two things decide what can leave it.

1. **How far its names reach.** The session's core names are called all
   over the plugin: `line_for_key` from 24 source files and 47 test files,
   `grid` from 24 and 29, `keys` from 12 and 70. `add_grid`, `add_lines`,
   `open_line`, `append_step`, `set_profiles` and `stack_for` are each
   called from 24 to 81 test files (counts of calls on a session, made
   2026-12-18). Moving any of them would ripple through most of the
   plugin, so they stay on the class: the rules' one exception. All 22
   signals stay too. Every panel connects to `session.<signal>`, and a
   part emits the session's signal.
2. **Which private state the job writes.** Three things are shared by
   many jobs: the line index (`_lines_by_key`: built by `_install`,
   replaced by `close_site`, reordered and rebuilt by `edit_lines`), the
   loaded samples (`_profiles`, `_channel`) and the working item
   (`_current_key`, `_previous_key`, `_preview_key`, the trace and
   selection). A job that rebuilds the index or resets the working item
   stays with them. A job that needs only the session's public names, the
   open site and the dirty mark can move. Where a job also swaps one line
   for another, re-attaches a GPS line's source or looks a line up
   without raising, the session lends it just those primitives,
   explicitly (convention 3).

What moves: a new package, `nsgeo_qgis/session_parts/`, beside
`plugin_parts/`.

| Module (under `session_parts/`) | Class or functions | Held as | What it holds |
|---|---|---|---|
| `__init__.py` | | | The package docstring: what a part is, who builds it, conventions 1–3 below. |
| `geopackage_file.py` | `resolve_package`, `sqlite_journals`; `GPKG_FILE` | (functions `_install` calls) | Which file is the site's GeoPackage, adopting one named before I5 when that is safe; the SQLite journals that make renaming one unsafe. |
| `picks.py` | `Pick`, `Picks` | `session.picks` | The `Pick` record. Adding a pick on the working line or cut, deleting one, Ctrl+Z; reading a line's picks from the store (SiteLayers, which registers itself). |
| `slice_choices.py` | `SliceChoices` | `session.slice_choices` | What the Slices page remembers per grid and for Whole site, each scope's colours, and the preset an import starts on. |
| `line_corrections.py` | `LineCorrections` | `session.line_corrections` | Corrections to one line's own record: trims and kept rows, GPS carry rows (Not a carry, Real carry), a GPS line's destagger. |
| `line_velocity.py` | `LineVelocity` | `session.line_velocity` | A line's velocity and where it came from, its stored hyperbola fits, its antenna separation, and where a velocity record's members stand now. |
| `mag_grids.py` | `MagGrids` | `session.mag` | Everything magnetometer: the Processing panel's mag target, mag grids and files, a file's setup and traverse edits, mag steps and presets. This is session_mag.py's `MagSessionMixin`, made a part. |

What stays in session.py: the signals; `__init__` (the session's own
fields, then its parts); the state properties; opening, saving and
closing; the lookups and the site's CRS; grids; adding and removing
lines; Edit lines… and Move to grid; which velocity a line or cut uses;
cuts; stacks, presets and `record_cube`; the working line, its samples,
cursor, selection and preview; the memory budget. Expected size
afterwards: about 1,500 lines, still well over the rough 800-line guide.
Call 37 says why, and what a further split would take.

Considered and not planned (call 37 has the details):

- **Edit lines… and Move to grid** (`edit_lines`, `move_lines`, 176
  lines). `edit_lines` reorders `site.lines`, rebuilds `_lines_by_key` in
  place and reads the index throughout. A part would need the index
  itself.
- **The loaded samples and their memory budget** (#32, about 95 lines).
  `_profiles` and `_channel` are written by `_install`, `close_site`,
  `_drop_lines`, `set_profiles`, `set_channel` and `_keep_to_budget`, and
  read by `_attach_source`. The budget never drops the working, preview
  or previous line. A part would need about five new methods that exist
  only for the session to call.
- **Cuts** (about 80 lines). `remove_cut` and `remove_grid` reset the
  working item through `_reset_cuts`. `cut_for_key` is one of the
  session's own lookups: the picks, `resolved_velocity`, `_require_key`
  and 8 source files call it.
- **Stacks and presets** (about 196 lines). `stack_for` and `append_step`
  are among the most-used names (236 test calls in 24 files, and 263 in
  30). The presets share `_attach_source` and `_replace_stacks` with them.

### Conventions for every step

1. **A part is a plain Python object**, not a QObject: no parent, no
   thread of its own, no signals of its own. `SiteSession.__init__` builds
   each one after the session's own fields, in step order, and keeps it as
   a public attribute. Like the session, a part is main-thread only.
2. **Signals stay on `SiteSession`**, in their order. A part emits
   `self._session.<signal>` where the moved code emitted
   `self.<signal>`, in the same order. No signal moves and no `connect`
   changes.
3. **What a part is given.** Every part takes `session`, the
   `SiteSession` (for its public names and its signals), and keeps it as
   `self._session`. A part never reads the session's private attributes.
   Where moved code used one of the session's private methods, the
   session passes it in as a keyword argument, named without the
   underscore:
   - `require_site=self._require_site`;
   - `mark_dirty=self._mark_dirty`, a one-line method that calls
     `self._set_dirty(True)`. Each call looks `_set_dirty` up again:
     `test_set_travel_shift_is_one_change` patches `s._set_dirty` on the
     instance after it is built, and must still see the mark (step 4
     moves `set_travel_shift`). The run passed a lambda here; the review
     on PR #325 made it a method, so four constructors don't repeat it;
   - `replace_line=self._replace_line` (steps 4 and 5): put a new `Line`
     where a key's line stood, with no dirty mark and no signal;
   - `reattach_gps_sources=self._reattach_gps_sources` (step 4);
   - `find_line=lambda key: self._lines_by_key.get(key)` (step 5). It is
     a lambda because `_install` and `close_site` replace the dict.

   The part keeps each one as `self._<name>`, and the moved code calls it
   where it called the session's method (`self._set_dirty(True)` →
   `self._mark_dirty()`). Before each step, grep the tests for a patch of
   any method passed as a bound method (`"_require_site"`,
   `"_replace_line"`, `"_reattach_gps_sources"`). A part holding the
   bound method would not see the patch. None exists on 2026-12-18.
4. **Names.** Moved methods keep their names. A private one the session
   now calls across the boundary loses its underscore (`_update_source`
   → `update_source`, `_resolve_package` → `resolve_package`,
   `_sqlite_journals` → `sqlite_journals`). Where the session wrote a
   part's state directly (`self._pick_history = []`,
   `self._mag_live.clear()`), the part gets a small method that holds
   those lines, named for what it does, and the session calls it in the
   same place. Each step names these methods. Nothing else is renamed.
5. **Callers.** Every call `<a session>.<name>(` in the plugin and its
   tests becomes `<a session>.<part>.<name>(`, and only calls on a
   `SiteSession`. Several moved names are also fields of the core `Site`
   (`site_view`, `slice_colours`, `mag_files`, `mag_setup`, `mag_view`);
   `SiteLayers` has its own `picks_for`, and other classes may share a
   name (`trim`, `keep`). A session appears as `session`, `s`,
   `self.session`, `self._session`, `plugin.session`, and test fixtures
   with other names (`site`, `two_lines`, `back`, `reopened`,
   `populated`, …). So each step greps for every moved name as
   `.<name>(`, and as `.<name>` for properties, and checks each hit by
   eye. A missed caller raises `AttributeError`, so the tests catch the
   paths they run; the grep is for the paths they don't.
6. **Comments that point at a moved name** (`SiteSession.add_pick`,
   "session.py's `add_pick`", `session.add_pick`) get the new home, and
   nothing else in them changes (call 16). Comments in the moved code move
   word for word, even where "here" now means the part (call 38).
7. **Tests** change only in how they reach the code: the call path, an
   import (`from nsgeo_qgis.session import Pick` → `from
   nsgeo_qgis.session_parts.picks import Pick`), a monkeypatch target.
   Never what they assert or how they set up. No test may be left reaching
   the old home (plugin convention 10).
8. **Each new module starts with a short docstring**: what it holds, that
   `SiteSession.__init__` builds it (or `_install` calls it), and what to
   open next.
9. **Run**, for every step: the pure tier; the session's own test files
   (`test_plugin_session.py`, `test_plugin_session_bulk.py`,
   `test_plugin_session_budget.py`, `test_plugin_session_cuts.py`,
   `test_plugin_session_gps_grids.py`, `test_plugin_session_mag.py`);
   every test file that names a moved name; the test files for every
   source module the step edits; the smoke set (see "Running the checks"
   at the top), since the plugin builds a session and SiteLayers
   registers itself with it; then
   `qgis_tests.sh packages/nsgeo-qgis/tests/qgis -m real_data`. The file
   lists below come from greps made on 2026-12-18. Grep again in the
   step, because a grep for names misses callers under other names.

### Steps

- [x] **Step 1. `session_parts/` and `geopackage_file.py`** (~170
  lines). Create `session_parts/__init__.py` (the docstring only). Move
  `GPKG_FILE`, `_GPKG_SUFFIX` and `_SQLITE_JOURNALS` with their comments,
  `_sqlite_journals` (a staticmethod, which becomes the function
  `sqlite_journals(package)`) and `_resolve_package` (which becomes
  `resolve_package(root)`) to `session_parts/geopackage_file.py`. The
  moved code's `_log` calls use log.py's `log`, imported as `_log`: the
  same tag and default level as session.py's own `_log` (call 39).
  `_install` calls `resolve_package(self._root)` on the same line.
  `SURVEY_FILE` stays in session.py. Pointers to update: the `GPKG_FILE`
  comment's "See _resolve_package()" moves with it and names the
  function; the `gpkg_path` docstring's two `_resolve_package()`;
  layers.py's `SiteSession._resolve_package` and
  `SiteSession._sqlite_journals` (lines 7–8 and 1530). Tests that reach
  in: `test_plugin_session.py` and `test_plugin_layers.py` import
  `GPKG_FILE` from session.py (→ the new module). No test calls either
  function. Run: the session files, `test_plugin_layers.py`,
  `test_plugin_relocate.py`, `test_plugin_site_zoom.py`. Lines after:
  about 2,460.

  **Done 2026-12-18: session.py 2,625 → 2,457 lines**;
  `geopackage_file.py` is 187 and the package docstring 27. The
  `gpkg_path` docstring had one `_resolve_package()`, not two; it now
  reads `geopackage_file.resolve_package()`. `ruff format` joined one
  two-piece f-string in the moved code (the "could not rename" message)
  now that it sits four columns further left; the text is the same. The
  package docstring names no part yet, only `geopackage_file.py`, so it
  is true at every step; step 7 can add the parts' names. Checks: ruff;
  the pure tier (681 passed, 4 skipped); the six session files,
  `test_plugin_layers.py`, `test_plugin_relocate.py`,
  `test_plugin_site_zoom.py` and the smoke set (619 passed); `-m
  real_data` (70 passed, 2 skipped).

- [x] **Step 2. `Picks`** (~410 lines). Move `Pick`, `_PickAction`,
  `NOTHING_TO_UNDO` and the `# ---- picks (spec §4)` section
  (`pick_store`, `set_pick_store`, `add_pick`, `derived_pick_fields`,
  `add_cut_pick`, `derived_cut_pick_fields`, `_pick_distance`,
  `picks_for`, `picks_with_ids`, `delete_pick`, `undo_pick`,
  `_pick_place`) to `session_parts/picks.py`, class `Picks(session)`, held
  as `session.picks`. `_pick_store` and `_pick_history` move into it with
  their `__init__` comments. It needs only the session's public names:
  `current_key`, `line_for_key`, `cut_for_key`, `line_zero`,
  `resolved_velocity`, `grid_depth_velocity`, `ruled_for`, `stack_for` and
  `picks_changed`. `close_site`'s `self._pick_history = []` becomes
  `self.picks.clear_history()` on the same line. Source callers:
  layers.py (`set_pick_store`, `derived_pick_fields` ×2,
  `derived_cut_pick_fields`, and its `Pick` import), paraview_export.py
  (`picks_for` ×4), plugin_parts/profile_picks.py (`add_pick`,
  `delete_pick`, `undo_pick`, `add_cut_pick`), ui/profile_dock.py
  (`picks_with_ids` ×2), ui/survey_dock.py (`picks_for` ×2),
  ui/edit_lines_dialog.py (`picks_for`). Leave `layers.picks_for` and
  the other `SiteLayers` calls alone: that is the store's own method.
  Pointers in comments: layers.py (286, 2037, 2240),
  plugin_parts/profile_picks.py (12, 54), ui/profile_dock.py (1822, 4207,
  4241, 4253, 4265). Tests that reach in: the `Pick` import in conftest.py
  and in test_plugin_layers, test_plugin_relocate,
  test_plugin_surfaces_dock, test_plugin_surfaces_walk_site,
  test_plugin_surfaces_membership, test_plugin_surface_build,
  test_plugin_paraview_export, test_plugin_trim_products and
  test_plugin_cut_picks; calls in test_plugin_session,
  test_plugin_pick_editing, test_plugin_cut_picks, test_plugin_layers
  (and `session.pick_store` at 2701), test_plugin_layers_gps,
  test_plugin_edit_lines_dialog, test_plugin_fit_review,
  test_plugin_map_link, test_plugin_map_link_cuts,
  test_plugin_new_surface_dialog, test_plugin_paraview_export,
  test_plugin_profile_dock, test_plugin_profile_shared_ruler,
  test_plugin_profile_trims and test_plugin_trim_session. Run: those and
  the session files. Lines after: about 2,050.

  **Done 2026-12-18: session.py 2,457 → 2,039 lines**; `picks.py` is
  457. `SiteSession.__init__` builds `self.picks = Picks(self)` where the
  two pick fields were set, and they moved into `Picks.__init__` with
  their comments. The moved code reads `self._session.current_key` where
  it read `self._current_key`, and otherwise uses only the public names
  and the signal the plan listed. Nothing else changed in it except one
  message, now split into three f-string pieces (call 45). session.py
  no longer imports `json`, `datetime` or `retime_ns`. More tests
  reached in than the list above:
  monkeypatches of `picks_for` on a session in test_plugin_paraview_export
  (5), test_plugin_survey_dock (7) and test_plugin_paraview_dialog (1),
  and two `picks_for` calls on `again`, a session, in test_plugin_layers;
  all now go through `session.picks`. Checks: ruff; the pure tier (681
  passed, 4 skipped); 40 QGIS test files (the session files, every
  file that names a moved name, the files for each source module
  edited, the surfaces files and the smoke set: 1,714 passed, 2
  skipped); `-m real_data` (70 passed, 2 skipped).

- [x] **Step 3. `SliceChoices`** (~290 lines). Move `COLOUR_SCOPES`,
  `_check_colour_scope`, `_merge_resolution` and the `# ---- slice
  sources and the site view` section (23 methods) to
  `session_parts/slice_choices.py`, class `SliceChoices(session, *,
  require_site, mark_dirty)`, held as `session.slice_choices`.
  `_update_source` becomes `update_source`: `edit_lines` calls it (→
  `self.slice_choices.update_source(...)`, on the same line), and so does
  test_plugin_slices_dock.py:1185. `remove_grid`'s own edits of
  `slice_sources`, `import_presets` and `site_view` stay where they are
  (call 40). `record_cube` stays: its docstring places it beside
  `save_preset`. Source callers: ui/slices_dock.py, ui/site_scope.py,
  ui/import_dialog.py, ui/gps_import_dialog.py, ui/mag_dock.py,
  ui/preset_box.py, ui/surfaces_dock.py, paraview_export.py,
  plugin_parts/analysis3d_flow.py, scene3d.py, surfaces.py. Careful:
  `site_view` and `slice_colours` are also `Site` fields
  (`session.site.site_view`), and those reads do not change. Pointers:
  ui/slices_dock.py (822, `SiteSession.slice_colours`; 1344,
  `SiteSession.slice_source`). Tests that reach in: test_plugin_session,
  test_plugin_session_bulk, test_plugin_session_mag,
  test_plugin_site_scope, test_plugin_slices_dock, test_plugin_fill_flow,
  test_plugin_import_dialog, test_plugin_surface_build,
  test_plugin_paraview_dialog, test_plugin_paraview_export,
  test_plugin_scene3d, test_plugin_preset_box, test_plugin_mag_dock,
  test_plugin_mag_steps_page, test_plugin_mag_grids_apart,
  test_plugin_edit_lines_apply, test_plugin_surface_layers,
  test_plugin_surfaces_dock, test_plugin_surfaces_walk_site. Run: those
  and the session files. Lines after: about 1,770.

  **Done 2026-12-18: session.py 2,039 → 1,751 lines**;
  `slice_choices.py` is 340. `SiteSession.__init__` builds
  `self.slice_choices` right after `self.picks`, lending it
  `require_site` and `mark_dirty` (convention 3). The moved code differs
  from the original only there: eight `self._set_dirty(True)` became
  `self._mark_dirty()`, the three `slice_sources_changed` emits and
  `import_sets_slice_preset`'s `keys_on_grid` go through
  `self._session`, and `_update_source` became `update_source`. The
  section comment moved with it. session.py no longer imports `copy`,
  `NORMALISATION_METHODS` or `scene_stretch`. No `Site` field read
  needed care: outside session.py nothing reads `site.site_view` or
  `site.slice_colours`, and no other class has a method of a moved name.
  64 source calls in 11 files and 436 test calls in 19 files now go
  through `session.slice_choices`. Two more tests reached in than the
  list above, by name strings: the thread spies in
  test_plugin_slice_export_dialogs and test_plugin_site_scope (call 46).
  Checks: ruff; the pure tier (681 passed, 4 skipped); 50 QGIS test
  files (the session files, every file that names a moved name, the
  files for each source module edited and the smoke set: 2,275 passed, 2
  skipped, 1 failed). The one failure is call 35's
  `test_an_open_cut_shows_the_message_when_its_engine_goes_away`, with
  the processor at its 2.2 GHz base speed; run alone, it failed the same
  way at ee1173ed, the commit before this step. `-m real_data` (70
  passed, 2 skipped).

- [x] **Step 4. `LineCorrections`** (~175 lines). Move
  `set_travel_shift`, `_carry_row_windows`, `set_not_a_carry`,
  `set_real_carry`, `trim`, `keep`, `undo_trim`, `undo_keep`, `move_trim`
  and `_edit_trims` to `session_parts/line_corrections.py`, class
  `LineCorrections(session, *, require_site, mark_dirty, replace_line,
  reattach_gps_sources)`, held as `session.line_corrections`.
  `_reattach_gps_sources` stays on the session, since `edit_lines` uses it
  too; the part is given it. The order of what happens stays the moved
  code's: the dirty mark, the re-attach, `lines_changed` or
  `trims_changed`, `stack_changed` for each key re-attached, then
  `carries_changed`. Source callers: plugin_parts/line_edits_flow.py
  (`set_travel_shift`, and the pointer in its docstring, lines 8–9),
  ui/profile_dock.py (trims, kept rows, carries). Tests that reach in:
  test_plugin_session (`test_set_travel_shift_is_one_change` patches
  `_set_dirty`: see convention 3), test_plugin_session_gps_grids,
  test_plugin_trim_session, test_plugin_trim_mode, test_plugin_trim_map,
  test_plugin_trim_products, test_plugin_profile_trims,
  test_plugin_profile_shared_ruler, test_plugin_edit_lines_gps,
  test_plugin_fit_review, test_plugin_slices_dock,
  test_plugin_surface_layers, test_plugin_survey_dock,
  test_plugin_velocity_fit. Check every `.trim(` and `.keep(` hit is a
  session. Run: those and the session files. Lines after: about 1,600.

  **Done 2026-12-18: session.py 1,751 → 1,581 lines**;
  `line_corrections.py` is 226. `SiteSession.__init__` builds
  `self.line_corrections` right after `self.slice_choices`, lending it
  `require_site`, `mark_dirty`, `replace_line` and `reattach_gps_sources`
  (convention 3); `_reattach_gps_sources` stays on the session for
  `edit_lines`. The moved code differs from the original only in four
  `self.line_for_key` calls and the eight signal emits, which now go
  through `self._session`, and four `self._set_dirty(True)`, now
  `self._mark_dirty()`; the order of the dirty mark, the re-attach and
  the signals is unchanged. Checked by undoing the renames and comparing
  with the original block. session.py no longer imports `Callable`,
  `Trim`, `add_trim_pieces`, `move_trim` or `remove_trim`. Every
  `.trim(` and `.keep(` hit was a session, and no fake or other class
  defines a moved name: 11 source calls in 2 files
  (ui/profile_dock.py, plugin_parts/line_edits_flow.py) and 124 test
  calls in 14 files now go through `session.line_corrections`. No test
  reached in by a name string. Pointers: call 47. Checks: ruff; the pure
  tier (681 passed, 4 skipped); 48 QGIS test files (the session files,
  every file that names a moved name, the files for ui/profile_dock.py
  and plugin_parts/line_edits_flow.py, and the smoke set: 2,298 passed);
  `-m real_data` (70 passed, 2 skipped).

- [x] **Step 5. `LineVelocity`** (~130 lines). Move
  `set_lines_velocity`, `apply_line_velocity`, `add_velocity_fit`,
  `set_antenna_sep`, `remove_velocity_fit`, `member_state` and
  `member_fit` to `session_parts/line_velocity.py`, class
  `LineVelocity(session, *, require_site, mark_dirty, replace_line,
  find_line)`, held as `session.line_velocity`. `apply_line_velocity`,
  `add_velocity_fit` and `remove_velocity_fit` swap the line by hand
  (`site.lines[site.lines.index(line)] = new_line`, then
  `self._lines_by_key[key] = new_line`). In the part, each pair becomes
  `self._replace_line(key, new_line)`, which makes the same two writes for
  the same line (call 41). `member_state` and `member_fit` read
  `self._lines_by_key.get(...)`, which becomes `self._find_line(...)`.
  `resolved_velocity`, `grid_depth_velocity` and `grid_depth_line` stay
  on the session (call 41). Source callers:
  plugin_parts/velocity_flow.py (and the pointer in its docstring, line
  11), ui/velocity_dialog.py, ui/profile_dock.py, ui/survey_dock.py.
  Tests that reach in: tests/plugin_testing.py, test_plugin_velocity_fit,
  test_plugin_velocity_dialog, test_plugin_grid_velocity_dialog,
  test_plugin_antsep_core, test_plugin_antsep_dialog,
  test_plugin_antsep_profile, test_plugin_antsep_session,
  test_plugin_session, test_plugin_session_bulk,
  test_plugin_session_cuts, test_plugin_cut_picks,
  test_plugin_fit_review, test_plugin_layers,
  test_plugin_line_selection, test_plugin_map_link,
  test_plugin_paraview_export, test_plugin_processing_dock,
  test_plugin_profile_dock, test_plugin_profile_trims,
  test_plugin_site_scope, test_plugin_slices_dock,
  test_plugin_surface_build, test_plugin_survey_dock. Run: those and the
  session files. Lines after: about 1,480.

  **Done 2026-12-18: session.py 1,581 → 1,461 lines**;
  `line_velocity.py` is 178. `SiteSession.__init__` builds
  `self.line_velocity` right after `self.line_corrections`, lending it
  `require_site`, `mark_dirty`, `replace_line` and `find_line`
  (convention 3). The moved code differs from the original only in the
  planned rewrites. The three hand swaps became `self._replace_line(key,
  new_line)` (call 41), and in those three methods `site =
  self._require_site()` became `self._require_site()`, since nothing
  reads `site` any more (call 48). Two `self._lines_by_key.get(…)` became
  `self._find_line(…)`. Five `self.line_for_key` calls and the five
  `lines_changed` emits now go through `self._session`, and five
  `self._set_dirty(True)` became `self._mark_dirty()`. Checked by undoing
  those rewrites and comparing with the original block: identical.
  session.py no longer imports `math`, `MAX_ANTSEP_M`, `StoredFit`,
  `fit_number` or `SourceFit`. No fake or other class defines a moved
  name, no test reaches in by a name string, and every caller was a
  session (`session`, `s`, `self.session`, `plugin.session`, and once
  `back`). 11 source calls in 4 files (plugin_parts/velocity_flow.py,
  ui/velocity_dialog.py, ui/profile_dock.py, ui/survey_dock.py) and 292
  test calls in tests/plugin_testing.py and 23 test files, the ones
  listed above, now go through `session.line_velocity`. Each changed
  file parses to the same syntax tree as before once `line_velocity.` is
  taken out, apart from the two docstring pointers (call 48). Checks:
  ruff; the pure tier (681 passed, 4 skipped); 58 QGIS test files (the
  session files, every file that names a moved name or uses
  plugin_testing's `apply_fit` or `override_every_line`, the files for
  the four source modules edited, and the smoke set: 2,912 passed); `-m
  real_data` (70 passed, 2 skipped).

- [x] **Step 6. `MagGrids`** (session_mag.py, 311 lines, made a part).
  `git mv` session_mag.py to `session_parts/mag_grids.py`.
  `MagSessionMixin` becomes `MagGrids(session, *, require_site,
  mark_dirty)`, held as `session.mag`, and `SiteSession` inherits only
  `QObject`. `_mag_live` and `_current_mag_grid` move into the part with
  their `__init__` comments. The session's own uses of them become calls
  in the same places:
  - `close_site`: `self.leave_mag_grid()` → `self.mag.leave_mag_grid()`,
    and `self._mag_live.clear()` → `self.mag.clear_live_stacks()`;
  - `remove_grid`: `self._mag_live.pop(grid_id, None)` and the
    `leave_mag_grid` under it → `self.mag.forget_grid(grid_id)`, which
    holds those three lines;
  - `open_line`: `self.leave_mag_grid()` → `self.mag.leave_mag_grid()`.

  In the moved code, `self.grid(…)` and `self.root` become
  `self._session.…`, the signals `self._session.<signal>`, and the calls
  among its own methods stay `self.…`. The module docstring is rewritten,
  because it describes the mixin, which is gone. Careful: `mag_files`,
  `mag_setup` and `mag_view` are also `Site` fields. Source callers:
  plugin.py, plugin_parts/add_data_flow.py, plugin_parts/mag_export_flow.py,
  plugin_parts/survey_clicks.py, ui/mag_dock.py, ui/mag_steps_page.py,
  ui/mag_import_dialog.py, ui/mag_setup_dialog.py (and its docstring's
  `SiteSession.change_mag_setup`, line 4), ui/edit_lines_dialog.py,
  ui/survey_dock.py, ui/processing_dock.py. Tests that reach in:
  conftest.py, test_plugin_session_mag, test_plugin_mag_steps_page,
  test_plugin_mag_dock, test_plugin_mag_setup_dialog,
  test_plugin_mag_import_dialog, test_plugin_edit_lines_mag,
  test_plugin_edit_lines_mag_measure, test_plugin_edit_lines_apply,
  test_plugin_survey_dock, test_plugin_panels_menu,
  test_plugin_mag_export. Run: those and the session files. Lines after:
  session.py about 1,485.

  **Done 2026-12-18: session.py 1,461 → 1,456 lines**; session_mag.py
  (311) is now `session_parts/mag_grids.py` (360), moved with `git mv`.
  `SiteSession` inherits only `QObject`, and `__init__` builds
  `self.mag = MagGrids(self, require_site=…, mark_dirty=…)` right after
  `self.line_velocity`. `_mag_live` and `_current_mag_grid` moved into
  `MagGrids.__init__` with their comments. Two new methods hold what the
  session did to them (convention 4): `clear_live_stacks()`
  (`close_site`, same place) and `forget_grid(grid_id)` (`remove_grid`'s
  three lines, same place). `close_site` and `open_line` call
  `self.mag.leave_mag_grid()` where they called `self.leave_mag_grid()`.
  The moved class body differs from the mixin's only in the planned
  rewrites: two `processing_target_changed`, three `mag_changed`, two
  `mag_steps_changed` and two `presets_changed` emits now go through
  `self._session`, as do `self.root` and two `self.grid(…)` calls, and
  nine `self._set_dirty(True)` became `self._mark_dirty()`. Checked by
  undoing those rewrites and comparing with the mixin's body: identical.
  The module and class docstrings are new (call 49). session.py no longer
  imports `MagFile` or `MagReadings`. Callers: plugin.py needed no change
  (its two `open_mag_grid` hits are `SurveyClicks`' own slot, since plugin
  step 5). The only other class defining a moved name is `SurveyClicks`
  (`open_mag_grid`), and no call on it was touched. No `Site` field was
  touched: `site.mag_files`, `site.mag_setup` and `site.mag_view` are read
  without a call. 80 source calls in 10 files (plugin_parts/add_data_flow.py,
  mag_export_flow.py, survey_clicks.py; ui/edit_lines_dialog.py,
  mag_dock.py, mag_import_dialog.py, mag_setup_dialog.py,
  mag_steps_page.py, processing_dock.py, survey_dock.py) and 332 test
  calls in conftest.py and 11 test files now go through `session.mag`
  (receivers `session`, `self.session`, `s`, `again`, `plugin.session`,
  `world.session`, `shown_plugin.session`). By hand: the `World` fixture in
  test_plugin_mag_steps_page.py connects `session.mag.open_mag_grid`, and
  `test_a_gpr_click_still_turns_the_map_page_when_processing_cannot_follow`
  patches `leave_mag_grid` on `session.mag` (call 49).
  mag_setup_dialog.py's docstring now says `MagGrids.change_mag_setup`. Each changed file parses to the same
  syntax tree as before once `mag.` is taken out, apart from those three
  hand edits. Checks: ruff; the pure tier (681 passed, 4 skipped);
  42 QGIS test files (the session files, every file that names a moved
  name or uses conftest's `mag_site`, the files for the ten source modules
  edited, and the smoke set: 1,807 passed); `-m real_data` (70 passed, 2
  skipped).

- [x] **Step 7. Tidy session.py.** Add a paragraph to the module
  docstring saying which parts hold which jobs and what stays; the first
  paragraph and the main-thread note stay word for word. Check that each
  `# ----` section comment still names what is under it. Drop any import
  nothing uses (ruff's F401 will have caught each one as its code moved).
  Run: the session files and the smoke set. Lines after: about 1,500.

  **Done 2026-12-18: session.py 1,456 → 1,481 lines.** The module
  docstring has two new paragraphs after the main-thread note, which stays
  word for word, as does the first paragraph. The first lists the five
  parts by the attribute that holds each (`picks`, `slice_choices`,
  `line_corrections`, `line_velocity`, `mag`), with its module and its
  job. The second names `geopackage_file.py` and says what stays, in the
  order of the section comments. session_parts/__init__.py's docstring
  gains one clause saying that session.py's module docstring lists the
  parts. Section comments: every `# ----` comment names what is under it
  but one, and that one did before the split as well. `# ---- the loaded
  lines' memory (#32)` sat over `channel`, `set_channel`, `set_trace`,
  `set_selection` and `clear_selection` as well as the four budget
  methods. The budget block (its heading, `loaded_bytes`, `_line_bytes`,
  `_shown` and `_keep_to_budget`: 55 lines) now follows
  `clear_selection`, just before `# ---- preview`, so `# ---- current
  line, samples, cursor` heads the channel, cursor and selection methods
  (call 50). No code changed: every method of the class parses to the
  same syntax tree as before, and only their order moved.
  `resolved_velocity` (under `# ---- lines`) and `grid_depth_velocity`
  and `grid_depth_line` (under `# ---- cuts`) are where they stood before
  the split. No import to drop: ruff's F401 finds none, and session.py's
  own `_log` is still used by `line_zero` (call 39). Checks: ruff; the
  pure tier (681 passed, 4 skipped); the six session files and the smoke
  set (10 files: 459 passed); `-m real_data` (70 passed, 2
  skipped).

Then, as the rules say: the whole QGIS tier (`qgis_tests.sh full`), the
session's section of `docs/code-map.md` (session.py and each
`session_parts` module), "The big pieces"' line for the open site (it
should then name `session_parts/`), and session.py marked done.

**Done 2026-12-18: session.py is done, at 1,481 lines** (2,625 when the
split started, plus the 311-line mixin in session_mag.py). The seven
files in `session_parts/` (six modules and the package's `__init__.py`)
hold 1,776 lines between them. The whole QGIS tier
(`qgis_tests.sh full`, run alone, 56 min 46 s) gave 4,626 passed, 2
skipped, 1 failed.
The one failure is call 35's known test,
`test_plugin_cut_sections.py::test_an_open_cut_shows_the_message_when_its_engine_goes_away`,
and it failed the same way as before: no `slice_changed` reached the cut
sections before the test looked. The suite's slow-fill calibration put
the machine at 1.57–1.64 times its reference times, and the processor
read 2.2 GHz partway through. Under "Running the checks", a whole-tier
run where this is the only failure counts as passing. The counts are the
same as plugin.py's whole-tier run (4,626 passed, 2 skipped, 1 failed),
as they should be when tests change only in how they reach the code. The
session's section of `docs/code-map.md` is written: session.py and
`session_parts/__init__.py`, then the six modules under four `###`
headings. Each line ends with where the work goes next, checked against
the imports and the callers (call 51). "The big pieces"' line for the
open site now names `session_parts/`, and the map's intro says it covers
the plugin's area and the open site's. No other line of the map named
session.py's moved code, so nothing else needed fixing. Checks: ruff;
the pure tier; `qgis_tests.sh full`.

---

## Calls to check

Judgement calls made while planning, for the maintainer to review.

**Reviewed 2026-12-17.** The maintainer accepted calls 1–9 and 11–15 as
written. Call 10 is answered "not now": no `Toolbar` part; the toolbar
and its modes stay in `plugin.py`. Convention 10 (no test left reaching
the old home) was added after the review.

1. **A new package, `nsgeo_qgis/plugin_parts/`,** rather than twenty
   more modules at the top level beside the fifty already there. The
   name says how they relate to plugin.py ("the parts it builds"). Some
   are flows in the codebase's sense (`*_flow.py`, as
   `ui/refine_flow.py`), some are links or one-job helpers.
2. **The parts report through the plugin.** Each part holds the plugin
   as `reporter` (typed as a `Reporter` protocol with only `message`)
   instead of a bound `message`. About 30 places in 15 test files
   replace `plugin.message` after `initGui` to read what was said; a
   bound method taken at `initGui` would not see that, and every one of
   those tests would have to change its setup.
3. **Moved comments that say "see the module docstring" keep those
   words,** and each part's docstring says they mean plugin.py's. The
   two hazard notes stay whole in plugin.py rather than being copied
   into every part.
4. **Some `connect` calls move later in `initGui`**: Add data ▸ GPR… and
   Magnetometer…, the 3D Analysis menu's three entries, Survey's import,
   mag import, mag setup and three velocity requests, the Profile
   panel's three pick requests, and the Slices panel's Save cube and
   Export requests. Each is the only connection its signal has, and
   nothing can fire during `initGui`. The alternative was a part built
   early and handed its panels later, for every one of them.
5. **The one-time tabbing of Map and Surfaces onto Processing is
   scheduled later in `initGui`** (step 2): after the Mag and Map
   panels are built, instead of before. Both ways it runs only after
   `initGui` returns (QGIS's `initializationCompleted`, or a zero
   timer), so I judged it unobservable.
6. **The mag `SliceLayer` and the `LiveRamp` are built a few statements
   earlier** (step 4), so that `MapDrawing` can take both layers. Their
   constructors connect nothing.
7. **Two parts get one reference after they are built**:
   `CutDrawing.action` (the Cut toggle, made by the toolbar after the
   part) and `Analysis3DFlow.surfaces_dock` (the Surfaces panel is built
   after `site_closed` must be connected to the flow). Both are public,
   documented attributes, set once by `initGui`.
8. **`_surface_export` stays on the plugin.** `Surfaces` and `Scene3D`
   are given it before the Slices panel exists.
9. **The Slices export is two parts** (steps 16–17), split where the
   task ends, so neither class is much over 500 lines.
   `SliceExportFlow` still holds Save cube… (it was in the same "what
   leaves the plugin" section).
10. **Kept on the plugin**, although they are slots with some logic:
    `_update_enabled`, the Pick / Velocity / Trim / Spectrum mode slots,
    `_resync_slice_band`, `message`, `show_about`. A `Toolbar` part
    could take the toolbar building, greying and modes (about 230 lines,
    leaving plugin.py near 800). It would move `act_pick`, `act_velocity`
    and the other actions, which about 20 test files read, and
    `plugin.toolbar` already names the QToolBar. Not planned.
    **Answer: not now.** The toolbar stays on the plugin.
11. **Underscores dropped where code is now called across a class or
    module boundary**: the methods the plugin connects or calls, the
    tracked dialogs `unload` rejects (`grid_dialog`, `owner`,
    `add_data_dialog`, `mag_import_dialog`, `relocate_dialog`,
    `edit_lines_dialogs`, `line_choice_dialog`, `velocity_dialog`),
    `epoch`, `ExportJob`, `norm_path`, `finish_with_pick_tool`. Nothing
    else is renamed.
12. **`dispose()` on parts** (convention 6): parts keep their own
    references, so `unload` clears them where it cleared the plugin's
    before. Otherwise a late signal could reach a part that still holds
    a disposed map link or a closed session.
13. **Comments in tests that name a moved method** (for example
    `test_plugin_difference_presets.py:272`, `test_plugin_loads.py:378`,
    `test_plugin_session.py:177`) get the new name. They are pointers,
    not assertions.
14. **plugin.py's module docstring**: only its first paragraph is
    rewritten (step 19), because after the split it would describe code
    that has left the file.
15. **Line counts differ from the prompt's** (2026-12-14) for some files:
    plugin.py 4,668 (not 4,594), session.py 2,625 (not 2,874),
    layers.py 3,202 (not 3,144), project.py 1,321 (not 1,150). The table
    uses today's counts; the order is the prompt's.
16. **One comment outside the moved code was changed** (step 1):
    layers.py's `_commit_pending_edits` docstring pointed at
    `plugin.save_with_prompt`, which is now `SiteFiles.save_with_prompt`;
    the pointer names the new home, nothing else in it changed. The rule
    says not to rewrite comments on code that is not moving, but a pointer
    to a method that is no longer there defeats the point of the run, and
    call 13 already treats such names in tests as pointers. Later steps do
    the same for any comment that names a moved method by its old home.
17. **Step 2's small choices.** (a) The tabbing code that sat inline in
    `initGui` is now `PanelLayout.schedule_tabbing()`, which `initGui`
    calls just after building the part. The part's constructor builds the
    menu, so the menu is now built just before the tabbing is scheduled,
    where before it came about twenty statements after. Both run after
    every panel exists and before `initGui` returns, with no event loop in
    between, so I judged the swap unobservable (as call 5). (b) The part
    holds the plugin's own `docks` list, the same object, not a copy, so
    Show all and the two layouts see exactly the panels they saw before;
    `dispose()` swaps in an empty list. (c) `unload`'s comment on deleting
    the menu moved into `dispose()` with the `deleteLater()` it explains.
    Convention 5 says `unload` keeps every comment, but the rule to move a
    comment with the code it describes seemed the stronger one here.

18. **Step 3's small choices.** (a) `GainCurveLink.dispose()` runs where
    `unload` cleared `_gain_owner` and `_gain_step`, just after the
    Profile panel is dropped, and drops the link's session there too,
    where before it was dropped only at the end of `unload`. Every slot of
    the link returns early once the Profile or Processing panel is gone,
    and both are gone by the next line with no event loop between, so I
    judged the earlier drop unobservable. (b) Two moved comments say "the
    module docstring": one means plugin.py's (the slot hazard), the other
    (`mouseMoveEvent`'s buttons() check) always meant ui/gain_strip.py's.
    Both stay word for word; the new module's docstring says which is
    which. (c) The moved comments still name `_update_enabled` and
    `initGui`, which stay on `NsgeoPlugin`; left word for word, since the
    module docstring says the plugin builds and connects the link.

19. **Step 4's small choices.** (a) `MapDrawing.dispose()` runs right
    after `self.mag_dock = None`, and drops the two layers and `layers`
    there too, where before the plugin's `slice_layer` and `mag_layer`
    went about thirty lines later (after the toolbar and the map link).
    In between, only `slice_layer.dispose()` could reach the part, and the
    slots it could reach return early once their panel is gone, as before;
    `clear_mag_layer` and `canvas_extent_in`, which read no panel, are
    reached only by `site_closed` and a layer update, and neither happens
    in `unload`. So I judged the earlier drop unobservable. (b) The plugin
    still creates, owns and disposes both layers, and still sets each
    one's `extent_in` (to `map_drawing.canvas_extent_in`) in `initGui`,
    beside the #180 comment that explains it. (c) One moved comment
    says "drawn in the plugin's colours": it means nsgeo's colours as
    against the user's own, so it stays word for word.

20. **Step 5's small choice.** `SurveyClicks.dispose()` runs right after
    `self.map_dock = None` and drops the session there too, where before
    the plugin's session went at the end of `unload`. `open_mag_grid` reads
    only the session, so in between it is the one slot whose behaviour
    could differ. It is reached only by Survey's `mag_grid_selected` (a
    click on a tree row) and the Mag page's `grid_chosen` (its grid combo
    changing), and nothing in the rest of `unload` clicks the tree or
    changes the combo; the panels are deleted only once the event loop
    runs, after `unload` has dropped the plugin's session as well. So I
    judged the earlier drop unobservable, as calls 18 and 19.

21. **Step 6's small choices.** (a) The Cut toggle is `CutDrawing.action`,
    as planned (call 7), so `on_map_tool_set`'s two `self.act_cut` became
    `self.action`. Convention 1 would have kept `act_cut`, but the plan
    named it `action`, and `cut_drawing.action` reads better than
    `cut_drawing.act_cut`. (b) The constructor argument is
    `map_instruction`, not the plan's `instruction`, so the plugin, the
    part and the module share one name; steps 8 and 9 now say so too.
    (c) `CutDrawing.dispose()` runs right after `self.map_link = None`, and
    drops the layers, the session and the toggle there too. Before, the
    plugin's `layers` went a few lines later, its session at the end of
    `unload`, and `act_cut` a few lines earlier. In between, nothing can
    reach the part: `unload` disconnects `mapToolSet` and
    `currentLayerChanged` and drops the tool at its top, the Cut action is
    only `deleteLater()`'d, and `site_opened`/`site_closed` are never
    emitted in `unload`. So I judged the change unobservable, as calls
    18–20. (d) `MapInstruction` has no `dispose()`: `unload` never cleared
    `_pick_message`, and the part holds only `iface`, which outlives the
    plugin. (e) `unload`'s two disconnects and `drop_cut_tool()` stay
    inside their `contextlib.suppress(Exception)` blocks with no
    `is not None` guard: if `initGui` never built the part, the
    AttributeError is suppressed, as the error from disconnecting a slot
    that was never connected was before. `_update_enabled` calls
    `cut_drawing.toggle_cut_tool(False)` unguarded, since `act_cut` exists
    only once the part does and the plugin never sets the part back to
    `None`. (f) Two comments outside the moved code changed as pointers
    (call 16). `maptools/cut_tool.py`'s module docstring said "`plugin.py`
    builds one tool" and named `NsgeoPlugin._on_cut_drawn`; it now says
    `plugin_parts/cut_drawing.py` and `CutDrawing._on_cut_drawn`, rewrapped.
    `tests/pure/test_no_orphan_signals.py`'s note on `failed` said
    "plugin.py connects each tool's `failed`"; it now names plugin.py for
    `_arm_pick` and cut_drawing.py for `toggle_cut_tool`, reworded so it is
    true. map_link.py's "the plugin sets it from `iface.currentLayerChanged`"
    names no method, so it stays.

22. **Step 7's small choices.** (a) The three `pick*_requested`
    connections moved down about 120 lines in `initGui`, from just after
    the Profile panel is built to just after the cut sections exist (call
    4): each is its signal's only connection, and nothing runs an event
    loop in between. (b) `ProfilePicks.dispose()` runs right after
    `self.profile_dock = None`. Before, `unload` dropped the plugin's
    `cut_sections` about twenty lines earlier (inside the Slices block) and
    its session at the end. So between those two points the part still
    holds the disposed `CutSections`, where the old `_add_cut_pick` would
    have found `None` and used the section's own provenance. Only a click
    or Ctrl+Z on the profile reaches the part, and the only event loops in
    that stretch (the engines' cancel waits) exclude user input, so I
    judged it unobservable, as calls 18–21. (c) `test_no_orphan_signals.py`'s
    NOTE on M8 history says "plugin.py wires it to …": the wiring is still
    in plugin.py, so only the method's name changed, to
    `ProfilePicks.on_pick_requested`.

23. **Step 8's small choices.** (a) `CornerPicks` has no `dispose()`. It
    holds only `iface` and the `MapInstruction`, and `unload` clears
    neither. A pick still running at `unload` ends as before: `unload`
    rejects the grid dialog, and the dialog's `finished` (still in
    plugin.py) unsets the tool and releases it with
    `finish_with_pick_tool`. (b) It is built on the line after
    `CutDrawing`, not between `MapInstruction` and `CutDrawing`, so the
    existing comment above those two stays true word for word; one new
    comment line names it. (c) Three plugin.py comments and three test
    comments said `_start_pick()` hides the dialog; they now say
    `CornerPicks.start_pick()`. The hide itself is in `_arm_pick`, which
    `start_pick` calls, so they were already loose before the move; only the
    name changed. (d) `maptools/pick_tool.py`'s `dispose()` docstring said
    disposal is something "only `plugin.py`'s finalisers know". The two
    finalisers now live in two files (the pick's own `end` in
    corner_picks.py, the dialog's `finished` in plugin.py), so it now names
    both, rewrapped; step 9 changes `plugin.py` there to
    grid_dialog_flow.py. Its module docstring's three mentions of plugin.py
    that meant the code that moved (who builds the tool, who turns `failed`
    into a message, `_finish_with_pick_tool`) now name corner_picks.py; the
    one that means plugin.py's module docstring (the slot hazard) stays.

24. **Step 9's small choices.** (a) `GridDialogFlow.dispose()` drops the
    part's session right after `self.session = None`, at the very end of
    `unload`, so `open_grid_dialog` and `fit_tracks` after `unload` fail
    their `assert` and report as they did on the plugin. (b) Six plugin.py
    comments on code that stays named `open_grid_dialog()` as plugin.py's
    (`unload`'s "see open_grid_dialog()", Add data's "open_grid_dialog()'s
    shape" and "open_grid_dialog() above", and three `clear_if_current`
    notes); they now say `GridDialogFlow.open_grid_dialog()`, and "above"
    was dropped from the one that said it (call 16). Four
    `test_plugin_grid_dialog.py` comments said the closures were plugin.py's
    and the tracker `_grid_dialog`; they now name grid_dialog_flow.py and
    `grid_dialog`. (c) plugin.py's module docstring was left alone, though
    its Modal-dialog hazard note says "open_grid_dialog() below" and "a
    single `self._grid_dialog` tracking slot", which no longer live in
    plugin.py. The plan says the hazard notes stay word for word, and
    step 19 already rewrites that docstring's first paragraph, so step 19
    now also renames those pointers (and `self._add_data_dialog`, which
    step 10 moves) and nothing else in the notes. If you would rather keep
    the notes exactly as they were, step 19 can skip that part.

25. **Step 10's small choices.** (a) Five connections moved down about
    eighty lines in `initGui` (call 4): GPR… and Magnetometer… from the
    toolbar build, and Survey's import, mag import and mag setup requests
    from just after the Survey panel is built, to just after the Map panel
    and the Survey click connections. Each is its signal's only
    connection, and nothing runs an event loop in between. (b)
    `AddDataFlow.dispose()` runs right after `survey_clicks.dispose()` (just
    after `self.map_dock = None`) and drops the Survey, Map and Mag panels
    and the session there. Before, `unload` dropped the plugin's
    `survey_dock` about twenty lines earlier and its session at the end.
    Between those points only user input reaches the part (the Add data
    menu, Survey's menus, an import dialog's Import button), and both
    import dialogs were rejected earlier in `unload`; their `finished` reads
    no session. So I judged it unobservable, as calls 18–22. The part keeps
    `grid_dialog_flow`, which `unload` never clears. (c) The part's panels
    are typed (`SurveyDock`, `MapDock`, `MagDock`), where `SurveyClicks` uses
    `Any`; the plugin already types them so. (d) `ui/add_data_dialog.py`'s
    docstring said "plugin.py's open_add_data_dialog is the pattern; its
    module docstring says why every slot guards its own body". It now names
    plugin_parts/add_data_flow.py for the pattern and says "plugin.py's
    module docstring" instead of "its", so it stays true, rewrapped. (e)
    The three plugin.py comments in the Edit lines and Choose… lines code
    now say `AddDataFlow.open_add_data_dialog`; one was rewrapped to stay
    under 100 characters. They move with that code in steps 11 and 13. (f)
    A test helper's docstring in `test_plugin_import_dialog.py` says "Call
    open_add_data_dialog()" by its bare name; still the method's name, so
    left alone.
26. **Step 11's small choices.** (a) `LineEditsFlow.dispose()` drops the
    part's session right after `grid_dialog_flow.dispose()`, the last lines
    of `unload`, after `self.session = None`. The moved code's `assert
    self.session is not None` read the plugin's session, which `unload`
    drops there too, so a late Survey request still fails that assert and
    reports, as before. (b) `unload`'s loop over the open Edit lines tables
    now sits behind `if self.line_edits_flow is not None`, one indent
    deeper. Before `initGui` the plugin's dict was empty, so the loop did
    nothing then either. (c) The part is built on the line before
    `SurveyDock`, not with the other parts before the toolbar: nothing on
    the toolbar connects to it, and convention 4 builds a part just before
    its first connection. (d) The comment above that loop says "reject()
    (not close())", but the loop calls `close_keeping()`, which calls
    `QDialog.reject()` itself without putting the lines back. That is loose
    wording on code that stays, so it was left word for word (as in call
    23). (e) ruff rewrapped one assert in `test_plugin_edit_lines_dialog.py`
    onto three lines because the longer path took it past 100 characters;
    what it asserts is unchanged. (f) The renamed line in
    `ui/edit_lines_dialog.py`'s docstring is now 92 characters. It was not
    rewrapped, so the diff is one line; the docstring already has lines of
    that length.
27. **Step 12's small choices.** (a) The three Survey velocity
    connections moved down about twenty lines in `initGui`, from the
    Survey block to just after the Profile panel joins `docks` (call 4).
    Each is its signal's only connection, and nothing runs an event loop
    in between. The part is built after the Profile panel's own
    connections and docking, not on the line after `ProfileDock(...)`, so
    that block stays whole. (b) `VelocityFlow.dispose()` runs right after
    `gain_curve_link.dispose()`, just after `self.profile_dock = None`, and
    drops the part's session there too. Before, the plugin's session went
    at the end of `unload`. In between, only a Survey menu (user input)
    reaches the part's slots, and `unload`'s only event loops exclude user
    input (call 22). A dialog still open was rejected earlier in
    `unload`, so its `finished` ran then, with the session still held.
    After `unload` both versions see no session. So I judged the earlier
    drop unobservable, as calls 18–22. (c) Two moved comments stay word
    for word though they now read a little loosely. `clear_if_current`'s
    "As open_line_choice_dialog's" names a method still in plugin.py;
    step 13 moves it and now renames that pointer. `_run_velocity_dialog`'s
    "Modeless, as every dialog here (the module docstring's modal-dialog
    note)" meant plugin.py by "here"; the part's module docstring says
    the module docstring means plugin.py's. (d) In
    `test_plugin_velocity_dialog.py` and `test_plugin_grid_velocity_dialog.py`,
    two repointed calls had a trailing comment ("the autouse fixture
    fails on a swallowed error") that ruff would have split over three
    lines. The comment now sits word for word on the line above its call;
    nothing the tests do or assert changed. (e) The part's module
    docstring names the three menu entries by the text Survey shows:
    "Set velocity…" on a grid, "Set velocity override…" on a line, "Set
    velocity for N lines…" on several.
28. **Step 13's small choices.** (a) `LineChoiceFlow.dispose()` runs on
    the line after `self.slices_dock = None` and drops the part's session
    there too, where the plugin's session went at the end of `unload`.
    The moved code returns early when its Slices panel is `None`, whatever
    the session, and `finished` reads only the panel and the dialog, so the
    earlier drop changes nothing a slot can see. (b) `unload`'s reject of
    an open chooser now sits behind `self.line_choice_flow is not None`,
    which ruff wraps over four lines. Before `initGui` the plugin's tracker
    was `None`, so it did nothing then either. (c) The part is built
    between the Slices panel's `error` and `choose_lines_requested`
    connections, not on the line after `SlicesDock(...)`: convention 4
    builds a part just before its first connection, and `error` stays the
    panel's first connection. (d) In `test_plugin_loads.py` one repointed
    call had a trailing comment ("opened while the dock's grid combo shows
    \"A\"") that the longer path pushed past 100 characters; it now sits
    word for word on the line above, as in call 27(d). (e) The moved
    docstring says "Modeless, like every dialog here" and "both other
    dialogs here", meaning plugin.py's dialogs; left word for word, as in
    call 27(c). (f) The part's module docstring says only that OK hands the
    ticked lines to the Slices panel for that grid, not when the panel
    prepares again: that rule lives in `SlicesDock.set_included` and the
    site scope, and differs between This grid and Whole site.
29. **Step 14's small choices.** (a) `unload`'s loop that disconnects
    `QgsProject`'s three signals now sits behind `self.band_times is not
    None`, one indent deeper. Before `initGui` nothing was connected, so the
    old loop's disconnects all failed quietly then; it does nothing then
    either. `band_times` is never set back to `None`: it holds only `iface`,
    which `unload` never drops, and a second `unload` (one test calls it
    twice) must still find it to disconnect nothing. (b)
    `ExportedLayers.dispose()` runs right after `self.layers = None`, near
    the end of `unload`, and drops both the site's layers and the mag layer.
    Before, the plugin dropped `mag_layer` about ten lines earlier. In
    between only `surface_layers.dispose()` and `layers.detach()` run;
    neither reaches the part, and the export that could (through
    `_finish_export`) was cancelled at the top of `unload`, where its
    epoch moved, so a late `on_done` returns before adding anything. (c)
    `BandTimes.on_layers_added`'s docstring said "(`_add_export_layer`,
    `_restore_layers`)"; it now names `ExportedLayers.add_export_layer`, and
    the sentence was rewrapped over three lines. `_restore_layers` is still
    the plugin's; step 16 renames that pointer when it moves. (d) The
    plugin's last section comment, "# ---- dialogs (provided by later
    tasks) ----", headed only `_add_exported_layer`; with that method gone
    it headed nothing, so it was dropped rather than moved (it did not
    describe the method either). (e) `norm_path` lives in exported_layers.py
    as the plan said, though no code in that module calls it: the three
    export flows that compare a layer's source with an export's path
    (`_export_mag`, `_export_dialog`, `_finish_half_written`) move to
    three different parts in steps 15–17, and exported_layers.py is the
    module all three already import. (f) `BandTimes._timed_layer_ids`
    gained a two-line `#:` comment saying what the list is for; the old
    line in `initGui` had none.
30. **Step 15's small choices.** (a) `MagExportFlow` is built on the
    line after `ExportedLayers(...)`, ahead of the `#180` own-colours
    block, not between the Mag panel's `setup_requested` and
    `export_requested` connections: that keeps the Mag panel's block of
    connections whole, and the part is still built before its only
    connection (convention 4), so nothing moved. (b)
    `MagExportFlow.dispose()` runs on the line after `self.mag_dock = None`
    and drops the Mag panel, the mag layer, the site's layers and the
    session there. Before, `unload` dropped the plugin's `mag_layer` and
    `layers` about seventy lines later and its session at the end. The
    moved code's first line is `assert self.session is not None`, before
    it looks at the panel, so a request arriving in between would now fail
    that assert and say "Could not export the mag map: " where it used to
    return quietly. Only the Mag panel's Export… button (user input) emits
    `export_requested`, and `unload` runs no event loop that takes user
    input (call 22), so I judged it unobservable, as calls 25(b) and
    27(b). (c) The part keeps `exported_layers` and never clears it:
    `unload` never clears the plugin's either, and `ExportedLayers.dispose()`
    drops what it holds. (d) The new module docstring and the plugin's two
    new comments name the button by the text the Mag panel shows, "Export
    GeoTIFF…", where this plan's table says "the Mag page's Export…"; the
    moved method's own docstring is unchanged. (e) That docstring says
    the export is added "above the Mag layer", but
    `ExportedLayers.add_exported_layer` puts a mag export directly below
    it (`test_plugin_mag_export.py` asserts so). The moved docstring stays
    word for word; the new module docstring says "directly below".
31. **Step 16's small choices.** (a) Two names differ from this plan's
    step entry. The site-closed slot kept its name, less the underscore
    (`on_site_closed_for_export`), rather than becoming `on_site_closed`:
    convention 7 renames nothing else, and the longer name still says
    which of the many `site_closed` slots it is. The epoch is
    `export_epoch`, not `epoch`: `finish_export` and
    `_finish_half_written` take a parameter called `epoch` and compare it
    with this one (`epoch != self.export_epoch`), which would have read
    `epoch != self.epoch`. (b) `unload`'s `cancel_export()` sits behind
    `self.export_finish is not None`. Before `initGui`, the old
    `_cancel_export()` still moved the plugin's own epoch and cancelled
    `running_export()`; now it does neither. QGIS never unloads a plugin it
    has not started, and the only task `running_export()` can hold is one
    an initialised plugin started, so only a test calling `unload` on a
    fresh plugin could tell. A second `unload` still finds the part (it is
    never set back to `None`) and cancels again, as before. (c)
    `ExportFinish.dispose()` runs on the line after
    `line_choice_flow.dispose()`, right after `self.slices_dock = None`,
    and drops the session there too, where the plugin dropped its session
    at the end of `unload`. Only a task's `on_done` reaches
    `finish_export` without user input, and `unload` moved the epoch in
    its first lines: every path through `finish_export` and
    `_finish_half_written` then checks the epoch before it reads the
    session or the panel, and `restore_layers` given a stale epoch
    returns at once whatever the session is. `restore_layers` without an
    epoch is called only from `_export_dialog`, inside the user's Export
    request. So the earlier drop changes nothing that can be seen. (d)
    The part is built on the line after `MagExportFlow(...)`, with the
    other export parts, rather than just before its only connection
    (`site_closed`, about eighty lines later among the toolbar's
    `site_closed` connections), so that connection keeps its line and its
    place among `site_closed`'s connections. (e) The moved `#:` comment over
    `export_epoch` keeps its words; only its pointer changed
    (`_finish_export` → `finish_export`). The plugin's `__init__` has a new
    two-line `#:` comment for the `export_finish` attribute in its place.
32. **Step 17's small choices.** (a) `SliceExportFlow.dispose()` runs on
    the line after `export_finish.dispose()`, right after
    `self.slices_dock = None`, and drops the slice layer, the site's
    layers and the session there too. Before, `unload` dropped the
    plugin's `slice_layer` and `layers` about seventy lines later and its
    session at the end. Of the moved code, only `_offer_export` runs
    without user input (an export's `on_done` calls it), and it reads
    only the Slices panel, which the plugin dropped at that same point.
    Everything that reads the slice layer, the layers or the session is
    reached only through the Slices panel's Save cube… and Export
    GeoTIFF… buttons, and `unload` runs no event loop that takes user
    input (call 22). So the earlier drop cannot be seen, as calls 25(b)
    and 30(b). The part keeps `export_finish` and never clears it, as
    `unload` never clears the plugin's. (b) The part is built on the line
    after `ExportFinish(...)`, because it needs the slice layer and
    `ExportFinish`, both built about a hundred lines below the Slices
    panel. So the Slices panel's `save_cube_requested` and
    `export_requested` connections moved down to it (convention 4: each
    is its signal's only connection, and nothing between the two places
    runs an event loop). (c) Five mentions of the old home tell history
    and were left word for word: session.py's `record_cube` docstring and
    `test_plugin_session.py`'s test docstring ("`plugin.save_cube` used
    to …"), `test_plugin_slice_export_dialogs.py`'s module docstring
    ("nothing previously exercised … `plugin.save_cube`,
    `plugin.export_geotiff`") and its "which one plugin.py read the stem
    from" (about the code before a fix), and conftest.py's "`plugin.py`'s
    "Save cube..." and "Export GeoTIFF..." handlers" (Task 6's first
    caller of `QFileDialog.getSaveFileName`). Present-tense pointers were
    renamed (step 17's entry lists them). (d) The new module docstring and
    the plugin's two new comments name the button by the text the Slices
    panel shows, "Export GeoTIFF…", where this plan's table says "the
    Slices page's Export…"; the moved docstrings are unchanged. (e) The
    plugin's `# ---- Task 6: what leaves the plugin` section comment stays
    where it was, now over `_export_progress` and `export_paraview`, which
    still leave the plugin; step 18's entry says to drop it once they
    move too.
33. **Step 18's small choices.** (a) The plugin's attribute is
    `analysis3d_flow`, not this plan's `analysis3d`, to match the module
    and the other parts. (b) The part keeps the plugin's `_surface_export`
    as `export_for`, so the one moved line that called
    `self._surface_export()` now calls `self.export_for()`: the same bound
    method, under the name `Surfaces` and `Scene3D` already use for it,
    rather than an attribute named like a method the part does not
    define. (c) The 3D Analysis menu's three `triggered` connections moved
    from `_build_analysis3d_button` (about seventy lines earlier, before
    the Slices panel and `Scene3D` exist) down to the part (convention 4:
    each is its signal's only connection, and nothing in `initGui`
    triggers an action), as step 10 did for Add data's entries. They are
    made before `site_closed.connect(close_view3d)`, which keeps its place
    among `site_closed`'s connections. (d) The Surfaces panel is built
    after `Scene3D`, so the plugin sets `analysis3d_flow.surfaces_dock` on
    the line after it, as it sets `cut_drawing.action`. Building the part
    after the panel instead would have moved `site_closed`'s connection,
    which convention 4 forbids. (e) `Analysis3DFlow.dispose()` runs on the
    line after `unload`'s `scene3d` block and drops the 3-D view, the
    Slices and Surfaces panels, the surfaces and their layers, the site's
    layers and the session there. Before, `unload` dropped the Slices
    panel about fifty lines later, the Surfaces panel about sixty-five,
    the surfaces, their layers and the site's layers about a hundred and
    thirty, and the session at the end. Only `close_view3d` runs without
    user input (on `site_closed`), and `unload` disconnects it on the line
    before. Everything else is reached only through the 3D Analysis menu
    or the Surfaces panel's buttons, and `unload` runs no event loop that
    takes user input (call 22). Should `unload` ever run inside a build's
    progress dialog, `_after_surface_build` finds the surface layers and
    the Surfaces panel gone either way. So the earlier drop cannot be
    seen, as in calls 25(b), 30(b) and 32(a). The call sits outside the
    `scene3d` block behind its own `None` guard, so a second `unload` runs
    it again harmlessly. (f) **A test now reads a different object.**
    `test_plugin_surfaces_dock.py`'s
    `test_the_export_includes_surfaces_from_the_plugin` spies on
    `ParaViewExport` and asserts on the last one built. At HEAD, with the
    spy on plugin.py, it saw three: `export_paraview`'s own, then two that
    the plugin's `_surface_export` built when `Surfaces.state` checked
    the built surface's staleness during the run. So its assertions
    (`export.surfaces is plugin.surfaces`, `skipped_surfaces == []`) read
    the third, not the export the test names (checked by instrumenting
    the test at HEAD). With the patch on analysis3d_flow.py (convention
    10: plugin.py still imports `ParaViewExport`, so the old patch would
    have kept passing quietly), the spy sees only `export_paraview`'s own
    export. The assertions and setup are unchanged and both versions
    pass. Worth a look: the test now checks what its name says, but it
    did not before. `test_an_export_names_the_surfaces_it_left_out` wraps
    `run` on every export the spy sees; only `export_paraview`'s is run,
    so it is unaffected. (g) The new module docstring says that its slots
    guard their bodies, but not that its dialogs are modeless, because
    they are not: New surface and the ParaView export dialog are
    `exec()`'d, as they were in plugin.py (so are the mag Change setup…
    dialog and the Slices panel's Export GeoTIFF… dialog). plugin.py's hazard
    note still says "Modeless is the one pattern this plugin uses for
    every dialog"; step 19 keeps that note word for word, so the
    looseness stays (compare call 28). (h) The moved `#:` comment over
    `_PARAVIEW_KEY` keeps its words; "like the tabbing keys in
    plugin_parts/panel_layout.py" is still true from its new home.
34. **Step 19's small choices.** (a) Two section comments were added to
    `NsgeoPlugin`, the only new lines in the class: `# ---- the Pick /
    Velocity / Trim / Spectrum modes` over the six mode slots and
    `# ---- the message bar and About` over `message` and `show_about`.
    After the moves, `# ---- surfaces from picks (M16 B)` headed
    `_surface_export` and then all eight, which have nothing to do with
    surfaces. They never had a heading of their own: at the start of the
    run the mode slots already sat under that same heading, about 850
    lines below it after the export and band-times code, and `message` and
    `show_about` under `# ---- the current layer (plan call 10)`, after
    the profile pick slots. No method moved. The rule against reformatting code
    you did not move is about rewording; these add a heading and change
    nothing else. If you would rather not, delete the two lines. (b) The
    three import statements that the moves had cut down to one name per
    line (`qgis.core`, `QtWidgets`, `export_task`) were joined onto one
    line each, the way ruff writes an import without a trailing comma. (c)
    The first paragraph of the module docstring names two parts as
    examples (site_files.py, grid_dialog_flow.py) rather than listing all
    nineteen; the list belongs in `docs/code-map.md`, and `initGui` is the
    real table of contents. It says plugin.py keeps "the connections
    between the panels" because `initGui` wires the panels to each other
    (the slice band, Spectrum's Back to time view, cut sections) besides
    building the parts. (d) The hazard notes' pointers name the class and
    attribute (`GridDialogFlow.open_grid_dialog()`,
    `GridDialogFlow.grid_dialog`, `AddDataFlow.add_data_dialog`) rather
    than a path; the class names match their modules. "Every slot below"
    and "Modeless is the one pattern this plugin uses for every dialog"
    stay word for word (calls 24 and 33(g)): "below" still holds for
    plugin.py's own slots, and the parts' docstrings point back here.
35. **The whole QGIS tier's one failure, and the code map's shape.** (a)
    plugin.py is not marked done because `qgis_tests.sh full` had one
    failure, `test_an_open_cut_shows_the_message_when_its_engine_goes_away`
    in `test_plugin_cut_sections.py` (the record is under step 19). It
    fails the same way at 677238d2, the commit the run started from, and
    CI's `plugin-qgis` jobs (QGIS 3.44 and 4.2) passed that commit. The
    test switches the Slices panel to grid B and expects the cut sections
    to hear `slice_changed` straight away. That only happens when B's fill
    lands within `FILL_BUDGET_S` (0.2 s, slices_plan.py); here it took
    about 270 ms, on a machine the suite's slow-fill calibration put at
    1.6 times its reference times. Choices: run the whole tier again when
    the machine is quicker, or count CI as the whole-tier check, then mark
    plugin.py done by hand (the table row and this call); or file the test's
    reliance on a wall-clock budget as its own issue. Fixing it in this
    run would break its rules: the budget is behaviour, and waiting for the
    fill in the test changes how it sets up. (b) The code map lists
    plugin.py and the parts only, not the helpers they hand on to
    (export_task.py, slice_export.py, site_zoom.py, …); each part's module
    docstring names those, and their areas get sections when their files
    are split. (c) The parts are grouped under seven feature headings
    written as plain lines rather than `###` headings, to keep the section
    one screen long. Make them headings if you would rather they show in
    an outline. (d) Why the machine is slow (found the next iteration; the
    record under step 19 has the numbers): the laptop's processor stays at
    its 2.2 GHz base speed under load instead of speeding up to its usual
    3.9–4.1 GHz, and this fill's time follows the clock. So "when the
    machine is quicker" has a check you can make in a few seconds: keep
    one core busy for five seconds and read its speed, with
    `taskset -c 3 timeout 5 python3 -c "while True: pass" & sleep 2; cat /sys/devices/system/cpu/cpu3/cpufreq/scaling_cur_freq`.
    A reading near 2,200,000 (kHz) means the test will still fail. The
    laptop lists no battery, which may be what holds it back (not
    checked). The slowness also touches everything else you run on this
    laptop, not just this test.

    **Settled 2026-12-18.**
    - The maintainer counts CI's whole QGIS tier (3.44 and 4.2) as the
      check for this test, and plugin.py is marked done. PR #324 merges
      only if CI passes.
    - For later files, a local whole-tier run where this test is the only
      failure counts as passing ("Running the checks" above).
    - In review, the PR got four more commits:
      - keyword arguments for the part constructors in `initGui`;
      - the real panel classes instead of `Any` in five parts;
      - a comment in `unload`;
      - "The big pieces" and `###` headings in `docs/code-map.md`, which
        settles (c).

### session.py (calls 36–51)

36. **Parts held as attributes, and callers changed to reach them.**
    `session.add_pick(…)` becomes `session.picks.add_pick(…)`,
    `session.slice_source(…)` becomes `session.slice_choices.slice_source(…)`,
    and so on, in the source and the tests. The rules forbid methods that
    only forward, so this is the only way to move a job out of a class
    that the whole plugin calls. The parts go in a new package,
    `session_parts/`, beside `plugin_parts/`, rather than as more
    `session_*.py` modules at the top level. The signals stay on the
    session, because every panel connects to them. The six moves change
    about 27 source files and 58 test files, all of them only in how they
    reach the code. The biggest is step 3 (about 430 test calls in 19
    files); steps 2, 5 and 6 each touch 12 to 25 test files.
37. **session.py stays at about 1,500 lines** after the plan, nearly
    twice the 800-line guide; `SiteSession` would be about 1,300. What
    stays shares three pieces of private state (the line index, the
    loaded samples, the working item) or is read from most of the
    plugin's files (`line_for_key`, `grid`, `keys`, `stack_for`,
    `open_line`, `set_profiles`, …). Going further would take one of
    these:
    - a `SiteLines` part holding the line index with every line read and
      write (about 650 lines with Edit lines…). Every call
      to `line_for_key`, `keys`, `line_key`, `keys_on_grid`, `ruled_for`
      and `grid_for_line` would then change: `line_for_key` alone has 107
      source calls in 24 files and about 590 test calls in 47;
    - a `LoadedLines` part for the samples and the memory budget (#32,
      about 95 lines), with about five new methods that the session calls
      back (store a line's profiles, forget one, forget all, keep to the
      budget given the lines that must stay, choose a channel);
    - a `Cuts` part, leaving `remove_cut` and `_reset_cuts` behind,
      because they reset the working item.

    I judged each of these a worse split than leaving the code where it
    is. If you want any of them, say which, and it can be planned after
    step 7.
38. **Moved comments keep their words even where "here" changes
    meaning.** For example, `set_pick_store`'s docstring says the
    working-line guard "belongs here beside `set_trace`'s and
    `set_selection`'s identical guards". After step 2 the guard is in
    `Picks`, a part of the session, while `set_trace` stays in
    session.py. The point the docstring makes (refuse in the session,
    where no caller can forget) still holds, since `Picks` is the
    session's part. The rules say to move comments word for word, so
    they are not reworded; the module docstring says the part belongs to
    the session.
39. **geopackage_file.py logs through log.py's `log`** (imported as
    `_log`, so the moved lines stay word for word). It uses the same tag
    ("nsgeo") and default level (Warning) as session.py's own `_log`,
    which stays for `line_zero`. The other choice was a third copy of the
    same two-line function, which is what log.py exists to prevent.
40. **`remove_grid` keeps its edits of the site's own fields**:
    `slice_sources`, `import_presets`, `site_view`, `mag_files`,
    `mag_stacks`, `mag_view` and `cuts`. Removing a grid is one change,
    with one dirty mark and one set of signals at the end, and the method
    reads as the list of what a grid takes with it. Only state a part
    owns moves into a part's method (`MagGrids.forget_grid`: the live mag
    stack and the Processing panel's mag target).
41. **Step 5's small rewrites.** (a) `apply_line_velocity`,
    `add_velocity_fit` and `remove_velocity_fit` write
    `site.lines[site.lines.index(line)] = new_line` and
    `self._lines_by_key[key] = new_line` themselves. `_replace_line`
    writes exactly those two, for the line `line_for_key` returned a line
    earlier. In the part, each pair becomes `self._replace_line(key,
    new_line)`, because the part cannot reach `_lines_by_key`. Same
    writes, same order, nothing emitted in between. (b)
    `resolved_velocity`, `grid_depth_velocity` and `grid_depth_line`
    stay on the session. They decide which velocity applies, including a
    cut's from its grid. `Picks`, layers.py and five other modules call
    them, and they need the cuts, which stay.
42. **A part and the session refer to each other**, so a session is now
    always freed by Python's cycle collector rather than the moment its
    last reference goes. In the plugin it already was: SiteLayers
    registers itself as the pick store, a cycle `set_pick_store`'s
    docstring records, and `plugin_parts` hold the plugin the same way.
    Nothing watches a session's destruction (no `weakref`, no `destroyed`
    connection), and the test suite's `qgis_app` fixture collects cycles
    before `exitQgis()`. So I judged it unobservable. Only tests that
    build a session without layers see the change.
43. **Names.** (a) `line_corrections.py` holds trims, kept rows, GPS
    carry decisions and a GPS line's destagger: the fixes an operator
    makes to one line's own record, most of them from the Profile panel's
    Trim mode suggestions. "Kept rows" are not strictly corrections, but
    they are decisions about the same suggestions. (b) `slice_choices.py`
    also holds the preset an import starts on (`import_preset`,
    `remember_import_preset`, `import_sets_slice_preset`): they sat in the
    same section of session.py, and an import into an empty grid sets the
    grid's Slices preset. (c) The mag part is `session.mag`, not
    `session.mag_grids`, because `mag_grids()` is one of its own methods.
    `session.mag.mag_grids()` stutters, but the rules keep method names.
44. **Step 6 turns the mixin into a part although session_mag.py is not
    in the list of big files.** The rules forbid mixins and spreading one
    class's methods across files, and `MagSessionMixin` is exactly that.
    It was your own move (#306 item 8, 2026-12-08), made so that "every
    call stays on the session where its callers use it". Step 6 changes
    about 80 calls in 11 source files and about 300 in 12 test files. If
    you would rather keep the mixin, drop step 6; nothing else depends on
    it.
45. **Step 2's small choices.** (a) One moved message, "a pick is
    deleted on the working line (…), not …; select the line on the map
    to work on it", is now three f-string pieces instead of two, because
    `self._session.current_key` took its first line past 100 columns.
    The text is the same. `ruff format` also re-wrapped five test lines
    that the longer `session.picks.…` path took past 100 columns. (b)
    Comments that named the old home now name the new one:
    `SiteSession.add_pick` became `Picks.add_pick` (three in layers.py,
    two in tests), `session.add_pick` and `session.delete_pick` became
    `session.picks.…` (five in ui/profile_dock.py, one in
    plugin_parts/profile_picks.py, and test comments in
    test_no_orphan_signals, test_plugin_loads and test_plugin_profile_view),
    and profile_picks.py's module docstring now names
    session_parts/picks.py. Two places say "Spec §4.1 names
    `session.add_pick`" (the moved `set_pick_store` docstring and a test
    docstring in test_plugin_layers.py). They quote the name the spec
    used, so they stay as written. So do bare mentions such as "an
    unrelated `add_pick`", which name no home. (c) `Picks` imports
    `SiteSession` only for type checking (`if TYPE_CHECKING:`), as
    velocity_records.py does, because session.py imports picks.py. (d)
    The `# ---- picks (spec §4)` section comment moved into `Picks`,
    above `pick_store`, so the spec pointer stays. In a class that holds
    only picks it says less than it did; step 7 can drop it if you
    prefer. (e) The moved `derived_pick_fields` comment says the plain
    list "keeps numpy out of session.py's imports entirely". It was
    already untrue (session.py imports numpy for the memory budget), and
    it now sits in picks.py. It stays word for word, as call 38 says.
46. **Step 3's small choices.** (a) Two tests spy on the session's
    methods by name, to prove that an export reads nothing off the GUI
    thread:
    `test_a_real_export_touches_no_live_engine_or_session_off_the_gui_thread`
    (test_plugin_slice_export_dialogs.py) and
    `test_a_real_site_export_touches_no_live_engine_or_session_off_the_gui_thread`
    (test_plugin_site_scope.py). Each looped over names on the session,
    `grid_gain` among them. The first guards each name with `hasattr`,
    so after the move it would have skipped `grid_gain` silently and
    still passed, spying on less than before. Both loops now pair each
    name with its owner (`s.slice_choices` for `grid_gain`), in the same
    order and, in the first, with the same guard. What they assert is
    unchanged. A spy on the part sees every call the spy on the session
    saw, because every `grid_gain` call now goes through
    `session.slice_choices`. (b) `ruff format` re-wrapped the lines that
    the longer `session.slice_choices.…` path took past 100 columns, in
    13 files, among them ui/slices_dock.py, ui/site_scope.py and the two
    import dialogs. There a one-line conditional such as `entry = … if …
    else None` now spans several lines. Layout only. (c) Comments that
    name a moved method without naming its home stay as written, as in
    call 45: `set_site_view` in ruling T2-c's notes (ui/site_scope.py and
    its test), `slice_resolution` / `site_resolution` in
    ui/fill_picture.py's docstring, and `remember_slice_resolution` in a
    test docstring. The two that named `SiteSession.` (ui/slices_dock.py)
    now name `SliceChoices.`. (d) The new module's docstring sends the
    reader to ui/slices_dock.py and ui/site_scope.py, the two pages that
    read and write most of these choices. The import dialogs, the mag
    panel, the 3-D view, the surfaces and the ParaView export also call
    it.
47. **Step 4's small choices.** (a) Pointers that named the old home now
    name the new one, and nothing else in them changed: `edit_lines`'
    comment "re-attach before the signal (see `set_travel_shift`)" now
    says `LineCorrections.set_travel_shift`; plugin_parts/line_edits_flow.py's
    module docstring now says `set_travel_shift` is in
    session_parts/line_corrections.py (its sentence re-wrapped); and two
    test docstrings that began "`SiteSession.trim`" (test_plugin_trim_products,
    test_plugin_surface_layers) now begin "`LineCorrections.trim`".
    test_plugin_trim_session.py's module docstring, "the session's trim
    edits", names no home and stays. (b) `is_gps_line` stays on the
    session: it answers a question about a line and changes nothing, so
    it is a lookup, not a correction. (c) The new
    class has no `# ----` section comment. The moved methods sat inside
    `# ---- lines`, which still heads the adding and removing that stay;
    a class that holds one job needs no heading. (d) `ruff format`
    re-wrapped the two test calls in test_plugin_trim_session.py that the
    longer `session.line_corrections.…` path took past 100 columns. In
    one the trailing comment "# nothing saved: silent" now follows the
    closing parenthesis. Layout only. (e) The part holds
    `require_site`, `replace_line` and `reattach_gps_sources` as bound
    methods. No test patches any of them (grep, 2026-12-18). The one
    patched method, `_set_dirty` in `test_set_travel_shift_is_one_change`,
    is reached through the `mark_dirty` lambda, and that test passes.
48. **Step 5's small choices.** (a) Beyond call 41's swap:
    `apply_line_velocity`, `add_velocity_fit` and `remove_velocity_fit`
    began `site = self._require_site()` and used `site` only for the
    swap. With the swap gone, each now calls `self._require_site()`
    without keeping the result; ruff's F841 refuses an unused name. The
    check runs at the same point, and `_replace_line` checks again before
    it writes. (b) Pointers that named the old home now name the new one,
    and nothing else in them changed. plugin_parts/velocity_flow.py's
    module docstring said the answers are written through "session.py's
    `apply_grid_velocity`, `apply_line_velocity` and
    `set_lines_velocity`"; it now names session.py's
    `apply_grid_velocity` and session_parts/line_velocity.py's other two
    (re-wrapped). test_plugin_antsep_session.py's module docstring began
    "`SiteSession.set_antenna_sep`" and now begins
    "`LineVelocity.set_antenna_sep`". A comment in test_plugin_session.py,
    "apply_line_velocity swaps in a new Line object at the same key",
    names no home and stays. (c) `resolved_velocity` now follows
    `move_lines` directly, under `# ---- lines`, where the velocity
    methods sat before; step 7 checks the section comments. The new class
    has no `# ----` heading, as in call 47 (c). (d) `ruff format`
    re-wrapped the lines that the longer `session.line_velocity.…` path
    took past 100 columns: one call in ui/profile_dock.py
    (`_apply_velocity_to_line`), one condition in ui/velocity_dialog.py
    (`_applied_ref`, now `if (… or …):` over four lines), and calls in
    test_plugin_layers, test_plugin_slices_dock, test_plugin_survey_dock,
    test_plugin_velocity_dialog and test_plugin_velocity_fit. Layout
    only. (e) The module docstring sends the reader to
    ui/velocity_dialog.py, which lists the fits and their records and
    calls four of the seven methods. It also names the other callers:
    ui/profile_dock.py (a fit stored and applied), the Survey panel's Set
    velocity… items in plugin_parts/velocity_flow.py, and its Clear
    velocity override in ui/survey_dock.py. (f) `find_line` is a lambda
    (convention 3), because `_install` and `close_site` replace
    `_lines_by_key`. `require_site` and `replace_line` are bound methods,
    and no test patches either (grep, 2026-12-18).
49. **Step 6's small choices.** (a) `_mag_live` and `_current_mag_grid`
    are now set in `MagGrids.__init__`, which runs after the session's
    other parts are built, rather than beside `_site` and `_current_key`
    in the session's own fields. Nothing reads them in between, so this
    cannot be seen. Their comments moved word for word. (b) The two new
    methods, `clear_live_stacks` and `forget_grid`, sit right after
    `__init__`, as `Picks.clear_history` does, and their docstrings name
    the session method that calls them. `forget_grid` holds the three
    lines `remove_grid` had, in the same order, so the Processing panel
    still leaves a removed mag grid at the same point of the removal.
    (c) The module and class docstrings are new, because the old ones
    described the mixin ("not usable on its own", the fields `SiteSession`
    supplies). The module docstring keeps the main-thread note and says
    that #306 first moved this code out of session.py as a mixin. It sends
    the reader to ui/mag_dock.py and ui/mag_steps_page.py, and names the
    import, Change setup… and Edit lines… dialogs. The three `# ----`
    section comments moved word for word. (d) Two test lines changed by
    hand. The `World` fixture in test_plugin_mag_steps_page.py connected
    the Mag page's `grid_chosen` to `session.open_mag_grid`; it now
    connects `session.mag.open_mag_grid`. The part is held by the session,
    so the connection lives as long as before. The plugin itself connects
    `grid_chosen` to `SurveyClicks.open_mag_grid`, which is unchanged.
    `test_a_gpr_click_still_turns_the_map_page_when_processing_cannot_follow`
    patched `leave_mag_grid` on the session; it now patches it on
    `session.mag`, which is where `SurveyClicks` now reaches it. (e) `ruff
    format` re-wrapped the lines that the longer `session.mag.…` path took
    past 100 columns: one lambda call in ui/mag_steps_page.py
    (`move_selected`'s `move_mag_step`), one f-string append in
    ui/survey_dock.py (`magnetometer file …`), and calls in
    test_plugin_mag_dock,
    test_plugin_mag_steps_page and test_plugin_session_mag. Layout only.
    (f) `require_site` is a bound method, as in steps 4 and 5; no test
    patches `_require_site` (grep, 2026-12-18). The one `_set_dirty`
    patch (test_plugin_session.py) is reached through the `mark_dirty`
    lambda. (g) `session.mag.mag_grids()` and the like stutter, as call
    43 (c) foresaw; the rules keep method names.
50. **Step 7's small choices.** (a) The memory budget block moved
    below the cursor methods. It was the one section comment in
    session.py that misnamed what was under it, and it already did in
    the session.py the split started from (bcd827ce, lines 2137–2236),
    so the split did not cause it. I moved the block rather than add a
    new heading over `channel`, because then the two headings that were
    already there both say what is under them, with no new words. Only
    the order changed; to undo it, move the 55 lines back above
    `channel`. (b) The module docstring lists the parts by attribute,
    with the module and the job, then says what stays, in section order.
    The package docstring points at that list rather than repeating it,
    so there is one list to keep true. (c) Two headings were left as
    they stood before the split: `# ---- GPR grids` also heads
    `line_for_key` and `ruled_for`, and `# ---- cuts` also heads
    `grid_depth_velocity` and `grid_depth_line`, which hand a cut its
    grid's velocity. Neither is wrong enough to need a move, and the
    rules say not to rewrite comments on code that is not moving. (d)
    session.py ends at 1,481 lines, near the plan's 1,500, for call 37's
    reasons. The parts' own section comments were left as they moved,
    including `# ---- picks (spec §4)` in `Picks` (call 45 (d)).
51. **The session's section of the code map.** (a) It ends each line
    with "→" and where the work goes next, as the run's rules ask. The
    plugin's section, written and reviewed before, has no "→" pointers;
    I left it as it is, because this step finishes session.py, not
    plugin.py. Say if you want them added there too. (b) Each pointer
    was checked against the code: session.py imports `load_site` and
    `save_site` from the core's `project.py`, and `SiteLayers` connects
    to its signals; `SiteLayers` reads `gpkg_path` and registers itself
    with `session.picks.set_pick_store`; `plugin_parts/profile_picks.py`
    calls `session.picks`; `ui/profile_dock.py` and
    `plugin_parts/line_edits_flow.py` call `session.line_corrections`,
    which imports its trim arithmetic from the core's `model/trim.py`;
    `ui/velocity_dialog.py` calls `session.line_velocity`, which imports
    `StoredFit` from the core's `velocity_fit.py`; `ui/slices_dock.py`
    and `ui/site_scope.py` call `session.slice_choices`; `ui/mag_dock.py`
    and `ui/mag_steps_page.py` call `session.mag`, which imports
    `MagFile`, `MagReadings`, `MagSetup` and `default_mag_stack` from
    the core's `mag/`. (c) Pointers that point backwards, to the code
    that asks the part for something ("the requests come from …", "asked
    for by …"), are used where nothing downstream is more useful to open
    next. A part like `LineCorrections` mostly answers a panel. (d) The
    four headings group the parts in the user's terms ("Opening a site",
    "What you do on a profile", "What the Slices page remembers",
    "Magnetometer"), with each part's attribute in brackets, so a reader
    who sees `session.mag` in the code can find it. (e) "The big pieces"
    gained one sentence for the open site, naming five of the jobs that
    are now parts and two attributes as examples. The bullet's first
    three sentences are as they were.

    **Settled 2026-12-18, in review on PR #325.**
    - Call 37: session.py stops at about 1,500 lines. No `SiteLines`,
      `LoadedLines` or `Cuts` part.
    - Call 44: the maintainer keeps `session.mag`. The #306 mixin stays
      gone.
    - Calls 38 and 45 (d), (e): a comment moved word for word can say
      something untrue in its new place. The review fixed four such
      comments in picks.py, among them "keeps numpy out of session.py's
      imports". It also fixed one sentence in session.py's module
      docstring (a mag grid's steps change through `session.mag`), and two
      comments the plugin split left naming plugin.py (layers.py's and
      picks.py's "`plugin.py`'s relay", and grid_dialog.py's
      `clear_if_current`).
    - Call 51 (a): the plugin's section of the code map now ends each line
      with a checked → pointer, like the session's.
    - `mark_dirty` is `SiteSession._mark_dirty` rather than four copies of
      a lambda (convention 3).
