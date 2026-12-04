# Shared Rulers for GPS Lines (M17c Plan B) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A GPS line in a grid is drawn on the grid's ruler, so zigzag profiles line up and reversed
lines mirror. Measure works on GPS lines in a grid. New fitted grids put line 1 forward.

**Architecture:**
- **Core:** works out each line's place on a ruler: axis, direction, offset, a monotonic projected
  distance, and carry flags taken from walked distance. It does this once, in `Line.ruled(grid)`.
  For a tape line, `ruled` returns the fields the line already has.
- **Profile dock:** draws from `ruled`.
- **Measure:** reads `ruled` at a destagger of 0, measures tape and GPS lines as separate groups,
  and never reads across a break (a carry or a trimmed stretch).
- **`fit_frame`:** turns the azimuth 180° when needed, so the first along-running track runs +Y.

**Tech Stack:** Python 3.9+, numpy (core is numpy-only), PyQt via QGIS for the plugin, pytest.

**Spec:** `docs/superpowers/specs/2026-12-03-nsgeo-gps-shared-rulers-design.md` (approved
2026-12-04). Read it first; this plan argues from it.

## Global Constraints

- **Before Task 1 (controller):**
  - Commit the spec and the GPS lines spec correction (already in the worktree, uncommitted). The
    message is `Spec: shared rulers for GPS lines and Measure on a GPS grid (M17c Plan B)`.
  - Link every entry of the main checkout's `packages/nsgeo-core/tests/data/local/` into this
    worktree's, or every real-data test silently skips.
  - Make `.venv-tools` (ruff, mypy) as the laptop memory note says. Never commit it or the data
    links.
- **Privacy:** "I'm fine with it as long as there are no coordinates and the site name isn't
  added."
  - No real coordinate and no site name in any committed file, test, docstring, commit message or
    report.
  - Real-data tests read `tests/data/local/` (gitignored), and assert only on file names, counts,
    axes, signs and metres along a line.
  - Synthetic GPS uses the existing made-up place (`tests/dzg_data.py`).
- **Walked distance is untouched.** `Line.distance_along()` and `Line.measuring_axis()` are not
  changed. Neither are carries (`gap_steps` on walked distance), squeezes, lengths, or the Edit
  lines table's walked figures (spec §2, §4.2).
- **Tape lines draw exactly as before.** Their Measure numbers change only for a line with trimmed
  traces in its middle.
- **No new schema.** Nothing new is saved.
- **Copy, verbatim:**
  - Edit lines note for GPS rows at an angle: `Left {n} GPS line(s) alone: they run at an angle to the grid's axes.`
  - Measure summary group label, used only when the result holds both kinds:
    - `Along {axis}, tape lines:` and `Along {axis}, GPS lines:`
    - in place of `Along {axis}:`, in both the measured and the could-not-measure sentences.
  - With one kind present, every existing summary sentence is unchanged.
- **Platforms and tools** (commands from the worktree root):
  - Core + pure: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv/bin/python -m pytest packages/nsgeo-core/tests packages/nsgeo-qgis/tests/pure -q -p no:cacheprovider -p no:xonsh`
  - QGIS files: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src packages/nsgeo-qgis/scripts/qgis_tests.sh <files> -q -p no:cacheprovider`.
    - Add `-m real_data` for that tier.
    - **Never run the whole QGIS tier.**
  - Lint: `.venv-tools/bin/ruff check . && .venv-tools/bin/ruff format --check .`
  - Types: `.venv-tools/bin/mypy --config-file packages/nsgeo-core/pyproject.toml --follow-imports=silent packages/nsgeo-core/src/nsgeo`
  - Core stays numpy-only.
  - CI runs the QGIS tier under `QT_QPA_PLATFORM=offscreen` with smaller fonts than the laptop.
    Never assert on pixel sizes.
- **Git:**
  - Add files by name. Never bare `git stash`.
  - Commit messages are in the style of `git log`, end with `(#134)`, and carry
    `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
  - Commit with `git -c user.name=JamesZDonline -c user.email=jameszim.dau@gmail.com`.
  - Do not push.

## Review Focus

1. **A GPS line whose `grid_id` names no grid of the site** (a grid deleted, a stale file). It has
   no ruler and is drawn at walked distance; nothing raises. Test in Task 3.
2. **A GPS line shorter than `MIN_VOTE_M` from end to end** (a spin on the spot), or exactly at 20°.
   The first has no ruler. At 20° it is on one (`<=`, as `_placed_line`). Test in Task 1.
3. **A GPS line on a ruler, Even, with Trim traces on.** It is drawn as today in Trim traces (one
   column per trace via the wheel's None, or the wheel), and never at walked distance on a
   different ruler. Test in Task 3.
4. **A stretch between breaks shorter than `2 × END_TRIM_M`,** and a line made only of such
   stretches. The stretch adds nothing, the line is `TOO_SHORT`, and nothing divides by zero.
   Test in Task 4.
5. **A destagger applied to a GPS line whose profile is showing.** The profile redraws at the
   shifted positions on the same ruler key. Test in Task 3.

---

### Task 1: The ruled line in core

**Files:**
- Create: `packages/nsgeo-core/src/nsgeo/geometry/ruled.py` (export from `nsgeo.geometry`)
- Modify: `packages/nsgeo-core/src/nsgeo/model/survey.py` (`Line.ruled`)
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/gps_import.py` (`_placed_line` uses `grid_run`; `_Placed` goes)
- Test: `packages/nsgeo-core/tests/test_ruled.py` (new), `packages/nsgeo-core/tests/test_ruled_real_files.py` (new, `real_data`), `packages/nsgeo-qgis/tests/pure/test_pure_gps_import.py` (keeps passing)

**Interfaces:**
- Produces, in `nsgeo.geometry.ruled`:
  - `@dataclass(frozen=True) class GridRun`, with fields:
    - `axis: str | None`: `"x"`, `"y"`, or None when at an angle or too short;
    - `direction: int`: ±1, the sign of the along change from first to last trace (1 when too short);
    - `offset: float`: the mean local cross coordinate (local x when the axis is y or None, local y
      when the axis is x).
  - `grid_run(local: np.ndarray) -> GridRun`, from (n, 2) grid-local coordinates. The rule is moved
    unchanged from `gps_import._placed_line` (`ALONG_DEG`, `MIN_VOTE_M` from `track_fit`).
  - `monotonic_along(along: np.ndarray, direction: int) -> np.ndarray`: the spec §4.2 fill.
  - `@dataclass(frozen=True, eq=False) class RuledLine`, with fields:
    - `axis: str`, `direction: int`, `offset: float`;
    - `distance: np.ndarray`, (n,) metres on the ruler;
    - `carries: np.ndarray`, (n − 1,) bool.
  - `wheel_on_ruler(walked: np.ndarray, ruled: np.ndarray, traces_per_metre: float) -> tuple[np.ndarray, np.ndarray] | None`:
    - computes `wheel_with_carries(walked, tpm)`;
    - re-bases it to start at `ruled[0]` and run with `walk_sign(ruled)`, with the same step sizes
      and flags;
    - returns None where `wheel_with_carries` does.
- Produces `Line.ruled(grid: Grid | None) -> RuledLine | None`:
  - **A `GridPlacement`:** `RuledLine(p.axis, p.direction, p.offset, self.distance_along(), all-False)`.
    It ignores `grid`, and raises `ValueError` where `distance_along()` does.
  - **A `TrackPlacement`:** None when `grid` is None, when `grid.id != p.grid_id`, when
    `n_traces < 2`, or when `grid_run(...).axis` is None. Otherwise:
    - `local = grid.to_local(self.trace_coords({grid.id: grid}))`;
    - `along = local[:, 1]` for y, `local[:, 0]` for x;
    - `distance = monotonic_along(along, run.direction)`;
    - `carries = gap_steps(self.distance_along())`.
  - **An Even GPS line:** `distance = np.linspace(d[0], d[-1], n)` of that monotonic distance, and
    carries all False.

- [ ] **Step 1: Write the failing tests** in `test_ruled.py`:
  - `test_monotonic_along_keeps_a_rising_projection`: `[0, .1, .2, .3]`, direction 1 → unchanged.
  - `test_a_backward_step_is_spread_between_its_neighbours`: `[0, .1, .2, .15, .12, .3, .4]`,
    direction 1. Traces 3 and 4 become `.2 + (.3−.2)·k/3` for k = 1, 2. The rest are unchanged.
  - `test_a_flat_stretch_counts_as_behind`: `[0, .1, .1, .1, .4]` → `[0, .1, .2, .3, .4]`.
  - `test_a_backward_step_at_the_end_runs_on_at_the_usual_step`: `[0, .1, .2, .3, .25, .22]`.
    The last two are `.3 + u·k` (k = 1, 2), with `u = usual_step` of the input.
  - `test_a_reversed_line_falls`: the negation of the backward-step case, direction −1 → the
    negation of its result.
  - `test_grid_run`, on a 10 × 30 grid with local tracks:
    - along y rising → `("y", 1)`;
    - along y falling → `("y", −1)`;
    - at 20° from y → y;
    - at 30° → None;
    - 0.5 m long → None;
    - along x → `"x"`, with offset the mean of local y.
  - `test_a_gps_line_on_a_grid_is_ruled`:
    - a synthetic GPS line walked toward −Y of its grid, with one carry (model the
      `test_measuring_axis.py` fixtures);
    - `ruled.axis == "y"`, `direction == −1`, `distance` never rises;
    - `carries == gap_steps(line.distance_along())`;
    - `distance[0]` equals the first trace's local y (to 1e-9).
  - `test_an_even_gps_line_is_ruled_at_equal_steps`: every step equal, carries all False, same
    ends as the true-distance ruling.
  - `test_a_gps_line_at_an_angle_or_off_its_grid_is_not_ruled`: None at 30°, None for another
    grid, None for `grid=None`.
  - `test_a_tape_line_is_ruled_as_placed`: fields equal the placement's, and
    `distance == distance_along()`.
  - `test_wheel_on_ruler_starts_at_the_ruled_start_and_runs_its_way`:
    - walked rising, ruled falling;
    - result `[0] == ruled[0]`, falling;
    - `abs(diff)` equal to the wheel's;
    - flags equal to the wheel's.
  - `test_a_destagger_moves_the_ruled_distance`: `travel_shift = 0.3` on a line walked +Y →
    every `distance` value (away from the ends) rises by about 0.3 (within 1e-6 on a straight
    track).
- [ ] **Step 2: Write** `test_ruled_real_files.py` (`real_data`, skips without data):
  - every line of with-dzg and grid2, on a grid `fit_frame`d to that survey's tracks, has a
    `ruled` on `"y"`;
  - `distance` never turns back;
  - the number of traces is unchanged.
- [ ] **Step 3: Run them; expect FAIL** (no module).
- [ ] **Step 4: Implement.**
  - `gps_import._placed_line` becomes a call to `grid_run`. Its callers read `.axis`,
    `.direction` and `.offset` as before.
  - The fill, on `w = direction × along`:
    - keep a running maximum `m`;
    - a run of traces with `w <= m` ends at the first trace with `w > m`;
    - spread the run linearly by index between the trace before it and that trace;
    - a run reaching the end is `m + u·k`;
    - if `u` is 0, use `(max(w) − w[0]) / (n − 1)`, and if that is 0 too, return the input
      unchanged (such a line has no direction and never reaches here).
- [ ] **Step 5: Run core + pure and the real-data file; expect PASS.** Lint and mypy clean.
- [ ] **Step 6: Commit** `Core: a line's place on its grid's ruler, with the projected distance kept monotonic (#134)`.

### Task 2: Fit to these tracks puts line 1 forward

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/geometry/track_fit.py` (`fit_frame`)
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/plugin.py` (`fit_tracks`: keys in site order)
- Check: `packages/nsgeo-qgis/nsgeo_qgis/ui/gps_import_dialog.py`, which passes tracks in row order
- Test: `packages/nsgeo-core/tests/test_track_fit.py`, `packages/nsgeo-core/tests/test_track_fit_real_files.py`

**Interfaces:**
- Produces: when `fit_frame` finds a main direction, `TrackFrame.azimuth` is chosen so the first
  track in `tracks` that votes along it (`_along`'s indices, in order) has its last point at
  greater local y than its first. The no-main-direction fallback is unchanged.

- [ ] **Step 1: Write the failing tests:**
  - `test_the_first_along_track_runs_up_the_fitted_grid`:
    - three zigzag tracks whose first is walked so the folded azimuth would put it toward −Y;
    - `fit_frame(...).azimuth` equals the folded azimuth + 180 (mod 360, to 1e-9);
    - the first track, in `as_grid(...).to_local`, rises in y;
    - every point of every track lies inside `[0, size_x] × [0, size_y]` (1e-9 slack);
    - `size_x` and `size_y` are as before (1e-9).
  - `test_a_first_track_already_running_up_is_unchanged`: azimuth as today.
  - Real data (`test_track_fit_real_files.py`): on with-dzg and on grid2, `FILE__001`'s local y
    rises on the fitted grid.
  - Update any existing `fit_frame` test whose expected azimuth flips. Keep its intent: the same
    lines, the same extents.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement** in `fit_frame` after `_fold`. In `plugin.fit_tracks`, sort `keys` by
  the order of the session's lines (`self.session.site.lines`, by path) before building `tracks`,
  so file 1 comes first whatever the selection order. Confirm `gps_import_dialog` already passes
  tracks in row order (file order); if not, sort them there too.
- [ ] **Step 4: Run core + pure, `test_plugin_gps_import_dialog.py` and the fit-tracks tests** (`grep -ln fit_tracks packages/nsgeo-qgis/tests/qgis`). Expect PASS.
- [ ] **Step 5: Commit** `Fit to these tracks: line 1 runs up the fitted grid (#134)`.

### Task 3: GPS lines on the ruler in the profile view, and their picks

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py`:
  - `_ruler_for`, `_true_distance_axis` and `_wheel_distance`;
  - `_set_axes_holding`'s `drawn`;
  - a new helper `_ruled(line) -> RuledLine | None`.
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/session.py` (`_pick_distance` takes the ruled distance when there is one)
- Modify: `packages/nsgeo-qgis/tests/qgis/test_plugin_trim_mode.py` (drop the `_ruled` monkeypatch where real rulers now do it; keep the tests' intent)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_profile_shared_ruler.py` (new). Model its GPS fixtures on `test_plugin_trim_mode.py` and `test_plugin_session_gps_grids.py`.

**Interfaces:**
- Consumes: `Line.ruled`, `RuledLine` and `wheel_on_ruler` (Task 1).
- Produces:
  - `ProfileDock._ruled(line) -> RuledLine | None`: `line.ruled(self.session.grid_for_line(line))`,
    with None on `ValueError`.
  - `Session._pick_distance(line, index, grid)`: the `ruled.distance[index]` when ruled, else as
    now. Callers pass the line's grid (`self.grid_for_line(line)`).

- [ ] **Step 1: Write the failing tests:**
  - `test_zigzag_gps_lines_share_the_grid_ruler_and_the_reversed_one_mirrors`:
    - two synthetic GPS lines on grid A along y, walked opposite ways;
    - both views' `view.ruler.key == ("A", "y")`;
    - `view.transform.mirrored` False for the line walked +Y, True for the other.
  - `test_a_feature_draws_at_the_same_metre_on_both`: a trace of each line at the same map point
    maps to the same ruler metre (the drawn distance at that trace), within 0.05 m.
  - `test_a_tape_and_a_gps_line_share_one_ruler`: same key; `lo_m`/`hi_m` cover both lines'
    drawn distances.
  - `test_a_gps_line_at_an_angle_or_in_no_grid_is_drawn_walked`: `view.ruler is None`, the drawn
    distance equals `distance_along()`, and not mirrored.
  - `test_a_gps_line_whose_grid_is_missing_is_drawn_walked`: the `grid_id` names no grid; it
    draws walked and nothing is logged as an error.
  - `test_trim_traces_on_a_reversed_ruled_line_starts_at_its_ruled_start`: with Trim traces on,
    the drawn distance equals `wheel_on_ruler(walked, ruled, tpm)[0]`, and `mirrored` is True.
  - `test_an_even_gps_line_on_a_ruler_is_drawn_at_equal_steps`: `view.transform.axis is None`,
    and the drawn distance equals `ruled.distance`.
  - `test_an_even_ruled_line_with_trim_traces_on`: Review Focus 3. It is drawn as the Even line is
    in Trim traces today (`_wheel_distance` gives None for Even, as now), on the same ruler key.
  - `test_a_destagger_redraws_on_the_same_ruler`: `session.set_travel_shift([key], 0.3)` on the
    shown GPS line → `view.ruler.key` unchanged, and the drawn distance shifted by about 0.3 in
    the walk direction.
  - `test_a_pick_on_a_ruled_gps_line_records_the_ruler_metre`: `derived_pick_fields(key, t, 10.0)[0] == ruled.distance[t]`.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.**
  - **`_ruler_for`:** takes `axis` from `self._ruled(line)`. For each other line on the grid, it
    adds `ruled.distance` when that line's ruled axis matches. In Trim mode it also takes the
    wheel from `_wheel_distance`.
  - **`_true_distance_axis`:** for a GPS line on a ruler, not Even, it returns
    `TraceAxis.from_distance(ruled.distance, gaps=ruled.carries)`.
  - **`_wheel_distance`:** for a ruled line, it uses `wheel_on_ruler(line.distance_along(), ruled.distance, tpm)`.
  - **`_set_axes_holding`:** draws `ruled.distance` whenever the line is ruled. The read-outs
    follow, because they read the drawn distance.
  - **Velocity work:** keeps `measuring_axis()`, untouched.
- [ ] **Step 4: Run the new file, `test_plugin_trim_mode.py`, `test_plugin_profile_true_distance.py`, `test_plugin_profile_dock.py`, `test_plugin_velocity_fit.py` and `test_pick_tool.py`; expect PASS.**
  Run `test_plugin_profile_true_distance.py` with `-m real_data` too.
- [ ] **Step 5: Commit** `Profiles: GPS lines in a grid share its ruler, reversed ones mirrored; picks record the ruler metre (#134)`.

### Task 4: Measure reads ruled lines, by kind, never across a break

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/destagger/measure.py`:
  - `MeasureLine`, `AxisResult` and `DestaggerResult.axes` keys;
  - `measure_destagger`, `one_way_result`, `_measure_axis`.
- Modify: `packages/nsgeo-core/src/nsgeo/destagger/profiles.py` (`line_profiles` and `pair_curves` take breaks)
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/destagger_job.py` (`JobLine`, `MeasureJob`, `measure_summary`)
- Modify: `packages/nsgeo-core/tests/destagger_data.py`, `test_destagger_grid.py`, `test_destagger_lines.py` and `packages/nsgeo-qgis/tests/pure/test_pure_destagger_job.py`: constructors and `.axes[...]` keys.
- Test: `packages/nsgeo-core/tests/test_destagger_breaks.py` (new); `test_pure_destagger_job.py`

**Interfaces:**
- Consumes: `RuledLine` (Task 1).
- Produces:
  - `MeasureLine(key, bins, ruled: RuledLine, header, trace_index=None, kind: str = "tape")`:
    - `ruled` covers every original trace, at `travel_shift = 0`;
    - `kind` is `"tape"` or `"gps"`.
  - `AxisResult` gains `kind: str` as its last field, with default `"tape"`.
  - `DestaggerResult.axes: dict[tuple[str, str], AxisResult]`, keyed `(axis, kind)`.
  - `LineResult` is unchanged.
  - `one_way_result(runs: Mapping[str, tuple[str, str, int]])`, taking `(axis, kind, direction)`
    per key.
  - `JobLine` keeps `placement` (now `GridPlacement | TrackPlacement`), and gains
    `ruled: RuledLine` and `kind: str`.

- [ ] **Step 1: Write the failing tests** in `test_destagger_breaks.py`. Use synthetic bins, as
  `test_destagger_profiles.py` does, with zigzag lines carrying a known shared lag:
  - `test_a_carry_does_not_change_the_measured_value`: the same set measured with one line's middle
    1.5 m flagged as a carry (its columns removed, the step flagged) gives the grid value of the
    unbroken set, within its spread.
  - `test_filters_never_run_across_a_break`:
    - in `line_profiles` with a break, the valid mask is False within `END_TRIM_M` of each side of
      the break;
    - the valid values on one side do not change when the data on the other side is replaced with
      noise.
  - `test_a_trimmed_middle_is_a_break`: `trace_index` with a jump gives the same valid mask as an
    explicit break there.
  - `test_short_stretches_add_nothing_and_a_line_of_them_is_too_short`: Review Focus 4. A 10 m
    line broken every 3 m is `NOT_MEASURED` with `TOO_SHORT`, and nothing raises.
  - `test_tape_and_gps_lines_are_measured_apart`:
    - a grid of four tape lines with lag A and four GPS lines with lag B, along y;
    - `result.axes` has keys `("y", "tape")` and `("y", "gps")`, with values near A and B;
    - each line's neighbours are of its own kind: with the kinds interleaved by offset, neither
      group is `ONE_WAY`.
  - `test_a_gps_line_with_no_traces_per_metre_is_measured`: `kind="gps"`, `traces_per_metre = 0`,
    not `NO_DISTANCE`.
  - In `test_pure_destagger_job.py`:
    - `measure_summary` with both kinds gives `Along y, tape lines: measured` and
      `Along y, GPS lines: measured`;
    - with only one kind present the text is exactly as before. The existing tests pin it.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.**
  - **Groups:** `measure_destagger` groups by `(ruled.axis, kind)`.
  - **Positions:** `_measure_axis` reads positions as `ruled.distance[trace_index or all]`, and
    offset and direction from `ruled`.
  - **Breaks:** between kept columns j and j + 1, there is a break where a carry lies between
    their original traces or the original numbers jump by more than 1.
  - **Each stretch between breaks** is interpolated, filtered and normalised on its own, and
    loses `END_TRIM_M` at each end. Its valid points join the line's mask.
  - **`TOO_SHORT`:** the sum over stretches of `max(0, span − 2·END_TRIM_M)` is below
    `MIN_USABLE_M`.
  - **`NO_DISTANCE`:** applies to `kind == "tape"` only.
  - **`MeasureJob`:** builds `MeasureLine` from `JobLine.ruled` and `JobLine.kind`, and reads the
    record through `line_record` as now (a GPS line's kept traces).
  - **`measure_summary`:** uses the copy in Global Constraints. `box_value` keeps its rule (the
    measured group with the most lines).
- [ ] **Step 4: Run core + pure; expect PASS** (the existing destagger tests, with keys updated,
  give the same numbers on lines with no breaks). Lint and mypy clean.
- [ ] **Step 5: Commit** `Measure: ruled lines, tape and GPS measured apart, nothing read across a carry or a trimmed stretch (#134)`.

### Task 5: Measure on GPS rows in Edit lines

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/edit_lines_dialog.py`:
  - `_measure`, `_measure_snapshot` and `_measure_landed`;
  - a new constant `AT_AN_ANGLE`;
  - `GPS_SKIP` stays for the other tape-only actions.
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_edit_lines_gps.py` (replace the two GPS-skip Measure tests), `test_plugin_edit_lines_measure.py` (keeps passing)

**Interfaces:**
- Consumes: `JobLine(…, ruled, kind)` and `measure_summary` (Task 4); `Line.ruled` (Task 1).
- Produces: `_measure_snapshot(frames) -> dict[str, GridPlacement | TrackPlacement]`. It holds
  every row on this grid, tape and GPS, with `travel_shift = 0.0` and `label = None`.

- [ ] **Step 1: Write the failing tests** (replacing `test_measure_reads_the_tape_rows_only_and_names_the_gps_skip` and `test_measure_with_only_gps_rows_selected_starts_nothing`):
  - `test_measure_reads_gps_rows_and_fills_their_destagger`:
    - mixed fixture, with `measure_destagger` canned;
    - the canned function receives the GPS rows' `MeasureLine`s with `kind == "gps"` and
      `ruled.axis == "y"`;
    - each row's `TrackEdit.travel_shift` is filled, rounded to 3 places;
    - the status holds no GPS_SKIP text.
  - `test_gps_rows_at_an_angle_are_left_alone_with_a_note`: a GPS row at 30° is not handed to the
    job, and the status holds `AT_AN_ANGLE.format(n=1)`.
  - `test_a_gps_row_moved_to_another_grid_discards_the_result`: the P6 snapshot rule, with a GPS
    row.
  - `test_applying_the_table_sets_the_gps_lines_destagger`: after OK,
    `session.line_for_key(k).placement.travel_shift` equals the filled value.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.**
  - **`_measure`:**
    - GPS rows are targets;
    - for each row in the snapshot, build `ruled = replace(line, placement=snapshot_placement).ruled(frames[grid_id])`;
    - rows whose `ruled` is None are dropped and counted into the `AT_AN_ANGLE` note, which
      travels like `gps_note` did;
    - `kind` is `"gps"` for a `TrackPlacement`.
  - **`_measure_landed`:** fills `travel_shift` on `LineEdit` and `TrackEdit` alike.
- [ ] **Step 4: Run `test_plugin_edit_lines_gps.py`, `test_plugin_edit_lines_measure.py`, `test_plugin_edit_lines_dialog.py`; expect PASS.**
  Then a real-data check:
  - add `test_measure_on_a_gps_grid_real` (`real_data`) to `test_plugin_edit_lines_gps.py`;
  - on with-dzg fitted to a grid, Measure over all 60 rows gives a `("y", "gps")` value between
    +0.1 and +0.4 m (spike: about +0.24);
  - run it with `-m real_data`.
- [ ] **Step 5: Commit** `Edit lines: Measure fills GPS rows' destagger; rows at an angle are named and left alone (#134)`.
