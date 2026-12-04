# Task 1 report: Grad601 files, setup, traverses

Implemented: GridPlacement.along/.local (distance_along, trace_coords call them); nsgeo.mag (grad601, setup, traverses, __init__ with sorted __all__); tests mag_data.py, test_mag_{grad601,setup,traverses,real_files}.py, test_placement addition; real_data.MAG_FILES (+dat_files); local README, public API list, core README section.

RED: pytest test_mag_grad601.py test_placement.py -> ModuleNotFoundError nsgeo.mag.grad601 (collection error), placement test AttributeError 'along' (expected: nothing implemented).
GREEN: focused 68 passed, no skips (-rs shows none, so real-data tests ran). Full core+pure: 1554 passed, 5 skipped (baseline 1524/5; skip count unchanged). ruff check/format clean. mypy clean on the list minus mag_engine.py (does not exist until Task 6; omitted from the command here).

Notes: MagSetup validates the separation only when sensors > 1 (one sensor: k = 1). from_dict ignores unknown keys, raises TypeError on wrong types (bool not accepted as number). Blank lines in a file are skipped; row numbers count physical lines.

## Fix round 1
Critical: trace_coords bypassed the traces_per_metre > 0 guard. Added private `GridPlacement._per_metre(header)` (the existing message), used by distance_along and trace_coords; along/local stay header-free. New core test test_trace_coords_also_refuses_a_time_triggered_line.
Ran: test_placement + test_mag_traverses 33 passed; qgis test_plugin_layers -k "unplaceable or no_distance_axis" 4 passed; ruff clean; full core+pure 1555 passed, 5 skipped.
