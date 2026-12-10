# New GPR grid… on Add data's tape page — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add tape files first, then make their grid from a **New GPR grid…** button on Add data's Grid page, sized from the files. The page starts with no grid selected when opened from the toolbar, and a grid made without corners lands in the middle of the map view.

**Architecture:**
- A pure function in `lookup.py` turns the page's rows into a `SizeSuggestion`.
- `GridDialog` takes that suggestion, can lock its instrument to GPR, and centres any new, unlocated grid on the map view.
- `GridImportPage` gets a "—" (no grid) entry, the button, and `adopt_grid`. `AddDataDialog` relays them.
- `plugin.py` wires the button to `open_grid_dialog`, which gains an `on_added` callback that makes the new grid the import's target.
- Nothing in `nsgeo-core`, the session or the project file changes.

**Tech Stack:** Python 3.12, PyQt through `qgis.PyQt` (QGIS 3.44 / Qt 5 and QGIS 4.2 / Qt 6), pytest (`tests/pure` in `.venv`, `tests/qgis` through `scripts/qgis_tests.sh`).

**Spec:** `docs/superpowers/specs/2026-12-08-nsgeo-new-gpr-grid-design.md`

## Global Constraints

- **Copy, verbatim** (the `…` is U+2026):
  - Button: "New GPR grid…"
  - Its tooltip: "Opens the grid dialog sized from the files in the table"
  - No-grid combo entry: "—"
  - Page status: "Choose a grid, or make one with New GPR grid…"
  - Lost-grid status: "Grid {gid} no longer exists. Choose a grid, or make one with New GPR grid…"
  - Refusal: "Close the open grid dialog first."
  - Grid dialog hint prefix: "From the files: "
- **No changes** to `packages/nsgeo-core`, `SiteSession`'s public API or the project file.
- **Every Qt slot guards its own body** and reports on a status line or the message bar; it never raises (see `plugin.py`'s module docstring).
- **Qt 5 and Qt 6 both:** fully qualified enums (`QDialogButtonBox.StandardButton.Ok`), as the files already do.
- **Unchanged:** the toolbar's Add grid…, the GPS page, and one grid per import.
- **Commits:** conventional style, `feat(add-data): …`, `test(...)`, `docs(...)`, each ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **How to run:** from the worktree root.
  - Pure tier: `/home/jameszd/Documents/GitHub/nsgeo/.venv/bin/python -m pytest packages/nsgeo-qgis/tests/pure/<file> -q`
  - QGIS tier: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/<file>`
  - Lint: `/home/jameszd/Documents/GitHub/nsgeo/.venv/bin/ruff check packages/nsgeo-qgis && /home/jameszd/Documents/GitHub/nsgeo/.venv/bin/ruff format --check packages/nsgeo-qgis`

## Calls made while planning (in addition to the spec's)

1. **A file with no length never counts.** Rows without one (time-triggered, unreadable) are never placeable, so `recompute_offsets` never includes them, and their own Note already says why. The suggestion needs no clause for them.
2. **"First line at" in the across size** is the smallest offset among the ticked rows. That is what the rows actually hold, including hand-edited offsets.
3. **Only a grid made from the page's own button is selected automatically.** A grid added any other way while the dialog is open (Add grid…, the GPS page's import) joins the list but isn't selected. This is the spec's "start with no grid, choose explicitly" carried through.

## Review Focus

1. **Add data closed (or closed and reopened) before OK in the grid dialog it asked for.** The grid is added, nothing errors, and a reopened dialog is not retargeted. Test: Task 6.
2. **The map in a lon/lat CRS.** The unlocated grid is centred in metres in the grid's UTM CRS, not in degrees. Test: Task 3.
3. **A redone line unticked.** It drops out of both the along and across sizes. Tests: Tasks 1 and 5.
4. **New GPR grid… with no files yet.** The dialog opens at its usual 10 × 10 m with no hint, still locked to GPR, and OK still makes the new grid the target. Test: Task 6.
5. **Lines that run along X.** The along size goes in Size X and the across size in Size Y. Test: Task 1.

---

### Task 1: `suggest_size`, the size the files suggest

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/lookup.py`: add after `recompute_offsets`, with the dataclass next to `ImportRow`.
- Test: `packages/nsgeo-qgis/tests/pure/test_pure_lookup.py`

**Interfaces:**
- Produces:
  - `SizeSuggestion`: a frozen dataclass with fields `size_x: float | None`, `size_y: float | None`, `spacing: float` and `text: str`.
  - `suggest_size(rows: Sequence[ImportRow], options: ImportOptions) -> SizeSuggestion | None`

- [ ] **Step 1: Write the failing tests**

```python
def _row(i, length, offset, include=True):
    return ImportRow(Path(f"L{i}.DZT"), f"L{i}", offset, 1, 0.0, int(length * 10), length,
                     10.0, None, include=include)

def test_suggest_size_rounds_up_and_says_where_the_numbers_came_from():
    rows = [_row(i, 29.6 if i == 3 else 28.0, 0.25 + 0.5 * i) for i in range(21)]
    s = suggest_size(rows, ImportOptions(grid_id="", axis="y", spacing=0.5, first_offset=0.25))
    assert (s.size_x, s.size_y, s.spacing) == (11.0, 30.0, 0.5)
    assert s.text == "longest line 29.6 m; 21 line(s) × 0.5 m = 10.5 m across"

def test_suggest_size_puts_along_on_x_when_the_lines_run_along_x():
    rows = [_row(i, 29.6, 0.25 + 0.5 * i) for i in range(21)]
    s = suggest_size(rows, ImportOptions(grid_id="", axis="x", spacing=0.5, first_offset=0.25))
    assert (s.size_x, s.size_y) == (30.0, 11.0)

def test_suggest_size_leaves_out_unticked_rows():
    rows = [_row(0, 20.0, 0.25), _row(1, 50.0, 0.75, include=False), _row(2, 20.0, 0.75)]
    s = suggest_size(rows, ImportOptions(grid_id="", axis="y", spacing=0.5, first_offset=0.25))
    assert (s.size_x, s.size_y) == (1.0, 20.0)
    assert s.text == "longest line 20.0 m; 2 line(s) × 0.5 m = 1.0 m across"

def test_suggest_size_names_both_ends_when_the_margins_are_not_half_the_spacing():
    rows = [_row(i, 20.0, 0.5 * i) for i in range(3)]  # lines on the edge: 0, 0.5, 1.0
    s = suggest_size(rows, ImportOptions(grid_id="", axis="y", spacing=0.5, first_offset=0.0))
    assert s.size_x == 1.0
    assert s.text == "longest line 20.0 m; 3 line(s) from 0.00 to 1.00 m = 1.0 m across"

def test_suggest_size_adds_start_along_unless_fitting():
    rows = [_row(0, 20.0, 0.25)]
    opts = ImportOptions(grid_id="", axis="y", spacing=0.5, first_offset=0.25, start_along=1.0)
    assert suggest_size(rows, opts).size_y == 21.0  # a whole number rounds to itself
    assert suggest_size(rows, dataclasses.replace(opts, fit_to_grid=True)).size_y == 20.0

def test_suggest_size_is_none_without_a_ticked_row():
    opts = ImportOptions(grid_id="", axis="y", spacing=0.5)
    assert suggest_size([], opts) is None
    assert suggest_size([_row(0, 20.0, 0.25, include=False)], opts) is None
```

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/python -m pytest packages/nsgeo-qgis/tests/pure/test_pure_lookup.py -q -k suggest_size`
Expected: an ImportError on `SizeSuggestion` / `suggest_size`.

- [ ] **Step 3: Implement `suggest_size` in `lookup.py`**

The rows counted are `include and placeable`.
- **Along** is `max(length_m)`, plus `options.start_along` unless `options.fit_to_grid` is set.
- **Across** is `max(offset) + min(offset)` over the counted rows.
- **Rounding:** each size is `float(max(1, math.ceil(v - 1e-6)))`.
- **Which box:** `axis == "y"` puts along in `size_y` and across in `size_x`; `"x"` swaps them.
- **Text:** `f"longest line {max_len:.1f} m"`, then `"; "`, then one of two across forms:
  - if `abs(across - n * spacing) < 1e-6`: `f"{n} line(s) × {spacing:g} m = {across:.1f} m across"`;
  - otherwise: `f"{n} line(s) from {lo:.2f} to {hi:.2f} m = {across:.1f} m across"`.

- [ ] **Step 4: Run them to verify they pass**

Run: the same command. Expected: 6 passed.

- [ ] **Step 5: Commit**

```bash
git add packages/nsgeo-qgis/nsgeo_qgis/lookup.py packages/nsgeo-qgis/tests/pure/test_pure_lookup.py
git commit -m "feat(add-data): suggest_size, the grid size a page's tape files suggest"
```

---

### Task 2: The grid dialog takes a suggested size and can lock its instrument

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/grid_dialog.py`: the `GridDialog.__init__` signature, a new hint row after `hint_row`, and the new-grid `else:` branch near the end of `__init__`.
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_grid_dialog.py`

**Interfaces:**
- Consumes: `SizeSuggestion` (Task 1).
- Produces:
  - New keyword-only parameters `GridDialog(..., suggested: SizeSuggestion | None = None, lock_instrument: bool = False)`. Both are used only for a new grid (`grid is None and proposed is None`).
  - A `GridDialog.files_hint: QLabel`, hidden unless a suggestion was given.

- [ ] **Step 1: Write the failing tests**

```python
SUGGESTED = SizeSuggestion(11.0, 30.0, 0.25, "longest line 29.6 m; 21 line(s) × 0.5 m = 10.5 m across")

def test_a_suggested_size_fills_the_boxes_and_says_where_it_came_from(session):
    d = GridDialog(session, suggested=SUGGESTED, lock_instrument=True)
    assert (d.size_x.value(), d.size_y.value(), d.spacing.value()) == (11.0, 30.0, 0.25)
    assert d.files_hint.text() == "From the files: " + SUGGESTED.text
    assert not d.files_hint.isHidden()
    assert d.sizes_typed() == (False, False)  # corners fitted later still win
    assert d.instrument == "gpr" and not d.instrument_combo.isEnabled()

def test_without_a_suggestion_there_is_no_files_hint(session):
    d = GridDialog(session)
    assert d.files_hint.isHidden() and d.instrument_combo.isEnabled()
    assert (d.size_x.value(), d.size_y.value()) == (10.0, 10.0)

def test_corners_fitted_after_a_suggestion_win_and_the_hint_stays(session, project_crs):
    project_crs(UTM16)
    d = GridDialog(session, suggested=SUGGESTED, lock_instrument=True)
    d.corners_crs.setCrs(UTM16)
    for row, p in enumerate(SITE_CORNERS):
        d.set_corner(row, QgsPointXY(*p), UTM16, "typed")
    d.fit_corners()
    assert (d.size_x.value(), d.size_y.value()) == pytest.approx((20.0, 20.0), abs=1e-3)
    assert not d.files_hint.isHidden()
```

- [ ] **Step 2: Run them to verify they fail**

Run: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_grid_dialog.py -k "suggest or files_hint"`
Expected: TypeError (unexpected keyword `suggested`).

- [ ] **Step 3: Implement it**
  - `files_hint` is a grey, word-wrapped `QLabel` in its own `form_bottom` row (empty label) directly after `hint_row`.
  - In the new-grid branch, after `_set_instrument(instrument)`, write each non-`None` suggested size under `self._sizing = True` (so it doesn't count as typed), set `spacing`, and set and show `files_hint`.
  - `lock_instrument` disables `instrument_combo`.

- [ ] **Step 4: Run the whole file**

Run: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_grid_dialog.py`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add packages/nsgeo-qgis/nsgeo_qgis/ui/grid_dialog.py packages/nsgeo-qgis/tests/qgis/test_plugin_grid_dialog.py
git commit -m "feat(grid-dialog): a size suggested by the files, and the instrument locked to GPR"
```

---

### Task 3: A new grid with no location is centred on the map view

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/grid_dialog.py`: the new-grid branch of `__init__`, `_on_numbers_edited`, `_fit_corners`, and a new method.
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_grid_dialog.py`: add beside `test_a_4326_project_gets_the_canvas_centres_utm_zone`, reusing `_site_extent`.

**Interfaces:**
- Produces: `GridDialog._centre_on_canvas(self) -> bool`, which writes Origin and Azimuth 0 and returns whether it did. Also the attribute `GridDialog._centring: bool`.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_new_grid_with_no_location_is_centred_on_the_map_view(session, project_crs, real_canvas):
    project_crs(UTM16)
    d = GridDialog(session, canvas=real_canvas(UTM16, _site_extent(UTM16)))
    ox, oy = SITE.origin
    assert (d.origin_x.value(), d.origin_y.value(), d.azimuth.value()) == pytest.approx(
        (ox - 5.0, oy - 5.0, 0.0), abs=1e-3)

def test_the_centred_grid_follows_its_size_until_an_origin_is_typed(session, project_crs, real_canvas):
    project_crs(UTM16)
    d = GridDialog(session, canvas=real_canvas(UTM16, _site_extent(UTM16)))
    ox, oy = SITE.origin
    d.size_y.setValue(30.0)
    assert d.origin_y.value() == pytest.approx(oy - 15.0, abs=1e-3)
    d.origin_x.setValue(ox)  # a hand edit: the grid is located now
    d.size_x.setValue(20.0)
    assert (d.origin_x.value(), d.origin_y.value()) == pytest.approx((ox, oy - 15.0), abs=1e-3)

def test_a_corner_fit_ends_the_centring(session, project_crs, real_canvas):
    project_crs(UTM16)
    d = GridDialog(session, canvas=real_canvas(UTM16, _site_extent(UTM16)))
    d.corners_crs.setCrs(UTM16)
    for row, p in enumerate(SITE_CORNERS):
        d.set_corner(row, QgsPointXY(*p), UTM16, "typed")
    d.fit_corners()
    fitted = (d.origin_x.value(), d.origin_y.value())
    d.size_x.setValue(25.0)
    assert (d.origin_x.value(), d.origin_y.value()) == fitted

def test_a_lon_lat_map_centres_the_grid_in_metres(session, project_crs, real_canvas):
    project_crs(WGS84)
    d = GridDialog(session, canvas=real_canvas(WGS84, _site_extent(WGS84)))
    assert d.crs_widget.crs().authid() == "EPSG:32616"
    assert (d.origin_x.value(), d.origin_y.value()) == pytest.approx(
        (SITE.origin[0] - 5.0, SITE.origin[1] - 5.0), abs=0.05)

def test_an_existing_grid_is_never_moved_to_the_map_view(session, project_crs, real_canvas):
    project_crs(UTM16)
    session.add_grid(TRUE)
    d = GridDialog(session, grid=TRUE, canvas=real_canvas(UTM16, _site_extent(UTM16)))
    assert (d.origin_x.value(), d.origin_y.value()) == TRUE.origin

def test_without_a_map_the_origin_stays_where_it_was(session):
    d = GridDialog(session)
    assert (d.origin_x.value(), d.origin_y.value()) == (0.0, 0.0)
```

- [ ] **Step 2: Run them to verify they fail**

Run: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_grid_dialog.py -k "centr or map_view or lon_lat_map or without_a_map"`
Expected: the centring tests FAIL with origin (0, 0); the existing-grid and no-map tests pass already.

- [ ] **Step 3: Implement `_centre_on_canvas`**

What it does:
- Takes the canvas extent's centre, in the canvas's destination CRS, transformed into `crs_widget.crs()`.
- Writes it through `_write_numbers(crs, cx - size_x / 2, cy - size_y / 2, 0.0)`.
- Returns False, writing nothing, when:
  - there is no canvas, or its extent is null or empty;
  - the grid CRS isn't metric;
  - the transform raises `QgsCsException`.

When it runs:
- **At open:** for a new grid only (the `else:` branch, which Task 2 also uses), after the sizes are settled: `self._centring = self._centre_on_canvas()`. Existing and proposed grids set `self._centring = False`.
- **Following the size:** connect `size_x` / `size_y` `valueChanged` to a guarded slot that re-centres while `self._centring` is set.

What ends it:
- `_on_numbers_edited` sets `_centring = False` on a hand edit (the dialog's own writes run under `_setting_numbers` and are ignored there already).
- A successful `_fit_corners` sets it False before writing the fitted numbers.

- [ ] **Step 4: Run the whole file, plus the plugin-level flows that open the dialog**

Run: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_grid_dialog.py packages/nsgeo-qgis/tests/qgis/test_plugin_mag_import_dialog.py packages/nsgeo-qgis/tests/qgis/test_plugin_crs_rule.py`
Expected: all pass. Where an existing test opened a new grid on a shown canvas and asserted the origin was (0, 0), update only that expectation, to the centred origin, and name each such test in the commit body.

- [ ] **Step 5: Commit**

```bash
git add packages/nsgeo-qgis/nsgeo_qgis/ui/grid_dialog.py packages/nsgeo-qgis/tests/qgis/
git commit -m "feat(grid-dialog): a new grid with no location is centred on the map view"
```

---

### Task 4: The Grid page starts with no grid and never picks one by itself

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/import_dialog.py`:
  - `NO_GRID` becomes `CHOOSE_GRID`; add `LOST_GRID`;
  - `_fill_grid_combo`, `_on_grids_changed`, `_grid_changed`, `_refresh_table`, and the spacing default in `__init__`.
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_add_data_dialog.py`, `packages/nsgeo-qgis/tests/qgis/test_plugin_import_dialog.py`

**Interfaces:**
- Produces:
  - `import_dialog.CHOOSE_GRID = "Choose a grid, or make one with New GPR grid…"`
  - `import_dialog.LOST_GRID = "Grid {gid} no longer exists. " + CHOOSE_GRID`
  - The combo's first item is always `("—", None)`.

- [ ] **Step 1: Write the failing tests** (in `test_plugin_add_data_dialog.py`; import `COL_DIR`, `COL_NOTE`, `COL_OFFSET`, `COL_START` from `nsgeo_qgis.ui.import_dialog`)

```python
CHOOSE_GRID = "Choose a grid, or make one with New GPR grid…"

def test_opened_without_a_grid_the_page_starts_on_none_even_when_the_site_has_grids(session, tmp_path):
    d = AddDataDialog(session, mode=GRID)
    combo = d.grid_page.grid_combo
    assert [combo.itemText(i) for i in range(combo.count())] == ["—", "A"]
    assert combo.currentData() is None and d.grid_page.status.text() == CHOOSE_GRID
    d.add_files([synthetic_dzt(tmp_path / "raw", "FILE__001.DZT")])
    assert not d.import_button.isEnabled() and d.import_button.text() == "Import 1 line(s)"
    combo.setCurrentIndex(1)
    assert d.import_button.isEnabled() and d.grid_page.status.text() == ""
    d.reject()

def test_without_a_grid_the_spacing_is_half_a_metre_and_reversed_lines_have_no_start(bare_session, tmp_path):
    d = AddDataDialog(bare_session, mode=GRID)
    page = d.grid_page
    assert page.spacing.value() == 0.5
    d.add_files([synthetic_dzt(tmp_path / "raw", f"FILE__00{i}.DZT") for i in (1, 2)])
    assert [page.table.item(r, COL_OFFSET).text() for r in (0, 1)] == ["0.25", "0.75"]
    assert page.table.item(1, COL_DIR).text() == "−1"
    assert (page.table.item(0, COL_START).text(), page.table.item(1, COL_START).text()) == ("0.00", "—")
    assert "reversed direction" not in page.table.item(1, COL_NOTE).text()
    d.reject()

def test_a_grid_added_elsewhere_joins_the_list_but_is_not_chosen(bare_session, tmp_path):
    d = AddDataDialog(bare_session, mode=GRID)
    d.add_files([synthetic_dzt(tmp_path / "raw", "FILE__001.DZT")])
    bare_session.add_grid(GRID_A)
    assert d.grid_page.grid_combo.findData("A") == 1
    assert d.grid_page.grid_combo.currentData() is None and not d.import_button.isEnabled()
    assert d.grid_page.status.text() == CHOOSE_GRID
    d.reject()

def test_a_chosen_grid_removed_goes_back_to_none_and_says_so(session, tmp_path):
    session.add_grid(_grid("B", 600_000.0))
    d = AddDataDialog(session, grid_id="A", mode=GRID)
    d.add_files([synthetic_dzt(tmp_path / "raw", "FILE__001.DZT")])
    session.remove_grid("A")
    assert d.grid_page.grid_combo.currentData() is None
    assert d.grid_page.status.text() == "Grid A no longer exists. " + CHOOSE_GRID
    d.accept()
    assert session.keys() == [] and "no longer exists" in d.grid_page.status.text()
    d.reject()
```

- [ ] **Step 2: Run them to verify they fail**

Run: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_add_data_dialog.py -k "starts_on_none or half_a_metre or elsewhere or back_to_none"`
Expected: FAIL (the combo has no "—" and fills itself).

- [ ] **Step 3: Implement it**

The combo:
- `_fill_grid_combo` adds `("—", None)` first.
- `_on_grids_changed` keeps the current grid if it still exists and otherwise goes to "—". It never selects a grid by itself.
- When the grid that was showing vanished, it sets `_lost` to that grid and the status to `LOST_GRID.format(gid=...)`.
- `_chosen` no longer means anything (every real selection is now a choice), so remove it.

The status:
- `_grid_changed` shows `CHOOSE_GRID` whenever no grid is selected and no lost message is up, and clears it when a grid is selected.

The table:
- In `__init__`, set `spacing` to `grid_dialog.DEFAULT_SPACING` before the closing `self._follow_spacing()` call, so First line at starts at 0.25.
- In `_refresh_table`, while `_grid()` is None:
  - an included row with `direction == -1` shows "—" for Start;
  - the Note column leaves out the note part that starts with `"reversed direction"`. Only what's displayed changes; `row.note` stays as it is.

- [ ] **Step 4: Update the existing tests whose expectations encoded the old auto-select, then run the three Add data files**

The ones known now:
- `test_plugin_add_data_dialog.py`:
  - `NO_GRID` becomes `CHOOSE_GRID`;
  - `test_grid_mode_on_a_site_with_no_grid_says_so_and_gps_is_still_offered`: the status text;
  - `test_a_grid_added_under_a_gridless_dialog_fills_the_combo_and_enables_import`: delete, since the new "elsewhere" test replaces it;
  - `test_retarget_goes_ahead_while_the_dialog_has_files_but_no_grid`: drop the `grid_combo.clear()` workaround; a dialog opened without a grid is already on "—";
  - `test_an_added_grid_leaves_a_chosen_target_and_its_edits_alone`: count 2 becomes 3;
  - `test_a_grid_removed_under_the_dialog_leaves_the_combo_and_import_refuses`: delete, since the "back to none" test replaces it.
- `test_plugin_import_dialog.py`:
  - `test_a_grid_the_combo_filled_in_by_itself_and_lost_again_is_not_a_loss`: delete, because the combo no longer fills itself.

Run: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_add_data_dialog.py packages/nsgeo-qgis/tests/qgis/test_plugin_import_dialog.py packages/nsgeo-qgis/tests/qgis/test_plugin_gps_import_dialog.py`
Expected: all pass. Any other failure that encodes the old auto-select is updated the same way and named in the commit body. Anything else is a bug in Step 3.

- [ ] **Step 5: Commit**

```bash
git add packages/nsgeo-qgis/nsgeo_qgis/ui/import_dialog.py packages/nsgeo-qgis/tests/qgis/
git commit -m "feat(add-data): the Grid page starts on no grid and never picks one by itself"
```

---

### Task 5: The New GPR grid… button, the page's suggestion, and adopting a new grid

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/import_dialog.py` (`GridImportPage`), `packages/nsgeo-qgis/nsgeo_qgis/ui/add_data_dialog.py` (`AddDataDialog`)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_add_data_dialog.py`

**Interfaces:**
- Consumes: `suggest_size`, `SizeSuggestion` (Task 1).
- Produces:
  - `GridImportPage.new_grid_requested = pyqtSignal()`
  - `GridImportPage.new_grid_button: QPushButton`
  - `GridImportPage.size_suggestion(self) -> SizeSuggestion | None`, which is `suggest_size(self.rows, self.options())`
  - `GridImportPage.adopt_grid(self, grid_id: str) -> None`: selects `grid_id` whatever the rows hold (refilling the combo first if the id isn't in it yet), clears `_lost`, and runs `_grid_changed`.
  - `AddDataDialog.new_grid_requested = pyqtSignal()`, relayed from the page.
  - `AddDataDialog.size_suggestion(self) -> SizeSuggestion | None`
  - `AddDataDialog.adopt_grid(self, grid_id: str) -> None`. Both delegate to `grid_page`; the GPS page is left alone.

- [ ] **Step 1: Write the failing tests**

```python
def test_the_grid_page_has_a_new_gpr_grid_button_beside_add_files(session):
    d = AddDataDialog(session, mode=GRID)
    page, seen = d.grid_page, []
    assert page.new_grid_button.text() == "New GPR grid…"
    assert page.new_grid_button.toolTip() == "Opens the grid dialog sized from the files in the table"
    d.new_grid_requested.connect(lambda: seen.append(True))
    page.new_grid_button.click()
    assert seen == [True]
    d.reject()

def test_the_size_suggestion_comes_from_the_ticked_rows(bare_session, tmp_path):
    d = AddDataDialog(bare_session, mode=GRID)
    raw = tmp_path / "raw"
    d.add_files([synthetic_dzt(raw, "FILE__001.DZT", n_traces=296, traces_per_metre=10.0),
                 synthetic_dzt(raw, "FILE__002.DZT", n_traces=200, traces_per_metre=10.0),
                 synthetic_dzt(raw, "FILE__003.DZT", n_traces=200, traces_per_metre=10.0)])
    s = d.size_suggestion()
    assert (s.size_x, s.size_y, s.spacing) == (2.0, 30.0, 0.5)
    assert s.text == "longest line 29.6 m; 3 line(s) × 0.5 m = 1.5 m across"
    d.grid_page.set_include(0, False)  # a redone line
    assert d.size_suggestion().text == "longest line 20.0 m; 2 line(s) × 0.5 m = 1.0 m across"
    d.reject()

def test_no_files_no_suggestion(bare_session):
    d = AddDataDialog(bare_session, mode=GRID)
    assert d.size_suggestion() is None
    d.reject()

def test_adopting_a_new_grid_targets_it_and_keeps_the_rows_and_their_edits(session, tmp_path):
    d = AddDataDialog(session, grid_id="A", mode=GRID)
    d.add_files([synthetic_dzt(tmp_path / "raw", f"FILE__00{i}.DZT") for i in (1, 2)])
    d.grid_page.set_offset(1, 3.25)
    session.add_grid(_grid("B", 600_000.0))
    d.adopt_grid("B")
    assert d.grid_page.grid_combo.currentData() == "B" and d.grid_page.rows[1].offset == 3.25
    assert d.import_button.text() == "Import 2 line(s) into B"
    assert d.windowTitle() == "Add GPR data into B"
    assert d.gps_page.target() == "A"
    d.reject()
```

- [ ] **Step 2: Run them to verify they fail**

Run: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_add_data_dialog.py -k "new_gpr_grid_button or suggestion or adopting"`
Expected: AttributeError (`new_grid_button`).

- [ ] **Step 3: Implement it**

The button goes into `buttons_row` directly after `add_button` and emits `new_grid_requested`. `AddDataDialog.__init__` connects `grid_page.new_grid_requested` to its own `new_grid_requested`.

- [ ] **Step 4: Run the Add data files**

Run: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_add_data_dialog.py packages/nsgeo-qgis/tests/qgis/test_plugin_import_dialog.py`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add packages/nsgeo-qgis/nsgeo_qgis/ui/import_dialog.py packages/nsgeo-qgis/nsgeo_qgis/ui/add_data_dialog.py packages/nsgeo-qgis/tests/qgis/test_plugin_add_data_dialog.py
git commit -m "feat(add-data): New GPR grid… on the Grid page, its size suggestion, and adopting the new grid"
```

---

### Task 6: The plugin wires it up; the toolbar opens on no grid; README

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/plugin.py`:
  - `open_grid_dialog` / `_open_grid_dialog` (signature, the refusal condition, the `GridDialog(...)` call, `finished`);
  - `open_add_data_dialog` (connect the new signal);
  - `_add_data_from_toolbar`;
  - two new slots.
- Modify: `README.md`: "What it does ▸ Sites, grids and lines", and a bullet in "Roadmap ▸ In progress".
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_add_data_dialog.py`

**Interfaces:**
- Consumes:
  - `AddDataDialog.new_grid_requested`, `.size_suggestion()` and `.adopt_grid(grid_id)` (Task 5);
  - `GridDialog(..., suggested=..., lock_instrument=...)` and `GridDialog.files_hint` (Task 2).
- Produces:
  - New keyword-only parameters `open_grid_dialog(grid_id, *, instrument="gpr", proposed=None, move_keys=(), suggested: SizeSuggestion | None = None, lock_instrument: bool = False, on_added: Callable[[str], None] | None = None)`. `on_added(new_grid.id)` runs in `finished` straight after `session.add_grid` succeeds.
  - `NsgeoPlugin._new_gpr_grid(self) -> None`: the slot for `new_grid_requested`.
  - `NsgeoPlugin._adopt_new_grid(self, dialog: AddDataDialog, grid_id: str) -> None`

- [ ] **Step 1: Write the failing tests** (replace `test_the_toolbar_opens_gps_on_new_grid_and_grid_on_the_panels_grid` with the first)

```python
def test_the_toolbar_opens_the_grid_page_on_no_grid_and_gps_on_new_grid(plugin, tmp_path, monkeypatch):
    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    plugin.session.add_grid(GRID_A)
    monkeypatch.setattr(plugin.survey_dock, "target_grid_id", lambda: "A")
    plugin.act_add_gpr.trigger()
    d = plugin._add_data_dialog
    assert d.grid_page.grid_combo.currentData() is None and d.gps_page.target() is None
    plugin.survey_dock.import_requested.emit("A")  # a grid's own Add GPR data…: that grid
    assert d.grid_page.grid_combo.currentData() == "A" and d.gps_page.target() == "A"
    d.reject()

def test_new_gpr_grid_opens_a_gpr_grid_dialog_sized_from_the_files(plugin, tmp_path):
    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    plugin.open_add_data_dialog(None, GRID)
    d = plugin._add_data_dialog
    d.add_files([synthetic_dzt(tmp_path / "raw", "FILE__001.DZT", n_traces=296, traces_per_metre=10.0)])
    d.grid_page.new_grid_button.click()
    g = plugin._grid_dialog
    assert g is not None and g.instrument == "gpr" and not g.instrument_combo.isEnabled()
    assert (g.size_x.value(), g.size_y.value()) == (1.0, 30.0)
    assert g.files_hint.text() == "From the files: longest line 29.6 m; 1 line(s) × 0.5 m = 0.5 m across"
    g.reject(); d.reject()

def test_ok_makes_the_new_grid_the_imports_target_even_with_files_and_a_grid(plugin, tmp_path):
    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    plugin.session.add_grid(GRID_A)
    plugin.open_add_data_dialog("A", GRID)
    d = plugin._add_data_dialog
    d.add_files([synthetic_dzt(tmp_path / "raw", "FILE__001.DZT")])
    d.grid_page.new_grid_button.click()
    g = plugin._grid_dialog
    g.id_edit.setText("G2")
    g.accept()
    assert d.grid_page.grid_combo.currentData() == "G2"
    assert d.import_button.text() == "Import 1 line(s) into G2"
    d.reject()

def test_new_gpr_grid_with_no_files_opens_at_the_usual_size_and_still_adopts(plugin, tmp_path):
    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    plugin.open_add_data_dialog(None, GRID)
    d = plugin._add_data_dialog
    d.grid_page.new_grid_button.click()
    g = plugin._grid_dialog
    assert (g.size_x.value(), g.size_y.value()) == (10.0, 10.0)
    assert g.files_hint.isHidden() and not g.instrument_combo.isEnabled()
    g.id_edit.setText("G1")
    g.accept()
    assert d.grid_page.grid_combo.currentData() == "G1"
    d.reject()

def test_new_gpr_grid_is_refused_while_another_grid_dialog_is_open(plugin, tmp_path):
    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    shown = []
    plugin.message = lambda text, level=None, **kw: shown.append(text)  # type: ignore[method-assign]
    plugin.open_grid_dialog(None)
    other = plugin._grid_dialog
    plugin.open_add_data_dialog(None, GRID)
    plugin._add_data_dialog.grid_page.new_grid_button.click()
    assert plugin._grid_dialog is other and shown == ["Close the open grid dialog first."]
    other.reject(); plugin._add_data_dialog.reject()

def test_a_grid_made_after_add_data_closed_is_added_and_retargets_nothing(plugin, tmp_path):
    from qgis.core import Qgis
    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    shown = []
    plugin.message = lambda text, level=None, **kw: shown.append((text, level))  # type: ignore[method-assign]
    plugin.open_add_data_dialog(None, GRID)
    plugin._add_data_dialog.grid_page.new_grid_button.click()
    g = plugin._grid_dialog
    plugin._add_data_dialog.reject()
    plugin.open_add_data_dialog(None, GRID)  # a different dialog now
    reopened = plugin._add_data_dialog
    g.id_edit.setText("G2")
    g.accept()
    assert plugin.session.grid("G2") is not None
    assert reopened.grid_page.grid_combo.currentData() is None
    assert not [t for t, lvl in shown if lvl == Qgis.MessageLevel.Critical]
    reopened.reject()
```

- [ ] **Step 2: Run them to verify they fail**

Run: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_add_data_dialog.py -k "toolbar_opens or new_gpr_grid or makes_the_new_grid or after_add_data_closed"`
Expected: FAIL (the button click opens nothing; the toolbar opens on "A").

- [ ] **Step 3: Implement it**

`_add_data_from_toolbar` calls `self.open_add_data_dialog(None)`.

`open_add_data_dialog` connects `dialog.new_grid_requested` to `self._new_gpr_grid` when it builds the dialog.

`_new_gpr_grid`:
- is a guarded slot, and does nothing without `self._add_data_dialog`;
- otherwise calls:
  ```python
  self.open_grid_dialog(None, instrument="gpr", suggested=d.size_suggestion(),
                        lock_instrument=True,
                        on_added=lambda gid, d=d: self._adopt_new_grid(d, gid))
  ```

`_adopt_new_grid`:
- calls `dialog.adopt_grid(grid_id)` only while `self._add_data_dialog is dialog`;
- has its own try. A failure reports `f"grid {grid_id} was added, but Add data could not switch to it: {exc}"` at Warning.

`_open_grid_dialog`:
- the existing refusal (`proposed is not None or move_keys`) also covers `on_added is not None`;
- passes `suggested` and `lock_instrument` through to `GridDialog`.

README edits:
- **What it does:** after "Grids are placed from corners typed, picked on the map or read from a polygon.", add: "Tape lines can also come first: Add data ▸ GPR lists each file's length, and **New GPR grid…** opens the grid dialog sized from them. A new grid left without corners sits in the middle of the map view until Edit grid… places it."
- **Roadmap ▸ In progress:** add "**New GPR grid…** on Add data's Grid page: tape files first, the grid made from them (design `docs/superpowers/specs/2026-12-08-nsgeo-new-gpr-grid-design.md`). Built; the walkthrough is next."

- [ ] **Step 4: Run the touched QGIS files, the slot-guard test, the pure tier, and lint**

Run:
```bash
packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_add_data_dialog.py packages/nsgeo-qgis/tests/qgis/test_plugin_import_dialog.py packages/nsgeo-qgis/tests/qgis/test_plugin_gps_import_dialog.py packages/nsgeo-qgis/tests/qgis/test_plugin_grid_dialog.py packages/nsgeo-qgis/tests/qgis/test_plugin_mag_import_dialog.py packages/nsgeo-qgis/tests/qgis/test_plugin_slot_guards.py
/home/jameszd/Documents/GitHub/nsgeo/.venv/bin/python -m pytest packages/nsgeo-qgis/tests/pure -q
/home/jameszd/Documents/GitHub/nsgeo/.venv/bin/ruff check packages/nsgeo-qgis && /home/jameszd/Documents/GitHub/nsgeo/.venv/bin/ruff format --check packages/nsgeo-qgis
```
Expected: all pass, and ruff reports no issues. If `test_plugin_slot_guards.py` lists the plugin's slots, add `_new_gpr_grid` to it.

- [ ] **Step 5: Commit**

```bash
git add packages/nsgeo-qgis/nsgeo_qgis/plugin.py packages/nsgeo-qgis/tests/qgis/ README.md
git commit -m "feat(add-data): New GPR grid… opens a GPR grid dialog sized from the files and targets its grid; the toolbar opens on no grid"
```
