# Frequency profile (#34) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Every code task is written test-first with superpowers:test-driven-development: the failing test is run and seen to fail before any production code is written.

**Goal:** A *Spectrum* toggle on the Profile panel shows each trace's amplitude spectrum in dB: the horizontal axis is still distance along the line, and the vertical axis is frequency in MHz. It is there to help choose a bandpass and to show radio interference.

**Architecture:** The core gains a small numpy-only module, `nsgeo.spectrum`, which turns a record into per-trace amplitude spectra, puts them in dB and finds where the view should first open. The Profile panel wraps those spectra in a `Radargram` whose rows are frequency bins (`dt_ns` holds the bin width in MHz, `t0_ns` is −½ bin). The `ViewTransform`, zoom, pan, Fit, ruler, trims and trace cursor then work unchanged. The view gets a spectrum mode, which gives MHz axis ticks, a read-out in dB and the bandpass lines, and hides every overlay that is a time. The plugin keeps Pick and Velocity off while the mode is on.

**Tech Stack:** Python 3, numpy (core); PyQt through `qgis.PyQt` (plugin); pytest on three tiers (core and pure in `.venv`, QGIS in `.venv-qgis` via `packages/nsgeo-qgis/scripts/qgis_tests.sh`).

**Issue:** #34. Follow-ups this PR does not do: a time window for the spectrum, and draggable bandpass lines.

## Design (decided 2026-12-05; the owner took every recommendation)

The questions and options are in the firstmate task folder (`questions.md`). The answers:

1. **The toggle.** *Revised 2026-12-06 (Task 7): the toggle is the **Spectrum** item of a **View** menu button on the Processing panel's step row, in the old Difference button's place, beside **Difference**. The two items are independent; both on is the spectrum of what the selected step removed. **View** has a fixed label, looks pressed while either item is on, and its tooltip names what is on. The Profile bar keeps no Spectrum button. It did not fit the bar's 900 px rule, and the spectrum, like Difference, is a way of judging a step.* While it is on, both vertical axes read MHz. Their unit menus still open, with Time, Samples and Depth greyed out. Each item's tooltip says the unit menu comes back in the time view, and the menu offers **Back to time view**, which turns Spectrum off even with the Processing panel hidden. The Time/Samples/Depth choices are kept and come back when Spectrum is turned off. Spectrum stays on when another line is opened or hovered on the map (the preview shows that line's spectrum). It starts off each time QGIS starts, and it is not saved in settings.
2. **Which record.** The spectrum of whatever the time view would show (`ProfileDock.current_radargram()`), under the same rules: the stack's result, the bypass while Time zero or Time cutoff is selected, and the Difference view.
3. **Which part of each trace.** The whole trace as shown. Each trace has its mean removed, then a cosine taper (Tukey) over its first and last 10% of samples, and is zero-padded to `n_fft = 1 << (2*n - 1).bit_length()`, the Bandpass step's padding. The amplitude is `|rfft|`. There is no time window (follow-up).
4. **The frequency axis.** It runs from 0 MHz to Nyquist, with 0 MHz at the top, rising downwards. MHz is shown on both vertical axes. When a line is first shown, or when Spectrum is switched on, the view opens from 0 MHz down to the highest frequency at which the line's average spectrum is no more than 60 dB below its own peak. Fit and Fit height show the full 0–Nyquist range.
5. **Strength.** dB relative to the strongest finite amplitude on the whole shown record: `20·log10(a / a_max)`. The Display gain slider is replaced, while Spectrum is on, by a range slider from 20 to 100 dB (default 60). Anything weaker than the range is drawn at the bottom colour. The colour list is replaced by the single-sided tables (`colormap_names(unipolar=True)`, default `amp_heat`). Its choice and the range are kept apart from the time view's for the session. The read-out is, for example, `12.30 m along (trace 45) · 270 MHz · −12 dB`.
6. **Overlays and modes while Spectrum is on:**
   - The map cursor, the selected range, hover from the map, the Difference view, multi-channel lines and **Trim traces** work as usual.
   - Picks, velocity points and fits, the slice band, the Time zero / Time cutoff line, and the gain strip are hidden. They come back when Spectrum is off.
   - **Pick** and **Velocity** are greyed out, with a tooltip saying they work in the time view. If either is on, switching Spectrum on turns it off.
   - Shift+click and Ctrl+click on the spectrum record nothing.
   - The Spectrum item is greyed out while a cut is shown, with a tooltip saying so. Its checked state is kept, and a line opened afterwards shows its spectrum again. It needs a line, not a selected step.
7. **The bandpass.** Each enabled Bandpass step in the shown line's stack draws its Low and High as dashed horizontal lines across the spectrum, labelled `Low 100 MHz` / `High 800 MHz`. They are not draggable (follow-up).

Calls made while planning (the builder's):

- **The window across a toggle.** Toggling Spectrum keeps the traces in view (the horizontal window) and opens the vertical axis on the 60 dB extent (item 4). Windows held across lines on a grid (`_held`) are filed separately for each mode, so a frequency window is never applied as a time window.
- **Header-only axes while loading.** Before samples arrive, the axes are set in frequency units from the header (`spectrum_size`), so the window filed while loading is in the right units.
- **Non-finite traces.** A trace holding a NaN or infinity (a trimmed column, an AGC divide-by-zero) gets an all-NaN column, drawn hatched as trimmed traces are today. An all-zero record (no finite positive amplitude) has an all-NaN spectrum: it is drawn hatched and the view opens on 0–Nyquist.
- **Range slider direction.** Dragging right shows a wider range, so weak frequencies come up. It is the opposite of the percentile slider's inverted look, which is why it is a separate widget rather than the same slider rescaled.

## Global Constraints

- numpy only in the core (no scipy); `nsgeo.spectrum` imports nothing from `nsgeo_qgis`.
- Every Qt slot and override added follows the dock's `try` / `_log(..., Critical)` guard (see `profile_dock.py`'s module docstring).
- Never draw a two-sided (bipolar) table on the spectrum; never draw a time-kind overlay in spectrum mode.
- User-facing copy (exact): button `Spectrum`; button tooltip `Spectrum: each trace's frequency content in dB, against the strongest on the line. Bandpass Low and High show as dashed lines.`; tooltip while greyed on a cut `Spectrum is for lines, not cuts.`; axis-menu item tooltip in spectrum mode `The unit menu comes back when Spectrum is off.`; Pick and Velocity tooltip while greyed `Picks and velocity fits are made in the time view: turn Spectrum off.`; range label `60 dB` (the value, `f"{v:.0f} dB"`); range slider tooltip `How far below the strongest frequency on the line the colours reach. Weaker frequencies are drawn at the bottom colour.`
- Constants (in `nsgeo/spectrum.py`): `TAPER_FRAC = 0.1`, `OPEN_FLOOR_DB = 60.0`; (in `profile_dock.py`): `SPECTRUM_RANGE_DB = (20, 100)`, `SPECTRUM_DEFAULT_DB = 60`, `SPECTRUM_DEFAULT_COLORMAP = "amp_heat"`.

## Review Focus

1. **Toggling while zoomed on a ruled grid line, then opening the next line**: the next line keeps the zoom along the grid in either mode, and neither mode ever gets the other's vertical window. Test in Task 4 (`test_held_windows_are_kept_per_mode`).
2. **A Time cutoff or Time zero edit while Spectrum is on**: the picture updates, the frequency window stays as the user left it when the bin width is unchanged, and nothing raises. Test in Task 4 (`test_stack_edit_keeps_the_frequency_window`).
3. **A line with trimmed traces**: trimmed columns are hatched in the spectrum, and the dB reference ignores them. Test in Task 1 (`test_non_finite_trace_is_a_nan_column`) and Task 4 (`test_trimmed_columns_are_blank_in_spectrum`).
4. **The hover preview going up and coming down while Spectrum is on**: the preview shows its own spectrum, and the working line's spectrum and window come back after it. Test in Task 4 (`test_preview_shows_its_spectrum_and_returns`).
5. **A gain-curve step selected when Spectrum goes off**: the gain strip comes back for it. Test in Task 5 (`test_gain_strip_returns_when_spectrum_goes_off`).

---

### Task 1: `nsgeo.spectrum`: per-trace spectra in dB

**Files:**
- Create: `packages/nsgeo-core/src/nsgeo/spectrum.py`
- Test: `packages/nsgeo-core/tests/test_spectrum.py`
- Modify: `packages/nsgeo-core/tests/public_modules.py` (add the module if that list enumerates public modules; check `test_public_api.py`)

**Interfaces:**
- Produces:
  - `TAPER_FRAC: float = 0.1`, `OPEN_FLOOR_DB: float = 60.0`
  - `spectrum_size(n_samples: int, dt_ns: float) -> tuple[int, float]`: `(n_freq, df_mhz)` with `n_fft = 1 << (2*n_samples - 1).bit_length()`, `n_freq = n_fft // 2 + 1`, `df_mhz = 1000.0 / (n_fft * dt_ns)`. Raises `ValueError` for `n_samples < 1` or `dt_ns <= 0`.
  - `trace_spectra(data: np.ndarray, dt_ns: float, taper_frac: float = TAPER_FRAC) -> np.ndarray`: `(n_freq, n_traces)` float, linear `|rfft|` after demeaning, tapering and zero-padding. A column with any non-finite sample is all NaN.
  - `to_db(amplitude: np.ndarray) -> np.ndarray`: `20*log10(a / max finite a)`; zero amplitude gives `-inf`, NaN stays NaN; all NaN or no positive value gives all NaN.
  - `open_extent_mhz(db: np.ndarray, df_mhz: float, floor_db: float = OPEN_FLOOR_DB) -> float`: the frequency of the highest bin where the mean over finite columns of linear amplitude, in dB against its own peak, is `>= -floor_db`. Never less than `4 * df_mhz`. Nyquist (`(n_freq - 1) * df_mhz`) when there is no finite column.

- [ ] **Step 1: Write the failing tests** in `test_spectrum.py`:
  - `test_spectrum_size_matches_bandpass_padding`: `spectrum_size(512, 0.2165)` gives `(513, pytest.approx(1000/(1024*0.2165)))`; `spectrum_size(195, 0.2)[0] == 257`.
  - `test_sine_peaks_at_its_frequency`: 512 samples at `dt=0.2` ns of `sin(2π·300 MHz·t)` in 3 traces; `argmax` of each column × df within one bin of 300.
  - `test_dc_offset_is_removed`: a constant 1000 plus a 300 MHz sine; bin 0 of `to_db` is below −40 dB.
  - `test_taper_suppresses_edge_leakage`: a 300.0 MHz sine with a non-integer number of periods; with `taper_frac=0.1`, the mean dB over 1500–2000 MHz is at least 15 dB lower than with `taper_frac=0.0`.
  - `test_non_finite_trace_is_a_nan_column`: column 1 holds one NaN, so its spectrum column is all NaN, and the `to_db` reference comes from the other columns (their max is 0 dB).
  - `test_to_db_all_zero_is_all_nan`: `to_db(np.zeros((5, 3)))` is all NaN.
  - `test_open_extent_finds_the_60db_edge`: amplitudes falling 10 dB per bin from bin 0 (constant across traces), `df=5`: `open_extent_mhz(..., 5.0) == 30.0`; a flat spectrum gives Nyquist; an all-NaN one gives Nyquist; a peak only in bin 0 gives `4*df`.

- [ ] **Step 2: Run them and see them fail**

Run: `/home/jameszd/Documents/GitHub/nsgeo/.venv/bin/python -m pytest packages/nsgeo-core/tests/test_spectrum.py -q`
Expected: FAIL, `ModuleNotFoundError: No module named 'nsgeo.spectrum'`.

- [ ] **Step 3: Implement `nsgeo/spectrum.py`.** The module docstring gives the why of each fixed choice (demean, Tukey 10%, padding as Bandpass, dB against the record's max). The Tukey window: `m = int(round(taper_frac * n))`, with ramps `0.5*(1 - cos(pi*arange(m)/m))` at the start and the mirror image at the end, and 1 elsewhere; no taper when `m == 0`.

- [ ] **Step 4: Run them and see them pass.** Same command, expected PASS. Also run `packages/nsgeo-core/tests/test_public_api.py`.

- [ ] **Step 5: Commit** `feat(core): per-trace amplitude spectra in dB (#34)`.

### Task 2: `SpectrumImage`: a single-sided picture with blank columns

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/render/qimage.py`
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_profile_spectrum.py` (new; the QGIS-tier test file for the whole feature)

**Interfaces:**
- Consumes: `nsgeo.render.colormap`, `to_rgba8(..., unipolar=True)`, `decimate_columns`.
- Produces: `class SpectrumImage` with `__init__(self, rg: Radargram, range_db: float, colormap_name: str, max_width: int = 8192)`, the property `image -> QImage`, and `with_display(range_db: float | None = None, colormap_name: str | None = None) -> SpectrumImage`. `rg.data` is dB (≤ 0, NaN for blank). The displayed value is `rg.data + range_db` with limit `range_db`, so 0 dB is the top colour and `-range_db` or less is the bottom colour. NaN is transparent, and `-inf` is the bottom colour (opaque). It also provides `with_radargram(rg) -> SpectrumImage`, the same interface shape as `RadargramImage`, so the dock can treat both alike.

- [ ] **Step 1: Write the failing tests** in the new file:
  - `test_spectrum_image_maps_db_onto_the_range`: a 3×2 dB array `[[0, -30], [-60, -90], [nan, -inf]]` at range 60 on `amp_heat`. Pixel (0,0) is the table's entry 255, (0,1) is entry ≈128, (1,0) and (1,1) are entry 0, (2,0) has alpha 0, and (2,1) is entry 0 with alpha 255.
  - `test_spectrum_image_with_display_changes_range`: the same array at range 30 makes (0,1) entry 0.
- [ ] **Step 2: Run and see them fail** (`ImportError: cannot import name 'SpectrumImage'`):
  `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_profile_spectrum.py -q`
- [ ] **Step 3: Implement `SpectrumImage`.** Replace `-inf` with `-range_db` before the shift, so it stays opaque.
- [ ] **Step 4: Run and see them pass.**
- [ ] **Step 5: Commit** `feat(qgis): SpectrumImage for the frequency profile (#34)`.

### Task 3: `ProfileView` spectrum mode: MHz axes, read-out, overlays, bandpass lines

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_view.py`
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_profile_spectrum.py`

**Interfaces:**
- Produces on `ProfileView`:
  - `set_spectrum(db: np.ndarray | None) -> None`: `None` leaves spectrum mode. An array (the drawn dB, `(n_freq, n_traces)` matching the transform) enters it, and the read-out uses it.
  - `spectrum_mode` property `-> bool`.
  - `set_band_lines(lines: Sequence[tuple[float, str]]) -> None`: each line is (MHz, label), drawn dashed across the image in spectrum mode only.
  - `BAND_LINE_COLOUR` module constant, distinct from the cursor, selection, slice band and cutoff colours.
- In spectrum mode the view behaves as follows:
  - `_axis_ticks` returns MHz ticks (`_time_ticks`, since rows are MHz) for either side, and both captions read `MHz`.
  - `readout_text` gives `f"{m:.2f} m along (trace {i}) · {f:.0f} MHz · {db:.0f} dB"`, with `−∞ dB` for −inf, and drops the dB part for a NaN cell. The frequency is the centre of the bin under the pointer: `t.t0_ns + (s + 0.5) * t.dt_ns`. This equals `s * df`, because `t0_ns = -df/2`.
  - Picks, velocity points and fits, the velocity box, the slice band and the cutoff line are not painted. A press near the cutoff does not grab it.
  - A Shift+click or a Pick-mode click emits no `pick_requested`. A Ctrl+click emits no `velocity_mode_requested` and no `velocity_point_requested`.
  - The trace cursor, the selection, the trim outlines and the drag gestures are unchanged.

- [ ] **Step 1: Write the failing tests** (build a `ProfileView` the way `test_plugin_profile_view.py`'s `make_view` does, with axes `set_axes(10, 50, -2.5, 5.0)`, which makes rows 5 MHz bins):
  - `test_spectrum_axis_ticks_read_mhz`: after `set_spectrum(db)`, `view._axis_ticks("sample", t)` equals `view._time_ticks(t)`, and so does `"m"`.
  - `test_spectrum_readout`: hovering trace 3, bin 4 with `db[4, 3] = -12.4` reads `"… · 20 MHz · -12 dB"`. A NaN cell reads without the dB part.
  - `test_spectrum_hides_time_overlays`: with picks, a slice band and a cutoff set, `grab_image()` in spectrum mode shows no `PICK_COLOUR` pixel, and `set_spectrum(None)` brings them back.
  - `test_spectrum_refuses_pick_and_velocity_clicks`: in spectrum mode, a Shift+click, a Pick-mode click and a Ctrl+click emit nothing on `pick_requested`, `velocity_mode_requested` or `velocity_point_requested` (use `QSignalSpy`, as the existing view tests do).
  - `test_band_lines_draw_only_in_spectrum`: `set_band_lines([(100.0, "Low 100 MHz")])` paints `BAND_LINE_COLOUR` pixels on row y≈`y_of_time(100)` in spectrum mode, and none outside it.
- [ ] **Step 2: Run and see them fail** (`AttributeError: 'ProfileView' object has no attribute 'set_spectrum'`).
- [ ] **Step 3: Implement spectrum mode.** Put the guards at the existing paint and press branch points, and change no non-spectrum path. Draw the band labels at the right edge, above their line.
- [ ] **Step 4: Run them and see them pass.** Then run `test_plugin_profile_view.py` to show the time view is unchanged.
- [ ] **Step 5: Commit** `feat(qgis): spectrum mode in the profile view (#34)`.

### Task 4: `ProfileDock` Spectrum button: render, windows, display controls

*The button and its cut greying moved to the Processing panel in Task 7; the rest stands.*

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py`
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_profile_spectrum.py`

**Interfaces:**
- Consumes: Task 1 (`spectrum_size`, `trace_spectra`, `to_db`, `open_extent_mhz`), Task 2 (`SpectrumImage`), Task 3 (`set_spectrum`, `set_band_lines`).
- Produces on `ProfileDock`:
  - `spectrum_button: QToolButton` (checkable, after `trim_button`), `spectrum_range_slider: QSlider` (20–100, default 60, hidden unless active), `spectrum_range_label: QLabel`, `spectrum_colormap_combo: _PaletteCombo` (unipolar tables, default `amp_heat`, hidden unless active).
  - `spectrum_mode_changed = pyqtSignal(bool)`: the *active* state, which is button checked and a line, not a cut, on show. It is emitted only when that state changes.
  - `spectrum_active` property `-> bool`; `set_spectrum_mode(flag: bool) -> None` (sets the button, for tests and the plugin).
  - Module helper `spectrum_rows(rg: Radargram) -> Radargram`: dB rows with `dt_ns = df_mhz`, `t0_ns = -df_mhz / 2`, `zero_ns = 0.0`, carrying `dx_m`, `trace_x_m`, `trace_index` and `gap_after` from `rg`.
  - Module helper `band_lines(stack: StepStack) -> list[tuple[float, str]]`: `(low_mhz, "Low {low:g} MHz")` and `(high_mhz, "High {high:g} MHz")` for each enabled step whose `name == "bandpass"`, in stack order.
- Behaviour:
  - `_render`, while active, draws `spectrum_rows(current_radargram())`, expanded for trims as now. It uses `SpectrumImage` with the range slider and the spectrum combo, calls `view.set_spectrum(drawn.data)` and `view.set_band_lines(band_lines(stack))`, and sets `view.set_cutoff(None)`. The axes go through `_set_axes_holding` with the spectrum rows' `t0_ns`/`dt_ns` and `zero_ns=0.0`.
  - When it is not active, `view.set_spectrum(None)` and `set_band_lines([])` are called, and nothing else changes.
  - `_take_down_picture`, while active, sets header axes in frequency units from `spectrum_size(header n_samples, header dt)`.
  - `_held` is filed and read separately for each mode (a second dict, `_held_spectrum`, chosen by `self.spectrum_active`).
  - On a toggle: file the window under the old mode, flip, and re-render. Then keep the old trace window, and set the vertical window to `[t0, open_extent_mhz]` (spectrum) or the whole record (time).
  - On a fresh line in spectrum mode (key changed, nothing held vertically), the vertical window is narrowed to `open_extent_mhz`.
  - `_display_changed` handles the spectrum controls: `with_display(range_db, colormap)` on a `SpectrumImage`. The label shows `f"{v:.0f} dB"`.
  - `_on_axis_menu_requested`, while active, opens the menu with every item disabled and given the axis-menu tooltip.
  - `_set_cut_chrome(on)` disables `spectrum_button` with the cut tooltip and restores it off a cut.
  - In spectrum mode the gain strip is hidden and `show_gain_strip` does not show it (Task 5 brings it back).

- [ ] **Step 1: Write the failing tests** (reuse the `bare`/synthetic-DZT fixture pattern from `test_plugin_profile_trims.py`):
  - `test_spectrum_button_sits_after_trim_traces`: the button's bar position is right after `trim_button`; it is unchecked at start; the tooltip is the exact copy.
  - `test_spectrum_renders_db_rows`: open a synthetic line and turn Spectrum on. The view's transform has `dt_ns == pytest.approx(spectrum_size(n, dt)[1])`. `view.spectrum_mode` is True, the image's top-row colour comes from `amp_heat`, and the axis captions read MHz.
  - `test_spectrum_opens_on_the_60db_extent_and_fit_height_shows_nyquist`: on toggle, `time_hi ≈ open_extent_mhz(...) + df/2`. `fit_height()` shows to Nyquist, and a stack edit (toggle a dewow step) keeps that.
  - `test_toggle_keeps_the_trace_window`: zoom to traces 10–30, toggle on, toggle off; the trace window is the same each time, and the time view's vertical window is the whole record.
  - `test_held_windows_are_kept_per_mode` (Review Focus 1): on a grid with two lines on one ruler, zoom in time, open the second line, toggle Spectrum on and zoom in frequency, then open the first line. Its vertical window is in MHz (inside 0–Nyquist), and toggling off shows the time zoom filed earlier.
  - `test_stack_edit_keeps_the_frequency_window` (Review Focus 2): zoom in frequency, then edit the Time cutoff so `n_fft` is unchanged; the window is unchanged.
  - `test_trimmed_columns_are_blank_in_spectrum` (Review Focus 3): trim traces 5–9; those columns are transparent in the spectrum image.
  - `test_preview_shows_its_spectrum_and_returns` (Review Focus 4): with Spectrum on, hover a second line on the map (`send_hover`). The view shows that line's spectrum (title PREVIEW, `spectrum_mode` True). Leaving the hover restores the working line's spectrum and window.
  - `test_display_controls_swap`: when active, the percentile slider and time combo are hidden and the range slider and spectrum combo are shown, and the reverse on toggle off. Moving the range slider to 30 relabels to `30 dB` and re-images; the time slider's value is untouched.
  - `test_axis_menu_greyed_in_spectrum`: requesting the axis menu while active gives three disabled actions carrying the axis-menu tooltip.
  - `test_spectrum_button_greyed_on_a_cut`: showing a cut disables the button with the cut tooltip and keeps it checked, with `spectrum_active` False. Opening a line again makes it active.
  - `test_band_lines_follow_the_stack`: add an enabled `Bandpass(100, 800)` to the line's stack; `view` band lines are `[(100.0, "Low 100 MHz"), (800.0, "High 800 MHz")]`; disabling the step clears them.
  - `test_difference_view_spectrum`: with the Difference view on the bandpass step, the spectrum drawn is that of `stack.difference(i)`.
  - `test_spectrum_mode_changed_emits_active_state`: toggling emits True then False, and showing a cut while checked emits False.
- [ ] **Step 2: Run and see them fail** (`AttributeError: ... 'spectrum_button'`).
- [ ] **Step 3: Implement the dock changes above.** Add a paragraph on Spectrum to the module docstring, next to the Trim traces paragraph.
- [ ] **Step 4: Run the new file, then `test_plugin_profile_dock.py`, `test_plugin_profile_trims.py`, `test_plugin_profile_cut.py`, `test_plugin_profile_cut_lines.py` and `test_plugin_profile_true_distance.py`.** All PASS.
- [ ] **Step 5: Commit** `feat(qgis): Spectrum toggle on the Profile panel (#34)`.

### Task 5: Plugin: Pick and Velocity give way to Spectrum; the gain strip comes back

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/plugin.py` (`_update_enabled`, a new slot `_on_spectrum_mode_changed`, wiring next to `trim_mode_changed`)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_profile_spectrum.py` (plugin-level tests use the plugin fixture from `plugin_testing.py`, as the existing plugin tests do)

**Interfaces:**
- Consumes: `ProfileDock.spectrum_mode_changed`, `spectrum_active` (Task 4).
- Produces: `NsgeoPlugin._on_spectrum_mode_changed(on: bool) -> None`. When `on`: uncheck Pick and Velocity (calling their toggles with False), disable both and give them the Pick/Velocity spectrum tooltip. When off: call `_update_enabled()` to restore their enabled state and tooltips, then `_sync_gain_strip(<the Processing panel's selected row>)`. `_update_enabled` keeps both disabled while `profile_dock.spectrum_active`.

- [ ] **Step 1: Write the failing tests:**
  - `test_spectrum_turns_pick_and_velocity_off_and_greys_them`: Pick on, then Spectrum on. `act_pick` is unchecked and disabled with the exact tooltip, and so is `act_velocity`. Spectrum off re-enables both with their usual tooltips.
  - `test_line_switch_keeps_pick_greyed_in_spectrum`: opening another line while Spectrum is on leaves both actions disabled (`_update_enabled` runs on `line_opened`).
  - `test_gain_strip_returns_when_spectrum_goes_off` (Review Focus 5): select a manual gain-curve row in the Processing panel, so the strip is shown. Spectrum on hides it, and Spectrum off shows it again.
- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement it in `plugin.py`.** Copy the guard pattern of `_on_trim_mode_changed`.
- [ ] **Step 4: Run them and see them pass.** Then run `packages/nsgeo-qgis/tests/pure` (orphan-signal and boundary checks) with `.venv`.
- [ ] **Step 5: Commit** `feat(qgis): Pick and Velocity give way to Spectrum (#34)`.

### Task 6: Docs and the whole run

**Files:**
- Modify: `docs/guide/getting-started.md` (a short **Spectrum** passage after the **Trim traces** bullet near line 155 of the Profile panel section). Modify `README.md` too: one clause under **Display**, "a Spectrum view shows each trace's frequency content in dB, with the bandpass edges marked".

- [ ] **Step 1: Write the docs.** Plain sentences, in the guide's voice: what the button shows, the dB range slider, what hides, Pick/Velocity greyed, the cut rule, and the bandpass lines.
- [ ] **Step 2: Run every tier.** `ruff check . && ruff format --check .`; `.venv` core `packages/nsgeo-core/tests` and `packages/nsgeo-qgis/tests/pure`; `qgis_tests.sh packages/nsgeo-qgis/tests/qgis -k "profile or plugin"`, then `qgis_tests.sh full`. Check `test_release_docs.py` passes with the doc edits. The expected result is all green.
- [ ] **Step 3: Commit** `docs: the Spectrum view (#34)`.

### Task 7: The View menu on the Processing panel (revised 2026-12-06)

The owner moved the toggle off the Profile bar after the bar's 900 px tests showed no room for it.

**Files:** `nsgeo_qgis/ui/processing_dock.py`, `nsgeo_qgis/ui/profile_dock.py`, `nsgeo_qgis/plugin.py`; tests in `tests/qgis/test_plugin_profile_spectrum.py`, with `diff_button` renamed to `diff_action` in the tests that use it.

**Interfaces:**
- `ProcessingDock`:
  - `view_button: QToolButton`, labelled "View", `InstantPopup`, checkable and kept checked while either item is on. It sits where the Difference button was.
  - `view_menu: QMenu` holds `diff_action` and `spectrum_action`, both checkable, with tooltips shown.
  - `spectrum_toggled = pyqtSignal(bool)`.
  - `SPECTRUM_TIP`, `SPECTRUM_ON_CUT_TIP`, `VIEW_OFF_TIP` and `view_tip(difference, spectrum)` move here from the Profile panel.
  - `diff_action` keeps every rule the Difference button had.
  - `spectrum_action` is enabled while a line (not a cut) is open, needs no selected step, and keeps its check on a cut.
- `ProfileDock`:
  - `spectrum_button` is gone.
  - `spectrum_on` (asked for) and `spectrum_active` (asked for, with a line on show).
  - `set_spectrum_mode(flag)` is idempotent.
  - `spectrum_off_requested = pyqtSignal()`, emitted by the axis menu's **Back to time view** item, which is the first item while Spectrum is active. `SPECTRUM_AXIS_TIP` reads "The unit menu comes back in the time view."
- Plugin: `processing_dock.spectrum_toggled → profile_dock.set_spectrum_mode`; `profile_dock.spectrum_off_requested →` uncheck `spectrum_action`.

**Tests:**
- `test_the_profile_bar_has_no_spectrum_button`
- `test_axis_menu_offers_back_to_time_view_in_spectrum`
- `test_spectrum_waits_out_a_cut`
- `test_view_button_holds_difference_and_spectrum`
- `test_view_button_is_checked_while_either_is_on_and_names_it`
- `test_clicking_view_does_not_change_its_check`
- `test_spectrum_item_needs_a_line_but_no_step`
- `test_spectrum_item_greyed_on_a_cut_keeps_its_check`
- `test_spectrum_item_stays_on_across_lines`
- `test_the_view_menu_does_not_widen_the_processing_panel`: against the panel with the old Difference button in the View button's place, in the normal and 6%-wider font.
- `test_view_spectrum_drives_the_profile`
- `test_back_to_time_view_turns_the_view_item_off`
- `test_view_difference_and_spectrum_show_the_spectrum_of_what_was_removed`

The Profile bar's 900 px tests pass again with the bar's labels as they were ("Show slice band", "Display gain").
