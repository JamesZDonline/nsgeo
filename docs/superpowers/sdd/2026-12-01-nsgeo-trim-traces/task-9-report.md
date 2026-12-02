# Task 9 report: Survey badges and the map (#241)

## Implemented
- **Survey badges** (`ui/survey_dock.py`): `SurveyDock.follow_trim(profile_dock)`. While Trim traces is
  on, each line row shows `{n}` for undecided suggestions, or `{n} trimmed` in grey when it has trims and
  nothing undecided; nothing while off, and nothing for a line not yet measured. The badge is column 1 of
  the tree (column 0's text is untouched). Turning Trim on, or opening a line while on, requests the open
  line's grid's lines (open line first) so badges fill in in the background. Badges update in place on
  `suggestions_ready` and `trims_changed`, and are reapplied after a rebuild. The suggestion service is
  re-fetched each time (it is replaced after a site close).
- **Profile dock**: new `suggestions_ready(str)` signal, re-emitting the service's `ready` (before the
  working-line filter), so the Survey and the map need no handle on the service.
- **Map** (`layers.py`): two derived scratch (memory) layers, see below. `SiteLayers.follow_trim(dock)`.
- **Inventory bypass**: `refill_lines` uses `line.distance_along()`; `refill_rtk_gaps` uses the new
  `Line.end_runs()` (core, `model/survey.py`; GPS lines only, `TypeError` otherwise).
- **Plugin**: wires `survey_dock.follow_trim` and `layers.follow_trim` to the profile dock.

## Map approach and why
The `lines` layer is untouched: still one vertex per original trace, so `map_link` needed no change
(`test_map_vertex_index_is_still_the_trace_index`). Trimmed stretches are drawn by a separate layer,
`nsgeo trimmed traces`: one feature per trim, built from the line's own vertices `first..last`, dashed
(short 1/0.8 mm dash, dark grey, 0.6 mm wide, so it differs from the long thin dash the survey lines
already use). Suggestions are a second layer, `nsgeo trim suggestions`: a hollow orange circle at the
middle of each undecided suggestion on the open line, only while Trim is on.
Why memory layers and not new GeoPackage tables: a new table touches `TABLES`, `DERIVED`, `LEGEND_ORDER`,
table creation/migration and existing tests that assert the exact table set. Scratch layers (same
pattern as `scene3d`'s picks layer, `skipMemoryLayersCheck`) are derived from the trims, never saved to
the site file, read-only, not identifiable (so no MapLink effect), created only when they have features,
dropped on detach. Trimmed stretches refresh on `trims_changed` and on every `refresh()` (on or off, they
are data); circles on mode, `ready`, `line_opened` and `trims_changed`.

## Results
- New file: 9 tests pass (8 synthetic, 1 real-data on file 016 trace 355-421, asserting only trace numbers
  and counts: 67 vertices, line layer still has n vertices).
- Touched QGIS files plus `test_plugin_layers*`, `test_plugin_map_link*`, `test_plugin_survey_dock`,
  `test_plugin_trim_mode`, `test_plugin_trim_session`: 388 passed; `-m real_data` tier of the same: 8 passed.
- Core + pure tier: 2354 passed, 11 skipped, 3 xfailed. ruff check and format --check clean; mypy clean (60 files).

## TDD evidence
RED: before any implementation the new file gave `8 errors, 1 failed` (fixtures fail on missing
`follow_trim`). GREEN: `9 passed` after implementing. One more RED/GREEN cycle surfaced by the wider run:
the real-data test showed `trims_changed` hooked only in `follow_trim` (so a layers object with no dock
missed it); moved to the constructor.

## Files changed
`packages/nsgeo-core/src/nsgeo/model/survey.py`, `packages/nsgeo-qgis/nsgeo_qgis/{layers.py,plugin.py,
ui/profile_dock.py,ui/survey_dock.py}`, new `packages/nsgeo-qgis/tests/qgis/test_plugin_trim_map.py`.

## Existing tests edited
None. But the second tree column broke `test_opening_a_line_makes_it_the_selection_and_announces_it`
(a one-cell selection no longer counts as the row selected); fixed in code by adding the `Rows` flag to
`_SELECT_ONLY`, not by editing the test.

## Self-review
- Overlay creation is guarded (`_guarded`) so a drawing failure logs rather than breaks a signal slot.
- `refill_suggestions` may call `service.request`, which can emit `ready` synchronously; the slot then
  re-enters `refill_suggestions`, finds the list computed, and stops. No unbounded loop.
- A stale overlay (layer removed by hand) is rediscovered through `_overlay_alive`.
- Badge for a trimmed-only line with suggestions not yet computed stays blank rather than guess.

## Concerns
- The overlays are memory layers; QGIS saves them into a project file as empty scratch layers (the site's
  own tables are unaffected). Reopening a saved project shows them empty until the next refresh; they are
  not re-adopted, so a stale empty one could linger in a saved project. Same trade-off as scene3d's layer.
- The second tree column changes the survey tree's column layout (col 0 stretches, col 1 fits contents).
- The suggestion circle is at the stretch's midpoint, not an enclosing ring; easy to change if wanted.
- Known unrelated failure `test_plugin_cut_sections.py::...goes_away` was not run (not in scope).
