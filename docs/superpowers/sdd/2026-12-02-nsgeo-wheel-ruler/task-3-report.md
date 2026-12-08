# Task 3 report: Saved fits measured with the axis

Status: DONE_WITH_CONCERNS. Commit `030a95fe` (on BASE `d807567a`).

## Implemented

`packages/nsgeo-core/src/nsgeo/velocity_fit.py`
- `CROSSES_CARRY_FIT = "crosses a carry, so it cannot be measured"`, added to `__all__`.
- `refit(fit, distance_m, zero_ns, left_out=(), carries=None)`: the points left after `left_out` are
  clamped to the line, as before. When `carries` is given and any flag between the lowest and highest
  of those clamped traces is set (`carries[min:max].any()`, the same slice rule as
  `MeasuringAxis.crosses_carry`), it raises `ValueError(CROSSES_CARRY_FIT)` before fitting. The
  "no points" error still comes first.
- `fit_at_zero(..., carries=None)` **always** refits. The identity shortcut is gone. It passes
  `carries` through to `refit`. Remeasured values are not saved back. The docstring says why.

`packages/nsgeo-core/README.md`: the `refit` and `fit_at_zero` rows are updated, and a new
`CROSSES_CARRY_FIT` row is added. The public-API test requires every `__all__` name in the table.

## Tests (`packages/nsgeo-core/tests/test_velocity_fit.py`)

Note: the brief names `test_fit.py`, but that file tests the grid corner fit. The velocity-fit tests
live in `test_velocity_fit.py`, so the new tests went there.

New:
- `test_a_saved_gps_fit_reads_the_wheel_velocity`: a fit is made on a GPS distance of 0.4 × wheel, so
  stored v ≈ 0.04 (checked). `fit_at_zero` on the wheel gives v within 1% of 0.1.
- `test_a_tape_fit_is_unchanged`: `v_m_ns` and `t0_ns` match to 1e-9, `apex_trace` is exactly the
  same, and `zero_ns` is unchanged (zero −0.5).
- `test_a_saved_fit_across_a_carry_cannot_be_measured`: a carry between traces 99 and 100 makes
  `fit_at_zero` and `refit` raise `ValueError` matching "crosses a carry".
- `test_the_carry_refusal_is_the_shared_copy`: pins the exact constant and checks that the message
  equals it.
- `test_a_carry_beside_the_fit_or_only_past_its_left_out_points_is_no_bar`: three cases that all
  still fit. A carry past the last click. A carry between the last two clicks, where the last click
  is in `left_out`. `carries=None`.
- `test_a_click_past_the_line_end_counts_as_the_end_trace_for_a_carry`: clamping. Clicks past the end
  of a shortened line clamp to its last trace, and a carry on the last step is caught.

Changed: `test_fit_at_zero_returns_the_stored_fit_when_the_zero_is_unchanged` is renamed
`test_fit_at_zero_at_its_own_zero_gives_its_numbers_and_at_a_moved_zero_refits`. The `is stored`
assertion becomes a value comparison (v and t0 to rel 1e-12, the same points). The moved-zero half is
kept as it was.

### TDD evidence

RED, before the implementation:
`PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv/bin/python -m pytest packages/nsgeo-core/tests/test_project.py packages/nsgeo-core/tests/test_velocity_fit.py -q -p no:cacheprovider -p no:xonsh`
```
E       assert 0.0399999999999999 == 0.1 ± 0.001          (saved_gps: the shortcut returned the GPS fit)
E           TypeError: fit_at_zero() got an unexpected keyword argument 'carries'
E       ImportError: cannot import name 'CROSSES_CARRY_FIT' from 'nsgeo.velocity_fit'
E           TypeError: refit() got an unexpected keyword argument 'carries'
5 failed, 161 passed
```
`test_a_tape_fit_is_unchanged` already passed before the change, because the shortcut returned the
fit itself. It pins that the new always-refit path keeps those numbers.

(`test_project.py` is listed first because `import nsgeo.velocity_fit` on its own fails on this
branch. See Concern 2.)

GREEN, same command: `166 passed`.

Full verification:
- Core + pure: `2407 passed, 11 skipped, 3 xfailed`
- `ruff check` reported `All checks passed!` and `ruff format --check` reported `343 files already
  formatted`.
- mypy: `Success: no issues found in 60 source files`

QGIS, test files covering the callers of `fit_at_zero` and `refit`:
- `test_plugin_velocity_fit.py`, `test_plugin_velocity_box.py`, `test_plugin_profile_trims.py`: all
  pass.
- `test_plugin_velocity_shortcut.py` and `test_plugin_profile_dock.py -k "fit or velocity or saved or
  curve"`: `51 passed`.
- `test_plugin_velocity_dialog.py` and `test_plugin_grid_velocity_dialog.py`: **36 failed** (23 and
  13). See Concern 1.

## Self-review

- The carry check uses the remaining points' clamped min and max traces, which matches
  `MeasuringAxis.crosses_carry`. The core takes the raw flags, so it stays independent of the line
  model.
- The tape round trip holds because a stored fit was made by the same `fit_hyperbola(x, t, x[0])`
  call that `refit` uses. The plugin's Save stores `apex_trace` as
  `round(metres_to_trace(distance, apex_x_m))`, and `fit_at_zero` uses `argmin |distance − apex|`.
  These agree on a monotonic distance.
- Fits saved by the tracer (`hyperbola_trace`, which fits edges with its own apex guess) are now
  refitted from their stored points with `x[0]` as the guess. A tape-line tracer fit could therefore
  show slightly different numbers than were saved. The spec accepts this ("always refitting"), but it
  is a visible change.
- No privacy issues: the tests are synthetic, with metres and trace indices only.

## Concerns

1. **36 QGIS dialog tests fail. The cause is the intended contract change: their fixtures encode the
   shortcut.** Both files build saved fits with `_stored(t0, v, sigma, ...)`. These are hand-made
   `StoredFit`s whose points are fake (`(apex+i, t0+i)`, a straight line), and they never fit to the
   stored `(t0, v, sigma)`. Before this change the dialog showed the stored numbers, because the zero
   was the fit's own. Now it shows what the points measure: for example, row `7.7 0.0307 ± 0.0001`
   instead of t0 18.0, and an applied v of 0.0208 instead of 0.12. Fits then disagree, become
   unusable, or show "now gives … (time zero changed)" notes.

   I did not rewrite these fixtures. Task 5 owns both files. A faithful fix means making `_stored`
   build real hyperbola points on the test line's distance that refit to the intended t0, v, sigma
   and rms. Several tests depend on exact sigma gaps (the one-sigma, 2.5-sigma and zero-sigma cases),
   so many expected values would need re-deriving. The two files' fit-generating helpers near lines
   759 and 805 of the grid test already do this the right way.

   Recommendation: Task 5 rebuilds `_stored` in both files before its own RED step, or the controller
   rules otherwise.

   Failing tests:
   - `test_plugin_velocity_dialog.py`:
     - `test_the_dialog_lists_every_saved_fit_for_the_line`
     - `test_selecting_a_fit_and_accepting_applies_its_velocity`
     - `test_retyping_the_selected_fits_own_velocity_keeps_the_fit_as_the_source`
     - `test_applying_a_fit_stores_its_exact_velocity_not_the_spin_boxs_rounding`
     - `test_the_walkthrough_pair_one_sigma_apart_is_not_flagged`
     - `test_a_gap_of_about_two_and_a_half_sigma_is_not_flagged_which_a_summed_sigma_would_flag`
     - `test_unequal_sigmas_a_gap_inside_twice_the_quadrature_sum_is_not_flagged`
     - `test_flagging_is_per_pair_so_the_fit_that_agrees_with_both_neighbours_is_not_flagged`
     - `test_each_saved_fit_reaches_the_view_as_a_curve_separate_from_the_working_fit`
     - `test_delete_asks_which_fit_then_removes_it_from_the_line_and_the_list`
     - `test_after_a_delete_the_spin_box_shows_the_lines_own_velocity_again`
     - `test_the_fit_selected_in_the_dialog_is_lit_on_the_profile_until_it_closes`
     - `test_the_fit_behind_the_velocity_is_lit_as_the_dialog_opens`
     - `test_ticking_and_unticking_through_the_table_updates_the_average`
     - `test_a_real_click_in_a_tick_cell_off_the_box_does_not_pick`
     - `test_the_average_reads_weighted_mean_count_and_depth_range`
     - `test_a_partly_ticked_table_shows_the_all_box_partly_checked`
     - `test_disagreeing_ticked_fits_show_the_warning_and_agreeing_ones_do_not`
     - `test_a_zero_sigma_fit_ticked_shows_why_and_disables_use_average`
     - `test_use_average_then_apply_records_the_ticked_fits_unrounded`
     - `test_use_average_with_one_tick_records_a_fit`
     - `test_a_picked_row_then_apply_records_that_fit`
     - `test_a_record_with_every_member_unchanged_has_no_change_lines`
   - `test_plugin_grid_velocity_dialog.py`:
     - `test_grid_dialog_lists_every_fit_on_the_grids_lines_only`
     - `test_grid_dialog_sorts_by_a_clicked_column_and_keeps_ticks_and_selection`
     - `test_grid_dialog_lights_the_picked_fits_curve_when_its_line_is_open`
     - `test_grid_dialog_deletes_the_fit_of_the_row_picked_not_another_lines_fit_1`
     - `test_grid_dialog_flags_disagreement_across_lines`
     - `test_grid_dialog_apply_of_an_average_sets_grid_velocity_and_record_not_line_overrides`
     - `test_grid_dialog_a_picked_row_records_that_lines_fit`
     - `test_grid_dialog_a_real_click_in_a_tick_cell_off_the_box_does_not_pick`
     - `test_grid_dialog_the_all_box_ticks_every_usable_fit_across_lines`
     - `test_grid_dialog_a_line_imported_again_does_not_pass_its_new_fit_1_for_the_old`
     - `test_grid_dialog_reopens_with_the_records_members_ticked`
     - `test_grid_dialog_selects_a_single_fit_record_quietly_on_open`
     - `test_grid_dialog_note_names_a_member_moved_to_another_grid_and_a_removed_line`

   Full output: `/tmp/claude-1000/-home-jameszd-Documents-GitHub-nsgeo/88f76a43-789c-4bec-b184-0ee3a5e5d9b0/scratchpad/qgis1.txt`

2. **This branch has an import cycle that did not come from this task.** In a fresh interpreter,
   `import nsgeo.velocity_fit`, `nsgeo.velocity_source` and `nsgeo.hyperbola_trace` all raise
   `ImportError` (partially initialized module). `nsgeo.processing`, `nsgeo.geometry`, `nsgeo.model`
   and `nsgeo.project` import cleanly. The chain is: `velocity_fit` → `processing.base` →
   `processing/__init__` → `migration` → `geometry.spacing` → `geometry/__init__` → `grid` →
   `velocity_source` → `velocity_fit`. It was introduced by `ae83d64a` (migration's top-level
   `from nsgeo.geometry.spacing import ...`) and does not happen on main. The suites hide it because
   other modules get imported first. Running `test_velocity_fit.py` on its own fails at collection.
   Suggested fix for the final wave: import `geometry.spacing` lazily in `migration`, or break the
   cycle elsewhere.

## Files changed

- `packages/nsgeo-core/src/nsgeo/velocity_fit.py`
- `packages/nsgeo-core/tests/test_velocity_fit.py`
- `packages/nsgeo-core/README.md`
