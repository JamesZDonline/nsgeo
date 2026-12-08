# Task 1 report: the measuring axis in core

Status: DONE_WITH_CONCERNS (minor, see Concerns). Commit `0584729f` Core: the measuring axis, the wheel for GPS lines with carries as breaks (#262).

## What was implemented

- `nsgeo.geometry.spacing.wheel_with_carries(distance, traces_per_metre)`: moved from
  `nsgeo_qgis/ui/trace_axis.py` with the body unchanged. The docstring no longer names `TraceAxis`,
  because core does not know about it. That hint now sits in trace_axis's module docstring.
- `nsgeo.geometry.spacing.MeasuringAxis` (frozen, `eq=False`, like `TraceAxis`): `metres` (n,),
  `carries` (n-1,) bool, `by_gps: bool = False`. `__post_init__` copies both arrays, makes them
  read-only, and rejects carries of the wrong shape. `crosses_carry(first, last)` checks
  `carries[lo:hi]`, where lo/hi are min/max of the two traces clamped to `[0, n-1]`.
- `Line.measuring_axis()` (`nsgeo/model/survey.py`) calls `distance_along()` first, so it raises
  exactly where that does. Then:
  - Not a `TrackPlacement`: `distance_along()`, no carries.
  - `wheel_with_carries` gives None: `distance_along()`, `gap_steps` carries, `by_gps=True`.
  - `even=True`: `d[0] + sign * arange(n) / tpm`, with the same sign rule as `wheel_with_carries`
    and no carries.
  - Otherwise: `wheel_with_carries`' positions and flags.
- Both new names were added to `nsgeo.geometry.__all__` and to the `nsgeo.geometry` table in
  `packages/nsgeo-core/README.md`. This was needed: the plugin's import-boundary test only allows the
  plugin to import names listed in a public module's `__all__`, and the core API test requires every
  such name in the README.
- `trace_axis.py`: the copy is deleted, the unused `import math` is removed, and it now has
  `from nsgeo.geometry import wheel_with_carries as wheel_with_carries`. This is an explicit
  re-export, so `profile_dock.py` and `test_pure_trace_axis.py` keep their import from trace_axis
  unchanged.

## Tests (packages/nsgeo-core/tests/test_measuring_axis.py)

The fixture is a 400-trace GPS line at 60 traces/m with synthetic anchors at the made-up place. The
GPS covers 0.4 of the wheel over traces 100-260. Anchors 290 and 301 are 1.2 m apart, a carry, so
traces 291-300 are placed by the wheel and the step 300->301 is the carry.

- `test_the_fixture_lags_and_has_one_carry`: sanity check of the fixture.
- `test_a_gps_line_on_true_distance_is_measured_by_the_wheel_with_carries`
- `test_an_even_gps_line_is_measured_by_the_plain_wheel` (with `travel_shift=0.25`, so
  `metres[0] == distance_along()[0] == 0.25`). This is review focus 1: a squeezed GPS line set to
  Even still steps 1/60.
- `test_a_reversed_gps_line_runs_the_same_way`, parametrised over True distance and Even.
- `test_a_gps_line_with_no_traces_per_metre_is_measured_by_its_gps`
- `test_a_tape_line_is_measured_as_before`
- `test_a_tape_line_with_no_wheel_raises_as_distance_along_does` (extra)
- `test_crosses_carry` (the four cases from the brief)
- `test_crosses_carry_clamps_to_the_line` (extra)

## TDD evidence

RED: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv/bin/python -m pytest packages/nsgeo-core/tests/test_measuring_axis.py -q -p no:cacheprovider -p no:xonsh`
```
E   ImportError: cannot import name 'MeasuringAxis' from 'nsgeo.geometry'
1 error in 0.39s
```
This was the expected failure: neither `MeasuringAxis` nor `measuring_axis` existed yet.

The first GREEN run had one failure, in the no-traces-per-metre test. The fixture was wrong: with no
wheel, nothing is placed by it, so anchors 290 to 301 were spread linearly at 0.109 m a step, which is
not a gap. I fixed the fixture (`carry_from=300` for that test) and left the code alone.

GREEN, same command: `10 passed in 0.34s`.

## Verification

- Core + pure (global-constraints command): `2385 passed, 11 skipped, 3 xfailed in 362.99s`
- QGIS: `test_plugin_trim_mode.py` and `test_plugin_profile_true_distance.py`: `50 passed in 8.26s`
- `ruff check .`: All checks passed. `ruff format --check .`: 343 files already formatted.
- mypy (core): Success: no issues found in 60 source files.

## Files changed

- packages/nsgeo-core/src/nsgeo/geometry/spacing.py
- packages/nsgeo-core/src/nsgeo/geometry/__init__.py
- packages/nsgeo-core/src/nsgeo/model/survey.py
- packages/nsgeo-core/README.md
- packages/nsgeo-qgis/nsgeo_qgis/ui/trace_axis.py
- packages/nsgeo-core/tests/test_measuring_axis.py (new)

## Self-review

- Interface names and types match the brief. Trim traces' drawing is unchanged: the same function,
  the same import path.
- No real coordinates and no site name anywhere. Synthetic fixes use lat 45.2, lon 10.5, CRS "LOCAL".

## Concerns

- `TrackPlacement.distance_along()` always rises (a cumulative path length plus a constant shift), so
  a real GPS line never has a falling distance today. The reversed test uses a test-only subclass,
  `_Falling(TrackPlacement)`, that flips `distance_along`, to exercise the sign rule on both branches.
- `wheel_with_carries` also returns None for fewer than 2 traces or a non-finite distance. Following
  the brief literally, such a line gets `by_gps=True` even when its traces per metre are good. It is a
  degenerate case: nothing can be fitted on a one-trace line.
- Even with no usable traces per metre takes the same GPS fallback (gap_steps carries,
  `by_gps=True`). The spec does not say otherwise, and an Even line has no wheel to measure by.
- Two files outside the brief's list changed: `geometry/__init__.py` and the core README. Both are
  required by the public-API and import-boundary tests.

## Fix report (after review)

Commit `a0eb3829` Core: by_gps only for want of traces per metre; one sign rule for the wheel (#262)

Changes:
1. `Line.measuring_axis` now decides `by_gps` from the traces-per-metre test itself (not finite, or
   ≤ 0), checked once before any wheel is built. A GPS line with a valid traces per metre whose
   `wheel_with_carries` returns None (fewer than 2 traces, or a distance that is not finite) is
   measured as placed, with no carries and `by_gps=False`.
2. The Even branch now comes before `wheel_with_carries`, so it no longer runs that function or
   `gap_steps` only to throw the result away. A new `spacing.walk_sign(distance)` (1.0 rising,
   -1.0 falling, 1.0 under 2 traces) is the one sign rule. Both `wheel_with_carries` and the Even
   plain wheel use it. It is not in `__all__`; only core uses it.
3. Optional item, done: the fixture's GPS now covers 0.2 of the wheel over traces 100-260. The
   fixture test asserts `squeezed(d) == [(100, 260)]`.

New test: `test_a_one_trace_gps_line_with_a_wheel_is_not_measured_by_its_gps`, parametrised over
True distance and Even. On the pre-fix `survey.py` it fails for both parameters (`2 failed, 10 passed`,
since `by_gps` was True). With the fix it passes.

Commands and output:
- `pytest test_measuring_axis.py test_pure_trace_axis.py`: `36 passed in 0.49s`
- Core + pure: `2387 passed, 11 skipped, 3 xfailed in 361.46s`
- `ruff check .`: All checks passed. `ruff format --check .`: 343 files already formatted.
- mypy (core): Success: no issues found in 60 source files.

trace_axis.py was not touched in this fix, so the QGIS files were not re-run.
