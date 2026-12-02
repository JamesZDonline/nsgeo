# Task 4 report: a GPS carry, drawn by itself; Gap over, left-out traces and the squeezed band go

Commit: 53439942 (code, tests, guide). This report is committed after it.

## Implemented

- `spacing.carry_windows(anchor_traces, anchor_xy, traces_per_metre, bridged)` and `CARRY_RATIO = 2.0`. A window is a carry when GPS distance minus wheel distance is at least `MIN_GAP_M` (0.5 m) and GPS is at least 2 x wheel. An RTK bridge or a line with `traces_per_metre <= 0` is never a carry.
- `TrackPlacement.positions` (via `_place_carries`): after the anchor interpolation, trace k in (i, j) sits at `anchor_i + (k - i) / tpm * unit(anchor_j - anchor_i)`. The remainder is empty, so it is one long `gap_steps` step.
- Removed: `TrackPlacement.gap_m`, `check_gap_m`, `gap_threshold`, `spacing.left_out`, the `gap_m` argument of `gap_steps` and `resample_even`, `Radargram.gap_m` and `from_profile(gap_m=)`, `kept_radargram(gap_m=)` and the gate's pass-through, `TraceAxis.gap_m`, `TraceAxis.left_out_between` and the left-out logic in `TraceAxis`, `TrackEdit.gap_m/gap_auto`, the Edit lines Gap over column (13 columns now), bulk row, `set_gap`, `automatic_gap`, `GAP_TIP`, `TAPE_SKIP`, the squeezed band, `_squeeze_note` and the `(gap; traces a-b left out)` read-out. `session.source_radargram` already had no `gap_m` (Task 2).
- Kept: `gap_steps` automatic factor, `squeezed` and `TraceAxis.squeezed()` (Task 6 may use them), `gap_after`, the `(gap)` read-out verbatim.
- Old files: `project.py` no longer reads or writes `gap_m` (unknown key ignored).
- `resample_even` keeps its internal rule that a trace between two gap steps is skipped (not exported as `left_out`); it now matters only for slips and trims.
- Guide: Gap over and squeezed text replaced by a carry paragraph that points to Trim traces; core README table updated.

## Carry windows (indices and metres only)

Anchor windows that are carries (i, j, GPS metres between the anchors; 60 traces/m):
- FILE__016: (354, 363) 2.09 m. One gap step, 362 -> 363, 1.95 m. Traces 354-362 sit 1/60 m apart.
- FILE__028: (841, 842) 1.54 m; (842, 856) 1.17 m; (1268, 1270) 1.53 m; (1271, 1276) 0.64 m. Gap steps 841 (1.54 m), 855 (0.96 m), 1269 (1.51 m), 1270 (0.22 m, over 10 usual steps and in the same run as 1269), 1275 (0.58 m).
- FILE__011 (extra): (652, 654) 0.68 m; gap step 653 only (0.66 m).

Counts: GPS lines with a gap 8 of 60 (unchanged); grid2 lines with a gap 3 -> 7 of 60 (carries are now gaps where before they were stretched). Squeezed stretches unchanged (016: 363-419; 028: from 856).

## Tests deleted or edited (with reasons)

New: `test_track.py`: `test_a_carry_window_is_placed_by_the_wheel`, `test_a_long_window_with_slip_is_not_a_carry`, `test_a_bridge_is_never_a_carry`, `test_a_wheelless_line_is_never_a_carry`, `test_a_window_under_the_minimum_excess_is_not_a_carry`. `test_spacing.py`: `test_carry_ratio_is_two`, `test_carry_windows_need_both_the_excess_and_the_ratio`. `test_spacing_real_files.py`: `test_file016_carry_places_its_traces_by_the_wheel`, `test_file028_both_carries`. `test_project.py::test_gap_m_in_an_old_file_is_ignored`. QGIS: `test_edit_lines_has_no_gap_over_column` (edit_lines_gps), `test_profile_has_no_squeezed_band` (profile_view, and a real-data one in profile_true_distance), `test_gap_readout_is_plain` (profile_view, and real-data in profile_true_distance), `test_a_gps_line_gets_a_trace_axis` keeps `(gap)`.

Deleted:
- `test_spacing.py`: `test_a_typed_gap_over_replaces_the_automatic_threshold`, `test_a_typed_gap_over_obeys_the_same_minimum`, `test_gap_over_must_be_finite_and_positive`, `test_the_placement_keeps_a_typed_gap_over` (typed Gap over and `gap_m` are gone); `test_traces_between_two_gap_steps_are_left_out`, `test_a_single_gap_step_leaves_both_its_traces_drawn`, `test_a_tiny_gap_over_leaves_out_everything_but_the_ends` (`left_out` is gone).
- `test_project.py::test_gap_over_round_trips_and_is_saved_only_when_typed` replaced by the old-file test.
- `test_pure_line_edit.py::test_a_track_edit_sets_gap_over_and_returns_to_automatic` (`TrackEdit.gap_m` gone).
- `test_pure_trace_axis.py`: `test_left_out_between_names_the_traces_a_gap_dropped`, `test_a_gap_with_nothing_left_out_names_nothing`, `test_two_gaps_each_name_their_own_traces`, `test_a_falling_distance_names_the_same_traces` (`left_out_between` gone).
- `test_plugin_edit_lines_gps.py`: `test_typing_gap_over_sets_it_and_clearing_returns_to_automatic`, `test_a_bad_gap_over_is_refused`, `test_a_tape_row_shows_a_dash_for_gap_over`, `test_bulk_set_and_automatic_act_on_gps_rows_and_skip_tape_rows`, `test_no_tape_note_when_only_gps_rows_are_selected_for_gap_over`, `test_gap_over_extremes_reach_the_profile`, `test_gap_over_survives_save_and_reopen`, `test_a_gps_line_with_no_usual_step_shows_auto_dash` (all Gap over column/row behaviour); `test_a_gps_row_shows_its_automatic_gap_over` replaced by `test_edit_lines_has_no_gap_over_column`.
- `test_plugin_profile_view.py`: `test_the_readout_over_a_gap_names_a_run_of_left_out_traces`, and the squeezed block (`_squeezed_view`, `_is_squeeze_colour`, `test_a_squeezed_stretch_is_marked_on_the_top_edge_at_least_8_px_wide`, `test_the_squeezed_band_follows_zoom`, `test_a_line_without_a_trace_axis_has_no_squeezed_band`, `test_the_readout_over_a_squeezed_stretch_says_so`, `test_the_squeeze_band_is_red_and_apart_from_the_pick_and_cursor_colours`): the band and its note are gone.
- `test_plugin_profile_dock.py::test_a_gap_over_change_reaches_an_open_profile`: replaced by `test_a_destagger_change_reaches_an_open_profile` (same R4 rebuild path).
- `test_plugin_session_gps_grids.py`: `test_a_gap_over_edit_reattaches_...` renamed to destagger and uses `travel_shift`.

Edited (reason in brackets):
- `test_spacing.py`: `test_the_threshold_is_strictly_longer...`, `..._falling_distance_has_the_same_gaps...`, `test_a_line_with_no_spacing_has_no_gaps`, `test_fewer_than_two_traces`, `test_a_lift_at_either_end...`, `test_left_out_traces_do_not_feed_the_resample` (now checks the two gap steps directly), `test_sample_back_...` (builds the drawn mask itself), `test_a_run_of_long_steps_under_half_a_metre_is_no_gap`, `test_a_run_of_exactly_half_a_metre_is_a_gap`, `test_a_falling_distance_gives_the_same_minimum_result`: dropped `gap_m=`, `left_out` and `gap_threshold` calls.
- `test_spacing_real_files.py`: `test_the_gps_surveys_lifts_are_gaps_and_their_slips_are_not` replaced by the two new carry tests (old gap steps 1267-1270 and left-out 355-362 / 1268-1270 are now different: gap steps are 362 and 841, 855, 1269, 1270, 1275, nothing left out); `test_a_stretch_under_half_a_metre_is_not_a_gap` FILE__011 gap steps `[651,652,653]` -> `[653]`, left-out assert removed; `test_the_grid2_lines_with_a_gap_count` 3 -> 7 (re-measured); `test_the_gps_lines_with_a_gap_count` stays 8.
- `test_gate.py`, `test_steps_migration.py`: no `gap_m` assertions.
- `test_pure_trace_axis.py::test_left_out_traces_are_not_drawn` -> `test_a_lone_trace_between_two_gaps_is_drawn`. `test_pure_view_transform.py`: `_axis_vt` has no `gap_m`.
- `test_plugin_edit_lines_gps.py`: spacing column tests follow Destagger; tape-row grey test covers Spacing only; imports.
- `test_plugin_profile_view.py`: `test_the_readout_over_a_gap_names_one_left_out_trace` -> `test_gap_readout_is_plain`; `test_a_pick_on_a_left_out_trace_is_still_drawn` -> `..._lone_trace_in_a_gap_is_drawn`; `_axis_view` has no `gap_m`.
- `test_plugin_profile_true_distance.py`: `test_file016s_lift_is_one_gap_in_its_profile` -> carry version (gap between 362 and 363, no trace zero-width); `test_file016_opens_with_one_squeezed_stretch...` -> `test_profile_has_no_squeezed_band`; `test_file011s_gap_readout_names_its_two_left_out_traces` -> `test_gap_readout_is_plain`.
- `test_plugin_profile_dock.py`: `_gps_with_a_gap` has no `gap_m`; axis test uses one line.
- `test_plugin_slices_engine.py`: docstring only.

## Results

- Core + pure, full: 2328 passed, 11 skipped, 3 xfailed, 1 failed (`test_public_api` README table: new names undocumented); fixed in the README, `test_public_api.py` 18 passed. No other failure.
- QGIS (edit_lines_gps, profile_true_distance, profile_view, profile_dock, session_gps_grids, slices_engine): 493 passed. `-m real_data` tier of the same files: 14 passed.
- `ruff check`, `ruff format --check`: clean. `mypy`: no issues in 59 files.

## TDD evidence

- RED (before implementing, core): `test_a_carry_window_is_placed_by_the_wheel` failed (traces stretched across the carry); `test_gap_m_in_an_old_file_is_ignored` failed (`gap_m` still an attribute, 0.25). The bridge, slip, wheelless and under-minimum tests passed at once: they pin behaviour that must not change.
- GREEN: `test_track.py`, `test_project.py`, `test_spacing.py`: 195 passed after the core change.
- The QGIS tests that assert absence (no column, no band) were written after the removal, so I did not see them red first. The real-file tests were measured against the new code first, then asserted.

## Files changed

Core: `geometry/spacing.py`, `geometry/track.py`, `geometry/__init__.py`, `model/gate.py`, `processing/base.py`, `processing/migration.py`, `project.py`, `README.md`. Plugin: `line_edit.py`, `session.py`, `ui/trace_axis.py`, `ui/profile_view.py`, `ui/profile_dock.py`, `ui/edit_lines_dialog.py`. Docs: `docs/guide/getting-started.md`. Tests: the files named above.

## Self-review

- Searched for `gap_m`, `left_out`, `check_gap_m`, `gap_threshold`, `SQUEEZE_`, `_squeeze_bands` outside site-export (unrelated "left out of the export" meaning): none left.
- Edit lines column constants are named, so the shift from 14 to 13 columns needed no index edits.
- The Even Spacing option does not undo the carry placement in `positions` (map line follows the wheel-placed traces); only the profile draws one column per trace.

## Concerns

- On FILE__028 the rule also treats (842, 856) as a carry (1.17 m of GPS for 14 traces), which puts 855 -> 856 at 0.96 m as a gap step. That is consistent with spin traces after the first carry; Task 5/6's repeat detection decides what to trim.
- A carry shorter than 0.5 m of excess, or one whose spin falls wholly inside the window, is stretched as today (spec "Not found").
- Grid2 lines with a gap rose 3 -> 7: more lines now show a hatched gap than under Plan A. Worth a look in the walkthrough.
- `TraceAxis.squeezed()` and `spacing.squeezed` are kept with no drawing caller until Task 6.
- Guide mentions Trim traces before that button exists (as the brief asked).
- Unrelated: `git status` still shows the pre-existing `progress.md` modification, which I left alone.

## Fix round 1: a lone trace between two gaps feeds the resample

Issue: `resample_even` still zeroed a trace with gap steps on both sides (FILE__028 trace 1270, an anchor), while the profile now draws it, so Migrate (F-K) at true spacing showed a blank column the profile drew as real.

What changed:
- `geometry/spacing.py::resample_even`: the skip is gone. Every trace feeds the grid and `sample_back`. I checked whether `gap_after` needs a skip: trimmed traces are already absent from the compacted record, and a kept trace alone between two forced joins should survive too, so nothing needs it. Stale "left-out" and "drawn" wording in the docstring fixed (and in `ui/view_transform.py` `paint_spans`).
- Tests: `test_left_out_traces_do_not_feed_the_resample` replaced by `test_a_lone_trace_between_two_gaps_survives_the_round_trip` (field of ones, round trip is 1 everywhere, trace 51 included). `test_sample_back_returns_each_trace_at_its_own_distance` now expects every trace back (it had masked the lone trace out). New real-data `test_file028_trace_1270_between_two_gaps_survives_the_resample` (gap steps 1269 and 1270, round trip at trace 1270 is 1).
- RED before the fix: those three tests failed. GREEN after.

Commands and output:
- `pytest test_spacing.py test_spacing_real_files.py test_gate.py` plus `-k "spacing or gate or migrat"` over core tests: 132 passed, 1 skipped (not in the real-file test; `test_spacing_real_files.py` alone: 7 passed, none skipped).
- QGIS `test_plugin_profile_true_distance.py`: 6 passed; with `-m real_data`: 6 passed.
- `ruff check` all passed, `ruff format` unchanged, `mypy` no issues in 59 files.
