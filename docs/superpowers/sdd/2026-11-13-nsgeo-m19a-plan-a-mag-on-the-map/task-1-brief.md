### Task 1: Grad601 files, the setup and traverses (nsgeo-core)

**Files:**
- Create: `packages/nsgeo-core/src/nsgeo/mag/__init__.py`, `grad601.py`, `setup.py`, `traverses.py`
- Modify: `packages/nsgeo-core/src/nsgeo/geometry/placement.py` (`GridPlacement.along`, `.local`; `distance_along` and `trace_coords` call them)
- Create: `packages/nsgeo-core/tests/mag_data.py`, `test_mag_grad601.py`, `test_mag_setup.py`, `test_mag_traverses.py`, `test_mag_real_files.py`
- Modify:
  - `packages/nsgeo-core/tests/test_placement.py`;
  - `tests/real_data.py`: add `MAG_FILES`, the `.dat` files directly in `DATA / "mag-data"`, sorted, or `[]`;
  - `tests/data/local/README.md`: the layout gains `mag-data/`;
  - `tests/test_public_api.py`: `EXPECTED_PUBLIC` gains `"mag"`;
  - `packages/nsgeo-core/README.md`: a short `nsgeo.mag` section naming each public name in backticks.

**Interfaces (produced; later tasks rely on these exactly):**

```python
# nsgeo/geometry/placement.py — GridPlacement gains
def along(self, n: int, per_metre: float) -> np.ndarray: ...   # (n,) start_along + direction*(scale*arange(n)/per_metre + travel_shift)
def local(self, n: int, per_metre: float) -> np.ndarray: ...   # (n, 2) grid-local metres; offset on the other axis

# nsgeo/mag/grad601.py
MISSING_RUN: int = 4
class MagFileError(ValueError): ...
def read_grad601(path: Path) -> np.ndarray: ...       # float64 (n_rows, n_readings) as written; zeros kept; values split on whitespace, LF or CRLF
def mark_missing(raw: np.ndarray, min_run: int = MISSING_RUN) -> np.ndarray: ...  # float64 copy; NaN for each run of >= min_run consecutive exact 0.0 along a row
def missing_summary(readings: np.ndarray) -> str: ... # traverses numbered from 1

# nsgeo/mag/setup.py
@dataclass(frozen=True)
class MagSetup:            # fields and defaults exactly as P5
    def passes_apart(self) -> int: ...                # k (P6); 1 for one sensor
    def to_dict(self) -> dict[str, Any]: ...
    @classmethod
    def from_dict(cls, doc: Mapping[str, Any]) -> MagSetup: ...  # every key optional (default when absent); ValueError/TypeError for a bad value
def fit_problems(setup: MagSetup, n_rows: int, n_readings: int, grid: Grid) -> list[str]: ...

# nsgeo/mag/traverses.py
@dataclass(frozen=True)
class Traverse:
    row: int                    # 0-based row in the file
    placement: GridPlacement    # label f"traverse {row + 1}"
    reversed: bool              # readings in walked order are the stored row reversed (P4)
    def walked(self, stored_row: np.ndarray) -> np.ndarray: ...
def walked_direction(setup: MagSetup, row: int) -> int: ...   # +1 the first traverse's way, -1 the other (P6)
def traverses(setup: MagSetup, grid: Grid, n_rows: int, n_readings: int,
              scales: Sequence[float] | None = None, shifts: Sequence[float] | None = None
              ) -> tuple[Traverse, ...]: ...
```

**How a traverse is placed** (P3, P4, P5). Take `size_along` and `size_across` from the grid by `setup.axis`, and `far_along` and `far_across` from `far_x`/`far_y`. Then:
- `sign = -1 if far_along else 1`, and `edge = size_along if far_along else 0`. The same pair for across gives `sign_x` and `edge_x`.
- `offset = edge_x + sign_x * (first_offset_m + row * spacing_m)`.
- With `d = walked_direction(setup, row)`:
  - `direction = sign * d`;
  - `reversed = d < 0 and setup.flipped`;
  - `start_along = edge + sign * (0.5 if d > 0 else n_readings - 0.5) / readings_per_metre`.

- [ ] **Step 1: Write the failing tests.**
  - `tests/mag_data.py` is a helper. `write_grad601(path: Path, values: np.ndarray) -> Path` writes each row tab-separated with 2 decimals, and CRLF line ends.
  - `test_placement.py`:
    - `test_along_and_local_are_the_placement_maths_without_a_header`:

      ```python
      p = GridPlacement("G", "y", 1.5, start_along=2.0, direction=-1, scale=0.9, travel_shift=0.1)
      np.testing.assert_allclose(p.along(5, 10.0), 2.0 - (0.9 * np.arange(5) / 10.0 + 0.1))
      np.testing.assert_allclose(p.local(5, 10.0), np.column_stack([np.full(5, 1.5), p.along(5, 10.0)]))
      # and p.distance_along(5, header) equals p.along(5, header.traces_per_metre) for a 10-per-metre header
      ```
  - `test_mag_grad601.py`:
    - `test_reads_tabs_and_crlf_as_rows_of_readings`: `[[1.5, -2.25], [0.0, 99.0]]` round-trips as float64 of shape (2, 2).
    - `test_a_ragged_file_is_refused_with_its_row`: `b"1.00\t2.00\r\n3.00\r\n"` raises `MagFileError` matching `r"r\.dat: row 2 has 1 readings but row 1 has 2"`.
    - `test_a_non_number_is_refused_with_its_row`: `"1.00\tx\r\n"` matches `r"row 1 holds 'x', which is not a number"`.
    - `test_an_empty_file_is_refused`.
    - `test_runs_of_four_zeros_are_missing_and_shorter_runs_are_readings`:

      ```python
      raw = np.array([[1, 0, 0, 2, 0, 0, 0, 0, 3, 0, 0, 0]], float)
      np.testing.assert_array_equal(mark_missing(raw), [[1, 0, 0, 2, nan, nan, nan, nan, 3, 0, 0, 0]])
      assert np.isnan(mark_missing(raw, min_run=3)[0, 9:]).all()
      ```
    - `test_missing_summary_names_the_traverses`:
      - two runs on rows 1 and 4 give `"10 readings are missing data, on traverses 2 and 5."`;
      - no NaN gives `"No readings are missing data."`;
      - one NaN on each of 9 rows gives `"9 readings are missing data, on traverses 1, 2, 3, 4, 5, 6 and 3 more."`.
  - `test_mag_setup.py`:
    - `test_the_default_setup_is_the_authors`: every P5 default.
    - `test_a_sensor_separation_off_the_traverse_spacing_is_refused`: `MagSetup(sensor_separation_m=0.7)` matches `"whole number of traverse spacings"`.
    - `test_setup_round_trips_through_a_dict`, with `MagSetup.from_dict({}) == MagSetup()`.
    - `test_fit_problems_say_what_does_not_fit`:
      - a 30 × 30 grid gives `[]` for `(60, 240)`;
      - a grid 40 m along Y gives `["240 readings at 8 per metre make 30 m, but the grid is 40 m along Y."]`;
      - a grid 20 m across gives `["60 traverses 0.5 m apart make 30 m, but the grid is 20 m across X."]`.
  - `test_mag_traverses.py`. `GRID = Grid("M", (0.0, 0.0), 0.0, 2.0, 4.0, "EPSG:32616", 0.5)`; `S = MagSetup(readings_per_metre=4.0)`. The helper `stored_along(t, n, rpm)` is `t.placement.along(n, rpm)`, reversed when `t.reversed`.
    - `test_walked_direction_follows_the_passes`:
      - `MagSetup()` over rows 0..7 gives `[1, -1, 1, -1, 1, -1, 1, -1]`;
      - `MagSetup(sensor_separation_m=0.5)` gives `[1, 1, -1, -1, 1, 1, -1, -1]`;
      - `MagSetup(sensors=1)` over rows 0..3 gives `[1, -1, 1, -1]`;
      - `MagSetup(zigzag=False)` gives all `1`.
    - `test_each_reading_sits_mid_interval_whichever_way_it_was_walked`. For rows 0 and 1 of `traverses(S, GRID, 4, 16)`:
      - `stored_along` both equal `0.125 + 0.25 * arange(16)`;
      - the directions are `(1, -1)`;
      - `reversed` is `(False, True)`.
    - `test_an_unflipped_return_traverse_keeps_its_stored_order`: with `flipped=False`, row 1 has `reversed is False`, direction −1, and `along == 3.875 - 0.25 * arange(16)`.
    - `test_traverses_step_across_from_the_starting_corner`:
      - the offsets are `[0.25, 0.75, 1.25, 1.75]`;
      - with `far_x=True, far_y=True` they are `[1.75, 1.25, 0.75, 0.25]`, and row 0's along is `3.875 - 0.25 * arange(16)` with direction −1.
    - `test_destagger_moves_each_traverse_along_its_own_walk`: with `shifts=(0.1,) * 4`, row 0's along is +0.1 against the unshifted one, and row 1's is −0.1.
    - `test_traverses_along_x_put_the_offset_in_y`: `axis="x"` on a 4 × 2 grid gives `local[:, 1] == offset`.
  - `test_mag_real_files.py`. Every test skips when `MAG_FILES` is empty, and files are keyed by name.

    ```python
    MISSING = {"example1.dat": 0, "example2.dat": 0, "example3.dat": 7273,
               "example4.dat": 24, "example5.dat": 0, "example6.dat": 24}
    KEPT_ZEROS = {"example1.dat": 9, "example2.dat": 15, "example3.dat": 5,
                  "example4.dat": 10, "example5.dat": 3, "example6.dat": 7}
    ```

    - `test_real_grids_are_60_traverses_of_240_readings`.
    - `test_real_missing_data_counts`: the NaN counts equal `MISSING`, and the remaining `== 0.0` counts equal `KEPT_ZEROS`.
    - `test_real_missing_blocks_are_where_section_3_says`:
      - example4 rows `[49, 51]`, columns `29:41`, are all NaN;
      - example6 rows `[33, 35]`, columns `20:32`, are all NaN;
      - every row of example3 ends in NaN.
    - `test_real_missing_summaries`:
      - example4 gives `"24 readings are missing data, on traverses 50 and 52."`;
      - example6 gives `"… on traverses 34 and 36."`;
      - example3 gives `"7273 readings are missing data, on traverses 1, 2, 3, 4, 5, 6 and 54 more."`.
- [ ] **Step 2: Run the core tier and watch the new tests fail** (import errors, then assertion failures).
- [ ] **Step 3: Implement** `GridPlacement.along`/`.local`, then `grad601.py`, `setup.py` and `traverses.py`. `__init__.py` re-exports every public name in a sorted `__all__`.
- [ ] **Step 4: Run the core + pure tier, lint and types.** Everything is green. The real-data tests ran and did not skip.
- [ ] **Step 5: Commit and push.** `feat(mag): read Grad601 files, mark missing data, place traverses (M19a)`.

---

