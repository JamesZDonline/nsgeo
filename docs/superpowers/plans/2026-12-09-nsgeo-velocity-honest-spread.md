# Velocity dialog, second piece: an uncertainty from the fits' own scatter — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** No ± on a single fit. Each fit is flagged only when it is poorly constrained or far
from the other fits. An average is a plain mean, with its ± and range taken from the fits'
scatter. A check for a trend of velocity with apex time replaces the "may be layered" warning.

**Architecture:**
- **Core.** A new pure core module, `nsgeo.velocity_spread`, holds the statistics: spread,
  far-from-others and the apex trend. `nsgeo.velocity_fit` holds the poorly-constrained rule.
- **The record.** `VelocitySource.from_fits` writes a new `"mean"` method, and a new schema
  version keeps older builds from misreading it.
- **The plugin** only formats. The dialog, the Survey tooltip and the Profile panel call into the
  core.

**Tech Stack:** Python (3.9-compatible: QGIS on macOS), numpy/`math`/`statistics` (no scipy in
the core), `qgis.PyQt`; pytest; ruff.

**Spec:** `docs/superpowers/specs/2026-12-09-nsgeo-velocity-honest-spread-design.md`. Read it
first. Its numbered sections "Proposed to the owner…" 1–6 are cited below as D1–D6.

## Global Constraints

- **Where to work.** `/home/jameszd/Documents/GitHub/nsgeo/.worktrees/nsgeo-velocity-dialog-rdp-csv`
  (branch `nsgeo-velocity-dialog-rdp-csv`), on top of the first piece. `V=/home/jameszd/Documents/GitHub/nsgeo`
  holds the venvs, and `W` is the worktree.
- **All three test tiers before a task is done:**
  - **Core:** `cd packages/nsgeo-core && PYTHONPATH=src $V/.venv/bin/python -m pytest -q tests/test_velocity.py <files>`.
    List `tests/test_velocity.py` first: `test_velocity_fit.py` alone fails to collect.
  - **Pure:** `PYTHONPATH=$W/packages/nsgeo-core/src:$W/packages/nsgeo-qgis $V/.venv/bin/python -m pytest -q packages/nsgeo-qgis/tests/pure`.
    This tier checks the core boundary, signals, and that the README lists every public name.
  - **QGIS:** from `W`, `QT_QPA_PLATFORM=offscreen $V/.venv-qgis/bin/python -m pytest -q -p no:cacheprovider <files>`.
    The velocity dialog suites take about 4 minutes.
  - **Known failure:** `test_plugin_cut_sections::…engine_goes_away` fails on main too. Ignore it.
- **Lint:** `$V/.venv/bin/ruff check . && $V/.venv/bin/ruff format --check .`.
- **Python 3.9:** `from __future__ import annotations` in every new module; no `match`.
- **Imports and the README:**
  - The plugin imports Qt only through `qgis.PyQt`.
  - From the core it imports only names in a module's `__all__`.
  - Every new public core name goes in `__all__` and gets a row in `packages/nsgeo-core/README.md`.
- **Qt slots:** every slot body is wrapped in `try … except Exception:  # noqa: BLE001`, logging to
  `QgsMessageLog` as the dialog's other slots do.
- **Precision:** 3 decimals for velocity and 1 for RDP, always through `velocity_number` and
  `rdp_number`.
- **Unchanged rules:** an untouched Apply or OK keeps the stored velocity and record exactly; a
  picked fit or an applied average is stored unrounded.
- **Exact copy** (`{v}`/`{lo}`/`{hi}` = `velocity_number`, `{r}` = `rdp_number`, times `:.1f`):
  - **Table:**
    - headers `"v (m/ns)"` and `"RDP"`;
    - flags `"far from the other fits"` and `"poorly constrained"`, in that order, before the
      existing carry, cannot-measure and applied notes, joined with `"; "`.
  - **Average line:**
    - 3 or more ticked: `"{v} ± {se} m/ns · RDP {r} ± {rse}"`;
    - 1 or 2 ticked: `"{v} m/ns · RDP {r}"`.
  - **Line under it:**
    - 3 or more ticked: `"… · apex from {a} to {b} ns · v from {lo} to {hi}"`;
    - 2 ticked: `"… · apex from {a} to {b} ns · v {lo} and {hi}"`;
    - 1 ticked: `"… · apex {a} ns"`.
  - **Note under the box:** `"Each fit counts once."`
  - **Depth warning:** `"Velocity rises with apex time, from about {v_lo} at {t_lo} ns to {v_hi} at {t_hi} ns; one number may not suit every depth."`
    It says `falls` when the slope is negative.
  - **Depth note:** `"Too few fits to check for a change with depth."`
  - **An average applied before this change:** `"This velocity is the average of {n} fits{when}, weighted the old way; these fits now average {v}."`
    Without the clause: `"This velocity is the average of {n} fits{when}, weighted the old way."`
  - **Survey tooltip:** `"  apex {t} ns · {v} m/ns"`.
  - **Delete fit question:** `"Delete {who} ({v} m/ns)?"`.
  - **CSV header:** `line,fit,apex_ns,apex_trace,apex_distance_m,v_m_ns,rdp,rms_ns,points,flag`.
- **Stored data:** `StoredFit` is unchanged, and its `v_stderr_m_ns` stays stored. `"weighted
  mean"` records still load, but are never written again.

## Review Focus

1. **A site holding only an old `"weighted mean"` record** must save at its old version (3, or
   higher only for other features). Main can then still open it. → Task 2 test
   `test_an_old_weighted_record_alone_keeps_version_3`.
2. **Three ticked fits with one velocity** (spread 0) read `± 0.000` and do not crash. If those
   are the only listed fits, no "far" flag appears. → Task 1 `test_zero_spread…`; Task 2
   `test_three_identical_fits_average_with_zero_spread`.
3. **A grid whose listed fits include ones that cross a carry or can't be measured:** they are left
   out of the far-from-others pool and its count of 5. → Task 4
   `test_far_pool_leaves_out_fits_across_a_carry`.
4. **An old weighted record whose members were all deleted:** the note keeps "weighted the old way",
   drops the clause, and does not raise. → Task 5 `test_old_record_with_no_members_left`.
5. **A fit at exactly σ/v = 0.2** is not flagged, because the rule is strict `>`. → Task 1
   `test_poorly_constrained_is_strictly_over_a_fifth`.

## Order

Task 1, then Tasks 2 and 3 in parallel, then Task 4, then Task 5.
- Task 3 touches no file that Tasks 2, 4 or 5 change, except a separate hunk of
  `profile_dock.py`.
- Tasks 2, 4 and 5 all edit `velocity_dialog.py` and its tests, so they run one after another.

---

### Task 1: Core — the statistics and the poorly-constrained rule

**Files:**
- Create: `packages/nsgeo-core/src/nsgeo/velocity_spread.py`
- Modify: `packages/nsgeo-core/src/nsgeo/velocity_fit.py` (new constant and function, in `__all__`)
- Modify: `packages/nsgeo-core/README.md` (a `nsgeo.velocity_spread` table next to `nsgeo.velocity_source`; two rows in `nsgeo.velocity_fit`'s table)
- Modify: `packages/nsgeo-core/tests/public_modules.py` if it lists public modules
- Test: `packages/nsgeo-core/tests/test_velocity_spread.py` (new), `packages/nsgeo-core/tests/test_velocity_fit.py`

**Interfaces:** Produces:
- **`nsgeo.velocity_spread`**, with all of these in `__all__`:
  - `Spread` (frozen dataclass): `n: int`, `mean: float`, `sd: float | None` and
    `se: float | None` (`None` when `n == 1`), and `lo: float`, `hi: float`.
  - `fit_spread(values: Sequence[float]) -> Spread`.
    - `sd` is the sample SD (n − 1), and `se = sd / √n`.
    - Raises `ValueError` for no values or a value that is not finite.
  - `FAR_SIGMAS = 2.0`, `FAR_MIN_FITS = 5`.
  - `far_from_others(values: Mapping[K, float]) -> frozenset[K]`. A key is in the result when
    `|v − mean(others)| > FAR_SIGMAS × sample_sd(others)`.
    - When the others' SD is 0, a key is in it when `v != mean(others)`.
    - With fewer than `FAR_MIN_FITS` values, the result is empty.
  - `TREND_SIGMAS = 2.0`, `TREND_MIN_FITS = 4`.
  - `ApexTrend` (frozen dataclass): `slope`, `slope_se` (m/ns per ns), `t_lo`, `t_hi` (the
    shallowest and deepest apex), and `v_lo`, `v_hi` (the fitted line at those times).
    - Property `clear -> bool` is `abs(slope) > TREND_SIGMAS * slope_se`.
  - `apex_trend(points: Sequence[tuple[float, float]]) -> ApexTrend | None` takes `(apex_ns, v)`
    pairs and fits them by ordinary least squares.
    - `slope_se = sqrt(Σres² / (n − 2)) / sqrt(Σ(t − t̄)²)`.
    - Returns `None` when `n < TREND_MIN_FITS` or every apex time is equal (exact equality).
- **In `nsgeo.velocity_fit`:**
  - `POORLY_CONSTRAINED_RATIO = 0.2`;
  - `poorly_constrained(v_m_ns: float, sigma_m_ns: float) -> bool`, which is
    `sigma / v > POORLY_CONSTRAINED_RATIO`.

- [ ] **Step 1: Write the failing tests**

```python
# test_velocity_spread.py
def test_fit_spread_of_three():
    s = fit_spread([0.10, 0.12, 0.14])
    assert (s.n, s.lo, s.hi) == (3, 0.10, 0.14)
    assert s.mean == pytest.approx(0.12) and s.sd == pytest.approx(0.02)
    assert s.se == pytest.approx(0.011547005)

def test_fit_spread_of_one_has_no_sd():
    s = fit_spread([0.1])
    assert (s.n, s.mean, s.sd, s.se, s.lo, s.hi) == (1, 0.1, None, None, 0.1, 0.1)

def test_fit_spread_refuses_nothing_and_non_finite():
    for bad in ([], [0.1, float("nan")]):
        with pytest.raises(ValueError):
            fit_spread(bad)

def test_far_from_others_at_the_two_sd_edge():
    # others of e: mean 0.115, sd 0.012910 -> e is far when |e - 0.115| > 0.025820
    assert far_from_others(dict(a=0.10, b=0.11, c=0.12, d=0.13, e=0.141)) == {"e"}
    assert far_from_others(dict(a=0.10, b=0.11, c=0.12, d=0.13, e=0.140)) == frozenset()

def test_far_from_others_needs_five():
    assert far_from_others(dict(a=0.1, b=0.1, c=0.1, e=0.5)) == frozenset()

def test_zero_spread_others_flag_only_a_differing_fit():
    assert far_from_others(dict(a=0.1, b=0.1, c=0.1, d=0.1, e=0.12)) == {"e"}
    assert far_from_others(dict(a=0.1, b=0.1, c=0.1, d=0.1, e=0.1)) == frozenset()

def test_a_clear_rise_with_apex_time():
    t = apex_trend([(5, 0.100), (15, 0.112), (25, 0.118), (35, 0.131)])
    assert t.clear and t.slope == pytest.approx(0.00099)
    assert (t.t_lo, t.t_hi) == (5, 35)
    assert t.v_lo == pytest.approx(0.1004) and t.v_hi == pytest.approx(0.1301)

def test_a_slope_inside_its_error_is_not_clear():
    assert not apex_trend([(5, 0.110), (15, 0.125), (25, 0.105), (35, 0.122)]).clear  # t = 0.31
    assert not apex_trend([(2, 0.12), (4, 0.10), (6, 0.13), (8, 0.11)]).clear  # slope 0

def test_a_falling_trend_has_a_negative_slope():
    t = apex_trend([(5, 0.131), (15, 0.118), (25, 0.112), (35, 0.100)])
    assert t.clear and t.slope < 0

def test_no_trend_from_three_fits_or_one_apex_time():
    assert apex_trend([(5, 0.1), (15, 0.11), (25, 0.12)]) is None
    assert apex_trend([(5, 0.1), (5, 0.11), (5, 0.12), (5, 0.13)]) is None

# test_velocity_fit.py
def test_poorly_constrained_is_strictly_over_a_fifth():
    assert not poorly_constrained(0.1, 0.02)
    assert poorly_constrained(0.1, 0.0201)
```

- [ ] **Step 2: Run them and see them fail.** Run
  `cd packages/nsgeo-core && PYTHONPATH=src $V/.venv/bin/python -m pytest -q tests/test_velocity.py tests/test_velocity_spread.py tests/test_velocity_fit.py`.
  Expected: an ImportError or NameError.
- [ ] **Step 3: Implement the interfaces above.** Use `statistics.fmean` / `statistics.stdev` or
  numpy. Exclude each key's own value from its "others" by index, not by value, because two fits
  can share a velocity.
- [ ] **Step 4: Run the core tier and the pure tier, and lint.** All pass. The pure tier checks the
  README rows.
- [ ] **Step 5: Commit.** Message: `feat(core): velocity_spread -- a spread, far-from-others and the apex trend; poorly_constrained`.

---

### Task 2: An average is a plain mean, with a new record method and schema version

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/velocity_source.py`
  - `METHOD_MEAN`, `is_average`, and `from_fits` using `fit_spread`;
  - the module docstring;
  - keep `weighted_mean` until Task 5.
- Modify: `packages/nsgeo-core/src/nsgeo/project.py`
  - `MEAN_RECORD_SCHEMA_VERSION`;
  - `READABLE_SCHEMA_VERSIONS`;
  - `save_site`'s chain (lines ~473–498).
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/velocity_dialog.py`
  - `_refresh_average`;
  - `_WEIGHT_NOTE` → `"Each fit counts once."`;
  - drop `_cannot_weight` and the `weighted_mean` import;
  - `_note` (line ~597) and `_memberships` (line ~933) use `record.is_average`;
  - `self._average` becomes `tuple[float, float | None] | None`, and `_on_use_average` takes only
    its velocity.
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py:432` (`record.is_average`), and
  `velocity_records.fit_record`'s docstring.
- Modify: the core README rows for `VelocitySource`, `METHOD_*`; `docs/guide/getting-started.md`
  - near line 83, add: a site with an average applied by this version saves as schema version 7,
    which older versions refuse;
  - lines 207–210, the average part only: "their plain average: each fit counts once".
- Test: `packages/nsgeo-core/tests/test_velocity_source.py`, `packages/nsgeo-core/tests/test_project.py`.
- Update to the plain mean the tests in `packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_dialog.py`
  and `test_plugin_grid_velocity_dialog.py` that pin weighted averages or `_cannot_weight`.
  - The helper `_average_text(v, sg)` gains the 1–2 fit form.
  - Leave the flag and table tests alone; Task 4 owns them.

**Interfaces:**
- Consumes: `fit_spread`, `Spread` (Task 1).
- Produces:
  - `METHOD_MEAN = "mean"` (in `__all__`);
  - `VelocitySource.is_average -> bool` (property), true for `"mean"` and `"weighted mean"`;
  - `VelocitySource.from_fits` with 2+ members gives `method == "mean"`, `v_m_ns` = the plain mean
    and `v_stderr_m_ns` = `Spread.se`;
  - `MEAN_RECORD_SCHEMA_VERSION = TRACK_ANCHOR_SCHEMA_VERSION + 1` (7). A site with any `"mean"`
    record, on a grid or a line, saves as 7, first in the chain.
    - Like the other version constants, it is a module constant, not in `__all__`, with a `#:`
      comment saying why it exists.

- [ ] **Step 1: Write the failing tests**

```python
# test_velocity_source.py   (_member(v, s) builds a SourceFit with that v and σ)
def test_two_or_more_fits_make_a_plain_mean():
    src = VelocitySource.from_fits([_member(0.10, 0.001), _member(0.12, 0.01), _member(0.14, 0.002)], None)
    assert src.method == METHOD_MEAN and src.is_average
    assert src.v_m_ns == pytest.approx(0.12) and src.v_stderr_m_ns == pytest.approx(0.011547005)

def test_two_fits_store_their_standard_error():
    src = VelocitySource.from_fits([_member(0.109, 0.003), _member(0.136, 0.005)], None)
    assert src.v_m_ns == pytest.approx(0.1225) and src.v_stderr_m_ns == pytest.approx(0.0135)

def test_a_mean_record_round_trips_and_an_old_weighted_one_still_loads():
    src = VelocitySource.from_fits([_member(0.10, 0.001), _member(0.12, 0.002)], "2026-12-09T00:00:00Z")
    assert VelocitySource.from_dict(src.to_dict()) == src
    old = VelocitySource.from_dict({**src.to_dict(), "method": "weighted mean"})
    assert old.is_average and old.summary() == "average of 2 fits"

def test_one_fit_is_not_an_average():
    assert not VelocitySource.from_fits([_member(0.1, 0.002)], None).is_average

# test_project.py
def test_a_mean_record_saves_as_version_7_and_loads_back(tmp_path): ...
    # a site whose grid has a from_fits record of 2 members: doc["schema_version"] == MEAN_RECORD_SCHEMA_VERSION == 7; load_site gives the record back equal
def test_a_mean_record_outranks_anchored_gps(tmp_path): ...
    # the same site plus a line with anchor_on "all" (as the version-6 test builds it): still 7
def test_an_old_weighted_record_alone_keeps_version_3(tmp_path): ...
    # a record whose method is "weighted mean": saves as VELOCITY_SOURCE_SCHEMA_VERSION == 3
```

Dialog tests to add in `test_plugin_velocity_dialog.py`. Each builds its fits with `_stored`
(from the dialog's test helpers), so the dialog measures them again at those values:

```python
def test_three_ticked_fits_show_the_plain_mean_and_its_scatter(plugin):
    # fits 0.10, 0.12, 0.14 with sigmas 0.001, 0.010, 0.002: the weighted mean would be 0.1081
    assert dialog.average_text() == "0.120 ± 0.012 m/ns · RDP 6.2 ± 1.2"
    assert dialog.average_meta_text().endswith(" · v from 0.100 to 0.140")

def test_two_ticked_fits_show_no_plus_minus(plugin):
    # fits 0.109, 0.135: mean 0.122
    assert dialog.average_text() == "0.122 m/ns · RDP 6.0"
    assert dialog.average_meta_text().endswith(" · v 0.109 and 0.135")

def test_three_identical_fits_average_with_zero_spread(plugin):
    assert dialog.average_text().startswith("0.100 ± 0.000 m/ns")

def test_use_average_and_apply_stores_a_mean_record(plugin, drive_dialog):
    # tick 0.10/0.12/0.14, Use average, OK: line.velocity.surface_velocity == approx(0.12) unrounded,
    # line.velocity_source.method == "mean"
```

Compute each expected RDP string with `rdp_number(rdp_from_velocity(...))` and
`rdp_number(rdp_sigma(...))` in the test, rather than typing it. 6.2 and 1.2 are what those give
for 0.12 and 0.011547.

- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** `_refresh_average` takes `fit_spread` of the ticked fits' velocities.
  - Text and meta follow the Global Constraints forms for 1, 2 and 3 or more fits.
  - The warning stays as it is; Task 5 replaces it.
- [ ] **Step 4: Run all three tiers on the touched suites, and lint.** The touched suites are
  `test_velocity_source.py`, `test_project.py`, the pure tier, and
  `test_plugin_velocity_dialog.py`, `test_plugin_grid_velocity_dialog.py` and
  `test_plugin_profile_dock.py`. Then fix the other tests that pinned a weighted average.
- [ ] **Step 5: Commit.** Message: `feat(velocity): an average is a plain mean of the ticked fits; "mean" records save as schema 7`.

---

### Task 3: No ± on a fit outside the dialog; the Profile panel's advice uses the shared rule

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/velocity_display.py`
  - `velocity_fit_text(v_m_ns, quantity)` drops its σ argument;
  - it keeps its fixed width: `"v = 0.101 m/ns"` (`{v:{3+2}.3f}`), or `"RDP =  8.8"`
    (`{rdp:{1+3}.1f}`).
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py` (lines ~2938–2980)
  - both `velocity_fit_text` calls;
  - the 0.2 test becomes `poorly_constrained(fit.v_m_ns, fit.v_stderr_m_ns)`;
  - the advice text stays.
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/survey_dock.py:376–378` (tooltip without σ).
- Modify: the core README row for `velocity_fit_text`.
- Test: `packages/nsgeo-core/tests/test_velocity_display.py`, `packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_fit.py`, `test_plugin_survey_dock.py`, and the profile-dock readout tests that pin `±`.

**Interfaces:** Consumes `poorly_constrained` (Task 1). Produces
`velocity_fit_text(v_m_ns: float, quantity: str) -> str`.

- [ ] **Step 1: Write the failing tests**

```python
def test_velocity_fit_text_has_no_sigma():
    assert velocity_fit_text(0.101, QUANTITY_VELOCITY) == "v = 0.101 m/ns"
    assert velocity_fit_text(0.101, QUANTITY_RDP) == f"RDP = {rdp_from_velocity(0.101):4.1f}"
```

Then update the plugin tests that pin the old strings:
- the Survey tooltip reads `"apex 4.3 ns · 0.109 m/ns"`, with no `±`;
- the Profile readout has no `±`, and still shows `rms` and `pts`;
- the "poorly constrained" advice appears at σ/v 0.25 and not at 0.2.

- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the core tier, the pure tier, and `test_plugin_velocity_fit.py`,
  `test_plugin_survey_dock.py` and `test_plugin_profile_dock.py`, and lint.** All pass.
- [ ] **Step 5: Commit.** Message: `feat(velocity): no ± on a single fit in the Profile panel and Survey tooltip; one poorly-constrained rule`.

---

### Task 4: The table — no ±, "far from the other fits", "poorly constrained", and the CSV

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/velocity_dialog.py`
  - `_HEADER_TEXT` gets `"v (m/ns)"` and `"RDP"`;
  - the `_fill_table` cells lose their σ;
  - `_load_rows` builds `self._flagged` with `far_from_others` over the measurable fits;
  - `_flags` gets the new flag order;
  - `export_rows` drops σ;
  - `_on_delete`'s question has no σ;
  - keep `flagged_refs` and `flagged_fit_ids`, now meaning far-from-others.
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/velocity_csv.py`: `FitRow` drops `v_sigma_m_ns`, and
  `CSV_HEADER` drops `v_sigma_m_ns` and `rdp_sigma`.
- Test: `test_plugin_velocity_dialog.py`, `test_plugin_grid_velocity_dialog.py`, `tests/pure/test_pure_velocity_csv.py`.
  - Replace the "disagreement flag" block (lines ~337–380), `test_grid_dialog_flags_disagreement_across_lines`
    and `test_deleting_the_odd_fit_out…` with far-from-others tests.
  - Update the row-text and Delete question tests that pin `±`.
  - Leave the average-warning tests to Task 5.

**Interfaces:**
- Consumes: `far_from_others`, `FAR_MIN_FITS` (Task 1); `poorly_constrained` (Task 1).
- Produces:
  - `FitRow` without `v_sigma_m_ns`;
  - `dialog.flagged_fit_ids()`, which is the far-from-others set.

**The pool:** every listed fit that neither crosses a carry nor is in `self._unusable`, keyed by
ref, valued by its velocity at line zero. Ticking never changes it.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_fit_far_from_four_others_is_flagged_and_ticking_does_not_move_it(plugin):
    # five fits on the line: 0.10, 0.11, 0.12, 0.13, 0.141 (sigma 0.002)
    assert dialog.flagged_fit_ids() == {id_of_0_141}
    assert dialog.flag_text(row_of_0_141) == "far from the other fits"
    # untick the flagged fit: the flags are the same
def test_four_fits_flag_nothing_however_far(plugin): ...           # 0.10, 0.10, 0.10, 0.20
def test_far_pool_leaves_out_fits_across_a_carry(plugin): ...       # as the existing carry tests build one: 4 measurable + 1 across a carry -> nothing flagged
def test_a_poorly_constrained_fit_is_flagged(plugin): ...           # sigma 0.025 on v 0.1 -> flag "poorly constrained"; 0.02 -> ""
def test_both_flags_read_far_then_poorly(plugin): ...               # "far from the other fits; poorly constrained"
def test_the_table_has_no_plus_minus(plugin):
    assert [dialog.table.horizontalHeaderItem(c).text() for c in ...] contains "v (m/ns)" and "RDP"
    assert "±" not in _row_text(dialog, 0)
def test_delete_asks_without_sigma(plugin, answer_modal): ...       # "Delete the fit at 6.0 ns (0.128 m/ns)?"
def test_grid_dialog_flags_far_fits_across_lines(plugin): ...       # five fits on two lines, one far -> flagged in the grid dialog
# test_pure_velocity_csv.py: header == "line,fit,apex_ns,apex_trace,apex_distance_m,v_m_ns,rdp,rms_ns,points,flag"; a carried row blanks v_m_ns, rdp, rms_ns
```

- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the pure tier, both dialog suites, `test_plugin_survey_dock.py` and lint.** All
  pass.
- [ ] **Step 5: Commit.** Message: `feat(velocity dialog): no ± on a fit; flags "far from the other fits" (2 SD of the others) and "poorly constrained"; CSV without σ`.

---

### Task 5: The depth check, the note on an old average, and the docs

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/velocity_dialog.py`
  - `_DISAGREE_WARNING` goes;
  - `_refresh_average` sets the warning from `apex_trend` of the ticked fits' `(t0_ns, v_m_ns)`;
  - add a plain `QLabel`, styled like the meta line, under the meta line, with the accessor
    `depth_note_text() -> str`;
  - `_note`'s first line for a `METHOD_WEIGHTED_MEAN` record;
  - the module docstring loses the "2 * sqrt(s1^2 + s2^2)" paragraph.
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/velocity_fits.py`: delete `disagreeing_fit_ids` and
  `_DISAGREEMENT_SIGMAS`.
- Modify: `packages/nsgeo-core/src/nsgeo/velocity_source.py`: delete `weighted_mean` and `_weight`,
  plus their README row and tests, if nothing else uses them (`grep -rn weighted_mean packages`).
- Modify: `docs/guide/getting-started.md` lines ~205–212.
  - Say: no ± on a fit; the flags "far from the other fits" and "poorly constrained"; the average's
    ± and range come from the fits' scatter; the depth check.
  - Remove "weighted by each fit's ±" and "A warning says when ticked fits disagree".
- Test: `test_plugin_velocity_dialog.py`, replacing
  `test_disagreeing_ticked_fits_show_the_warning…` (line ~1333) and any other `average_warning_text`
  tests; `test_plugin_grid_velocity_dialog.py`.

**Interfaces:** Consumes `apex_trend`, `TREND_MIN_FITS` (Task 1); `fit_spread` (Task 1);
`METHOD_WEIGHTED_MEAN`, `is_average` (Task 2).

**Rules:**
- **The warning:** with `TREND_MIN_FITS` or more fits ticked and `trend.clear`, the warning is the
  depth text. Otherwise it is `""`.
- **The depth note:** with 2 or 3 fits ticked, `"Too few fits to check for a change with depth."`.
  Otherwise `""`.
- **The old-record note:** "these fits" are the record's members that are `"present"`
  (`session.member_state`), whose refs are in `self._by_ref`, and that neither cross a carry nor
  are unusable, each at its line's current zero.
  - The clause is added when at least one such member remains and its plain mean is not
    `same_velocity` as `record.v_m_ns`.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_clear_rise_with_apex_time_is_warned(plugin):
    # four fits: apex 5/15/25/35 ns, v 0.100/0.112/0.118/0.131
    assert dialog.average_warning_text() == (
        "Velocity rises with apex time, from about 0.100 at 5.0 ns to 0.130 at 35.0 ns; "
        "one number may not suit every depth."
    )
def test_a_falling_trend_says_falls(plugin): ...                     # the same reversed -> starts "Velocity falls with apex time"
def test_scatter_without_a_trend_is_not_warned(plugin): ...           # apex 5/15/25/35, v 0.110/0.125/0.105/0.122 -> "" and depth note ""
def test_two_or_three_ticked_say_too_few(plugin): ...                 # depth_note_text() == "Too few fits to check for a change with depth."; one ticked -> ""
def test_old_weighted_record_note_names_the_plain_mean(plugin): ...
    # save three fits 0.10/0.12/0.14 (sigmas 0.001/0.010/0.002); set the line's velocity and a record built with
    # method "weighted mean" and v = 0.10809523809523809 (what weighted_mean gave) via the session, as the existing record tests do;
    # source_note_text() starts "This velocity is the average of 3 fits (applied …), weighted the old way; these fits now average 0.120."
def test_old_record_whose_plain_mean_agrees_has_no_clause(plugin): ...  # equal sigmas -> weighted == plain -> ends "weighted the old way."
def test_old_record_with_no_members_left(plugin): ...                 # delete every member fit: first line ends "weighted the old way." and nothing raises
def test_a_new_mean_record_note_is_unchanged(plugin): ...             # "This velocity is the average of 3 fits (applied …)."
```

The trend test's fits come from `_stored(t0, v, …)`, so the dialog measures them again at those
apex times and velocities. Use `pytest.approx` where a re-measured value is used to build an
expected string. Otherwise build the string from the dialog's own fits with `velocity_number`.

- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run all three tiers on the core velocity tests, the pure tier and both dialog
  suites, and lint.** All pass. `grep -rn "disagree\|weighted_mean\|layered" packages --include=*.py`
  finds only the old-record note, the `METHOD_WEIGHTED_MEAN` constant and unrelated hits
  (slices, GPS).
- [ ] **Step 5: Commit.** Message: `feat(velocity dialog): a depth check replaces the layering warning; an old weighted average says so; docs`.
