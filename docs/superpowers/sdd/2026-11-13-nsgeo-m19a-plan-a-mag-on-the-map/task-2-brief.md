### Task 2: Mag files in the site and the survey file (nsgeo-core)

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/geometry/grid.py` (`INSTRUMENTS`, `Grid.instrument`, `__post_init__`)
- Create: `packages/nsgeo-core/src/nsgeo/mag/file.py` (re-exported from `nsgeo.mag`)
- Modify: `packages/nsgeo-core/src/nsgeo/model/survey.py` (`Site.mag_files`, `.mag_setup`, `.mag_view`, `validate`)
- Modify: `packages/nsgeo-core/src/nsgeo/project.py`:
  - `MAG_SCHEMA_VERSION`, `READABLE_SCHEMA_VERSIONS`;
  - grid `instrument`;
  - `mag_files`, `mag_setup` and `mag_view` save and load;
  - `_COLOUR_SCOPES` gains `"mag"`.
- Test:
  - `tests/test_grid.py`;
  - `tests/test_mag_file.py` (new);
  - `tests/test_survey.py`;
  - `tests/test_project.py`, where `test_loads_schema_1_and_2_and_refuses_3` becomes `test_loads_schema_1_2_and_3_and_refuses_4`;
  - `tests/test_mag_real_files.py`.

**Interfaces:**
- Consumes: Task 1's `MagSetup`, `traverses`, `read_grad601`, `mark_missing`.
- Produces:

```python
# nsgeo/geometry/grid.py
INSTRUMENTS: tuple[str, ...] = ("gpr", "mag")
Grid.instrument: str = "gpr"     # last field; ValueError "instrument must be one of ('gpr', 'mag'), got {x!r}"

# nsgeo/mag/file.py
@dataclass(frozen=True, eq=False)
class MagFile:
    path: Path
    grid_id: str
    setup: MagSetup
    n_rows: int
    n_readings: int
    scales: tuple[float, ...]     # one per traverse; each finite and > 0
    shifts: tuple[float, ...]     # one per traverse, metres; each finite
    @classmethod
    def open(cls, path: Path, grid_id: str, setup: MagSetup) -> MagFile: ...   # reads once; scales all 1.0, shifts all 0.0
    def raw(self) -> np.ndarray: ...        # read_grad601, read-only, cached by (path, size, mtime_ns)
    def readings(self) -> np.ndarray: ...   # mark_missing(raw, setup.missing_run), read-only, cached likewise
    def traverses(self, grid: Grid) -> tuple[Traverse, ...]: ...
    def points(self, grid: Grid) -> tuple[np.ndarray, np.ndarray]: ...  # (m, 2) world, (m,) values: every finite reading
def clear_mag_cache() -> None: ...

# nsgeo/model/survey.py — Site gains
mag_files: list[MagFile] = field(default_factory=list)
mag_setup: MagSetup | None = None          # the setup the next import starts from (C5)
mag_view: dict[str, Any] = field(default_factory=dict)
# {"scope": "grid"|"site", "grid": mag grid id, "cell": float > 0,
#  "finish": {"method", "max_distance_spacings", "smooth_x_m", "smooth_y_m"}, "palette": str}; every key optional

# nsgeo/project.py
MAG_SCHEMA_VERSION = 3
READABLE_SCHEMA_VERSIONS = (SCHEMA_VERSION, CUTS_SCHEMA_VERSION, MAG_SCHEMA_VERSION)
```

**Survey file rules** (P8):
- **Schema.** A site with any `instrument == "mag"` grid or any mag file is version 3. Otherwise it is 2 with cuts and 1 without.
- **Grids.** A grid writes `"instrument": "mag"` only when it is a mag grid. A missing instrument loads as `"gpr"`, and an unknown one is a `ProjectError`.
- **Mag file paths** go through `line_key(..., allow_absolute=allow_absolute)`, as line paths do.
- **Loading a mag file.**
  - A missing file is a `ProjectError` worded as for a line.
  - An invalid setup is `ProjectError("invalid setup for mag file {path!r}: {exc}")`.
  - A correction row that is outside the file, or not a finite number, is a `ProjectError`.
- **Remembered choices.** `mag_setup` and `mag_view` are written whenever they are set.
  - `mag_setup` loads through `MagSetup.from_dict`, and anything it refuses reads as `None`.
  - `mag_view` loads through `_clean_mag_view(value, known_mag_grids)`, which keeps each key only when usable. Its finish fields are vetted by the same rules as `_clean_resolution`.

- [ ] **Step 1: Write the failing tests.**
  - `test_grid.py`:
    - `test_a_grid_is_gpr_unless_told_otherwise`.
    - `test_an_unknown_instrument_is_refused`.
  - `test_mag_file.py`:
    - `test_open_reads_the_shape_and_starts_uncorrected`: a (4, 16) file gives `n_rows, n_readings == 4, 16`, `scales == (1.0,) * 4` and `shifts == (0.0,) * 4`.
    - `test_points_skip_missing_readings_and_follow_the_placement`:
      - The setup is `MagSetup(readings_per_metre=4.0)`, with a run of 4 zeros on row 2, on the grid `Grid("M", (100.0, 200.0), 30.0, 2.0, 4.0, "EPSG:32616", 0.5, instrument="mag")`.
      - That gives 60 points, all 5.0.
      - The first 16 world points equal `grid.to_world(traverses(grid)[0].placement.local(16, 4.0))`.
    - `test_readings_are_read_only_and_reread_when_the_file_changes`: rewrite the file, then `os.utime(..., ns=...)` forward. The new values are read.
    - `test_corrections_must_match_the_traverses`: `dataclasses.replace(mag, scales=(1.0,))` raises `ValueError`.
  - `test_survey.py`:
    - `test_a_line_on_a_mag_grid_fails_validate`.
    - `test_a_cut_on_a_mag_grid_fails_validate`.
    - `test_a_mag_file_on_a_gpr_grid_fails_validate`.
    - `test_two_mag_files_on_one_grid_fail_validate`.
    - `test_a_mag_file_on_an_unknown_grid_fails_validate`.
    - Each matches its copy line.
  - `test_project.py`:
    - `test_a_site_with_mag_saves_as_schema_3_and_round_trips`:
      - The site has mag grid `M` and the file `data/a.dat` (4 × 16), with `shifts=(0.0, 0.1, 0.0, 0.0)`, `scales=(1.0, 1.0, 0.98, 1.0)`, a non-default `mag_setup`, and `mag_view={"scope": "site", "cell": 0.25}`.
      - The saved doc has `schema_version == 3` and `grids[0]["instrument"] == "mag"`.
      - `mag_files == [{"path": "data/a.dat", "grid_id": "M", "setup": setup.to_dict(), "corrections": {"1": {"travel_shift": 0.1}, "2": {"scale": 0.98}}}]`.
      - Loading gives back equal setup, scales, shifts, instrument, `mag_setup` and `mag_view`.
    - `test_a_site_without_mag_writes_no_mag_keys`: there is no `instrument` and no `mag_*` key, and the version is unchanged.
    - `test_loads_schema_1_2_and_3_and_refuses_4`.
    - `test_a_missing_mag_file_is_a_project_error`.
    - `test_an_unknown_instrument_is_a_project_error`.
    - `test_a_correction_for_a_traverse_the_file_lacks_is_a_project_error`.
    - `test_a_damaged_remembered_setup_or_view_reads_as_unset`:
      - `mag_setup = {"spacing_m": "wide"}` loads as `None`;
      - `mag_view = {"cell": -1, "scope": "everywhere", "grid": "nope", "palette": 3}` loads as `{}`.
    - `test_mag_colours_round_trip`: `slice_colours["mag"] == {"own": True, "style": "<qgis/>"}` survives a round trip.
  - `test_mag_real_files.py`:
    - `test_real_points_fill_the_grid`: each file on a 30 × 30 mag grid at the origin, azimuth 0, with `MagSetup()`.
    - Every world point lies in `[0, 30]²`.
    - The point count is `14400 - MISSING[name]`.
- [ ] **Step 2: Run the core tier and watch the new tests fail.**
- [ ] **Step 3: Implement** `Grid.instrument`, then `MagFile`, then `Site` and `validate`, then `project.py`.
- [ ] **Step 4: Run the core + pure tier, lint and types.** Everything is green, and the real-data tests ran.
- [ ] **Step 5: Commit and push.** `feat(mag): mag files in the site, grids by instrument, survey file schema 3 (M19a)`.

---

