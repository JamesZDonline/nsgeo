# Antenna separation in velocity fits (#296) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Velocity fits take a per-line antenna separation through the two-leg travel time,
with the air-wave lead added back under a Time zero step. The separation is read from
pulseEKKO-converted DZT header text.

**Architecture:** The core gets the model (`velocity_fit.py`), the records (`StoredFit`,
`SourceFit`), header-text parsing (`io/dzt.py`), and the line field and file format
(`model/survey.py`, `project.py`). Separation 0 keeps today's code path untouched. The QGIS
side passes each line's separation and lead into every fit and lets the user set it in the
velocity dialogs. The dialog, session and Profile panel work waits for PRs #291 and #292.

**Tech Stack:** Python 3.9+, numpy only in the core (no scipy), PyQt through `qgis.PyQt`,
pytest.

**Spec:** `docs/superpowers/specs/2026-12-07-nsgeo-antenna-separation-design.md`

## Global Constraints

- Separation 0 (and lead 0) runs today's fitting code path unchanged: same numbers, bit for bit.
- A site with no separation saves exactly as today: no new keys, same schema version.
- Separation range 0 to 5 m. Lead = separation / `C_M_PER_NS` when the line's stack has an
  enabled Time zero step, else 0.
- Header text is parsed only when `rh_antname` is blank or "not specified" (case and
  surrounding space ignored). Parsing never raises.
- Privacy: no survey dataset name or path in code, tests, docs or commits. Tests use synthetic
  headers and radargrams only.
- Core may not import scipy.
- Single-file core runs need `nsgeo.project` imported first (a circular-import order on main):
  `python -c 'import sys, nsgeo.project, pytest; sys.exit(pytest.main(sys.argv[1:]))' <args>`,
  with `PYTHONPATH=packages/nsgeo-core/src`.

## Review Focus

1. **A fit at separation 0 on an existing site gives exactly today's numbers.** This is
   pinned by golden values in Task 1 and by the hand-fit fingerprint diff in verification.
2. **A converted file whose header text is cut short, has a NUL midway, or puts its offset past
   the bytes read** loads with the four fields None and no error (Task 3).
3. **An existing saved project whose lines' headers carry ANTSEP opens with every line at
   None**, so no fit moves (Task 4).
4. **Points that open upward at a non-zero separation** are refused with today's
   non-physical message, not a fit at a boundary (Task 1). An apex whose best depth lies at
   either end of the scan is ruled out. Points that fit only with the reflector at about
   depth 0 can still fit at a neighbouring apex with a shallow depth inside the range; that
   gives the right velocity, as the zero-offset fit does for them today, so it is not
   refused (found in review).
5. **An older build opening a file with a separation:** schema 7 makes it refuse the file
   rather than drop the value (Task 4).

---

### Task 1: The two-leg model in `fit_hyperbola` and `hyperbola_time`

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/velocity_fit.py`
- Test: `packages/nsgeo-core/tests/test_velocity_fit_antsep.py` (new)

**Interfaces:**
- Produces:
  - `HyperbolaFit` gains `antsep_m: float = 0.0`, `lead_ns: float = 0.0` (after `n_points`).
  - `fit_hyperbola(x_m, t_ns, apex_guess_m, *, search_m=0.25, antsep_m=0.0, lead_ns=0.0) -> HyperbolaFit`.
  - `hyperbola_time(fit, x_m)` evaluates the fit's own model on the line's clock.
  - `MAX_ANTSEP_M = 5.0`.
  - `fit_lead_ns(antsep_m: float, zero_set: bool) -> float`: `antsep_m / C_M_PER_NS` if `zero_set`, else `0.0`.
  - `two_leg_time_ns(x_m, apex_x_m, depth_m, antsep_m, v_m_ns) -> np.ndarray`: T(x) from transmission.

- [ ] **Step 1: Write the failing tests**

```python
S, V, LEAD = 0.23, 0.12, 0.23 / C_M_PER_NS

def _two_leg_points(depth, x0=5.0, n=25, lead=LEAD):  # x from moveout of 3 ns, t on the line's clock
    ...

def test_zero_separation_gives_todays_numbers_exactly():
    # golden values recorded from origin/main's fit_hyperbola for three fixed cases
    # (an analytic hyperbola, noisy points with the apex search, a near-flat refusal)
    assert repr(fit.v_m_ns) == "<recorded>" ...  # every field, via repr

def test_two_leg_points_give_back_their_velocity_and_depth():
    for depth in (0.05, 0.10, 0.20, 0.40, 0.60):
        fit = fit_hyperbola(x, t, 5.0, antsep_m=S, lead_ns=LEAD)
        assert fit.v_m_ns == pytest.approx(V, rel=1e-6)
        assert fit.apex_x_m == pytest.approx(5.0, abs=1e-9)
        assert fit.t0_ns == pytest.approx(2 * math.hypot(depth, S / 2) / V - LEAD, rel=1e-6)
        assert fit.antsep_m == S and fit.lead_ns == LEAD

def test_the_zero_offset_model_reads_fast_on_two_leg_points_from_the_first_break():
    x, t = _two_leg_points(0.05)
    assert fit_hyperbola(x, t, 5.0).v_m_ns / V == pytest.approx(1.27, abs=0.02)
    assert fit_hyperbola(x, t, 5.0, antsep_m=S).v_m_ns / V == pytest.approx(1.22, abs=0.02)
    assert fit_hyperbola(x, t, 5.0, antsep_m=S, lead_ns=LEAD).v_m_ns / V == pytest.approx(1.0, rel=1e-6)

def test_hyperbola_time_draws_the_two_leg_curve_through_its_points():
    assert hyperbola_time(fit, x) == pytest.approx(t, abs=1e-6)
    assert float(hyperbola_time(fit, fit.apex_x_m)) == pytest.approx(fit.t0_ns)

def test_noisy_two_leg_points_give_a_positive_finite_sigma(): ...  # seeded noise 0.05 ns; 0 < sigma < 0.2 * v

def test_upward_opening_points_are_refused_at_a_separation():
    with pytest.raises(ValueError, match="open upward"): ...

def test_separation_and_lead_must_be_in_range():
    # antsep_m -0.01, 5.01, nan; lead_ns -0.1, nan -> ValueError naming the value

def test_fit_lead_is_the_air_wave_time_only_under_a_time_zero_step():
    assert fit_lead_ns(0.23, True) == pytest.approx(0.23 / C_M_PER_NS)
    assert fit_lead_ns(0.23, False) == 0.0
    assert fit_lead_ns(0.0, True) == 0.0
```

Record the golden values first by running the three cases against the unchanged module.

- [ ] **Step 2: Run them; all but the golden test fail** (unknown keyword `antsep_m`).

- [ ] **Step 3: Implement.** In `fit_hyperbola`, validate `antsep_m` (finite, 0 to
  `MAX_ANTSEP_M`) and `lead_ns` (finite, ≥ 0). When `antsep_m == 0.0 and lead_ns == 0.0`, run
  today's body unchanged. Otherwise call `_solve_two_leg(x, t, apex, dof, antsep_m, lead_ns)`
  for each apex in the same `apexes` array, with the same "singular" rule (rank of
  `[1, (x − apex)²]` < 2) and the same best-rms, faster-than-light and message handling.
  `_solve_two_leg` minimises in time over depth d:

```text
tau = t + lead
g(d) = sqrt((x-a-s/2)^2 + d^2) + sqrt((x-a+s/2)^2 + d^2)
p(d) = (g.tau)/(g.g)            # 1/v
R(d) = sum((tau - p g)^2)
d in (0, d_max], d_max = C * max(tau) / 2
scan 64 geometric steps d_max*1e-6 .. d_max; best index k
k at either end -> "nonphysical"
golden-section on [d_{k-1}, d_{k+1}] to |Δd| <= 1e-12 * d_max
p <= 0 -> "nonphysical"
v = 1/p; t0 = 2 sqrt(d^2 + s^2/4) / v - lead
J = [dt/dd, dt/dv] = [(d/r1 + d/r2)/v, -(r1+r2)/v^2]
cov = (R/dof) * inv(J^T J); sigma_v = sqrt(cov[1,1])
rms = sqrt(mean((t - (g/v - lead))^2))
```

  `hyperbola_time`: when `fit.antsep_m == 0 and fit.lead_ns == 0`, today's expression.
  Otherwise recover d from t0 (`d = sqrt(((t0 + lead) v / 2)^2 − s²/4)`, clamped at 0) and
  return `two_leg_time_ns(...) − lead`. Update the module docstring with the two-leg model and
  the lead.

- [ ] **Step 4: Run** `runcore packages/nsgeo-core/tests/test_velocity_fit_antsep.py packages/nsgeo-core/tests/test_velocity_fit.py packages/nsgeo-core/tests/test_hyperbola_trace.py -q`. Expected: all pass.

- [ ] **Step 5: Commit** `velocity fit: the two-leg model for an antenna separation, with the air-wave lead (#296)`.

### Task 2: Saved fits and velocity records note their model

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/velocity_fit.py` (`StoredFit`, `refit`, `fit_at_zero`), `packages/nsgeo-core/src/nsgeo/velocity_source.py` (`SourceFit`)
- Test: `packages/nsgeo-core/tests/test_velocity_fit_antsep.py`, `packages/nsgeo-core/tests/test_velocity_source_antsep.py` (new)

**Interfaces:**
- Consumes: Task 1's `fit_hyperbola(..., antsep_m, lead_ns)`.
- Produces:
  - `StoredFit.antsep_m: float = 0.0`, `StoredFit.lead_ns: float = 0.0`. `to_dict` adds
    `"antsep_m"` and `"lead_ns"` only when non-zero, and `from_dict` reads them with default 0.0.
  - `refit(fit, distance_m, zero_ns, left_out=(), carries=None, *, antsep_m=0.0, lead_ns=0.0)`.
  - `fit_at_zero(...same..., *, antsep_m=0.0, lead_ns=0.0) -> StoredFit`, which records
    `antsep_m` and `lead_ns` on the result.
  - `SourceFit.antsep_m: float = 0.0`, `SourceFit.lead_ns: float = 0.0`. They are copied by
    `of`, written by `to_dict` only when non-zero, and read by `from_dict` with default 0.0
    (finite-checked when present).

- [ ] **Step 1: Write the failing tests**
  - `test_a_fit_without_separation_saves_todays_keys`: `set(StoredFit(...).to_dict()) == {"t0_ns","v_m_ns","v_stderr_m_ns","rms_ns","apex_trace","points","fitted_at","zero_ns"}`.
  - `test_a_fit_with_separation_round_trips`: the dict holds `antsep_m` 0.23 and `lead_ns`, and `from_dict(to_dict())` equals the original.
  - `test_fit_at_zero_measures_with_the_given_separation_and_records_it`: two-leg points stored as a fit; `fit_at_zero(..., antsep_m=S, lead_ns=LEAD)` gives v ≈ 0.12 (rel 1e-6) with `.antsep_m == S`; without the keywords, today's zero-offset v (> 0.13) and `.antsep_m == 0.0`.
  - `test_source_fit_copies_the_model_and_saves_it_only_when_set`: `SourceFit.of(...)` of that fit has `antsep_m == S`; the dict of a zero one has no `antsep_m` key; round trip; `from_dict` with `"antsep_m": "x"` raises ValueError.

- [ ] **Step 2: Run; they fail** (unknown field / keyword).
- [ ] **Step 3: Implement** as in Interfaces.
- [ ] **Step 4: Run** Task 1's command plus `packages/nsgeo-core/tests/test_velocity_source_antsep.py packages/nsgeo-core/tests/test_project.py`. All pass.
- [ ] **Step 5: Commit** `velocity fit: a saved fit and a velocity record note the separation they were measured with (#296)`.

### Task 3: Read the pulseEKKO header text

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/io/dzt.py`, `packages/nsgeo-core/tests/synthetic.py` (`write_dzt` gains `antenna: str = "HS350US"`, `text: bytes | None = None`, `text_offset: int = 130`, `ntext: int | None = None`)
- Test: `packages/nsgeo-core/tests/test_dzt_header_text.py` (new)

**Interfaces:**
- Produces:
  - `DztHeader` gains `frequency_mhz`, `antsep_m`, `start_pos_m`, `final_pos_m`, each
    `float | None = None`, after `zero`.
  - `parse_header_text(raw: bytes, antenna: str) -> dict[str, float]`: the parsed fields by
    name. It never raises.
  - `read_header` reads past `MINHEADSIZE` only when `rh_text + rh_ntext` runs past it,
    capped at `min(data_offset, 65536)`.

- [ ] **Step 1: Write the failing tests** (the block is built in the test, with the shape of a
  converted file's block: CRLF lines, a run-on `ANTSEP=0.230 PULSER VOLTAGE (V)=180 NUMBER OF STACKS=4`, LF lines after it, a trailing NUL):
  - `test_a_converted_header_gives_frequency_separation_and_positions`: antenna "not specified" → 500.0, 0.23, 0.0, 51.04.
  - `test_a_named_antenna_ignores_the_text` → all None.
  - `test_blank_antenna_reads_the_text`.
  - `test_feet_are_converted_and_an_unknown_unit_drops_the_distances`: `UNITS=feet` → 0.23 ft = 0.070104 m; `UNITS=furlongs` → antsep/start/final None, frequency kept; no UNITS → metres.
  - `test_out_of_range_values_are_dropped_one_by_one`: ANTSEP=7.5 → None while FREQ kept; FREQ=0 → None; `ANTSEP=nan` → None.
  - `test_a_cut_short_or_misplaced_block_never_raises`: `ntext` past the end of the file's header, offset 2000 in a 1024-byte header, `ntext=0`, random bytes, a NUL before `ANTSEP` → no error, the fields after the cut are None.
  - `test_keys_inside_other_words_do_not_match`: `XFREQ=9` and `MY_ANTSEP=3` alone → None.
  - `test_a_block_past_1024_bytes_is_read_whole`: text at offset 900, 400 bytes long, `rh_data` giving a 2048-byte header → antsep read; `parse_header(raw[:1024])` alone gives None for a key past 1024 without error.
  - `test_the_text_changes_no_sample`: `read_samples` of the same data with and without the block is equal.

- [ ] **Step 2: Run; they fail** (unknown keyword `text` / attribute).
- [ ] **Step 3: Implement.** `rh_text` and `rh_ntext` are `<H` at 44 and 46. Use the regex
  `(?<![A-Za-z_])KEY\s*=\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)`. Units come from
  `UNITS\s*=\s*([A-Za-z]+)`: meters/metres/m → 1, feet/foot/ft → 0.3048, anything else drops
  the distances. Wrap the whole text step in a guard that turns any exception into "no fields".
- [ ] **Step 4: Run** `runcore packages/nsgeo-core/tests/test_dzt_header_text.py packages/nsgeo-core/tests/test_dzt_header.py packages/nsgeo-core/tests/test_dzt_read.py -q`. All pass.
- [ ] **Step 5: Commit** `DZT: read frequency, antenna separation and positions from a converted file's header text (#296)`.

### Task 4: A line's separation, saved in the project

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/model/survey.py` (`Line`), `packages/nsgeo-core/src/nsgeo/project.py`
- Test: `packages/nsgeo-core/tests/test_project_antsep.py` (new)

**Interfaces:**
- Consumes: Task 3's `DztHeader.antsep_m`; Task 2's `StoredFit.antsep_m` and `SourceFit.antsep_m`.
- Produces:
  - `Line.antenna_sep_m: float | None = None` (after `kept`).
  - `Line.fit_antsep_m -> float` (property: `antenna_sep_m or 0.0`).
  - `Line.open` sets `antenna_sep_m=header.antsep_m` for a DZT header, None for any other format.
  - `project.ANTENNA_SEP_SCHEMA_VERSION = TRACK_ANCHOR_SCHEMA_VERSION + 1` (7: 6 until M21d's
    track-anchor version reached main first), added to
    `READABLE_SCHEMA_VERSIONS`.

- [ ] **Step 1: Write the failing tests** (synthetic DZTs written with converted-style text):
  - `test_a_new_line_takes_its_header_separation`: `Line.open(...)` → 0.23; on a named-antenna file → None.
  - `test_a_saved_line_without_the_key_opens_unset_even_with_a_header_separation`: a hand-written entry without the key → `antenna_sep_m is None`, `fit_antsep_m == 0.0`.
  - `test_the_separation_round_trips_and_saves_as_version_7`: line set to 0.23 → `"antenna_sep_m": 0.23` in the entry, `schema_version == 7`, loads back 0.23.
  - `test_an_explicit_zero_saves_without_a_new_version`: 0.0 saves the key and keeps the version as today.
  - `test_a_site_without_separation_saves_as_today`: entries hold no `antenna_sep_m`; the version equals the one origin/main writes for that site (1).
  - `test_a_recorded_separation_on_a_fit_or_a_record_saves_as_version_7`: line None, but a stored fit or a source member with `antsep_m` 0.23 → 7.
  - `test_version_7_is_readable`.

- [ ] **Step 2: Run; they fail.**
- [ ] **Step 3: Implement.** In `save_site`, write `entry["antenna_sep_m"]` when it is not
  None. `has_antsep` = any line `fit_antsep_m > 0`, any stored fit `antsep_m > 0`, or any line
  or grid record member `antsep_m > 0`. When set, it names version 7 ahead of the track anchor and mag. In
  `load_site`, read the key (finite number from 0 to `MAX_ANTSEP_M`, else `ProjectError`)
  and pass it in `dataclasses.replace(..., antenna_sep_m=…)`, None when absent.
- [ ] **Step 4: Run the whole core tier** (`runcore packages/nsgeo-core/tests -q`). All pass.
- [ ] **Step 5: Commit** `Lines keep an antenna separation, set from a converted file's header on import (#296)`.

### Task 5: QGIS files no open PR touches

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/velocity_fits.py` (`fits_at_line_zero`), `packages/nsgeo-qgis/nsgeo_qgis/ui/add_step_dialog.py` (`header_facts`)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_antsep_core.py` (new)

**Interfaces:**
- Consumes: `Line.fit_antsep_m`, `fit_lead_ns`, `fit_at_zero(..., antsep_m, lead_ns)`, `DztHeader.frequency_mhz`.
- Produces: `line_fit_model(session, key) -> tuple[float, float]` in `ui/velocity_fits.py`:
  `(line.fit_antsep_m, fit_lead_ns(line.fit_antsep_m, session.stack_for(key, insert=False).sets_time_zero()))`.

- [ ] **Step 1: Write the failing tests:**
  - `fits_at_line_zero` on a line with separation 0.23 and a Time zero step measures its fit with lead 0.23/c (its `.antsep_m == 0.23`, `.lead_ns` ≈ 0.767). With no Time zero step, lead 0. On a line with None, today's numbers.
  - `header_facts` of a converted header → contains "antenna not specified, 500 MHz". Of a named header → unchanged text.
- [ ] **Step 2: Run; they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_antsep_core.py packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_fit.py packages/nsgeo-qgis/tests/qgis/test_plugin_grid_velocity_dialog.py packages/nsgeo-qgis/tests/qgis/test_plugin_param_form.py -q`. All pass.
- [ ] **Step 5: Commit**, then report `paused:` until PRs #291 and #292 merge.

### Task 6 (after #291 and #292 merge): Session setter and the velocity dialogs

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/session.py`, `packages/nsgeo-qgis/nsgeo_qgis/ui/velocity_dialog.py`
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_antsep_dialog.py` (new)

**Interfaces:**
- Produces: `SiteSession.set_antenna_sep(keys: Iterable[str], value: float | None) -> None`.
  It replaces each line with `antenna_sep_m=value` through `_replace_line`, marks the site
  dirty, and emits the same signal a fit change emits, so the dialogs and panel re-measure.
  A no-op when nothing changes.
- [ ] **Step 1: Write the failing tests:** the line dialog shows the field at the line's value
  with the note "set by you" / "from the file's header" / "0 m, not set". An unset line with
  header ANTSEP shows 0.230 and "from the file's header — Set to use it", and nothing changes
  until **Set**. Set saves at once (Cancel afterwards keeps it), re-measures the listed fits,
  and leaves the applied velocity alone with "applied …; now measures …". The grid dialog
  shows "mixed" for differing lines (unset counts as 0 m) and offers the shared header value
  when every line is unset. Set saves it on every line on the grid, and Apply or Clear
  without Set changes no separation. A grid with no velocity can still Set. The hint shows
  for a named antenna at 0 m. The frequency shows.
- [ ] **Step 2: Run; they fail.** **Step 3: Implement.** **Step 4: Run** the new file plus the
  velocity dialog files. **Step 5: Commit.**

### Task 7 (after #291 and #292 merge): Profile panel

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py`
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_antsep_profile.py` (new)

- [ ] **Step 1: Write the failing tests:** on a line at 0.23 m with a Time zero step, the
  working fit's v matches `fit_hyperbola(..., antsep_m=0.23, lead_ns=0.23/c)`. The read-out
  contains "separation 0.23 m". Save stores `antsep_m` and `lead_ns`. The saved-fit curves and
  the drawn curve pass through the two-leg times. The radar-clock note's figure uses lead
  s/c. At 0 m, the read-out has no "separation".
- [ ] **Step 2–5** as before. Every `fit_hyperbola` and `fit_at_zero` call in the panel passes
  `line_fit_model(...)`, and the radar-clock note passes `fit_lead_ns(s, True)`.

### Task 8: Guide

- Modify `docs/guide/getting-started.md`: a short "Antenna separation" paragraph in the
  velocity section covering what it corrects, where to set it, the header value on converted
  files, and the Time zero lead. Commit with Task 7.

## Verification (before the PR)

- Hand-fit fingerprint: refit every saved hand fit at its stored zero with origin/main and
  with the branch, then diff. The diff must be empty.
- Every tier to completion: ruff check, ruff format --check, mypy (as CI runs it), the core,
  `tests/pure`, and `qgis_tests.sh full`.
