# Task 1 report: the trim model and saving it

## Implemented
- `model/trim.py`: `TRIM_KINDS`, `Trim` (validated, `n`, `to_dict`, `from_dict`), `add_trim`,
  `move_trim`, `remove_trim`, `kept_index`, `clip_trims`, `mostly_covered`.
- `Line`: `trims`, `kept` fields; `kept_index()`, `distance_along_kept()`, `trace_coords_kept()`.
- `Trim`, `TRIM_KINDS` exported from `nsgeo.model`.
- `save_site` writes `trims`/`kept` only when non-empty; `has_gps or has_trims` saves
  `TRACK_SCHEMA_VERSION`. `load_site` reads both, sorts, clips to the file with `clip_trims`, and
  appends a `load_notes` line when rows are dropped.

## Tests
- New `test_trim.py` (10 tests) and 4 in `test_project.py`, per the brief.
- RED: `pytest test_trim.py test_project.py -k trim` -> collection errors,
  `ModuleNotFoundError: No module named 'nsgeo.model.trim'`.
- GREEN: same files, whole of both: `138 passed in 1.18s`.
- ruff check and format clean; mypy: no issues in 58 files.

## Files
Created `packages/nsgeo-core/src/nsgeo/model/trim.py`, `packages/nsgeo-core/tests/test_trim.py`.
Modified `model/survey.py`, `model/__init__.py`, `project.py`, `tests/test_project.py`.

## Self-review
- Dropped-row count only counts rows wholly past the end; a partial clip is silent (per brief).
- Loader sorts rows but does not reject overlapping rows in a hand-edited file.
- `move_trim` returns the rows unchanged if clamping would leave an empty range.

## Concerns
None.

## Fix report (review round 1)
- `mostly_covered` counted a trace inside two overlapping rows twice. It now builds a boolean mask
  over `first..last` and counts the union. Added
  `test_mostly_covered_counts_overlapping_rows_once` (RED first: 1 failed, 138 passed).
- Corrected the overlap wording in the `trim.py` module docstring and the `Line.trims`/`kept`
  comment: trims never overlap one another; kept rows may overlap anything.
- Re-ran test_trim.py and test_project.py: `139 passed in 1.25s`. ruff check, ruff format and
  mypy clean.
