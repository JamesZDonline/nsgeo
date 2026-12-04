### Task 4: A GPS carry, drawn by itself; Gap over, left-out traces and the squeezed band go

**Files:**
- Modify:
  - `packages/nsgeo-core/src/nsgeo/geometry/track.py`: `positions`. `gap_m` is read and ignored.
  - `packages/nsgeo-core/src/nsgeo/geometry/spacing.py`: `left_out` and `gap_m` go; `CARRY_RATIO`;
    `squeezed` stays for Task 6.
  - `packages/nsgeo-core/src/nsgeo/project.py`: `gap_m` is read and ignored, never written.
  - `packages/nsgeo-qgis/nsgeo_qgis/ui/trace_axis.py`: no `left_out`, no `left_out_between`.
  - `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_view.py`: no squeezed band and no
    `(gap; traces … left out)` read-out. `(gap)` stays.
  - `packages/nsgeo-qgis/nsgeo_qgis/ui/edit_lines_dialog.py`: no Gap over column or bulk row.
    Spacing stays.
  - `packages/nsgeo-qgis/nsgeo_qgis/line_edit.py`: `TrackEdit` has no `gap_m`.
  - `packages/nsgeo-qgis/nsgeo_qgis/session.py`: `source_radargram` passes no `gap_m`.
  - `docs/guide/getting-started.md`: the Gap over and squeezed passage.
- Test:
  - `packages/nsgeo-core/tests/test_track.py`, `test_spacing.py`, `test_spacing_real_files.py`,
    `test_project.py`;
  - the QGIS files that test Gap over, left-out traces and the squeezed band:
    `test_plugin_edit_lines_gps.py`, `test_plugin_profile_true_distance.py`,
    `test_plugin_profile_view.py`.

**Interfaces:**
- Produces:
  - `TrackPlacement.positions` places a carry window's traces by the wheel from its first anchor.
  - `spacing.CARRY_RATIO = 2.0`.
  - `spacing.carry_windows(anchor_traces, anchor_xy, traces_per_metre, bridged) -> list[tuple[int, int]]`
    returns the (i, j) anchor-trace pairs that are carries (§6).
  - `gap_steps(distance, gap_m=None)` keeps its automatic factor for wheel slips. `left_out` and
    `TraceAxis.left_out_between` are deleted.

- [ ] **Step 1: Write the failing tests.**
  - `test_track.py::test_a_carry_window_is_placed_by_the_wheel`:
    - Synthetic anchors at traces 0, 20 (0.34 m on), 28 (2.44 m on: 8 traces over 2.1 m) and 48, at
      60 traces/m.
    - Traces 21–27 sit 1/60 m apart past trace 20, toward 28.
    - The step 27→28 is about 2.0 m, and it is the line's only `gap_steps` step.
  - `test_a_long_window_with_slip_is_not_a_carry`: a 20 m window whose wheel distance is 3% short is
    not a carry (ratio < 2).
  - `test_a_bridge_is_never_a_carry`: the same geometry across an RTK bridge is placed as today.
  - `test_a_wheelless_line_is_never_a_carry`: `traces_per_metre = 0` places as today.
  - `test_spacing_real_files.py`, real data, indices and counts only:
    - `test_file016_carry_places_its_traces_by_the_wheel`: no trace between anchors either side of
      trace 354 is more than 3 cm from its neighbour except one step ≥ 1.5 m.
    - Likewise `test_file028_both_carries`.
    - Re-measure and replace each existing left-out and gap-count test. Name each one in the report.
  - `test_project.py::test_gap_m_in_an_old_file_is_ignored`: it loads and isn't written back.
  - QGIS:
    - `test_profile_has_no_squeezed_band`;
    - `test_gap_readout_is_plain` (`{m:.2f} m along (gap)` over a carry);
    - `test_edit_lines_has_no_gap_over_column` (the column headers equal today's minus `Gap over (m)`).
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
  - In `positions`, after the anchor interpolation, for each carry window from `carry_windows`:
    trace k in (i, j) sits at `anchor_i + (k − i) / tpm × unit(anchor_j − anchor_i)`.
  - Delete the Plan A pieces listed above, and their tests that no longer mean anything. List each
    deleted test in the report with a one-line reason.
  - The guide: a GPS carry is drawn empty where the cart was carried. The Gap over and squeezed text
    goes, and a sentence points to Trim traces for the spin.
- [ ] **Step 4: Run them and see them pass.** Run core+pure, plus the touched QGIS files and their
  `real_data` tier.
- [ ] **Step 5: Commit.** `feat(trim): a GPS carry is drawn empty by itself; Gap over and left-out traces go (#241, #134)`

