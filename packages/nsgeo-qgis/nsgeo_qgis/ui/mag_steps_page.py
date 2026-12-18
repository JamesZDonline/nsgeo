"""The Processing panel's page for a magnetometer grid (M19b).

A mag grid's steps are an ordinary stack (Zero the grid, Destripe, Despike):
added, removed, reordered, repeated. The page keeps nothing of its own but the
selected row; every row, note and value is read from the session, and every
change goes through the session's `*_mag_step*` methods. The stack the session
hands out is shared and live, so it is only read here.
"""

from __future__ import annotations

from html import escape
from typing import Any

from nsgeo.processing import StepRefused, grouped_steps, step_title
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from nsgeo_qgis.log import log as _log
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.param_form import ParamForm
from nsgeo_qgis.ui.step_list import (
    ViewButton,
    confirm_overwrite,
    dest_index,
    mark_row,
    menu_heading,
    move_selected,
    refusal_note,
)
from nsgeo_qgis.ui.warnings_panel import REFUSAL, Entry, WarningsPanel

NO_FILE_TEXT = "Grid {id} has no magnetometer file yet."
LABEL_TEXT = "Mag grid {id} · {file}"
REFUSAL_TEXT = (
    "{title} (step {n}) can't run on this grid: {reason} The map won't update until this is fixed."
)
NO_OTHER_TIP = "No other magnetometer grid holds a file."
DIFFERENCE_TIP = "Show on the Mag map what the selected step removed instead of the result"
VIEW_OFF_TIP = "Other views of the map: Difference."
VIEW_ON_TIP = "View: Difference is on."


class MagStepsPage(QWidget):
    #: The selected row while Difference is on, -1 when it goes off.
    difference_toggled = pyqtSignal(int)

    def __init__(self, session: SiteSession, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = session
        self._updating = 0
        #: (grid id, row, step name) the form shows, and the params it was last
        #: given or committed: a rebuild that finds both unchanged is an echo of
        #: the form's own commit and must not tear the editors down.
        self._shown: tuple[str, int, str] | None = None
        self._shown_params: dict[str, Any] | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        self.label = QLabel("")
        self.label.setTextFormat(Qt.TextFormat.RichText)
        self.label.setWordWrap(True)
        self.label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        layout.addWidget(self.label)

        row = QHBoxLayout()
        self.add_button = QToolButton()
        self.add_button.setText("Add step")
        self.add_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.add_menu = QMenu(self.add_button)
        for group, names in grouped_steps("mag"):
            if self.add_menu.actions():
                self.add_menu.addSeparator()
            self.add_menu.addAction(menu_heading(group, self.add_menu))
            for name in names:
                action = self.add_menu.addAction(
                    step_title(name), lambda checked=False, n=name: self.add_step(n)
                )
                action.setData(name)
        self.add_button.setMenu(self.add_menu)
        self.remove_button = QPushButton("Remove")
        self.up_button = QPushButton("↑")
        self.down_button = QPushButton("↓")
        for w in (self.add_button, self.remove_button, self.up_button, self.down_button):
            row.addWidget(w)
        # Under View, as on a line's page (#34), even with one item: the owner's
        # call on #306.
        self.view_button = ViewButton()
        self.view_button.setText("View")
        self.view_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.view_button.setCheckable(True)
        self.view_menu = QMenu(self.view_button)
        self.view_menu.setToolTipsVisible(True)
        self.diff_action = self.view_menu.addAction("Difference")
        self.diff_action.setCheckable(True)
        self.diff_action.setToolTip(DIFFERENCE_TIP)
        self.view_button.setMenu(self.view_menu)
        row.addWidget(self.view_button)
        row.addStretch(1)
        layout.addLayout(row)

        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        layout.addWidget(self.list)
        self.warnings = WarningsPanel(self)
        layout.addWidget(self.warnings)
        self.form = ParamForm(self)
        layout.addWidget(self.form)

        bottom = QHBoxLayout()
        self.apply_button = QPushButton("Apply to mag grids…")
        bottom.addWidget(self.apply_button)
        self.presets_button = QToolButton()
        self.presets_button.setText("Presets")
        self.presets_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.presets_menu = QMenu(self.presets_button)
        # One persistent submenus, cleared and refilled: see ProcessingDock's own.
        self._apply_presets_menu = QMenu("Apply preset", self.presets_menu)
        self._delete_presets_menu = QMenu("Delete preset", self.presets_menu)
        self.presets_button.setMenu(self.presets_menu)
        bottom.addWidget(self.presets_button)
        bottom.addStretch(1)
        layout.addLayout(bottom)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.remove_button.clicked.connect(lambda: self.remove_selected())
        self.up_button.clicked.connect(lambda: self.move_selected(-1))
        self.down_button.clicked.connect(lambda: self.move_selected(1))
        self.apply_button.clicked.connect(lambda: self.apply_to_mag_grids())
        self.diff_action.toggled.connect(self._emit_difference)
        self.diff_action.changed.connect(self._sync_view_button)
        self.view_button.toggled.connect(lambda _on: self._sync_view_button())
        self._sync_view_button()
        self.form.committed.connect(self._on_form_committed)
        self.list.itemChanged.connect(self._on_item_changed)
        self.list.currentRowChanged.connect(self._on_current_row)
        self.list.model().rowsMoved.connect(self._on_rows_moved)
        session.mag_steps_changed.connect(self._on_steps_changed)
        session.mag_changed.connect(self._on_file_changed)
        session.presets_changed.connect(self._rebuild_presets_menu)
        session.site_opened.connect(self._rebuild_presets_menu)
        self._rebuild_presets_menu()
        self.rebuild()

    # ---- state ----------------------------------------------------------
    def grid_id(self) -> str | None:
        return self.session.mag.current_mag_grid if self.session.is_open else None

    def current_row(self) -> int:
        return self.list.currentRow()

    def _has_file(self, grid_id: str | None) -> bool:
        return grid_id is not None and self.session.mag.mag_file_on(grid_id) is not None

    def _on_steps_changed(self, grid_id: str) -> None:
        if grid_id == self.grid_id():
            self.rebuild()

    def _on_file_changed(self) -> None:
        self.rebuild()

    def rebuild(self) -> None:
        """Re-read everything from the session. Guarded: it is a slot."""
        try:
            self._rebuild()
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            _log(f"MagStepsPage.rebuild: {exc}")
            self.status.setText(f"Could not show the steps: {exc}")

    def _rebuild(self) -> None:
        grid_id = self.grid_id()
        self.status.setText("")
        keep = self.list.currentRow()
        has_file = self._has_file(grid_id)
        self._updating += 1
        try:
            self.list.clear()
            # From the saved steps, not the live stack: building that reads the
            # file, which may be gone or unreadable (#306).
            for entry in self.session.mag.mag_steps(grid_id) if grid_id is not None else []:
                name, enabled = str(entry["step"]), bool(entry.get("enabled", True))
                item = QListWidgetItem(step_title(name))
                item.setToolTip(name)
                item.setFlags(
                    Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsUserCheckable
                    | Qt.ItemFlag.ItemIsDragEnabled
                )
                item.setCheckState(Qt.CheckState.Checked if enabled else Qt.CheckState.Unchecked)
                self.list.addItem(item)
            if 0 <= keep < self.list.count():
                self.list.setCurrentRow(keep)
        finally:
            self._updating -= 1
        self.list.setEnabled(has_file)
        self._set_label(grid_id)
        self._paint_rows(grid_id)
        for w in (self.add_button, self.presets_button):
            w.setEnabled(has_file)
        self._update_buttons()
        self._show_form(self.list.currentRow())

    def _set_label(self, grid_id: str | None) -> None:
        if grid_id is None:
            self.label.setText("")
            return
        mag = self.session.mag.mag_file_on(grid_id)
        if mag is None:
            self.label.setText(escape(NO_FILE_TEXT.format(id=grid_id)))
        else:
            self.label.setText(
                "<b>" + escape(LABEL_TEXT.format(id=grid_id, file=mag.path.name)) + "</b>"
            )

    def _paint_rows(self, grid_id: str | None) -> None:
        """Each row's text (title, plus the note of what the step did while it is on and
        ran), and the refusal mark on the step that refuses, with its reason under the
        list. Guarded as a whole: `_rebuild` must still reach its form."""
        note = ""
        try:
            note = self._paint_rows_unguarded(grid_id)
        except OSError as exc:  # the file is gone or unreadable: the rows stay plain titles
            mag = self.session.mag.mag_file_on(grid_id) if grid_id is not None else None
            name = mag.path.name if mag is not None else "the file"
            self.status.setText(f"Could not read {name}: {exc.strerror or exc}")
        except Exception as exc:  # noqa: BLE001
            _log(f"MagStepsPage._paint_rows: {exc}")
        self.warnings.set_entries([Entry(REFUSAL, note)] if note else [])

    def _paint_rows_unguarded(self, grid_id: str | None) -> str:
        if grid_id is None or not self._has_file(grid_id):
            return ""
        stack = self.session.mag.mag_stack_for(grid_id)
        entries = stack.entries
        refusal: StepRefused | None = None
        notes: dict[int, str] = {}
        row = self.list.currentRow()
        diff_row = row if self.diff_action.isChecked() and 0 <= row < len(entries) else None
        try:
            last = len(entries) - 1 if diff_row is None else diff_row
            for i in range(last + 1):
                if entries[i][1]:
                    out = stack.intermediate(i)
                    if out.notes:
                        notes[i] = out.notes[-1]
        except StepRefused as exc:
            refusal = exc
        text = refusal_note(REFUSAL_TEXT, refusal) if refusal is not None else ""
        self._updating += 1
        try:
            for i in range(min(self.list.count(), len(entries))):
                step, enabled = entries[i]
                refused = refusal is not None and refusal.index == i
                label = f"{step.title} · {notes[i]}" if enabled and i in notes else step.title
                mark_row(self.list.item(i), label, step.name, refused, text)
        finally:
            self._updating -= 1
        return text

    def _update_buttons(self) -> None:
        grid_id = self.grid_id()
        has_file = self._has_file(grid_id)
        row = self.list.currentRow()
        n = self.list.count()
        self.remove_button.setEnabled(has_file and row >= 0)
        self.up_button.setEnabled(has_file and row > 0)
        self.down_button.setEnabled(has_file and 0 <= row < n - 1)
        self.diff_action.setEnabled(has_file and row >= 0)
        others = self._other_file_grids()
        self.apply_button.setEnabled(has_file and bool(others))
        self.apply_button.setToolTip("" if others else NO_OTHER_TIP)

    def _other_file_grids(self) -> list[str]:
        grid_id = self.grid_id()
        if grid_id is None:
            return []
        return [
            g.id
            for g in self.session.mag.mag_grids()
            if g.id != grid_id and self.session.mag.mag_file_on(g.id) is not None
        ]

    # ---- the View menu (#306) ---------------------------------------------
    def _sync_view_button(self) -> None:
        """The View button looks pressed while Difference is on, says so in its
        tooltip, and is greyed with it. Clicking it only opens the menu, so a
        check it takes on its own is put back. A slot: never raises."""
        try:
            on = self.diff_action.isChecked()
            button = self.view_button
            if button.isChecked() != on:
                blocked = button.blockSignals(True)
                try:
                    button.setChecked(on)
                finally:
                    button.blockSignals(blocked)
            button.setToolTip(VIEW_ON_TIP if on else VIEW_OFF_TIP)
            button.setEnabled(self.diff_action.isEnabled())
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            _log(f"MagStepsPage._sync_view_button: {exc}")

    # ---- difference ------------------------------------------------------
    def _emit_difference(self, checked: bool) -> None:
        try:
            row = self.list.currentRow()
            if checked and row < 0:
                self.diff_action.setChecked(False)
                return
            self._paint_rows(self.grid_id())
            self.difference_toggled.emit(row if checked else -1)
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            _log(f"MagStepsPage._emit_difference: {exc}")

    # ---- form ------------------------------------------------------------
    def _show_form(self, row: int) -> None:
        grid_id = self.grid_id()
        if grid_id is None or row < 0 or not self._has_file(grid_id):
            if self._shown is not None:
                self._shown, self._shown_params = None, None
                self.form.clear()
            return
        entries = self.session.mag.mag_steps(grid_id)
        if row >= len(entries):
            return
        name, params = entries[row]["step"], entries[row]["params"]
        if self._shown == (grid_id, row, name) and self._shown_params == params:
            return  # an echo of the form's own commit
        self._shown, self._shown_params = (grid_id, row, name), dict(params)
        self.form.set_step(name, params)

    def _on_form_committed(self, params: dict[str, Any]) -> None:
        try:
            grid_id = self.grid_id()
            row = self.list.currentRow()
            if grid_id is None or row < 0 or self.form.step_name is None:
                return
            saved = self.session.mag.mag_steps(grid_id)[row]
            if self._shown != (grid_id, row, saved["step"]) or saved["params"] == params:
                return
            before = self._shown_params
            # Set before the session call: its change signal echoes straight back
            # into `_show_form`, which must see these values as already on screen.
            self._shown_params = dict(params)
            try:
                self.session.mag.set_mag_step_params(grid_id, row, params)
            except ValueError as exc:
                self._shown_params = before
                self.status.setText(f"Not saved: {exc}")
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            _log(f"MagStepsPage._on_form_committed: {exc}")
            self.status.setText(f"Not saved: {exc}")

    # ---- list events -----------------------------------------------------
    def _on_item_changed(self, item: QListWidgetItem) -> None:
        if self._updating:
            return
        try:
            grid_id = self.grid_id()
            if grid_id is None:
                return
            row = self.list.row(item)
            flag = item.checkState() == Qt.CheckState.Checked
            if self.session.mag.mag_steps(grid_id)[row]["enabled"] != flag:
                self.session.mag.set_mag_step_enabled(grid_id, row, flag)
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            _log(f"MagStepsPage._on_item_changed: {exc}")
            self.status.setText(f"Could not change the step: {exc}")

    def _on_current_row(self, row: int) -> None:
        if self._updating:
            return
        try:
            self._update_buttons()
            if self.diff_action.isChecked():
                self._paint_rows(self.grid_id())
            self._show_form(row)
            if self.diff_action.isChecked():
                self._emit_difference(True)
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            _log(f"MagStepsPage._on_current_row: {exc}")

    def _on_rows_moved(self, _parent: Any, start: int, _end: int, _dest: Any, row: int) -> None:
        if self._updating:
            return
        try:
            grid_id = self.grid_id()
            if grid_id is None:
                return
            dst = dest_index(start, row)
            if dst != start:
                self.session.mag.move_mag_step(grid_id, start, dst)
                if self.diff_action.isChecked():
                    self._emit_difference(True)
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            _log(f"MagStepsPage._on_rows_moved: {exc}")
            self.status.setText(f"Could not move the step: {exc}")

    # ---- actions ---------------------------------------------------------
    def add_step(self, name: str) -> None:
        try:
            grid_id = self.grid_id()
            if grid_id is None:
                return
            self.session.mag.append_mag_step(grid_id, name)
            self.list.setCurrentRow(self.list.count() - 1)
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            _log(f"MagStepsPage.add_step: {exc}")
            self.status.setText(f"Could not add the step: {exc}")

    def remove_selected(self) -> None:
        try:
            grid_id, row = self.grid_id(), self.list.currentRow()
            if grid_id is None or row < 0:
                return
            self.session.mag.remove_mag_step(grid_id, row)
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            _log(f"MagStepsPage.remove_selected: {exc}")
            self.status.setText(f"Could not remove the step: {exc}")

    def move_selected(self, delta: int) -> None:
        try:
            grid_id = self.grid_id()
            if grid_id is not None:
                move_selected(
                    self.list,
                    delta,
                    lambda src, dst: self.session.mag.move_mag_step(grid_id, src, dst),
                )
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            _log(f"MagStepsPage.move_selected: {exc}")
            self.status.setText(f"Could not move the step: {exc}")

    def apply_to_mag_grids(self, confirm: bool = True) -> list[str]:
        try:
            grid_id = self.grid_id()
            others = self._other_file_grids()
            if grid_id is None or not others:
                return []
            if confirm:
                answer = QMessageBox.question(
                    self,
                    "Apply to mag grids",
                    f"Replace the steps on {len(others)} other magnetometer grid(s) "
                    "with this grid's steps?",
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return []
            changed = self.session.mag.apply_mag_steps_to(grid_id, others)
            # After the change signals, which clear the status line.
            self.status.setText(f"Applied to {len(changed)} magnetometer grid(s).")
            return changed
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            _log(f"MagStepsPage.apply_to_mag_grids: {exc}")
            self.status.setText(f"Could not apply the steps: {exc}")
            return []

    # ---- presets ---------------------------------------------------------
    def _rebuild_presets_menu(self) -> None:
        try:
            self.presets_menu.clear()
            self._apply_presets_menu.clear()
            self._delete_presets_menu.clear()
            self.presets_menu.addAction("Save as preset…", self._save_preset_prompt)
            names = self.session.mag.mag_preset_names() if self.session.is_open else []
            self.presets_menu.addMenu(self._apply_presets_menu)
            self.presets_menu.addMenu(self._delete_presets_menu)
            self._apply_presets_menu.setEnabled(bool(names))
            self._delete_presets_menu.setEnabled(bool(names))
            for name in names:
                self._apply_presets_menu.addAction(
                    name, lambda checked=False, n=name: self.apply_preset_named(n)
                )
                self._delete_presets_menu.addAction(
                    name, lambda checked=False, n=name: self.delete_preset_named(n)
                )
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            _log(f"MagStepsPage._rebuild_presets_menu: {exc}")

    def _save_preset_prompt(self) -> None:
        try:
            name, ok = QInputDialog.getText(self, "Save preset", "Preset name:")
            if ok and name.strip():
                self.save_preset_named(name)
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            _log(f"MagStepsPage._save_preset_prompt: {exc}")

    def save_preset_named(self, name: str, confirm: bool = True) -> None:
        try:
            grid_id = self.grid_id()
            if grid_id is None:
                return
            if confirm and not confirm_overwrite(
                self, name, self.session.mag.mag_preset_names(), "steps"
            ):
                return
            self.session.mag.save_mag_preset(name, grid_id)
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            _log(f"MagStepsPage.save_preset_named: {exc}")
            self.status.setText(f"Could not save the preset: {exc}")

    def apply_preset_named(self, name: str) -> None:
        try:
            grid_id = self.grid_id()
            if grid_id is not None:
                self.session.mag.apply_mag_preset(name, grid_id)
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            _log(f"MagStepsPage.apply_preset_named: {exc}")
            self.status.setText(f"Could not apply the preset: {exc}")

    def delete_preset_named(self, name: str) -> None:
        try:
            self.session.mag.delete_mag_preset(name)
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            _log(f"MagStepsPage.delete_preset_named: {exc}")
            self.status.setText(f"Could not delete the preset: {exc}")
