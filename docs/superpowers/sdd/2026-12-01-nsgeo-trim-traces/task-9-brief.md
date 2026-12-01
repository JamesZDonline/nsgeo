### Task 9: Survey badges and the map

**Files:**
- Modify:
  - `packages/nsgeo-qgis/nsgeo_qgis/ui/survey_dock.py`: badges while trim mode is on.
  - `packages/nsgeo-qgis/nsgeo_qgis/layers.py`: the line layer is dashed over trims; a suggestion
    layer, or symbols, circles the open line's suggestions while on. Route `refill_lines`' and
    `refill_rtk_gaps`' `distance_along`/`end_runs` calls through `Line` (the inventory's bypass).
  - `packages/nsgeo-qgis/nsgeo_qgis/map_link.py`, only if vertex indexing changes. It must not: the
    line layer keeps one vertex per original trace.
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_trim_map.py`

**Interfaces:**
- Consumes: `trim_mode_changed`, `SuggestionService.ready`, `trims_changed`.

- [ ] **Step 1: Write the failing tests.**
  - `test_badges_count_undecided_while_on_and_vanish_when_off`.
  - `test_badge_reads_n_trimmed_when_all_decided`.
  - `test_badges_fill_in_for_the_grid_in_the_background`.
  - `test_trimmed_stretch_is_dashed_on_the_map`: the layer has a feature or part for 355–421 with
    the dashed style.
  - `test_suggestions_circled_only_while_on`.
  - `test_map_vertex_index_is_still_the_trace_index`: clicking the map at trace 600 sets the cursor
    to 600.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them and see them pass.** Also run `test_plugin_layers*.py`,
  `test_plugin_map_link*.py` and `test_plugin_survey_dock.py`.
- [ ] **Step 5: Commit.** `feat(trim): Survey badges and trims on the map (#241)`

