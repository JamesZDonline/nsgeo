# M22: Panels Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Slices and Mag become two pages of one **Map** panel with an instrument switch. A **Default layout** entry puts nsgeo's panels back as tabs. The Survey panel groups grids by instrument.

**Architecture:**
- `SlicesDock` and `MagDock` stop being dock widgets and become plain `QWidget` pages. A new `MapDock` (`ui/map_dock.py`) holds them in a `QStackedWidget` under the switch.
- `MapDock` takes the Slices panel's object name, so QGIS's saved layouts put it where Slices was.
- The mag page draws whenever what it would draw changes, whether or not it is showing.
- A small `instruments` module says which instruments a site has, for the switch and the Survey sections.

**Tech Stack:** Python 3.9+, PyQt via `qgis.PyQt`, pytest; the QGIS tier through `packages/nsgeo-qgis/scripts/qgis_tests.sh`.

**Spec:** `docs/superpowers/specs/2026-12-08-nsgeo-panels-design.md` (approved by the owner on 2026-12-08, with the nine calls in §9).

**Three pull requests from one branch line**, in the spec's order (§8):

| PR | Tasks | Spec |
|---|---|---|
| 1 | Task 1: Default layout | §4.1 |
| 2 | Tasks 2–6: the Map panel, the Panels menu, the text | §4.2, §4.3 |
| 3 | Task 7: Survey sections | §4.4 |

Each PR is walked through (spec §7) before the next starts. Branch each from the previous one's merge into main.

## Global Constraints

- A slot never raises. It catches, logs, and reports through `self.message` or the panel's `error` signal (the `plugin.py` module docstring's rule).
- No survey-file change. This work adds nothing to what a site saves.
- GPR panels never list mag grids, and the Magnetometer page never lists GPR grids (M19 anti-goal, kept).
- Switching the instrument never hides, clears or freezes the other instrument's layer.
- A GPR-only site's Map panel is today's Slices panel under a new name: no switch, no other change.
- Default layout acts only when chosen. Nothing re-tabs panels on its own beyond today's first-start tab (`_tabify_slices_dock`, keys `nsgeo/slicesDockTabified` and `nsgeo/surfacesDockTabified` unchanged).
- Names (spec call 9): panel title **`nsgeo Map`**, Panels-menu entry **`Map`**, layout **`Map work`**, entry **`Default layout`**, switch labels **`GPR`** and **`Magnetometer`**. The Map dock's object name is **`nsgeoSlicesDock`**.
- Every task ends green on: the touched test files; `qgis_tests.sh packages/nsgeo-qgis/tests/qgis -m real_data` when a real-data test was touched; `ruff check`; `ruff format --check`; and the CI mypy set (README, *Tests*).

## Calls made in this plan (the owner reviews these)

- **P1: The class, module and attribute names stay.** `SlicesDock` in `ui/slices_dock.py`, `MagDock` in `ui/mag_dock.py`, and the plugin's `slices_dock` and `mag_dock` attributes keep their names, though they are now pages. About 30 test files use them. Each class docstring says it is now a page of the Map panel. A rename is a mechanical follow-up.
- **P2: The mag page redraws when what it would draw differs from what it drew,** not on every session change. A GPR grid moving still costs the mag page nothing, as today.
- **P3: Default layout moves only nsgeo's own panels.** A QGIS panel tabbed with Processing (Layers, say) stays where it is.
- **P4: The switch's labels come from the plugin when it builds the panel.** `MapDock` takes `(key, label, page)` triples, so a test can build it with a third instrument without a third instrument existing.

## Review Focus

1. **A QGIS layout saved before M22.** It holds `nsgeoMagDock`, and `nsgeoSlicesDock` may be closed. Restoring it must not fail. The Map panel comes back where and how Slices was, and Panels ▸ Map opens it in front. Pinned in Task 4.
2. **Closing a site while the Magnetometer page shows, then opening a GPR-only site.** The page returns to GPR and the switch hides. Pinned in Task 3.
3. **Difference turned on in Processing for a mag grid while the GPR page shows.** The mag layer shows the difference and keeps it across a page switch. Pinned in Task 2.
4. **Removing the last mag grid while its section is folded or a row in it is selected.** The section disappears, the selection falls back as it does today, and nothing is logged. Pinned in Task 7.
5. **Default layout with a QGIS panel tabbed into Processing's group.** The nsgeo panels end up tabbed together, and the QGIS panel stays open and docked. Pinned in Task 1.

---

## PR 1

### Task 1: Default layout

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/plugin.py` (`_build_panels_menu` near line 783, new `_default_layout` and `_right_tab_docks`)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_panels_menu.py`

**Interfaces:**
- Produces: `NsgeoPlugin._right_tab_docks(self) -> list[Any]`. In PR 1 it is `[processing_dock, slices_dock, surfaces_dock, mag_dock]`; Task 4 changes it to `[processing_dock, map_dock, surfaces_dock]`. Also `NsgeoPlugin._default_layout(self) -> None`, a `QAction.triggered` slot.

- [ ] **Step 1: Write the failing tests** in `test_plugin_panels_menu.py`. First, `LAYOUTS = ("Profile work", "Slices work", "Show all", "Default layout")`, so the existing menu-order test covers the new entry. Then, on `shown_plugin`:
  - `test_default_layout_docks_each_panel_in_its_place`:
    - Scatter the panels: `main.addDockWidget(Right, survey_dock)`, `processing_dock.setFloating(True)`, and `main.splitDockWidget(slices_dock, surfaces_dock, Qt.Orientation.Vertical)`.
    - `_choose(plugin, "Default layout")`.
    - Assert: `main.dockWidgetArea(survey_dock) == Left`; profile at `Bottom`; Processing, Slices and Surfaces at `Right`; none floating; Slices and Surfaces in `main.tabifiedDockWidgets(processing_dock)`; and `_in_front(processing_dock)`.
  - `test_default_layout_leaves_a_closed_panel_closed_and_it_opens_into_the_tabs`:
    - Mag starts hidden. `_choose(plugin, "Default layout")`, then assert `mag_dock.isHidden()`.
    - `_choose(plugin, "Mag")`, then assert `mag_dock in main.tabifiedDockWidgets(processing_dock)` and `_in_front(mag_dock)`.
  - `test_default_layout_leaves_a_qgis_panel_in_the_group_alone` (Review Focus 5):
    - Add a `QgsDockWidget("Layers")` on the right and tabify it onto Processing.
    - Choose Default layout.
    - Assert the Layers panel is not hidden, not floating, and still at `Right`; and Slices is in `tabifiedDockWidgets(processing_dock)`.
  - `test_a_default_layout_that_fails_is_reported`: as `test_a_layout_that_fails_is_reported`, monkeypatching `main.tabifyDockWidget` to raise. Assert one warning naming the panels, and no exception.
- [ ] **Step 2: Run them.** `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_panels_menu.py -q`. Expected: FAIL (no "Default layout" entry).
- [ ] **Step 3: Implement `_right_tab_docks` and `_default_layout`, and add the entry after "Show all".** `_default_layout` does the following:
  1. Records which of `self.docks` are hidden.
  2. Docks back any floating panel with `setFloating(False)`.
  3. Calls `main.addDockWidget` with Left for Survey, Bottom for Profile, and Right for each of `_right_tab_docks()`.
  4. Tabifies each later right-hand dock onto the first.
  5. Calls `close()` on every panel that was hidden before. Qt may show a dock it re-adds; this step is what makes "a closed panel stays closed" hold.
  6. Raises Processing.

  It uses `QMainWindow` calls on `self.iface.mainWindow()`, not `iface.addDockWidget`, which would add a second registration. Guard it as `_apply_layout` is guarded. The message is `"could not put the panels back: {exc}"`.
- [ ] **Step 4: Run** the file again, then the whole tier for the Panels menu and the loads test: `qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_panels_menu.py packages/nsgeo-qgis/tests/qgis/test_plugin_loads.py -q`. Expected: PASS. Then ruff and mypy as in Global Constraints.
- [ ] **Step 5: Docs.** In `docs/guide/getting-started.md`, add one sentence where the Panels button is described: "**Default layout** puts nsgeo's panels back in their places: Survey on the left, Profile at the bottom, the rest as tabs on the right." In README *In progress*, add M22 with this PR.
- [ ] **Step 6: Commit.** `git commit -m "feat(qgis): Panels ▸ Default layout puts nsgeo's panels back as tabs (#244)"`.

**PR 1 boundary.** Walkthrough, spec §7, part 1: on a fresh copy of `ns_geo`, Surfaces opens below Processing; Default layout tabs it; it is still tabbed after a restart. That first check is also the real-QGIS reproduction spec §4.1 asks for. It runs here, not before the code, because Default layout does not depend on the cause: the off-screen reading in the spec's table already showed it.

---

## PR 2

### Task 2: The mag page draws whether or not it is showing

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/mag_dock.py` (`refresh`, `_drawn_changed`, `_on_site_opened`, `_on_sources_changed`, `_on_steps_changed`, `showEvent`, `_on_palette_changed`, `_on_colours_changed`, and the other `isVisible()` gates)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_mag_dock.py`, plus the `refresh(closed_ok=True)` callers in `test_plugin_mag_export.py` and `test_plugin_mag_steps_page.py`

**Interfaces:**
- Produces:
  - `MagDock.refresh(self) -> None`. The `closed_ok` keyword is gone: every caller draws.
  - `MagDock._out_of_date(self) -> bool`, which replaces `_drawn_changed`. It is True when what `_items()` would draw now differs from `self._drawn` in its length, or in any grid id, `_grid_key`, file identity (`is`) or steps JSON.

- [ ] **Step 1: Write the failing tests** in `test_plugin_mag_dock.py`:
  - Replace `test_it_draws_only_while_visible_and_clearing_on_close_site` with `test_it_draws_while_hidden_and_clears_on_close_site`:
    - `dock.hide()`, then `show_grid("M1")`: assert `world.drawn()` and that `map_changed` fired.
    - `show_grid("M2")`, which has no file: assert `world.drawn() == []`.
    - `session.close_site()`: assert `world.drawn() == []`.
  - Rename `test_a_hidden_panel_ignores_a_gpr_change_and_a_layer_never_drawn` to `test_a_hidden_panel_ignores_a_gpr_change_and_draws_a_new_file`:
    - Keep the GPR half: `world.layer._serial` is unchanged after `replace_grid` on G1.
    - Flip the second half: with M2 shown and hidden, `set_mag_file` on M2 makes `world.drawn()` non-empty.
  - `test_opening_a_site_draws_the_mag_map_while_hidden`:
    - Build a `MagDock` on a closed session and `hide()` it.
    - `session.open_site(...)` on `mag_site` with M1 chosen.
    - Assert `world.drawn()`.
  - `test_a_difference_is_drawn_while_hidden` (Review Focus 3):
    - Hidden, then `set_difference("M1", 0)`.
    - Assert the layer's subtitle names the difference (as the existing Difference test reads it) and that it survives `dock.show()` then `dock.hide()`.
  - In the export and steps-page tests, replace every `refresh(closed_ok=True)` with `refresh()`.
- [ ] **Step 2: Run them.** `qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_mag_dock.py packages/nsgeo-qgis/tests/qgis/test_plugin_mag_export.py packages/nsgeo-qgis/tests/qgis/test_plugin_mag_steps_page.py -q`. Expected: FAIL. The new tests fail, and `closed_ok` callers fail with `TypeError`.
- [ ] **Step 3: Implement.**
  - `refresh` no longer checks `isVisible()`.
  - `_on_sources_changed` and the non-difference branch of `_on_steps_changed` call `refresh()` when `self._map is None or self._out_of_date()`. A cleared or never-drawn map is cheap to redo, and a GPR change leaves a drawn map alone.
  - Delete `showEvent`. Delete the `isVisible()` conditions in the palette and colours slots, keeping their `self._map is not None` checks.
  - Update the module docstring's paragraph about drawing only while showing (M19a P14 is retired; spec §4.2).
- [ ] **Step 4: Run** the three files again, then `qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_panels_menu.py -q`, whose mag tests still use the Mag dock. Expected: PASS. Then ruff and mypy.
- [ ] **Step 5: Commit.** `git commit -m "feat(qgis): the mag map draws whether or not its panel shows (#244)"`.

### Task 3: The Map panel and its switch

**Files:**
- Create: `packages/nsgeo-qgis/nsgeo_qgis/instruments.py`
- Create: `packages/nsgeo-qgis/nsgeo_qgis/ui/map_dock.py`
- Create: `packages/nsgeo-qgis/tests/qgis/test_plugin_map_dock.py`

The pages here are plain `QWidget()` stand-ins: `MapDock`'s logic needs only the session and its pages. Task 4 puts the real Slices and Mag pages in, together with the plugin change that stops docking them, so the suite stays green between tasks.

**Interfaces:**
- Consumes: `nsgeo.geometry.grid.INSTRUMENTS` (`("gpr", "mag")`), and `SiteSession` signals `site_opened`, `site_closed`, `grids_changed` and `lines_changed`.
- Produces:
  - `instruments.LABELS: dict[str, str] = {"gpr": "GPR", "mag": "Magnetometer"}`.
  - `instruments.present(session: SiteSession) -> list[str]`: the instruments, in `INSTRUMENTS` order, that have a grid on the open site. `"gpr"` is also included when any line is on no grid. The result is `[]` when no site is open.
  - `MapDock(session: SiteSession, pages: Sequence[tuple[str, str, QWidget]], parent: QWidget | None = None)`, where each triple is `(key, label, page)`.
  - `MapDock.instrument_changed = pyqtSignal(str)`.
  - Attributes `MapDock.buttons: dict[str, QPushButton]`, `MapDock.combo: QComboBox`, `MapDock.switch: QWidget` and `MapDock.stack: QStackedWidget`.
  - `MapDock.instrument(self) -> str`.
  - `MapDock.set_instrument(self, key: str) -> None`: a slot that never raises. An unknown key does nothing.
  - `MapDock.set_instruments(self, keys: Sequence[str]) -> None`: the instruments to offer. With 0 or 1, the switch is hidden. With 2, it shows buttons. With 3 or more, it shows the combo. The current page is kept if it is offered; otherwise the first offered page shows, or the first page when none are offered.

- [ ] **Step 1: Write the failing tests** in the new `test_plugin_map_dock.py`. Build `MapDock(session, [("gpr", "GPR", gpr_page), ("mag", "Magnetometer", mag_page)])` with two `QWidget()` pages, on the `mag_site` fixture (G1 GPR plus M1 and M2 mag) unless the test says otherwise.
  - `test_the_map_panel_takes_the_slices_panels_place`: `objectName() == "nsgeoSlicesDock"` and `windowTitle() == "nsgeo Map"`.
  - `test_present_lists_instruments_in_order`:
    - mag site: `["gpr", "mag"]`.
    - GPR-only site: `["gpr"]`.
    - mag-only site: `["mag"]`.
    - an empty open site: `[]`.
    - a site whose only line is on no grid: `["gpr"]`.
    - no site open: `[]`.
  - `test_no_switch_for_one_instrument_or_none`: the three single-instrument cases show `switch.isHidden()`, with pages GPR, Magnetometer and GPR (empty).
  - `test_two_instruments_show_two_buttons`:
    - The button texts are `["GPR", "Magnetometer"]` and `combo.isHidden()`.
    - Clicking `buttons["mag"]` makes `stack.currentWidget()` the mag page and emits `instrument_changed` with `"mag"` once.
  - `test_three_instruments_show_a_dropdown`:
    - `MapDock(session, [("gpr", "GPR", QWidget()), ("mag", "Magnetometer", QWidget()), ("res", "Resistivity", QWidget())])`.
    - `set_instruments(["gpr", "mag", "res"])`: every button is hidden and the combo shows the three labels.
    - `combo.setCurrentIndex(2)` shows the third page.
  - `test_a_site_opens_on_gpr_when_it_has_any`: the mag site opens on `"gpr"`; a mag-only site opens on `"mag"`.
  - `test_the_switch_follows_grids_added_and_removed`:
    - On a GPR-only site, add a mag grid: the buttons appear and the page stays `"gpr"`.
    - `set_instrument("mag")`, then remove the mag grid: the switch hides and the page is `"gpr"`.
  - `test_closing_on_the_mag_page_then_opening_a_gpr_site_shows_gpr` (Review Focus 2).
- [ ] **Step 2: Run them.** `qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_map_dock.py -q`. Expected: FAIL on import.
- [ ] **Step 3: Implement `instruments.py` and `MapDock`.**
  - Layout: the switch row (`buttons` in an exclusive `QButtonGroup`, and `combo`), then `stack`.
  - Allowed areas: Left | Right.
  - Session wiring:
    - `site_opened` → `set_instruments(present(session))`, then `set_instrument` to the first present, or `"gpr"`.
    - `grids_changed` and `lines_changed` → `set_instruments(present(session))`.
    - `site_closed` → `set_instruments([])` and `set_instrument("gpr")`.

  Each of these is a guarded slot that logs through `nsgeo_qgis.log.log`.
- [ ] **Step 4: Run** `test_plugin_map_dock.py`. Expected: PASS. Then ruff and mypy.
- [ ] **Step 5: Commit.** `git commit -m "feat(qgis): the Map panel and its instrument switch (#244)"`.

### Task 4: Slices and Mag become the Map panel's pages; the Panels menu

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/slices_dock.py:280-320, 905-916` (base class, constructor, the scroll area's holder)
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/mag_dock.py:92-115, 209-214` (same)
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/plugin.py`. The places are: dock construction at 519–604; `_tabify_slices_dock`; `_build_panels_menu`; `_right_tab_docks`; `show_mag_panel`; and `unload`, which must still shut down `slices_dock.refiner`, `fill_worker` and the engines before the Map dock is deleted.
- Test: `test_plugin_panels_menu.py`; `test_plugin_loads.py` (tabify tests, about lines 198–280); `test_plugin_surfaces_dock.py:162`; the tests that call `setFloating` on a Slices dock (`test_plugin_slices_dock.py`, 6 places; `test_plugin_slices_width.py`, 2 places); and `test_plugin_mag_dock.py:222` (the title and object-name test)

**Interfaces:**
- Consumes: `MapDock` and `instruments.LABELS` from Task 3.
- Produces:
  - `SlicesDock(QWidget)` and `MagDock(QWidget)`: same constructors, signals and methods as today.
  - `NsgeoPlugin.map_dock: MapDock | None`. `self.docks` becomes `[survey, profile, processing, map, surfaces]`. `slices_dock` and `mag_dock` stay as attributes naming the pages.

- [ ] **Step 1: Update and write the failing tests.**
  - In `test_plugin_mag_dock.py:222`, replace the title and object-name assertion with `assert not isinstance(dock, QDockWidget)`, and add the same for `SlicesDock` in `test_plugin_slices_dock.py`.
  - `PANELS = ("Survey", "Profile", "Processing", "Map", "Surfaces")` and `LAYOUTS = ("Profile work", "Map work", "Show all", "Default layout")`. `_docks` maps them to the five docks.
  - Delete `test_the_mag_panel_starts_hidden_and_the_menu_opens_it`.
  - Rename `test_slices_work_…` to `test_map_work_leaves_survey_and_map_with_map_in_front`.
  - The `shown_plugin` fixture and the loads and surfaces tests assert on `map_dock` in place of `slices_dock`.
  - In Task 1's tests, replace Slices and Mag with Map. The closed-panel test closes Map first.
  - `test_show_mag_panel_opens_the_map_panel_on_the_magnetometer_page`: `map_dock` is not hidden and is in front, `map_dock.instrument() == "mag"`, and `mag_dock.grid_combo.currentData() == "M2"`.
  - `test_a_mixed_site_opens_with_the_mag_map_on_the_canvas`: open `mag_site` with M1 chosen. Assert `map_dock.instrument() == "gpr"` and that `MAG_LAYER_NAME` has one layer.
  - `test_switching_to_gpr_leaves_the_mag_layer_as_it_was`: with the mag layer drawn, record `plugin.mag_layer._serial`. Switch to GPR and back. Assert the layer is present and the serial unchanged.
  - `test_a_layout_saved_before_m22_restores_the_map_panel_where_slices_was` (Review Focus 1):
    - In a separate `QMainWindow`, create `QDockWidget`s named `nsgeoProcessingDock`, `nsgeoSlicesDock` and `nsgeoMagDock`. Tabify Slices onto Processing, close Slices, and `saveState()`.
    - `fake_iface.mainWindow().restoreState(blob)` returns True. `map_dock.isHidden()`.
    - `_choose(plugin, "Map")` puts `map_dock` in `tabifiedDockWidgets(processing_dock)` and in front.
- [ ] **Step 2: Run them.** `qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_panels_menu.py packages/nsgeo-qgis/tests/qgis/test_plugin_loads.py packages/nsgeo-qgis/tests/qgis/test_plugin_surfaces_dock.py packages/nsgeo-qgis/tests/qgis/test_plugin_mag_dock.py -q`. Expected: FAIL.
- [ ] **Step 3: Make `SlicesDock` and `MagDock` plain widgets.**
  - The base class becomes `QWidget`, and `super().__init__(parent)` takes no title.
  - Drop `setObjectName` and `setAllowedAreas`.
  - In place of `self.setWidget(scroll)`, use a zero-margin `QVBoxLayout(self)` holding the scroll area.
  - Add a line to each class docstring: "Since M22 a page of the Map panel (`ui/map_dock.py`); the name is kept (plan call P1)."
  - Remove the eight `setFloating(True)` calls from the Slices tests: a shown parentless widget is already a window.
- [ ] **Step 4: Wire the plugin.**
  - Build `slices_dock` and `mag_dock` as today, minus `addDockWidget` and the Mag `hide()`.
  - `self.map_dock = MapDock(self.session, [("gpr", LABELS["gpr"], self.slices_dock), ("mag", LABELS["mag"], self.mag_dock)], main)`, added on the Right.
  - `_tabify_slices_dock` tabs `map_dock` onto Processing, and Surfaces onto `map_dock`. Its settings keys are unchanged.
  - The menu: the named entries per `PANELS`; Map work is `(survey, map)`; `_right_tab_docks` returns `[processing, map, surfaces]`.
  - `show_mag_panel` calls `map_dock.set_instrument("mag")`, then `mag_dock.show_grid`, `map_dock.setUserVisible(True)` and `map_dock.raise_()`. Its message is `"could not show the Map panel: {exc}"`.
- [ ] **Step 5: Run** the four files, then `qgis_tests.sh full -q` once, since every plugin test builds the plugin and the Slices and Mag suites must pass unchanged apart from Step 3's edits. Expected: PASS. Then ruff and mypy.
- [ ] **Step 6: Commit.** `git commit -m "feat(qgis): one Map panel in place of Slices and Mag; Panels menu Map and Map work (#244)"`.

### Task 5: Survey clicks drive the Map panel's page

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/survey_dock.py` (`_on_item_clicked`, about line 649; a new signal)
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/plugin.py` (`_mag_grid_clicked`, a new `_gpr_item_clicked`, and the connections beside `mag_grid_selected`)
- Test: `test_plugin_panels_menu.py` (the mag-click tests near lines 171–222) and `test_plugin_survey_dock.py`

**Interfaces:**
- Produces:
  - `SurveyDock.gpr_item_clicked = pyqtSignal()`. It is emitted on a plain click (no Ctrl or Shift) on a GPR grid, line or cut row, before the line opens.
  - `NsgeoPlugin._gpr_item_clicked(self) -> None`: if `map_dock` is not hidden, `set_instrument("gpr")`. It never shows or raises the panel.
  - `NsgeoPlugin._mag_grid_clicked(grid_id)`: if `map_dock` is hidden, `show_mag_panel(grid_id)`. Otherwise `map_dock.set_instrument("mag")` and `mag_dock.show_grid(grid_id)`, without raising.

- [ ] **Step 1: Write the failing tests.**
  - In `test_plugin_survey_dock.py`:
    - `test_a_plain_click_on_a_gpr_line_grid_or_cut_announces_gpr`: one emission each.
    - `test_a_mag_row_or_the_site_row_does_not_announce_gpr`.
    - `test_a_ctrl_click_announces_nothing`: hold Ctrl with `QTest.keyPress` as `test_a_line_opened_while_ctrl_is_held_is_selected_not_toggled` does.
  - In `test_plugin_panels_menu.py`, retarget the three existing mag-click tests to `map_dock`. Behind Processing, a click makes `instrument() == "mag"`, keeps `_in_front(processing_dock)`, and the mag layer shows M1. Then add:
    - `test_a_gpr_click_switches_an_open_map_panel_and_keeps_its_grid`:
      - On the Magnetometer page, emit `gpr_item_clicked`: the page is `"gpr"`.
      - `slices_dock.grid_combo.currentText()` is unchanged, and Processing is still in front.
    - `test_a_gpr_click_leaves_a_closed_map_panel_closed`.
- [ ] **Step 2: Run them.** `qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_survey_dock.py packages/nsgeo-qgis/tests/qgis/test_plugin_panels_menu.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the signal, the two plugin slots, and the connection. Both slots are guarded, with the message `"could not show the Map panel: {exc}"`.
- [ ] **Step 4: Run** the two files again. Expected: PASS. Then ruff and mypy.
- [ ] **Step 5: Commit.** `git commit -m "feat(qgis): a Survey click switches the Map panel's page (#244)"`.

### Task 6: The panels' names in messages, tooltips and docs

**Files:**
- Modify: every user-visible string naming "the Slices panel" or "the Mag panel". Start from `grep -rn "Slices panel\|Mag panel" packages/nsgeo-qgis/nsgeo_qgis`, and also read multi-line strings. Known places: `cut_lines.py:170`, `scene3d_plan.py:21`, `paraview_scene.py:253`, `cut_sections.py:156,162`, `ui/profile_dock.py:214,240,314`, `ui/mag_dock.py` error texts, and `plugin.py` messages.
- Modify: the tests that quote those strings; `docs/guide/getting-started.md`; `README.md` (the panel descriptions, and M22 in *In progress*).

- [ ] **Step 1: Change the strings.**
  - A GPR string says "the Map panel": for example, "Show {grid} in the Map panel to see it."
  - The ParaView summary line reads `"Map panel: …"`.
  - Mag error texts say "the Map panel's Magnetometer page" only where telling the pages apart matters, and "the Map panel" otherwise.
  - Code comments and docstrings may keep the old names where they describe a page's own code (spec §4.2, *Text*).
- [ ] **Step 2: Run** `grep -rn "Slices panel\|Mag panel" packages/nsgeo-qgis/nsgeo_qgis docs/guide README.md`. Expected: only comments and docstrings remain. Then run the tests that quote the strings (`grep -rln` the old texts under `tests/`), ruff, and mypy. Expected: PASS.
- [ ] **Step 3: Commit.** `git commit -m "docs(qgis): the Map panel by name in messages, tooltips, the guide and README (#244)"`.

**PR 2 boundary.** Walkthrough, spec §7, parts 2 and 3: on `~/nsgeo-m19b-walk/site` (or `~/nsgeo-CAA` with the drive mounted), and on Sunnyside for GPR-only.

---

## PR 3

### Task 7: Survey sections per instrument

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/survey_dock.py`. The places are: `rebuild` (about 220–300); `_mag_grid_item` (302); `_capture_state` (406), which walks only the site row's children today; `_select_rows` (928), which unfolds only the parent; the context menu (690–780); and `_on_item_clicked`.
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_survey_dock.py`

**Interfaces:**
- Consumes: `instruments.LABELS` and `instruments.present` (Task 3).
- Produces: section rows with `ROLE_KIND == "section"` and `ROLE_ID` set to the instrument key. Also `SurveyDock._section_item(self, key: str, expanded: bool) -> QTreeWidgetItem`.

- [ ] **Step 1: Write the failing tests.**
  - `test_a_gpr_only_site_has_no_section_rows`: the site row's children are exactly today's (grids, then lines on no grid).
  - `test_a_mixed_site_has_gpr_then_magnetometer_sections`:
    - The site row's children are two rows, "GPR" and "Magnetometer".
    - The GPR section holds G1. The Magnetometer section holds M1 and M2, whose texts do not end in `· magnetometer`.
    - Both sections start expanded.
  - `test_lines_on_no_grid_sit_at_the_end_of_the_gpr_section`.
  - `test_a_mag_only_site_has_a_magnetometer_section`.
  - `test_section_folding_survives_a_rebuild`: fold Magnetometer, `session.grids_changed.emit()`, and it is still folded. A grid's fold state inside a section survives too.
  - `test_a_section_row_ignores_click_delete_and_right_click`:
    - A click emits neither `mag_grid_selected` nor `gpr_item_clicked`, and opens nothing.
    - Delete with only the section selected removes nothing.
    - Right-click shows no menu (`answer_modal(QMenu, "exec", …)` is never reached).
  - `test_selection_removal_and_follow_current_work_inside_sections`:
    - `session.open_line(KEYS[0])` with GPR and G1 folded unfolds both and selects the line.
    - Removing a selected mag grid through the context menu removes it.
  - `test_removing_the_last_mag_grid_drops_the_section_quietly` (Review Focus 4):
    - Select M1's file row with the section folded.
    - Remove M1 and M2.
    - Assert no section rows remain, the current item is the site row or the current line as today, and `message_log == []`.
- [ ] **Step 2: Run them.** `qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_survey_dock.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - `rebuild` adds sections when any grid's `instrument != "gpr"`, using `present()` order. The GPR section holds GPR grids, then lines on no grid. The other sections hold their grids.
  - `_mag_grid_item(grid, known_grids, *, in_section: bool)` leaves out the ` · magnetometer` suffix when `in_section` is set.
  - `_capture_state` walks the whole tree with `QTreeWidgetItemIterator` for grid fold state, and also returns `known_sections: dict[str, bool]`. A new section defaults to expanded.
  - Unfolding in `_select_rows` (and anywhere else that unfolds) walks every ancestor.
  - The context menu returns early, with no menu, for `kind == "section"`.
- [ ] **Step 4: Run** the file again, and `test_plugin_line_selection.py`. Expected: PASS. Then ruff and mypy.
- [ ] **Step 5: Docs.** In `docs/guide/getting-started.md`, where the Survey tree is described, say that a site with magnetometer grids lists GPR and Magnetometer sections.
- [ ] **Step 6: Commit.** `git commit -m "feat(qgis): Survey lists GPR and Magnetometer sections on a site with mag grids (#244)"`.

**PR 3 boundary.** Walkthrough, spec §7, part 4: the Survey tree on the mixed walk site and on Sunnyside.
