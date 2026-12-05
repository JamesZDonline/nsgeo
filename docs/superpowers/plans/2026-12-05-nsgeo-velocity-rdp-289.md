# Velocity or RDP in the Profile panel (#289) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A click on the Profile panel's velocity opens a menu, Velocity (m/ns) or
Relative permittivity (RDP), and every velocity the Profile panel shows follows
the choice.

**Architecture:** The text is made by a new pure core module,
`nsgeo.velocity_display`, so every readout uses one formatter and one pair of
precision constants. `ProfileDock` keeps the chosen quantity, remembers it in
QGIS settings beside the y-axis units, opens the menu from a click on its
velocity label, and passes the quantity to the formatter in each readout.
Display only: nothing stored, applied or drawn changes.

**Tech Stack:** Python 3, PyQt via `qgis.PyQt`, pytest (core, pure, QGIS tiers).

**Spec:** issue #289 and the owner's design answers below (no separate spec file;
the change is small).

## Design answers (owner, 2026-12-05)

- **Q1, which readouts follow: every velocity readout in the Profile panel.** The
  toolbar text (`v = 0.100 m/ns (line override)`), and in the Velocity mode strip
  the live fit (`v = … ± … m/ns · rms … ns · n pts`), the saved-fit line
  (`Fit saved: v = … ± … m/ns. …`) and the radar-clock note's corrected velocity
  (`… this fit would be 0.0712 m/ns (+1.3%)`). A fit's ± converts too; rms in ns
  and the point count do not change. The Survey panel's dialogs, the Slices
  panel's own velocity text and the Processing panel's migration row stay in m/ns.
- **Q2, memory: across QGIS sessions, in QGIS settings,** like the y-axis unit.
  Not per site; not in the site file.
- **Q3, format: `RDP = 9.0`, one decimal everywhere** (fit: `RDP = 8.8 ± 0.6`).
  The menu reads "Velocity (m/ns)" and "Relative permittivity (RDP)". The owner:
  "Let's do 1 decimal place. Beyond that is probably an illusion of precision."
- **Velocity precision: one constant, `VELOCITY_DECIMALS`, for every Profile
  panel velocity readout.** Today the toolbar shows 3 decimals and the fit strip 4.
  The owner would like 2; that is being confirmed (2 decimals is 0.01 m/ns, about
  1.8 RDP at 0.1 m/ns, much coarser than RDP's one decimal, and a typical fit's ±
  of 0.003 m/ns would read `± 0.00`). The plan uses whatever value the owner
  confirms; until then it is **3**. Every test derives its expected text from the
  constant, so the value is a one-line change.

## Global Constraints

- RDP = (c / v)², with `c = nsgeo.velocity.C_M_PER_NS` (0.299792458 m/ns).
- σ of RDP from a fit: `σ_RDP = 2 · RDP · σ_v / v` (first-order propagation).
- `RDP_DECIMALS = 1`; `VELOCITY_DECIMALS` = the owner's value (3 until confirmed).
- Settings key `nsgeo/profile/velocityQuantity`, values `"velocity"` or `"rdp"`;
  anything else reads as `"velocity"`.
- Menu texts and data, in order: `("Velocity (m/ns)", "velocity")`,
  `("Relative permittivity (RDP)", "rdp")`.
- Label tooltip: `"Click to show velocity or relative permittivity (RDP)"`.
- The source in brackets after the toolbar value is unchanged in both modes.
- Slots follow `profile_dock.py`'s module docstring: catch, log via `_log`, never raise.
- Never begin a shell command with `cd`; use absolute paths.

## Review Focus

1. **A remembered value that is neither quantity** (an old or hand-edited
   settings file): the panel shows velocity and the bad value is overwritten on
   the next choice. Test in Task 2.
2. **A line with no velocity** (empty toolbar text): a click opens no menu and
   raises nothing. Test in Task 2.
3. **Switching quantity while Velocity mode has points or a saved fit:** the
   strip re-renders at once, not on the next point. Test in Task 3.
4. **The "poorly constrained" warning** still fires on the velocity's own σ/v
   ratio (> 0.2) in RDP mode, not on the RDP's ratio (which is twice as large).
   Test in Task 3.
5. **A cut open** (toolbar reads `cut velocity`): the menu works and the
   value converts the same way. Test in Task 2.

---

### Task 1: `nsgeo.velocity_display`, the formatter, and the radar-clock note

**Files:**
- Create: `packages/nsgeo-core/src/nsgeo/velocity_display.py`
- Modify: `packages/nsgeo-core/src/nsgeo/velocity_fit.py` (`radar_clock_note`)
- Modify: `packages/nsgeo-core/tests/test_public_api.py` (add `"velocity_display"` to the module list)
- Test: `packages/nsgeo-core/tests/test_velocity_display.py`, `packages/nsgeo-core/tests/test_velocity_fit.py`

**Interfaces:**
- Produces, in `nsgeo.velocity_display` (`__all__` lists every name):
  - `QUANTITY_VELOCITY = "velocity"`, `QUANTITY_RDP = "rdp"`, `QUANTITIES = (QUANTITY_VELOCITY, QUANTITY_RDP)`
  - `VELOCITY_DECIMALS: int`, `RDP_DECIMALS = 1`
  - `rdp_from_velocity(v_m_ns: float) -> float`: `(C_M_PER_NS / v) ** 2`; `ValueError` unless `v` is positive and finite.
  - `velocity_text(v_m_ns: float, quantity: str) -> str`: `"v = 0.100 m/ns"` or `"RDP = 9.0"` (no padding).
  - `velocity_fit_text(v_m_ns: float, sigma_m_ns: float, quantity: str) -> str`: fixed width for the monospace strip. Velocity: `f"v = {v:{w}.{d}f} ± {s:{w}.{d}f} m/ns"` with `d = VELOCITY_DECIMALS`, `w = d + 2`. RDP: `f"RDP = {e:{w}.{d}f} ± {se:{w}.{d}f}"` with `d = RDP_DECIMALS`, `w = d + 3`.
  - An unknown `quantity` raises `ValueError` in both text functions.
- Produces: `radar_clock_note(first_break_ns, dt_ns, v_now, v_from_break, quantity: str = QUANTITY_VELOCITY) -> str`. The middle sentence names the corrected value as `f"{v:.{VELOCITY_DECIMALS}f} m/ns"` or `f"an RDP of {e:.{RDP_DECIMALS}f}"`, and the percent is the change in the quantity shown.

- [ ] **Step 1: Write the failing tests** in `test_velocity_display.py`:
  - `test_rdp_of_a_tenth_of_a_metre_per_ns_is_about_nine`: `rdp_from_velocity(0.1) == pytest.approx(8.98755, abs=1e-5)`; `rdp_from_velocity(C_M_PER_NS) == pytest.approx(1.0)`.
  - `test_rdp_refuses_a_velocity_that_is_not_positive` (parametrized 0.0, -0.1, nan, inf): `pytest.raises(ValueError)`.
  - `test_velocity_text_in_each_quantity`: `velocity_text(0.1, "velocity") == f"v = {0.1:.{VELOCITY_DECIMALS}f} m/ns"`; `velocity_text(0.1, "rdp") == "RDP = 9.0"`.
  - `test_fit_text_converts_the_plus_minus`: `velocity_fit_text(0.1012, 0.0034, "rdp") == "RDP =  8.8 ±  0.6"`; the velocity form equals the f-string in the Interfaces block.
  - `test_fit_text_keeps_its_width`: for v in (0.05, 0.1, 0.2) and both quantities, `len(velocity_fit_text(v, 0.001, q))` is the same.
  - `test_an_unknown_quantity_is_refused`: both text functions raise `ValueError` for `"depth"`.
  In `test_velocity_fit.py`: `test_radar_clock_note_names_the_corrected_rdp`: `radar_clock_note(-0.48, 0.2165, 0.0703, 0.0712, quantity="rdp")` contains `"an RDP of 17.7 (-2.5%)"` (RDP 18.19 → 17.73). Change the existing `"0.0712 m/ns (+1.3%)"` assertion to `f"{0.0712:.{VELOCITY_DECIMALS}f} m/ns (+1.3%)"`.

- [ ] **Step 2: Run them and see them fail**
  Run: `.venv/bin/python -m pytest packages/nsgeo-core/tests/test_velocity_display.py packages/nsgeo-core/tests/test_velocity_fit.py -q`
  Expected: collection error, `ModuleNotFoundError: nsgeo.velocity_display`.

- [ ] **Step 3: Implement the module and the `quantity` keyword** as the Interfaces block says; add `"velocity_display"` to `test_public_api.py`'s list.

- [ ] **Step 4: Run the core tier**
  Run: `.venv/bin/python -m pytest packages/nsgeo-core/tests packages/nsgeo-qgis/tests/pure -q`
  Expected: all pass (the plugin boundary test reads `__all__` itself).

- [ ] **Step 5: Commit** `Velocity display: RDP and one precision constant for the Profile panel's readouts (#289)`

---

### Task 2: the click menu, its memory, and the toolbar text

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py`
- Modify: `docs/guide/getting-started.md` (the paragraph ending `v = 0.080 m/ns (header ε 14)`)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_profile_dock.py`

**Interfaces:**
- Consumes: `velocity_text`, `QUANTITIES`, `QUANTITY_VELOCITY`, `QUANTITY_RDP` (Task 1).
- Produces, in `profile_dock.py`:
  - `VELOCITY_QUANTITY_KEY = "nsgeo/profile/velocityQuantity"`, `VELOCITY_CHOICE_TIP` (the tooltip text above).
  - `class _ClickFilter(QObject)` with `clicked = pyqtSignal(QPoint)`: an event filter emitting the global press position on a left or right `MouseButtonPress`; it returns `False` so the label still gets the event.
  - `ProfileDock.velocity_quantity: str` (read-only property), `ProfileDock.velocity_menu: QMenu | None`.
  - `ProfileDock._on_velocity_menu_requested(pos: QPoint) -> None`: no menu when `velocity_label.text() == ""`; otherwise a `QMenu` like `_on_axis_menu_requested`'s (`popup`, kept on `self.velocity_menu`, the old one hidden and `deleteLater`-ed), checkable actions with `data()` the quantity, the current one checked.
  - `ProfileDock._set_velocity_quantity(quantity: str) -> None`: stores it, writes the settings key, calls `_refresh_velocity()`.
- The velocity label gets `Qt.CursorShape.PointingHandCursor` and `set_hint(VELOCITY_CHOICE_TIP)`. `_refresh_velocity` writes `f"{velocity_text(model.surface_velocity, self.velocity_quantity)} ({label})"`.

- [ ] **Step 1: Write the failing tests** (fixture `opened`; GRID's velocity is 0.08 m/ns, RDP 14.0):
  - `test_the_velocity_menu_names_its_two_quantities`: after `dock._on_velocity_menu_requested(QPoint(0, 0))`, `[(a.text(), a.data()) for a in dock.velocity_menu.actions()]` equals the Global Constraints list, and the `"velocity"` action is the checked one.
  - `test_choosing_rdp_rewrites_the_toolbar_and_is_remembered`: trigger the `"rdp"` action; `dock.velocity_label.text() == "RDP = 14.0 (Grid A)"`; a new `ProfileDock(session)` has `velocity_quantity == "rdp"`; trigger `"velocity"` and the text starts `velocity_text(0.08, "velocity")`.
  - `test_a_bad_remembered_quantity_falls_back_to_velocity`: set the key to `"depth"`, a new dock shows `velocity`; choosing `"rdp"` overwrites the key.
  - `test_no_velocity_opens_no_velocity_menu`: `_break_velocity(..., KeyError(...))`, `_refresh_velocity()`, `_on_velocity_menu_requested(...)`; `dock.velocity_menu is None` and nothing logged as Critical.
  - `test_a_click_on_the_velocity_opens_the_menu`: `QTest.mouseClick(dock.velocity_label, Qt.MouseButton.LeftButton)` leaves `dock.velocity_menu` not `None`; the label's cursor is `PointingHandCursor`.
  - `test_a_cut_converts_its_velocity_too` (in `test_plugin_profile_cut.py`, its existing cut fixture): in RDP mode the toolbar text starts `"RDP = "` and ends `"(cut velocity)"`.
  Existing tests that read `"0.080"` from the label stay as they are while `VELOCITY_DECIMALS` is 3; if the owner picks 2, rewrite them through `velocity_text`.

- [ ] **Step 2: Run them and see them fail**
  Run: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_profile_dock.py -k "velocity_menu or quantity or a_click_on_the_velocity"`
  Expected: `AttributeError: 'ProfileDock' object has no attribute '_on_velocity_menu_requested'`.

- [ ] **Step 3: Implement** as the Interfaces block says. Read the remembered value in `__init__` next to the axis units (`_remembered_axis_unit`'s pattern).

- [ ] **Step 4: Update the guide**: after the `v = 0.080 m/ns (header ε 14)` sentence, one sentence: click the velocity to show it as relative permittivity, `RDP = 14.0`, and back; the Velocity mode strip follows, and the choice is kept for the next session.

- [ ] **Step 5: Run the Profile panel tests**
  Run: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_profile_dock.py packages/nsgeo-qgis/tests/qgis/test_plugin_profile_cut.py packages/nsgeo-qgis/tests/qgis/test_plugin_slot_guards.py`
  Expected: all pass.

- [ ] **Step 6: Commit** `Profile panel: click the velocity to show it as RDP, remembered like the axis unit (#289)`

---

### Task 3: the Velocity mode strip follows the choice

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py` (`_update_velocity_fit`, `_velocity_time_zero_note`, `_set_velocity_quantity`)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_fit.py`

**Interfaces:**
- Consumes: `velocity_fit_text`, `VELOCITY_DECIMALS`, `radar_clock_note(..., quantity=)` (Task 1); `ProfileDock.velocity_quantity`, `_set_velocity_quantity` (Task 2).
- The live readout becomes `velocity_fit_text(fit.v_m_ns, fit.v_stderr_m_ns, q) + f" · rms {fit.rms_ns:5.2f} ns · {fit.n_points:2d} pts"`; the saved line `f"Fit saved: {velocity_fit_text(saved.v_m_ns, saved.v_stderr_m_ns, q)}."` and its existing tail. The "poorly constrained" test stays `fit.v_stderr_m_ns / fit.v_m_ns > 0.2`. `_set_velocity_quantity` also calls `_update_velocity_fit()` (cheap; `_refresh_velocity` already ends with it, so check whether a second call is needed and drop it if not).

- [ ] **Step 1: Write the failing tests**, reusing the file's hyperbola fixtures:
  - `test_the_live_fit_reads_in_rdp`: with points placed and RDP chosen, the readout starts `velocity_fit_text(fit.v_m_ns, fit.v_stderr_m_ns, "rdp")` and still contains `"rms"` and `"pts"`.
  - `test_switching_quantity_rewrites_the_strip_at_once`: points placed in velocity mode, then `_set_velocity_quantity("rdp")` alone (no new point): the readout starts `"RDP = "`.
  - `test_the_saved_fit_reads_in_rdp`: after Save fit in RDP mode the readout starts `f"Fit saved: {velocity_fit_text(v, sigma, 'rdp')}."`.
  - `test_poorly_constrained_follows_the_velocity_ratio_in_rdp`: a fit with σ/v between 0.1 and 0.2 (RDP's ratio above 0.2) shows no "poorly constrained" in RDP mode.
  - `test_the_radar_clock_note_reads_in_rdp`: with the existing radar-zero fixture and RDP chosen, the note contains `"an RDP of "`.
  - Change the existing assertions that pin `6.4f` (`"Fit saved: v = {v:6.4f} ± {sigma:6.4f} m/ns"`, `f"v = {expected:6.4f}"`, the `re.search(r"v = (\S+)" …) == f"{fit.v_m_ns:6.4f}"` comparison, the note's `f"{v_break:.4f} m/ns"`) to build their text with `velocity_fit_text` or `VELOCITY_DECIMALS`.

- [ ] **Step 2: Run them and see them fail**
  Run: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_fit.py`
  Expected: the new tests fail on `"RDP = "` absent; the rewritten old ones fail on 4 decimals against `VELOCITY_DECIMALS`.

- [ ] **Step 3: Implement** as the Interfaces block says.

- [ ] **Step 4: Run every tier**
  Run: `.venv/bin/python -m pytest packages/nsgeo-core/tests packages/nsgeo-qgis/tests/pure -q`, then `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis`, and `ruff check` / `ruff format --check` on the repo.
  Expected: all pass, ruff clean.

- [ ] **Step 5: Commit** `Profile panel: the Velocity mode strip reads in the chosen quantity (#289)`

---

## After the tasks

- Whole-branch review (superpowers:requesting-code-review).
- Walkthrough for the owner at `/home/jameszd/Documents/GitHub/firstmate/data/velocity-rdp/walkthrough.md`, on a copy of `~/nsgeo-reference/Sunnyside.orig`.
- PR "Fixes #289" with the design answers above.
