### Task 1: Destagger and stretch for mag traverses in Edit lines

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/session.py`:
  - add `edit_traverses`;
  - add `traverse_key` and `traverse_row` as module functions beside it, or in `line_edit.py` if that keeps them Qt-free (preferred).
- Modify: `nsgeo_qgis/ui/edit_lines_dialog.py` (mag mode, Q2–Q4).
- Modify: `nsgeo_qgis/ui/survey_dock.py` (the menus per the Copy).
- Modify: `docs/guide/getting-started.md` (Step 10: typing a destagger and stretch for a mag grid; that Measure on mag is not built yet).
- Test:
  - `packages/nsgeo-qgis/tests/qgis/test_plugin_edit_lines_mag.py` (new);
  - `tests/qgis/test_plugin_survey_dock.py`;
  - `packages/nsgeo-core/tests/test_mag_real_files.py`.

**Interfaces:**
- Consumes (Plan A):
  - `MagFile` (`scales`, `shifts`, `traverses(grid)`, `setup.readings_per_metre`, `n_readings`);
  - `SiteSession.mag_file_on`, `mag_key`, `set_mag_file`, `mag_changed`;
  - `LineEdit`, `EditOutcome`, `Skipped`, `REMOVED`, `CHANGED_ELSEWHERE`, `same_placement` (`line_edit.py`).
- Produces:

```python
# nsgeo_qgis/line_edit.py (Qt-free)
def traverse_key(mag_key: str, row: int) -> str: ...      # f"{mag_key}#{row + 1}"
def traverse_row(key: str) -> int: ...                    # inverse; ValueError for a key that is not a traverse key

# nsgeo_qgis/session.py
def edit_traverses(self, grid_id: str, edits: Sequence[LineEdit]) -> EditOutcome: ...
    # KeyError for an unknown grid; each edit's placed() scale and travel_shift go into the
    # file's scales/shifts at traverse_row(edit.key); one set_mag_file swap when anything
    # changed; Skipped(REMOVED) when the grid holds no file or a different one (key prefix
    # differs), Skipped(CHANGED_ELSEWHERE) when edit.seen differs from the traverse now
```

- [ ] **Step 1: Write the failing tests.**
  - `test_plugin_edit_lines_mag.py`, on `mag_site`, opening `EditLinesDialog(session, "M1")`:
    - `test_a_mag_grid_lists_its_traverses`:
      - 8 rows labelled `traverse 1` to `traverse 8`;
      - the title is `"Edit lines · M1 · magnetometer"`;
      - Traces 32 and Length `4.00` for each row (the dialog's `traces / per_metre`, 32 readings at 8 per metre);
      - the Grid column reads `M1` and is not editable.
    - `test_only_scale_and_destagger_can_be_edited_on_mag`:
      - the start, offset, Flip, Move, ↑/↓, Fit and Measure controls are hidden;
      - typing in Offset, Start or Dir changes nothing.
    - `test_a_typed_destagger_and_scale_reach_the_file`:
      - set Destagger 0.25 on rows 1–2 and type Scale 0.98 on row 3, then press OK;
      - `session.mag_file_on("M1").shifts == (0.25, 0.25, 0, 0, 0, 0, 0, 0)` and `.scales[2] == 0.98`;
      - `mag_changed` is emitted once and the site is dirty.
    - `test_ok_with_nothing_changed_writes_nothing`: the same file object stays on the grid, and the site is not dirty.
    - `test_a_file_replaced_while_editing_skips_its_traverses`:
      - replace M1's file through `set_mag_file`, then type and press OK;
      - the outcome has `skipped` with `CHANGED_ELSEWHERE` or `REMOVED`;
      - nothing raises and the new file is unchanged.
    - `test_gpr_edit_lines_is_unchanged`: G1's dialog still shows Measure, Fit and the Grid combo. Run the existing `test_plugin_edit_lines_dialog.py` unchanged as the full check.
  - `test_plugin_survey_dock.py`:
    - `test_a_mag_grid_and_its_file_offer_edit_lines`: the menus match the Copy, and choosing it emits `edit_lines_requested("M1", [])`.
    - Edit lines… is disabled on the empty M2.
  - `test_mag_real_files.py`:
    - `test_a_quarter_metre_destagger_lines_up_real_neighbours` (Q5).
    - For example1 under `MagSetup()` on a 30 × 30 m grid:
      - take every pair of neighbouring traverses' placed along positions;
      - interpolate both onto a common 0.0625 m axis (`np.interp`);
      - find the lag in ±1 m that maximises their correlation;
      - take the median |lag| over pairs.
    - Assertions:
      - with all shifts 0, the median |lag| is ≥ 0.375 m;
      - with all shifts set to +0.25 or to −0.25, the smaller of the two medians is ≤ 0.125 m.
    - Report which sign won in the task report. A failure is reported, never loosened.
- [ ] **Step 2: Run the new files and watch them fail.**
- [ ] **Step 3: Implement** `traverse_key`/`traverse_row`, then `edit_traverses`, then the dialog's mag mode, then the Survey menus, then the guide.
- [ ] **Step 4: Run** the new and touched QGIS files plus `test_plugin_edit_lines_dialog.py` unchanged, the core + pure tier, lint and types. All green; the real-data test ran.
- [ ] **Step 5: Commit and push.** `feat(mag): type a destagger and stretch for mag traverses in Edit lines (M19a)`.

---

