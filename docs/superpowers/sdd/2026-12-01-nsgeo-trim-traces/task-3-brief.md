### Task 3: Route every data product through the gate

**Files:**
- Modify:
  - `packages/nsgeo-qgis/nsgeo_qgis/session.py`: `source_radargram`, `line_zero`.
  - `packages/nsgeo-qgis/nsgeo_qgis/paraview_export.py`: `_zero_of`, `place_picks`.
  - `packages/nsgeo-qgis/nsgeo_qgis/destagger_job.py`: `run`.
  - `packages/nsgeo-core/src/nsgeo/destagger/measure.py`: `_measure_axis`.
  - `packages/nsgeo-qgis/nsgeo_qgis/slices_engine.py`: `set_source` coordinates; `_start_task.work`;
    the placement fingerprint in `_placements` / `_without_label`.
  - `packages/nsgeo-core/src/nsgeo/slices/binning.py`: `PreparedLine` gains `trace_index`.
  - `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py`: `_trace_box`.
  - `packages/nsgeo-core/src/nsgeo/processing/migration.py` and
    `packages/nsgeo-core/src/nsgeo/geometry/spacing.py`: `resample_even` takes forced gaps.
  - `packages/nsgeo-qgis/nsgeo_qgis/surfaces.py`: picks into surfaces, through `place_picks`.
- Test:
  - `packages/nsgeo-core/tests/test_spacing.py`, `test_gate.py`;
  - `packages/nsgeo-qgis/tests/pure/test_pure_gate_invariant.py` (new);
  - `packages/nsgeo-qgis/tests/qgis/test_plugin_trim_products.py` (new; with a `real_data` part).

**Interfaces:**
- Consumes: `kept_radargram`, `Radargram.trace_index`, `Line.trace_coords_kept`,
  `Line.distance_along_kept`.
- Produces:
  - `PreparedLine.trace_index: np.ndarray | None = None`: original numbers per column.
  - `place_picks` maps `pick.trace` → column through it, and a pick on a trimmed trace is left out.
  - `resample_even(data, x_m, gap_m=None, *, gap_after: np.ndarray | None = None)`: `gap_after[i]`
    True forces step i→i+1 to be a gap whatever its length. `MigrateFk.apply` passes
    `np.diff(rg.trace_index) > 1` when `trace_index` is set.

- [ ] **Step 1: Write the failing tests.**
  - `test_pure_gate_invariant.py::test_no_product_reads_a_line_around_the_gate`:
    - Walk `nsgeo_qgis/` and `nsgeo/` source with `ast`. Find calls to `.load(` on a name or
      attribute ending in `line`, `read_samples(` and `Radargram.from_profile(`.
    - The allowed list is `nsgeo/model/gate.py`, `nsgeo/model/survey.py`, `nsgeo/io/`, and
      `nsgeo_qgis/loader.py` (the profile's background load, which hands its profiles to
      `session.set_profiles` → `source_radargram`).
    - It fails with the file:line of any other.
  - `test_spacing.py::test_resample_even_forced_gap`: two traces 1.7 cm apart with `gap_after=[True]`
    → zeros between, as for a long gap.
  - `test_plugin_trim_products.py`:
    - `test_source_radargram_is_compacted`: a line with `Trim(2, 4)` →
      `source_radargram(...).trace_index` lacks 2–4.
    - `test_slices_leave_out_trimmed_traces`: a two-line synthetic grid with a sentinel value
      (`1e9`) written in the trimmed columns of the raw record via the existing fake-profile helper.
      Assert `np.nanmax(cube) < 1e8`, with the same check on one section and one ParaView volume
      written to `tmp_path`.
    - `test_a_trim_edit_reprepares_slices`: changing a line's trims makes `placements_changed` true
      for its grid.
    - `test_place_picks_leaves_out_a_pick_on_a_trimmed_trace` and
      `test_place_picks_maps_through_trace_index` (the pick at trace 6 lands on `coords` of original
      trace 6).
    - `test_line_zero_ignores_trimmed_traces`: the sentinel columns don't move the first break.
    - `test_destagger_measure_ignores_trimmed_traces`.
    - `test_every_trace_trimmed_skips_the_line_in_slices`: the report names the line, and nothing
      raises.
    - `real_data`: `test_file016_trim_leaves_slices_without_spin_traces`.
      - Trim 355–421 on FILE__016.
      - Prepare its grid.
      - Assert the prepared line has `1714 - 67` columns and that its `trace_index` lacks 355–421.
- [ ] **Step 2: Run them and see them fail.** The invariant test should list today's bypasses:
  `line_zero`, `_zero_of`, `destagger_job`, the slices worker's `line.load()`. Paste that list into
  the report.
- [ ] **Step 3: Implement.**
  - `source_radargram` calls `kept_radargram`, with today's `trace_x_m`/`gap_m` rules.
  - Each bypass reads through the gate.
  - `set_source` uses `trace_coords_kept`; the worker builds `PreparedLine(trace_index=...)`.
  - The fingerprint includes `line.trims`.
  - `_trace_box` drops its own `left_out` subsetting and maps through `trace_index`.
  - Destagger measures on kept traces and kept distances.
- [ ] **Step 4: Run them and see them pass.** Run the touched QGIS files and their `-m real_data`
  tier, plus `test_plugin_slices_engine.py`, `test_plugin_paraview_export.py` and
  `test_plugin_surfaces.py`.
- [ ] **Step 5: Commit.** `feat(trim): every product reads a line through the gate (#241)`


## Controller ruling R1 (binding; from progress.md)

The gate also loads. Task 2 adds to `nsgeo/model/gate.py`:
`line_record(line: Line, profile: Profile | None = None, channel: int = 0) -> Radargram`.
- With `profile` None, it loads `line.load()[channel]`.
- It applies the M17c rules, moved here from `nsgeo_qgis/session.py:source_radargram`: a
  `TrackPlacement` that is not `even` gets `trace_x_m=line.distance_along()` and
  `gap_m=placement.gap_m`. A line with trims and still no `trace_x_m` gets the wheel distance
  (`arange(n_traces) * dx_m`).
- Then it compacts by calling `kept_radargram`.

`session.source_radargram(line, profile)` becomes a one-line wrapper:
`return line_record(line, profile)`. In Task 3, the slices worker, `session.line_zero(load=True)`,
`paraview_export._zero_of` and `destagger_job.run` call `line_record(line, channel=...)` instead of
`line.load()` or `read_samples`. The invariant test's allowed list stays as written. Task 2 tests
`line_record` directly: GPS not even, GPS even, tape, tape with trims, and `profile=None` loading.
