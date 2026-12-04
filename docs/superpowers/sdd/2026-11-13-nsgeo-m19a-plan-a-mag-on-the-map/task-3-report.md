# Task 3 report: the mag map
Implemented nsgeo/mag/map.py (DEFAULT_CELL_M, bin_readings, grid_map, mosaic, display_centre), re-exported, README section updated.
RED: tests/test_mag_map.py failed at collection with ModuleNotFoundError: No module named 'nsgeo.mag.map'. GREEN: 15 passed (test_mag_map + test_mag_real_files), no skips (-rs).
One test fix after first GREEN attempt: my two-grid mosaic test had no off-grid pixels (lattice equals the extent), so grid B sits 1 m higher to leave empty corners.
Real data: example1 finite fraction 1.000; example3 0.509 (band 0.45-0.55). Seams r: ex4|ex1 0.924, ex5|ex2 0.947, ex2|ex3 0.939 (240 pixel pairs each). Layout test passes, so the inferred layout holds.
Full core+pure: 1600 passed, 5 skipped (skip count unchanged). ruff check/format clean; mypy clean (59 files, mag_engine.py excluded).
Concerns: none.

## Fix round 1
- Added MagFile.local_points; points = grid.to_world(local_points). grid_map bins from local metres with floor(local/cell) via a shared _mean_per_cell (bin_readings still takes world).
- test_a_rotated_grid_far_from_the_origin_bins_each_traverse_in_one_column: RED before (16 columns held data, not 8), GREEN after.
- Coverage test now uses MagSetup() and asserts far half <0.25 / near half >0.75 (measured 0.149 / 0.871; overall 0.510).
- Seam r after the change: ex4|ex1 0.924, ex5|ex2 0.947, ex2|ex3 0.939 (unchanged). Layout test passes.
- Full core+pure 1601 passed, 5 skipped; ruff and mypy clean. README MagFile row names local_points.
