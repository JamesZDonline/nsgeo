# M17d: a line that lost its RTK fix is handed on to Grid — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** In an RTK survey, Add data's GPS page hands a line without RTK on to the Grid page with its Offset and Dir guessed from its neighbours; in a survey with no RTK every line is placed on its fixes as now; a **Place by** drop-down overrules either way.

**Architecture:** The rule, the per-row choice and the hand-on list are Qt-free functions in `nsgeo_qgis/gps_import.py`. The GPS page (`ui/gps_import_dialog.py`) applies them between planning and judging rows against the target grid, shows a Place by column, and can import with nothing for GPS. The hand-on (`ui/add_data_dialog.py`) guesses from the target grid's existing lines as well as the import's.

**Tech Stack:** Python 3.9+, PyQt via QGIS for the plugin, pytest.

**Spec:** `docs/superpowers/specs/2026-12-09-nsgeo-lost-rtk-hand-on-design.md`

## Global Constraints

- **A line without RTK** is a row whose placement has `anchor_on == ANCHOR_ALL` (fewer than two RTK-fixed positions). Two or more RTK fixes make an RTK line, however long its bridges.
- **The rule:** an import is an RTK survey when any row has `anchor_on == ANCHOR_RTK` (a refused row counts), or any line on the existing target grid has a `TrackPlacement` with `anchor_on == ANCHOR_RTK`. In an RTK survey every ready row without RTK starts on **Grid**; otherwise on **GPS fixes**.
- **Copy, exact:**
  - column header `Place by`, after `Without RTK`;
  - cell values `GPS` (an RTK line), `GPS fixes` / `Grid` (the drop-down), `Grid` (a file GPS cannot place);
  - Status of a row on Grid: `no RTK fix, where other lines have one: handed on to Grid`;
  - Import button with a hand-on: `Import {n} line(s) into {where}, hand on {k} to Grid`; with nothing for GPS: `Hand on {k} file(s) to Grid`;
  - page status with a hand-on: `{n} of {total} file(s) ready to import, {k} to hand on to Grid.`;
  - New grid with nothing for GPS: `A new grid is fitted around GPS lines: set a line to GPS fixes, or choose an existing grid.`;
  - Grid page banner: `{n} GPS line(s) are in {gid}. Place the other {k} file(s) by the tapes, or Cancel to leave them out.`, and with nothing placed by GPS: `Place {k} file(s) in {gid} by the tapes, or Cancel to leave them out.` (`HAND_ON_GUESSED` still follows either when something was guessed).
- **Unchanged:** a survey with no RTK imports exactly as today; an RTK line is never handed on; nothing new is saved and there is no schema change; lines already in a site are untouched.
- **Privacy:** no real coordinate or site name in any committed file, test, doc or message.
- **Platforms and tools** (from the worktree root):
  - Core + pure: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv/bin/python -m pytest packages/nsgeo-core/tests packages/nsgeo-qgis/tests/pure -q -p no:cacheprovider -p no:xonsh`
  - QGIS files, one at a time: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src packages/nsgeo-qgis/scripts/qgis_tests.sh <files> -q -p no:cacheprovider`. **Never run the whole QGIS tier.** CI runs it offscreen with smaller fonts: never assert on pixel sizes.
  - Lint: `../../.venv/bin/ruff check . && ../../.venv/bin/ruff format --check .`
  - Types: `../../.venv/bin/mypy --config-file packages/nsgeo-core/pyproject.toml --follow-imports=silent packages/nsgeo-core/src/nsgeo`
- **Git:** add files by name, never bare `git stash`, never commit `.venv-tools`. Commit messages follow `git log`'s style, end with `(#134)`, and carry `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **The drop-down deleted inside its own signal.** Re-drawing the table replaces cell widgets, and Qt deletes the old one; doing that from the combo's own `currentIndexChanged` can crash. Expected: changing Place by twice in a row leaves a working page. Test in Task 2.
2. **A choice lost on re-plan.** Smooth (m), adding or removing a file, and changing the target re-plan the rows. Expected: a row the author changed keeps its choice. Test in Task 2.
3. **An already-in-site line without RTK, in an RTK survey.** Expected: it stays *already in the site* and is not handed on. Test in Task 1.
4. **New grid with nothing for GPS.** Every ready row set to Grid. Expected: Import greyed out, with the New-grid status copy. Test in Task 2.
5. **A hand-on with nothing placed by GPS.** Expected: no `imported 0 GPS line(s)` message, and the banner without a GPS count. Test in Task 3.

---

### Task 1: The rule, the choice and the hand-on list (Qt-free)

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/gps_import.py`
- Test: `packages/nsgeo-qgis/tests/pure/test_pure_gps_import.py`

**Interfaces:**
- Produces (all in `nsgeo_qgis.gps_import`):
  - `GpsRow.anchor_on: str | None = None`: the placement's `anchor_on` for every row `_plan_one` placed (ready rows and `ALREADY_IN_SITE` rows); `None` when nothing was placed.
  - `PLACE_RTK = "GPS"`, `PLACE_FIXES = "GPS fixes"`, `PLACE_GRID = "Grid"`, `LOST_RTK = "no RTK fix, where other lines have one: handed on to Grid"`, `OUTSIDE_CRS = "outside what {crs} can place"` (now used by `_plan_one`'s refusal).
  - `rtk_survey(rows: Sequence[GpsRow], grid_lines: Sequence[Line] = ()) -> bool`
  - `place_by_defaults(rows: Sequence[GpsRow], grid_lines: Sequence[Line] = ()) -> dict[Path, str]`: one entry per row with `refusal is None` and `anchor_on == ANCHOR_ALL`, `PLACE_GRID` in an RTK survey, else `PLACE_FIXES`.
  - `with_place_by(rows: Sequence[GpsRow], choices: Mapping[Path, str]) -> list[GpsRow]`: a ready row without RTK whose choice is `PLACE_GRID` becomes `line=None, refusal=LOST_RTK`, keeping its counts, bridges, ends and `anchor_on`; every other row comes back unchanged.
  - `handed_on(rows: Sequence[GpsRow], gid: str | None) -> list[Path]`: the paths the hand-on takes, in row order. This is the rule now inline in `GpsImportPage._import` (`leftovers = [...]`), moved here unchanged: refused, not `ALREADY_IN_SITE`, not `OUTSIDE.format(gid=gid)` when `gid` is given, not starting with `"outside what "`, `n_traces is not None`. `LOST_RTK` rows meet it.

- [ ] **Step 1: Write the failing tests** in `test_pure_gps_import.py`. `make(...)` is the file's helper; a line without RTK is `make(tmp_path, name, {25: 5, 75: 5, 125: 5, 175: 5})`.

```python
FLOAT = {25: 5, 75: 5, 125: 5, 175: 5}

def test_rows_carry_their_anchor(tmp_path):
    rtk, lost, bare = plan([make(tmp_path, "A.DZT"), make(tmp_path, "B.DZT", FLOAT),
                            synthetic_dzt(tmp_path, "C.DZT")])
    assert (rtk.anchor_on, lost.anchor_on, bare.anchor_on) == (ANCHOR_RTK, ANCHOR_ALL, None)

def test_a_line_without_rtk_among_rtk_lines_starts_on_grid(tmp_path): ...
    # rows from A (RTK) and B (FLOAT): rtk_survey True; place_by_defaults == {B: PLACE_GRID}
def test_a_survey_with_no_rtk_starts_every_line_on_its_fixes(tmp_path): ...
    # B and D both FLOAT: rtk_survey False; defaults == {B: PLACE_FIXES, D: PLACE_FIXES}
def test_the_target_grids_rtk_lines_make_an_rtk_survey(tmp_path): ...
    # rows from B alone; grid_lines=[rtk_row.line] -> {B: PLACE_GRID}
def test_a_tape_only_grid_makes_no_rtk_survey(tmp_path): ...
    # grid_lines=[a Line with a GridPlacement] -> {B: PLACE_FIXES}
def test_an_already_in_site_rtk_row_counts_and_an_already_in_site_lost_row_is_not_handed_on(tmp_path): ...
    # plan([A, B], taken=lambda p: p.name in {"A.DZT", "B.DZT"}): rtk_survey True;
    # place_by_defaults == {} ; handed_on(with_place_by(rows, {}), None) == []
def test_with_place_by_hands_a_grid_choice_on_and_keeps_its_counts(tmp_path): ...
    # with_place_by(rows, {B: PLACE_GRID}): B.line is None, B.refusal == LOST_RTK,
    # B.n_fixes/bridges/end_runs as planned; A unchanged; handed_on(...) == [B]
def test_with_place_by_leaves_a_fixes_choice_and_an_rtk_row_alone(tmp_path): ...
    # {B: PLACE_FIXES, A: PLACE_GRID} -> both rows unchanged
def test_a_lost_line_wholly_outside_the_grid_is_still_handed_on(tmp_path): ...
    # with_grid(with_place_by(rows, {B: PLACE_GRID}), far_grid)[0] keeps B as LOST_RTK
def test_handed_on_keeps_todays_rule(tmp_path): ...
    # no DZG -> in; ALREADY_IN_SITE, OUTSIDE.format(gid="G1"), OUTSIDE_CRS, unreadable -> out
```

- [ ] **Step 2: Run them to see them fail**

Run: core + pure command with `packages/nsgeo-qgis/tests/pure/test_pure_gps_import.py` in place of the two folders.
Expected: FAIL on the missing names.

- [ ] **Step 3: Implement** the Interfaces above in `gps_import.py`. `_plan_one` sets `anchor_on=placement.anchor_on` on its two placed returns and formats its CRS refusal with `OUTSIDE_CRS`. `rtk_survey` reads `isinstance(line.placement, TrackPlacement) and line.placement.anchor_on == ANCHOR_RTK` for `grid_lines`.

- [ ] **Step 4: Run them to see them pass,** then the whole core + pure suite, ruff and mypy.

- [ ] **Step 5: Commit**

```bash
git add packages/nsgeo-qgis/nsgeo_qgis/gps_import.py packages/nsgeo-qgis/tests/pure/test_pure_gps_import.py
git commit -m "feat(gps-import): a line without RTK among RTK lines is placed by Grid, with a choice per row (#134)"
```

---

### Task 2: The GPS page's Place by column and Import

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/gps_import_dialog.py`, `packages/nsgeo-qgis/nsgeo_qgis/gps_import.py` (`import_messages` only)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_gps_import_dialog.py`, `packages/nsgeo-qgis/tests/pure/test_pure_gps_import.py`

**Interfaces:**
- Consumes: Task 1's names.
- Produces:
  - Columns: `COL_FILE, COL_TRACES, COL_FIXES, COL_GAP, COL_PLACE, COL_ENDS, COL_STATUS = range(7)`, `HEADERS` with `"Place by"` at `COL_PLACE`, `COL_OUTSIDE, COL_STATUS_OUTSIDE = 6, 7`.
  - `GpsImportPage.n_hand_on -> int` (property): `len(handed_on(self.rows, self.target()))`.
  - `GpsImportPage.place_by(path: Path) -> str | None`: the row's current Place by value (`None` for an empty cell); `GpsImportPage.set_place_by(path: Path, choice: str) -> None`: what the drop-down calls.
  - `import_messages(rows, 0, ...)` returns no `imported …` headline: only the refusals not handed on.

- [ ] **Step 1: Write the failing tests.** In `test_plugin_gps_import_dialog.py`, with the file's `gps_file(folder, name, qualities)` (a line without RTK: `{25: 5, 75: 5, 125: 5, 175: 5}`), `ready(page)` and `cells(d, row)`:

```python
def test_place_by_shows_gps_a_drop_down_or_grid(session, tmp_path): ...
    # RTK A, lost B, no-DZG C (synthetic_dzt): cells()[COL_PLACE] == "GPS", "Grid", "Grid";
    # only B's cell has a QComboBox widget, items ["GPS fixes", "Grid"], current "Grid";
    # B's COL_STATUS == LOST_RTK; page.n_ready == 1; page.n_hand_on == 2
def test_the_import_button_and_status_name_the_hand_on(session, tmp_path): ...
    # ready(page); d.import_button.text() == "Import 1 line(s) into new grid G1, hand on 2 to Grid";
    # page.status.text() == "1 of 3 file(s) ready to import, 2 to hand on to Grid."
def test_setting_a_lost_line_to_gps_fixes_makes_it_ready(session, tmp_path): ...
    # page.set_place_by(B, "GPS fixes"): n_ready == 2, B's status starts "ready · no RTK fix"
def test_changing_place_by_twice_in_a_row_keeps_the_page_working(session, tmp_path, qgis_app): ...
    # through the combo: setCurrentText("GPS fixes"); qgis_app.processEvents();
    # re-fetch the combo, setCurrentText("Grid"); processEvents(); place_by(B) == "Grid"
def test_a_choice_survives_smooth_a_new_file_and_a_new_target(session, tmp_path, qgis_app): ...
    # set B to "GPS fixes"; change Smooth and let its timer fire; add_files([another RTK file]);
    # change the target -- place_by(B) stays "GPS fixes" each time
def test_a_survey_with_no_rtk_starts_on_gps_fixes_and_imports_as_before(session, tmp_path): ...
    # two lost lines, no RTK: both "GPS fixes", n_hand_on == 0, button "Import 2 line(s) into new grid G1"
def test_a_new_grid_with_nothing_for_gps_cannot_import(session, tmp_path): ...
    # RTK A refused as already in the site + lost B: can_import() False, status is the New-grid copy
def test_an_existing_grid_takes_a_hand_on_with_nothing_for_gps(session, tmp_path): ...
    # target an existing grid holding an RTK GPS line; add lost B alone: B on "Grid",
    # can_import() True, button "Hand on 1 file(s) to Grid"; import_lines() True,
    # adds no line, last_import.leftovers == [B], last_import.placed == {}
```

And in `test_pure_gps_import.py`: `test_import_messages_with_nothing_imported_have_no_headline`.

- [ ] **Step 2: Run them to see them fail** (the QGIS file on its own, and the pure file).

- [ ] **Step 3: Implement** in `gps_import_dialog.py`:
  - `_judged` applies the choice before `with_grid`: rows = `with_place_by(self._planned, {**place_by_defaults(self._planned, grid_lines), **own})`, where `grid_lines` are the target grid's lines (`session.keys_on_grid` / `line_for_key`; none for New grid) and `own` is the author's choices for rows that are still without RTK and ready as planned.
  - The page keeps the author's choices in a dict by path, cleared only for files removed from the page.
  - `_refresh` fills `COL_PLACE` for every row: an item whose text is the value (so `cells()` reads it), plus a `QComboBox` cell widget on rows without RTK. `LOST_RTK` rows count as planned for the Without RTK and Ends cells. The combo's slot is guarded like the page's other slots and defers its re-plan to the event loop (`QTimer.singleShot(0, …)`), so the table never deletes the combo that is still emitting.
  - `import_text`, `can_import`, the status line and `_import` follow the Global Constraints copy. `_import` with no ready row but a hand-on into an existing grid adds no line, sets `messages` from `import_messages(self.rows, 0, …, handed_on=…)`, sets `last_import` with `placed={}`, and returns True. `_import`'s leftovers come from `handed_on(self.rows, target_id)`.

- [ ] **Step 4: Run them to see them pass,** then the other QGIS files that read this page's columns, one at a time: `test_plugin_gps_import_dialog.py`, `test_plugin_gps_formats.py`, `test_plugin_add_data_dialog.py`; then core + pure, ruff and mypy.

- [ ] **Step 5: Commit**

```bash
git add packages/nsgeo-qgis/nsgeo_qgis/ui/gps_import_dialog.py packages/nsgeo-qgis/nsgeo_qgis/gps_import.py packages/nsgeo-qgis/tests/qgis/test_plugin_gps_import_dialog.py packages/nsgeo-qgis/tests/pure/test_pure_gps_import.py
git commit -m "feat(add-data): Place by on the GPS page, and Import with only a hand-on (#134)"
```

---

### Task 3: The hand-on guesses from the grid's lines too; the guide and roadmap

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/gps_import.py`, `packages/nsgeo-qgis/nsgeo_qgis/ui/add_data_dialog.py`, `packages/nsgeo-qgis/nsgeo_qgis/ui/import_dialog.py` (banner copy), `docs/guide/getting-started.md`, `README.md`
- Test: `packages/nsgeo-qgis/tests/pure/test_pure_gps_import.py`, `packages/nsgeo-qgis/tests/qgis/test_plugin_add_data_dialog.py`

**Interfaces:**
- Consumes: Task 1's `handed_on`; Task 2's `last_import` with `placed={}`.
- Produces: `neighbours(order: Sequence[Path], placed: Mapping[Path, np.ndarray], grid_lines: Sequence[Line]) -> tuple[list[Path], dict[Path, np.ndarray]]` in `gps_import.py`: `order` and `placed` with the grid's lines added, for `guess_tape_rows`. A grid line joins unless it is a `TrackPlacement` with `anchor_on != ANCHOR_RTK` (its scatter is no guide); a tape line joins. Paths are matched by `Path.resolve()`, the import's own entry winning; the order is `lookup.sort_files` of the union.

- [ ] **Step 1: Write the failing tests.** Pure: `test_neighbours_add_the_grids_lines_in_file_order`, `test_neighbours_leave_out_a_grid_line_placed_without_rtk`, `test_neighbours_keep_the_imports_own_entry_for_a_line_already_in_the_grid`. In `test_plugin_add_data_dialog.py`, extend `survey()` with `lost=()`: the files at `lost` get every fix at quality 5.

```python
def test_a_line_that_lost_rtk_is_handed_on_with_a_guess(session, tmp_path): ...
    # survey(missing=(), lost=(4,)) into New grid G4: 9 lines added, the Grid page holds
    # FILE__004.DZT with note "between FILE__003 and FILE__005", amber Offset and Dir;
    # banner == "9 GPS line(s) are in G4. Place the other 1 file(s) by the tapes, or Cancel
    # to leave them out. Offsets and directions are guessed from the GPS lines either side of each one."
def test_a_lost_line_set_to_gps_fixes_goes_in_with_the_gps_lines(session, tmp_path): ...
    # same, gps_page.set_place_by(FILE__004, "GPS fixes") first: 10 lines added, the dialog closes
def test_a_replacement_line_is_guessed_between_the_grids_lines(session, tmp_path): ...
    # import survey(missing=(4,)) into G4 and Cancel the hand-on, so FILE__004 is not in the
    # site; reopen on G4 with only a lost-RTK FILE__004.DZT written in another folder:
    # Import hands it straight on; note "between FILE__003 and FILE__005";
    # banner == "Place 1 file(s) in G4 by the tapes, or Cancel to leave them out. Offsets ..."
    # and no batch holds "imported 0 GPS line(s)"
```

Update `test_files_gps_cannot_place_are_handed_on_to_grid_mode_with_a_guess` to the new banner (`"8 GPS line(s) are in G4. Place the other 2 file(s) by the tapes, or Cancel to leave them out. Offsets and directions …"`).

- [ ] **Step 2: Run them to see them fail.**

- [ ] **Step 3: Implement.** `AddDataDialog._hand_on` passes `neighbours(result.order, result.placed, grid_lines)` to `guess_tape_rows`, with `grid_lines` the target grid's lines that are not among this import's keys. `GridImportPage.hand_on` uses the `n_placed == 0` banner when nothing was placed by GPS.

- [ ] **Step 4: The guide and roadmap.** In `docs/guide/getting-started.md`, Add data's GPS steps: step 5 says a line without RTK is placed on its fixes in a survey with no RTK, and handed on in one with RTK, and how **Place by** changes it; the "Files GPS cannot place" paragraph gains the lines without RTK in an RTK survey, the replacement line guessed from the grid's lines, and Import with only a hand-on. In `README.md`'s In progress, M17d's entry becomes this work (a line that lost its RTK fix handed on to Grid, with Place by), replacing "Place by GPS".

- [ ] **Step 5: Run** the pure file, then `test_plugin_add_data_dialog.py` and `test_plugin_gps_import_dialog.py` one at a time, then core + pure, ruff and mypy.

- [ ] **Step 6: Commit**

```bash
git add packages/nsgeo-qgis/nsgeo_qgis/gps_import.py packages/nsgeo-qgis/nsgeo_qgis/ui/add_data_dialog.py packages/nsgeo-qgis/nsgeo_qgis/ui/import_dialog.py packages/nsgeo-qgis/tests/pure/test_pure_gps_import.py packages/nsgeo-qgis/tests/qgis/test_plugin_add_data_dialog.py docs/guide/getting-started.md README.md
git commit -m "feat(add-data): the hand-on guesses from the grid's lines too; guide and roadmap (#134)"
```
