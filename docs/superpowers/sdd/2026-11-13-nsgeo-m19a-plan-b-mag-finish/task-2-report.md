# Task 2 report: Change setup…

Status: DONE. Commit: see `git log` (feat(mag): change a mag file's setup after import, one file or every file (M19a)), pushed to origin nsgeo-m19-mag.

## Implemented
- `ui/mag_setup_form.py`: `MagSetupForm(title)` (widgets + picture moved from `MagImportDialog`; `changed` signal, `setup()`, `set_setup()` emitting nothing).
- `MagImportDialog` uses `self.setup_form`; `setup()`/`set_setup()` are thin delegates; title unchanged.
- `session.change_mag_setup(grid_id, setup, *, every_file=False)`: `dataclasses.replace(mag, setup=setup)`, keeps scales/shifts, one `mag_changed` + dirty only when something changed, `every_file` also `remember_mag_setup`, KeyError for a grid with no file.
- `ui/mag_setup_dialog.py`: `MagSetupDialog` (Copy strings, live status = missing_summary then fit_problems, fit prompt, site-replaced check, `changed_grids`, plus `every_file` so the plugin can word its message).
- `MagDock`: `Change setup…` button on the File row (disabled with no file), `setup_requested(str)`.
- `SurveyDock`: file row menu `Edit lines…`, `Change setup…`, `Remove file from site`; `mag_setup_requested(str)`.
- `Plugin.open_mag_setup_dialog` (guarded, modal `exec`, posts the Copy's messages), both signals wired.
- Guide Step 11: paragraph on Change setup… and the every-file checkbox; the Survey panel bullet now lists the file row's three entries.
- `test_no_orphan_signals.py`: SHADOWED `changed` pinned 2/2 -> 3/4 (MagSetupForm.changed, connected by both users).

## Tests
- New `test_plugin_mag_setup_dialog.py` (14 tests, incl. extras: unchanged setup is a no-op, KeyError, single mag_changed for every file, cancel says nothing, Survey-panel route), plus one each in test_plugin_mag_dock.py and test_plugin_survey_dock.py (menu test updated).
- Import dialog tests: widget paths only (`dialog.setup_form.*`).
- GREEN: qgis files (setup dialog, import dialog, mag dock, survey dock, edit_lines_mag, session_mag, add_data_dialog, panels_menu): 280 passed. Pure qgis tier: 421 passed, 4 skipped. ruff check/format and mypy clean. Core tier untouched (core+pure full run was started in background; not relied on).

## TDD evidence
RED (first run, before any production code):
`pytest .../test_plugin_mag_setup_dialog.py ...` -> collection error `ModuleNotFoundError: No module named 'nsgeo_qgis.ui.mag_setup_dialog'` (module absent, expected).
`pytest test_plugin_mag_dock.py test_plugin_survey_dock.py -k "setup or offers_mag_data"` -> 3 failed: `'MagDock' object has no attribute 'setup_requested'`; menu list lacked `Change setup…`; `'SurveyDock' object has no attribute 'mag_setup_requested'` (features absent, expected).
Form move was a refactor under existing tests: import dialog file 27 passed after path-only edits.
GREEN: commands above.

## Self-review / concerns
- A tooltip on the Change setup… button is mine (not in Copy); harmless.
- The guard test caught a real need: the orphan-signal pin had to change (done, explained in a comment).
- Plugin message names the file by looking it up after apply (uses the grid's file).
