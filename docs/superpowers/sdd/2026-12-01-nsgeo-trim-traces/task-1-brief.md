### Task 1: The trim model and saving it

**Files:**
- Create: `packages/nsgeo-core/src/nsgeo/model/trim.py`
- Modify: `packages/nsgeo-core/src/nsgeo/model/survey.py` (`Line`), `packages/nsgeo-core/src/nsgeo/model/__init__.py` (export), `packages/nsgeo-core/src/nsgeo/project.py` (`save_site` line entry and version choice; `load_site`)
- Test: `packages/nsgeo-core/tests/test_trim.py` (new), `packages/nsgeo-core/tests/test_project.py`

**Interfaces:**
- Produces:
  - `TRIM_KINDS = ("spin", "yours")`
  - `@dataclass(frozen=True) class Trim: first: int; last: int; kind: str = "yours"; reason: str = ""`
    - Validates `0 <= first <= last` and `kind in TRIM_KINDS`.
    - `n -> int`; `to_dict() -> dict` (keys `first`, `last`, `kind`, `reason`; `reason` only when
      non-empty); `Trim.from_dict(d) -> Trim`.
  - `add_trim(trims: tuple[Trim, ...], new: Trim) -> tuple[Trim, ...]`
    - Clips `new` against existing trims.
    - If the clip splits it in two, keeps the longer part.
    - If nothing is left, returns `trims` unchanged.
    - The result is sorted by `first`.
  - `move_trim(trims, index: int, first: int, last: int) -> tuple[Trim, ...]`: clamps the new edges
    to the neighbours, so there is no overlap.
  - `remove_trim(trims, index: int) -> tuple[Trim, ...]`
  - `kept_index(n_traces: int, trims) -> np.ndarray` (int, ascending)
  - `clip_trims(trims, n_traces: int) -> tuple[tuple[Trim, ...], int]`: the clipped trims and how many
    were dropped.
  - `mostly_covered(first: int, last: int, rows: tuple[Trim, ...]) -> bool`: more than half of
    `first..last` is inside `rows`.
  - On `Line`:
    - fields `trims: tuple[Trim, ...] = ()`, `kept: tuple[Trim, ...] = ()`;
    - `kept_index() -> np.ndarray`;
    - `distance_along_kept() -> np.ndarray`;
    - `trace_coords_kept(frames) -> np.ndarray`, each the full-length array indexed by
      `kept_index()`.

- [ ] **Step 1: Write the failing tests** in `test_trim.py`.
  - `test_add_trim_clips_an_overlap_off_the_new_row`: `add_trim((Trim(10, 20),), Trim(15, 30))` →
    `(Trim(10, 20), Trim(21, 30))`.
  - `test_add_trim_wholly_inside_changes_nothing`: `Trim(12, 18)` into `(Trim(10, 20),)` gives the
    same tuple.
  - `test_add_trim_split_keeps_the_longer_part`: `Trim(0, 40)` over `(Trim(10, 12),)` gives
    `Trim(13, 40)` beside it.
  - `test_move_trim_stops_at_a_neighbour`: `move_trim((Trim(0, 5), Trim(10, 20)), 1, 3, 20)` → the
    second row is `Trim(6, 20)`.
  - `test_kept_index_skips_trimmed`: `kept_index(10, (Trim(2, 4),))` equals `[0, 1, 5, 6, 7, 8, 9]`.
    Also an empty case: `kept_index(3, (Trim(0, 2),)).size == 0`.
  - `test_clip_trims_to_a_shorter_file`: `clip_trims((Trim(5, 15), Trim(20, 30)), 12)` →
    `((Trim(5, 11),), 1)`.
  - `test_mostly_covered`: `(10, 19)` against `(Trim(10, 15),)` is True (6 of 10). Against
    `(Trim(10, 14),)` it is False.
  - `test_trim_rejects_bad_ranges`: `Trim(5, 4)`, `Trim(-1, 2)` and `Trim(0, 1, kind="x")` raise
    `ValueError`.
  - `test_line_replace_keeps_trims`: `dataclasses.replace(line, placement=...)` keeps `trims` and
    `kept`. Uses the existing synthetic-line helper in core tests.

  In `test_project.py`:
  - `test_trims_round_trip`: save and load a site with one line carrying two trims (one with a
    reason) and one kept row. They compare equal field by field.
  - `test_trims_on_a_tape_only_site_save_as_the_track_schema`: `schema_version ==
    TRACK_SCHEMA_VERSION`.
  - `test_trims_past_the_end_are_clipped_on_load`: an edited JSON with a trim beyond `n_traces`
    loads clipped, and doesn't raise.
  - `test_no_trims_writes_no_key`: an entry without trims has no `"trims"` or `"kept"` key.
- [ ] **Step 2: Run them and see them fail.** Core command, `-k "trim"`. Expected: an ImportError,
  then failures.
- [ ] **Step 3: Implement** `trim.py`, then the `Line` fields and methods, then persistence.
  - `save_site`: `entry["trims"]` and `entry["kept"]` lists, written only when non-empty. The version
    rule becomes `has_gps or has_trims` → `TRACK_SCHEMA_VERSION`.
  - `load_site`: after `Line.open`, run `clip_trims` on both. Log a dropped count through the
    module's existing warning path. Pass the results through `dataclasses.replace`.
- [ ] **Step 4: Run them and see them pass.** Also run the whole `test_project.py`.
- [ ] **Step 5: Commit.** `feat(trim): a line's trims and kept rows, saved with the site (#241)`

