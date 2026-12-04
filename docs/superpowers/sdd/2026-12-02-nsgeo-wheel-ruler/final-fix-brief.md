# Final fix wave for the wheel as the ruler (#262)

From the whole-branch review of 1f43136a..ba0ce269 (no Critical or Important findings; "ready to merge with fixes").
Read `global-constraints.md` beside this file first (commands, privacy, git rules, commit style ending `(#262)`).
Do NOT push. Do not dispatch subagents. Test first for every behaviour change.

1. **Two gate tests state the old contract** (packages/nsgeo-core/tests/test_gate.py ~131 and ~181):
   `test_line_record_gps_not_even_carries_distance` and `test_line_record_gps_with_trims_compacts_distance`
   still assert `distance_along()` / `distance_along_kept()`; they pass only because their fixture's GPS equals the
   wheel. Repoint them at `line.measuring_axis().metres` (and `[line.kept_index()]` for the trimmed one) and rename
   them to say "measuring axis"/"wheel". Make each fail against `distance_along()` on a fixture whose GPS differs
   from the wheel (use or reuse the squeezed GPS fixture), so they are not passing by coincidence.
2. **Unusable-fit wording still names time zero as the cause.** Fits now always refit, so a fit can fail with no zero
   change. Make these neutral:
   - core `unusable_fit_note` (packages/nsgeo-core/src/nsgeo/velocity_fit.py): "cannot be fitted at this time zero: {reason}"
     → "cannot be measured: {reason}".
   - velocity_dialog.py ~627: "{who}: cannot be measured at the current time zero" → "{who}: cannot be measured".
   - The stale comments at velocity_dialog.py ~443 and ~684 ("belong to another time zero").
   Update every test asserting the old strings. Do not change `CROSSES_CARRY_FIT` or any Global Constraints copy.
3. **The tracer on a squeezed GPS line is untested** (spec §6). Add one QGIS test (in
   packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_box.py or test_plugin_velocity_fit.py, beside the existing
   squeezed-line dock test that uses `SQUEEZED`/`TRUE_V`): trace a box over the hyperbola on the squeezed True-distance
   line and assert the read-out's v is within 2% of `TRUE_V`. Show it RED by temporarily making the tracer take
   `distance_along()` (then revert), and say so in the report.
4. **Stale comment and docstring in profile_dock.py:**
   - The "once per repaint" comment (~2352) is untrue: the axis is rebuilt up to ~4 times per repaint. Correct the
     comment (do not restructure).
   - `_curve_traces`' docstring still describes GPS lines sampling "evenly in metres" because drawn traces vary in
     width; it now receives wheel metres, i.e. evenly in traces except at a carry. Correct it.

Run: core + pure; QGIS files test_gate-related none, but run test_plugin_velocity_dialog.py,
test_plugin_grid_velocity_dialog.py, test_plugin_velocity_box.py, test_plugin_velocity_fit.py,
test_plugin_profile_dock.py; lint; mypy.

Write the full report to `final-fix-report.md` beside this file (per item: what changed, files, commits, commands and
exact pass counts, RED evidence for 1 and 3). Return only: status, commit list, a one-line test summary, concerns.
