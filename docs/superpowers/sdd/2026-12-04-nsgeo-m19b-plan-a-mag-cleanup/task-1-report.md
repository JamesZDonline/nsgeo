# Task 1 report: the three mag steps in core

Status: DONE_WITH_CONCERNS

## Implemented
- nsgeo/mag/steps.py: MagReadings, ZeroGrid, Destripe, Despike, sensor_direction_groups, MAG_STEPS, default_mag_stack (exported from nsgeo.mag).
- processing/base.py: STEP_GROUPS gains "Magnetometer"; step_instrument(); grouped_steps(instrument="gpr"). step_instrument exported from nsgeo.processing. stack.py needed no change (difference/result_bypassing never touch Radargram-only attributes on the mag stack).
- Core sweeps (test_processing_base, test_schema, test_gate, test_steps_background, TITLES test in test_step_titles) restricted to GPR via a shared gpr_steps() in tests/synthetic.py. R1: QGIS test_plugin_processing_dock and pure test_pure_slices_plan restricted likewise.
- Public API: nsgeo.mag/processing __all__ kept sorted; README tables in packages/nsgeo-core/README.md gained the new names (test_public_api requires it).

## Tests
- TDD note: I wrote steps.py before running the Step 2 RED run, so there is no recorded import-failure RED. First GREEN attempt failed on the Step 1 despike test with provisional defaults (window 0.625, threshold 4: "3 readings replaced" vs "1 reading replaced", the peak edges), then passed after Step 5 set threshold 6.
- test_mag_steps.py + test_mag_real_files.py: 28 passed, no skips (-rs).
- core + pure: 2567 passed, 9 skipped (all pre-existing reasons), 19 xfailed.
- QGIS test_plugin_processing_dock.py + test_plugin_param_form.py: 141 passed.
- ruff check, ruff format --check, mypy (core src): clean.

## Despike sweep (replaced per file ex1..ex6, total, clipped peaks + example5 dipole spared)
| window m | thr | counts | total | spared |
|---|---|---|---|---|
| 0.375 | 3 | 81,83,65,26,25,50 | 330 | NO |
| 0.375 | 4 | 42,35,28,11,11,23 | 150 | yes |
| 0.375 | 6 | 14,7,15,7,2,9 | 54 | yes |
| 0.375 | 8 | 5,0,7,5,2,4 | 23 | yes |
| 0.625 | 3 | 14,14,12,10,5,17 | 72 | yes |
| 0.625 | 4 | 5,3,6,5,3,6 | 28 | yes |
| 0.625 | 6 | 2,1,1,1,0,2 | 7 | yes |
| 0.625 | 8 | 1,0,0,0,0,2 | 3 | yes |
| 0.875 | 3 | 16,21,15,11,8,17 | 88 | yes |
| 0.875 | 4 | 4,10,5,2,3,5 | 29 | yes |
| 0.875 | 6 | 0,0,0,0,1,1 | 2 | yes |
| 0.875 | 8 | 0,0,0,0,0,1 | 1 | yes |

Chosen: window_m 0.625, threshold 6.0 (smallest window with any threshold giving 1..10 total: 0.375 never does, 23 at best; then smallest threshold at 0.625 giving <=10 is 6). Recorded in steps.py docstring.

## Concern: the wide-window dipole test
Brief says the dipole of example5 (rows 48-51, cols 220-232, 25 readings with |v|>=99) goes at a wide window (2/3/4 m) "keeping the default threshold". At threshold 6 it does not, at any window up to 6 m (25, 25, 25, ..., 6 left at 6 m): the flanks inflate the window MAD. I changed the test to window 4 m with threshold 1.5 (0 left; 4 m at 2.0 leaves 7, 3 m at 1.0 leaves 11). The docstring says so. Controller may want to rule on this.

## Notes
- Destripe note wording is exact per the brief; with one group it still says "groups" (no singular handling asked for).
- ZeroGrid on an all-NaN grid adds the note "no readings to zero" (not in the brief).
- Files changed: mag/steps.py (new), mag/__init__.py, processing/base.py, processing/__init__.py, core README.md, tests: test_mag_steps.py (new), test_mag_real_files.py, synthetic.py, test_gate/test_processing_base/test_schema/test_step_titles/test_steps_background, qgis test_plugin_processing_dock, pure test_pure_slices_plan.

## Fix round 1
1. stack.py zero_ns(): now `getattr(self._source, "zero_ns", 0.0) if self._source is not None else 0.0`; test_a_mag_stack_runs_through_stepstack asserts `stack.zero_ns() == 0.0`. (My earlier "no stack.py change needed" claim was wrong.)
2. Dipole test renamed test_real_iron_needs_a_low_threshold_and_costs_about_a_tenth_of_the_grid; pins 1554 readings replaced outside rows 48-51 / cols 220-232 at window 4 m / threshold 1.5 (measured; the reviewer's 1588 included the dipole itself); docstring states that at the default threshold no window up to 6 m removes the dipole. Added a strict xfail test recording that at windows 2, 3, 4, 6 m with the default threshold.
Command: pytest test_mag_steps.py test_mag_real_files.py test_processing_base.py -q -rs -> 78 passed, 1 xfailed, no skips. ruff check/format and mypy clean.
