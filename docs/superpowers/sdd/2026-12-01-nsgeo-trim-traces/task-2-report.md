# Task 2 report: the gate in core

## Implemented
- `Radargram.trace_index` (validated to `(n_traces,)`), `compact(keep)`, `expanded(n_traces)` in `processing/base.py`.
- New `nsgeo/model/gate.py`: `kept_radargram` and `line_record` (R1). `line_record` applies the M17c rules (GPS not even gets `distance_along()` and `gap_m`), loads `line.load()[channel]` when `profile` is None, then compacts through `kept_radargram`. A line with trims and no `trace_x_m` gets `arange(n_traces) * dx_m`. A line without trims returns exactly `Radargram.from_profile`.
- `session.source_radargram(line, profile)` is now `return line_record(line, profile)`.
- Exports: `kept_radargram`, `line_record` from `nsgeo.model`, with README rows. The plugin boundary test requires plugin imports to come from a module's public API, so `session.py` imports `line_record` from `nsgeo.model`.

## Tests
- `packages/nsgeo-core/tests/test_gate.py`: 15 tests (the 8 in the brief, plus compact carrying `trace_x_m`, and 6 `line_record` tests: GPS not even, GPS even, GPS with trims, tape, tape with trims, channel load).
- RED: `pytest packages/nsgeo-core/tests/test_gate.py` -> collection error `ModuleNotFoundError: No module named 'nsgeo.model.gate'`.
- Intermediate: after implementing, 14 passed, 1 failed (my test passed 0.1 for bandpass low/high; a test bug, fixed with real required values).
- GREEN: same command -> `15 passed`.
- Full core+pure (once): 2 failed, 2329 passed, 11 skipped, 3 xfailed in 359 s. The 2 failures:
  1. `test_plugin_imports_only_the_named_core_api`: my `from nsgeo.model.gate import`. Fixed by exporting from `nsgeo.model`.
  2. `test_the_readme_names_every_public_name_in_its_own_module_table`: `model.Trim` and `model.TRIM_KINDS` (Task 1's exports) were missing from the README. Added them with my two new names.
  After the fixes: test_public_api, test_gate, test_trim and test_plugin_boundary all pass (49); I did not re-run the whole 6-minute suite, but only exports, README and one import line changed.
- QGIS: `test_plugin_slices_engine.py` + `test_plugin_profile_true_distance.py`: 97 passed; `-m real_data` on the latter: 6 passed. Re-run after the import change: see below in the final reply.
- ruff check/format and mypy clean.

## Steps needing a change to keep `trace_index`
None. Every registered step already uses `replace()`, so `test_every_step_preserves_trace_index` passed on first run for all 15 steps.

## Self-review
- `kept_radargram` needs `dx_m` to build the wheel distance; if the file has no spatial axis (timer collection, `dx_m` None) it leaves `trace_x_m` None rather than inventing one.
- `expanded` on a record without `trace_index` assumes the columns are positions 0..n-1.
- Wheel distance is built before compacting and compacted with the record, so the trimmed stretch keeps its metres.

## Concerns
- Task 1 had left `Trim`/`TRIM_KINDS` out of the README table; fixed here (README rows only; `Trim` was already exported).
- The invariant test's allowed list is untouched; Task 3 routes the remaining consumers.
