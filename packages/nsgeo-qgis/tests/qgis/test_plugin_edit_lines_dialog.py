from __future__ import annotations

import time

import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.model.survey import Line
from nsgeo_qgis.edit_lines_panel import CONTROLS, HELP
from nsgeo_qgis.line_edit import CHANGED_ELSEWHERE
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.edit_lines_dialog import (
    CHANGED,
    COL_DESTAGGER,
    COL_DIR,
    COL_GRID,
    COL_KIND,
    COL_LABEL,
    COL_LENGTH,
    COL_NOTE,
    COL_OFFSET,
    COL_SCALE,
    COL_START,
    COL_TRACES,
    TAB_COLUMNS,
    TAB_DOT,
    TAB_LINE_UP,
    TAB_PLACEMENT,
    TAB_TITLES,
    EditLinesDialog,
)
from plugin_testing import synthetic_dzt, wheel_event
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QAbstractSlider, QApplication, QMessageBox

GRID5 = Grid("Grid5", (500.0, 700.0), 0.0, 15.0, 15.0, "EPSG:32616", 0.5)
GRID_B = Grid("B", (600.0, 700.0), 0.0, 10.0, 9.0, "EPSG:32616", 0.5)
# (start, direction): rows 1 and 3 are the stale reversed lines (written when
# the grid was 1 m longer); row 5 is reversed and right.
SHAPE = [(0.0, 1), (16.0, -1), (0.0, 1), (16.0, -1), (0.0, 1), (15.0, -1)]


class Spy:
    def __init__(self, signal):
        self.calls: list = []
        signal.connect(lambda *a: self.calls.append(a))


def _lines(tmp_path, grid):
    lines = []
    for i, (start, d) in enumerate(SHAPE):
        p = synthetic_dzt(tmp_path / "raw", f"FILE__00{i + 1}.DZT", n_traces=60)
        lines.append(
            Line.open(p, GridPlacement(grid, "y", 0.25 + 0.5 * i, start, d, f"line {i + 1}"))
        )
    return lines


def _site(tmp_path):
    s = SiteSession()
    s.new_site(tmp_path)
    s.add_grid(GRID5)
    s.add_grid(GRID_B)
    s.add_lines(_lines(tmp_path, "Grid5"))
    return s


@pytest.fixture
def table(qgis_app, tmp_path):
    session = _site(tmp_path)
    dialog = EditLinesDialog(session, "Grid5")
    yield session, dialog
    dialog.hide()
    dialog.deleteLater()


def _cell(dialog, row, col):
    return dialog.table.item(row, col).text()


def _changed(dialog, col):
    return [
        dialog.table.item(r, col).background().color() == CHANGED
        for r in range(dialog.table.rowCount())
    ]


def test_snap_on_every_row_fixes_the_stale_reversed_lines_and_nothing_else(table):
    session, dialog = table
    keys = dialog.keys()
    changed = Spy(session.lines_changed)
    dialog.select_keys(keys)
    dialog.snap_to_edge()
    assert [_cell(dialog, r, COL_START) for r in range(6)] == [
        "0.00",
        "15.00",
        "0.00",
        "15.00",
        "0.00",
        "15.00",
    ]
    assert [dialog.table.item(r, COL_START).background().color() == CHANGED for r in range(6)] == [
        False,
        True,
        False,
        True,
        False,
        False,
    ]
    assert dialog.status.text() == "2 lines changed · 0 picks will move with them"
    assert session.line_for_key(keys[1]).placement.start_along == 16.0  # nothing before OK
    dialog.accept()
    assert [session.line_for_key(k).placement.start_along for k in keys] == [
        0.0,
        15.0,
        0.0,
        15.0,
        0.0,
        15.0,
    ]
    assert set(dialog.outcome.changed) == {keys[1], keys[3]} and len(changed.calls) == 1


def test_the_table_lists_the_grids_lines_in_survey_order_with_their_placements(table):
    session, dialog = table
    assert dialog.keys() == session.keys_on_grid("Grid5")
    assert [_cell(dialog, r, COL_LABEL) for r in range(6)] == [f"line {i}" for i in range(1, 7)]
    assert [_cell(dialog, r, COL_START) for r in range(6)] == [
        "0.00",
        "16.00",
        "0.00",
        "16.00",
        "0.00",
        "15.00",
    ]
    assert [_cell(dialog, r, COL_DIR) for r in range(6)] == ["+1", "−1", "+1", "−1", "+1", "−1"]
    assert [dialog.table.cellWidget(r, COL_GRID).currentText() for r in range(6)] == ["Grid5"] * 6
    assert {_cell(dialog, r, COL_KIND) for r in range(6)} == {"tape · y"}
    assert {_cell(dialog, r, COL_TRACES) for r in range(6)} == {"60"}
    assert {_cell(dialog, r, COL_LENGTH) for r in range(6)} == {"1.00"}
    assert [_cell(dialog, r, COL_NOTE) for r in range(6)] == [
        "",
        "starts 1.00 m past the far edge",
        "",
        "starts 1.00 m past the far edge",
        "",
        "",
    ]
    assert dialog.header_label.text() == "Grid5 · 15.00 m along y × 15.00 m across · 6 lines"
    assert dialog.windowTitle() == "Edit lines · Grid5"


def test_cancel_applies_nothing(table):
    session, dialog = table
    keys = dialog.keys()
    before = [session.line_for_key(k).placement for k in keys]
    changed = Spy(session.lines_changed)
    dialog.select_keys(keys)
    dialog.snap_to_edge()
    dialog.shift_offset(1.0)
    dialog.reject()
    assert [session.line_for_key(k).placement for k in keys] == before
    assert changed.calls == []


def test_flip_sends_start_to_the_other_edge_and_back(table):
    _, dialog = table
    key = dialog.keys()[0]
    dialog.select_keys([key])
    dialog.flip()
    assert (_cell(dialog, 0, COL_DIR), _cell(dialog, 0, COL_START)) == ("−1", "15.00")
    assert _changed(dialog, COL_DIR)[0] and _changed(dialog, COL_START)[0]
    dialog.flip()
    assert (_cell(dialog, 0, COL_DIR), _cell(dialog, 0, COL_START)) == ("+1", "0.00")
    assert not any(_changed(dialog, COL_DIR)) and not any(_changed(dialog, COL_START))
    assert dialog.status.text() == ""


def test_typing_in_a_cell_edits_only_that_row(table):
    _, dialog = table
    keys = dialog.keys()
    dialog.table.item(2, COL_LABEL).setText("redone")
    dialog.table.item(2, COL_OFFSET).setText("0,40")
    # Dir first: a flip keeps the line's inset from its edge, so it would
    # recompute a Start typed before it.
    dialog.table.item(2, COL_DIR).setText("-1")
    dialog.table.item(2, COL_START).setText("0.5")
    e = dialog.edit_for(keys[2])
    assert (e.label, e.offset, e.start_along, e.direction) == ("redone", 0.4, 0.5, -1)
    assert [dialog.edit_for(k).changes(dialog.session.site.frames) for k in keys] == [
        False,
        False,
        True,
        False,
        False,
        False,
    ]
    assert _cell(dialog, 2, COL_OFFSET) == "0.40"


def test_a_cell_that_is_not_a_number_is_reverted_and_says_so(table):
    _, dialog = table
    keys = dialog.keys()
    dialog.table.item(2, COL_OFFSET).setText("abc")
    assert dialog.status.text() == "'abc' is not a number; unchanged"
    assert _cell(dialog, 2, COL_OFFSET) == "1.25"
    assert dialog.edit_for(keys[2]).offset is None
    dialog.table.item(2, COL_DIR).setText("0")
    assert dialog.status.text() == "'0' is not recognised as a direction; unchanged"
    assert dialog.edit_for(keys[2]).direction is None
    assert _cell(dialog, 2, COL_DIR) == "+1"


def test_shift_moves_each_selected_offset_by_the_amount(table):
    _, dialog = table
    dialog.select_keys(dialog.keys()[:2])
    dialog.shift_offset(0.1)
    assert [_cell(dialog, r, COL_OFFSET) for r in range(3)] == ["0.35", "0.85", "1.25"]


def test_moving_rows_to_another_grid_keeps_them_listed_until_ok(table):
    session, dialog = table
    key = dialog.keys()[5]
    dialog.select_keys([key])
    dialog.move_to("B")
    assert dialog.table.cellWidget(5, COL_GRID).currentText() == "B"
    assert _cell(dialog, 5, COL_START) == "9.00"
    assert dialog.table.rowCount() == 6 and dialog.keys()[5] == key
    dialog.accept()
    assert session.keys_on_grid("B")[-1] == key


def test_up_and_down_set_the_survey_order(table):
    session, dialog = table
    k = dialog.keys()
    dialog.select_keys([k[1], k[2]])
    dialog.move_selected(-1)
    assert dialog.keys() == [k[1], k[2], k[0], k[3], k[4], k[5]]
    assert dialog.selected_keys() == [k[1], k[2]]
    assert not dialog.up_button.isEnabled() and dialog.down_button.isEnabled()
    dialog.move_selected(-1)  # would leave the table: nothing
    assert dialog.keys() == [k[1], k[2], k[0], k[3], k[4], k[5]]
    dialog.select_keys([k[5]])
    assert not dialog.down_button.isEnabled() and dialog.up_button.isEnabled()
    dialog.accept()
    assert session.keys_on_grid("Grid5") == dialog.keys()


def test_the_status_counts_the_picks_that_will_move(qgis_app, tmp_path):
    session = _site(tmp_path)
    keys = session.keys_on_grid("Grid5")

    class Store:
        def picks_for(self, key):
            return [object(), object()] if key == keys[0] else []

    session.picks.set_pick_store(Store())
    dialog = EditLinesDialog(session, "Grid5")
    dialog.select_keys([keys[0]])
    dialog.flip()
    assert dialog.status.text() == "1 line changed · 2 picks will move with it"
    dialog.table.item(2, COL_LABEL).setText("renamed")
    assert dialog.status.text() == "2 lines changed · 2 picks will move with them"
    dialog.deleteLater()


def _visible_columns(dialog):
    return [c for c in range(dialog.table.columnCount()) if not dialog.table.isColumnHidden(c)]


def _titles(dialog):
    return [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())]


def test_it_opens_on_line_up_the_grid_with_its_columns(table):
    _, dialog = table
    assert dialog.current_tab() == TAB_LINE_UP
    assert _visible_columns(dialog) == list(TAB_COLUMNS[TAB_LINE_UP])
    assert dialog.panel.currentIndex() == dialog._pages[TAB_LINE_UP]


def test_each_tab_shows_its_columns_and_panel_and_keeps_the_selection(table):
    _, dialog = table
    keys = dialog.keys()[:3]
    dialog.select_keys(keys)
    for name in dialog.tab_names():
        dialog.show_tab(name)
        assert dialog.current_tab() == name
        assert _visible_columns(dialog) == list(TAB_COLUMNS[name])
        assert dialog.panel.currentIndex() == dialog._pages[name]
        assert dialog.selected_keys() == keys
    with pytest.raises(KeyError):
        dialog.show_tab("nope")


def test_a_grid_without_gps_lines_has_no_gps_tab(table):
    _, dialog = table
    assert dialog.tab_names() == [TAB_LINE_UP, TAB_PLACEMENT]
    assert [dialog.tabs.tabText(i) for i in range(2)] == [
        TAB_TITLES[TAB_LINE_UP],
        TAB_TITLES[TAB_PLACEMENT],
    ]
    assert TAB_TITLES[TAB_LINE_UP] == "Alignment" and TAB_DOT == " ●"


def test_a_pending_change_marks_its_tab(table):
    _, dialog = table
    dialog.select_keys(dialog.keys()[:2])
    assert _titles(dialog) == ["Alignment", "Fix placement"]
    dialog.set_scale(0.97)
    assert _titles(dialog) == ["Alignment ●", "Fix placement"]
    dialog.flip()
    assert _titles(dialog) == ["Alignment ●", "Fix placement ●"]


def test_a_label_edit_or_a_move_in_the_order_marks_placement_only(table):
    _, dialog = table
    dialog.table.item(2, COL_LABEL).setText("renamed")
    assert _titles(dialog) == ["Alignment", "Fix placement ●"]
    dialog.table.item(2, COL_LABEL).setText("line 3")
    assert _titles(dialog) == ["Alignment", "Fix placement"]
    dialog.select_keys(dialog.keys()[1:2])
    dialog.move_selected(1)
    assert _titles(dialog) == ["Alignment", "Fix placement ●"]
    dialog.move_selected(-1)
    assert _titles(dialog) == ["Alignment", "Fix placement"]


def test_selecting_lines_again_keeps_the_tab(table):
    _, dialog = table
    dialog.show_tab(TAB_PLACEMENT)
    dialog.select_keys(dialog.keys()[:2])
    dialog.select_keys(dialog.keys()[3:4])
    assert dialog.current_tab() == TAB_PLACEMENT
    assert _visible_columns(dialog) == list(TAB_COLUMNS[TAB_PLACEMENT])


def test_the_panel_follows_the_selection(table):
    _, dialog = table
    assert not dialog.panel.isEnabled()
    dialog.select_keys(dialog.keys()[:3])
    assert dialog.panel.isEnabled()
    dialog.select_keys([])
    assert not dialog.panel.isEnabled()


def test_ok_skips_a_line_changed_elsewhere_and_names_it(table):
    session, dialog = table
    keys = dialog.keys()
    dialog.select_keys([keys[2]])
    dialog.flip()
    session.edit_lines([_edit_offset(session, keys[2], 3.0)])
    dialog.accept()
    assert dialog.outcome.skipped[0].label == "line 3"
    assert session.line_for_key(keys[2]).placement.offset == 3.0
    assert session.line_for_key(keys[2]).placement.direction == 1


def _edit_offset(session, key, offset):
    from nsgeo_qgis.line_edit import LineEdit

    return LineEdit(key, seen=session.line_for_key(key).placement, offset=offset)


def test_a_concurrent_length_edit_is_not_undone_by_ok(table):
    import dataclasses

    session, dialog = table
    k = dialog.keys()
    dialog.select_keys([k[0]])
    dialog.flip()
    session.replace_grid(dataclasses.replace(GRID5, size_y=14.0))
    dialog.accept()
    starts = [session.line_for_key(key).placement.start_along for key in k]
    assert starts[0] == 14.0 and starts[1] == 15.0 and starts[3] == 15.0 and starts[5] == 14.0


def test_the_dialog_survives_its_grid_being_removed(table):
    session, dialog = table
    dialog.select_keys(dialog.keys())
    session.remove_grid("Grid5", with_lines=True)
    dialog.flip()
    dialog.snap_to_edge()
    dialog.accept()
    assert dialog.status.text() == "grid 'Grid5' no longer exists; nothing was changed"
    assert dialog.result() != dialog.DialogCode.Accepted


def test_a_site_closed_under_the_dialog_changes_nothing(table):
    session, dialog = table
    dialog.select_keys(dialog.keys())
    session.close_site()
    dialog.flip()
    assert dialog.status.text() == "no site is open"
    dialog.accept()
    assert dialog.status.text() == "no site is open; nothing was changed"
    assert dialog.outcome is None and dialog.result() != dialog.DialogCode.Accepted


def test_a_different_site_opened_under_the_dialog_changes_nothing(table, tmp_path):
    session, dialog = table
    dialog.select_keys(dialog.keys())
    dialog.flip()
    other = tmp_path.parent / (tmp_path.name + "_other")
    other.mkdir()
    session.new_site(other)
    dialog.accept()
    assert dialog.status.text() == (
        "a different site was opened while the table was open; nothing was changed"
    )
    assert dialog.outcome is None


def test_a_line_with_no_distance_axis_is_listed_and_editable(qgis_app, tmp_path):
    session = _site(tmp_path)
    p = synthetic_dzt(tmp_path / "raw", "FILE__099.DZT", n_traces=40, traces_per_metre=0.0)
    session.add_lines([Line.open(p, GridPlacement("Grid5", "y", 5.0, 0.0, 1, "timed"))])
    dialog = EditLinesDialog(session, "Grid5")
    assert dialog.table.rowCount() == 7
    assert _cell(dialog, 6, COL_LENGTH) == ""
    dialog.table.item(6, COL_OFFSET).setText("6.0")
    dialog.accept()
    assert session.line_for_key(dialog.keys()[6]).placement.offset == 6.0
    dialog.deleteLater()


def test_open_edit_lines_dialog_opens_one_table_per_grid_and_reports_on_ok(
    fake_iface, tmp_path, answer_modal, message_log
):
    import nsgeo_qgis

    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    plugin.session.new_site(tmp_path)
    plugin.session.add_grid(Grid("A", (500.0, 700.0), 0.0, 15.0, 15.0, "EPSG:32616", 0.5))
    plugin.session.add_lines(_lines(tmp_path, "A"))
    k = plugin.session.keys_on_grid("A")
    plugin.line_edits_flow.open_edit_lines_dialog("A", [k[0]])
    dialog = plugin.line_edits_flow.edit_lines_dialogs["A"]
    assert dialog.selected_keys() == [k[0]]
    plugin.line_edits_flow.open_edit_lines_dialog("A", [k[1]])
    assert plugin.line_edits_flow.edit_lines_dialogs["A"] is dialog and dialog.selected_keys() == [
        k[1]
    ]
    dialog.snap_to_edge()
    dialog.accept()
    assert any("Edit lines · A: changed" in m for m in message_log)
    assert plugin.line_edits_flow.edit_lines_dialogs == {}

    plugin.line_edits_flow.open_edit_lines_dialog("A", [k[0]])
    left_open = plugin.line_edits_flow.edit_lines_dialogs["A"]
    left_open.snap_to_edge()
    left_open.apply()
    session = plugin.session
    applied = session.line_for_key(k[0]).placement.start_along
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
    plugin.unload()
    assert left_open.result() != left_open.DialogCode.Accepted
    assert left_open.put_back_outcome is None
    assert plugin.line_edits_flow.edit_lines_dialogs == {}
    assert applied == 0.0 and session.line_for_key(k[0]).placement.start_along == applied


def test_cancel_after_apply_reports_what_was_put_back(
    fake_iface, tmp_path, message_log, answer_modal
):
    import nsgeo_qgis

    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    plugin.session.new_site(tmp_path)
    plugin.session.add_grid(Grid("A", (500.0, 700.0), 0.0, 15.0, 15.0, "EPSG:32616", 0.5))
    plugin.session.add_lines(_lines(tmp_path, "A"))
    k = plugin.session.keys_on_grid("A")
    plugin.line_edits_flow.open_edit_lines_dialog("A", [k[1]])
    dialog = plugin.line_edits_flow.edit_lines_dialogs["A"]
    dialog.snap_to_edge()
    dialog.apply()
    assert plugin.session.line_for_key(k[1]).placement.start_along == 15.0
    dialog.reject()
    assert plugin.session.line_for_key(k[1]).placement.start_along == 16.0
    assert any(
        "Edit lines · A: put 1 line back as it was when Edit lines opened" in m for m in message_log
    )
    assert plugin.line_edits_flow.edit_lines_dialogs == {}
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
    plugin.unload()


def test_a_header_with_one_line_is_singular(qgis_app, tmp_path):
    session = _site(tmp_path)
    dialog = EditLinesDialog(session, "B")
    assert dialog.header_label.text().endswith("· 0 lines")
    session.add_lines(_lines(tmp_path / "more", "B")[:1])
    dialog2 = EditLinesDialog(session, "B")
    assert dialog2.header_label.text().endswith("· 1 line")
    dialog.deleteLater()
    dialog2.deleteLater()


@pytest.mark.parametrize(
    ("col", "text"),
    [
        (COL_OFFSET, "nan"),
        (COL_OFFSET, "abc"),
        (COL_START, "inf"),
        (COL_START, "1e999"),
        (COL_START, "abc"),
    ],
)
def test_a_non_finite_or_non_numeric_number_is_refused(table, col, text):
    _, dialog = table
    before = _cell(dialog, 2, col)
    dialog.table.item(2, col).setText(text)
    assert dialog.status.text() == f"{text!r} is not a number; unchanged"
    assert _cell(dialog, 2, col) == before
    assert dialog.edit_for(dialog.keys()[2]).offset is None
    assert dialog.edit_for(dialog.keys()[2]).start_along is None


def test_a_removed_target_grid_skips_that_row_and_applies_the_rest(table):
    session, dialog = table
    k = dialog.keys()
    dialog.select_keys([k[5]])
    dialog.move_to("B")
    session.remove_grid("B")
    dialog.select_keys([k[0]])
    dialog.flip()
    assert "no longer exists" not in dialog.status.text()
    assert _cell(dialog, 5, COL_NOTE) == "grid 'B' no longer exists"
    dialog.accept()
    assert dialog.result() == dialog.DialogCode.Accepted
    assert [s.label for s in dialog.outcome.skipped] == ["line 6"]
    assert "B" in dialog.outcome.skipped[0].reason
    assert session.line_for_key(k[0]).placement.direction == -1
    assert session.line_for_key(k[5]).placement.grid_id == "Grid5"


def test_a_row_can_be_moved_back_from_a_removed_grid_and_says_so(table):
    session, dialog = table
    k = dialog.keys()
    dialog.select_keys([k[5]])
    dialog.move_to("B")
    session.remove_grid("B")
    dialog.move_to("Grid5")
    assert dialog.status.text() == "grid 'B' no longer exists; line 6 stays on Grid5"
    assert dialog.table.cellWidget(5, COL_GRID).currentText() == "Grid5"
    assert not dialog.edit_for(k[5]).changes(session.site.frames)


def test_choosing_a_removed_grid_blames_that_grid_not_this_one(table):
    session, dialog = table
    k = dialog.keys()
    dialog.select_keys([k[2]])
    session.remove_grid("B")
    dialog.move_to("B")
    assert dialog.status.text() != "grid 'Grid5' no longer exists"
    dialog.accept()
    assert dialog.result() == dialog.DialogCode.Accepted
    assert [s.label for s in dialog.outcome.skipped] == ["line 3"]


def test_a_double_flip_is_not_reported_as_changed_elsewhere(table):
    import dataclasses

    session, dialog = table
    k = dialog.keys()
    dialog.select_keys([k[5]])
    dialog.flip()
    dialog.flip()
    session.replace_grid(dataclasses.replace(GRID5, size_y=14.0))
    dialog.accept()
    assert dialog.outcome.skipped == ()
    assert k[5] not in dialog.outcome.changed


def test_move_lines_moves_them_and_reports_on_the_bar(
    fake_iface, tmp_path, message_log, answer_modal
):
    import nsgeo_qgis

    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    plugin.session.new_site(tmp_path)
    plugin.session.add_grid(Grid("A", (500.0, 700.0), 0.0, 15.0, 15.0, "EPSG:32616", 0.5))
    plugin.session.add_grid(GRID_B)
    plugin.session.add_lines(_lines(tmp_path, "A"))
    k = plugin.session.keys_on_grid("A")[0]
    try:
        plugin.line_edits_flow.move_lines([k], "B")
        assert k in plugin.session.keys_on_grid("B")
        assert "Move to B: changed 1 line(s)" in message_log
        plugin.line_edits_flow.move_lines([k], "nowhere")
        assert any("nowhere" in m for m in message_log[1:])
        # A KeyError's str() is its repr: the bar must not show it quoted.
        assert "Move to nowhere: no grid with id 'nowhere'" in "\n".join(message_log)
        assert not any('"no grid' in m or "'no grid" in m for m in message_log)
    finally:
        # An open site leaves its map layers in QgsProject.instance(), which
        # a later layer combo would pick up (as the Task 4 plugin test does).
        answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
        plugin.unload()


def test_a_table_opened_on_another_site_is_replaced_not_raised(
    fake_iface, tmp_path, answer_modal, message_log
):
    import nsgeo_qgis

    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    (tmp_path / "one").mkdir()
    (tmp_path / "two" / "raw").mkdir(parents=True)
    try:
        plugin.session.new_site(tmp_path / "one")
        plugin.session.add_grid(Grid("A", (500.0, 700.0), 0.0, 15.0, 15.0, "EPSG:32616", 0.5))
        plugin.session.add_lines(_lines(tmp_path / "one", "A"))
        plugin.line_edits_flow.open_edit_lines_dialog("A", [])
        old = plugin.line_edits_flow.edit_lines_dialogs["A"]
        assert old.table.rowCount() == len(SHAPE)

        answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
        plugin.session.new_site(tmp_path / "two")
        plugin.session.add_grid(Grid("A", (800.0, 700.0), 0.0, 15.0, 15.0, "EPSG:32616", 0.5))
        p = synthetic_dzt(tmp_path / "two" / "raw", "FILE__500.DZT", n_traces=60)
        plugin.session.add_lines([Line.open(p, GridPlacement("A", "y", 1.0, 0.0, 1, "only"))])
        plugin.line_edits_flow.open_edit_lines_dialog("A", [])

        fresh = plugin.line_edits_flow.edit_lines_dialogs["A"]
        assert fresh is not old
        assert old.result() != old.DialogCode.Accepted
        assert fresh.table.rowCount() == 1
        assert fresh.keys() == plugin.session.keys_on_grid("A")
    finally:
        answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
        plugin.unload()


@pytest.mark.parametrize("slot", ["move", "selection", "cell", "grid", "apply", "fit", "accept"])
def test_every_slot_reports_an_unexpected_failure_and_does_not_raise(
    table, monkeypatch, message_log, slot
):
    session, dialog = table

    def boom(*a, **k):
        raise RuntimeError("kaboom")

    if slot == "selection":
        monkeypatch.setattr(dialog, "selected_keys", boom)
        dialog._selection_changed()
    elif slot == "move":
        dialog.select_keys([dialog.keys()[1]])
        monkeypatch.setattr(dialog, "_render", boom)
        dialog.move_selected(-1)
    elif slot == "cell":
        monkeypatch.setattr(dialog, "_frames", boom)
        dialog._on_item_changed(dialog.table.item(0, COL_OFFSET))
    elif slot == "grid":
        monkeypatch.setattr(dialog, "_frames", boom)
        dialog._on_grid_picked(0, "B")
    elif slot == "fit":
        dialog.select_keys([dialog.keys()[0]])
        monkeypatch.setattr(dialog, "_frames", boom)
        dialog.fit_to_edges()
    elif slot == "apply":
        dialog.select_keys([dialog.keys()[0]])
        monkeypatch.setattr(dialog, "_frames", boom)
        dialog.flip()
    else:
        monkeypatch.setattr(session, "edit_lines", boom)
        dialog.accept()
    assert "kaboom" in dialog.status.text()
    assert any("kaboom" in m for m in message_log)
    dialog.deleteLater()


def test_fit_to_grid_edges_puts_both_ends_of_every_selected_line_on_the_edges(table):
    session, dialog = table
    dialog.table.selectAll()
    dialog.fit_to_edges()
    want = f"{15.0 / (59 / 60):.4f}"
    for r in range(6):
        assert _cell(dialog, r, COL_SCALE) == want
        assert _cell(dialog, r, COL_START) == ("0.00" if SHAPE[r][1] == 1 else "15.00")
        assert "stretches it by" in _cell(dialog, r, COL_NOTE)
    assert all(_changed(dialog, COL_SCALE))
    keys = dialog.keys()
    dialog.accept()
    for k in keys:
        along = session.line_for_key(k).distance_along()
        assert sorted((along.min(), along.max())) == pytest.approx([0.0, 15.0], abs=1e-9)


def test_fit_skips_a_line_that_cannot_be_fitted_and_says_so(qgis_app, tmp_path):
    session = _site(tmp_path)
    p = synthetic_dzt(tmp_path / "raw", "FILE__099.DZT", n_traces=40, traces_per_metre=0.0)
    session.add_lines([Line.open(p, GridPlacement("Grid5", "y", 5.0, 0.0, 1, "timed"))])
    dialog = EditLinesDialog(session, "Grid5")
    dialog.select_keys([dialog.keys()[0], dialog.keys()[6]])
    dialog.fit_to_edges()
    assert "has no recorded length to fit, so it was left as it is" in dialog.status.text()
    assert "timed" in dialog.status.text()
    assert _cell(dialog, 0, COL_SCALE) != "1.0000"
    assert _cell(dialog, 6, COL_SCALE) == "1.0000"
    assert _changed(dialog, COL_SCALE)[0] and not _changed(dialog, COL_SCALE)[6]
    dialog.deleteLater()


def test_typing_a_scale_and_a_destagger_edits_only_that_row(table):
    _, dialog = table
    keys = dialog.keys()
    dialog.table.item(2, COL_SCALE).setText("0.95")
    dialog.table.item(2, COL_DESTAGGER).setText("0.24")
    for col in (COL_SCALE, COL_DESTAGGER):
        assert _changed(dialog, col) == [False, False, True, False, False, False]
    assert _cell(dialog, 2, COL_SCALE) == "0.9500"
    assert _cell(dialog, 2, COL_DESTAGGER) == "0.24"
    dialog.accept()
    p = dialog.session.line_for_key(keys[2]).placement
    assert (p.scale, p.travel_shift) == (0.95, 0.24)


@pytest.mark.parametrize("text", ["0", "-1", "abc", "nan"])
def test_a_scale_that_is_not_above_zero_is_refused(table, text):
    _, dialog = table
    keys = dialog.keys()
    dialog.table.item(1, COL_SCALE).setText(text)
    assert dialog.status.text() == f"{text!r} is not a scale above 0; unchanged"
    assert _cell(dialog, 1, COL_SCALE) == "1.0000"
    assert dialog.edit_for(keys[1]).scale is None


def _type_into(box, text):
    box.selectAll()
    QTest.keyClicks(box, text)


def test_typing_in_the_boxes_changes_every_selected_row(table):
    _, dialog = table
    dialog.select_keys(dialog.keys()[:2])
    _type_into(dialog.scale_box, "0.97")
    dialog.scale_box.commit()
    _type_into(dialog.destagger_box, "0.3")
    dialog.destagger_box.commit()
    for r in range(6):
        want = r < 2
        assert (_cell(dialog, r, COL_SCALE) == "0.9700") == want
        assert (_cell(dialog, r, COL_DESTAGGER) == "0.30") == want
    assert dialog.status.text().startswith("2 lines changed")


def test_a_typed_destagger_then_ok_reaches_every_selected_line(table):
    session, dialog = table
    keys = dialog.keys()
    dialog.select_keys(keys[:3])
    _type_into(dialog.destagger_box, "0.3")  # no Enter: the trap the owner hit
    dialog.accept()
    for i, key in enumerate(keys):
        shift = session.line_for_key(key).placement.travel_shift
        assert shift == (0.3 if i < 3 else 0.0)


def test_the_boxes_show_the_selected_lines_value_or_their_range(table):
    _, dialog = table
    dialog.select_keys(dialog.keys())
    assert dialog.scale_box.text() == "1.0000"
    assert dialog.destagger_box.text() == "0.000"
    dialog.select_keys(dialog.keys()[:2])
    dialog.set_scale(0.97)
    assert dialog.scale_box.text() == "0.9700"
    dialog.select_keys(dialog.keys()[:3])
    assert dialog.scale_box.text() == ""
    assert dialog.scale_box.placeholderText() == "0.9700 – 1.0000 (mixed)"
    # forward and reversed lines start at opposite edges
    dialog.select_keys(dialog.keys()[:2])
    assert dialog.start_box.text() == ""
    assert dialog.start_box.placeholderText() == "mixed"
    dialog.select_keys([dialog.keys()[0], dialog.keys()[2]])
    assert dialog.start_box.text() == "0.000"


def test_a_bad_box_value_is_named_and_changes_nothing(table):
    _, dialog = table
    dialog.select_keys(dialog.keys())
    _type_into(dialog.scale_box, "abc")
    dialog.scale_box.commit()
    assert dialog.status.text() == "'abc' is not a scale above 0; unchanged"
    assert dialog.scale_box.text() == "1.0000"
    assert all(dialog.edit_for(k).scale is None for k in list(dialog.keys()))


def test_ok_with_a_refused_box_value_keeps_the_dialog_open(table):
    session, dialog = table
    keys = dialog.keys()
    dialog.select_keys(keys)
    _type_into(dialog.scale_box, "abc")  # no Enter: OK finishes the edit
    dialog.accept()
    assert dialog.outcome is None
    assert dialog.result() != dialog.DialogCode.Accepted
    assert dialog.status.text() == "'abc' is not a scale above 0; unchanged"
    assert all(session.line_for_key(k).placement.scale == 1.0 for k in keys)


def test_no_selection_leaves_the_boxes_empty(table):
    _, dialog = table
    dialog.select_keys([])
    assert dialog.scale_box.text() == "" and dialog.scale_box.placeholderText() == ""


def test_a_pending_fit_uses_the_grid_length_at_ok(table):
    from dataclasses import replace

    session, dialog = table
    dialog.select_keys([dialog.keys()[i] for i in (0, 2, 4)])
    dialog.fit_to_edges()
    session.replace_grid(replace(GRID5, size_y=14.0))
    keys = dialog.keys()
    dialog.accept()
    for i in (0, 2, 4):
        assert session.line_for_key(keys[i]).distance_along()[-1] == pytest.approx(14.0, abs=1e-9)


def test_a_pending_fit_on_every_row_skips_the_reversed_ones_the_grid_edit_moved(table):
    from dataclasses import replace

    session, dialog = table
    dialog.select_keys(dialog.keys())
    dialog.fit_to_edges()
    session.replace_grid(replace(GRID5, size_y=14.0))
    keys = dialog.keys()
    dialog.accept()
    skipped = dialog.outcome.skipped
    assert [s.label for s in skipped] == ["line 2", "line 4", "line 6"]
    assert {s.reason for s in skipped} == {CHANGED_ELSEWHERE}
    for i in (0, 2, 4):
        assert session.line_for_key(keys[i]).distance_along()[-1] == pytest.approx(14.0, abs=1e-9)


def test_the_dialog_opens_no_taller_than_the_screen_allows(table):
    from qgis.PyQt.QtGui import QGuiApplication

    _, dialog = table
    screen = dialog.screen() or QGuiApplication.primaryScreen()
    assert screen is not None
    assert dialog.height() <= 0.9 * screen.availableGeometry().height()


def _shown(dialog):
    dialog.show_tab(TAB_PLACEMENT)  # the Grid column lives on Fix placement
    dialog.show()
    dialog.activateWindow()
    assert QTest.qWaitForWindowActive(dialog)
    dialog.table.setFocus()


def test_the_wheel_over_an_unfocused_grid_combo_moves_no_line(table):
    session, dialog = table
    _shown(dialog)
    combo = dialog.table.cellWidget(2, COL_GRID)
    changed = Spy(combo.currentTextChanged)
    for dy in (-120, 120):
        QApplication.sendEvent(combo, wheel_event(dy))
        assert [dialog.table.cellWidget(r, COL_GRID).currentText() for r in range(6)] == [
            "Grid5"
        ] * 6
    assert changed.calls == []
    dialog.accept()
    keys = dialog.keys()
    assert {session.line_for_key(k).placement.grid_id for k in keys} == {"Grid5"}


def test_the_grid_combos_take_focus_only_by_click_or_tab(table):
    _, dialog = table
    assert all(
        dialog.table.cellWidget(r, COL_GRID).focusPolicy() == Qt.FocusPolicy.StrongFocus
        for r in range(6)
    )


def test_after_picking_a_grid_focus_goes_back_to_the_table(table):
    _, dialog = table
    _shown(dialog)
    combo = dialog.table.cellWidget(2, COL_GRID)
    combo.setFocus()
    QTest.keyClick(combo, Qt.Key.Key_Down)
    assert combo.currentText() == "B"
    assert dialog.table.hasFocus()


def test_a_grid_popup_dismissed_with_escape_does_not_keep_the_wheel(table):
    _, dialog = table
    _shown(dialog)
    combo = dialog.table.cellWidget(2, COL_GRID)
    QTest.mouseClick(combo, Qt.MouseButton.LeftButton)
    assert combo.view().isVisible(), "the click opened the popup"
    QTest.keyClick(combo.view(), Qt.Key.Key_Escape)
    assert not combo.view().isVisible()
    # Qt 6 re-activates the dialog asynchronously: wait for the outcome.
    deadline = time.monotonic() + 1.0
    while not dialog.table.hasFocus() and time.monotonic() < deadline:
        QApplication.processEvents()
        QTest.qWait(10)
    assert dialog.table.hasFocus()
    QApplication.sendEvent(combo, wheel_event(-120))
    assert [dialog.table.cellWidget(r, COL_GRID).currentText() for r in range(6)] == ["Grid5"] * 6


def test_scrolling_the_table_lets_go_of_a_focused_grid_combo(table):
    _, dialog = table
    _shown(dialog)
    combo = dialog.table.cellWidget(2, COL_GRID)
    combo.setFocus()
    assert combo.hasFocus()
    dialog.table.verticalScrollBar().triggerAction(QAbstractSlider.SliderAction.SliderSingleStepAdd)
    assert not combo.hasFocus()


def test_scrolling_the_table_sideways_lets_go_of_a_focused_grid_combo(table):
    _, dialog = table
    _shown(dialog)
    combo = dialog.table.cellWidget(2, COL_GRID)
    combo.setFocus()
    assert combo.hasFocus()
    dialog.table.horizontalScrollBar().triggerAction(
        QAbstractSlider.SliderAction.SliderSingleStepAdd
    )
    assert not combo.hasFocus()


def test_every_control_has_its_help_on_screen(table):
    session, d = table
    assert set(d.help_labels) == set(CONTROLS) == set(d.chips)
    for control in CONTROLS:
        assert d.help_labels[control].text() == HELP[control]


def test_fit_names_a_line_that_would_stretch(qgis_app, tmp_path):
    session = _site(tmp_path)
    short = synthetic_dzt(tmp_path / "raw", "SHORT.DZT", n_traces=20)
    session.add_lines([Line.open(short, GridPlacement("Grid5", "y", 7.25, 0.0, 1, "short"))])
    d = EditLinesDialog(session, "Grid5")
    try:
        d.select_keys(["raw/SHORT.DZT"])
        text = d.chips["fit"].text()
        assert "short" in text
        assert "would stretch ×" in text
    finally:
        d.deleteLater()


def test_the_chips_follow_the_selection(table):
    session, d = table
    d.select_keys([d.keys()[0]])
    one = d.chips["destagger"].text()
    assert one == "1 of 1"
    d.select_keys(d.keys()[:3])
    assert d.chips["destagger"].text() == "3 of 3"
    assert d.chips["destagger"].property("tone") == "all"
    d.table.clearSelection()
    assert d.chips["destagger"].text() == ""
