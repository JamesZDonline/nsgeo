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

