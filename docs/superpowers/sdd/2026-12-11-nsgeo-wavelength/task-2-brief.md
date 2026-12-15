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
