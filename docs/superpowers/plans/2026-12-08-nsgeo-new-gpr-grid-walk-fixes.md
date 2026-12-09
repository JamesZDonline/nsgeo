# New GPR grid… after the walk — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Three changes the owner asked for after walking the branch:
- the grid dialog's corners run clockwise from the origin;
- Add data's Grid page is laid out in the GPS page's order;
- **Import and add another** imports, then keeps the dialog open for the next grid.

**Architecture:**
- **Corners:** a display order in `lookup.py` (`CORNER_TABLE_ORDER`), applied to the corners table's rows on screen and to Pick all's walk. `rotate_roles` turns the other way. `CORNER_ROLES` and every fit check are untouched.
- **Layout:** a reorder of `GridImportPage.__init__`'s layout calls.
- **Import and add another:** a button in `AddDataDialog`'s button box that calls the page's `import_lines()`, then a new `GridImportPage.start_next()`.

**Tech Stack:** Python 3.12, PyQt through `qgis.PyQt` (QGIS 3.44 / Qt 5 and QGIS 4.2 / Qt 6), pytest.

**Spec:** `docs/superpowers/specs/2026-12-08-nsgeo-new-gpr-grid-design.md`, section "After the walk (2026-12-08)". The earlier sections describe what is already built on this branch.

## Global Constraints

- **Copy, verbatim** (the `…` is U+2026):
  - Button: "Import and add another"
  - Its tooltip: "Imports these lines and keeps the dialog open for the next grid's files"
  - Status after it: `ADDED_ANOTHER = "Imported {n} line(s) into {gid}. " + CHOOSE_GRID`, giving for example "Imported 2 line(s) into A. Choose a grid, or make one with New GPR grid…"
  - Corners table order on screen: origin, +Y, +X+Y, +X
- **Unchanged:**
  - `CORNER_ROLES = ("origin", "+X", "+X+Y", "+Y")` and the row index = role index convention inside `GridDialog` (`_corners[row]`, `set_corner(row, …)`, `corner_point(row)`, `pick_requested(row)`);
  - `corner_frame`, `roles_from_ring` and the fit;
  - how the size is suggested;
  - the GPS page and the Magnetometer dialog;
  - `packages/nsgeo-core`, `SiteSession`'s public API and the project file.
- **Every Qt slot guards its own body** and reports on a status line or the message bar; it never raises (see `plugin.py`'s module docstring).
- **Qt 5 and Qt 6 both:** fully qualified enums (`QDialogButtonBox.ButtonRole.ActionRole`).
- **Commits:** conventional style, each ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **How to run:** from the worktree root.
  - Pure tier: `/home/jameszd/Documents/GitHub/nsgeo/.venv/bin/python -m pytest packages/nsgeo-qgis/tests/pure/<file> -q`
  - QGIS tier: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/<file>`
  - Lint: `/home/jameszd/Documents/GitHub/nsgeo/.venv/bin/ruff check packages/nsgeo-qgis && /home/jameszd/Documents/GitHub/nsgeo/.venv/bin/ruff format --check packages/nsgeo-qgis`

## Review Focus

1. **The next New GPR grid… after Import and add another.** It must open the grid dialog and adopt its grid into the same, still-open Add data. The plugin's `_grid_dialog_owner` bookkeeping must not be stale (Task 3 tests it at plugin level).
2. **The preview after Import and add another.** The imported lines' preview must leave the map, because the table is empty (Task 3 asserts `overlay.lines == []`).
3. **Pick all with a skipped corner.** A skipped corner fills no row, and every pick lands in its role's row, never in the next row on screen (Task 1 updates the Pick all tests).
4. **Rotate four times returns to the start**, with polygon labels and typed sizes carried (Task 1 updates those tests).
5. **A failed Import and add another changes nothing.** The rows, the target and the hand-on are all kept (Task 3 tests it).

---

### Task 1: Clockwise corners

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/lookup.py` (beside `CORNER_ROLES`, and `rotate_roles`)
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/grid_dialog.py` (the corners table, after it is filled, around line 585)
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/plugin.py` (the `pick_all_requested` connection, around line 3540)
- Modify: `docs/guide/getting-started.md` (Step 2, item 2)
- Test: `packages/nsgeo-qgis/tests/pure/test_pure_lookup.py`, `packages/nsgeo-qgis/tests/qgis/test_plugin_grid_dialog.py`

**Interfaces:**
- Produces: `CORNER_TABLE_ORDER: tuple[int, int, int, int] = (0, 3, 2, 1)` in `lookup.py`. These are role indices in the order the corners table shows them and Pick all walks them: clockwise from the origin.

- [ ] **Step 1: Write the failing pure tests.** In `test_pure_lookup.py`, import `CORNER_TABLE_ORDER`.

```python
def test_the_corner_table_order_runs_clockwise_from_the_origin():
    assert [CORNER_ROLES[i] for i in CORNER_TABLE_ORDER] == ["origin", "+Y", "+X+Y", "+X"]
```

Change the two `rotate_roles` tests to the clockwise turn:
- `test_rotate_roles_keeps_the_frame_right_handed`: `rolled == [W[3], W[0], W[1], W[2]]`, and the fit residual is still `< 1e-9`.
- `test_rotate_roles_moves_empty_rows_too`: `rotate_roles(["a", None, "c", None]) == [None, "a", None, "c"]`, and four turns still return the start.

- [ ] **Step 2: Run them and see them fail.** Run the pure-tier command on `test_pure_lookup.py`. Expected: an ImportError for `CORNER_TABLE_ORDER`, or, with that import removed, two failing rotate tests.

- [ ] **Step 3: Implement.**
  - Add `CORNER_TABLE_ORDER` with a one-line comment: the table and Pick all run clockwise, the way the owner lays out a grid, while `CORNER_ROLES` keeps the right-handed numbering the maths uses.
  - `rotate_roles` returns `[rows[3], rows[0], rows[1], rows[2]]`, with its docstring now saying "+Y becomes the origin": the origin moves one corner clockwise.

- [ ] **Step 4: Write the failing QGIS tests.** In `test_plugin_grid_dialog.py`:

```python
def test_the_corners_table_reads_clockwise_from_the_origin(session):
    d = GridDialog(session)
    header = d.corner_table.verticalHeader()
    shown = [d.corner_table.item(header.logicalIndex(v), COL_ROLE).text() for v in range(4)]
    assert shown == ["origin", "+Y", "+X+Y", "+X"]
    ys = [d.corner_table.rowViewportPosition(r) for r in CORNER_TABLE_ORDER]
    assert ys == sorted(ys) and len(set(ys)) == 4
    d.reject()
```

(Use the file's own fixture for a plain `GridDialog` if `session` alone doesn't suit. Import `COL_ROLE` the way the file imports `COL_FROM`.)

Update the tests that follow the old order:
- `test_pick_all_walks_the_corners_with_skip_and_stop`:
  - the prompts become origin (1 of 4), +Y (2 of 4), +X+Y (3 of 4), +X (4 of 4);
  - the comment says the walk runs origin → +Y → +X+Y → +X;
  - the row assertion is unchanged: row 0 is G4, the skipped +Y (row 3) and the never-picked +X (row 1) are None, and row 2 is the free click.
- `test_pick_all_after_four_clicks_does_not_fit`: the four clicks fill rows 0, 3, 2, 1 in that order. Assert `[_row(t.dialog, r) for r in range(4)] == [(corners[i], "free click") for i in (0, 3, 2, 1)]`.
- `test_rotate_carries_sources_and_swaps_typed_sizes`:
  - after the turn, row 1 holds `SITE_CORNERS[0]` and row 3 holds `SITE_CORNERS[2]`;
  - rows 0 and 2 are None;
  - row 1's from is "typed";
  - the size swap assertions stay.
- `test_rotate_carries_polygon_labels`: `["v3 NW", "v0 SW", "v1 SE", "v2 NE"]`.
- Any other test whose expectation follows Pick all's click order or Rotate's direction: run the file and fix each failure to the new order, never by loosening an assertion.

- [ ] **Step 5: Run and see the new table test fail.** Run the QGIS-tier command on `test_plugin_grid_dialog.py`.

- [ ] **Step 6: Implement.**
  - **`grid_dialog.py`:** after the loop that fills `corner_table`, move the rows on screen with its vertical header: `header.moveSection(header.visualIndex(logical), visual)` for each `visual, logical` in `enumerate(CORNER_TABLE_ORDER)`. The header stays hidden, and the logical rows stay role-indexed, so nothing else in the dialog changes.
  - **`plugin.py`:** Pick all passes `list(CORNER_TABLE_ORDER)` in place of `list(range(len(CORNER_ROLES)))`. Keep the `CORNER_ROLES` import if `prompt()` still uses it.

- [ ] **Step 7: Run both files and lint.** Both test files pass and ruff is clean.

- [ ] **Step 8: Update the guide.** In `docs/guide/getting-started.md` Step 2, item 2:
  - "It has four rows: **origin**, **+X**, **+X+Y** and **+Y**." becomes "It has four rows, clockwise from the origin: **origin**, **+Y**, **+X+Y** and **+X**."
  - The Pick all bullet's "walks the four corners in order" becomes "walks the four corners in that order".
  - The Rotate bullet's "moves the roles one corner round" becomes "moves the origin one corner clockwise".

- [ ] **Step 9: Commit:** `feat(grid-dialog): the corners run clockwise from the origin; Pick all and Rotate follow`

---

### Task 2: The Grid page in the GPS page's order

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/import_dialog.py` (`GridImportPage.__init__`, the layout calls, around lines 166–272)
- Modify: `docs/guide/getting-started.md` (Step 3)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_add_data_dialog.py`

**Interfaces:**
- Consumes: the existing widgets. No names change.

- [ ] **Step 1: Write the failing test.** In `test_plugin_add_data_dialog.py` (it needs `QPoint` from `qgis.PyQt.QtCore`):

```python
def test_the_grid_page_runs_files_then_target_then_settings(qgis_app, session):
    d = AddDataDialog(session, mode=GRID)
    d.show()
    qgis_app.processEvents()
    page = d.grid_page

    def top(w):
        return w.mapTo(page, QPoint(0, 0)).y()

    def middle(w):
        return w.mapTo(page, w.rect().center()).y()

    assert top(page.add_button) < top(page.table) < top(page.grid_combo)
    assert top(page.grid_combo) < top(page.axis_combo) < top(page.preset_box) < top(page.status)
    for b in (page.remove_button, page.up_button, page.down_button):
        assert abs(middle(b) - middle(page.add_button)) <= 4  # one row, above the table
    assert abs(middle(page.new_grid_button) - middle(page.grid_combo)) <= 4  # beside the target
    d.reject()
```

Rename `test_the_grid_page_has_a_new_gpr_grid_button_beside_add_files` to `test_the_grid_page_has_a_new_gpr_grid_button_beside_the_target_grid`, with its body unchanged.

- [ ] **Step 2: Run it and see it fail.** Run the QGIS-tier command on `test_plugin_add_data_dialog.py`.

- [ ] **Step 3: Implement.** Reorder `GridImportPage.__init__` so the page's `QVBoxLayout` receives, in order:
  1. the banner;
  2. the buttons row (Add files…, Remove selected, ↑, ↓, then a stretch), with New GPR grid… taken out of it;
  3. the table, with stretch 1 so it takes the spare height;
  4. the form, whose first row is "Target grid" holding a `QHBoxLayout` of `grid_combo` (stretch 1) and `new_grid_button`, followed by the other rows in their current order;
  5. the status line.

  The signal connections at the end of `__init__` stay as they are. `_show_placement_rows` still finds First line at and Direction through `self._form.labelForField`.

- [ ] **Step 4: Run the four Add data and import test files and lint.** Run `test_plugin_add_data_dialog.py`, `test_plugin_import_dialog.py`, `test_plugin_gps_import_dialog.py` and `test_plugin_mag_grids_apart.py`. All pass and ruff is clean.

- [ ] **Step 5: Update the guide.** In Step 3:
  - "**New GPR grid…**, next to **Add files…**, opens" becomes "**New GPR grid…**, next to **Target grid**, opens".
  - After the first paragraph, add: "The page runs top to bottom like the GPS page: the files, then the target grid, then the settings."

- [ ] **Step 6: Commit:** `feat(add-data): the Grid page runs files, target grid, settings, as the GPS page does`

---

### Task 3: Import and add another

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/import_dialog.py` (an `ADDED_ANOTHER` constant beside `CHOOSE_GRID`; a new method `GridImportPage.start_next`)
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/add_data_dialog.py` (the button; `_show_mode`; `_page_changed`; a new slot)
- Modify: `docs/guide/getting-started.md` (Step 3)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_add_data_dialog.py`

**Interfaces:**
- Consumes: `GridImportPage.import_lines() -> bool`, `.messages`, `.imported_keys`, `.end_hand_on()`, `AddDataDialog.imported`, `MODE_KEY`, `_handed_on`.
- Produces:
  - `GridImportPage.start_next() -> None`. It empties the page for the next grid: no rows, the target back to "—", `_lost` cleared, the hand-on ended, every setting kept, and the status set to `ADDED_ANOTHER` for the import just made (`n = len(self.imported_keys)`; `gid` is the target before the reset).
  - `AddDataDialog.add_another_button: QPushButton`.

- [ ] **Step 1: Write the failing tests** in `test_plugin_add_data_dialog.py`. Use `synthetic_dzt` and the file's fixtures, as the neighbouring tests do.
  - `test_import_and_add_another_is_on_the_grid_page_only(session, tmp_path)`:
    - the text and tooltip are verbatim;
    - with no files it is disabled;
    - after adding two files to a dialog opened on "A" it is enabled, matching `import_button.isEnabled()`;
    - `set_mode(GPS)` hides it (`isHidden()`), and `set_mode(GRID)` shows it again.
  - `test_import_and_add_another_imports_then_empties_the_page_for_the_next_grid(session, canvas, tmp_path)`. Open on "A" with the canvas, so the preview runs. Set spacing 0.25, Start along 0.5, **all +1** and **line number**, then add two files. Collect `imported` and `finished` emissions. Click `add_another_button`. Then:
    - both `imported_keys` are in `session.keys()`;
    - the imported batches equal `[[("imported 2 line(s)", False)]]`;
    - `finished` never fired;
    - `grid_page.rows == []` and `grid_combo.currentData() is None`;
    - the status reads exactly "Imported 2 line(s) into A. Choose a grid, or make one with New GPR grid…";
    - spacing 0.25, Start along 0.5, all +1 and line number are kept;
    - Import and Import and add another are both disabled;
    - the window title is "Add GPR data";
    - `d.overlay.lines == []`;
    - `QgsSettings().value(MODE_KEY) == GRID`.
  - `test_a_failed_import_and_add_another_changes_nothing(session, tmp_path)`:
    - import two files with Import and add another;
    - choose "A" again, add the same two files, and click again;
    - the status names the clash (`"is already in the site"` in it), the two rows remain, the target is still "A", and `imported` fired only once.
  - `test_import_and_add_another_ends_a_hand_on(session, tmp_path)`. Set up the hand-on as `test_importing_the_handed_on_files_adds_tape_lines_and_closes` does. Click Import and add another. Then:
    - the banner is hidden and the rows are empty;
    - the dialog stays open;
    - the remembered mode is unchanged, as in `test_the_hand_on_import_does_not_change_the_remembered_mode`.
  - **Plugin level** (with the existing New GPR grid… wiring tests in this file, using their fixtures and their way of finishing a grid dialog), `test_new_gpr_grid_after_import_and_add_another_targets_the_new_grid`:
    - make grid B with New GPR grid… and import into it with Import and add another;
    - add files and click New GPR grid… again, then finish that grid dialog as C;
    - the same Add data dialog is open, visible and targeting C.

- [ ] **Step 2: Run them and see them fail.** Run the QGIS-tier command on the file. Expected: AttributeError on `add_another_button`.

- [ ] **Step 3: Implement.**
  - **`import_dialog.py`:** add `ADDED_ANOTHER`, and `start_next()` as described under Interfaces. Set the combo to the "—" entry without blocking signals, so `_grid_changed` runs (preset box, replan, `changed`), and set the status after that, since `_grid_changed` writes `CHOOSE_GRID`.
  - **`add_data_dialog.py`:**
    - `self.add_another_button = self.buttons.addButton("Import and add another", QDialogButtonBox.ButtonRole.ActionRole)`, with the verbatim tooltip, connected to a guarded slot `_import_and_add_another`. Its place in the row follows the platform's button-box order; there is no custom layout.
    - The slot does nothing unless the mode is GRID. Then:
      1. `grid_page.import_lines()`; on False, return with nothing changed;
      2. save `MODE_KEY` only when not handed on, exactly as `accept()` does;
      3. set `_handed_on = False`;
      4. emit `imported(list(grid_page.messages))`;
      5. `grid_page.start_next()`.

      On an exception, write "could not import: {exc}" to the page's status, as `accept()` does.
    - `_show_mode` sets its visibility to the Grid mode.
    - `_page_changed` sets it enabled when the mode is Grid and `page.can_import()`.

- [ ] **Step 4: Run the four files from Task 2 Step 4, and lint.** All pass and ruff is clean. The plugin-level test passes without plugin changes, or with the smallest change that makes it pass, explained in the report.

- [ ] **Step 5: Update the guide.** In Step 3, after the New GPR grid… paragraph, add: "**Import and add another** imports the lines as **Import** does, then keeps the dialog open for the next grid. The table empties and the target goes back to **—**, while the settings stay. Use it to bring in a day's grids one after another."

- [ ] **Step 6: Commit:** `feat(add-data): Import and add another keeps Add data open for the next grid`
