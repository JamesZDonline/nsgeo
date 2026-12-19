"""M17b (#134): GPS lines are rows in Edit lines: Label, Destagger and Grid only."""

from __future__ import annotations

import dataclasses

import nsgeo_qgis.destagger_job as job_module
import numpy as np
import pytest
from nsgeo.destagger import GPS, AxisResult, DestaggerResult, LineResult, LineStatus
from nsgeo.geometry import Grid, GridPlacement, fit_frame, track_from_log
from nsgeo.io import dzg_for, read_dzg, read_header, trace_count
from nsgeo.model.survey import Line
from nsgeo_qgis.edit_lines_panel import HELP, NONE
from nsgeo_qgis.line_edit import TrackEdit
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.edit_lines_dialog import (
    AT_AN_ANGLE,
    CHANGED,
    COL_DESTAGGER,
    COL_DIR,
    COL_KIND,
    COL_LABEL,
    COL_LENGTH,
    COL_OFFSET,
    COL_PICKS,
    COL_SCALE,
    COL_SPACING,
    COL_START,
    COL_TRACES,
    GPS_SKIP,
    GPS_TIP,
    MEASURE_DISCARDED,
    SMOOTH_SKIP,
    SPACING_SKIP,
    SPACING_TIP,
    TAB_COLUMNS,
    TAB_GPS,
    TAB_LINE_UP,
    TAB_PLACEMENT,
    TOO_SHORT_TO_RULE,
    EditLinesDialog,
)
from plugin_testing import (
    CARRIED_WALK,
    CRS,
    LAT0,
    LON0,
    M_PER_DEG,
    WALK_N,
    WALK_TPM,
    open_gps,
    spin_until,
    synthetic_dzt,
    synthetic_gps_dzt,
    walked_gps_line,
)
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor
from tests.dzg_data import local_xy
from tests.real_data import GPS_LINES

GA = Grid("A", (0.0, 0.0), 0.0, 10.0, 15.0, CRS, 0.5)
GB = Grid("B", (50.0, 0.0), 0.0, 8.0, 9.0, CRS, 0.5)
ORDER = ["T1", "G1", "T2", "G2", "T3"]
TAPES = ["T1", "T2", "T3"]
GPSES = ["G1", "G2"]


def _gps(folder, name, lon, travel_shift=0.0):
    path = synthetic_gps_dzt(
        folder,
        name,
        [(t, LAT0 + t * 0.1 / M_PER_DEG, lon, 4) for t in (25, 175)],
        n_traces=200,
        traces_per_metre=10.0,
    )
    return open_gps(path, grid_id="A", travel_shift=travel_shift)


def _tape(folder, name, i):
    p = synthetic_dzt(folder, name, n_traces=60)
    return Line.open(
        p,
        GridPlacement(
            "A",
            "y",
            0.25 + 0.5 * i,
            {0: 3.0, 1: 15.0}.get(i, 0.0),
            1 if i != 1 else -1,
            f"tape {name}",
        ),
    )


@pytest.fixture
def mixed(qgis_app, tmp_path):
    s = SiteSession()
    s.new_site(tmp_path)
    s.set_site_crs(CRS)
    s.add_grid(GA)
    s.add_grid(GB)
    raw = tmp_path / "raw"
    s.add_lines(
        [
            _tape(raw, "T1.DZT", 0),
            _gps(raw, "G1.DZT", LON0),
            _tape(raw, "T2.DZT", 1),
            _gps(raw, "G2.DZT", LON0 + 0.5 / M_PER_DEG),
            _tape(raw, "T3.DZT", 2),
        ]
    )
    dialog = EditLinesDialog(s, "A")
    yield s, dialog
    dialog._measurer.shutdown()
    dialog.hide()
    dialog.deleteLater()


def _k(name):
    return f"raw/{name}.DZT"


def _keys(names):
    return [_k(n) for n in names]


def _cell(d, r, c):
    return d.table.item(r, c).text()


def _coords(s, name):
    return s.line_for_key(_k(name)).trace_coords(s.site.frames)


def test_the_table_lists_tape_and_gps_lines_in_survey_order(mixed):
    s, d = mixed
    assert d.keys() == _keys(ORDER)
    for r, name in enumerate(ORDER):
        if name in GPSES:
            for c in (COL_OFFSET, COL_DIR, COL_START, COL_SCALE):
                item = d.table.item(r, c)
                assert item.text() == "—"
                assert not item.flags() & Qt.ItemFlag.ItemIsEditable
                assert item.toolTip() == GPS_TIP
            assert _cell(d, r, COL_KIND) == "GPS"
            assert _cell(d, r, COL_TRACES) == "200"
            assert 15.0 < float(_cell(d, r, COL_LENGTH)) < 30.0
            assert _cell(d, r, COL_PICKS) == "0"
        else:
            assert _cell(d, r, COL_KIND) == "tape · y"
            assert _cell(d, r, COL_OFFSET) != "—"
    assert GPS_TIP == (
        "A GPS line is placed by its track: Offset, Dir, Line start and Scale do not apply."
    )


def test_the_gps_tab_appears_on_a_grid_with_gps_lines(mixed):
    s, d = mixed
    assert d.tab_names() == [TAB_LINE_UP, TAB_PLACEMENT, TAB_GPS]
    d.show_tab(TAB_GPS)
    shown = [c for c in range(d.table.columnCount()) if not d.table.isColumnHidden(c)]
    assert shown == list(TAB_COLUMNS[TAB_GPS])


def _titles(d):
    return [d.tabs.tabText(i) for i in range(d.tabs.count())]


def test_a_gps_change_marks_the_gps_tab_and_a_move_marks_placement(mixed):
    s, d = mixed
    _select(d, ["G1"])
    d.set_spacing(True)
    assert _titles(d) == ["Alignment", "Fix placement", "GPS lines ●"]
    d.set_spacing(False)
    assert _titles(d) == ["Alignment", "Fix placement", "GPS lines"]
    d.set_destagger(0.2)
    assert _titles(d) == ["Alignment ●", "Fix placement", "GPS lines"]
    _select(d, ["T1"])
    d.move_selected(1)
    assert _titles(d)[1] == "Fix placement ●"


def test_only_cells_that_do_not_apply_are_grey(mixed):
    """Read-only cells keep plain text, so a GPS row does not look switched off (#299 walk)."""
    s, d = mixed
    grey = QColor(Qt.GlobalColor.gray)
    tape, gps = d.keys().index(_k("T1")), d.keys().index(_k("G1"))
    assert d.table.item(gps, COL_SCALE).foreground().color() == grey
    for row, col in (
        (tape, COL_TRACES),
        (tape, COL_SCALE),
        (gps, COL_KIND),
        (gps, COL_LENGTH),
        (gps, COL_DESTAGGER),
    ):
        assert d.table.item(row, col).foreground().color() != grey, (row, col)


def test_set_smooth_reaches_no_tape_line(mixed):
    s, d = mixed
    _select(d, ["T1", "G1"])
    d.set_smooth(2.0)
    assert d.status.text() == SMOOTH_SKIP.format(n=2)  # G1 is RTK: left alone with the tape line
    assert d.edit_for(_k("G1")).smooth_m is None


def test_label_and_destagger_of_a_gps_row_change_only_those(mixed):
    s, d = mixed
    key = _k("G1")
    before = _coords(s, "G1").copy()
    row = d.keys().index(key)
    d.table.item(row, COL_LABEL).setText("north walk")
    d.table.item(row, COL_DESTAGGER).setText("0.2")
    assert d.table.item(row, COL_DESTAGGER).background().color() == CHANGED
    assert d.status.text().startswith("1 line changed")
    d.accept()
    assert d.outcome.changed == (key,)
    p = s.line_for_key(key).placement
    assert (p.label, p.travel_shift, p.grid_id) == ("north walk", 0.2, "A")
    after = _coords(s, "G1")
    assert np.allclose(np.hypot(*(after - before).T), 0.2, atol=1e-3, rtol=0)  # along the track


def test_a_gps_row_moves_to_another_grid_with_its_track_unchanged(mixed):
    s, d = mixed
    key = _k("G2")
    before = _coords(s, "G2").copy()
    row = d.keys().index(key)
    d._combos[row].setCurrentText("B")
    assert d.edit_for(key).grid_id == "B"
    d.accept()
    assert s.line_for_key(key).placement.grid_id == "B"
    assert np.array_equal(_coords(s, "G2"), before)


def _select(d, names):
    d.select_keys(_keys(names))


@pytest.mark.parametrize(
    ("act", "what"),
    [
        (lambda d: d.shift_offset(0.5), "Offset"),
        (lambda d: d.flip(), "Dir"),
        (lambda d: d.set_start(2.0), "Line start"),
        (lambda d: d.snap_to_edge(), "Line start"),
        (lambda d: d.set_scale(1.1), "Scale"),
        (lambda d: d.fit_to_edges(), "Fit to grid edges"),
    ],
)
def test_tape_only_bulk_changes_leave_a_gps_row_alone_and_say_so(mixed, act, what):
    s, d = mixed
    seen = {k: d.edit_for(k) for k in _keys(ORDER)}
    _select(d, ["T1", "G1", "T2"])
    act(d)
    assert d.status.text() == GPS_SKIP.format(n=1, what=what)
    assert d.edit_for(_k("G1")) == seen[_k("G1")]
    assert d.edit_for(_k("T3")) == seen[_k("T3")]
    assert d.edit_for(_k("T1")) != seen[_k("T1")]
    assert d.edit_for(_k("T2")) != seen[_k("T2")] or what == "Line start"


def test_bulk_offset_changes_the_tapes_and_names_the_skip(mixed):
    s, d = mixed
    _select(d, ["T1", "G1", "T2"])
    d.shift_offset(0.5)
    assert d.status.text() == GPS_SKIP.format(n=1, what="Offset")
    assert [d.edit_for(_k(n)).offset for n in ("T1", "T2")] == [0.75, 1.25]
    assert d.edit_for(_k("G1")).label is None
    assert GPS_SKIP == "Left {n} GPS line(s) alone: {what} applies to tape lines only."


def test_no_note_when_no_gps_row_is_selected(mixed):
    s, d = mixed
    _select(d, ["T1", "T2"])
    d.shift_offset(0.5)
    assert "GPS" not in d.status.text()


def test_bulk_destagger_and_move_apply_to_every_selected_row(mixed):
    s, d = mixed
    _select(d, ["T1", "G1", "T2"])
    d.set_destagger(0.1)
    d.move_to("B")
    d.accept()
    for name in ("T1", "G1", "T2"):
        p = s.line_for_key(_k(name)).placement
        assert p.grid_id == "B" and p.travel_shift == pytest.approx(0.1)
    assert s.line_for_key(_k("T3")).placement.grid_id == "A"


def test_moving_a_gps_row_up_and_down_changes_the_survey_order(mixed):
    s, d = mixed
    _select(d, ["G1"])
    d.move_selected(1)
    assert d.keys() == _keys(["T1", "T2", "G1", "G2", "T3"])
    _select(d, ["G2"])
    d.move_selected(-1)
    assert d.keys() == _keys(["T1", "T2", "G2", "G1", "T3"])
    d.accept()
    assert s.keys_on_grid("A") == _keys(["T1", "T2", "G2", "G1", "T3"])


class Canned:
    def __init__(self):
        self.seen = []
        self.lines = []

    def __call__(self, lines, should_stop):
        self.seen.append([ln.key for ln in lines])
        self.lines.extend(lines)
        results = {}
        axes = {}
        for ln in lines:
            results[ln.key] = LineResult(ln.key, "y", LineStatus.GRID, 0.12)
            axes[("y", ln.kind)] = AxisResult("y", 0.12, 0.01, 1, kind=ln.kind)
        return DestaggerResult(axes, results)


def test_measure_reads_gps_rows_and_fills_their_destagger(mixed, monkeypatch):
    s, d = mixed
    canned = Canned()
    monkeypatch.setattr(job_module, "measure_destagger", canned)
    _select(d, ["T1", "G1", "G2", "T2"])
    d.measure()
    assert spin_until(lambda: not d._measurer.busy)
    assert sorted(canned.seen[0]) == sorted(_keys(ORDER))  # every row on the grid is read
    gps = [ln for ln in canned.lines if ln.key in _keys(GPSES)]
    assert [ln.kind for ln in gps] == [GPS] * 2
    assert [ln.ruled.axis for ln in gps] == ["y", "y"]
    assert [d.edit_for(_k(n)).travel_shift for n in GPSES] == [0.12, 0.12]
    assert d.edit_for(_k("T1")).travel_shift == 0.12
    assert "GPS line(s) alone: Measure" not in d.status.text()
    assert GPS_SKIP.format(n=1, what="Measure") not in d.status.text()


def test_measure_with_only_gps_rows_selected_reads_them(mixed, monkeypatch):
    s, d = mixed
    canned = Canned()
    monkeypatch.setattr(job_module, "measure_destagger", canned)
    _select(d, ["G1", "G2"])
    d.measure()
    assert spin_until(lambda: not d._measurer.busy)
    assert sorted(canned.seen[0]) == sorted(_keys(ORDER))
    assert [d.edit_for(_k(n)).travel_shift for n in GPSES] == [0.12, 0.12]
    assert d.edit_for(_k("T1")).travel_shift is None  # not selected


def test_an_even_gps_row_is_measured_on_its_true_distance(mixed, tmp_path, monkeypatch):
    s, d0 = mixed
    kw = {"n_traces": WALK_N, "traces_per_metre": WALK_TPM, "grid_id": "A"}
    s.add_lines(
        [
            walked_gps_line(tmp_path / "raw", "C1.DZT", CARRIED_WALK, **kw),
            walked_gps_line(tmp_path / "raw", "C2.DZT", CARRIED_WALK, even=True, **kw),
        ]
    )
    d = EditLinesDialog(s, "A")
    try:
        assert d.edit_for(_k("C2")).seen.even is True
        canned = Canned()
        monkeypatch.setattr(job_module, "measure_destagger", canned)
        _select(d, ["C1", "C2"])
        d.measure()
        assert spin_until(lambda: not d._measurer.busy)
        by_key = {ln.key: ln for ln in canned.lines}
        true_line, even_line = by_key[_k("C1")], by_key[_k("C2")]
        assert true_line.ruled.carries.any()  # the carry is there to be dropped
        assert np.array_equal(even_line.ruled.distance, true_line.ruled.distance)
        assert np.array_equal(even_line.ruled.carries, true_line.ruled.carries)
    finally:
        d._measurer.shutdown()
        d.hide()
        d.deleteLater()


def _angled_gps(folder, name):
    # 30 degrees off the grid's y axis: a lon degree is shorter than a lat degree by cos(lat)
    east = 0.1 * np.tan(np.radians(30.0)) / np.cos(np.radians(LAT0)) / M_PER_DEG
    path = synthetic_gps_dzt(
        folder,
        name,
        [(t, LAT0 + t * 0.1 / M_PER_DEG, LON0 + t * east, 4) for t in (25, 175)],
        n_traces=200,
        traces_per_metre=10.0,
    )
    return open_gps(path, grid_id="A")


def test_gps_rows_at_an_angle_are_left_alone_with_a_note(mixed, tmp_path, monkeypatch):
    s, d0 = mixed
    s.add_lines([_angled_gps(tmp_path / "raw", "G3.DZT")])
    d = EditLinesDialog(s, "A")
    try:
        assert s.line_for_key(_k("G3")).ruled(s.site.frames["A"]) is None
        canned = Canned()
        monkeypatch.setattr(job_module, "measure_destagger", canned)
        _select(d, ["G1", "G3"])
        d.measure()
        assert spin_until(lambda: not d._measurer.busy)
        assert _k("G3") not in canned.seen[0] and _k("G1") in canned.seen[0]
        assert AT_AN_ANGLE.format(n=1) in d.status.text()
        assert d.edit_for(_k("G3")).travel_shift is None
    finally:
        d._measurer.shutdown()
        d.hide()
        d.deleteLater()


def _short_gps(folder, name):
    """Eight traces, 0.6 m north from the first to the last: under `MIN_VOTE_M`."""
    path = synthetic_gps_dzt(
        folder,
        name,
        [(0, LAT0, LON0, 4), (7, LAT0 + 0.6 / M_PER_DEG, LON0, 4)],
        n_traces=8,
        traces_per_metre=10.0,
    )
    return open_gps(path, grid_id="A")


def test_a_gps_row_too_short_for_the_ruler_is_named_apart_from_one_at_an_angle(
    mixed, tmp_path, monkeypatch
):
    s, d0 = mixed
    s.add_lines([_angled_gps(tmp_path / "raw", "G3.DZT"), _short_gps(tmp_path / "raw", "G4.DZT")])
    d = EditLinesDialog(s, "A")
    try:
        assert s.line_for_key(_k("G4")).ruled(s.site.frames["A"]) is None
        canned = Canned()
        monkeypatch.setattr(job_module, "measure_destagger", canned)
        _select(d, ["G1", "G3", "G4"])
        d.measure()
        assert spin_until(lambda: not d._measurer.busy)
        assert _k("G4") not in canned.seen[0] and _k("G1") in canned.seen[0]
        text = d.status.text()
        assert AT_AN_ANGLE.format(n=1) in text
        assert TOO_SHORT_TO_RULE.format(n=1) in text
        assert d.edit_for(_k("G4")).travel_shift is None
        assert d.edit_for(_k("G1")).travel_shift == 0.12
    finally:
        d._measurer.shutdown()
        d.hide()
        d.deleteLater()


def test_only_a_too_short_gps_row_selected_says_so(mixed, tmp_path, monkeypatch):
    s, d0 = mixed
    s.add_lines([_short_gps(tmp_path / "raw", "G4.DZT")])
    d = EditLinesDialog(s, "A")
    try:
        _select(d, ["G4"])
        d.measure()
        assert not d._measurer.busy
        assert d.status.text() == TOO_SHORT_TO_RULE.format(n=1)
        assert "angle" not in d.status.text()
    finally:
        d._measurer.shutdown()
        d.hide()
        d.deleteLater()


def test_spacing_toggled_while_measuring_keeps_the_result(mixed, monkeypatch):
    """Measure reads a GPS row at its projected positions whatever its Spacing, so a
    Spacing change mid-measure does not discard what it found."""
    s, d = mixed
    monkeypatch.setattr(job_module, "measure_destagger", Canned())
    _select(d, ["G1", "G2"])
    d.measure()
    assert d._measurer.busy
    d.table.cellWidget(d.keys().index(_k("G1")), COL_SPACING).setCurrentText("Even")
    assert d.edit_for(_k("G1")).even is True
    assert spin_until(lambda: not d._measurer.busy)
    assert d.status.text() != MEASURE_DISCARDED
    assert [d.edit_for(_k(n)).travel_shift for n in GPSES] == [0.12, 0.12]
    assert d.edit_for(_k("G1")).even is True  # the toggle is kept too


def test_a_gps_row_moved_to_another_grid_discards_the_result(mixed, monkeypatch):
    s, d = mixed
    canned = Canned()
    monkeypatch.setattr(job_module, "measure_destagger", canned)
    _select(d, ["G1", "G2"])
    d.measure()
    d.select_keys([_k("G2")])
    d.move_to("B")
    assert spin_until(lambda: not d._measurer.busy)
    assert d.status.text() == MEASURE_DISCARDED
    assert d.edit_for(_k("G1")).travel_shift is None


def test_applying_the_table_sets_the_gps_lines_destagger(mixed, monkeypatch):
    s, d = mixed
    monkeypatch.setattr(job_module, "measure_destagger", Canned())
    _select(d, ["G1", "G2"])
    d.measure()
    assert spin_until(lambda: not d._measurer.busy)
    d.accept()
    for n in GPSES:
        assert s.line_for_key(_k(n)).placement.travel_shift == pytest.approx(0.12)


def test_a_destagger_set_elsewhere_skips_that_row_and_applies_the_rest(mixed):
    s, d = mixed
    g1, t1 = _k("G1"), _k("T1")
    d.edit_for(g1)  # present
    row = d.keys().index(g1)
    d.table.item(row, COL_LABEL).setText("renamed")
    _select(d, ["T1"])
    d.set_destagger(0.3)
    s.line_corrections.set_travel_shift([g1], 0.2)
    d.accept()
    assert d.outcome.changed == (t1,)
    assert [x.key for x in d.outcome.skipped] == [g1]
    assert "G1 changed elsewhere" in d.outcome.message()
    assert s.line_for_key(g1).placement.label != "renamed"
    assert s.line_for_key(t1).placement.travel_shift == pytest.approx(0.3)


def test_a_gps_rows_length_does_not_include_its_destagger(mixed, tmp_path):
    s, d = mixed
    r = d.keys().index(_k("G1"))
    unshifted = _cell(d, r, COL_LENGTH)
    (tmp_path / "other").mkdir()
    other = SiteSession()
    other.new_site(tmp_path / "other")
    other.set_site_crs(CRS)
    other.add_grid(GA)
    other.add_lines([_gps(tmp_path / "other" / "raw", "G1.DZT", LON0, travel_shift=0.3)])
    d2 = EditLinesDialog(other, "A")
    try:
        assert other.line_for_key(_k("G1")).placement.travel_shift == 0.3
        assert _cell(d2, 0, COL_LENGTH) == unshifted
    finally:
        d2.hide()
        d2.deleteLater()


def test_typing_into_a_gps_rows_read_only_cell_goes_back_to_the_dash(mixed):
    s, d = mixed
    r = d.keys().index(_k("G1"))
    for c in (COL_OFFSET, COL_DIR, COL_START, COL_SCALE):
        d.table.item(r, c).setText("7")
        assert _cell(d, r, c) == "—"
    assert d.edit_for(_k("G1")).label is None
    assert d.status.text() == ""


def test_measure_with_a_moved_tape_row_and_a_gps_row_reads_the_gps_row(mixed, monkeypatch):
    s, d = mixed
    canned = Canned()
    monkeypatch.setattr(job_module, "measure_destagger", canned)
    d.select_keys([_k("T1")])
    d.move_to("B")
    _select(d, ["T1", "G1"])
    d.measure()
    assert spin_until(lambda: not d._measurer.busy)
    assert _k("T1") not in canned.seen[0] and _k("G1") in canned.seen[0]
    assert d.edit_for(_k("G1")).travel_shift == 0.12
    assert d.edit_for(_k("T1")).travel_shift is None


# ---- M17c (#134): a GPS row at 60 traces a metre -------------------------------------------------
def _fine_gps(folder, name, lon=LON0):
    """A GPS line at 60 traces a metre: its usual step is 1/60 m, so automatic is 0.17 m."""
    path = synthetic_gps_dzt(
        folder,
        name,
        [(t, LAT0 + t / 60.0 / M_PER_DEG, lon, 4) for t in (0, 199)],
        n_traces=200,
        traces_per_metre=60.0,
    )
    return open_gps(path, grid_id="A")


@pytest.fixture
def fine(qgis_app, tmp_path):
    s = SiteSession()
    s.new_site(tmp_path)
    s.set_site_crs(CRS)
    s.add_grid(GA)
    raw = tmp_path / "raw"
    s.add_lines([_tape(raw, "T1.DZT", 0), _fine_gps(raw, "G1.DZT")])
    dialog = EditLinesDialog(s, "A")
    yield s, dialog
    dialog._measurer.shutdown()
    dialog.hide()
    dialog.deleteLater()


def test_edit_lines_has_no_gap_over_column(fine):
    s, d = fine
    heads = [d.table.horizontalHeaderItem(c).text() for c in range(d.table.columnCount())]
    assert heads == [
        "Label",
        "Kind",
        "Offset (m)",
        "Dir",
        "Line start (m)",
        "Grid",
        "Spacing",
        "Smooth (m)",
        "Traces",
        "Length (m)",
        "Scale",
        "Destagger (m)",
        "Picks",
        "Note",
    ]
    assert not hasattr(d, "gap_spin") and not hasattr(d, "set_gap_button")


# ---- Spacing (W4): True distance or Even, per GPS line ----


def _spacing_text(d, key):
    return d.table.cellWidget(d.keys().index(key), COL_SPACING).currentText()


def test_the_spacing_column_has_a_tooltip(fine):
    s, d = fine
    head = d.table.horizontalHeaderItem(COL_SPACING)
    assert head.text() == "Spacing" and head.toolTip() == SPACING_TIP
    assert _spacing_text(d, _k("G1")) == "True distance"
    r = d.keys().index(_k("T1"))
    item = d.table.item(r, COL_SPACING)
    assert item.text() == "—" and item.toolTip() == SPACING_TIP
    assert not item.flags() & Qt.ItemFlag.ItemIsEditable
    assert d.table.cellWidget(r, COL_SPACING) is None


def test_picking_even_marks_the_cell_and_saves(fine):
    s, d = fine
    key = _k("G1")
    r = d.keys().index(key)
    d.table.cellWidget(r, COL_SPACING).setCurrentText("Even")
    assert d.edit_for(key).even is True
    assert CHANGED.name() in d.table.cellWidget(r, COL_SPACING).styleSheet()
    d.accept()
    assert s.line_for_key(key).placement.even is True
    d2 = EditLinesDialog(s, "A")
    try:
        assert _spacing_text(d2, key) == "Even"
        d2.table.cellWidget(d2.keys().index(key), COL_SPACING).setCurrentText("True distance")
        d2.accept()
    finally:
        d2._measurer.shutdown()
        d2.hide()
        d2.deleteLater()
    assert s.line_for_key(key).placement.even is False


def test_bulk_spacing_acts_on_gps_rows_and_skips_tape_rows(mixed):
    s, d = mixed
    tape_before = {k: d.edit_for(_k(k)) for k in ("T1", "T2")}
    _select(d, ["T1", "G1", "G2", "T2"])
    d.even_spacing_button.click()
    assert d.status.text() == SPACING_SKIP.format(n=2)
    assert SPACING_SKIP == "Left {n} tape line(s) alone: Spacing applies to GPS lines only."
    assert [d.edit_for(_k(n)).even for n in GPSES] == [True, True]
    assert {k: d.edit_for(_k(k)) for k in tape_before} == tape_before
    assert [_spacing_text(d, _k(n)) for n in GPSES] == ["Even", "Even"]
    d.true_spacing_button.click()
    assert [_spacing_text(d, _k(n)) for n in GPSES] == ["True distance"] * 2
    _select(d, ["G1", "G2"])
    d.even_spacing_button.click()
    assert "tape" not in d.status.text()


def test_even_spacing_reaches_the_profile_and_migration_and_back(qgis_app, tmp_path):
    from nsgeo_qgis.ui.profile_dock import ProfileDock

    s = SiteSession()
    dock = ProfileDock(s)
    dock.resize(900, 360)
    dock.show()
    s.new_site(tmp_path)
    s.set_site_crs(CRS)
    s.add_grid(GA)
    metres = {0: 0.0, 99: 9.9, 100: 11.0, 199: 20.9}
    track = [(t, LAT0 + m / M_PER_DEG, LON0, 4) for t, m in metres.items()]
    path = synthetic_gps_dzt(tmp_path / "raw", "G1.DZT", track, n_traces=200, traces_per_metre=10.0)
    line = open_gps(path, grid_id="A")
    s.add_lines([line])
    key = s.keys()[0]
    s.open_line(key)
    s.set_profiles(key, line.load())
    assert dock.view.transform.axis is not None
    assert s.stack_for(key).source.trace_x_m is not None
    d = EditLinesDialog(s, "A")
    try:
        d.table.cellWidget(d.keys().index(key), COL_SPACING).setCurrentText("Even")
        d.accept()
        assert dock.view.transform.axis is None
        assert s.stack_for(key).source.trace_x_m is None  # migration at the even dx
    finally:
        d._measurer.shutdown()
        d.hide()
        d.deleteLater()
    d = EditLinesDialog(s, "A")
    try:
        d.table.cellWidget(d.keys().index(key), COL_SPACING).setCurrentText("True distance")
        d.accept()
        assert dock.view.transform.axis is not None
        assert s.stack_for(key).source.trace_x_m is not None
    finally:
        d._measurer.shutdown()
        d.hide()
        d.deleteLater()
        dock.hide()
        dock.deleteLater()


def test_even_spacing_survives_save_and_reopen(fine):
    s, d = fine
    key = _k("G1")
    d.table.cellWidget(d.keys().index(key), COL_SPACING).setCurrentText("Even")
    d.accept()
    s.save()
    again = SiteSession()
    again.open_site(s.json_path)
    assert again.line_for_key(key).placement.even is True
    d3 = EditLinesDialog(again, "A")
    try:
        assert _spacing_text(d3, key) == "Even"
    finally:
        d3._measurer.shutdown()
        d3.hide()
        d3.deleteLater()


def _spacing_rows(d):
    return {
        _k_name: d.table.cellWidget(r, COL_SPACING) is not None
        for r, _k_name in enumerate(n.split("/")[-1].split(".")[0] for n in list(d.keys()))
    }


def test_spacing_boxes_follow_their_rows_when_a_row_moves(mixed):
    s, d = mixed
    assert _spacing_rows(d) == {"T1": False, "G1": True, "T2": False, "G2": True, "T3": False}
    _select(d, ["G1"])
    d.up_button.click()
    assert d.keys()[0] == _k("G1")
    assert _spacing_rows(d) == {"G1": True, "T1": False, "T2": False, "G2": True, "T3": False}
    # setting Spacing on the moved GPS row changes that line, not a tape row
    d.table.cellWidget(0, COL_SPACING).setCurrentText("Even")
    assert d.edit_for(_k("G1")).even is True
    assert d.edit_for(_k("G2")).even is None
    assert all(not isinstance(d.edit_for(_k(n)), TrackEdit) for n in TAPES)
    assert d.table.cellWidget(1, COL_SPACING) is None  # T1 now sits where G1 was
    assert _spacing_text(d, _k("G1")) == "Even"
    # and the other way, to the bottom
    _select(d, ["G1"])
    for _ in range(4):
        d.down_button.click()
    assert d.keys()[-1] == _k("G1")
    assert _spacing_rows(d)["G1"] is True and sum(_spacing_rows(d).values()) == 2
    assert _spacing_text(d, _k("G1")) == "Even"


def _is_greyed(item) -> bool:
    return (
        not item.flags() & Qt.ItemFlag.ItemIsEditable
        and item.foreground().color() == QColor(Qt.GlobalColor.gray)
        and item.toolTip() != ""
    )


def test_tape_rows_grey_spacing_and_keep_it_when_rows_move(mixed):
    s, d = mixed
    for name in TAPES:
        r = d.keys().index(_k(name))
        item = d.table.item(r, COL_SPACING)
        assert item.text() == "—" and _is_greyed(item)
    # move a GPS row to the top, then to the bottom: every tape row stays greyed, GPS rows live
    _select(d, ["G1"])
    d.up_button.click()
    for _ in range(4):
        d.down_button.click()
    for name in TAPES:
        r = d.keys().index(_k(name))
        assert _is_greyed(d.table.item(r, COL_SPACING))


@pytest.mark.skipif(len(GPS_LINES) != 60, reason="needs Grid 1 in tests/data/local/with-dzg")
def test_measure_on_a_gps_grid_real(qgis_app, tmp_path):
    to_xy = None
    lines = []
    for path in GPS_LINES:
        header = read_header(path)
        log = read_dzg(dzg_for(path), trace_count(path, header))
        if to_xy is None:
            to_xy = local_xy(*next((f.lat, f.lon) for f in log.fixes if f.quality == 4))
        placement = dataclasses.replace(track_from_log(log, to_xy, CRS), grid_id="g")
        lines.append(Line.open(path, placement))
    tracks = [ln.trace_coords({}) for ln in lines]
    grid = fit_frame(tracks, 0.5).as_grid("g", CRS, 0.5)
    session = SiteSession()
    session.new_site(tmp_path)
    session.set_site_crs(CRS)
    session.add_grid(grid)
    session.add_lines(lines)
    dialog = EditLinesDialog(session, "g")
    try:
        dialog.table.selectAll()
        dialog.measure()
        assert spin_until(lambda: not dialog._measurer.busy, 120_000), dialog.status.text()
        rows = dialog.keys()
        assert all(dialog.edit_for(k).travel_shift is not None for k in rows)
    finally:
        dialog._measurer.shutdown()
        dialog.hide()
        dialog.deleteLater()


def test_chips_say_which_selected_lines_each_control_reaches(mixed):
    s, d = mixed
    _select(d, ORDER)
    assert d.chips["scale"].text() == "3 of 5 · skips G1 and G2 (GPS)"
    assert d.chips["spacing"].text() == "2 of 5 · skips 3 lines (tape)"
    assert d.chips["smooth"].text() == "0 of 5 · skips 3 lines (tape), G1 and G2 (RTK)"
    assert not d.smooth_box.isEnabled()
    assert d.chips["measure"].text() == "fills 5 of 5 · compares all 5 lines"


def test_a_control_that_reaches_no_selected_line_is_disabled_but_still_explained(mixed):
    s, d = mixed
    _select(d, ["T1"])
    assert d.chips["spacing"].property("tone") == NONE
    assert not d.true_spacing_button.isEnabled()
    assert not d.even_spacing_button.isEnabled()
    assert d.chips["spacing"].text()
    assert d.help_labels["spacing"].text() == HELP["spacing"]
    assert d.flip_button.isEnabled()
    _select(d, ["T1", "G1"])
    assert d.true_spacing_button.isEnabled()


def test_the_up_and_down_buttons_stay_disabled_at_the_ends_of_the_table(mixed):
    s, d = mixed
    _select(d, ["T1"])
    assert not d.up_button.isEnabled()
    assert d.down_button.isEnabled()


def test_measure_stays_pressable_while_it_runs_with_nothing_selected(mixed, monkeypatch):
    s, d = mixed
    monkeypatch.setattr(type(d._measurer), "busy", property(lambda self: True))
    d.table.clearSelection()
    d._update_panel()
    assert d.panel.isEnabled()
    assert d.measure_button.isEnabled()
    assert d.measure_button.text() == "Stop"


def test_the_measure_chip_names_a_gps_line_at_an_angle_or_too_short(mixed, tmp_path):
    s, d0 = mixed
    raw = tmp_path / "raw"
    s.add_lines([_angled_gps(raw, "ANG.DZT"), _short_gps(raw, "SHORT.DZT")])
    d = EditLinesDialog(s, "A")
    try:
        _select(d, ["ANG"])
        assert d.chips["measure"].text().startswith("fills 0 of 1 · compares all 5 lines")
        assert "ANG (at an angle)" in d.chips["measure"].text()
        _select(d, ["SHORT"])
        assert "SHORT (too short to rule)" in d.chips["measure"].text()
        assert d._gps_measure_skip(_k("ANG"), s.site.frames) == "at an angle"
        assert d._gps_measure_skip(_k("SHORT"), s.site.frames) == "too short to rule"
        assert d._gps_measure_skip(_k("G1"), s.site.frames) == ""
    finally:
        d._measurer.shutdown()
        d.deleteLater()


def test_the_measure_chip_leaves_out_a_row_that_now_sits_on_another_grid(mixed):
    s, d = mixed
    _select(d, ["T1", "G1"])
    d.move_to("B")
    _select(d, ORDER)
    text = d.chips["measure"].text()
    assert text.startswith("fills 3 of 5 · compares all 3 lines")
    assert "G1 (on another grid)" in text
