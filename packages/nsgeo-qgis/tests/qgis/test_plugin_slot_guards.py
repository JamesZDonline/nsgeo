"""#15: every plugin.py slot that does real work reports a failure through
`message()` instead of letting it escape (the module docstring's policy).

Each test makes the slot's work raise, then fires the slot through the signal
or action the plugin connects it to. An exception that escapes a slot reaches
`sys.excepthook`, which the autouse `_no_swallowed_slot_exceptions` fixture
turns into a failure; so a test here fails both when the exception escapes
and when the failure is not reported on the message bar's log.
"""

from __future__ import annotations

from typing import Any

import pytest
from nsgeo.geometry.grid import Grid
from qgis.core import QgsCoordinateReferenceSystem
from qgis.PyQt.QtCore import QEvent, pyqtSignal
from qgis.PyQt.QtWidgets import QApplication, QDialog, QMessageBox

KABOOM = "kaboom"


def _boom(*_a: Any, **_k: Any) -> Any:
    raise RuntimeError(KABOOM)


@pytest.fixture
def plugin(fake_iface, tmp_path, answer_modal):
    import nsgeo_qgis

    p = nsgeo_qgis.classFactory(fake_iface)
    p.initGui()
    p.session.new_site(tmp_path)
    yield p
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
    p.unload()


def _reported(message_log: list[str]) -> bool:
    return any(KABOOM in m for m in message_log)


@pytest.mark.parametrize("trigger", ["toolbar", "survey_add", "survey_edit"])
def test_opening_the_grid_dialog_reports_a_failure(plugin, monkeypatch, message_log, trigger):
    import nsgeo_qgis.plugin_parts.grid_dialog_flow as grid_dialog_flow_module

    plugin.session.add_grid(Grid("A", (0.0, 0.0), 0.0, 10.0, 10.0, "EPSG:32616", 0.5))
    monkeypatch.setattr(grid_dialog_flow_module, "GridDialog", _boom)
    if trigger == "toolbar":
        plugin.act_add_grid.trigger()
    elif trigger == "survey_add":
        plugin.survey_dock.add_grid_requested.emit()
    else:
        plugin.survey_dock.edit_grid_requested.emit("A")
    assert _reported(message_log)
    assert plugin.grid_dialog_flow.grid_dialog is None


def test_the_grid_dialogs_ok_reports_an_unexpected_failure(plugin, monkeypatch, message_log):
    plugin.grid_dialog_flow.open_grid_dialog(None)
    dialog = plugin.grid_dialog_flow.grid_dialog
    dialog.id_edit.setText("A")
    dialog.crs_widget.setCrs(QgsCoordinateReferenceSystem("EPSG:32616"))
    monkeypatch.setattr(dialog, "result_grid", _boom)
    dialog.accept()
    assert _reported(message_log)
    assert plugin.grid_dialog_flow.grid_dialog is None  # the dialog's own clean-up still ran


def test_a_grid_dialog_destroyed_outside_finished_reports_a_failing_overlay(
    plugin, monkeypatch, message_log
):
    plugin.grid_dialog_flow.open_grid_dialog(None)
    dialog = plugin.grid_dialog_flow.grid_dialog
    assert dialog.overlay is not None
    monkeypatch.setattr(dialog.overlay, "dispose", _boom)
    dialog.setParent(None)
    dialog.deleteLater()
    # Flush only this dialog's DeferredDelete (see test_plugin_grid_dialog.py's
    # test_open_grid_dialog_recovers_from_a_dialog_destroyed_outside_finished).
    QApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)
    assert _reported(message_log)
    assert plugin.grid_dialog_flow.grid_dialog is None


def test_the_add_data_dialogs_close_reports_an_unexpected_failure(plugin, monkeypatch, message_log):
    plugin.add_data_flow.open_add_data_dialog()
    dialog = plugin.add_data_flow.add_data_dialog
    monkeypatch.setattr(dialog, "dispose_overlay", _boom)
    dialog.reject()
    assert _reported(message_log)
    assert plugin.add_data_flow.add_data_dialog is None


def test_the_add_data_dialog_destroyed_outside_finished_reports_a_failing_overlay(
    plugin, monkeypatch, message_log
):
    plugin.add_data_flow.open_add_data_dialog()
    dialog = plugin.add_data_flow.add_data_dialog
    assert dialog.overlay is not None
    monkeypatch.setattr(dialog.overlay, "dispose", _boom)
    dialog.setParent(None)
    dialog.deleteLater()
    QApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)
    assert _reported(message_log)
    assert plugin.add_data_flow.add_data_dialog is None


def test_edit_lines_ok_reports_an_unexpected_failure(plugin, message_log):
    plugin.session.add_grid(Grid("A", (0.0, 0.0), 0.0, 10.0, 10.0, "EPSG:32616", 0.5))
    plugin.line_edits_flow.open_edit_lines_dialog("A")
    dialog = plugin.line_edits_flow.edit_lines_dialogs["A"]

    class Outcome:
        skipped = False
        message = staticmethod(_boom)

    dialog.outcome = Outcome()
    dialog.done(QDialog.DialogCode.Accepted)
    assert _reported(message_log)
    assert "A" not in plugin.line_edits_flow.edit_lines_dialogs


class _VelocityDialogStub(QDialog):
    """Enough of a VelocityDialog for `_run_velocity_dialog`: shown, it lights
    a saved fit, as a click on a fit row does while it is open, and is
    cancelled."""

    fit_highlighted = pyqtSignal(object)

    def highlighted_ref(self) -> None:
        return None

    def show(self) -> None:
        self.fit_highlighted.emit(("FILE__001", "fit 1"))
        self.reject()


def test_lighting_a_fit_from_the_velocity_dialog_reports_a_failure(
    plugin, monkeypatch, message_log
):
    def highlight(key: str, _name: Any) -> None:
        if key:  # the clear on open and close still works
            _boom()

    monkeypatch.setattr(plugin.profile_dock, "highlight_saved_fit", highlight)
    stub = _VelocityDialogStub()
    plugin.velocity_flow._run_velocity_dialog(stub, lambda: None)
    assert _reported(message_log)


def test_about_reports_a_failure(plugin, monkeypatch, message_log):
    import nsgeo_qgis.plugin as plugin_module

    monkeypatch.setattr(plugin_module, "plugin_version", _boom)
    about = next(a for a in plugin.menu_actions if a.text() == "About nsgeo")
    about.trigger()
    assert _reported(message_log)


def test_the_grid_dialogs_clean_up_reports_a_failure_and_still_lets_go(
    plugin, monkeypatch, message_log
):
    plugin.grid_dialog_flow.open_grid_dialog(None)
    dialog = plugin.grid_dialog_flow.grid_dialog
    monkeypatch.setattr(plugin.map_instruction, "pop_pick_message", _boom)
    dialog.reject()
    assert _reported(message_log)
    assert plugin.grid_dialog_flow.grid_dialog is None  # a later Add grid is not wedged on it


def test_deleting_a_pick_from_the_profile_reports_a_failure(plugin, monkeypatch, message_log):
    monkeypatch.setattr(plugin.session.picks, "delete_pick", _boom)
    plugin.profile_dock.pick_delete_requested.emit("raw/FILE__001.DZT", 2**31 + 7)
    assert _reported(message_log)


def test_undoing_a_pick_from_the_profile_reports_a_failure(plugin, monkeypatch, message_log):
    monkeypatch.setattr(plugin.session.picks, "undo_pick", _boom)
    plugin.profile_dock.pick_undo_requested.emit()
    assert _reported(message_log)
