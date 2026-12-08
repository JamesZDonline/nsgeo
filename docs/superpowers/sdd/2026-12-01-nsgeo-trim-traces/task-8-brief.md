### Task 8: Trim traces on the profile

**Files:**
- Modify:
  - `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py`: the button, the strip, one column per trace
    while on.
  - `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_view.py`: outlines, chips, handles, drag gestures, the
    read-out suffix.
  - `packages/nsgeo-qgis/nsgeo_qgis/plugin.py`: exclusivity with Pick and Velocity.
- Create: `packages/nsgeo-qgis/nsgeo_qgis/ui/trim_strip.py` (the strip widget, after the velocity
  strip)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_trim_mode.py`

**Interfaces:**
- Consumes: Task 7's session methods and `SuggestionService`; Task 5's `set_trimmed`.
- Produces:
  - `ProfileDock.trim_button` (checkable; enabled when a line, not a cut, is open);
  - `ProfileDock.trim_mode_changed(bool)` signal;
  - `ProfileView.set_trim_rows(rows: Sequence[TrimRow], selected: int | None)`, where
    `TrimRow(first, last, state)` and `state` is one of `suggested`, `trimmed` or `kept`;
  - signals `trim_dragged(first: int, last: int)` and
    `trim_edge_moved(index: int, first: int, last: int)`.

- [ ] **Step 1: Write the failing tests.**
  - `test_trim_traces_turns_pick_and_velocity_off`, and the reverse.
  - `test_a_gps_line_is_one_column_per_trace_while_on`:
    - while on, the axis has no `TraceAxis`;
    - after, it is restored;
    - `source_radargram(...).trace_x_m` is unchanged throughout. This is drawing only (D5).
  - `test_outlines_show_only_while_on`.
  - `test_strip_rows_and_copy`: the title, row states, buttons and foot text, verbatim; the count is
    `1 to check`, then `all decided`.
  - `test_trim_button_trims_and_undo_restores`.
  - `test_keep_moves_the_row_to_kept`.
  - `test_drag_on_clean_profile_trims_as_yours` (`Trimmed · Yours`).
  - `test_edge_drag_snaps_to_whole_traces_and_stops_at_a_neighbour`.
  - `test_selecting_a_row_scrolls_the_profile_to_it`.
  - `test_readout_suffix_over_a_suggestion`.
  - `test_time_cutoff_line_still_drags_while_trimming`.
  - `test_button_disabled_on_a_cut`.
  - `real_data`: `test_file016_suggestion_appears_and_trims`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
  - The strip sits where the velocity strip sits. The two never show together.
  - Outlines are dashed orange `#e08a00`, solid when selected, with 8 px handles. They are at least
    8 px wide on screen, as Plan A's band was.
- [ ] **Step 4: Run them and see them pass.** Also run `test_plugin_profile_dock.py`,
  `test_plugin_profile_view.py` and `test_plugin_velocity*.py`.
- [ ] **Step 5: Commit.** `feat(trim): Trim traces on the profile: suggestions, the strip, drags (#241)`

