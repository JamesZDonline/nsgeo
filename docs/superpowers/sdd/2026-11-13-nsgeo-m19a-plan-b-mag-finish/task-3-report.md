# Task 3 report: Export GeoTIFF… and exports above the mag map

Status: DONE_WITH_CONCERNS (small concerns below)

## Implemented
- `mag_engine.py`: `MAG_EXPORT_MAX_PIXELS = 100_000_000`; `mosaic(..., *, max_pixels, max_covered)` defaulting to SITE_* values. Still Qt-free.
- `slice_layer.py`: `insert_above(group, layer, anchor)`; `SliceLayer._ensure_in_group` uses it (the old `_anchor_node` is gone).
- `export_style.py`: `write_style(..., centre=0.0)` passed to `apply_renderer` (slice exports unchanged, default 0.0).
- `mag_export.py` (new): `write_mag_geotiff` via `write_north_up`; one float32 band "Magnetic gradient (nT)", NaN nodata, the Copy's metadata.
- `ui/mag_dock.py`: `Export GeoTIFF…` button below Display (disabled until a map is drawn), `export_requested`, `export_map()` (export limits; ValueError with the Copy's text when the lattice comes out coarser than the cell), guarded click slot.
- `plugin.py`: `_export_mag` (refuses too-large before the dialog; save dialog; Replace export prompt, removing the old layer before writing; own-colours or panel style with centre/limit; messages as in the Copy), `_add_export_layer(..., centre=0.0)`, `_add_exported_layer` uses `insert_above(group, layer, mag_layer.layer)`.
- README: first sentence of "Not built yet" per the Copy; Magnetometer grids item in "What it does" (the Ready-to-use list). Roadmap untouched.
- Guide Step 11: export paragraph; "not built yet" now only for Measure on a magnetometer grid.
- `tests/pure/test_no_orphan_signals.py`: `export_requested` is now declared by SlicesDock and MagDock, so it is pinned in SHADOWED (declared 2, connects 2). Needed, not in the brief.

## Tests
- New `tests/qgis/test_plugin_mag_export.py` (7 tests: one band in nT, site default name, style follows panel incl. own colours with range -3..7, replace prompt No/Yes, exports above mag layer for mag and GPR `_add_export_layer`, too-large refused, disabled with nothing drawn).
- `test_a_centre_shifts_the_exported_ramp`, `test_insert_above_places_directly_above_or_at_the_bottom`, `test_mosaic_takes_export_limits`.

## TDD evidence
RED (before any production code):
`pytest .../test_pure_mag_engine.py` -> `TypeError: MagEngine.mosaic() got an unexpected keyword argument 'max_pixels'` (1 failed, 9 passed).
`pytest test_plugin_mag_export.py test_plugin_export_style.py test_plugin_slice_layer.py -k "export or insert_above or centre"` -> 9 failed, 9 passed. Failures: `AttributeError: 'MagDock' object has no attribute 'export_requested' / 'export_button' / 'export_map'`; `module nsgeo_qgis.mag_engine has no attribute MAG_EXPORT_MAX_PIXELS`; `write_style() got an unexpected keyword argument 'centre'`; `ImportError: cannot import name 'insert_above'`. All are the missing features, as expected.
GREEN: same files -> pure 10 passed; qgis 64 passed (then test_plugin_mag_export 7 passed after strengthening the own-colours check).
Wider: mag_export, export_style, slice_layer, slice_export, site_export, mag_dock QGIS files -> 193 passed (GPR export tests unchanged).
Lint: ruff check and format --check clean. Types command: no issues in 69 files.
Core + pure (exact command): first run 7 failed, 9 errors; 6 failures + 9 errors are grid2 / second-survey real-data tests (baseline), 1 was mine (`test_every_shadowed_signal_name_is_pinned`, fixed). Pure tier rerun after the fix: 422 passed, 4 skipped. I did not rerun the full core tier (12 min); the fix touched only the pure test file.

## Files changed
README.md; docs/guide/getting-started.md; nsgeo_qgis/{export_style,mag_engine,plugin,slice_layer,mag_export(new)}.py; nsgeo_qgis/ui/mag_dock.py; tests/pure/{test_pure_mag_engine,test_no_orphan_signals}.py; tests/qgis/{test_plugin_mag_export(new),test_plugin_export_style,test_plugin_slice_layer}.py.

## Concerns
- `write_mag_geotiff` has an extra optional keyword `spacing_m` (beyond the brief's signature) so `NSGEO_MAX_DISTANCE_M` is in metres (reach is stored in spacings; the mosaic does not carry spacing). The plugin passes the first shown file's spacing; for a Whole-site mosaic of files with different spacings it is the first's. Default is MagSetup().spacing_m.
- A failed write deletes the partial file; a refused/failed write after a confirmed Replace has already removed the old layer.
- `ruff format .` was run repo-wide; it changed nothing outside my files.

## Fix report (controller ruling R3)
- `write_mag_geotiff(path, mosaic, settings, *, spacings)` now takes each grid's traverse spacing in `mosaic.grids` order (the old `spacing_m` keyword is gone). `NSGEO_MAX_DISTANCE_M` uses `finish.in_metres(spacing).max_distance_m`, the same call `MagEngine.grid_map` uses for the fill: one number when all grids agree (formatted as before), else comma-joined per grid in `NSGEO_GRIDS` order. A length mismatch raises ValueError.
- `_export_mag` collects `mag.setup.spacing_m` for every grid in the mosaic; a grid that lost its file raises into the guarded slot, which posts `"Could not export the mag map: {message}"`. A write failure posts the same message (concern 3 path unchanged).
- Tests added: `test_equal_spacings_write_one_max_distance` (0.375) and `test_different_spacings_write_a_max_distance_per_grid_in_grid_order` (M1 0.5, M2 0.25 spacing -> "0.375,0.1875").
- Results: mag_export + export_style + slice_layer QGIS files 66 passed; ruff and mypy clean; core + pure (exact command, to completion) 2174 passed, 11 skipped, 3 xfailed, 0 failed (the real-data links worked on this run).
- Commit: fix(mag): per-grid max distance in the mag export metadata (M19a), pushed.
