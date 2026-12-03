# Task 2 report: Migration by the wheel, carries carried

**Status:** DONE. Commit `e1b356cf` — `Migration: GPS lines migrate by the wheel; carries reach the resample (#262)`.

## What was implemented

- `Radargram.gap_after: np.ndarray | None` (packages/nsgeo-core/src/nsgeo/processing/base.py), last field,
  default None. Validated in `__post_init__` like `trace_x_m`: shape must be `(max(n_traces - 1, 0),)`,
  else `ValueError("gap_after needs one flag per step: …")`. `replace()` carries it through (dataclass
  replace). `compact(keep)` maps it with a cumulative sum: the step between two kept neighbours is True
  if any original step between them was (min/max of the pair, so it does not assume `keep` ascending);
  one kept trace or none gives shape (0,). `expanded()` drops it, as it drops `trace_x_m` and
  `trace_index`. The `trace_x_m` field comment now says it is the wheel's metres for a GPS line on True
  distance.
- `kept_radargram(line, profile, *, trace_x_m=None, gap_after=None)` (model/gate.py): attaches
  `gap_after` before compacting, so trims map it. `line_record`: a `TrackPlacement` not `even` now uses
  `axis = line.measuring_axis()` and passes `trace_x_m=axis.metres, gap_after=axis.carries`. Even GPS
  and tape lines are as before (no `trace_x_m`, no `gap_after`). The gate stays the only record builder.
- `MigrateFk.apply` (processing/migration.py): the forced gaps come from a new `_forced_gaps(rg)`:
  `trace_index` jumps (trims) OR `gap_after` (carries), passed to `resample_even(..., gap_after=...)`.
  `resample_even` is unchanged. The comment on the resample branch is reworded (it is no longer "a GPS
  line at its true spacing").
- No other Radargram method changes trace count or order (checked core and plugin: no flips; only
  `compact`, `expanded`, `from_profile`, and steps that keep width, all through `replace`).

## Tests (TDD)

New tests:
- test_processing_base.py: `test_gap_after_defaults_to_none`, `test_gap_after_needs_one_flag_per_step`,
  `test_replace_keeps_gap_after`, `test_compact_keeps_a_carry_between_kept_neighbours` (carry after 5,
  keep all but 4–7 → only the 3→8 step flagged), `test_compact_keeps_a_carry_when_none_of_its_traces_are_trimmed`,
  `test_compact_to_one_trace_or_none_leaves_no_steps`, `test_expanded_drops_gap_after`.
- test_gate.py: `test_a_gps_line_record_carries_the_wheel_and_its_carries` (Task 1's lagging GPS line,
  imported from tests/test_measuring_axis.py), `test_an_even_gps_line_record_is_as_before`,
  `test_a_trimmed_gps_line_record_keeps_its_carry_beside_the_trim` (review focus 3: trims 298–300 next
  to the carry 300→301; the flag lands on the 297→301 step), `test_kept_radargram_takes_gap_after_along`.
- test_steps_migration.py: `test_migration_keeps_a_carry_at_low_traces_per_metre` (review focus 2: 10
  traces/m, 0.5 m carry after trace 20; asserts `gap_steps(x)` finds nothing, then a spy on
  `migration.resample_even` records flags True only at step 20),
  `test_migration_forces_a_trim_and_a_carry_together` (trim jump and carry both reach the resample),
  `test_a_squeezed_gps_line_migrates_as_a_tape_line` (squeezed GPS, no carry; `MigrateFk(0.1)` on
  `line_record(line)` allclose to the plain record at `dx_m = 1/60`; t0 set to 0 on both because the
  synthetic file's time zero is uncorrected, which migration refuses). The brief's `MigrateFk()` takes a
  required velocity, so 0.1 is used.

RED (before implementation):
```
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv/bin/python -m pytest packages/nsgeo-core/tests/test_gate.py packages/nsgeo-core/tests/test_processing_base.py packages/nsgeo-core/tests/test_steps_migration.py -q -p no:cacheprovider -p no:xonsh
14 failed, 103 passed in 28.05s
  8 TypeError: Radargram.__init__() got an unexpected keyword argument 'gap_after'
  2 AttributeError: 'Radargram' object has no attribute 'gap_after'
  1 TypeError: kept_radargram() got an unexpected keyword argument 'gap_after'
  3 AssertionError (gate wheel axis; squeezed line migrated at GPS spacing, max rel diff ~1.5e4)
```

GREEN (same command): `117 passed in 27.29s`.

Full verification:
- Core + pure: `2401 passed, 11 skipped, 3 xfailed in 358.72s` (includes
  `tests/pure/test_pure_gate_invariant.py`).
- Lint: `ruff check .` All checks passed; `ruff format --check .` 343 files already formatted.
- Types: mypy `Success: no issues found in 60 source files`.
- QGIS files (gate/migration consumers): session_gps_grids, edit_lines_gps, profile_true_distance,
  trim_mode, slices_engine, processing_dock → first run 2 failed (see below), after fix `262 passed`;
  profile_dock, trim_session, velocity_fit, session, param_form → `509 passed`.

## QGIS test change

`packages/nsgeo-qgis/tests/qgis/test_plugin_session_gps_grids.py`: two tests asserted a GPS line's
stack source `trace_x_m == line.distance_along()`. That is exactly what this task changes (spec §4.4: the
ruler replaces `distance_along()`); the synthetic GPS differs from the wheel by up to 0.011 m. Updated to
`line.measuring_axis().metres` (and `gap_after == axis.carries`); the first test was renamed
`test_a_gps_lines_source_carries_its_measuring_axis`. No plugin source changed.

## Files changed

- packages/nsgeo-core/src/nsgeo/processing/base.py
- packages/nsgeo-core/src/nsgeo/model/gate.py
- packages/nsgeo-core/src/nsgeo/processing/migration.py
- packages/nsgeo-core/tests/test_processing_base.py
- packages/nsgeo-core/tests/test_gate.py
- packages/nsgeo-core/tests/test_steps_migration.py
- packages/nsgeo-qgis/tests/qgis/test_plugin_session_gps_grids.py

## Self-review

- Spec §4.4: wheel ruler as `trace_x_m`; carries travel with it and are not re-derived; trim gaps kept.
  Plan A's GPS-spacing resample no longer runs for GPS lines on True distance (their axis is even except
  at carries/trims), without touching `resample_even`.
- Privacy: synthetic GPS only at the made-up place (lat 45.2, lon 10.5); no site names or coordinates.
- `gap_after` is not coerced to bool on construction (matching `trace_x_m`/`trace_index`, which are not
  coerced either); its consumers (`compact`, `_forced_gaps`) cast with `dtype=bool`.
- `tests/test_gate.py` imports `CARRY_AT`, `_gps`, `_line` from `tests/test_measuring_axis.py`
  (precedent: test_project_repair, test_slices_multigrid).

## Concerns

- The "huge jump" plain path in `MigrateFk.apply` (even grid > 4× trace count) still ignores all gaps,
  carries included, as it did trims before. Unchanged behaviour, outside this task.
- A GPS line set to Even with carries gets no `gap_after` (the brief keeps Even lines "as before"), so
  migration interpolates across its carries as it always has.
