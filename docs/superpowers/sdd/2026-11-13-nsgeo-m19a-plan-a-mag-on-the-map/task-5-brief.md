### Task 5: Import mag… (plugin)

**Files:**
- Create: `packages/nsgeo-qgis/nsgeo_qgis/ui/mag_import_dialog.py`
- Modify: `nsgeo_qgis/plugin.py`:
  - the `Import mag…` toolbar action, enabled like `Import DZT…`;
  - `_import_mag_from_toolbar`;
  - `open_mag_import_dialog(grid_id: str | None)`, which is modeless and single-instance, like `open_import_dialog`;
  - wiring for `SurveyDock.mag_import_requested`;
  - wiring for `MagImportDialog.new_grid_requested`, which calls `open_grid_dialog(None, instrument="mag")`;
  - the per-file summary messages after an import.
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_mag_import_dialog.py` (new)

**Interfaces:**
- Consumes:
  - from Task 4: `SiteSession.mag_grids`, `mag_file_on`, `set_mag_file`, `mag_setup`, `remember_mag_setup`, `mag_key`, `mag_changed` and `grids_changed`;
  - from Tasks 1–2: `MagFile.open`, `fit_problems`, `missing_summary` and `MagSetup`.
- Produces:

```python
class MagImportDialog(QDialog):
    new_grid_requested = pyqtSignal()
    imported = pyqtSignal(list)                       # [(key, grid_id, summary)] after a successful import
    def __init__(self, session: SiteSession, grid_id: str | None = None, parent: QWidget | None = None): ...
    def add_files(self, paths: list[Path]) -> None: ...     # unreadable files go to the status line, not the table
    def setup(self) -> MagSetup: ...                        # from the form; ValueError carries MagSetup's message
    def set_setup(self, setup: MagSetup) -> None: ...
    def retarget(self, grid_id: str | None) -> None: ...
    def row_grid(self, row: int) -> str | None: ...
    def set_row_grid(self, row: int, grid_id: str | None) -> None: ...
```

**Behaviour:**
- **Start.** The form starts from `session.mag_setup()`, or `MagSetup()`.
- **Live updates.** The Missing and Fits columns update when the setup or a row's grid changes.
- **Grid combos.** On `grids_changed` they refill, keeping each choice, and any row without a grid takes the next free one (P16).
- **`accept()`, in order:**
  1. Is it the same site? (`ImportDialog`'s check.)
  2. Is the setup valid?
  3. Does every row have a grid?
  4. Is no grid chosen twice?
  5. The fit prompt, only when something does not fit.
  6. The replace prompt, only when a chosen grid already holds a file.
  7. `remember_mag_setup`.
  8. `set_mag_file(MagFile.open(...))` for each row.
  9. Emit `imported`, then close.
- **A No** at either prompt leaves the dialog open and changes nothing.
- **After import,** the plugin posts each file's summary, then shows the Mag panel on the first imported grid (Task 6 connects this; Task 5 emits `imported`).

- [ ] **Step 1: Write the failing tests.** All of them run on `mag_site` with synthetic files:
  - `test_importing_a_file_puts_it_on_its_grid_with_the_setup`.
  - `test_the_setup_is_remembered_for_the_next_import`: a new dialog's `setup()` equals the last one.
  - `test_each_row_takes_the_next_empty_mag_grid`.
  - `test_a_file_that_does_not_fit_asks_before_importing`. Use a 60 × 240 file on 4 × 4 m `M2`, with `answer_modal`:
    - No leaves nothing added;
    - Yes adds the file, and nothing is cropped (`n_readings == 240`).
  - `test_importing_onto_a_grid_with_a_file_asks_then_replaces`: the prompt text is exact.
  - `test_two_files_on_one_grid_are_refused`: the status copy is exact.
  - `test_a_bad_setup_is_reported_and_nothing_changes`: a separation of 0.7.
  - `test_an_unreadable_file_is_named_and_not_added`: a ragged file.
  - `test_import_after_the_site_was_replaced_adds_nothing`.
  - `test_the_summary_says_how_many_readings_are_missing_and_where`: `missing=((2, 3, 6),)` gives the message `"m3.dat: 6 readings are missing data, on traverse 3."`.
  - `test_new_mag_grid_opens_the_grid_dialog_as_magnetometer`, at plugin level: the grid dialog's instrument combo reads Magnetometer.
- [ ] **Step 2: Run the file and watch the tests fail.**
- [ ] **Step 3: Implement** the dialog, then the plugin wiring.
- [ ] **Step 4: Run the touched QGIS test files, the core + pure tier, lint and types.** All green.
- [ ] **Step 5: Commit and push.** `feat(mag): Import mag… with a remembered setup, a fit check and a missing-data summary (M19a)`.

---

