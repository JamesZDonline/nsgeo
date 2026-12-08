### Task 3: The mag map (nsgeo-core)

**Files:**
- Create: `packages/nsgeo-core/src/nsgeo/mag/map.py` (re-exported)
- Test: `packages/nsgeo-core/tests/test_mag_map.py` (new), `tests/test_mag_real_files.py`

**Interfaces:**
- Consumes: `MagFile.points` (Task 2); `CubeFrame.for_grid`, `slice_extent`, `plan_fill`, `finish_slice`, `FinishSettings`, `SiteLattice`, `fitting_lattice`, `bilinear_taps`, `footprint` and `compose_footprints` (all in `nsgeo.slices`, unchanged).
- Produces:

```python
DEFAULT_CELL_M: float = 0.125
def bin_readings(frame: CubeFrame, world: np.ndarray, values: np.ndarray) -> np.ndarray: ...
    # float32 (ny, nx): the mean of the readings in each cell (frame.cell_index); NaN where none; outside the frame dropped
def grid_map(mag: MagFile, grid: Grid, cell: float, settings: FinishSettings) -> tuple[CubeFrame, np.ndarray]: ...
    # frame = CubeFrame.for_grid(grid, cell); bin; plan_fill(populated, cell, settings.method,
    # settings.max_distance_m, settings.search_radius_m); finish_slice
def mosaic(maps: Sequence[tuple[CubeFrame, np.ndarray]], cell: float, crs: str, *,
           max_pixels: int, max_covered: int) -> tuple[SiteLattice, np.ndarray]: ...
    # lattice = fitting_lattice([slice_extent(f) ...], cell, crs, max_pixels, max_covered);
    # each map sampled over the window of lattice pixels around its slice_extent (bilinear_taps,
    # footprint(taps, rows, cols, row0, col0)); compose_footprints. ValueError for no maps, or
    # a frame whose crs is not `crs`.
def display_centre(values: np.ndarray) -> float: ...   # median of the finite values; 0.0 when none
```

- [ ] **Step 1: Write the failing tests.**
  - `test_mag_map.py`:
    - `test_bin_readings_averages_each_cell_and_leaves_empty_cells_nan`: two readings, 2.0 and 4.0, in one cell give 3.0, and every other cell is NaN.
    - `test_readings_outside_the_frame_are_dropped`.
    - `test_grid_map_fills_between_traverses_within_the_max_distance`. Use a 4 × 2 m mag grid with 8 traverses along X at 0.25 m spacing, 8 readings per metre, and cell 0.125.
      - With `"none"`, only the rows the traverses cross hold data.
      - With `"kriging"` and max distance 0.1875 (0.75 × spacing), every cell is finite.
      - With max distance 0, `"kriging"` equals `"none"`.
    - `test_the_mosaic_of_two_touching_grids_holds_each_where_it_lies`. Two 2 × 2 m grids side by side are filled with constants 1.0 and 3.0.
      - The lattice's geotransform pixel is the cell.
      - Pixels inside the left grid are 1.0 and inside the right one 3.0, at least one pixel from the seam.
      - Pixels off both grids are NaN.
    - `test_a_mosaic_in_another_crs_is_refused`.
    - `test_display_centre_is_the_median_of_finite_values`: `[1, 2, nan, 10]` gives 2.0, and all-NaN gives 0.0.
  - `test_mag_real_files.py`. All grids are 30 × 30 m with `MagSetup()`, cell `DEFAULT_CELL_M`, kriging, max distance 0.375 and search radius 1.0:
    - `test_a_real_grid_map_covers_its_grid`: example1's map is at least 98% finite. example3's is between 45% and 55% finite (49.5% of its readings are real), with its far side blank. A value outside either band is reported, not loosened.
    - `test_the_six_real_grids_land_where_the_layout_puts_them`. This uses §3's inferred layout.
      - Every grid is set up with `axis="x"`, `far_y=True`, `far_x=False`.
      - The origins (azimuth 0, CRS `EPSG:32616`) are: ex5 (0, 30), ex2 (30, 30), ex3 (60, 30), ex4 (0, 60), ex1 (30, 60) and ex6 (60, 0).
      - The mosaic's pixels at least 0.5 m inside each grid equal that grid's own map sampled bilinearly at the same points, to 1e-4.
      - The block x 0–60, y 0–30 is NaN.
    - `test_real_neighbours_join_along_their_traverses`. In the same mosaic, take the pixel columns either side of the seams ex4|ex1, ex5|ex2 and ex2|ex3, where both are finite.
      - Each seam correlates with r ≥ 0.8 (§3 measured r ≈ 0.92 on the raw rows).
      - A failure here is reported as a possible layout, flip or direction error. It is never loosened to pass (spec §10).
- [ ] **Step 2: Run the core tier and watch the new tests fail.**
- [ ] **Step 3: Implement** `map.py`.
- [ ] **Step 4: Run the core + pure tier, lint and types.** Everything is green, the real-data tests ran, and nothing skipped.
- [ ] **Step 5: Commit and push.** `feat(mag): per-grid mag maps and the mosaic (M19a)`.

---

