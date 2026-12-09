# M19b Plan A final-review fixes
1 Despike: w clamped to 2n-1; window_m max 10.0; tests: 1000 m < 1 s and equals 2n-1 readings, 11.0 m raises ValueError.
2 Destripe note: counts only moved groups, singular, single value when lo==hi; tests updated/added (one group, empty group).
3 plugin.py: mag_changed -> _untick_mag_difference; test_removing_the_file_unticks_difference.
4 mag_dock: export off with tooltip while Difference on (set in _set_map); test_export_is_off_while_difference_is_on.
5 project.py has_mag includes mag_presets; test saves at MAG_SCHEMA_VERSION.
6 Docs: guide Step 11, Destripe help, core README, steps.py docstring.
7 Stale comments fixed (_drawn, _drawn_changed, mag_engine docstring).
8 test_project: mag_zero in a line stack left out with note; whole repaired lists compared.
Tests: core (mag_steps, real_files, project) 185 passed 1 xfailed, no skips; QGIS 3 files 65 passed; pure 547 passed 4 skipped; ruff check/format and CI mypy clean.
