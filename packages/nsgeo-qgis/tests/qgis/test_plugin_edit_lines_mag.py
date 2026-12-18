"""Edit lines on a magnetometer grid: a row per traverse, Scale and Destagger only (M19a)."""

from __future__ import annotations

import pytest
from nsgeo.mag import MagFile, MagSetup
from nsgeo_qgis.edit_lines_panel import HELP
from nsgeo_qgis.line_edit import CHANGED_ELSEWHERE, REMOVED, LineEdit, traverse_key, traverse_row
from nsgeo_qgis.ui.edit_lines_dialog import (
    COL_DESTAGGER,
    COL_DIR,
    COL_GRID,
    COL_LABEL,
    COL_LENGTH,
    COL_NOTE,
    COL_OFFSET,
    COL_SCALE,
    COL_START,
    COL_TRACES,
    MAG_COLUMNS,
    MAG_DESTAGGER_TIP,
    MAG_SCALE_TIP,
    TAB_COLUMNS,
    TAB_GPS,
    TAB_LINE_UP,
    TAB_PLACEMENT,
    EditLinesDialog,
)
from plugin_testing import synthetic_grad601
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtTest import QTest


@pytest.fixture
def dialog(mag_site):
    session, root = mag_site
    dlg = EditLinesDialog(session, "M1")
    yield session, root, dlg
    dlg.deleteLater()


def _cell(dlg, row, col):
    return dlg.table.item(row, col)


def _type(dlg, row, col, text):
    _cell(dlg, row, col).setText(text)


def test_traverse_keys_round_trip():
    assert traverse_key("raw/mag/m1.dat", 0) == "raw/mag/m1.dat#1"
    assert traverse_row(traverse_key("a#b.dat", 7)) == 7
    for bad in ("m1.dat", "m1.dat#", "m1.dat#x", "m1.dat#0", "#3"):
        with pytest.raises(ValueError):
            traverse_row(bad)


def test_a_mag_grid_lists_its_traverses(dialog):
    session, root, dlg = dialog
    assert dlg.windowTitle() == "Edit lines · M1 · magnetometer"
    assert dlg.table.rowCount() == 8
    for r in range(8):
        assert _cell(dlg, r, COL_LABEL).text() == f"traverse {r + 1}"
        assert _cell(dlg, r, COL_TRACES).text() == "32"
        assert _cell(dlg, r, COL_LENGTH).text() == "4.00"
        assert _cell(dlg, r, COL_GRID).text() == "M1"
        assert not _cell(dlg, r, COL_GRID).flags() & Qt.ItemFlag.ItemIsEditable
    assert dlg.destagger_box.toolTip() == MAG_DESTAGGER_TIP
    assert dlg.scale_box.toolTip() == MAG_SCALE_TIP
    assert MAG_DESTAGGER_TIP.endswith(
        "On a magnetometer grid each traverse moves along the way it was walked, "
        "so outbound and return traverses move opposite ways."
    )


def test_only_scale_and_destagger_can_be_edited_on_mag(dialog):
    session, root, dlg = dialog
    assert dlg.tabs.isHidden()
    assert [c for c in range(dlg.table.columnCount()) if not dlg.table.isColumnHidden(c)] == list(
        MAG_COLUMNS
    )
    for w in (
        dlg.order_hint,
        dlg.smooth_box,
        dlg.start_box,
        dlg.snap_button,
        dlg.offset_spin,
        dlg.shift_button,
        dlg.flip_button,
        dlg.grid_combo,
        dlg.move_button,
        dlg.up_button,
        dlg.down_button,
        dlg.fit_button,
        dlg.true_spacing_button,
        dlg.even_spacing_button,
    ):
        assert w.isHidden(), w
    assert not dlg.scale_box.isHidden() and not dlg.destagger_box.isHidden()
    assert not dlg.measure_button.isHidden()  # Measure works on mag (M19b Plan B)
    before = [dlg.edit_for(k) for k in dlg._order]
    for col, text in ((COL_OFFSET, "9"), (COL_START, "1"), (COL_DIR, "-1"), (COL_LABEL, "x")):
        assert not _cell(dlg, 0, col).flags() & Qt.ItemFlag.ItemIsEditable
        _type(dlg, 0, col, text)
    assert [dlg.edit_for(k) for k in dlg._order] == before
    session.save()
    dlg.accept()
    assert not session.dirty


def test_a_typed_destagger_and_scale_reach_the_file(dialog):
    session, root, dlg = dialog
    session.save()
    changes = []
    session.mag_changed.connect(lambda: changes.append(1))
    dlg.select_keys(dlg.keys()[:2])
    dlg.destagger_box.selectAll()
    QTest.keyClicks(dlg.destagger_box, "0.25")
    dlg.destagger_box.commit()
    _type(dlg, 2, COL_SCALE, "0.98")
    dlg.accept()
    mag = session.mag.mag_file_on("M1")
    assert mag.shifts == (0.25, 0.25, 0, 0, 0, 0, 0, 0)
    assert mag.scales[2] == 0.98
    assert changes == [1] and session.dirty
    assert len(dlg.outcome.changed) == 3 and not dlg.outcome.skipped


def test_ok_with_nothing_changed_writes_nothing(dialog):
    session, root, dlg = dialog
    session.save()
    before = session.mag.mag_file_on("M1")
    dlg.accept()
    assert session.mag.mag_file_on("M1") is before
    assert not session.dirty


def test_a_file_replaced_while_editing_skips_its_traverses(dialog):
    session, root, dlg = dialog
    other = synthetic_grad601(root / "raw" / "mag", "m1b.dat")
    new = MagFile.open(other, "M1", MagSetup())
    _type(dlg, 0, COL_DESTAGGER, "0.3")
    session.mag.set_mag_file(new)
    dlg.accept()
    assert [s.reason for s in dlg.outcome.skipped] == [REMOVED]
    assert session.mag.mag_file_on("M1") is new
    assert new.shifts == (0.0,) * 8


def test_a_traverse_changed_elsewhere_is_skipped(dialog):
    import dataclasses

    session, root, dlg = dialog
    _type(dlg, 0, COL_DESTAGGER, "0.3")
    mag = session.mag.mag_file_on("M1")
    session.mag.set_mag_file(dataclasses.replace(mag, shifts=(0.1,) + mag.shifts[1:]))
    dlg.accept()
    assert [s.reason for s in dlg.outcome.skipped] == [CHANGED_ELSEWHERE]
    assert session.mag.mag_file_on("M1").shifts[0] == 0.1


def test_edit_traverses_refuses_an_unknown_grid(mag_site):
    session, root = mag_site
    with pytest.raises(KeyError):
        session.mag.edit_traverses("nope", [])


def test_gpr_edit_lines_is_unchanged(mag_site):
    session, root = mag_site
    dlg = EditLinesDialog(session, "G1")
    assert dlg.windowTitle() == "Edit lines · G1"
    dlg.show()
    assert not dlg.tabs.isHidden() and dlg.tab_names() == [TAB_LINE_UP, TAB_PLACEMENT]
    on = {
        TAB_LINE_UP: (dlg.measure_button, dlg.fit_button, dlg.scale_box, dlg.destagger_box),
        TAB_PLACEMENT: (dlg.grid_combo, dlg.flip_button, dlg.move_button, dlg.up_button),
    }
    for tab, widgets in on.items():
        dlg.show_tab(tab)
        for w in widgets:
            assert not w.isHidden() and w.isVisibleTo(dlg), w
    assert TAB_GPS not in dlg.tab_names() and TAB_COLUMNS[TAB_GPS]
    assert dlg.table.cellWidget(0, COL_GRID) is not None
    dlg.deleteLater()


def test_a_mag_grid_has_chips_and_help_for_scale_destagger_and_measure_only(dialog):
    session, root, dlg = dialog
    assert set(dlg.chips) == set(dlg.help_labels) == {"scale", "destagger", "measure"}
    assert dlg.help_labels["scale"].text() == HELP["mag_scale"]
    assert dlg.help_labels["destagger"].text() == HELP["mag_destagger"]
    assert dlg.help_labels["measure"].text() == HELP["mag_measure"]
    dlg.select_keys(dlg.keys())
    n = len(dlg.keys())
    assert dlg.chips["scale"].text() == f"{n} of {n} traverses"
    assert dlg.chips["measure"].text() == f"fills {n} of {n} · compares all {n} traverses"


def test_a_mag_row_notes_only_its_scale(dialog):
    """A traverse starts half a reading inside its edge by construction, so its
    Note judges the scale alone (M19a)."""
    session, root, dlg = dialog
    assert [_cell(dlg, r, COL_NOTE).text() for r in range(8)] == [""] * 8
    _type(dlg, 1, COL_DESTAGGER, "0.3")
    assert _cell(dlg, 1, COL_NOTE).text() == ""
    _type(dlg, 2, COL_SCALE, "1.5")
    assert _cell(dlg, 2, COL_NOTE).text() == "scale ×1.500 stretches it by 50%"


def test_the_mag_status_counts_traverses(dialog):
    session, root, dlg = dialog
    _type(dlg, 0, COL_DESTAGGER, "0.3")
    assert dlg.status.text() == "1 traverse changed"
    _type(dlg, 1, COL_SCALE, "0.98")
    assert dlg.status.text() == "2 traverses changed"


def test_the_mag_scale_header_has_its_own_tip(dialog):
    session, root, dlg = dialog
    assert dlg.table.horizontalHeaderItem(COL_SCALE).toolTip() == MAG_SCALE_TIP
    assert dlg.table.horizontalHeaderItem(COL_DESTAGGER).toolTip() == MAG_DESTAGGER_TIP


def test_edit_traverses_refuses_a_traverse_twice(mag_site):
    session, root = mag_site
    mag = session.mag.mag_file_on("M1")
    key = traverse_key(session.mag.mag_key(mag), 0)
    seen = mag.traverses(session.grid("M1"))[0].placement
    with pytest.raises(ValueError, match="a traverse may be edited only once per change"):
        session.mag.edit_traverses("M1", [LineEdit(key, seen=seen), LineEdit(key, seen=seen)])
    assert session.mag.mag_file_on("M1") is mag


def test_a_grid_holding_no_file_skips_every_traverse_as_removed(mag_site):
    session, root = mag_site
    mag = session.mag.mag_file_on("M1")
    key = traverse_key(session.mag.mag_key(mag), 0)
    seen = mag.traverses(session.grid("M1"))[0].placement
    session.mag.remove_mag_file(session.mag.mag_key(mag))
    outcome = session.mag.edit_traverses("M1", [LineEdit(key, seen=seen, travel_shift=0.3)])
    assert [s.reason for s in outcome.skipped] == [REMOVED]
    assert outcome.changed == ()
