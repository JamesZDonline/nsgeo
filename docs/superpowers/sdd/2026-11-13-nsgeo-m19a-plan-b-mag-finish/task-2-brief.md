### Task 2: Change setup…

**Files:**
- Create: `packages/nsgeo-qgis/nsgeo_qgis/ui/mag_setup_form.py` (`MagSetupForm`, moved from `MagImportDialog`, Q7).
- Create: `nsgeo_qgis/ui/mag_setup_dialog.py` (`MagSetupDialog`).
- Modify:
  - `nsgeo_qgis/ui/mag_import_dialog.py` (use the form);
  - `nsgeo_qgis/session.py` (`change_mag_setup`);
  - `nsgeo_qgis/ui/mag_dock.py` (the Change setup… button, the `setup_requested(str)` signal);
  - `nsgeo_qgis/ui/survey_dock.py` (file row menu `Change setup…`, the `mag_setup_requested(str)` signal);
  - `nsgeo_qgis/plugin.py` (`open_mag_setup_dialog`, both signals);
  - `docs/guide/getting-started.md` (Step 10: changing a file's setup, and the every-file checkbox).
- Test:
  - `tests/qgis/test_plugin_mag_setup_dialog.py` (new);
  - `tests/qgis/test_plugin_mag_import_dialog.py` (moved widget paths only);
  - `tests/qgis/test_plugin_mag_dock.py`;
  - `tests/qgis/test_plugin_survey_dock.py`.

**Interfaces:**
- Consumes: `MagSetup`, `fit_problems`, `missing_summary`, `mark_missing`, `MagFile` (Plan A); `MagSetupPicture` (Plan A Task 5).
- Produces:

```python
# nsgeo_qgis/ui/mag_setup_form.py
class MagSetupForm(QGroupBox):
    changed = pyqtSignal()
    def __init__(self, title: str, parent: QWidget | None = None): ...
    def setup(self) -> MagSetup: ...                  # ValueError carries MagSetup's message
    def set_setup(self, setup: MagSetup) -> None: ... # emits nothing
    picture: MagSetupPicture

# nsgeo_qgis/session.py
def change_mag_setup(self, grid_id: str, setup: MagSetup, *, every_file: bool = False) -> list[str]: ...
    # the grid ids whose file changed; each file is dataclasses.replace(mag, setup=setup)
    # (scales and shifts kept); every_file also remember_mag_setup(setup); one mag_changed,
    # dirty, only when something changed; KeyError for a grid with no file

# nsgeo_qgis/ui/mag_setup_dialog.py
class MagSetupDialog(QDialog):
    def __init__(self, session: SiteSession, grid_id: str, parent: QWidget | None = None): ...
    changed_grids: list[str]   # filled on a successful Apply

# nsgeo_qgis/plugin.py
def open_mag_setup_dialog(self, grid_id: str) -> None: ...   # guarded; posts the Copy's message
```

- [ ] **Step 1: Write the failing tests.**
  - `test_plugin_mag_setup_dialog.py`, on `mag_site`:
    - `test_the_dialog_opens_on_the_files_setup`.
    - `test_changing_the_corner_moves_the_traverses`. Switch `far_x`: after Apply, traverse 1's offset is `4 - 0.25`.
    - `test_changing_the_setup_keeps_each_traverses_corrections` (Review Focus 2). Give M1 shifts and scales first; after Apply they are equal to before.
    - `test_a_setup_that_does_not_fit_asks_and_no_changes_nothing` (Review Focus 3). Use spacing 1.0 with `answer_modal` No: the file and site are unchanged. Yes applies it.
    - `test_every_file_changes_each_and_is_remembered`. Give M2 a file too and tick the checkbox: both setups change, each keeps its own corrections, and `session.mag_setup()` equals the new setup. Without the checkbox, `mag_setup()` is unchanged.
    - `test_apply_after_the_site_was_replaced_changes_nothing`.
    - `test_the_status_shows_missing_and_fit_live`.
  - `test_plugin_mag_dock.py`: `test_change_setup_is_offered_for_the_shown_file`. The button is enabled with M1 shown, disabled with M2 shown, and emits `setup_requested("M1")`.
  - `test_plugin_survey_dock.py`: the file row menu matches the Copy, and `Change setup…` emits `mag_setup_requested("M1")`.
  - Plugin level: `test_change_setup_from_the_mag_panel_opens_the_dialog`, using `answer_modal`/`drive_dialog` as the existing plugin tests do.
- [ ] **Step 2: Run them and watch them fail.**
- [ ] **Step 3: Implement.** Move the form first and keep the import dialog's tests green with only the widget paths changed. Then add the session method, the dialog, the signals and wiring, and the guide.
- [ ] **Step 4: Run** the touched QGIS files, the pure tier (orphan signals), lint and types. All green.
- [ ] **Step 5: Commit and push.** `feat(mag): change a mag file's setup after import, one file or every file (M19a)`.

---

