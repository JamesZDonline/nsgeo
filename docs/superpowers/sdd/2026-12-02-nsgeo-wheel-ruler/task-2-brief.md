### Task 2: Migration by the wheel, carries carried

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/processing/base.py` (`Radargram.gap_after`)
- Modify: `packages/nsgeo-core/src/nsgeo/model/gate.py` (`line_record`, `kept_radargram`)
- Modify: `packages/nsgeo-core/src/nsgeo/processing/migration.py` (`MigrateFk.apply`)
- Test: `packages/nsgeo-core/tests/test_gate.py`, the migration test file (`grep -l MigrateFk packages/nsgeo-core/tests`), `packages/nsgeo-core/tests/test_processing_base.py`

**Interfaces:**
- Consumes: `Line.measuring_axis()`, `MeasuringAxis` (Task 1).
- Produces: `Radargram.gap_after: np.ndarray | None` — (n_traces−1,) bool, True where the step after trace i is a carry. Validated like `trace_x_m`. `compact(keep)` maps it so the step between two kept neighbours is True if any original step between them was; `expanded()` drops it (as it drops `trace_x_m`). `kept_radargram(line, profile, *, trace_x_m=None, gap_after=None)`.

- [ ] **Step 1: Write the failing tests:**
  - `test_a_gps_line_record_carries_the_wheel_and_its_carries` (test_gate): `line_record` of the Task 1 GPS line has `trace_x_m == line.measuring_axis().metres` and `gap_after == axis.carries`.
  - `test_an_even_gps_line_record_is_as_before` (test_gate): no `trace_x_m`, no `gap_after`.
  - `test_compact_keeps_a_carry_between_kept_neighbours` (test_processing_base): carry after trace 5, keep all but 4–7 → the step between kept traces 3 and 8 is flagged; other steps not.
  - `test_migration_keeps_a_carry_at_low_traces_per_metre`: a record at 10 traces/m whose `trace_x_m` is the wheel with one 0.5 m carry after trace 20, and `gap_after` flagged there. First assert the hazard: `gap_steps(trace_x_m)` finds no gap. Then monkeypatch `nsgeo.processing.migration.resample_even` with a wrapper that records its `gap_after` argument and calls through; after `MigrateFk(0.1).apply(rg)` the recorded flags are True at step 20 and False elsewhere.
  - `test_a_squeezed_gps_line_migrates_as_a_tape_line`: a GPS line with no carries whose GPS is squeezed; `MigrateFk().apply(line_record(line))` equals (allclose) the same data migrated as a plain record at `dx_m = 1/tpm`.

- [ ] **Step 2: Run them; expect FAIL.**

- [ ] **Step 3: Implement.** `line_record`: for a `TrackPlacement` not `even`, `axis = line.measuring_axis()` and pass `trace_x_m=axis.metres, gap_after=axis.carries`. `MigrateFk.apply` forces gaps where `rg.gap_after` is True, OR-ed with the existing `trace_index` jump flags, into `resample_even(..., gap_after=...)`. `resample_even` itself is unchanged.

- [ ] **Step 4: Run core + pure; expect PASS.** The gate invariant test (`tests/pure/test_pure_gate_invariant.py`) still passes.

- [ ] **Step 5: Commit** `Migration: GPS lines migrate by the wheel; carries reach the resample (#262)`.

