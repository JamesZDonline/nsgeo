# M19b Plan B, part 1: Measure on a magnetometer grid — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On a magnetometer grid, the **Measure** button in **Edit lines** fills the selected traverses' Destagger from the file's own readings. It uses GPR Measure's comparison, with settings tuned for mag.

**Architecture:** The numbers Measure was tuned with become a `Tuning` value: one for radar (today's numbers, unchanged) and one for mag. A traverse enters `nsgeo.destagger` as a `MagLine`: its walked readings on the grid's ruler, with missing readings as breaks. It goes through the same `_measure_axis` as a radar line, with one row of readings in place of time bins, no time window and a weight of 1. In the plugin, a `MagMeasureJob` runs this on the existing `Refiner`, so Stop, the summary and the notes are GPR's.

**Tech Stack:** Python ≥ 3.9, numpy (core); QGIS / `qgis.PyQt` (plugin); pytest.

**Spec:** `docs/superpowers/specs/2026-12-08-nsgeo-m19b-plan-b-measure-on-mag-design.md`. It rests on the M19 spec, `docs/superpowers/specs/2026-11-12-nsgeo-magnetometer-design.md` §6.4 call 4, §10 and §11.

## Global Constraints

- **GPR is unchanged.** These files are not edited and pass as they are: `packages/nsgeo-core/tests/test_destagger_{grid,lines,breaks,profiles}.py`, `packages/nsgeo-qgis/tests/pure/test_pure_destagger_job.py` (new tests may be *added* to it), `packages/nsgeo-qgis/tests/qgis/test_plugin_edit_lines_measure.py` and `test_plugin_edit_lines_gps.py`. On this laptop the four core files run 75 tests with none skipped, in about 60 s. A run with skips does not count.
- `nsgeo-core` stays numpy-only and Qt-free. The plugin uses Qt only through `qgis.PyQt`.
- Python 3.9 must keep working: use `from __future__ import annotations`, and no `X | Y` outside annotations (for example in `isinstance`).
- **Real files stay local.** They are read only from `packages/nsgeo-core/tests/data/local/mag-data/`, which is gitignored. Never `git add -f` there. Commits, issues and PRs carry no coordinates and no pictures of real data. Real-data tests must be seen to run (`-rs` reports no skips).
- **The mag schema is not bumped.** No new stored fields: Measure writes only the existing per-traverse shifts, through `edit_traverses`.
- Mag rows are **traverses** in every new piece of user-facing text.
- Every new public name goes in its module's sorted `__all__` and in that module's table in `packages/nsgeo-core/README.md`; `test_public_api.py` checks both.
- Lint as CI does: `ruff check .`, `ruff format --check .`, and mypy over the file list in `.github/workflows/ci.yml` (leave out `pyproject.toml`).
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

**Commands** (from the worktree root; `.venv`, `.venv-qgis` and `.venv-tools` sit two levels up):

- core and pure tests: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv/bin/python -m pytest <files> -q -p no:cacheprovider -rs`
- QGIS tests: `PYTHONDONTWRITEBYTECODE=1 QT_QPA_PLATFORM=offscreen PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv-qgis/bin/python -m pytest <files> -q -p no:cacheprovider -p no:xonsh -rs`
- lint: create `.venv-tools` if it is missing, with `python3 -m venv --without-pip ../../.venv-tools && ~/anaconda3/bin/python -m pip --python ../../.venv-tools/bin/python install ruff==0.17.1 mypy==2.4.0 numpy`. Then run `../../.venv-tools/bin/ruff …` and `../../.venv-tools/bin/mypy …`.

## What the spike found (2026-12-08, throwaway)

The six real grids went through today's `pair_curves` → `line_curves` → `grid_peak` with GPR's numbers. Each input was one row of readings, with gain 1 and window `[0]`. Every grid was clear:

| File | Value, end trim 2 m | Value, end trim 0.5 m | Traverses used (2 m / 0.5 m) |
|---|---|---|---|
| example1 | −0.252 ±0.026 | −0.254 ±0.025 | 60 / 60 |
| example2 | −0.173 | −0.165 | 60 / 60 |
| example3 | −0.284 | −0.280 | 52 / 56 |
| example4 | −0.300 | −0.292 | 60 / 60 |
| example5 | −0.341 | −0.335 | 60 / 60 |
| example6 | −0.259 | −0.263 | 60 / 60 |

All six values are negative: the walker's lag has the same sign on every grid.

**Neighbour lag.** The signed median best lag between neighbouring traverses is taken in the first traverse's direction of travel, on a 0.0625 m axis. It falls from 0.375–0.69 m at destagger 0 to within ±0.125 m at the measured value, on all six grids.

**Clipping.** Clipping the readings at ±50 nT moved no grid value by more than 0.002 m.

**Per-traverse notes.** With GPR's per-line thresholds, 12–25 traverses per grid were marked *changes partway along*, and 5–13 got their own value. A mag reading has one bin, so the shallow/deep halves are inert: one of them is empty and the other is the whole record. Only the first/second halves along the traverse confirm or count against a value. Task 3 tunes for this.

**Unrelated traverses.** Alternating example1's rows with example2's or example5's gives a mean-curve peak of 0.034 and 0.008: not clear. The real grids peak at 0.35–0.61.

**Synthetic zigzag** (Task 2's `zigzag`, end trim 0.5 m):
- Staggers of −0.25, 0 and +0.2 come back as −0.250, −0.003 and +0.192.
- Traverse 11 moved 0.4 m gets its own value 0.093, where 0.15 was expected.
- Smooth random blobs on alternate traverses still give a "clear" 0.16. So the unrelated case is tested on real data (Task 3), not here.

## Review Focus

1. **Grid orientation.** A grid set up along x or along y, or starting from either far edge, must give the same destagger: the value is along each traverse's travel. Test: Task 3, `test_orientation_does_not_change_the_value`.
2. **A traverse missing a whole half** (example3) is measured on the half it has, not dropped. Test: Task 3, `test_example3_is_measured_on_its_near_half`.
3. **The grid's file is replaced or removed while Edit lines is open.** Measure must never fill rows from another file's readings. It says why and changes nothing. Test: Task 4, `test_a_replaced_file_is_not_measured` and `test_a_missing_file_is_reported_and_changes_nothing`.
4. **The table's pending edits.** A Scale typed but not yet OK'd is what Measure reads; a typed Destagger is not (C1). Test: Task 4, `test_measure_reads_the_pending_scale_not_the_destagger`.
5. **The table edited while measuring.** The results are discarded, as on GPR. Test: Task 4, `test_an_edit_while_measuring_discards_the_results`.

---

### Task 1: Measure's tuned numbers become a setting per instrument

**Files:**
- Create: `packages/nsgeo-core/src/nsgeo/destagger/tuning.py`
- Modify: `packages/nsgeo-core/src/nsgeo/destagger/profiles.py` (constants at 31–34 and 310–316, `usable_m`, `line_profiles`, `pair_curves`, `grid_peak`)
- Modify: `packages/nsgeo-core/src/nsgeo/destagger/per_line.py` (constants at 48–66, `per_line_values`, `_Solver`)
- Modify: `packages/nsgeo-core/src/nsgeo/destagger/measure.py` (`measure_destagger`, `_measure_axis`)
- Modify: `packages/nsgeo-core/src/nsgeo/destagger/__init__.py`, `packages/nsgeo-core/README.md` (the `nsgeo.destagger` table)
- Test: `packages/nsgeo-core/tests/test_destagger_tuning.py`

**Interfaces:**
- Produces:
  - `nsgeo.destagger.tuning.Tuning`, a frozen dataclass with float fields in this order: `end_trim_m, lowpass_m, highpass_m, min_correlation, clear_ratio, min_own_m, agree_m, agree_fraction, change_m, decisive_ratio, own_gain`.
  - `GPR_TUNING = Tuning(2.0, 0.15, 3.0, 0.10, 0.8, 0.15, 0.15, 0.3, 0.30, 0.6, 0.02)`.
  - These functions gain a trailing parameter `tuning: Tuning = GPR_TUNING`: `usable_m(along, breaks, tuning)`, `line_profiles(..., breaks=None, tuning)`, `pair_curves(..., breaks=None, tuning)`, `grid_peak(curves, normalised, boot, seed=0, tuning)`, `per_line_values(..., check=..., tuning)`, `_measure_axis(axis, kind, group, should_stop, tuning)`, and `measure_destagger(lines, should_stop=..., tuning=GPR_TUNING)`.
  - Exports: `Tuning` and `GPR_TUNING` from `nsgeo.destagger`.

`tuning.py` imports nothing from `nsgeo`, so `profiles.py` and `per_line.py` can import it without a cycle.

The module constants stay as aliases, with their comments where they are, so every existing import keeps working: `END_TRIM_M = GPR_TUNING.end_trim_m`, `LOWPASS_M`, `HIGHPASS_M`, `MIN_CORRELATION`, `CLEAR_RATIO`, `MIN_OWN_M`, `AGREE_M`, `AGREE_FRACTION`, `CHANGE_M`, `DECISIVE_RATIO` and `OWN_GAIN`.

These stay shared and plain constants: `STEP_M`, `SHOULDER_M`, `MIN_SEARCH_M`, `SEARCH_FRACTION`, `PAIR_LAG_FACTOR`, `MAX_PASSES`, `MIN_USABLE_M`, `MIN_LINES`, `BOOTSTRAP`, and the time-window constants.

Inside `_Solver`, every `is_clear` call passes `tuning.min_correlation`, plus `tuning.clear_ratio` or `tuning.decisive_ratio` as it does today.

**Keep every `_check(should_stop)` loop lexically inside `_measure_axis`.** `test_destagger_grid.py` names the loop of each `should_stop` call by its function, and expects the four exclusion loops to be `_measure_axis`.

- [ ] **Step 1: Write the failing tests** in `test_destagger_tuning.py`:

```python
def test_the_radar_tuning_holds_the_numbers_measure_always_used():
    assert GPR_TUNING == Tuning(2.0, 0.15, 3.0, 0.10, 0.8, 0.15, 0.15, 0.3, 0.30, 0.6, 0.02)
    assert (profiles.END_TRIM_M, profiles.LOWPASS_M, profiles.HIGHPASS_M) == (2.0, 0.15, 3.0)
    assert (profiles.MIN_CORRELATION, profiles.CLEAR_RATIO) == (0.10, 0.8)
    assert (per_line.MIN_OWN_M, per_line.CHANGE_M, per_line.OWN_GAIN) == (0.15, 0.30, 0.02)

def test_usable_m_trims_what_the_tuning_says():
    along = np.arange(0.0, 10.0 + 1e-9, 0.125)
    assert usable_m(along, None) == pytest.approx(6.0)
    assert usable_m(along, None, replace(GPR_TUNING, end_trim_m=0.5)) == pytest.approx(9.0)

def test_line_profiles_keep_all_but_the_tunings_end_trim():
    along = np.arange(80) / 8.0  # 0 to 9.875 m
    data = np.random.default_rng(0).normal(size=(1, 80))
    axis = np.arange(0.0, 9.875 + 1e-9, STEP_M)
    _, valid = line_profiles(data, along, axis, np.ones(1), np.arange(1), None, replace(GPR_TUNING, end_trim_m=0.5))
    assert axis[valid].min() == pytest.approx(0.5, abs=STEP_M) and axis[valid].max() == pytest.approx(9.375, abs=STEP_M)

def test_grid_peak_judges_clear_with_the_tunings_minimum_correlation():
    lags = np.arange(-50, 51)
    curves = np.tile(0.3 * np.exp(-((lags * STEP_M / 0.1) ** 2)), (6, 1))
    assert grid_peak(curves, curves, 50).clear
    assert not grid_peak(curves, curves, 50, tuning=replace(GPR_TUNING, min_correlation=0.5)).clear

@needs_grid1
def test_per_line_reads_its_thresholds_from_the_tuning(grid1_lines):
    assert any(r.status is LineStatus.OWN for r in measure_destagger(grid1_lines).lines.values())
    strict = measure_destagger(grid1_lines, tuning=replace(GPR_TUNING, min_own_m=1.0))
    assert not any(r.status is LineStatus.OWN for r in strict.lines.values())
```

(`grid1_lines` and `needs_grid1` as in `test_destagger_grid.py`: `lines_for(GPS_LINES, GRID1_LENGTH)` from `tests.destagger_data`.)

- [ ] **Step 2: Run it to make sure it fails.** Run: core command on `packages/nsgeo-core/tests/test_destagger_tuning.py`. Expected: ImportError on `nsgeo.destagger.tuning`.
- [ ] **Step 3: Implement** `tuning.py`, then thread `tuning` through the functions listed under Interfaces. Have `measure_destagger` pass its `tuning` to `_measure_axis`, and `_measure_axis` pass it to every call above. Add the README rows: `Tuning`: "The numbers Measure was tuned with for one kind of instrument: end trim, filter lengths, how clear a match must be, and the per-line thresholds." `GPR_TUNING`: "Measure's numbers for GPR lines, tuned on the GPS survey's Grids 1 and 2."
- [ ] **Step 4: Run the new tests and every GPR Measure test.** Run: core command on `test_destagger_tuning.py test_destagger_grid.py test_destagger_lines.py test_destagger_breaks.py test_destagger_profiles.py test_public_api.py`. Expected: all pass, no skips (80 or more passed).
- [ ] **Step 5: Lint**, then commit: `git add packages/nsgeo-core && git commit -m "refactor(destagger): Measure's tuned numbers become a Tuning, GPR's unchanged (M19b Plan B)"`

---

### Task 2: A magnetometer traverse as a Measure input

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/destagger/measure.py` (add `MagLine` and `measure_mag`; generalise `_measure_axis`)
- Modify: `packages/nsgeo-core/src/nsgeo/destagger/tuning.py` (add `MAG_TUNING`)
- Create: `packages/nsgeo-core/src/nsgeo/destagger/mag.py` (`traverse_lines`)
- Modify: `packages/nsgeo-core/src/nsgeo/destagger/__init__.py`, `packages/nsgeo-core/README.md`
- Test: `packages/nsgeo-core/tests/test_destagger_mag.py`

**Interfaces:**
- Consumes: Task 1's `Tuning`, `GPR_TUNING`, and the `tuning` parameters.
- Produces:
  - `MAG_TUNING: Tuning`. For now it is `replace(GPR_TUNING, end_trim_m=0.5)`, commented "the radar values with a 0.5 m end trim, until tuned on real grids". Task 3 replaces it.
  - `MagLine`, a frozen dataclass in `measure.py`:
    - `key: str`
    - `readings: np.ndarray`: (n,) in walked order, NaN where missing
    - `ruled: RuledLine`: one place per reading, at travel_shift 0
    - property `kind` → `TAPE`. Traverses are placed like tape lines and measured as one group per axis.
    - `__post_init__` raises `ValueError(f"{key}: {readings.size} readings for {ruled.distance.size} places on the ruler")` when the readings are not 1-D or do not match the ruler.
    - `along() -> np.ndarray`: the ruler metres of the finite readings.
    - `breaks() -> np.ndarray`: (k − 1,) over the finite readings, True where missing readings were skipped.
    - `columns() -> np.ndarray`: (1, k) float, the finite readings.
  - `measure_mag(lines: Sequence[MagLine], should_stop: Callable[[], bool] = lambda: False, tuning: Tuning = MAG_TUNING) -> DestaggerResult`. It raises `TypeError` when given anything but `MagLine`s, and `measure_destagger` raises `TypeError` when given a `MagLine`. Both share one private loop over `(axis, kind)` groups into `_measure_axis`.
  - `traverse_lines(mag: MagFile, grid: Grid, placements: Mapping[str, tuple[int, GridPlacement]] | None = None) -> list[MagLine]` in `nsgeo/destagger/mag.py`:
    - It reads `mag.readings()`, never any cleanup step.
    - Each key's row is put in walked order with `Traverse.walked` (`mag.traverses(grid)[row]`).
    - It is placed at `replace(placement, travel_shift=0.0).along(mag.n_readings, mag.setup.readings_per_metre)`, with no carries. This keeps the placement's scale and ignores its destagger (C1).
    - `None` takes every traverse as the file places it, keyed by its label (`"traverse 1"`, …).
    - It lives in `nsgeo.destagger`, not `nsgeo.mag`: `nsgeo.model` imports `nsgeo.mag`, and `nsgeo.destagger` must not end up in that chain.
  - Exports from `nsgeo.destagger`: `MAG_TUNING`, `MagLine`, `measure_mag`, `traverse_lines`.

`_measure_axis` takes `group: Sequence[MeasureLine | MagLine]` and keeps its four exclusion loops, one check per line each:

- **NO_DISTANCE:** a `MagLine` always has a distance.
- **TIME_SETTINGS:** only `MeasureLine`s are compared. A `MagLine` has no time settings and is always kept.
- **TOO_SHORT:** `usable_m(along, breaks, tuning)`.
- **NO_NEIGHBOUR:** unchanged.

After the exclusions, the weighting depends on the input:
- radar lines are weighted as today: bins cut to the fewest, `bin_medians`, `time_window`;
- `MagLine`s pass `columns()` with gain `np.ones(1)` and window `np.arange(1)`.

From `pair_curves` on, there is one path.

Test data: an in-memory zigzag over a field of blobs, written once in the test file.

```python
def field(along, offset):  # 40 Gaussian blobs, seed 0: centres uniform over 20 m along x 12 m across,
    ...                    # sigma 0.3-0.8 m, amplitude +-(5-30) nT, background 0

def zigzag(stagger, rows=24, length=20.0, per_metre=8.0, directions=None, moved=None, gaps=None):
    """MagLines keyed 'traverse N': traverse r at offset 0.25 + 0.5 r, axis y, walked +1 for
    even r and -1 for odd r (or `directions`). Reading j sits at its placed metre
    p_j = placement.along(n, per_metre) with travel_shift 0, and records field(p_j + d *
    (stagger + moved.get(r, 0)), offset). So Measure should find `stagger`, and a moved
    traverse its own `stagger + moved[r]`. `gaps` maps r to a slice of readings set to NaN."""
```

- [ ] **Step 1: Write the failing tests** in `test_destagger_mag.py`:

```python
@pytest.mark.parametrize("stagger", [-0.25, 0.0, 0.2])
def test_a_zigzag_grid_gives_its_stagger(stagger):
    result = measure_mag(zigzag(stagger))
    (axis,) = result.axes.values()
    assert axis.destagger == pytest.approx(stagger, abs=0.02) and axis.lines_used == 24

def test_a_one_way_grid_has_no_stagger_to_measure():
    result = measure_mag(zigzag(-0.25, directions=[1] * 24))
    (axis,) = result.axes.values()
    assert axis.destagger is None and axis.reason == ONE_WAY
    assert all(r.reason == NO_NEIGHBOUR for r in result.lines.values())

def test_a_gap_splits_a_traverse_and_nothing_reads_across_it():
    lines = zigzag(-0.25, gaps={6: slice(70, 86)})  # 2 m missing mid-traverse, walked +1
    six = lines[6]
    assert six.along().size == 160 - 16 and int(six.breaks().sum()) == 1
    axis_m = np.arange(0.0, 20.0, STEP_M)
    _, valid = line_profiles(six.columns(), six.along(), axis_m, np.ones(1), np.arange(1), six.breaks(), MAG_TUNING)
    lo, hi = six.ruled.distance[69], six.ruled.distance[86]
    assert not valid[(axis_m > lo - MAG_TUNING.end_trim_m) & (axis_m < hi + MAG_TUNING.end_trim_m)].any()
    result = measure_mag(lines)
    assert result.lines[six.key].status is not LineStatus.NOT_MEASURED
    assert next(iter(result.axes.values())).destagger == pytest.approx(-0.25, abs=0.02)

def test_a_traverse_with_no_readings_is_too_short():
    lines = zigzag(-0.25, gaps={3: slice(0, 160)})
    assert measure_mag(lines).lines[lines[3].key].reason == TOO_SHORT

def test_a_traverse_off_on_its_own_gets_its_own_value_per_the_tuning():
    lines = zigzag(-0.25, moved={11: 0.4})
    own = measure_mag(lines).lines[lines[11].key]
    assert own.status is LineStatus.OWN and own.destagger == pytest.approx(0.15, abs=0.08)  # spike: 0.093
    strict = measure_mag(lines, tuning=replace(MAG_TUNING, min_own_m=1.0))
    assert strict.lines[lines[11].key].status is not LineStatus.OWN

def test_measure_mag_stops_when_asked():
    with pytest.raises(MeasureStopped):
        measure_mag(zigzag(-0.25), should_stop=lambda: True)

def test_the_two_inputs_are_never_mixed():
    with pytest.raises(TypeError):
        measure_mag([object()])
    with pytest.raises(TypeError):
        measure_destagger(zigzag(0.0)[:1])

def test_a_mag_line_must_match_its_ruler():
    with pytest.raises(ValueError, match="3 readings for 4 places"):
        MagLine("t", np.zeros(3), RuledLine("y", 1, 0.25, np.arange(4.0), np.zeros(3, bool)))
```

Tests of `traverse_lines` use a Grad601 file written with `tests.mag_data.write_grad601` into `tmp_path`: 8 rows × 32 readings, row r holding `100 * r + arange(32)`, opened with `MagFile.open(path, "M", MagSetup())` on a 4 × 4 m mag grid.

```python
def test_traverse_lines_read_each_row_in_walked_order(small):
    lines = traverse_lines(small.mag, small.grid)
    assert [ln.key for ln in lines] == [f"traverse {r + 1}" for r in range(8)]
    for t, ln in zip(small.mag.traverses(small.grid), lines):
        assert np.array_equal(ln.readings, t.walked(small.mag.readings()[t.row]))
        assert ln.ruled.direction == t.placement.direction

def test_traverse_lines_keep_the_scale_and_ignore_the_destagger(small):
    t = small.mag.traverses(small.grid)[2]
    typed = replace(t.placement, scale=1.1, travel_shift=0.4)
    (ln,) = traverse_lines(small.mag, small.grid, {"k": (2, typed)})
    assert np.allclose(ln.ruled.distance, replace(typed, travel_shift=0.0).along(32, 8.0))
    assert ln.ruled.distance.size == 32 and not ln.ruled.carries.any()
```

(That cleanup steps are never applied is tested where they can be set: Task 4, `test_cleanup_steps_do_not_change_the_measure`.)

- [ ] **Step 2: Run them to make sure they fail.** Run: core command on `test_destagger_mag.py`. Expected: ImportError on `MagLine`.
- [ ] **Step 3: Implement** `MagLine`, the `_measure_axis` generalisation, `measure_mag`, `MAG_TUNING`, `traverse_lines`, the exports, and the README rows:
  - `MagLine`: "One magnetometer traverse to measure: its readings in walked order (NaN where missing) and its place on the grid's ruler at destagger 0."
  - `measure_mag`: "`measure_destagger` for magnetometer traverses, with `MAG_TUNING`."
  - `MAG_TUNING`: "Measure's numbers for magnetometer traverses, tuned on six Grad601 grids."
  - `traverse_lines`: "A mag file's traverses as `MagLine`s: its readings, never its cleanup steps, placed as given at destagger 0."
- [ ] **Step 4: Run the mag tests and every GPR Measure test.** Run: core command on `test_destagger_mag.py test_destagger_tuning.py test_destagger_grid.py test_destagger_lines.py test_destagger_breaks.py test_destagger_profiles.py test_public_api.py`. Expected: all pass, no skips.
- [ ] **Step 5: Lint**, then commit: `git add packages/nsgeo-core && git commit -m "feat(destagger): Measure reads a magnetometer traverse, one comparison path (M19b Plan B)"`

---

### Task 3: Tune Measure on the six real Grad601 grids, and record it

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/destagger/tuning.py` (`MAG_TUNING`: its values and the record)
- Modify: `packages/nsgeo-core/tests/mag_data.py`. Add `neighbour_lag(mag: MagFile, grid: Grid, shift: float, signed: bool) -> float`, generalised from `_median_neighbour_lag` in `test_mag_real_files.py`. With `signed`, each pair's lag is multiplied by the first traverse's direction. That test is then switched to call it with `signed=False`, which gives the same numbers.
- Test: `packages/nsgeo-core/tests/test_destagger_mag_real_files.py`. It skips without `MAG_FILES`, like `test_mag_real_files.py`.

**Interfaces:**
- Consumes: Task 2's `traverse_lines`, `measure_mag`, `MagLine`, `MAG_TUNING`, and `Tuning`.
- Produces: final `MAG_TUNING` values. Nothing else changes shape.

Helpers in the test file:
- `mag_of(name, setup=MagSetup())`: returns `(MagFile, Grid)`, with a 30 × 30 m mag grid at (0, 0).
- `lines_of(name, setup=MagSetup())`: `traverse_lines` on that file and grid.
- `value_of(name, setup=MagSetup())`: the one axis's `destagger` from `measure_mag(lines_of(...))`.
- `moved(line, m)`: the line with `ruled.distance − ruled.direction * m`, so it needs `m` more destagger.
- `skewed(lines, per_traverse)`: the line in offset order r, moved `r * per_traverse`.

**Tuning procedure** (a sweep script in the session scratchpad; do not commit it):

1. Start from the current `MAG_TUNING`.
2. Vary each field alone, with the rest held:
   - `end_trim_m` 0–2.0
   - `lowpass_m` 0.15–0.5
   - `highpass_m` 3–10
   - `min_correlation` 0.05–0.3
   - `clear_ratio` 0.6–0.9
   - `min_own_m` 0.10–0.30
   - `agree_m` 0.10–0.25
   - `agree_fraction` 0.2–0.5
   - `change_m` 0.25–0.6
   - `decisive_ratio` 0.5–0.8
   - `own_gain` 0–0.05
3. For each field, record the range where every test below passes.
4. Within that range, choose the value that gives the fewest *changes partway along* and *no clear match* notes on the six unmodified grids.
5. Record each field's chosen value, its working range, and the reason, as comments beside `MAG_TUNING`, in the style of `per_line.py`'s threshold block. Under them, record each file's grid value and spread, its traverses used, and its counts of own values, *changes partway along* and *no clear match*. Also record "Clipped readings (about ±100 nT) are kept: clipping at ±50 nT moves no grid value by more than <n> m."

Do not tune until a file passes. A grid that measures far from −0.25 m is reported with its numbers (spec). If the notes stay frequent at every setting, keep the best one, record the counts, and say so in the task report: the walkthrough judges them.

- [ ] **Step 1: Write the tests.** `RECORDED` and `NOTES` start as the spike's values and are fixed after tuning:

```python
RECORDED = {"example1.dat": -0.25, "example2.dat": -0.17, "example3.dat": -0.28,
            "example4.dat": -0.29, "example5.dat": -0.34, "example6.dat": -0.26}

@pytest.mark.parametrize("name", sorted(RECORDED))
def test_each_real_grid_measures_its_recorded_value(name):
    (axis,) = measure_mag(lines_of(name)).axes.values()
    assert axis.destagger == pytest.approx(RECORDED[name], abs=0.03)
    assert -0.40 <= axis.destagger <= -0.10 and axis.spread_m <= 0.06

def test_example1_measures_minus_a_quarter_metre():
    (axis,) = measure_mag(lines_of("example1.dat")).axes.values()
    assert axis.destagger == pytest.approx(-0.25, abs=0.03)

@pytest.mark.parametrize("name", sorted(RECORDED))
def test_the_measured_value_lines_up_real_neighbours(name):
    mag, grid = mag_of(name)
    assert neighbour_lag(mag, grid, 0.0, signed=True) >= 0.3  # spike: 0.375 to 0.69
    assert abs(neighbour_lag(mag, grid, value_of(name), signed=True)) <= 0.125  # spike: -0.0625 to 0.125

def test_unrelated_traverses_have_no_clear_match():
    # example1's even rows with example2's odd rows (spike: peak 0.034)
    (axis,) = measure_mag(mixed).axes.values()
    assert axis.destagger is None and axis.reason == UNCLEAR

def test_orientation_does_not_change_the_value():  # Review Focus 1
    for setup in (MagSetup(axis="x", far_y=True), MagSetup(far_x=True), MagSetup(far_y=True)):
        assert value_of("example1.dat", setup) == pytest.approx(value_of("example1.dat", MagSetup()), abs=0.005)

def test_example3_is_measured_on_its_near_half():  # Review Focus 2
    (axis,) = measure_mag(lines_of("example3.dat")).axes.values()
    assert axis.lines_used >= 52

@pytest.mark.parametrize("move", [0.30, -0.50])
def test_a_real_traverse_moved_gets_its_own_value(move):
    # k: the middle traverse of example1 among those that keep the grid value unmoved
    assert got.status is LineStatus.OWN and got.destagger == pytest.approx(grid + move, abs=0.10)

def test_two_adjacent_moved_traverses_are_both_recovered():
    # k and k + 1 moved +0.30 each: both OWN, each within 0.10 of grid + 0.30
def test_the_neighbours_of_a_moved_traverse_keep_their_status():
    # k moved +0.30: k - 1 and k + 1 keep their unmoved status, values within 0.05
def test_a_skew_creates_no_own_values():
    # 0.02 m per traverse: grid value within 0.01 of unskewed,
    # and every traverse at the grid value unskewed stays within 0.20 m of it
def test_clipped_readings_are_kept():
    # example5 with readings clipped at +-50 nT: grid value within 0.01 of unclipped

NOTES = {...}  # name -> (own, changes, no_match), from the final tuning
@pytest.mark.parametrize("name", sorted(NOTES))
def test_the_per_traverse_notes_are_as_recorded(name):
```

- [ ] **Step 2: Run them** with the starting `MAG_TUNING`. Run: core command on `test_destagger_mag_real_files.py`.

  Expected to pass, as the spike measured: the recorded-value, example1, neighbour-lag, orientation, example3, unrelated and clipped tests.

  May fail until tuned: the injected-move, skew and `NOTES` tests.

  No skips either way.
- [ ] **Step 3: Sweep, choose and record** as the procedure says. Then set `RECORDED` and `NOTES` from the chosen tuning.
- [ ] **Step 4: Run** the real-file tests, the Task 2 synthetic tests (they must still pass with the new values), and `test_mag_real_files.py`. Expected: all pass, no skips.
- [ ] **Step 5: Lint**, then commit: `git add packages/nsgeo-core && git commit -m "feat(destagger): Measure tuned on six Grad601 grids; values and counts recorded (M19b Plan B)"`. No data files are staged: check `git status` first.

---

### Task 4: Measure in Edit lines on a magnetometer grid

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/destagger_job.py`. Add `MagMeasureJob`; give `measure_summary` a `noun` parameter.
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/edit_lines_dialog.py`:
  - stop hiding the Measure button (about line 454, and its comment);
  - the `_measure` mag branch;
  - `_show_progress`;
  - `_land`'s summary calls;
  - new constants.
- Modify: `docs/guide/getting-started.md:1484`
- Modify: `packages/nsgeo-qgis/tests/qgis/test_plugin_edit_lines_mag.py`. In `test_only_scale_and_destagger_can_be_edited_on_mag`, `measure_button` leaves the hidden list and is asserted visible.
- Modify: `packages/nsgeo-qgis/tests/plugin_testing.py`. Add `staggered_grad601(folder, name, grid, setup, stagger, field) -> Path`. For each `traverses(setup, grid, rows, readings)` traverse, it writes `20 + field(offset, along + d * stagger)` in stored order: reversed where `Traverse.reversed`. The 20 nT background keeps runs of 0.00 from being read as missing.
- Test: `packages/nsgeo-qgis/tests/pure/test_pure_destagger_job.py` (add only), new `packages/nsgeo-qgis/tests/qgis/test_plugin_edit_lines_mag_measure.py`

**Interfaces:**
- Consumes:
  - from Task 2: `traverse_lines`, `measure_mag`, `MagLine`, `MeasureStopped`, `DestaggerResult`;
  - from the plugin: `traverse_row(key)` (`line_edit.py`) and `session.mag_file_on`, `session.mag_key`.
- Produces:
  - `MagMeasureJob(mag: MagFile, grid: Grid, rows: Mapping[str, tuple[int, GridPlacement]])`, a `RefineJob` with:
    - `prepared: dict` (always empty), `unreadable: dict` (always empty), `result: DestaggerResult | None`, `stopped: bool`, `progress = (0, 0)`;
    - `run(should_stop)`: `self.result = measure_mag(traverse_lines(...), should_stop)`, with `MeasureStopped` setting `stopped`. A file that cannot be read (`OSError`, `MagFileError`) is not caught: the `Refiner` reports it through `_measure_error`.
  - `measure_summary(result, filled, unreadable, labels, limit=MAX_NAMES, noun="lines")`: `noun` replaces "lines" in "from {n} lines". GPR calls are unchanged.
  - Constants in the dialog:
    - `MAG_MEASURE_TIP` = "Works out the destagger from the grid's own readings: every traverse is compared with its neighbours walked the other way, over its whole length, whatever is selected. The grid's steps (Zero the grid, Destripe, Despike) are not used, and nothing is compared across missing readings. The selection only chooses which rows get filled: the Destagger box gets the grid's value and each selected traverse its own. Nothing changes until OK."
    - `MAG_MEASURE_NO_TARGETS` = "Select the traverses to fill, then press Measure."
    - `MAG_FILE_REPLACED` = "The grid's file changed since this table opened, so nothing was measured. Close Edit lines and open it again."

**The `_measure` mag branch.** It runs after the site check and the selection check, and reuses `_measure_snapshot`:

1. `mag = session.mag_file_on(grid_id)`. If it is None, or `session.mag_key(mag)` is not the file key the rows were built from (kept at `__init__`), say `MAG_FILE_REPLACED` and return.
2. `rows = {key: (traverse_row(key), placement) for key, placement in snapshot.items()}`.
3. Start a `_MeasureRun` with `paths={}` and `gps_note=""`; its `job` annotation widens to `MeasureJob | MagMeasureJob`.

`_land` passes `noun="traverses"` to both summary calls on mag. `_show_progress` says "Measuring… comparing traverses" on mag.

- [ ] **Step 1: Write the failing tests.**

Pure tests (`test_pure_destagger_job.py`), with a file from `tests`-style `write_grad601` in `tmp_path`:

```python
def test_mag_job_measures_the_rows_it_was_given(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(job_module, "measure_mag", lambda lines, stop: seen.append(lines) or DestaggerResult({}, {}))
    job = MagMeasureJob(mag, grid, {"m#2": (1, placement_1), "m#3": (2, placement_2)})
    job.run(lambda: False)
    assert [ln.key for ln in seen[0]] == ["m#2", "m#3"] and job.prepared == {} and not job.stopped

def test_mag_job_stopped_keeps_no_result(...):  # canned measure_mag raising MeasureStopped
    assert job.stopped and job.result is None

def test_the_summary_can_name_traverses():
    assert measure_summary(result_24, keys, {}, labels, noun="traverses").startswith(
        "Measured -0.250 m from 24 traverses (±0.010 m).")
```

QGIS tests (`test_plugin_edit_lines_mag_measure.py`):
- The fixture is a site with mag grid `M1`: 12 × 20 m, axis y, 24 traverses of 160 readings. It holds `staggered_grad601(..., stagger=-0.25)`, opened with `MagSetup(axis="y")`.
- `make` is a fixture that opens `EditLinesDialog(session, "M1")`.
- Helpers `_shift(dialog, row)` and `Canned` follow `test_plugin_edit_lines_measure.py`.

```python
def test_measure_shows_on_a_mag_grid(make):
    assert dialog.measure_button.isVisibleTo(dialog) and dialog.measure_button.toolTip() == MAG_MEASURE_TIP

def test_measure_fills_the_selected_traverses_and_the_box(make):
    # select rows 0-3, measure, wait for landing
    assert dialog.destagger_spin.value() == pytest.approx(-0.25, abs=0.03)
    assert all(_shift(dialog, r) == pytest.approx(-0.25, abs=0.05) for r in range(4))
    assert all(_shift(dialog, r) is None for r in range(4, 24))
    assert dialog.status.text().startswith("Measured -0.2") and "from 24 traverses" in dialog.status.text()

def test_ok_writes_the_measured_destagger_to_the_file(make):
    # after landing, accept(): session.mag_file_on("M1").shifts[r] == the row's value for r < 4, 0.0 after

def test_measure_reads_the_pending_scale_not_the_destagger(make, monkeypatch):  # Review Focus 4
    # type Scale 1.05 and Destagger 0.4 on row 0; capture measure_mag's lines:
    # row 0's ruled.distance equals its placement at scale 1.05, travel_shift 0

def test_cleanup_steps_do_not_change_the_measure(make):
    # same box value and row values with Zero, Destripe and Despike all on for M1 as with none

def test_a_one_way_mag_grid_says_there_is_nothing_to_measure(...):  # MagSetup(zigzag=False)
    assert "every line was walked the same way" in dialog.status.text()  # the core's ONE_WAY reason, as on GPR

def test_stop_changes_nothing(make): ...  # as the GPR test, with Canned patched over job_module.measure_mag
def test_an_edit_while_measuring_discards_the_results(make): ...  # Review Focus 5: MEASURE_DISCARDED
def test_a_replaced_file_is_not_measured(make): ...  # Review Focus 3: MAG_FILE_REPLACED, no job starts
def test_a_missing_file_is_reported_and_changes_nothing(make):  # file deleted after the dialog opened
    assert dialog.status.text().startswith("Could not measure:") and dialog.status.text().endswith("Nothing was changed.")
def test_measure_with_nothing_selected_says_what_to_do(make):
    assert dialog.status.text() == MAG_MEASURE_NO_TARGETS

@pytest.mark.skipif(not MAG_FILES, reason="no real mag files")
def test_measure_on_a_real_mag_grid(...):  # example1 on a 30 x 30 m grid: box -0.25 +- 0.03
```

- [ ] **Step 2: Run them to make sure they fail.** Run: pure command on `packages/nsgeo-qgis/tests/pure/test_pure_destagger_job.py`, and QGIS command on `test_plugin_edit_lines_mag_measure.py test_plugin_edit_lines_mag.py`. Expected: ImportError on `MagMeasureJob` and `MAG_MEASURE_TIP`.
- [ ] **Step 3: Implement** the job, the summary `noun`, and the dialog changes.
- [ ] **Step 4: Replace the guide sentence** at `docs/guide/getting-started.md:1484` with a paragraph wrapped at 80 columns. It says, in the guide's voice:
  - **Measure** works on a magnetometer grid as on a GPR grid: in **Edit lines**, select the traverses to fill and press **Measure**.
  - It compares each traverse with its neighbours walked the other way, using the file's own readings.
  - The grid's steps and any destagger already typed are ignored, so pressing it twice gives the same value. Nothing is compared across missing readings.
  - The **Destagger** box gets the grid's value and each selected traverse its own. The summary names traverses that get their own value, change partway along or have no clear match.
  - **Stop** stops it, and nothing changes until **OK**.
- [ ] **Step 5: Run** the new and changed tests, then the GPR dialog tests unchanged. Run: QGIS command on `test_plugin_edit_lines_mag_measure.py test_plugin_edit_lines_mag.py test_plugin_edit_lines_measure.py test_plugin_edit_lines_gps.py`, and pure command on `packages/nsgeo-qgis/tests/pure`. Expected: all pass. The only skips allowed are those already present on main.
- [ ] **Step 6: Lint**, then commit: `git add packages/nsgeo-qgis docs/guide && git commit -m "feat(edit-lines): Measure on a magnetometer grid (M19b Plan B)"`

---

## After the tasks

- Full suites: run core, pure and QGIS, and compare against main's known failure (`test_an_open_cut_shows_the_message_when_its_engine_goes_away` fails on this laptop on main too).
- Walkthrough on a fresh profile before any merge (spec, Testing). Use the six example grids, plus the Copley Mound site if the Seagate drive is at hand. Its checks:
  - the button and tooltip;
  - each grid's value against `RECORDED`;
  - Stop;
  - the notes, read against the map: do the *changes partway along* traverses look like it?
  - OK writes the shifts, and the map lines up.
- README walk note and roadmap row after the walk, as for Plan A.
