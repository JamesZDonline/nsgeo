"""Edit lines' Apply keeps the table open and Cancel puts back what it applied (#299, spec §4.8)."""

from __future__ import annotations

import pytest
from nsgeo.geometry.placement import GridPlacement
from nsgeo.model.survey import Line
from nsgeo_qgis.edit_lines_panel import CANCEL_NOTE
from nsgeo_qgis.line_edit import CHANGED_ELSEWHERE, LineEdit
from nsgeo_qgis.ui.edit_lines_dialog import COL_LABEL, EditLinesDialog
from plugin_testing import synthetic_dzt
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtTest import QTest
from test_plugin_edit_lines_dialog import Spy, _changed, _site


@pytest.fixture
def table(qgis_app, tmp_path):
    session = _site(tmp_path)
    dialog = EditLinesDialog(session, "Grid5")
    dialog.show()
    yield session, dialog
    dialog.hide()
    dialog.deleteLater()


def _placements(session, keys):
    return {k: session.line_for_key(k).placement for k in keys}


def test_apply_writes_and_the_dialog_stays_open(table):
    session, dialog = table
    keys = dialog.keys()
    dialog.select_keys(keys[:2])
    dialog.set_scale(0.97)
    assert dialog.apply_button.isEnabled()
    dialog.apply()
    assert [session.line_for_key(k).placement.scale for k in keys[:3]] == [0.97, 0.97, 1.0]
    assert dialog.isVisible()
    assert not any(any(_changed(dialog, c)) for c in range(dialog.table.columnCount()))
    assert not dialog.apply_button.isEnabled()
    assert dialog.status.text().startswith("Applied: changed 2 line(s).")
    assert dialog.status.text().endswith(CANCEL_NOTE)


def test_apply_is_enabled_by_a_typed_box_value_and_writes_it(table):
    session, dialog = table
    keys = dialog.keys()
    dialog.select_keys(keys[:1])
    assert not dialog.apply_button.isEnabled()
    dialog.destagger_box.selectAll()
    QTest.keyClicks(dialog.destagger_box, "0.2")
    assert dialog.apply_button.isEnabled()
    dialog.apply()
    assert session.line_for_key(keys[0]).placement.travel_shift == 0.2
    assert not dialog.apply_button.isEnabled()


def test_a_refused_box_value_writes_nothing_on_apply(table):
    session, dialog = table
    keys = dialog.keys()
    dialog.select_keys(keys[:1])
    dialog.set_destagger(0.3)
    QTest.keyClicks(dialog.scale_box, "abc")
    dialog.apply()
    assert session.line_for_key(keys[0]).placement.travel_shift == 0.0
    assert dialog.status.text() and not dialog.status.text().startswith("Applied")


def _change_everything(dialog):
    keys = dialog.keys()
    dialog.select_keys([keys[0]])
    dialog.flip()
    dialog.select_keys([keys[1]])
    dialog.move_to("B")
    dialog.select_keys([keys[2]])
    dialog.fit_to_edges()
    dialog.select_keys([keys[3]])
    dialog.shift_offset(0.5)
    dialog.select_keys([keys[4]])
    dialog.set_destagger(0.2)
    dialog.table.item(5, COL_LABEL).setText("renamed")
    dialog.select_keys([keys[2]])
    dialog.move_selected(1)
    return keys


def test_cancel_after_apply_puts_every_line_back(table):
    session, dialog = table
    keys = dialog.keys()
    before = _placements(session, keys)
    order = session.keys_on_grid("Grid5")
    _change_everything(dialog)
    dialog.apply()
    assert _placements(session, keys) != before
    assert session.keys_on_grid("Grid5") != order
    changed = Spy(session.lines_changed)
    dialog.reject()
    assert _placements(session, keys) == before
    assert session.keys_on_grid("Grid5") == order
    assert dialog.put_back_outcome.changed
    assert len(changed.calls) == 1


def test_cancel_puts_back_a_label_the_line_never_had(table, tmp_path):
    session, _ = table
    path = synthetic_dzt(tmp_path / "raw", "FILE__077.DZT", n_traces=60)
    session.add_lines([Line.open(path, GridPlacement("Grid5", "y", 7.0, 0.0, 1, None))])
    dialog = EditLinesDialog(session, "Grid5")
    key = dialog.keys()[-1]
    assert session.line_for_key(key).placement.label is None
    dialog.table.item(6, COL_LABEL).setText("named")
    dialog.apply()
    assert session.line_for_key(key).placement.label == "named"
    dialog.reject()
    assert session.line_for_key(key).placement.label is None
    dialog.deleteLater()


def test_cancel_puts_back_the_grids_remembered_slice_lines(table):
    session, dialog = table
    keys = dialog.keys()
    session.remember_slice_source("Grid5", preset="p", lines=tuple(keys[:3]))
    dialog2 = EditLinesDialog(session, "Grid5")
    dialog2.select_keys([keys[0]])
    dialog2.move_to("B")
    dialog2.apply()
    assert session.site.slice_sources["Grid5"]["lines"] == [keys[1], keys[2]]
    dialog2.reject()
    assert session.site.slice_sources["Grid5"]["lines"] == list(keys[:3])
    assert session.keys_on_grid("Grid5") == keys
    dialog2.deleteLater()


def test_a_line_changed_elsewhere_after_apply_is_left_and_named(table):
    session, dialog = table
    keys = dialog.keys()
    dialog.select_keys([keys[0]])
    dialog.set_destagger(0.3)
    dialog.apply()
    now = session.line_for_key(keys[0]).placement
    session.edit_lines([LineEdit(keys[0], seen=now, travel_shift=0.7)], grid_id="Grid5")
    dialog.reject()
    assert session.line_for_key(keys[0]).placement.travel_shift == 0.7
    assert dialog.put_back_outcome.skipped[0].reason == CHANGED_ELSEWHERE


def test_apply_rereads_rows_changed_elsewhere(table):
    session, dialog = table
    keys = dialog.keys()
    dialog.select_keys([keys[0]])
    dialog.set_destagger(0.3)
    now = session.line_for_key(keys[2]).placement
    session.edit_lines([LineEdit(keys[2], seen=now, travel_shift=0.5)], grid_id="Grid5")
    dialog.apply()
    assert dialog.edit_for(keys[2]).seen.travel_shift == 0.5
    assert dialog.edit_for(keys[2]) == LineEdit(keys[2], seen=dialog.edit_for(keys[2]).seen)
    assert not _changed(dialog, 5)[2]


def test_a_skipped_edit_is_dropped_after_apply_and_named(table):
    session, dialog = table
    keys = dialog.keys()
    dialog.select_keys([keys[0], keys[1]])
    dialog.set_destagger(0.3)
    now = session.line_for_key(keys[1]).placement
    session.edit_lines([LineEdit(keys[1], seen=now, travel_shift=0.9)], grid_id="Grid5")
    dialog.apply()
    assert session.line_for_key(keys[0]).placement.travel_shift == 0.3
    assert session.line_for_key(keys[1]).placement.travel_shift == 0.9
    assert CHANGED_ELSEWHERE in dialog.status.text()
    assert dialog.edit_for(keys[1]).travel_shift is None
    assert not dialog.apply_button.isEnabled()


def test_a_removed_line_leaves_the_table_on_apply_and_cancel_still_puts_back_the_rest(table):
    session, dialog = table
    keys = dialog.keys()
    before = _placements(session, keys)
    dialog.select_keys(keys[:2])
    dialog.set_destagger(0.3)
    dialog.apply()
    session.remove_line(keys[1])
    dialog.select_keys([keys[2]])
    dialog.set_destagger(0.4)
    dialog.apply()
    assert keys[1] not in set(dialog.keys()) and dialog.table.rowCount() == 5
    assert "line 2 was removed from the site, so it left the table." in dialog.status.text()
    assert dialog.status.text().endswith(CANCEL_NOTE)
    dialog.reject()
    assert dialog.put_back_outcome is not None
    for k in (keys[0], keys[2]):
        assert session.line_for_key(k).placement == before[k]


def test_ok_after_apply_reports_everything_since_open(table):
    session, dialog = table
    keys = dialog.keys()
    dialog.select_keys([keys[0], keys[1]])
    dialog.set_destagger(0.3)
    dialog.apply()
    dialog.select_keys([keys[1], keys[3]])
    dialog.set_scale(0.98)
    dialog.accept()
    assert dialog.outcome.changed == (keys[0], keys[1], keys[3])
    assert dialog.result() == dialog.DialogCode.Accepted
    assert dialog.put_back_outcome is None


def test_ok_with_nothing_pending_and_nothing_applied_writes_nothing(table):
    session, dialog = table
    session.save()
    dialog.accept()
    assert dialog.outcome.changed == () and not dialog.outcome.reordered
    assert not session.dirty


def test_cancel_without_apply_changes_nothing(table):
    session, dialog = table
    keys = dialog.keys()
    before = _placements(session, keys)
    dialog.select_keys(keys)
    dialog.set_scale(0.9)
    changed = Spy(session.lines_changed)
    dialog.reject()
    assert _placements(session, keys) == before
    assert dialog.put_back_outcome is None and not changed.calls


def test_escape_after_apply_puts_back(table):
    session, dialog = table
    keys = dialog.keys()
    before = _placements(session, keys)
    dialog.select_keys(keys[:1])
    dialog.set_destagger(0.3)
    dialog.apply()
    QTest.keyClick(dialog.table, Qt.Key.Key_Escape)
    assert _placements(session, keys) == before
    assert dialog.put_back_outcome.changed == (keys[0],)
    assert not dialog.isVisible()


def test_close_keeping_keeps_what_was_applied(table):
    session, dialog = table
    keys = dialog.keys()
    dialog.select_keys(keys[:1])
    dialog.set_destagger(0.3)
    dialog.apply()
    dialog.close_keeping()
    assert session.line_for_key(keys[0]).placement.travel_shift == 0.3
    assert dialog.put_back_outcome is None and not dialog.isVisible()


def test_cancel_after_the_site_closed_just_closes(table):
    session, dialog = table
    dialog.select_keys(dialog.keys()[:1])
    dialog.set_destagger(0.3)
    dialog.apply()
    session.close_site()
    dialog.reject()
    assert dialog.put_back_outcome is None and not dialog.isVisible()


def test_a_box_typed_after_apply_is_not_written_by_cancel(table):
    session, dialog = table
    keys = dialog.keys()
    before = _placements(session, keys)
    dialog.select_keys(keys[:2])
    dialog.set_scale(0.97)
    dialog.apply()
    dialog.destagger_box.setFocus()
    dialog.destagger_box.selectAll()
    QTest.keyClicks(dialog.destagger_box, "0.4")
    dialog.reject()
    assert _placements(session, keys) == before


def test_cancel_after_apply_on_a_mag_grid_puts_the_traverses_back(mag_site):
    session, root = mag_site
    before = session.mag_file_on("M1")
    dlg = EditLinesDialog(session, "M1")
    dlg.select_keys(dlg.keys()[:2])
    dlg.set_scale(1.1)
    dlg.set_destagger(0.2)
    dlg.apply()
    now = session.mag_file_on("M1")
    assert now.scales[0] == 1.1 and now.shifts[1] == 0.2
    dlg.reject()
    back = session.mag_file_on("M1")
    assert back.scales == before.scales and back.shifts == before.shifts
    assert dlg.put_back_outcome.changed
    dlg.deleteLater()
