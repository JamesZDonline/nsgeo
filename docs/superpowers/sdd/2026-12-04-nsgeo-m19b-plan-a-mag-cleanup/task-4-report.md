# Task 4 report: Difference on the mag map (commit b67e054e, pushed)

Implemented: MagDock.set_difference(grid_id, index) (+ follow_difference(index) slot for the page signal), `_difference` state (never remembered, `_remember()` untouched), `_compute_difference` draws the grid alone via engine.mosaic(difference=), status per brief (+ " The step is off."), grey ramp (DEFAULT_PALETTE) centred on 0 (MagMosaic.zero_centred). Difference off on processing_target_changed, site_closed, mag_steps_changed (dock) and the plugin unticks the page's diff_button on those three so page and map agree; set_difference(None,-1) is a no-op when already off.
R2 choice: extended MagEngine.mosaic with optional `difference: int | None`.
Plugin: page.difference_toggled -> mag_dock.follow_difference; orphan-signal pin raised to connects 2 with comment.
Tests (5 new in test_plugin_mag_steps_page.py): the 3 brief tests, plus ends-on-switch/close/steps test and a plugin-wired untick test. RED: AttributeError follow_difference / _difference (3 errors, 2 failed). GREEN: steps_page + mag_dock + mag_export 59 passed; pure 547 passed 4 skipped; ruff check/format clean; mypy clean.
Concerns: none significant. Difference draws even when the Mag panel is closed (closed_ok), as the user asked it from the Processing panel.

## Fix round 1
1. Own colours: draw_mag_layer now passes own=dock.own_colours_on() and not shown.zero_centred (own_style None for a difference). Test test_difference_is_grey_and_leaves_the_own_colours_alone: RED with the guard removed (layer still shows own colours), GREEN with it; session.slice_colours("mag") unchanged, own colours back after Difference off.
2. R4: the dock records the differenced grid's step names when Difference turns on (`_difference_names`); on mag_steps_changed(grid_id) it ignores other grids, turns Difference off when the names list differs (add/remove/move), and otherwise redraws and stays on (edit/toggle). Plugin's _untick_mag_difference unticks the page only when `mag_dock.difference_on()` is False (dock is connected first), so page and map agree. Limitation: swapping two same-named steps is not detected as a move.
Tests added: edit/toggle keeps on + redraws; add/move/remove ends and unticks; Apply to mag grids leaves it on.
Command: qgis_tests.sh test_plugin_mag_steps_page/mag_dock/mag_export -> 63 passed; pure 547 passed 4 skipped; ruff check/format clean (mypy covers mag_engine only, untouched this round).
