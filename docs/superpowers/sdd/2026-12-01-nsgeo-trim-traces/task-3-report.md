# Task 3 report: every data product through the gate

Status: DONE_WITH_CONCERNS.

## Implemented, consumer by consumer
- `nsgeo.model.gate.cut_record(profile)` (new, exported from `nsgeo.model`, README row added): a cut's
  section as a record. The cut fallback in `session._attach_source` used `Radargram.from_profile`
  directly; a cut has no `Line`, so it needs a gate-side home to keep the allowed list as written.
- `session.line_zero(load=True)`: `line_record(line, channel=...)`. `source_radargram` was already the wrapper.
- `paraview_export._zero_of`: `line_record(line, channel=0)`. The zero memo now includes the line's trims
  (`_zero_memo(key, steps, trims=())`; trimless memos are unchanged), so a trim edit re-probes.
- `paraview_export.place_picks`: a line with `trace_index` maps `pick.trace` to a column by `searchsorted`;
  a pick on a trimmed trace is None; `PlacedPick.trace` stays the original number. Lines without
  `trace_index` clamp as before. Surfaces call `place_picks`, so they follow.
- `slices_engine`: `set_source` uses `trace_coords_kept`; the worker calls `line_record(line)` (not
  `line.load()`), builds `PreparedLine(trace_index=...)`, and a line with no kept trace is reported by
  name and skipped. The placement fingerprint is now `(placement without label, trims)`
  (`_fingerprint`), compared in `placements_changed`.
- `PreparedLine.trace_index` (validated length).
- `destagger_job`: `JobLine.line` (optional); `run` reads through `line_record(replace(line, placement=job placement))`;
  `MeasureLine.trace_index` is the kept numbers; `_measure_axis` takes the distance at the original trace
  numbers (`distance_along(max+1)[numbers]`). The Edit lines dialog passes its `Line` and puts trims in
  the envelope-cache key.
- `resample_even(..., gap_after=)` forces gaps; `MigrateFk.apply` passes `np.diff(trace_index) > 1`.
- `profile_dock._trace_box`: `left_out` subsetting removed; maps through `rg.trace_index`
  (box edges found among kept columns, dots mapped back to original numbers; "the box holds only trimmed
  traces" when empty).

## Invariant bypass list
Before (RED), from `test_no_product_reads_a_line_around_the_gate`:
```
nsgeo_qgis/destagger_job.py:72
nsgeo_qgis/paraview_export.py:534
nsgeo_qgis/session.py:1299
nsgeo_qgis/session.py:1316     (the cut record, now gate.cut_record)
nsgeo_qgis/slices_engine.py:963
```
After: empty (test passes). Allowed list as in the brief.

## Tests
- New: `test_pure_gate_invariant.py` (1), `test_plugin_trim_products.py` (11, one `real_data`),
  `test_spacing.py` +2, `test_gate.py` +1 (migration across a trim).
- RED: sources reverted to HEAD, `test_plugin_trim_products.py`: `9 failed, 2 passed`. Real-data failure
  was the interim mismatch: `1647 traces but (1714, 2) coordinates`. Spacing RED: `2 failed, 36 passed`
  (TypeError on `gap_after`).
- GREEN: `test_plugin_trim_products.py` 11 passed. Touched QGIS files (trim_products, slices_engine,
  paraview_export, surface_build, session, edit_lines_measure, profile_dock, velocity_fit,
  profile_true_distance, edit_lines_dialog): 227 passed in the three most affected files, plus a 723-pass
  run before the last fixes; `-m real_data` over the same files: 29 passed. Core+pure: 2332 passed;
  its 3 failures (README table row for `cut_record`, two pure destagger tests patching
  `destagger_job.read_samples`) are fixed and re-run green (34 passed).
- Lint (`ruff check`, `ruff format --check`) and mypy clean.
- Existing tests edited: slices_engine GPS spy now spies `slices_engine.line_record`; session
  `counting_from_profile` accepts kwargs (it broke in Task 2); the measure tests count reads at
  `nsgeo.model.survey.read_samples` after `clear_profile_cache()`; the profile_dock lift test
  `test_a_velocity_box_across_a_lift_traces_nothing_on_a_left_out_trace` is removed (it asserts the
  `left_out` rule the brief says `_trace_box` drops; Gap over itself is Task 4's).

## Files
nsgeo-core: `model/gate.py`, `model/__init__.py`, `README.md`, `geometry/spacing.py`, `processing/migration.py`,
`slices/binning.py`, `destagger/measure.py`, tests `test_gate.py`, `test_spacing.py`.
nsgeo-qgis: `session.py`, `paraview_export.py`, `slices_engine.py`, `destagger_job.py`, `ui/edit_lines_dialog.py`,
`ui/profile_dock.py`; tests as above plus `test_plugin_edit_lines_measure.py`, `test_pure_destagger_job.py`.

## Self-review
- Surfaces: no other consumer uses `pick.trace` against `coords` directly (only `place_picks`).
- A line-zero or ParaView-zero read of a GPS line now goes via `line_record`, which computes
  `distance_along()`; zero is unaffected by it.

## Concerns
- `cut_record` is an addition to the gate API beyond the brief (needed to keep the allowed list as written).
- Profile view for a trimmed line is interim: it shows the compacted record until Task 5. `_trace_box`
  handles both a compacted and a full record.
- The lift (Gap over) `_trace_box` test was deleted; Task 4 should not look for it.
- No direct unit test of `_measure_axis` distances with `trace_index`; it is covered via the job test
  (bin width) only.
- Test `test_every_trace_trimmed...` asserts the report names the line; the engine message is
  "every trace is trimmed; left out of this source".
