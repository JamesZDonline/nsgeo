# M19a final-review fix wave: report

## F1 + F2 (R5 layer order)
Changed: `slice_layer.py` gains `insert_below` and `top_of_exports`. The live slice, when it joins
the group, goes above the run of rasters directly above the Mag layer (the GPR exports), via the
existing `insert_above`. `plugin.py` `_add_exported_layer` / `_add_export_layer` take `mag=`; `_export_mag`
passes `mag=True`, so a mag export is inserted directly below the Mag layer. A GPR export still goes at the
Mag layer's index, so a shown slice stays above it (no re-anchor needed). With no Mag layer: bottom, as before.
Tests: test_plugin_mag_export.py (replaced `test_an_export_lands_above_the_mag_layer` with
`test_a_mag_export_lands_below_the_mag_layer_and_a_gpr_export_above_it`,
`test_a_slice_drawn_after_a_mag_export_is_above_it_and_above_the_mag_layer`,
`test_the_slice_stays_on_top_through_gpr_then_mag_exports`, `test_a_slice_joining_after_a_gpr_export_goes_above_it`);
test_plugin_slice_layer.py (`test_insert_below_places_directly_below_or_at_the_bottom`).
RED: 5 failed (4 order tests, insert_below ImportError). GREEN: 63 passed in those two files.
Guide Step 11 sentence updated.

## F3 (every-file fit check)
Changed: `mag_setup_dialog.py`: `_other_misfits` gathers each other file's `fit_problems` against its own grid
when the box is ticked; `_apply` asks once ("N file(s) do not fit their grids:" + "name: problem" lines, title
unchanged); single-file text unchanged; status gets "{n} other file(s) would not fit with this setup."; ticking
the box refreshes the status.
Test: `test_every_file_asks_about_each_file_that_does_not_fit` (status line, No changes neither, Yes changes both).
RED: failed on the status assertion before the fix. GREEN: 15 passed.

## F4 (guide)
Survey bullet lists Edit grid…, Edit lines…, Add magnetometer data…, Remove grid; one "Measure ... not
available" sentence kept (the closing one); slices row notes mag exports default to the site folder.

## F5 (export removal order)
`_export_mag`: spacings computed first; removal of the replaced layer moved to right before the write.
Test: `test_a_failed_write_after_replace_leaves_no_partial_file` (Replace Yes, write_mag_geotiff raises after
writing a partial file: message "Could not export the mag map: disk full", file gone).
RED: none; the test passed before too (behaviour already correct; it is the R4 regression guard). GREEN: passes.

## F6 (README)
Paragraph rewrapped at ~80 columns, text unchanged.

## Verification
- core + pure: 2174 passed, 11 skipped, 3 xfailed, 0 failed.
- QGIS: mag_export, slice_layer, mag_setup_dialog, slice_export, site_export, mag_dock, slices_dock: 455 passed.
- ruff check + format --check: clean. mypy: no issues in 69 files.

## Files changed
README.md; docs/guide/getting-started.md; packages/nsgeo-qgis/nsgeo_qgis/{plugin.py,slice_layer.py,ui/mag_setup_dialog.py};
tests: test_plugin_mag_export.py, test_plugin_slice_layer.py, test_plugin_mag_setup_dialog.py.

## Concerns
- A mag export restored by Undo-remove (`_restore`) goes through `_add_exported_layer` without `mag=`, so it lands above the Mag layer.
- `top_of_exports` treats any raster directly above the Mag layer as an export.
- F5 test had no RED (behaviour pre-existing).

## Follow-up: controller rulings
- Concern 1 fixed: `mag_export.is_mag_export(path)` reads `NSGEO_INSTRUMENT=mag` from the file; `_add_exported_layer`
  uses it, so every path (export, restore) places a mag export below the Mag layer. The `mag=` parameters were removed.
  Test: `test_a_restored_mag_export_goes_back_under_the_mag_layer` (RED by construction: `_restore_layers` never passed
  `mag=`, so it landed above; not run red separately). GREEN.
- Concern 2: one-line comment added in `top_of_exports`. Concern 3 accepted.
- Verification: QGIS touched files (+ slice_export_dialogs) 501 passed; core + pure see below; ruff clean; mypy clean.
