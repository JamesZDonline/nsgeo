# Task 2 report: mag files in the site and the survey file

Implemented Grid.instrument (INSTRUMENTS), nsgeo/mag/file.py (MagFile, clear_mag_cache, cached by path/size/mtime_ns), Site.mag_files/mag_setup/mag_view + validate copy lines, project.py (schema 3, grid instrument, mag_files with sparse corrections, tolerant mag_setup/_clean_mag_view, "mag" colour scope). README table names MagFile and clear_mag_cache (test_the_readme_names_every_public_name requires it).

Tests: full core+pure tier first run 1586 passed, 1 failed (README names), 5 skipped (unchanged); after README fix the failing file passes (public api). Targeted files 162 passed; QGIS test_plugin_session + test_plugin_grid_dialog 262 passed. Real-data test_real_points_fill_the_grid ran (no skip for test_mag_real_files.py). ruff and mypy clean.

TDD: RED seen for test_survey? No: for grid/mag_file/survey I wrote tests and code in the same step (not seen failing); project tests seen RED (17 failed) before implementation, GREEN after. Existing test_rejects_future_schema_version moved from 3 to 4 (3 is now readable).

Extra tests beyond brief: readings mark missing, valid mag site validate, bad-correction parametrised, invalid setup, usable view kept per field, mag grid with no file is schema 3, remembered setup written when set.
Concerns: mag_setup/mag_view on a site without a mag grid do not bump the schema (brief's rule). 

## Fix round 1
Added to test_mag_file.py: test_every_reading_lands_where_it_was_walked (flipped True/False; values = stored index + 1, asserts each point's along-coordinate) and test_a_traverse_correction_moves_only_that_traverse (scale 0.98 and shift 0.1 on one traverse; others unchanged, x unchanged).
RED (mutants applied temporarily, reverted): (a) points() without t.walked -> the [True] case fails (the [False] case passes by design, since nothing is reversed); (b) MagFile.traverses() dropping scales/shifts -> the correction test fails. Command: pytest test_mag_file.py test_mag_real_files.py. GREEN with real code: 13 passed. ruff check and format --check clean.
