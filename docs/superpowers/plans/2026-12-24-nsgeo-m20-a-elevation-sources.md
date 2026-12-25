# M20 Plan A: Elevation Sources, the Elevation Tab and Profiles Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One check box per grid draws its profiles in meters above sea level. The ground under each trace comes from a DEM layer or from the GPS altitude, and is stored in the project, so the project reopens the same without the DEM.

**This plan is Part A of three** (spec §11). Parts B and C get their own plans after Part A lands. B depends on measurements that Part A makes possible (elevation slices at the default 10 cm cell, spec §7.1), and both build on code that does not exist yet.

- **Part B, slices (spec §7):** the elevation axis; elevation slices read out of the time cube; the edge of the data and the fill; the Depth below ground / Elevation switch on the Slices page; positions in meters; Whole site in elevation, with the memory budget checked over all grids.
- **Part C, the rest (spec §8):** cuts from the lines and from the cube; surfaces hung after they are built; the 3-D view; GeoTIFF, saved cube (store version 3) and ParaView exports.

**Architecture:**
- **The core** (numpy only) gets two modules. `nsgeo.elevation` holds what is stored: a grid's `ElevationSetting` and a line's `Ground`. `nsgeo.ground` works the ground out: sampling, filling, smoothing, slope. It is handed a function that returns heights at points, so it never sees a raster file. `VelocityModel` gains the inverse of `depth_at`.
- **The session** gets one part, `session.elevation`. It writes settings and ground, reads the ground again whenever a line moves, and is the only place that says whether a line's ground still belongs to it.
- **The plugin** reads rasters in `elevation_rasters.py`. The Elevation tab is a class of its own, `ui/elevation_tab.py`, which `EditLinesDialog` places around its table.
- **A hung profile** is one image whose rows are elevations, drawn through today's `ViewTransform`, the way the Spectrum view draws rows of frequencies. The new `ui/hang.py` converts between (trace, time) and elevation. Everything stored stays a trace and a time.

**Tech Stack:** Python 3.9+, numpy (core); PyQt via `qgis.PyQt`, QGIS 3.40 to 4.x (plugin); pytest; the QGIS tier through `packages/nsgeo-qgis/scripts/qgis_tests.sh`.

**Spec:** `docs/superpowers/specs/2026-12-24-nsgeo-m20-topography-design.md`. The user approved it as written on 2026-12-24. Read §3, §4, §6, §9 and §12 first.

**Four pull requests from one branch line:**

| PR | Tasks | Spec | What a user sees |
|---|---|---|---|
| 1 | Tasks 1–6: the core | §6.1–6.4, §6.5 (slope, agreement) | nothing |
| 2 | Tasks 7–9: raster reader, session, moved lines | §6.1, §6.2, §6.6 | nothing |
| 3 | Tasks 10–14: the Elevation tab, the help page | §6.5, §9 | the tab; profiles do not change yet |
| 4 | Tasks 15–19: profiles and picks in elevation | §6.7, §11, §12 | profiles and picks |

Branch each from the previous one's merge into main. PRs 3 and 4 are walked through before the next starts.

## Global Constraints

- **The core has no Qt, no QGIS and no scipy** (`packages/nsgeo-core/tests/test_boundary.py`). It runs on Python 3.9: `from __future__ import annotations`, no `zip(strict=...)`, no `match`.
- **Public core modules:** a new one-level module needs a literal `__all__` and a section in `packages/nsgeo-core/README.md`; `test_public_api.py` compares the two. The plugin imports only names in an `__all__` (`tests/pure/test_plugin_boundary.py`).
- **A slot never raises.** It catches, logs, and reports. Every new `pyqtSignal` is connected (`tests/pure/test_no_orphan_signals.py`). Qt enums are fully qualified.
- **Unticked means unchanged.** A site with no elevation setting saves the same bytes as before, and no picture, file or number changes for a grid whose box is not ticked.
- **Picks, fits and positions are never changed by elevation.** `time_ns` stays the record. Turning the box off loses nothing.
- **`geoid_m` is never added or subtracted.** GPS ground is `alt_m` minus the antenna height (spec §6.3).
- **No network request.** A raster served over a network is listed and cannot be chosen.
- **No real coordinates, DEM file names or survey values** in committed tests or docs. Tests build small rasters and use the synthetic sites in `tests/qgis/conftest.py` and `plugin_testing.py`.
- **Values from the spec:** fill distance starts at 2.0 m; smoothing reaches 1 m (raster) and 2 m (GPS) either side; stored ground rebuilds within 1 mm; steep is 10% over about 3 m; the source disagreement warning is above 0.25 m; a difference above 1 mm is a pending change.
- **Axis text:** `m a.s.l.`. Wording quoted in the spec is used exactly.
- **Commands** below run from the repository root. `.venv` and `.venv-qgis` are described in `packages/nsgeo-qgis/README.md`, *Tests*; a new worktree may need them made first.
- **Every task ends green on:** the touched test files; `qgis_tests.sh packages/nsgeo-qgis/tests/qgis -m real_data` when a real-data test was touched; `ruff check .`; `ruff format --check .`; and the CI mypy set (the list in `.github/workflows/ci.yml`).

## Calls made in this plan (the user reviews these)

- **P1: The tab is built before the profiles.** After PR 3 a grid can be ticked and its ground is stored, but profiles change only in PR 4. No release is cut between them.
- **P2: Whether a line has moved is told from what places it, not from its positions.** Each stored ground carries a stamp: a hash of the numbers that place the line (placement, grid origin and azimuth, wheel scale) and of the source settings. No tolerance is needed, and an undone move makes the ground valid again.
- **P3: A gap between RTK fixes is not bridged beyond the fill distance.** A trace farther than the fill distance along the walk from every RTK-fixed altitude counts as having none of its own, so a long dropout is not given a straight-line ground. Such a trace, between its line's first and last RTK-fixed altitudes, is filled only from other lines' ground, never from its own line's. The spec only says "interpolated between fixes".
- **P4: Where one of the four cells around a trace has no data** but the trace's own cell does, the other cells share its weight.
- **P5: The straight-line fit is worked out every 0.1 m along the line** and joined by straight lines between. It is about five times faster than at every trace and meets the same limits (checked with synthetic data: break 1.57 cm and 3.16 cm, GPS noise 1.0 cm and 0.6 cm).
- **P6: The slope is the steepest direction of a plane** fitted to all ground within 1.5 m of a point, on every line. That covers along and between lines at once. Where lines are farther apart than 1.2 m, the radius is 1.25 × the grid's line spacing. The fit uses only directions in which the nearby ground's points spread by at least 0.1 m RMS (root mean square), so a lone line's small sideways wander is not read as slope.
- **P7: The project stores the raster's absolute path and matches by path only.** A raster moved or renamed reads "(not loaded)" until it is chosen again. A same-named file elsewhere is never used in its place.
- **P8: The setting also stores the datum text** ("NAVD88 height"), so the tab, and later Part C's exports, can name it when the raster is not loaded.
- **P9: Applying is two steps in the session:** the placements, then the elevation. Each is all or nothing by itself.
- **P10: The reads run under a wait cursor,** not in the background. Smoothing and slope for 40 synthetic lines took about 0.2 s together. PR 3's walkthrough times the whole tab on Grid 1, reading the raster included.
- **P11: On first ticking,** the source starts at the only raster that can be chosen, else at GPS altitude when it is usable and no raster can be, else at "Choose…", which Apply refuses.
- **P12: Apply to site leaves out a grid that has lines but no velocity,** and names it, because its box could not be ticked by hand.
- **P13: In elevation the picture repeats samples and never blends them.** A row shows the sample whose time is there, exactly as the time view does, so a click means the same sample in both.
- **P14: A line with no usable ground is drawn before the hang,** with a caption that says why, instead of as an empty picture.
- **P15: The axis captions lose their menu mark in elevation,** and a press on an axis does nothing, because there is no other unit to offer.
- **P16: While a velocity dialog reviews saved fits,** the profile is also shown before the hang. The spec names Velocity mode only.

## Review Focus

1. **A project reopened on another computer, without the DEM, and a line then moved.** The other lines still draw in elevation from the stored ground. The moved line is left out, its note says "moved since its ground was read", and the message bar names the raster. Pinned in Tasks 3 and 9.
2. **A DEM that covers only part of a grid, or whose no-data holes cross lines.** Covered traces hang; the others show the hatch, refuse a pick, and are counted in the line's note. No invented ground, no error. Pinned in Tasks 5 and 16.
3. **A tool switched on while zoomed in elevation, then a different line opened, then the tool switched off.** Every step shows a real window (no blank view, no window in nanoseconds read as elevations), and the first line returns to its elevation window. Pinned in Task 17.
4. **A raster in degrees, or in another CRS than the grid.** The fill distance is still in meters and the ground is right. A raster with no CRS cannot be chosen, with the reason. Pinned in Task 7.
5. **Two Edit lines tables open at once, with Apply to site pressed in one.** The other table shows the new state, or, if it had a pending elevation change, its Apply writes nothing over it and says why. Pinned in Task 12.

---

## PR 1

### Task 1: From depth back to time

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/velocity.py` (`VelocityModel`), `packages/nsgeo-core/README.md` (`nsgeo.velocity`)
- Test: `packages/nsgeo-core/tests/test_velocity.py`

**Interfaces:**
- Produces: `VelocityModel.time_at(self, depths_m: np.ndarray) -> np.ndarray`, the inverse of `depth_at`. Like it, a value above 0 uses the first layer, and NaN stays NaN.

- [ ] **Step 1: Write the failing tests.**
  - `test_time_at_inverts_depth_at_for_a_constant_velocity`: `constant(0.075).time_at([0.0, 0.75])` is `[0.0, 20.0]`.
  - `test_time_at_inverts_depth_at_through_layers`: for `VelocityModel(((0.0, 0.1), (10.0, 0.06), (30.0, 0.14)))` and `t = np.linspace(-5, 80, 500)`, `time_at(depth_at(t))` equals `t` within 1e-9. Layer tops are included in `t`.
  - `test_time_at_keeps_nan`.
- [ ] **Step 2: Run them.** `.venv/bin/python -m pytest packages/nsgeo-core/tests/test_velocity.py -q`. Expected: FAIL, no attribute `time_at`.
- [ ] **Step 3: Implement** with the layer tops' depths, as `depth_at` works them out, and `searchsorted` on them. Factor the shared tops array into one private method.
- [ ] **Step 4: Run** the file again. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(core): VelocityModel.time_at, the inverse of depth_at (#216)"`.

### Task 2: What is stored: the setting, the ground and its stamp

**Files:**
- Create: `packages/nsgeo-core/src/nsgeo/elevation.py`
- Modify: `geometry/grid.py` (`Grid`), `model/survey.py` (`Line`), `packages/nsgeo-core/README.md`
- Test: create `packages/nsgeo-core/tests/test_elevation.py`

**Interfaces:**
- Produces, in `nsgeo.elevation` (all in `__all__`):

```python
RASTER, GPS = "raster", "gps"
UNITS: dict[str, float] = {"m": 1.0, "us-ft": 1200 / 3937, "ft": 0.3048}
DEFAULT_FILL_M = 2.0
REBUILD_M = 0.001

@dataclass(frozen=True)
class ElevationSetting:
    on: bool = False
    source: str = RASTER
    raster_name: str = ""
    raster_path: str = ""
    unit: str = "m"
    datum: str = ""
    fill_m: float = DEFAULT_FILL_M
    antenna_m: float = 0.0
    def read_key(self) -> tuple: ...          # what the ground depends on
    def to_dict(self) -> dict[str, Any]: ...
    @classmethod
    def from_dict(cls, doc: dict[str, Any]) -> ElevationSetting: ...

@dataclass(frozen=True)
class Ground:
    n_traces: int
    source: str
    stamp: str
    runs: tuple[tuple[tuple[int, float], ...], ...]   # one per run of traces that have a ground
    filled: tuple[tuple[int, int], ...]               # inclusive trace ranges
    @classmethod
    def build(cls, values: np.ndarray, filled: np.ndarray, source: str, stamp: str) -> Ground: ...
    def at_traces(self) -> np.ndarray: ...            # (n_traces,), NaN where there is none
    def to_dict(self) -> dict[str, Any]: ...
    @classmethod
    def from_dict(cls, doc: dict[str, Any]) -> Ground: ...

def ground_stamp(line: Line, frames: Mapping[str, Grid], setting: ElevationSetting) -> str: ...
```

- Also `Grid.elevation: ElevationSetting | None = None` and `Line.ground: Ground | None = None`, each the last field.

- [ ] **Step 1: Write the failing tests** in `test_elevation.py`.
  - `test_a_setting_refuses_bad_values`: `ValueError` for an unknown source or unit, a negative or non-finite `fill_m`, a non-finite `antenna_m`.
  - `test_the_read_key_follows_only_what_the_ground_depends_on`:
    - For a raster: changing `on`, `datum`, `raster_name` or `antenna_m` leaves it equal. Changing `raster_path`, `unit` or `fill_m` changes it.
    - For GPS: `antenna_m` and `fill_m` change it; the raster fields and `unit` do not.
  - `test_the_ground_is_rebuilt_within_a_millimetre`: 862 traces, `166 + 0.077*d + 0.05*np.sin(d/1.7)` for `d = 0.018*i`. `max(abs(at_traces() - values)) <= 0.001`, and the runs hold fewer than 100 entries.
  - `test_a_gap_splits_the_runs_and_stays_a_gap`: NaN on traces 10–14 of 40 gives two runs, and NaN on exactly those traces.
  - `test_no_ground_at_all_is_an_empty_record`, and `test_a_run_of_one_trace`.
  - `test_what_is_in_memory_is_what_is_saved`: `Ground.from_dict(json.loads(json.dumps(g.to_dict())))` equals `g`, and its `at_traces()` is identical bit for bit.
  - `test_the_stamp_follows_what_places_the_line`:
    - For a tape line: offset, start, direction, scale, destagger, the grid's origin and its azimuth each change the stamp. Its label, the grid's velocity and the grid's size do not.
    - For a GPS line: destagger, `even`, `not_carries` and a fix's `alt_m` change it. Moving the grid does not.
    - The setting's `read_key()` changes it.
  - `test_an_integer_offset_stamps_as_a_float`: offsets `1` and `1.0` give one stamp (the file reads back floats).
- [ ] **Step 2: Run them.** `.venv/bin/python -m pytest packages/nsgeo-core/tests/test_elevation.py -q`. Expected: FAIL, no module.
- [ ] **Step 3: Implement.**
  - `build` thins each run by recursive splitting: keep both ends, then the trace farthest from the straight line between them, until none is off by more than 0.9 mm. Kept values are rounded to 0.1 mm, which leaves the total under 1 mm.
  - `at_traces` is `np.interp` per run.
  - `ground_stamp` is the SHA-1 hex digest of a JSON list: `n_traces`, `header.traces_per_metre`, `read_key()`, then the placement's numbers (each through `float`) and, for a `GridPlacement`, the grid's origin, azimuth and CRS.
  - `elevation.py` imports `Grid` and `Line` under `TYPE_CHECKING` only, as `velocity.py` does, because both import it.
- [ ] **Step 4: Run** the file, `test_public_api.py`, `test_boundary.py` and `test_survey.py`. Expected: PASS. Then ruff and mypy.
- [ ] **Step 5: Commit.** `git commit -m "feat(core): a grid's elevation setting and a line's stored ground (#216)"`.

### Task 3: The project file

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/project.py` (`_grid_to_dict`, `_grid_from_dict`, `save_site`, `load_site`, the version constants)
- Test: create `packages/nsgeo-core/tests/test_project_elevation.py`, shaped like `test_project_antsep.py`

**Interfaces:**
- Consumes: Task 2.
- Produces: `ELEVATION_SCHEMA_VERSION = ANTENNA_SEP_SCHEMA_VERSION + 1` (9), in `READABLE_SCHEMA_VERSIONS`. The grid key `"elevation"` and the line key `"ground"`, written only when set.

- [ ] **Step 1: Write the failing tests.**
  - `test_a_site_without_elevation_saves_the_same_bytes`: a site using cuts, a GPS line and an antenna separation saves with no `"elevation"` or `"ground"` key and its version is 8.
  - `test_a_setting_saves_as_version_9_and_comes_back_equal`: true with `on=False` as well, and for a grid that has a setting and no ground.
  - `test_the_ground_and_its_stamp_survive_a_save_and_reopen` (Review Focus 1): build with `ground_stamp`, save, load, and assert that the loaded line's `ground` is equal and that `ground_stamp` of the loaded line and grid equals `ground.stamp`. Once for a tape line, once for a GPS line that has a fix without a position.
  - `test_a_ground_for_another_number_of_traces_is_dropped_and_noted`: the file now holds 30 traces, the record 40. `line.ground is None`, and `site.load_notes` has "L0.DZT: its stored ground was for 40 traces, and the file holds 30, so it was dropped."
  - `test_a_malformed_setting_or_ground_is_refused`: `ProjectError` naming the grid or the line, for a unit `"yd"`, a non-finite height, runs out of order, and a list where an object belongs.
- [ ] **Step 2: Run them.** `.venv/bin/python -m pytest packages/nsgeo-core/tests/test_project_elevation.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** The new version is the first branch of `save_site`'s ladder, taken when any grid has a setting. A `ground` is written as `{"source", "stamp", "n_traces", "runs", "filled"}`.
- [ ] **Step 4: Run** the file plus `test_project.py`, `test_project_antsep.py` and `test_schema.py`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(core): save elevation settings and ground, schema version 9 (#216)"`.

### Task 4: Sampling, filling and smoothing

**Files:**
- Create: `packages/nsgeo-core/src/nsgeo/ground.py`
- Test: create `packages/nsgeo-core/tests/test_ground.py`

**Interfaces:**
- Produces:
  - `bilinear(cells: np.ndarray, cols: np.ndarray, rows: np.ndarray) -> np.ndarray`. `cols` and `rows` are in cells, 0 at the center of the first cell. NaN where the point's own cell is NaN or outside.
  - `nearest_within(points: np.ndarray, sources: np.ndarray, values: np.ndarray, limit_m: float) -> np.ndarray`. The value of the nearest source, NaN beyond `limit_m`. A source exactly at the limit counts.
  - `smooth_ground(distance_m: np.ndarray, ground_m: np.ndarray, reach_m: float) -> np.ndarray`. NaN stays NaN and takes no part.
  - `RASTER_REACH_M = 1.0`, `GPS_REACH_M = 2.0`.

- [ ] **Step 1: Write the failing tests.**
  - `test_bilinear_is_exact_on_a_plane_and_at_cell_centers`.
  - `test_bilinear_needs_the_points_own_cell`: a NaN own cell gives NaN; a NaN neighbor gives the weighted mean of the other three (P4); outside the raster gives NaN.
  - `test_nearest_within_honors_the_limit`: sources at 1.0 m and 3.0 m, limit 2.0. Also with 60 000 points and 60 000 sources, under 5 s.
  - `test_smoothing_keeps_a_steady_slope`: a plane rising 7.7% sampled by `bilinear` from 1 m cells along a slanted 15.5 m line of 862 traces comes back within 1 mm, ends included.
  - `test_smoothing_halves_gps_noise`: seed 1, 150 lines, fixes every 0.6 m on an 8% slope. The error's standard deviation is at most 1.2 cm for errors of 2 cm, and at most 0.7 cm for errors of 1 cm.
  - `test_a_sudden_break_is_rounded_within_the_limits`: a 10% change of slope is off by at most 2.0 cm at `RASTER_REACH_M` and 3.5 cm at `GPS_REACH_M`.
  - `test_smoothing_steps_over_gaps_and_standing_still`: NaN in, NaN out at the same traces, with the rest finite. 50 traces at one distance give their mean.
- [ ] **Step 2: Run them.** `.venv/bin/python -m pytest packages/nsgeo-core/tests/test_ground.py -q`. Expected: FAIL, no module.
- [ ] **Step 3: Implement.**
  - `smooth_ground` evaluates the fit at points 0.1 m apart along the line, plus its end, then interpolates to the traces (P5). At a point `p`, with `u = distance - p` and `w = (1 - |u/reach|**3)**3` inside the reach:

```python
sw, su, suu = w.sum(), (w * u).sum(), (w * u * u).sum()
sg, sug = (w * g).sum(), (w * u * g).sum()
det = sw * suu - su * su
value = sg / sw if det <= 1e-9 * sw * sw else (suu * sg - su * sug) / det
```

  - A point with no ground inside its reach is left out before the interpolation to the traces.
  - `nearest_within` works through the points in chunks of 512 against the sources inside the chunk's bounding box widened by the limit.
- [ ] **Step 4: Run** the file again. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(core): sample, fill and smooth the ground along a line (#216)"`.

### Task 5: The ground of a whole grid, from a raster or from GPS

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/ground.py`, `geometry/track.py`, `packages/nsgeo-core/README.md`
- Test: `packages/nsgeo-core/tests/test_ground.py`, `tests/test_track.py`

**Interfaces:**
- Consumes: Tasks 2 and 4; `Line.trace_coords`, `TrackPlacement._path`.
- Produces:

```python
#: (n, 2) points, their CRS and the fill distance -> heights in the raster's own unit
#: (NaN where none) and which of them came from a neighboring cell.
RasterReader = Callable[[np.ndarray, str, float], tuple[np.ndarray, np.ndarray]]

@dataclass(frozen=True, eq=False)
class GroundRead:
    values: np.ndarray   # smoothed, meters; NaN where the trace has none
    filled: np.ndarray   # bool
    @property
    def covered(self) -> bool: ...   # some trace has a ground

def gps_problem(lines: Iterable[Line]) -> str: ...   # "" when GPS altitude can be used
def read_grounds(
    lines: Mapping[str, Line],
    frames: Mapping[str, Grid],
    setting: ElevationSetting,
    raster: RasterReader | None = None,
) -> dict[str, GroundRead]: ...
```

- Also `TrackPlacement.walked(self, n_traces: int, header: RadarHeader) -> np.ndarray`: `distance_along` without the destagger.

- [ ] **Step 1: Write the failing tests.** Lines are synthetic, on a grid at (500, 700).
  - `test_raster_heights_are_converted_to_meters`: the reader returns 100.0 everywhere with unit `"us-ft"`; every value is 100 × 1200/3937. `antenna_m = 1.5` changes nothing.
  - `test_a_line_partly_off_the_raster` (Review Focus 2): the reader has none for traces 0–5 and fills 6–8. `values` is NaN on 0–5 only, `filled` is true on 6–8 only.
  - `test_a_line_with_no_distance_axis_gets_no_ground`: `traces_per_metre = 0` on a tape line gives an all-NaN read, not an error.
  - `test_gps_ground_is_altitude_minus_the_antenna`: fixes with `alt_m = 200 + 0.08*m`, `geoid_m = -30`, antenna 1.5. Ground at `m` meters is `198.5 + 0.08*m` within 1 mm.
  - `test_gps_ground_belongs_to_the_place`: the same line with a destagger of 0.5 m reads the ground 0.5 m farther along.
  - `test_only_rtk_altitudes_are_used`: a quality-5 fix 3 m too high changes nothing, and neither does a quality-4 fix with no altitude.
  - `test_a_long_dropout_is_not_bridged` (P3): RTK fixes at 0–4 m and 12–16 m, fill 2 m. Traces from 6.1 to 9.9 m have no ground; those within 2 m of a fix do.
  - `test_a_neighbor_line_fills_a_long_dropout` (P3): the same line, with a second GPS line 0.5 m beside it that has RTK fixes throughout and a ground 1 m higher. Traces from 6.1 to 9.9 m take the second line's ground at the nearest place, and `filled` is true on them. Traces within 2 m of a fix keep their own line's ground.
  - `test_a_tape_line_takes_the_nearest_gps_ground`: a tape line 0.5 m from a GPS line is filled throughout. One 3 m away gets none.
  - `test_gps_problem_says_why`: no GPS line gives "no GPS lines on this grid"; GPS lines with fewer than two RTK altitudes each give "no line has two or more RTK-fixed altitudes"; a usable grid gives "".
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
  - The order for a raster is: read, convert the unit, smooth. For GPS: interpolate each line's own altitudes at its placed distance (`distance_along`, against `walked` at the fixes), smooth, then fill the rest with `nearest_within` from the lines' own ground, thinned to one source per 0.05 m. Filled values are not smoothed again.
  - A trace inside its own line's long dropout (between that line's first and last RTK-fixed altitudes, and farther than the fill distance from every one) is filled only from other lines' ground, never from its own line's. Traces past the ends of the fixes, and tape lines, fill from every line's ground, their own included.
  - The distance used to smooth is the running length of `trace_coords`, so it is defined for a line with carries.
- [ ] **Step 4: Run** both files. Expected: PASS. Then ruff and mypy.
- [ ] **Step 5: Commit.** `git commit -m "feat(core): read a grid's ground from a raster or from GPS altitude (#216)"`.

### Task 6: Slope, and how well two sources agree

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/ground.py`, `packages/nsgeo-core/README.md`
- Test: `packages/nsgeo-core/tests/test_ground.py`

**Interfaces:**
- Produces:
  - `STEEP = 0.10`, `SLOPE_SPAN_M = 3.0`, `DISAGREE_M = 0.25`.
  - `SteepStretch(first_m: float, last_m: float, steepest: float)`, a frozen dataclass.
  - `steep_stretches(xy: Mapping[str, np.ndarray], ground: Mapping[str, np.ndarray], along_m: Mapping[str, np.ndarray], *, spacing_m: float) -> dict[str, tuple[SteepStretch, ...]]`, by line key, only for lines that have one.
  - `Agreement(median_m: float, spread_m: float, n: int)` and `compare_sources(gps: Mapping[str, GroundRead], raster: Mapping[str, GroundRead]) -> Agreement | None`. GPS minus raster, over the traces where neither was filled. `spread_m` is the median distance from the median. None with fewer than 10 such traces.

- [ ] **Step 1: Write the failing tests.**
  - `test_a_gentle_plane_has_no_steep_stretch`: 9% in one direction.
  - `test_a_slope_between_the_lines_counts`: lines 0.5 m apart running level along contours of a 12% slope. Every line is steep over its whole length, `steepest` 0.12 ± 0.001.
  - `test_a_steep_part_is_located`: flat to 6 m, 15% from 6 to 10 m, flat after. One stretch per line, its ends within 0.75 m of 6 and 10, `steepest` 0.15 ± 0.01.
  - `test_noise_is_not_slope`: a flat ground with errors of 1 cm (standard deviation, seed 1), smoothed with `GPS_REACH_M`, has none.
  - `test_one_line_alone_uses_the_slope_along_it`, and `test_lines_farther_apart_than_the_span_still_see_each_other` (spacing 2.0 m, P6).
  - `test_a_lone_line_that_wanders_is_not_steep` (P6): one line whose traces wander sideways by 1 cm (standard deviation, seed 1). On flat ground with height errors of 1 cm, smoothed with `GPS_REACH_M`, it has no steep stretch. On an exact 12% slope along the line it is steep over its whole length, `steepest` 0.12 ± 0.001.
  - `test_sources_that_agree_and_that_do_not`: an offset of 0.03 m gives a median of 0.03. A filled trace is not compared. Nine traces give None.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Fit a plane by least squares at points 0.5 m apart along each line, from all ground within `max(SLOPE_SPAN_M / 2, 1.25 * spacing_m)`, sources thinned to one per 0.1 m. The fit uses only directions in which the nearby ground's points spread by at least 0.1 m RMS: take the SVD of the centered points and keep a direction when its singular value divided by the square root of the number of points is at least 0.1 m. A lone line then gets the slope along it, also when its traces wander sideways. Steep points next to each other form one stretch; stretches less than 1 m apart are joined.
- [ ] **Step 4: Run** the file. Expected: PASS. Then the whole core suite, ruff and mypy.
- [ ] **Step 5: Commit.** `git commit -m "feat(core): find steep ground and compare two ground sources (#216)"`.

**PR 1 boundary.** Nothing a user sees changes, so there is no walkthrough. Check on a copy of the Sunnyside site that `load_site` then `save_site` writes the same bytes on this branch as on main.

---

## PR 2

### Task 7: Reading rasters from the QGIS project

**Files:**
- Create: `packages/nsgeo-qgis/nsgeo_qgis/elevation_rasters.py`
- Test: create `packages/nsgeo-qgis/tests/qgis/test_plugin_elevation_rasters.py`

**Interfaces:**
- Consumes: `RasterReader`, `nearest_within`, `bilinear`; `norm_path` (`plugin_parts/exported_layers.py`).
- Produces:

```python
@dataclass(frozen=True)
class RasterChoice:
    layer_id: str
    name: str
    path: str
    problem: str        # "" when it can be chosen
    stated_unit: str    # a key of UNITS, or "" when not stated
    datum: str          # "" when not stated

def stated_unit(text: str) -> str: ...
def raster_choices(project: QgsProject) -> list[RasterChoice]: ...
def open_raster(project: QgsProject, setting: ElevationSetting) -> RasterReader | None: ...
```

- `open_raster` returns None when no usable layer has the setting's path.

- [ ] **Step 1: Write the failing tests.** A helper `tilted_dem(path, *, crs="EPSG:32616", cell=1.0, holes=(), unit="", nodata=-999999.0)` writes a small float32 GeoTIFF with GDAL.
  - `test_the_reader_matches_the_plane`: heights at 200 points within 1 mm of the plane.
  - `test_a_hole_takes_the_nearest_good_cell_within_the_distance`: a hole of 3 × 3 cells with fill 2.0 gives finite, `filled` heights. With fill 0.5, the hole's middle is NaN. A point 1.5 m past the raster's edge is filled at 2.0 and NaN at 1.0.
  - `test_another_crs` and `test_a_raster_in_degrees_fills_in_meters` (Review Focus 4): the same plane written in EPSG:32617 and in EPSG:4326 (cells of 1e-5 degrees). Heights agree within 2 cm, and the fill distance behaves as above.
  - `test_what_is_listed`:
    - Listed and choosable: a one-band local GeoTIFF.
    - Not listed: a three-band raster, a file with any `NSGEO_` metadata tag, and a file in a slice preview folder (`slice_dir_prefix`).
    - Listed with a problem: a `wms` layer, a `wcs` layer and a `/vsicurl/` path, each with "save it as a file first"; a raster with no CRS, with "it has no coordinate system".
  - `test_no_network_layer_is_ever_read`: patch the provider's `block` to fail the test, then call `raster_choices` with a WMS layer in the project.
  - `test_the_stated_unit`: a band unit of "US survey foot" gives `"us-ft"`, "metre" gives `"m"`, "ft" gives `"ft"`, "" and "counts" give "". A valid vertical CRS wins over the band's unit and gives the datum, for example "NAVD88 height".
  - `test_a_raster_that_is_gone_is_not_loaded`: removing the layer makes `open_raster` return None, and so does another file of the same name (P7).
- [ ] **Step 2: Run them.** `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_elevation_rasters.py -q`. Expected: FAIL, no module.
- [ ] **Step 3: Implement.**
  - Read through `layer.dataProvider().block(1, extent, columns, rows)`, with the extent snapped to whole cells, so the block holds the raster's own cells. `block.as_numpy()` is a masked array; masked becomes NaN. The provider applies the file's scale and offset.
  - Transform the points with `QgsCoordinateTransform` to `layer.crs().horizontalCrs()`, since a compound CRS would also change the heights.
  - The block covers the points' bounding box, widened by the fill distance: transform the points moved ±`fill_m` in the grid's CRS and take their box too. A block over 4 million cells is read as two halves of the points.
  - For a trace without a value, the good cells' centers go back to the grid's CRS and through `nearest_within`, so the distance is in meters.
  - The band's unit comes from GDAL (`GetUnitType`), the vertical CRS from `layer.crs().verticalCrs()`.
- [ ] **Step 4: Run** the file. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(qgis): list the project's rasters and read ground heights from one (#216)"`.

### Task 8: Elevation in the session

**Files:**
- Create: `packages/nsgeo-qgis/nsgeo_qgis/session_parts/elevation.py`
- Modify: `session.py` (the new part, two signals, the module docstring's list), `plugin.py` (`initGui`: hand over the raster opener, connect the notice to `self.message`)
- Test: create `packages/nsgeo-qgis/tests/qgis/test_plugin_session_elevation.py`

**Interfaces:**
- Consumes: Tasks 2, 5 and 7; `Skipped` and `CHANGED_ELSEWHERE` (`line_edit.py`).
- Produces, on `SiteSession`: `elevation: Elevation`, `elevation_changed = pyqtSignal()`, `elevation_notice = pyqtSignal(str)`. On `Elevation`:

```python
def set_raster_opener(self, opener: Callable[[ElevationSetting], RasterReader | None]) -> None: ...
def setting(self, grid_id: str) -> ElevationSetting | None: ...
def is_on(self, grid_id: str) -> bool: ...
def state(self, key: str) -> str: ...            # "off", "on", "moved" or "none"
def ground(self, key: str) -> np.ndarray | None: ...   # per original trace, only when "on"
def elevation_at(self, key: str, trace: int, time_ns: float) -> float | None: ...
def velocity_problem(self, grid_id: str) -> str: ...   # "" when the box can be ticked
def read(
    self, grid_id: str, setting: ElevationSetting,
    placements: Mapping[str, Placement] | None = None,
) -> dict[str, GroundRead] | None: ...           # None: the raster is not loaded
def apply(
    self, wanted: Mapping[str, ElevationSetting],
    seen: Mapping[str, ElevationSetting | None],
) -> ElevationOutcome: ...
def put_back(self, done: ElevationOutcome) -> ElevationOutcome: ...
```

- `ElevationOutcome` is frozen: `changed: tuple[str, ...]`, `skipped: tuple[Skipped, ...]`, `before` and `after: Mapping[str, ElevationSetting | None]`, `grounds_before: Mapping[str, Mapping[str, Ground | None]]`.

- [ ] **Step 1: Write the failing tests** on `site3`, with a fake opener that returns a plane.
  - `test_applying_stores_the_setting_and_the_ground`: every line on A has a ground whose `at_traces()` matches the plane within 1 mm. B is untouched. One `elevation_changed`, one dirty mark, no `lines_changed`, no `grids_changed`.
  - `test_the_ground_in_memory_is_the_one_a_reopened_site_has`: save, reopen with no opener set, and `ground(key)` is identical bit for bit.
  - `test_state_and_ground`: "off" with no setting and with the box off, "none" when no trace has a ground, "moved" when the stamp differs. `ground` is None in all of these.
  - `test_turning_off_keeps_everything_and_on_again_needs_no_raster`: with an opener that returns None, off then on gives the same ground.
  - `test_a_grid_changed_elsewhere_is_skipped`: `seen` no longer matches, so the grid is in `skipped` with `CHANGED_ELSEWHERE` and keeps its setting. A grid that is gone is skipped and named. The rest still apply.
  - `test_put_back_restores_settings_and_grounds`: across two grids, exactly the stored records. A line that moved since then is read again instead of getting a ground that is not its own.
  - `test_ticking_rebuilds_no_cube`: with a `SliceEngine` prepared on A, applying elevation starts no preparation and leaves its cube the same object.
  - `test_elevation_at`: ground minus `depth_at` with the line's `resolved_velocity`. None off the ground.
  - `test_velocity_problem`: a grid with neither a velocity nor a header dielectric says so.
  - `test_a_mag_grid_is_refused`: `ValueError`.
- [ ] **Step 2: Run them.** `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_session_elevation.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - `apply` computes every read before it changes anything, so a failed read leaves the site as it was. With `on=False`, or with no reader, it writes the setting and leaves the grounds.
  - Grids are swapped in the site's list directly, not through `replace_grid`, which re-registers every line and emits `grids_changed`. Lines go through `_replace_line`.
  - Cache `ground` and `state` by line object, as `_ruled` does.
  - `session_parts/elevation.py` imports no raster class. `plugin.py` passes `lambda s: open_raster(QgsProject.instance(), s)`.
- [ ] **Step 4: Run** the file, `test_plugin_session.py` and `tests/pure/test_no_orphan_signals.py`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(qgis): the session stores each grid's elevation setting and ground (#216)"`.

### Task 9: The ground follows a line that moves

**Files:**
- Modify: `session_parts/elevation.py`, `session.py` (`replace_grid`, `edit_lines`, `add_lines`), `session_parts/line_corrections.py` (`set_travel_shift`, `set_not_a_carry`)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_session_elevation.py`

**Interfaces:**
- Produces: `Elevation.follow(self, grid_ids: Iterable[str]) -> str`. For each ticked grid it reads the ground of the lines that no longer match their stamp; on a GPS grid, of every line. It emits nothing and returns the text for the message bar, or "". Callers call it after the placements change and before their signals, then emit `elevation_notice` with a non-empty text.

- [ ] **Step 1: Write the failing tests.** `ROUTES` is a parameter list, one entry per route: an offset edit, a flip, a scale and a destagger through `edit_lines`; `replace_grid` with a new origin, a new azimuth, and a new length that moves reversed lines; `move_lines`; `set_travel_shift`; `set_not_a_carry`; `add_lines`.
  - `test_the_ground_is_read_again_in_the_same_step[route]`: inside a slot connected to `lines_changed`, the moved line's `state` is "on" and its ground matches the plane at its new position within 1 mm.
  - `test_without_the_raster_a_moved_line_is_left_out[route]` (Review Focus 1): after a reopen with no opener, the moved line is "moved", lines that did not move are still "on", and one `elevation_notice` names the raster and the lines: "Load Hill DEM to read the ground of 1 moved line (L01); until then it is left out of the elevation view."
  - `test_moving_back_makes_the_ground_valid_again`.
  - `test_moving_onto_an_unticked_grid_and_onto_one_with_another_source`: "off" on the first. On the second, the ground comes from that grid's own raster.
  - `test_a_gps_grid_needs_no_raster`: moving the GPS line that filled a tape line changes the tape line's ground too, with no notice.
  - `test_an_unticked_grid_reads_nothing`: the opener is not called, and a velocity change through `apply_grid_velocity` does not call it on a ticked grid either.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** `edit_lines` passes the old and the new grid ids of the lines it changed.
- [ ] **Step 4: Run** the file, `test_plugin_session_bulk.py`, `test_plugin_session_gps_grids.py` and `test_plugin_trim_session.py`. Expected: PASS. Then ruff and mypy.
- [ ] **Step 5: Commit.** `git commit -m "feat(qgis): read the ground again whenever a line moves (#216)"`.

**PR 2 boundary.** Nothing a user sees changes yet, because nothing can tick a grid. Whole suites on CI; no walkthrough.

---

## PR 3

### Task 10: The Elevation tab shows the ground

**Files:**
- Create: `packages/nsgeo-qgis/nsgeo_qgis/elevation_text.py` (no Qt), `packages/nsgeo-qgis/nsgeo_qgis/ui/elevation_tab.py`
- Modify: `ui/edit_lines_dialog.py`, `.github/workflows/ci.yml` (add `elevation_text.py` to the mypy list)
- Test: create `packages/nsgeo-qgis/tests/pure/test_pure_elevation_text.py` and `packages/nsgeo-qgis/tests/qgis/test_plugin_edit_lines_elevation.py`

**Interfaces:**
- Consumes: Tasks 7 and 8; `velocity_source` as the profile's label uses it; `busy_cursor`, `guard_wheel`.
- Produces:
  - `elevation_text.ground_note(read: GroundRead, along_m: np.ndarray, source: str) -> str` and `elevation_text.velocity_line(grid_id: str, v_m_ns: float | None, from_header: bool, datum: str) -> str`.
  - `ElevationTab(session: SiteSession, grid_id: str, parent: QWidget)`, a `QObject` with:
    - the widgets `top` and `bottom`, and `on_box`, `apply_site_button`, `source_combo`, `unit_combo`, `fill_spin`, `antenna_spin`, `velocity_label`, `status_label`;
    - `changed = pyqtSignal()`;
    - `show_for(placements: Mapping[str, Placement]) -> None`, `wanted() -> ElevationSetting | None`, `cells(key: str) -> dict[str, str]` with the keys `low`, `high`, `rise` and `note`.
  - In the dialog: `TAB_ELEVATION = "elevation"`, title "Elevation", and the columns `COL_GROUND_LOW`, `COL_GROUND_HIGH`, `COL_RISE`, `COL_GROUND_NOTE` after `COL_NOTE`, with the headers "Ground low (m)", "Ground high (m)", "Rise (m)", "Note".

- [ ] **Step 1: Write the failing tests.**

  Without Qt:
  - `test_ground_notes`: "No DEM under 3 traces at 14.8–15.5 m: nearest used"; "No DEM within the fill distance under 6 traces at 0–1.2 m: left out"; both joined by "; "; "No GPS altitude" in place of "No DEM" for GPS; four separate stretches name two and end "and 2 more"; a line with no ground at all says "No DEM under this line: left out".
  - `test_velocity_lines`: "Depth to elevation uses Grid1's velocity, 0.0751 m/ns. Datum: NAVD88 height."; from the header, it adds "It comes from the first line's header; set a grid velocity for better depths."; with no datum it ends "Datum not stated."

  In QGIS, on `test_plugin_edit_lines_dialog._site` with a `tilted_dem` layer in the project:
  - `test_the_tab_comes_last_and_only_on_a_radar_grid`: tab names end with "elevation", after "gps" when that is there. A mag grid has none.
  - `test_the_columns`: exactly Label, Dir, Length, Ground low, Ground high, Rise, Note are visible. The other tabs show what they did.
  - `test_the_box_greys_the_rest`: with the box off, everything but `on_box` and `apply_site_button` is disabled. The tab is usable with no row selected.
  - `test_the_first_source` (P11): one raster, two rasters, none with usable GPS altitude, and none at all.
  - `test_choosing_a_source_fills_the_table_and_stores_nothing`: low, high and rise to 2 decimals. Rise is the last trace's ground minus the first's. `session.dirty` stays False.
  - `test_the_table_shows_pending_placements`: an offset changed on Fix placement changes this tab's ground before any Apply.
  - `test_gps_shows_the_antenna_box`: "GPS antenna height above the ground (m)" is visible only with GPS altitude chosen. Blank reads as 0. Heights are in is hidden then. GPS altitude is greyed with the text of `gps_problem` when unusable.
  - `test_a_network_layer_is_listed_and_greyed`.
  - `test_a_raster_that_is_not_loaded`: the combo reads "Hill DEM (not loaded)", the table shows the stored ground, the unit and fill boxes are greyed, and the check box still works.
  - `test_no_velocity_no_box`: the box is disabled with a tooltip saying why.
  - `test_a_moved_line_says_so`: its note is "moved since its ground was read".
- [ ] **Step 2: Run them.** `.venv/bin/python -m pytest packages/nsgeo-qgis/tests/pure/test_pure_elevation_text.py -q` and `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_edit_lines_elevation.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - The dialog puts `top` between the tab bar and the table, shown only on this tab, and `bottom` in `self.panel` as this tab's page. That is the approved mockup's order.
  - `_update_panel` disables the panel when no row is selected. This tab is left out of that rule.
  - `show_for` runs when the tab is first shown, when a placement changes while it is shown, and when a control changes. It reads under `busy_cursor` and keeps the last result by (`read_key()`, placements).
  - `fill_spin` is 0–50 m in steps of 0.5. Meters along a line are the ones its profile shows: the ruler's where `Line.ruled` gives one, else `distance_along`.
- [ ] **Step 4: Run** both files, all `test_plugin_edit_lines_*.py` and `test_pure_edit_lines_panel.py`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(qgis): an Elevation tab in Edit lines shows the ground under each line (#216)"`.

### Task 11: Apply, OK and Cancel

**Files:**
- Modify: `ui/elevation_tab.py`, `ui/edit_lines_dialog.py` (`_redraw`, `_render`, `_update_apply`, `_write`, `_after_apply`, `accept`, `_put_back`), `plugin_parts/line_edits_flow.py` (`finished`)
- Test: `test_plugin_edit_lines_elevation.py`

**Interfaces:**
- Consumes: `Elevation.apply`, `Elevation.put_back`.
- Produces: `ElevationTab.pending: bool`, `ElevationTab.changes_text() -> str`, `ElevationTab.write() -> ElevationOutcome | None`, `ElevationTab.put_back() -> ElevationOutcome | None`; `EditLinesDialog.summary() -> str`, which `finished` reports in place of `outcome.message()`.

- [ ] **Step 1: Write the failing tests.**
  - `test_apply_writes_and_the_table_stays_open`: the setting and grounds are stored, the tab's dot clears, and the status line starts "Applied:" and names the correction.
  - `test_a_placement_and_the_elevation_in_one_apply`: a line shifted by 1 m and the box ticked. Its stored ground is the one at the new place, and its state is "on".
  - `test_ticking_with_no_source_is_refused`: Apply writes nothing and the status says "Choose where the ground comes from."
  - `test_cancel_after_apply_puts_the_ground_back`: the setting, every ground and every placement are equal to those before opening, with a line that had moved in the same Apply. Also when only elevation was applied.
  - `test_cancel_skips_a_grid_changed_elsewhere`: it is named in the message.
  - `test_an_edited_dem_is_a_pending_change`: raise the DEM by 2 mm on disk, reopen the dialog, open the tab. The dot shows, and the status says "The ground differs from the stored one on 4 lines." Raised by 0.5 mm, there is neither. Before the tab is opened, nothing is read.
  - `test_a_moved_line_is_read_again_when_the_raster_is_back` (Review Focus 1): a line in state "moved", its raster loaded again. Opening the tab shows the dot, and Apply makes the state "on".
  - `test_ok_with_only_an_elevation_change_reports_it`: the message bar does not say "nothing changed".
  - `test_closing_the_site_with_the_table_open`: Apply refuses with the dialog's own text.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** `_write` writes the placements, then the elevation (P9). `_put_back` does the same in that order, so the stored records are the last thing written.
  - The 1 mm comparison is between two stored forms: `Ground.build(...)` of the new read against the line's `ground`, both through `at_traces()`. Comparing the raw read would add the thinning's own error of up to 1 mm.
  - A line that is "moved" always counts as different.
- [ ] **Step 4: Run** the file, `test_plugin_edit_lines_apply.py` and the test files that use `LineEditsFlow`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(qgis): the Elevation tab applies, and Cancel puts the ground back (#216)"`.

### Task 12: Apply to site

**Files:**
- Modify: `session_parts/elevation.py`, `elevation_text.py`, `ui/elevation_tab.py`
- Test: `test_plugin_session_elevation.py`, `test_pure_elevation_text.py`, `test_plugin_edit_lines_elevation.py`

**Interfaces:**
- Produces:
  - `SitePlan`, frozen: `wanted: Mapping[str, ElevationSetting]`, `seen: Mapping[str, ElevationSetting | None]`, `uncovered: tuple[str, ...]`, `no_velocity: tuple[str, ...]`, `replaced: tuple[tuple[str, str], ...]` (grid id, its present source).
  - `Elevation.plan_site(self, grid_id: str, setting: ElevationSetting) -> SitePlan`.
  - `elevation_text.site_text(plan: SitePlan, setting: ElevationSetting) -> str`.

- [ ] **Step 1: Write the failing tests.**
  - `test_turning_the_site_on`: A and B on the DEM, C off it, plus an empty grid D and a mag grid. `wanted` holds A, B and D; `uncovered` is C; the mag grid appears nowhere. A grid with one covered trace is covered.
  - `test_turning_the_site_off_changes_only_the_box`: every grid that has a setting keeps its own source, unit, fill, antenna height and ground. A grid with no setting still has none.
  - `test_gps_to_the_site`: grids without usable GPS altitude are uncovered.
  - `test_the_words`: "Apply to site: on Apply or OK, 11 of 12 grids will correct for elevation from Hill DEM. Grid10 lies outside this raster and stays as it was."; "Apply to site: on Apply or OK, elevation correction will be off on all 12 grids."; a replaced source adds "Grid4 changes from GPS altitude to this raster."; a grid with no velocity adds "Grid7 has no velocity and stays as it was."
  - In the dialog:
    - `test_nothing_is_written_until_apply`.
    - `test_changing_the_tab_cancels_the_copy`: any control; the status says "Apply to site was canceled because the tab changed. Press it again."
    - `test_the_button_works_with_the_box_off`.
    - `test_cancel_puts_back_every_grid_the_copy_reached`.
    - `test_a_second_open_table` (Review Focus 5): with tables open on A and B, applying to the site from A updates B's tab. If B had a pending elevation change, B's Apply is skipped with `CHANGED_ELSEWHERE`, and the site keeps what A wrote.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** The plan is made when the button is pressed and kept until Apply, OK or a change. The tab listens to `elevation_changed` and reads its grid's setting again when it has nothing pending.
- [ ] **Step 4: Run** the three files. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(qgis): Apply to site turns elevation on or off for every grid (#216)"`.

### Task 13: The checks the tab makes: unit, agreement, slope, sketch

**Files:**
- Modify: `elevation_text.py`, `ui/elevation_tab.py`, `ui/edit_lines_dialog.py`, `plugin_parts/line_edits_flow.py`
- Test: `test_pure_elevation_text.py`, `test_plugin_edit_lines_elevation.py`

**Interfaces:**
- Consumes: Task 6.
- Produces: `unit_text(median_raw: float, unit: str) -> str`, `agreement_text(a: Agreement) -> tuple[str, bool]` (the text, and whether it is a warning), `slope_text(steep: Mapping[str, tuple[SteepStretch, ...]], labels: Mapping[str, str]) -> str`; on the tab `unit_label`, `agreement_label`, `slope_label` and `sketch`; `EditLinesDialog.notice = pyqtSignal(str)`, which the flow puts on the message bar as a warning.

- [ ] **Step 1: Write the failing tests.**
  - `test_a_raster_that_says_feet_is_read_both_ways`: a raw median of 166.2 with "us-ft" stated reads "Read as US survey feet: 50.7 m. Read as meters: 166.2 m." It shows whenever the raster states feet, whichever unit is chosen, and not when it states meters. With nothing stated, the box is at meters and the label says "unit not stated".
  - `test_a_dem_labeled_feet_that_holds_meters`: choosing meters stores 166 m, not 50 m, and it stays so after a save and a reopen.
  - `test_agreement`: "GPS altitude reads 0.03 m above this raster (half the traces within 0.02 m)", no warning; "below" for a negative median; at −1.62 m a warning that names "another vertical datum, a missing antenna height, or a raster in feet". At exactly 0.25 m there is none.
  - `test_agreement_needs_both_sources`: with GPS altitude chosen, the comparison is against the last raster chosen on the grid. With none, or not loaded, the label is hidden.
  - `test_slope_words`: "Slope passes 10% on L33–L40, 2–6 m along (steepest 15%)." Neighboring labels are grouped in table order, separate ones listed ("L03, L07"), and the stretch is the widest over the lines named. No steep line gives "".
  - `test_a_steep_line_says_so_in_its_note`: "slope over 10% at 2–6 m", after any ground note.
  - `test_apply_says_the_slope_once_on_the_message_bar`: one `notice` for one Apply; none when the box is off; none again from OK with nothing pending. With Apply to site, it names the grids: "Slope passes 10% on 3 grids: Grid1, Grid2, Grid8."
  - `test_the_sketch_follows_the_selected_line`: it holds the first selected row's distances and ground, breaks at a gap, and paints without an error for a line with no ground.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** `sketch` is a small `QWidget` in `elevation_tab.py`, 90 px tall, with its low and high elevations and its length labeled. Filled stretches are dashed.
- [ ] **Step 4: Run** both files. Expected: PASS. Then ruff and mypy.
- [ ] **Step 5: Commit.** `git commit -m "feat(qgis): the Elevation tab warns about slope, units and datums (#216)"`.

### Task 14: The help page

**Files:**
- Create: `docs/guide/adding-a-dem.md`
- Modify: `docs/guide/getting-started.md` (*Fixing lines after import*), `README.md` (*In progress*, *Next, in order*)
- Test: `packages/nsgeo-qgis/tests/pure/test_release_docs.py`

- [ ] **Step 1: Write the failing test** `test_the_dem_page_covers_what_the_spec_asks`: the page exists, is linked from the getting-started guide, its relative links resolve, and it contains "3DEP", "US survey foot", "vertical datum" and "does not download".
- [ ] **Step 2: Run it.** `.venv/bin/python -m pytest packages/nsgeo-qgis/tests/pure/test_release_docs.py -q`. Expected: FAIL.
- [ ] **Step 3: Write the page** (spec §9), in the guide's style: finding a DEM (USGS 3DEP for the United States), downloading it in a browser, adding it to QGIS, checking its unit and vertical datum in Layer Properties, choosing it in the Elevation tab. Two notes: a USGS file can be labeled in feet while its values are meters, and how the tab shows it; and nsgeo does not download a DEM because the request would give away the site's location. In the getting-started guide, add **Elevation** to the list of tabs with what each control does, GPS altitude and the antenna height included. In the README, M20 moves to *In progress* with its three parts.
- [ ] **Step 4: Run** the test again. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "docs: adding a DEM, and the Elevation tab (#216)"`.

**PR 3 boundary.** Walkthrough on a new QGIS profile, with a copy of the Sunnyside site and the DEM saved outside this repository, in Firstmate's `data/nsgeo-216-gather/dem/`. Never open the original site folders. Two of its grids have their files on a network share; if it is not mounted, use a copy of the project file without those grids.
1. Edit lines on Grid 1, Elevation tab, tick, choose the DEM. The tab shows both readings of "US survey foot"; choose meters. Low and high are near 166 m, and the slope warning shows. Time the first fill of the table (P10).
2. Apply, Cancel, and look again: nothing remains. Apply and OK, save, remove the DEM layer, reopen: "(not loaded)", the same numbers.
3. Apply to site on, then off. Read the status line against the grids the DEM covers.
4. With the DEM removed, shift one line and apply: the message bar names the DEM, and the line's note says it moved. Load the DEM, open the tab, apply: it is back.

---

## PR 4

### Task 15: Between time and elevation

**Files:**
- Create: `packages/nsgeo-qgis/nsgeo_qgis/ui/hang.py` (numpy only)
- Modify: `.github/workflows/ci.yml` (mypy list)
- Test: create `packages/nsgeo-qgis/tests/pure/test_pure_hang.py`

**Interfaces:**
- Consumes: `VelocityModel.depth_at`, `time_at` (Task 1).
- Produces:

```python
@dataclass(frozen=True, eq=False)
class Hang:
    """A record hung from its ground. `down` is minus the elevation, so it grows down the
    screen as time does and fits `ViewTransform` unchanged."""
    ground: np.ndarray        # per original trace, NaN where there is none
    velocity: VelocityModel
    t0_ns: float
    dt_ns: float
    n_samples: int
    # worked out once: top_down, row_m, n_rows

    def down_of(self, traces: np.ndarray, times_ns: np.ndarray) -> np.ndarray: ...
    def time_of(self, trace: int, down: float) -> float | None: ...  # None off the record
    def picture(self, data: np.ndarray) -> tuple[np.ndarray, np.ndarray]: ...
        # (n_rows, n_traces) amplitudes, and True where there is no record (0.0 there)
    def same_as(self, other: Hang | None) -> bool: ...
```

- [ ] **Step 1: Write the failing tests.**
  - `test_a_level_reflector_comes_out_level`: under a ground of 8%, and under a curved one, a reflector at elevation 165.0 (its sample per trace found with `time_at`) lands within one row of 165.0 on every trace.
  - `test_time_to_elevation_and_back`: `time_of(i, down_of(i, t))` is `t` within 1e-6 ns, for a constant and a layered velocity.
  - `test_a_trace_between_two_is_interpolated`: `down_of(1.5, t)` is halfway between traces 1 and 2. NaN next to a trace with no ground.
  - `test_every_sample_is_shown_and_none_is_blended` (P13): with row numbers as the data and `t0_ns = 0`, the cells of each column that are not outside hold every sample number, in order, and no other value.
  - `test_what_is_outside_the_record`: rows above the ground, below the record, before time 0, and whole columns with no ground are True in the mask. `time_of` is None there.
  - `test_a_bad_sample_inside_the_record_is_not_outside`: a NaN sample gives NaN in the picture and False in the mask.
  - `test_the_picture_is_bounded`: 100 m of relief over 5000 traces gives at most 8192 rows, and still spans everything.
  - `test_the_whole_span`: the top is the highest ground, the bottom the lowest end of record, to within one row.
- [ ] **Step 2: Run them.** `.venv/bin/python -m pytest packages/nsgeo-qgis/tests/pure/test_pure_hang.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** `row_m` is the thinnest sample: the slowest layer's velocity × `dt_ns` / 2, made coarser only when that would pass 8192 rows. A row takes the sample `floor((t - t0_ns) / dt_ns)` at its center, which is the rule `ViewTransform.sample_index_at` uses.
- [ ] **Step 4: Run** the file. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(qgis): convert a profile between time and elevation (#216)"`.

### Task 16: The profile view draws a hung line

**Files:**
- Modify: `ui/profile_view.py`, `render/qimage.py` (`RadargramImage`)
- Test: create `packages/nsgeo-qgis/tests/qgis/test_plugin_profile_elevation.py`

**Interfaces:**
- Consumes: Task 15.
- Produces: `ProfileView.set_hang(self, hang: Hang | None) -> None` and `ProfileView.elevation_mode: bool`; `RadargramImage(..., outside: np.ndarray | None = None)`, whose True cells are transparent, kept by `with_display` and `with_radargram`. Past `max_width`, where columns are averaged in blocks, a cell is transparent when more than half of its columns are outside.
- In elevation the transform's `t0_ns` is `hang.top_down` and its `dt_ns` is `hang.row_m`, as Spectrum puts MHz there.

- [ ] **Step 1: Write the failing tests,** on a view 600 × 400 with a 7% ground from trace 0 to 99 and no ground on traces 90–99.
  - `test_both_axes_read_elevation`: captions are "m a.s.l." with no menu mark, tick labels are elevations, higher ones nearer the top, each at its own row within 1 px. A press on either axis emits no `axis_menu_requested` (P15).
  - `test_the_no_data_hatch_shows_above_the_ground_and_below_the_record`: grabbed pixels there are not from the color table. A NaN sample inside the record is still neutral grey.
  - `test_the_ground_is_drawn`: the line's color at the ground of trace 50, and nowhere over traces 90–99.
  - `test_picks_and_saved_curves_follow_their_trace`: a pick at (50, 20 ns) is drawn at `down_of(50, 20)`. A curve across traces with no ground is drawn as separate parts, and a pick there is not drawn and cannot be hit by `pick_at`.
  - `test_a_click_gives_back_the_time`: Shift+click where (50, 20 ns) is drawn emits `pick_requested(50, t)` with `t` within half a pixel's time of 20.
  - `test_a_click_off_the_record_records_nothing` (Review Focus 2): in the hatch above the ground, below the record, and over traces 90–99.
  - `test_the_read_out`: "5.05 m along (trace 50) · 20.00 ns · sample 40 · 0.75 m deep · 165.40 m a.s.l.", whatever the axis units were. Above the ground, "… · 166.40 m a.s.l. (above the ground)"; below the record, "(below the record)"; with no ground, "(no ground here)".
  - `test_a_depth_slice_band_follows_the_ground`: at trace 0 and trace 80 the band's top is 7% × their distance apart, and the band is at least `MIN_BAND_PX` thick.
  - `test_true_scale_in_elevation`: a meter down is as long as a meter along.
  - `test_a_mirrored_line_and_a_true_distance_axis`: the first four tests' positions hold for both.
  - `test_ctrl_click_starts_velocity_at_the_clicked_time`: the slot that answers `velocity_mode_requested` puts the view back in time. The fit point is at the clicked trace and time.
- [ ] **Step 2: Run them.** `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_profile_elevation.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** One private pair of methods, `_y_at(t, trace, time_ns)` and `_time_at(t, trace, y)`, replaces every direct `y_of_time` and `time_of_y` that stands for a radar time: `_centres`, the slice band, the pick and velocity clicks, the Ctrl+click carry. With no hang they are today's calls. `_ns_per_metre_at` returns 1.0 in elevation.
- [ ] **Step 4: Run** the file and every `test_plugin_profile_*.py`. Expected: PASS, with no change to the older tests.
- [ ] **Step 5: Commit.** `git commit -m "feat(qgis): the profile view draws a line hung from its ground (#216)"`.

### Task 17: The Profile panel: which lines hang, and when

**Files:**
- Modify: `ui/profile_dock.py`
- Test: `test_plugin_profile_elevation.py`

**Interfaces:**
- Consumes: `session.elevation` (Task 8), Tasks 15 and 16.
- Produces: `ProfileDock.elevation_active: bool`; `ProfileDock.elevation_label: QLabel`, beside `difference_label`; the private `_before_hang_reason(self) -> str`.

- [ ] **Step 1: Write the failing tests** on a ticked grid of three lines, with a fourth line on no grid.
  - `test_ticking_redraws_the_line_on_show_and_unticking_restores_it`: after unticking, the grabbed image equals the one before ticking, byte for byte, and so do the axis units.
  - `test_the_brightness_does_not_change`: `image.limit` is equal in both.
  - `test_the_velocity_moves_the_picture`: a line override and a grid velocity both redraw it, with the line's `resolved_velocity`.
  - `test_time_zero_sets_depth_zero`: with a Time zero step, time 0 on the profile's clock is at the ground.
  - `test_tools_in_time_show_the_profile_before_the_hang[tool]`, for Velocity, Trim traces, Spectrum, a selected Gain curve step, a selected Time cutoff, a selected Time zero in sample mode, and a fit review (P16). The axes are in ns or MHz, the label reads "Before elevation correction: Velocity is on" with that tool's name, and switching the tool off returns to the elevation window held before, with the same traces across.
  - `test_a_fit_reads_the_profile_before_the_hang`: points clicked in Velocity mode on a ticked grid give the same `HyperbolaFit` as with the box off.
  - `test_a_zoom_holds_in_elevation_from_line_to_line`: zoom to 165.0–165.5 m on the first line; the second line on the ruler opens there; and the window held in time is still the older one when a tool goes on.
  - `test_another_line_while_a_tool_is_on` (Review Focus 3): zoom in elevation, Velocity on, open line 2, Velocity off, open line 1. At each step the window lies inside the picture and is in the right unit. Line 1 is back at its elevation window.
  - `test_a_line_that_cannot_hang_says_why` (P14): "Before elevation correction: this line moved since its ground was read" and "Before elevation correction: there is no ground under this line".
  - `test_previews_hang_too`, and `test_a_line_on_no_grid_is_as_before`.
  - `test_difference_and_trimmed_traces_in_elevation`: the difference view hangs, and trimmed traces stay blank columns.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
  - `_render` builds the `Hang` from the drawn record after `expanded`, so trimmed columns stay blank. It passes the record from before the hang as `reference`.
  - `_set_axes_holding` has one flag for two modes today (`_axes_spectrum`). Make it a mode, "time", "spectrum" or "elevation", each with its own held windows. The carry rules never cross between modes. In elevation `zero_ns` is passed as 0.0, since elevations do not move with the clock.
  - The elevation window left for a tool is kept per line key until that line returns to elevation. `_clear` forgets it with the other held windows.
  - `_before_hang_reason` is the first that applies of: fit review, Velocity, Trim traces, Spectrum, a gain strip asked for (`_strip_request`, also while a preview hides the strip), a time handle row, `state(key)`. Each of those changing must render again when `elevation_active` changes.
  - Connect `elevation_changed` to the method that `_on_geometry_changed` uses, and redraw when the new `Hang` is not `same_as` the shown one.
- [ ] **Step 4: Run** the file, every `test_plugin_profile_*.py`, `test_plugin_pick_editing.py` and `test_pick_tool.py`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(qgis): profiles of a ticked grid are drawn in elevation (#216)"`.

### Task 18: Picks gain an elevation

**Files:**
- Modify: `layers.py` (`TABLES["picks"]`, `write_pick`, `_row_to_pick`, `follow_lines`, `follow_zero`), `session_parts/picks.py` (`Pick`, `add_pick`)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_layers.py`, `test_plugin_profile_elevation.py`

**Interfaces:**
- Consumes: `Elevation.elevation_at` (Task 8).
- Produces: the column `("elevation_m", "float")` after `depth_m`; `Pick.elevation_m: float | None = None`, the last field.

- [ ] **Step 1: Write the failing tests.**
  - `test_an_older_package_gains_the_column_and_keeps_its_rows`, shaped like the `zero_ns` migration test in `test_plugin_layers.py`: every authored value is kept, `elevation_m` is NULL.
  - `test_a_pick_made_in_elevation_is_the_same_record`: one pick made with the box on and one with it off, at the same trace and time. Every field but `elevation_m`, the fid and `created` is equal.
  - `test_elevation_follows`: ticking fills it, a new velocity and a moved line change it, unticking empties it. `time_ns`, `trace`, `note` and `feature_id` never change. A pick over a trace with no ground is NULL.
  - `test_it_is_right`: ground − depth within 1 mm.
  - `test_a_cut_pick_has_none`: NULL until Part C.
  - `test_an_edit_in_progress_is_left_alone`: a note typed in the edit buffer survives ticking the box.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** `derived_pick_fields` keeps its three values, since its callers unpack them; the elevation is asked for beside it. `SiteLayers` connects `elevation_changed` to a guarded slot that calls `follow_lines` only, not `refresh`, because no line has moved.
- [ ] **Step 4: Run** both files, `test_plugin_pick_editing.py` and `test_plugin_cut_picks.py`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(qgis): picks record their elevation (#216)"`.

### Task 19: Say what still reads depth, and the guide

**Files:**
- Modify: `ui/slices_dock.py` (`show_warnings`), `ui/profile_dock.py` (`_show_cut`), `scene3d_plan.py` (`view_title`), `scene3d.py` (`_retitle`), `docs/guide/getting-started.md`, `README.md`
- Test: `test_plugin_slices_dock.py`, `test_plugin_profile_elevation.py`, `packages/nsgeo-qgis/tests/pure/test_pure_scene3d_plan.py`

**Interfaces:**
- Consumes: `Elevation.is_on`, `ProfileDock.elevation_label`.
- Produces: `view_title(grid_name: str, stretch: float, n_stale: int, *, corrected: bool = False) -> str`.

- [ ] **Step 1: Write the failing tests.**
  - `test_the_slices_panel_says_it_reads_depth`: on a ticked grid the Warnings section has the note "Grid1 is corrected for elevation on its profiles. Slices still read depth below the ground." In Whole site it names every ticked grid. It appears and goes with `elevation_changed`, without another change. On a site with no ticked grid the entries are exactly today's.
  - `test_a_cut_says_it_reads_depth`: "Cuts still read depth below the ground" in `elevation_label`, on a ticked grid only.
  - `test_the_3d_title_says_depth_on_a_corrected_grid`: `view_title("Grid1", 2, 0, corrected=True)` ends "  ·  depth, not elevation". Without it, today's titles.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement,** each reading the session when it draws. Parts B and C take these notes out again.
- [ ] **Step 4: Docs.** In the guide: a short section, "Profiles in elevation", under Step 4 (what changes, which tools show the time view and why, that the picture is only as good as the velocity, that slopes over 10% need more than this correction); the read-out; `elevation_m` in Step 6. In the README, *What it does* gains elevation, and *In progress* says Part A is done.
- [ ] **Step 5: Run** the three files and `test_release_docs.py`. Expected: PASS. Then ruff and mypy.
- [ ] **Step 6: Commit.** `git commit -m "feat(qgis): say where a corrected grid still reads depth; the guide (#216)"`.

**PR 4 boundary.** Walkthrough and acceptance (spec §12, items 1, 2 and 5), on a new QGIS profile, with the same copy and DEM as PR 3 and Grid 1's saved velocity.
1. Before ticking: note three profiles of Grid 1 as they look, and export its picks to a file outside the repository.
2. Tick Grid 1 with the DEM read in meters. The reflector under the horseshoe looks level on the profiles through it.
3. From `elevation_m` and the map positions of the picks in the surface named "bottom" (84 picks), fit a plane. **Pass:** it tilts less than 2 cm per meter along the lines (the design's check gave 1.4, against 6.3 in depth), and the median is within 10 cm of 165.02 m (the check gave 164.99 m, without smoothing). Record the share within ±6 cm of the median; do not require a value.
4. Make a pick in elevation, then turn Velocity, Trim traces, Spectrum, a gain curve and the time cutoff on and off: each shows the time view and returns to the same window.
5. Untick Grid 1. **Pass:** the profiles are those of step 1, and every pick but the new one has the exported trace, time, depth and velocity.
6. Read the notes on the Slices panel, a cut and the 3-D view on the ticked grid.

Then write Part B's plan. Its first task is the measurement at 10 cm cells, with the ground this part stores.
