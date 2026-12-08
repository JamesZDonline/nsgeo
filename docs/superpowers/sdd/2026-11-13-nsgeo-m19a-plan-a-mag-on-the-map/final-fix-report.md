# M19a Plan A final fix wave

Branch nsgeo-m19-mag, pushed. Commits: 2482b79 (I1), 335da59 (I2+I3), then import-dialog errors, core/test fixes, guide.

## I1 slice under mag
SliceLayer got `above: SliceLayer | None`; `_ensure_group_membership` inserts directly above that layer's node (group.insertLayer) when present, else addLayer as before. plugin.py sets `slice_layer.above = mag_layer`. Files: slice_layer.py, plugin.py, tests/qgis/test_plugin_slice_layer.py.
Test test_a_slice_layer_stays_directly_above_the_layer_it_is_told_to (mag then slice; clear+redraw; slice first then mag; above=None joins at bottom). RED: `assert 6 < 5`. GREEN: slice_layer file 43 passed.

## I2 closed panel
MagDock records `_drawn` ((grid id, mag_engine grid key, MagFile)) per drawn grid; `_on_sources_changed` while hidden compares it with the session (grid key changed/removed, file object replaced/removed) and only then calls `refresh(closed_ok=True)`; never-drawn or GPR-only changes do nothing. Navigation (show_grid) while hidden still recomputes nothing (existing test kept). Tests (test_plugin_mag_dock.py): hidden move, hidden file removed, hidden file replaced (RED: 3 failed; GREEN), hidden GPR change/never drawn unchanged (layer._serial same), mag_changed alone redraws visible panel (passed already; folded in).

## I3 Cell floor
`_sync_cell_floor`: spin minimum = ceil-to-mm of 1/max(readings_per_metre) over files shown, 0.125 when none; run from `_sync_source` and `set_scope`; value raised by Qt clamp, remembered if changed outside seeding. Step stays 0.025. Tests: floor 0.125 and setValue(0.025)->0.125; remembered 0.05 -> 0.125; floor follows finest file (4/m -> 0.25, site scope 0.125). RED: 3 failed; GREEN. Note: on reopen the session's stored cell stays 0.05 until the next edit (restore is seeding); the widget and settings() read 0.125.

## Folded in
- test_mag_real_files six-grid test: exact assert_allclose(equal_nan=True) over each inside window, 0.4 floor removed. Passed on real data (ran, not skipped).
- add_files names every unreadable file (joined by a space); test_every_unreadable_file_is_named RED (only two.dat named), GREEN.
- project.py: OverflowError added to both tolerant loads; test_an_overflowing_mag_setup_number_is_tolerated_or_a_project_error RED (OverflowError at setup.py:94), GREEN.
- test_no_orphan_signals.py stale comment removed.
- docs/guide/getting-started.md: intro, Survey panel bullet (mag rows, file row, Remove file from site), data-lives table row, newer-version sentence; checked against project.py (has_mag -> MAG_SCHEMA_VERSION; key relative via line_key) and survey_dock.py menus.

## Commands
- QGIS: mag_dock, slice_layer, slices_dock, panels_menu, mag_import_dialog: 280 passed.
- core + pure `-rs`: 1611 passed, 5 skipped (4 schema "required parameters by design", 1 Sunnyside absent; none new).
- ruff check: all passed; ruff format --check: 243 files formatted; mypy plan list: no issues in 60 files.

## Concerns
mag_dock imports the private `_grid_key` from mag_engine. The mag layer is bottom only by append order (anything added to the group later sits below it), as before.
