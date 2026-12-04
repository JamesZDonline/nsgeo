### Task 2: The gate in core

**Files:**
- Create: `packages/nsgeo-core/src/nsgeo/model/gate.py`
- Modify: `packages/nsgeo-core/src/nsgeo/processing/base.py` (`Radargram`)
- Test: `packages/nsgeo-core/tests/test_gate.py` (new)

**Interfaces:**
- Consumes: `Line.kept_index()` (Task 1).
- Produces:
  - `Radargram.trace_index: np.ndarray | None = None`: the original trace number of each column.
    None means every trace, in order. It is validated to `shape == (n_traces,)` like `trace_x_m`.
  - `Radargram.compact(keep: np.ndarray) -> Radargram`: takes the columns `keep` (positions in the
    current record) from `data` and, when present, from `trace_x_m` and `trace_index`. It sets
    `trace_index` to the original numbers.
  - `Radargram.expanded(n_traces: int) -> Radargram`: full width, with `np.nan` in columns with no
    kept trace. `trace_x_m` is None, and `trace_index` is None.
  - `kept_radargram(line, profile, *, trace_x_m: np.ndarray | None = None, gap_m: float | None = None) -> Radargram`
    in `gate.py`:
    - `Radargram.from_profile(profile, trace_x_m=..., gap_m=...)`, then `.compact(line.kept_index())`.
    - When the line has trims and `trace_x_m` is None, it passes
      `trace_x_m = arange(n_traces) * dx_m` (the wheel's distance), so migration sees the trimmed
      stretch (Task 3).
    - For a line without trims, `trace_index` stays None, so a line without trims takes exactly
      today's path.

- [ ] **Step 1: Write the failing tests.**
  - `test_compact_keeps_original_numbers`: a 3×6 record, keep `[0, 1, 4, 5]` →
    `trace_index == [0, 1, 4, 5]`, and `data` columns match.
  - `test_compact_twice_composes`: compacting a compacted record keeps the original numbers.
  - `test_expanded_puts_nan_in_trimmed_columns`: the round trip `compact`→`expanded(6)` has NaN in
    columns 2–3 and the data elsewhere.
  - `test_trace_index_length_is_checked`: a mismatched length raises `ValueError`.
  - `test_kept_radargram_without_trims_is_today`: a line with no trims gives `trace_index is None`
    and the same data as `Radargram.from_profile`.
  - `test_kept_radargram_with_every_trace_trimmed`: `n_traces == 0` and no raise. `expanded` gives
    an all-NaN record.
  - `test_kept_radargram_tape_line_gets_wheel_distance`: a tape line with a trim has `trace_x_m`
    equal to `kept_index * dx_m`.
  - `test_every_step_preserves_trace_index`:
    - Run each registered step (`nsgeo.processing` registry) at its defaults on a compacted
      synthetic record with a velocity where needed.
    - Assert `out.trace_index` equals the input's. Steps keep the trace count (the `trace_stack`
      docstring says so); this pins it.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** If a step builds a new `Radargram` rather than `replace()`, make it keep
  `trace_index` (the last test finds any).
- [ ] **Step 4: Run them and see them pass.** Then run the whole core+pure suite once (about 11
  minutes).
- [ ] **Step 5: Commit.** `feat(trim): the gate: a line's record compacted to its kept traces (#241)`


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
