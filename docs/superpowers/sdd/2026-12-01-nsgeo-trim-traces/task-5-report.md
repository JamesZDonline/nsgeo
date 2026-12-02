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
