# Task 2 report: steps saved per grid, run by the mag engine

Implemented per brief. Core: Site.mag_stacks / mag_presets (+validate), project save/load of
`mag_steps` / `mag_presets` (schema stays 5), `_repair_steps(..., instrument="gpr")` leaving out
wrong-instrument steps with the brief's note text, `grid_map(..., readings=)` and
`MagFile.local_points(grid, readings=None)` (shape-checked).
QGIS: SiteSession mag step API (signal mag_steps_changed, mag_stack_for with cached live stack
re-attached on file/steps change, set/append/remove/move, apply_mag_steps_to, mag presets via
presets_changed, remove_grid drops entry), MagEngine.grid_map(steps, difference) with both in the
cache key, mosaic takes triples, MagDock._items triples + redraw on mag_steps_changed (stale-aware
when closed). GPR menus now ask grouped_steps("gpr") explicitly. mag_export needed no change: it
draws through dock.export_map -> engine.mosaic(items), so the export is cleaned. GPR preset
listeners read preset_names() only (unchanged). No new orphan-signal entry needed (MagDock connects it).
Also: `nsgeo.processing` public names used by session (plugin boundary test).

## Tests
RED (core): 4 failed before src changes. RED (QGIS): 8 failed before nsgeo_qgis changes.
GREEN: core+pure 2573 passed; QGIS session_mag, mag_dock, mag_export, processing_dock 138 passed; QGIS real_data 70 passed; ruff and mypy clean.
(triples) and added two engine tests (steps/difference cache key, empty stack == raw).

## Self-review / concerns
- set_mag_step_params merges the given params over the saved ones (partial dicts allowed).
- Setting a step to its current enabled state emits nothing (as GPR set_step_enabled).
- First RED for core was taken by reverting src via a patch, then re-applying.
