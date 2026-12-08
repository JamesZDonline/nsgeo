# Task 5 report: the profile draws trims (#241)

## Implemented
- `profile_dock._render`: `_shown_radargram` stays COMPACTED. A copy, `rg.expanded(line.n_traces)`, becomes the image and sets the axes. The distance check compares the expanded width with `line.n_traces`. `view.set_trimmed([(t.first, t.last) ...])` follows the axes.
- A line with every trace trimmed (`_every_trace_trimmed`) takes the picture down and shows `Every trace on this line is trimmed`; it never reaches `current_radargram`.
- `ProfileView.set_trimmed` (runs merged and sorted), `trimmed_run(trace)`, and `_paint_trimmed`: `NO_DATA_HATCH` / `BDiagPattern` at each run's drawn width. Tape lines use `x_of_trace`; GPS lines use `axis.drawn()` edges. The read-out says `{m} m along (trimmed: traces a–b)`, or `(trimmed: trace a)` for a one-trace run. A click on a trimmed column (Pick mode or Shift) picks nothing. A pick on a trimmed trace is drawn in the new `TRIMMED_COLOUR` grey and is not deleted, so removing the trim brings the red back.
- Saved velocity fits: the view draws each saved fit's clicked points (`set_saved_velocity_points`; grey on a trimmed trace). The dock passes the trimmed trace set to core `fit_at_zero(..., left_out)` and `refit(..., left_out)`, which leave those points out. A fit with a trimmed point is refitted even at its own zero. Undo returns the stored fit.
- `RadargramImage`: a column with no finite sample is transparent (RGBA); a stray NaN in a live column keeps the neutral grey. `PercentileClip` already excluded non-finite values, so no core `render.py` change was needed.

## TDD
- RED (source files at HEAD, new tests in place): 9 failed, 1 passed (the display-gain test; the gate already drops the sentinel).
- GREEN: `test_plugin_profile_trims.py`, 10 passed.
- First full run showed 3 failures, all mine. `_saved_fit_points` needed an `is_open` guard (it broke `test_refresh_velocity_returns_silently_once_the_site_is_closed`), and a bad sed left a typo in the new test. Both fixed.

## Results
- QGIS: dock 192 passed (real_data 6); trims + view + true_distance + velocity_fit + velocity_dialog + trim_products, 350 passed. `-m real_data` on trims, view and true_distance: 7 passed. Dock file: 192 passed; its `-m real_data` tier: 6 passed.
- Core + pure: 2330 passed, 11 skipped, 3 xfailed.
- `test_a_velocity_box_on_a_trimmed_line_traces_kept_columns_by_original_number` passes.
- ruff check and format clean; mypy clean.

## Files
- `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py`, `ui/profile_view.py`, `render/qimage.py`
- `packages/nsgeo-core/src/nsgeo/velocity_fit.py`
- `packages/nsgeo-qgis/tests/qgis/test_plugin_profile_trims.py` (new)
- No existing test edited.

## Self-review
- `_shown_radargram` is never expanded. Preview lines use `line_for_key(self._key)`.
- Working (unsaved) velocity points are not greyed or excluded; only saved fits. The brief names saved fits only.
- Decimation over 8192 columns block-means NaN, so a block touching a trimmed trace goes transparent; unreachable with real lines (606–666 traces).

## Concerns
- Nothing yet re-renders when trims change (Task 8's Trim mode must call `dock._render()` after re-attaching the source). The tests do this by hand: `session.set_profiles(...)` then `dock._render()`.
- `set_profiles` on an all-trimmed line attaches an empty compacted source without raising; the dock never reads it.
- The read-out prefix `{m} m along` is my choice; the brief fixes only the parenthesised text.

## Fix round 1

### What changed
1. Stale trims: `ProfileView.set_axes` now resets `_trimmed`. `_take_down_picture` (and so `_show_all_trimmed`, loading and refused lines) sets that line's trims. `_set_cut_chrome(True)` sets `[]`, and the cut message path goes through `view.clear()`. On an all-trimmed line every click picks nothing and every pick is grey. `session.add_pick` refuses a trimmed trace (`ValueError`).
2. Saved-fit points: new `Line.trimmed_traces()` is the one helper. Every `fit_at_zero` caller passes it: `velocity_dialog.fits_at_line_zero`, `_fit_t0_at_line_zero`, `_saved_fit_now`, `_stored_twin_record` (so `_saved_record` and Apply to line), and the profile's saved curves. The dock's private `_trimmed_traces` is gone.
3. A Velocity-mode click on a trimmed column adds no working point (the view refuses it; the dock also guards).
4. Lines without trims look as before: a saved fit's clicked point is drawn only when it is on a trimmed trace (grey). The test is adjusted.

### Tests
- New in `test_plugin_profile_trims.py`: an all-trimmed click and grey picks; a loading line after a trimmed one; the session refusing a trimmed pick; a Velocity click on a trimmed column; the dialog's applied fit equal to the trimmed refit (the stored v is wrong on purpose, so it must be refitted). New in `test_plugin_profile_cut.py`: a cut after a trimmed line has no hatch and no `(trimmed:` read-out. The saved-fit test now also asserts that an untrimmed point has no dot.
- RED (sources at the previous commit): the all-trimmed click, loading-line, session-refusal, Velocity-click and cut tests failed (5 failed, 32 passed). The dialog test was tightened afterwards, to make the stored velocity differ, and passed in GREEN only.
- Commands, from the worktree root. Run 1 is the first group below and run 2 the second; each lists its files, then the result.
  - `qgis_tests.sh` on trims, dock, view, velocity_dialog, velocity_fit, trim_products, true_distance and `test_plugin_cut*.py`, with `-q -p no:cacheprovider`: `1 failed, 643 passed in 398.30s`. The one failure is the known `test_an_open_cut_shows_the_message_when_its_engine_goes_away`.
  - The same files with `-m real_data`: `14 passed, 630 deselected`.
  - Core and pure (`nsgeo-core/tests` + `nsgeo-qgis/tests/pure`): `2330 passed, 11 skipped, 3 xfailed`.
  - `ruff check .`: all checks passed. `ruff format --check`: clean. `mypy`: no issues found in 59 source files.
