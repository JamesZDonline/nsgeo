# Wavelength beside the velocity: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Profile panel's velocity label gains `· λ 0.27 m` right after the velocity (`v = 0.080 m/ns · λ 0.27 m (Grid A)`), the wavelength at the line's own dominant frequency, measured from its spectrum after processing and before any gain step.

**Architecture:** A new pure core module, `nsgeo.wavelength`, picks the stack output to measure (the one before the first gain or amplitude step, already cached by `StepStack`), finds the peak of its average spectrum with `nsgeo.spectrum.trace_spectra`, and formats the text. `ProfileDock` calls it whenever it refreshes the velocity, and also on `stack_changed` and `line_loaded`. It remembers the last result against the measured `Radargram`, so a gain-curve drag never measures again.

**Tech Stack:** Python 3.9+, numpy (core); QGIS 3.44/4.2 PyQt through `qgis.PyQt` (plugin); pytest.

**Spec:** `docs/superpowers/specs/2026-12-11-nsgeo-wavelength-design.md` (issue #315).

> **Superseded in part after the walkthrough (2026-12-11).** This plan was built as written, then
> the owner switched the measurement to the centre of the raw record put through the line's
> bandpasses (spec items 2–4 and "Which data"). `MEASURE_BEFORE_STEPS`, `measured_radargram` and
> `dominant_frequency_mhz` below were replaced by `enabled_bandpasses`, `measured_record`,
> `centre_frequency_mhz` and `FLOOR_MHZ`, and the tooltip now reads `Centre frequency … (raw
> record + bandpass)`. The plan is kept as the record of what was first built.

## Global Constraints

- The core is numpy only and runs on Python 3.9: `from __future__ import annotations`, no `match`, no 3.10+ syntax.
- The plugin imports only names a core module lists in `__all__`, and no scipy or matplotlib (`tests/pure/test_plugin_boundary.py`).
- A public core module's `__all__` is sorted, and every name in it has a row in `packages/nsgeo-core/README.md` under its `### \`nsgeo.<module>\`` heading (`tests/test_public_api.py`).
- Label copy, exactly: the velocity value, then ` · λ 0.27 m` (space, U+00B7 middle dot, space, U+03BB λ, space, the wavelength to two decimals, ` m`), then the source in brackets as today: `v = 0.080 m/ns · λ 0.27 m (Grid A)`, `RDP = 14.0 · λ 0.27 m (Grid A)`. λ goes before the source so the label, cut from the right on a narrow panel, loses the source first (the owner's choice from renders). λ is in metres in both velocity and RDP modes.
- Tooltip copy, exactly: `Dominant frequency 298 MHz (whole line, before gain). Smallest you can resolve ≈ λ/2 = 0.13 m` (frequency to 0 decimals, U+2248 ≈, λ/2 to two decimals).
- The steps that stop the measurement: `gain_agc`, `gain_parametric`, `gain_curve`, `amp_abs`, `amp_square`, `amp_envelope`. Only enabled ones count.
- Every new slot or refresh in `profile_dock.py` is wrapped as the file's others are: `except Exception as exc:  # noqa: BLE001 -- see the module docstring` then `_log(f"could not …: {exc}", Qgis.MessageLevel.Critical)`.
- Run commands from the worktree root `.worktrees/nsgeo-wavelength`. The shared venv lives in the main checkout and imports the main checkout's core unless told otherwise, so core and pure runs need `PYTHONPATH=packages/nsgeo-core/src`:
  - `CORE="PYTHONPATH=packages/nsgeo-core/src /home/jameszd/Documents/Github/archaeo_geophysics/.venv/bin/python -m pytest -p no:xonsh -q"`
  - QGIS tier: `packages/nsgeo-qgis/scripts/qgis_tests.sh <files or -m real_data>`
  - Lint: `/home/jameszd/Documents/Github/archaeo_geophysics/.venv/bin/ruff check . && /home/jameszd/Documents/Github/archaeo_geophysics/.venv/bin/ruff format --check .`
- Real survey files are linked into this worktree's `packages/nsgeo-core/tests/data/local/` (gitignored). Real-data tests skip on CI.
- Push each commit to `origin nsgeo-wavelength` as it is made. No PR or merge without the owner's go after their walkthrough in QGIS.

## Review Focus

1. **A gain-curve drag** sends `stack_changed` many times a second. λ must not measure again for each one, because the data before the gain is the same object. Pinned in Task 2 (`test_editing_a_gain_step_does_not_measure_again`).
2. **Samples arrive after the line opens.** There is no λ before `set_profiles`, then λ appears without any other action. Pinned in Task 2 (`test_the_wavelength_appears_once_samples_arrive`).
3. **A disabled gain step** must not stop the measurement. Pinned in Task 1 (`test_a_disabled_gain_step_does_not_stop_it`).
4. **Trimmed traces** (NaN columns) must not cost the line its λ. Only an all-NaN record has none. Pinned in Task 1 (`test_traces_that_are_not_finite_are_left_out`).
5. **Hovering a line with no processing** shows its λ but must not plant a stack in `session.site.stacks`. Pinned in Task 2 (`test_a_previewed_line_shows_its_wavelength_and_plants_no_stack`).

---

### Task 1: `nsgeo.wavelength`, the measurement and its text

**Files:**
- Create: `packages/nsgeo-core/src/nsgeo/wavelength.py`
- Create: `packages/nsgeo-core/tests/test_wavelength.py`
- Create: `packages/nsgeo-core/tests/test_wavelength_real_files.py`
- Modify: `packages/nsgeo-core/tests/test_public_api.py` (add `"wavelength"` to `EXPECTED_PUBLIC`)
- Modify: `packages/nsgeo-core/README.md` (a `### \`nsgeo.wavelength\`` section after `nsgeo.velocity_display`'s)

**Interfaces:**
- Consumes: `nsgeo.spectrum.trace_spectra`, `nsgeo.spectrum.spectrum_size`, `nsgeo.processing.StepStack` (`source`, `entries`, `intermediate(i)`, `result()`), `nsgeo.processing.Radargram`.
- Produces (all in `__all__`, sorted):
  - `MEASURE_BEFORE_STEPS: frozenset[str]`, the six names in Global Constraints.
  - `measured_radargram(stack: StepStack) -> Radargram | None`. None when `stack.source is None`. Otherwise:
    - `stack.source` when the first enabled stopping step is step 0;
    - `stack.intermediate(i - 1)` when it is step `i`;
    - `stack.result()` when there is none.

    Raises the stack's own `ValueError` when a step it runs refuses.
  - `dominant_frequency_mhz(rg: Radargram) -> float | None`. Takes `trace_spectra(rg.data, rg.dt_ns)` and averages it over the columns that are not all NaN. Returns the highest row's index × the row spacing from `spectrum_size`. None when no column is finite, when the peak is not > 0, or when the peak is row 0.
  - `wavelength_m(v_m_ns: float, f_mhz: float) -> float`, which is `1000 * v_m_ns / f_mhz`. `ValueError` unless both are finite and > 0.
  - `wavelength_text(lam_m: float) -> str`, e.g. `"λ 0.27 m"`.
  - `wavelength_tip(f_mhz: float, lam_m: float) -> str`, giving the tooltip line in Global Constraints.

- [ ] **Step 1: Write the failing tests** in `packages/nsgeo-core/tests/test_wavelength.py`. Build radargrams from sines with a `_sine(freq_mhz, n, dt_ns, n_traces)` helper, as `test_spectrum.py` does. `RG(data)` means `Radargram(data=data, dt_ns=0.2, t0_ns=0.0)`.

```python
def test_wavelength_is_velocity_over_frequency():
    assert wavelength_m(0.1, 300.0) == pytest.approx(1 / 3)
    assert wavelength_m(0.08, 400.0) == pytest.approx(0.2)

@pytest.mark.parametrize(("v", "f"), [(0.0, 300.0), (-0.1, 300.0), (0.1, 0.0),
                                      (float("nan"), 300.0), (0.1, float("inf"))])
def test_wavelength_refuses_nonsense(v, f):
    with pytest.raises(ValueError):
        wavelength_m(v, f)

def test_the_texts():
    assert wavelength_text(1 / 3) == "λ 0.33 m"
    assert wavelength_tip(300.0, 1 / 3) == (
        "Dominant frequency 300 MHz (whole line, before gain). "
        "Smallest you can resolve ≈ λ/2 = 0.17 m"
    )

def test_a_sine_line_peaks_at_its_frequency():
    _, df = spectrum_size(512, 0.2)
    assert abs(dominant_frequency_mhz(RG(_sine(300.0, 512, 0.2))) - 300.0) <= df

def test_traces_that_are_not_finite_are_left_out():
    data = _sine(300.0, 512, 0.2, n_traces=4)
    data[:, 1] = np.nan
    _, df = spectrum_size(512, 0.2)
    assert abs(dominant_frequency_mhz(RG(data)) - 300.0) <= df
    assert dominant_frequency_mhz(RG(np.full((512, 3), np.nan))) is None

def test_a_flat_record_has_no_frequency():
    assert dominant_frequency_mhz(RG(np.zeros((512, 3)))) is None

def test_a_peak_at_zero_mhz_gives_none(monkeypatch):
    monkeypatch.setattr(wavelength, "trace_spectra",
                        lambda data, dt: np.array([[5.0], [1.0], [0.5]]))
    assert dominant_frequency_mhz(RG(_sine(300.0, 512, 0.2))) is None

def test_the_stopping_steps_are_the_gains_and_amplitude_transforms():
    assert MEASURE_BEFORE_STEPS == {"gain_agc", "gain_parametric", "gain_curve",
                                    "amp_abs", "amp_square", "amp_envelope"}
    assert MEASURE_BEFORE_STEPS <= set(available_steps())

def test_no_source_means_nothing_to_measure():
    assert measured_radargram(StepStack()) is None

def test_no_stopping_step_measures_the_result():
    # stack.source = RG(sine); steps: dewow(window_ns=4.0)
    assert measured_radargram(stack) is stack.result()

def test_the_output_before_the_first_gain_is_measured():
    # steps: dewow(window_ns=4.0), gain_agc(window_ns=20.0), bandpass(low 100, high 700)
    assert measured_radargram(stack) is stack.intermediate(0)

def test_a_gain_first_measures_the_source():
    # steps: gain_agc(window_ns=20.0), dewow(window_ns=4.0)
    assert measured_radargram(stack) is stack.source

@pytest.mark.parametrize("name", sorted(MEASURE_BEFORE_STEPS))
def test_every_stopping_step_stops_it(name):
    # steps: dewow(window_ns=4.0), then `name` built with STOP_PARAMS[name]:
    #   gain_curve -> {"points": [[0.0, 0.0], [50.0, 20.0]]}; the others -> {}.
    assert measured_radargram(stack) is stack.intermediate(0)

def test_a_disabled_gain_step_does_not_stop_it():
    # steps: dewow, gain_agc, bandpass(low 100, high 700); stack.set_enabled(1, False)
    assert measured_radargram(stack) is stack.result()

def test_a_refusing_step_before_the_gain_raises():
    # steps: bandpass(low_mhz=100.0, high_mhz=5000.0) (past the 2500 MHz Nyquist at 0.2 ns), gain_agc
    with pytest.raises(ValueError):
        measured_radargram(stack)
```

- [ ] **Step 2: Run them and see them fail**

Run: `$CORE packages/nsgeo-core/tests/test_wavelength.py`
Expected: collection error, `No module named 'nsgeo.wavelength'`.

- [ ] **Step 3: Implement `nsgeo/wavelength.py`** with the Interfaces above. Give it a module docstring saying why it measures before gain: gain only rescales over time, and on real lines it lifts the deep record's ~185 MHz interference until that is the peak. Find the first enabled stopping step by its index in `stack.entries`. The peak is a plain `argmax` of the average, unsmoothed.

- [ ] **Step 4: Register the module.** Add `"wavelength"` to `EXPECTED_PUBLIC` in `tests/test_public_api.py`. In `packages/nsgeo-core/README.md`, add the section with one line of purpose ("The wavelength at a line's own dominant frequency, for the Profile panel's velocity read-out") and a table row per `__all__` name, worded like the neighbouring tables.

- [ ] **Step 5: Write the real-data test** in `packages/nsgeo-core/tests/test_wavelength_real_files.py`. Use `pytestmark = pytest.mark.skipif(not CAMPUS_LINES, reason="no real DZT files in tests/data/local")`, and build each line as `test_real_files.py::test_a_full_stack_runs_on_a_real_profile` does: time_zero first_break 0.25, dewow 4.0, bandpass 100–700, background_sliding 200, gain_agc 20.0.

```python
@pytest.mark.parametrize("path", CAMPUS_LINES, ids=lambda p: p.name)
def test_a_campus_line_measures_its_antenna_not_the_interference(path):
    """Measured 2026-12-11 on 30 lines of three surveys: 298-428 MHz before AGC,
    180-189 MHz (broadcast interference lifted by AGC) after it."""
    f = dominant_frequency_mhz(measured_radargram(stack))
    assert 280.0 <= f <= 450.0
    assert dominant_frequency_mhz(stack.result()) < 200.0
```

- [ ] **Step 6: Run the core tests and the pure tier.**

Run: `$CORE packages/nsgeo-core/tests packages/nsgeo-qgis/tests/pure`
Expected: all pass. The ten `test_a_campus_line_…` cases pass, not skip.

- [ ] **Step 7: Lint, commit, push**

```bash
git add packages/nsgeo-core
git commit -m "feat(core): nsgeo.wavelength -- a line's dominant frequency before gain, and its wavelength (#315)"
git push
```

---

### Task 2: The Profile panel shows λ beside the velocity

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py`: `__init__`, `_show_velocity_text`, `_refresh_velocity`, `_on_stack_changed`, `_on_line_loaded`, `_clear`, and two new methods.
- Create: `packages/nsgeo-qgis/tests/qgis/test_plugin_profile_wavelength.py`
- Modify: `packages/nsgeo-qgis/tests/qgis/test_plugin_profile_cut.py` (one test beside `test_a_cut_shows_its_velocity_as_rdp_too`)
- Modify: `docs/guide/getting-started.md`: after the sentence ending "and it is kept for your next session." in the velocity paragraph (the one with `RDP = 14.0 (header ε 14)`).

**Interfaces:**
- Consumes: Task 1's `measured_radargram`, `dominant_frequency_mhz`, `wavelength_m`, `wavelength_text`, `wavelength_tip`.
- Produces (private to the dock; tests use only the label):
  - `_show_velocity_text(self, text: str, detail: str = "") -> None`. The hint is `"\n".join` of the non-empty ones among `text`, `detail` and `VELOCITY_CHOICE_TIP` when `text` is non-empty, else `""`. `whole=True` as now.
  - `_refresh_wavelength(self) -> None`. When `self._velocity_m_ns` and `_line_frequency_mhz()` are both set, it shows `f"{self._velocity_value} · {wavelength_text(lam)} ({self._velocity_source})"` with the `wavelength_tip` detail. Otherwise it shows `f"{self._velocity_value} ({self._velocity_source})"`, which is today's text, or `""` when the value is empty.
  - `_line_frequency_mhz(self) -> float | None`. None for no key, a cut key, a closed site, `measured_radargram` returning None, or a `ValueError` from it. That error is not logged: the profile's own render reports the refusal. It uses `self.session.stack_for(self._key, insert=self._preview_key is None)`, as `current_radargram` does, and memoises on the measured `Radargram` with a `weakref.ref`. The memo is `self._frequency_memo: tuple[weakref.ReferenceType[Radargram], float | None] | None`, reused while `memo[0]() is rg`.
  - New state set in `__init__` and reset in `_clear`: `self._velocity_value: str = ""` (e.g. `v = 0.080 m/ns`), `self._velocity_source: str = ""` (e.g. `Grid A`, `cut velocity`), `self._velocity_m_ns: float | None = None`, `self._frequency_memo = None`.
- `_refresh_velocity` now stores the two halves of today's f-string (`velocity_text(...)` and the source `label`) and `model.surface_velocity` instead of calling `_show_velocity_text` itself. The velocity is None for a cut key, so a cut gets no λ. Then it calls `_refresh_wavelength()`. Its `KeyError` and failure branches set the value and source to `""` and the velocity to None, then show `""`.
- `_on_stack_changed` and `_on_line_loaded` call `self._refresh_wavelength()` after their render, inside their existing `try`.

**Test fixture:** a line of 240 identical traces of 512 samples. Each trace is `sin(2π·F1·t)·1e6 + 0.4·sin(2π·F2·t)·1e6` as int32, written with `tests.synthetic.write_dzt` (default `range_ns=110.864`), where `DF = 1000 / (1024 * 110.864 / 512)`, `F1 = 66 * DF` (297.7 MHz) and `F2 = 133 * DF` (599.8 MHz). Both sit exactly on spectrum rows. Checked 2026-12-11: the raw peak is F1. A 450–750 MHz bandpass moves it to F2, and AGC after the bandpass keeps it at F2. Grid `A` as in `test_plugin_profile_dock.py` (`VelocityModel.constant(0.08)`), with the dock built and torn down as that file's `opened` fixture does. Expected texts at 0.08 m/ns:
- at F1: `λ 0.27 m`, with tip `Dominant frequency 298 MHz (whole line, before gain). Smallest you can resolve ≈ λ/2 = 0.13 m`;
- at F2: `λ 0.13 m`, with tip `… 600 MHz … λ/2 = 0.07 m`.

- [ ] **Step 1: Write the failing tests** in `test_plugin_profile_wavelength.py`

```python
def test_the_wavelength_appears_once_samples_arrive(sines):
    session, dock, key, line = sines
    assert dock.velocity_label.text() == "v = 0.080 m/ns (Grid A)"
    session.set_profiles(key, line.load())
    assert dock.velocity_label.text() == "v = 0.080 m/ns · λ 0.27 m (Grid A)"
    assert dock.velocity_label.toolTip() == (
        "v = 0.080 m/ns · λ 0.27 m (Grid A)\n"
        "Dominant frequency 298 MHz (whole line, before gain). Smallest you can resolve ≈ λ/2 = 0.13 m\n"
        f"{VELOCITY_CHOICE_TIP}"
    )

def test_rdp_keeps_the_wavelength_in_metres(sines):
    # after set_profiles; dock._set_velocity_quantity("rdp")
    assert dock.velocity_label.text() == "RDP = 14.0 · λ 0.27 m (Grid A)"

def test_a_bandpass_moves_the_wavelength(sines):
    # after set_profiles; session.append_step(key, build_step("bandpass", low_mhz=450.0, high_mhz=750.0))
    assert dock.velocity_label.text() == "v = 0.080 m/ns · λ 0.13 m (Grid A)"
    assert "Dominant frequency 600 MHz" in dock.velocity_label.toolTip()

def test_agc_after_the_bandpass_leaves_it_alone(sines):
    # bandpass as above, then session.append_step(key, build_step("gain_agc", window_ns=20.0))
    assert dock.velocity_label.text() == "v = 0.080 m/ns · λ 0.13 m (Grid A)"

def test_editing_a_gain_step_does_not_measure_again(sines, monkeypatch):
    # after set_profiles; append gain_curve points [[0,0],[50,20]]; wrap
    # profile_dock.dominant_frequency_mhz in a counter; then
    # session.replace_step(key, 0, build_step("gain_curve", points=[[0.0, 0.0], [50.0, 30.0]]))
    assert calls == 0
    assert dock.velocity_label.text() == "v = 0.080 m/ns · λ 0.27 m (Grid A)"

def test_a_step_that_refuses_before_gain_leaves_no_wavelength(sines, monkeypatch):
    # after set_profiles; capture profile_dock._log calls; append bandpass(low 100, high 5000)
    assert dock.velocity_label.text() == "v = 0.080 m/ns (Grid A)"
    assert not [m for m in logged if "wavelength" in m]

def test_no_velocity_means_no_wavelength(sines, monkeypatch):
    # after set_profiles; monkeypatch session.resolved_velocity to raise KeyError("no velocity"),
    # as test_plugin_profile_dock.py's _break_velocity does; dock._refresh_velocity()
    assert dock.velocity_label.text() == "" and dock.velocity_label.toolTip() == ""
    # a later stack change must not bring a λ back on its own
    session.append_step(key, build_step("dewow", window_ns=4.0))
    assert dock.velocity_label.text() == "" and dock.velocity_label.toolTip() == ""

def test_a_previewed_line_shows_its_wavelength_and_plants_no_stack(sines):
    # a second line of the same sines (FILE__002, GridPlacement("A","y",0.5,0.0,1,"FILE__002"));
    # session.set_preview(key2, 3); session.set_profiles(key2, line2.load())
    assert dock.velocity_label.text() == "v = 0.080 m/ns · λ 0.27 m (Grid A)"
    assert key2 not in session.site.stacks
```

In `test_plugin_profile_cut.py`, beside `test_a_cut_shows_its_velocity_as_rdp_too`:

```python
def test_a_cut_has_no_wavelength(profile):
    pd, dock, session, sections = profile
    key = session.add_cut("A", H)
    session.open_line(key)
    assert "λ" not in pd.velocity_label.text()
    assert pd.velocity_label.text().endswith(" (cut velocity)")
```

- [ ] **Step 2: Run them and see them fail**

Run: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_profile_wavelength.py packages/nsgeo-qgis/tests/qgis/test_plugin_profile_cut.py`
Expected: the λ tests fail on the label text. The cut test may already pass; it pins the cut rule against the change.

- [ ] **Step 3: Implement** the Interfaces above in `profile_dock.py`. Add `import weakref` and import the five Task 1 names from `nsgeo.wavelength`. Write the new methods' docstrings in the file's style, saying why measuring stops at gain (spec item 3) and why there is a memo (Review Focus 1).

- [ ] **Step 4: Run the touched files and the files that pin the velocity label.** Some exact-text assertions may now see a λ wherever samples are loaded. Where that happens, assert the text with the λ part taken out: `re.sub(r" · λ [0-9.]+ m", "", text) == …`. Never relax an assertion in a way that would hide a missing velocity.

Run: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_profile_wavelength.py packages/nsgeo-qgis/tests/qgis/test_plugin_profile_cut.py packages/nsgeo-qgis/tests/qgis/test_plugin_profile_dock.py packages/nsgeo-qgis/tests/qgis/test_plugin_slices_dock.py packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_fit.py packages/nsgeo-qgis/tests/qgis/test_plugin_site_scope.py packages/nsgeo-qgis/tests/qgis/test_plugin_grid_dialog.py packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_dialog.py`
Then: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis -m real_data`
Then: `$CORE packages/nsgeo-core/tests packages/nsgeo-qgis/tests/pure`
Expected: all pass.

- [ ] **Step 5: Update the guide.** Add two sentences after "…and it is kept for your next session.":
  - First: the velocity is followed by the wavelength, as in `v = 0.080 m/ns · λ 0.27 m (header ε 14)`, worked out from the line's own dominant frequency after processing, measured over the whole line before any gain or amplitude step, so it follows a bandpass but not pan or zoom.
  - Second: its tooltip gives that frequency and the smallest thing you can resolve, about λ/2. A cut shows no wavelength.

- [ ] **Step 6: Lint, commit, push**

```bash
git add packages/nsgeo-qgis docs/guide/getting-started.md
git commit -m "feat(profile): the wavelength beside the velocity, from the line's own spectrum (#315)"
git push
```

- [ ] **Step 7: Check CI on the branch** (`gh run list --branch nsgeo-wavelength --limit 3`) and wait for green on both QGIS versions before reporting the task done.
