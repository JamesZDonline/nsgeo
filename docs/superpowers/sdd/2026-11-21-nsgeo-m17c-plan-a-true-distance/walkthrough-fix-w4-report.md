# M17c walkthrough fix W4: report

Commits (branch nsgeo-m17c, not pushed):

1. `59f3f1f1` fix(m17c): a gap adds up to 0.5 m or more; shorter long-step runs are ordinary steps (#134)
2. `6f209bed` feat(m17c): squeezed stretches are marked on a GPS line's profile, with a read-out (#134)
3. Part 3 (Spacing switch) plus the guide and this report; hash in the final message.

## Part 1: the gap rule

- `MIN_GAP_M = 0.5` in `spacing.py`; `gap_steps` keeps a run of consecutive steps each longer than Gap over only when the run adds up to `>= 0.5 m` (with 1e-9 m of float slack: a 0.5 m step computed as 0.68 - 0.18 came out 0.49999999999999994 and was wrongly not a gap; two existing TraceAxis tests caught it). `left_out` unchanged on top of it. Exported from `nsgeo.geometry`, README row added, docstring and `GAP_TIP` updated verbatim.
- Own copies of the old rule: `resample_even` had one (`span > threshold` for the empty columns and the end-slope test). It now takes the gap flags from `gap_steps` (a pair of drawn neighbours is a gap pair when any gap step lies between them, which includes pairs across a left-out trace; falling distance handled by reversing). `TraceAxis` and the velocity-box tracer already went through `gap_steps` / `left_out`. `_needs_resample` in migration has no gap rule: it only asks whether steps are uneven. A line whose only long steps are sub-0.5 m runs is still resampled (chosen: unchanged; resampling at the usual step is correct for it, nothing is zeroed, tested via `resample_even`).
- Existing tests changed (synthetic geometry made 0.5 m or more, assertions unchanged in meaning), all in `packages/nsgeo-core/tests/test_spacing.py`: `test_a_step_over_six_usual_steps_is_a_gap` (gap step 0.5 -> 0.6), `test_the_threshold_is_strictly_longer_than_six_usual_steps` (usual step 0.02 -> 0.1 so the threshold is 0.6 m and the probes are 0.599 / 0.601), `test_a_typed_gap_over_replaces_the_automatic_threshold` (distances scaled by 10, typed values 0.05->0.5, 1.0->10.0), `test_a_tiny_gap_over_leaves_out_everything_but_the_ends` (steps 0.02 -> 0.2).
- `test_spacing_real_files.py`: the combined test is split. Real values under the new rule: FILE__011 gap steps exactly 651-653, left out 652 and 653; FILE__028 step 841 and 1267-1275 gaps, 1359 not; FILE__016 left out 355-362. GPS_LINES count with a gap is 8 (was 10 under the old rule). The grid2 count test is `== 9  # re-measure on the desktop`: UNVERIFIED. 9 is the old rule's value (19 - 10) and an upper bound; the new rule can only lower it, so this test may fail on the desktop and its number must be re-measured there.
- New synthetic tests for 0.49 / 0.50 / 0.6 m, two sub-0.5 runs apart, typed Gap over, falling distance, float slack, `resample_even`.

## Part 2: squeezed stretches

- Core: `SQUEEZE_FACTOR = 0.25`, `SQUEEZE_MIN_TRACES = 10`, `squeezed(distance)`, exported, README. Real data: FILE__011 none, FILE__016 one starting at 363 (57 traces), FILE__028 one starting at 856.
- `TraceAxis.squeezed()` returns `(first, last, lo, hi, n_traces, length_m)`.
- `ProfileView`: a green band (`SQUEEZE_COLOUR`, 5 px tall) along the top edge, at least `SQUEEZE_MIN_PX = 8` wide centred on the stretch, through `x_of_walk`, so zoom, pan and mirroring follow. Painted only with a trace axis. Read-out gains ` · squeezed: {n} traces in {cm:.0f} cm` over the stretch's drawn columns or the band rect; gap read-out unchanged.
- Tests: pure TraceAxis tests; QGIS band pixels, width, zoom, none without an axis, read-out; real-data FILE__016 opens with one stretch and a painted band. Mirrored view is not separately tested (relies on `x_of_walk`).
- Slip: `squeezed` and its constants were added to `__all__` in the wrong order and `test_public_api` failed after commit 2; fixed in commit 3.

## Part 3: Spacing switch

- `TrackPlacement.even` (default False), saved as `"even": true` only when True, read with default False; round-trip test in `test_project.py`.
- Even: `_trace_axis_for` returns None; `source_radargram` passes no `trace_x_m`; the velocity-box tracer leaves nothing out. `TrackEdit.even` (None unchanged), applied in `placed`, compared in `changes`. `apply_edits` re-attaches GPS sources when `even` changes.
- Slices: `placements_changed` compares whole placements (`old != new`), so an `even` change would have re-prepared slices needlessly (a Gap over change still does, as before). I made `SlicesEngine._without_label` also reset `even` for GPS placements, so a Spacing change does not re-prepare.
- Edit lines: **Spacing** column after Gap over with a combo (True distance / Even) on GPS rows; tape rows show `—` with `SPACING_TIP`, no widget. Header tooltip `SPACING_TIP` verbatim. Even rows grey the Gap over cell, not editable, value kept. Changed combo is highlighted like Grid. Bulk **Spacing** row with **True distance** and **Even** buttons, `gps_only`, status `SPACING_SKIP` ("Left {n} tape line(s) alone: Spacing applies to GPS lines only."). `_apply` got a `skip_note` argument. `COL_SPACING` shifts Grid and later columns by one; tests use the constants, none changed.
- Tests in `test_plugin_edit_lines_gps.py`: column and tooltips, tape row, pick Even and save, bulk buttons and tape skip, Even reaches the profile (no trace axis) and migration (`source.trace_x_m is None`) and back, save and reopen.
- Guide: `docs/guide/getting-started.md` Edit lines section states the 0.5 m minimum, the squeezed marker and read-out, the Spacing column and bulk row.

## Results

- Core + pure after part 3 (full run, before the `__all__` fix): 2204 passed, 14 skipped, 3 xfailed, 11 failed, 9 errors. Against the baseline list, the only differences: the old combined `test_spacing_real_files` test (grid2-broken, baseline) is replaced by `test_the_grid2_lines_with_a_gap_count` (same grid2 cause), and `test_public_api[geometry]` failed from the ordering slip, then passed after the fix (re-run alone, 17 passed). All other failures are the 19 baseline grid2 failures.
- QGIS: the whole tier was started but did not finish in reasonable time on this loaded machine (other sessions' QGIS runs), so I ran the 20 QGIS files covering edit lines, profile, session, slices and GPS: 1310 passed, 3 failed, all grid2 (`test_real_grid2_lines_list_and_average_their_fits`, `test_the_second_surveys_dropout_is_drawn`, `test_real_grid2_slice_depth_follows_the_grid_with_an_override_on_the_first_line`: missing grid2 files). Real-data tier (`-m real_data`) on the four files touched: 6 passed. Files outside those 20 were not run after part 3 beyond one earlier run.
- `test_plugin_cut_sections.py::test_an_open_cut_shows_the_message_when_its_engine_goes_away` fails here, also on a clean checkout of `6fea2030` (verified in a temporary detached worktree, since removed): pre-existing, not a regression.
- ruff check and format: clean. mypy: no issues in 57 source files.

## Concerns

- The grid2 count (9) is unverified and probably wrong; re-measure on the desktop.
- Commit 1 and 2 were committed before a full run; commit 2 left `test_public_api` red until commit 3.
- `progress.md` in this folder had an uncommitted change before I started; I did not commit it.

## Fix round 1

- **I1 (ruling R15):** `SliceEngine._without_label` no longer resets `even`, so a Spacing change re-prepares slices exactly as a Gap over change does (no special-casing on migrate_fk). This reverses my part 3 choice; the brief was wrong there, because slices read each line through `source_radargram`, which depends on `even`. Test `test_a_spacing_only_edit_to_a_gps_line_re_prepares` in `test_plugin_slices_engine.py` (fails with the old override, passes now).
- **I2:** Spacing combos are no longer created once per row at start. `_render` makes one on each GPS row (`_new_spacing_combo`) and removes it from a tape row, so rows moved with the arrows carry their combo with them; a pick reads `self._order[row]` at pick time. Test `test_spacing_boxes_follow_their_rows_when_a_row_moves` (the `mixed` fixture, moving G1 up then to the bottom, setting Spacing on the moved row, checking the tape rows have no box).
- **M4:** `resample_even` raises `ValueError("a line whose distance turns back cannot be put on an even grid")` for a distance that turns back (a falling line is fine). Test `test_resample_even_refuses_a_distance_that_turns_back`.
- **M5:** `test_a_velocity_box_on_an_even_line_traces_every_trace` in `test_plugin_profile_dock.py` (all 200 traces reach the tracer, none left out, across a lift).
- **Kept, by ruling:** M3 (bulk Gap over still sets Even rows; the value applies when the line goes back to True distance); M6 (grid2 count stays parked for the desktop, still unverified); M7 (history and the Co-Authored-By line unchanged).
- **Results:** core + pure full run: 2206 passed, 14 skipped, 3 xfailed, 10 failed, 9 errors; the only difference from the baseline list is the grid2 count test replacing the old combined test (both grid2 data). Core spacing/project/public_api/migration files: 219 passed, 2 skipped. QGIS files touched: edit_lines_gps + edit_lines_dialog 93 passed; slices_engine + profile_dock 283 passed. ruff check and format clean; mypy clean (57 files). No whole-tier QGIS run; no test process of mine left running.
