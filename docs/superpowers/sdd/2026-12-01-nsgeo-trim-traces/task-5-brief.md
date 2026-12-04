### Task 5: The profile draws trims

**Files:**
- Modify:
  - `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py`: `_render` expands the compacted result.
    Picks on trimmed traces are greyed, and a click on a trimmed column picks nothing.
  - `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_view.py`: `set_trimmed`, hatch, read-out.
  - `packages/nsgeo-core/src/nsgeo/render.py` or wherever `RadargramImage` lives: NaN-safe
    percentile; NaN pixels are transparent.
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_profile_trims.py` (new)

**Interfaces:**
- Consumes: `Radargram.expanded`, `Line.trims`.
- Produces: `ProfileView.set_trimmed(ranges: Sequence[tuple[int, int]]) -> None`. It paints
  `NO_DATA_HATCH` (`BDiagPattern`) over those trace columns at their drawn width, on tape and GPS
  lines alike, and drives the read-out text.

- [ ] **Step 1: Write the failing tests.**
  - `test_trimmed_columns_are_hatched_on_a_tape_line`: sample pixels in a trimmed column match the
    hatch colours, and pixels outside don't.
  - `test_trimmed_columns_are_hatched_on_a_gps_line`.
  - `test_readout_over_trimmed_traces`: exactly `(trimmed: traces 2–4)`, and `(trimmed: trace 7)`
    for a one-trace trim.
  - `test_display_gain_ignores_trimmed_traces`: the sentinel `1e9` in trimmed columns leaves the
    percentile limit unchanged.
  - `test_a_click_on_a_trimmed_column_picks_nothing` (pick mode on).
  - `test_a_pick_on_a_trimmed_trace_is_drawn_grey_and_comes_back_on_undo`: remove the trim, and the
    colour is back.
  - `test_every_trace_trimmed_shows_the_message`: `Every trace on this line is trimmed`.
  - `test_a_saved_velocity_fit_point_on_a_trimmed_trace_is_greyed_and_left_out_of_a_refit`: the
    fit's other points still draw. Undo restores it.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** `_render`:
  - `rg.expanded(line.n_traces)` when `rg.trace_index is not None`;
  - the distance check compares against `line.n_traces` after expansion;
  - `view.set_trimmed([(t.first, t.last) for t in line.trims])`.
- [ ] **Step 4: Run them and see them pass.** Also run `test_plugin_profile_view.py`,
  `test_plugin_profile_dock.py` and `test_plugin_profile_true_distance.py`.
- [ ] **Step 5: Commit.** `feat(trim): trimmed traces are hatched on the profile (#241)`

