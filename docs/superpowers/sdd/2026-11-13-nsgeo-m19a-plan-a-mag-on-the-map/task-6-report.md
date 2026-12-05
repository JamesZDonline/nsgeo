# Task 6 report: the Mag panel and the Mag (live preview) layer

Commit cbe4075, pushed to origin nsgeo-m19-mag.

## Implemented
- `nsgeo_qgis/mag_engine.py` (Qt-free, in the ci.yml mypy list and the types command): `MagSettings`, `MagMosaic`, `MagEngine` (LRU cache keyed on mag object, file size and mtime_ns, grid geometry and CRS, settings; finish in metres from `setup.spacing_m`).
- `slice_layer.py`: `MAG_LAYER_NAME`, `centre` keyword on `build_shader`, `apply_renderer`, `update_north_up` (also `_seed`, `_apply_own`); renderer key gains the centre; unipolar ignores it. `own_colours.seed_style(..., centre=)`.
- `ui/mag_dock.py`: `MagDock` per the brief's interface, and `draw_mag_layer(dock, layer)` (the body of the plugin's slot, kept in the dock module so tests exercise the real drawing). Draws only while visible, redraws on showEvent, mag_changed, grids_changed, site open/close. Remembers the whole view (scope, grid, cell, finish, palette) on each user change, but never on a site with no mag grid and no mag file.
- `plugin.py`: `mag_dock` (hidden at start), `mag_layer`, `("Mag", ...)` in the Panels menu, `_on_mag_map_changed`, `_clear_mag_layer` (site_closed), `_on_mag_own_style_changed`, `_open_mag_symbology`, `show_mag_panel(grid_id)` for Task 5, `mag_grid_selected -> mag_dock.show_grid`, unload disposes the mag layer.
- Guide: heading and TOC now "five panels", Mag panel bullet, layout text. No Step 10 and no Import mag toolbar row (moved to Task 5).
- Not done by ruling: `MagImportDialog.imported` wiring and its test.
- Tests: `test_no_orphan_signals.py` loses `mag_grid_selected` from KNOWN_UNCONSUMED and SHADOWED gains `symbology_requested` (2/2), error 4/3, edited connects 4. Imports use `nsgeo.geometry` (the plugin boundary test refused `nsgeo.geometry.grid`).

## Tests
- core + pure: 1607 passed, 5 skipped before the boundary/orphan fixes (3 failures, then fixed); pure tier alone after: 310 passed, 1 skipped. Skip count unchanged (5). Core tier not re-run after the two import-line edits (core untouched).
- QGIS (touched + required files together): test_plugin_mag_dock (12), panels_menu, slice_layer (42), own_colours, slices_dock, survey_dock: 342 passed. Re-run after final edits: mag_dock + panels_menu + slice_layer 70 passed.
- Real-data test `test_a_real_grid_draws` ran (12 passed in mag_dock file, no skips; example1 on a 30 x 30 m grid).
- Lint: ruff check and format --check clean. Types: full mypy command, no issues.

## TDD evidence
- RED: `test_pure_mag_engine.py` -> `ModuleNotFoundError: nsgeo_qgis.mag_engine`; `test_plugin_mag_dock.py` -> `ModuleNotFoundError: nsgeo_qgis.ui.mag_dock`.
- Centre tests: I wrote the slice_layer/own_colours change before the tests, so I reverted the two source files (git checkout) and ran `-k centre`: 2 failed (TypeError), then re-applied the patch: 42 passed.
- GREEN: as listed above.

## Self-review
- GPR-only carry-forward pinned by `test_a_mag_only_view_is_not_written_to_a_gpr_only_site`.
- When a site's first mag grid appears after the panel was edited, the next user change writes the complete view (not only the changed field).
- A panel tabbed behind another dock is not "visible" to Qt, so it will not draw until brought forward (matches P14's wording).
- Status for a normal draw is empty; only the four spec lines are used. Missing row shows a count or "none".
- Concern: palette/colours changes re-emit `map_changed` without recomputing; fine because the map is unchanged.

## Whole site timing (P10), six real grids, 30 x 30 m at 0.125 m cell, cold cache, GUI-less
- kriging: 0.8 s; min_curvature: 1.3 s (below the plan's ~4 s estimate).

## Files
.github/workflows/ci.yml, docs/guide/getting-started.md, nsgeo_qgis/{mag_engine,own_colours,plugin,slice_layer}.py, nsgeo_qgis/ui/mag_dock.py, tests/pure/{test_pure_mag_engine,test_no_orphan_signals}.py, tests/qgis/{test_plugin_mag_dock,test_plugin_panels_menu,test_plugin_slice_layer}.py.

## Fix round 1
Changes:
1. `mag_grid_selected` now connects to `plugin.show_mag_panel` (opens the panel on that grid). `MagDock.show_grid` is navigation: it sets the combo under `_seeding`, syncs the source rows, refreshes, and writes no `mag_view`; only the author's own Grid combo, scope, cell, finish and palette changes are remembered. The guide sentence ("click a magnetometer grid in nsgeo Survey") is now true as worded.
2. `_on_colours_changed` writes `slice_colours["mag"]` only when `_has_mag()`; the Colours combo is disabled on a site with no mag (re-synced on `grids_changed`/`mag_changed`).
3. `show_grid` guards its own body and reports through `error`.
4. Plugin-level tests in test_plugin_panels_menu.py on `mag_site` through `shown_plugin`: a Survey click on a mag grid shows the panel on it with the site not dirty and no `mag_view`; the Mag layer is drawn through the plugin's own slots with M1's extent and is gone after `close_site`; `test_show_mag_panel_opens_the_panel_on_that_grid` now uses real grids M2 and M1 and asserts the combo.
Tests added/changed: the GPR-only test now toggles Colours and asserts `"mag_view" not in doc` and `"mag" not in doc.get("slice_colours", {})`; `test_choosing_a_grid_by_navigation_is_not_remembered`; `test_show_grid_guards_itself`.
RED before the fixes: GPR-only test failed (`'mag' not in {'mag': {'own': True}}`); navigation test failed (session dirty); the survey-click test failed (panel stayed hidden); the plugin tests errored at teardown with the site dirty (unload asked to save).
GREEN: the covering command (mag_dock + panels_menu + survey_dock): 117 passed. Pure tier 310 passed, 1 skipped. ruff check/format clean; full mypy command clean.
