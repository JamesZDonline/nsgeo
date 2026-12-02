"""Trim traces on the profile (#241): the button, its strip, the outlines and the drags.

The suggestions are faked (`find_repeats` patched) except in the real-data test, which reads
tests/data/local and asserts only trace numbers and counts.
"""

from __future__ import annotations

import dataclasses
import time

import numpy as np
import pytest
from nsgeo.geometry import gap_steps, track_from_log
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.io import dzg_for, read_dzg, read_header, trace_count
from nsgeo.model import Line, Trim
from nsgeo.processing import build_step
from nsgeo.suggest import Suggestion
from nsgeo_qgis import suggestions as suggestions_mod
from nsgeo_qgis.session import SiteSession, source_radargram
from nsgeo_qgis.ui import profile_dock as profile_dock_mod
from nsgeo_qgis.ui.profile_dock import ProfileDock
from nsgeo_qgis.ui.profile_view import NO_DATA_HATCH, ProfileView, TrimRow
from nsgeo_qgis.ui.trace_axis import TraceAxis
from nsgeo_qgis.ui.trim_strip import StripRow, TrimStrip
from plugin_testing import (
    CRS,
    LAT0,
    LON0,
    M_PER_DEG,
    open_gps,
    send_hover,
    send_move_while_pressed,
    synthetic_dzt,
    synthetic_gps_dzt,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
from qgis.PyQt.QtGui import QMouseEvent, QWheelEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QMessageBox
from tests.dzg_data import local_xy
from tests.real_data import GPS_LINES

N = 60
REASON = "10 near-identical traces"
FAKE = Suggestion(20, 29, REASON)
LEFT = Qt.MouseButton.LeftButton
NO_MOD = Qt.KeyboardModifier.NoModifier
GRID = Grid("A", (500.0, 700.0), 12.0, 5.0, 11.0, CRS, 0.5)
FOOT = (
    "Drag across the profile to mark traces of your own. Drag an outline's edge to move it; "
    "it snaps to whole traces."
)
ORANGE = (0xE0, 0x8A, 0x00)


@pytest.fixture
def fake_suggestions(monkeypatch):
    monkeypatch.setattr(suggestions_mod, "find_repeats", lambda *a, **k: [FAKE])


@pytest.fixture
def bare(qgis_app, tmp_path, fake_suggestions):
    session = SiteSession()
    dock = ProfileDock(session)
    dock.resize(900, 460)
    dock.show()
    session.new_site(tmp_path)
    session.set_site_crs(CRS)
    session.add_grid(GRID)
    yield session, dock, tmp_path
    dock.close_suggestions()
    dock.hide()
    dock.deleteLater()


@pytest.fixture
def plugin(fake_iface, tmp_path, answer_modal, fake_suggestions):
    import nsgeo_qgis

    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    s = plugin.session
    s.new_site(tmp_path)
    s.add_grid(GRID)
    _open(s, _tape(tmp_path))
    try:
        yield plugin
    finally:
        plugin.unload()


def _tape(tmp_path, name="FILE__001.DZT"):
    path = synthetic_dzt(tmp_path / "raw", name, n_traces=N, traces_per_metre=10.0)
    return Line.open(path, GridPlacement("A", "y", 1.0, 0.0, 1, "one"))


def _gps(tmp_path):
    track = [(t, LAT0 + t * 0.1 / M_PER_DEG, LON0, 4) for t in (0, N - 1)]
    path = synthetic_gps_dzt(
        tmp_path / "raw", "FILE__002.DZT", track, n_traces=N, traces_per_metre=10.0
    )
    return open_gps(path)


def _open(session, line):
    session.add_lines([line])
    key = session.keys()[-1]
    session.open_line(key)
    session.set_profiles(key, line.load())
    return key


def _settled(dock, key, seconds=60.0):
    """Wait until the dock's suggestion service has measured `key`."""
    service = dock.suggestion_service
    end = time.monotonic() + seconds
    while service.suggestions(key) is None and time.monotonic() < end:
        service.settle(0.2)
        QCoreApplication.processEvents()
    assert service.suggestions(key) is not None, "the suggestions never landed"
    QCoreApplication.processEvents()


def _trim_on(dock, key):
    dock.trim_button.click()
    assert dock.trim_button.isChecked()
    _settled(dock, key)


def _pos(view, x, y):
    r = view.image_rect()
    return QPoint(r.left() + round(x), r.top() + round(y))


def _x(view, trace):
    """Local x of a trace boundary (no trace axis while trimming)."""
    return view.transform.x_of_trace(float(trace))


def _drag(view, x0, x1, y=100.0):
    QTest.mousePress(view, LEFT, NO_MOD, _pos(view, x0, y))
    mid = (x0 + x1) / 2
    send_move_while_pressed(view, _pos(view, mid, y), LEFT)
    send_move_while_pressed(view, _pos(view, x1, y), LEFT)
    QTest.mouseRelease(view, LEFT, NO_MOD, _pos(view, x1, y))


def _orange_pixels(view):
    shot = view.grab_image()
    r = view.image_rect()
    found = 0
    for x in range(r.left(), r.right(), 1):
        for y in range(r.top() + 30, r.bottom(), 25):
            c = shot.pixelColor(x, y)
            if (c.red(), c.green(), c.blue()) == ORANGE:
                found += 1
    return found


# ---- modes ---------------------------------------------------------------------------


def test_trim_traces_turns_pick_and_velocity_off(plugin):
    dock = plugin.profile_dock
    plugin.act_pick.setChecked(True)
    plugin.act_pick.triggered.emit(True)
    assert dock.view._pick_mode
    dock.trim_button.click()
    assert dock.trim_button.isChecked()
    assert not plugin.act_pick.isChecked() and not dock.view._pick_mode
    dock.trim_button.click()
    plugin.act_velocity.setChecked(True)
    plugin.act_velocity.triggered.emit(True)
    assert not dock.velocity_strip.isHidden()
    dock.trim_button.click()
    assert not plugin.act_velocity.isChecked() and not dock.view._velocity_mode
    assert dock.velocity_strip.isHidden() and not dock.trim_strip.isHidden()


def test_pick_and_velocity_turn_trim_traces_off(plugin):
    dock = plugin.profile_dock
    seen = []
    dock.trim_mode_changed.connect(seen.append)
    dock.trim_button.click()
    assert not dock.trim_strip.isHidden() and dock.view.trim_mode
    plugin.act_pick.setChecked(True)
    plugin.act_pick.triggered.emit(True)
    assert not dock.trim_button.isChecked() and not dock.view.trim_mode
    assert dock.trim_strip.isHidden()
    dock.trim_button.click()
    plugin.act_velocity.setChecked(True)
    plugin.act_velocity.triggered.emit(True)
    assert not dock.trim_button.isChecked() and dock.trim_strip.isHidden()
    assert not dock.velocity_strip.isHidden()
    assert seen == [True, False, True, False]


def test_button_sits_after_one_to_one_and_is_off_with_no_line(bare):
    session, dock, tmp_path = bare
    assert dock.trim_button.text() == "Trim traces"
    assert dock.trim_button.isCheckable()
    assert not dock.trim_button.isEnabled()
    layout = dock.widget().layout().itemAt(0).layout()  # the panel's own bar
    widgets = [layout.itemAt(i).widget() for i in range(layout.count())]
    assert widgets.index(dock.trim_button) == widgets.index(dock.one_to_one_button) + 1
    _open(session, _tape(tmp_path))
    assert dock.trim_button.isEnabled()


def test_button_disabled_on_a_cut(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _trim_on(dock, key)
    cut = session.add_cut("A", [(1.0, 1.0), (4.0, 1.0)])
    session.open_line(cut)
    assert not dock.trim_button.isEnabled()
    assert not dock.trim_button.isChecked()
    assert dock.trim_strip.isHidden() and dock.view.trim_rows == []
    session.open_line(key)
    assert dock.trim_button.isEnabled() and not dock.trim_button.isChecked()


# ---- drawing ---------------------------------------------------------------------------


def test_a_gps_line_is_one_column_per_trace_while_on(bare):
    session, dock, tmp_path = bare
    key = _open(session, _gps(tmp_path))
    assert isinstance(dock.view.transform.axis, TraceAxis)
    x_m = np.array(session.stack_for(key).source.trace_x_m, dtype=float)

    def unchanged():
        np.testing.assert_array_equal(session.stack_for(key).source.trace_x_m, x_m)
        line = session.line_for_key(key)
        np.testing.assert_array_equal(source_radargram(line, line.load()[0]).trace_x_m, x_m)

    _trim_on(dock, key)
    assert dock.view.transform.axis is None
    assert dock.view.transform.n_traces == N
    unchanged()
    dock.trim_button.click()
    assert isinstance(dock.view.transform.axis, TraceAxis)
    unchanged()


def test_the_strip_floats_over_the_profile_and_never_resizes_it(bare):
    # Walkthrough F2: the strip covers the bottom of the profile instead of taking room
    # from it, so turning Trim traces on and off never changes the view's size or scale.
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    QCoreApplication.processEvents()
    view, strip = dock.view, dock.trim_strip
    size, transform = view.size(), view.transform
    _trim_on(dock, key)
    QCoreApplication.processEvents()
    assert strip.isVisible()
    assert view.size() == size
    assert view.transform == transform
    # On the view, over the bottom of the image, the image's width, above the distance axis,
    # with its own background so the rows read over the radargram.
    assert strip.parentWidget() is view
    r = view.image_rect()
    g = strip.geometry()
    assert (g.left(), g.width(), g.bottom()) == (r.left(), r.width(), r.bottom())
    assert 0 < g.height() < r.height()
    assert strip.autoFillBackground()
    dock.trim_button.click()
    QCoreApplication.processEvents()
    assert not strip.isVisible()
    assert view.size() == size
    assert view.transform == transform


def test_the_strip_keeps_a_gps_lines_view_size(bare):
    session, dock, tmp_path = bare
    key = _open(session, _gps(tmp_path))
    QCoreApplication.processEvents()
    view = dock.view
    size = view.size()
    pixels = (view.transform.width, view.transform.height)
    _trim_on(dock, key)
    QCoreApplication.processEvents()
    assert view.size() == size
    assert (view.transform.width, view.transform.height) == pixels


def test_the_strip_follows_its_rows_and_the_view(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _trim_on(dock, key)
    QCoreApplication.processEvents()
    strip, view = dock.trim_strip, dock.view
    one = strip.height()
    session.trim(key, Trim(45, 45, "yours"))
    QCoreApplication.processEvents()
    assert strip.height() > one  # a second row
    dock.resize(800, 520)
    QCoreApplication.processEvents()
    r = view.image_rect()
    assert (strip.x(), strip.width(), strip.geometry().bottom()) == (
        r.left(),
        r.width(),
        r.bottom(),
    )


def _send_wheel(widget, local, dy=120):
    """A wheel notch at `local` on `widget`, through the application so it propagates."""
    pos = QPointF(local)
    glob = QPointF(widget.mapToGlobal(local))
    event = QWheelEvent(
        pos,
        glob,
        QPoint(0, 0),
        QPoint(0, dy),
        Qt.MouseButton.NoButton,
        NO_MOD,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QCoreApplication.sendEvent(widget, event)


def _send_mouse(widget, kind, local, button, buttons):
    glob = QPointF(widget.mapToGlobal(local))
    event = QMouseEvent(kind, QPointF(local), glob, button, buttons, NO_MOD)
    QCoreApplication.sendEvent(widget, event)


def test_a_wheel_over_a_short_strip_zooms_the_profile(bare):
    # Fix round 1: the strip covers up to half the picture, so zoom-at-pointer must still
    # work over it while its list has nothing to scroll. Qt hands a real wheel on a label or
    # the frame up to the strip when they do not use it, so the strip is where it arrives
    # (Qt does not propagate a synthetic wheel, so the test sends it there).
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _trim_on(dock, key)
    QCoreApplication.processEvents()
    view, strip = dock.view, dock.trim_strip
    old = view.transform
    at = strip.title_label.mapTo(strip, QPoint(40, 5))
    x = strip.mapTo(view, at).x() - view.image_rect().left()
    _send_wheel(strip, at)
    t = view.transform
    assert t.trace_hi - t.trace_lo < old.trace_hi - old.trace_lo
    assert t.time_hi - t.time_lo < old.time_hi - old.time_lo
    # Zoomed at the pointer: the trace under it stays under it.
    assert t.trace_of_x(x) == pytest.approx(old.trace_of_x(x))


def test_a_long_strip_list_keeps_the_wheel(bare, monkeypatch):
    monkeypatch.setattr(
        suggestions_mod,
        "find_repeats",
        lambda *a, **k: [Suggestion(2 + 8 * i, 6 + 8 * i, REASON) for i in range(6)],
    )
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _trim_on(dock, key)
    QCoreApplication.processEvents()
    view, strip = dock.view, dock.trim_strip
    bar = strip._scroll.verticalScrollBar()
    assert bar.maximum() > 0
    t = view.transform
    _send_wheel(strip._scroll.viewport(), QPoint(20, 10), dy=-120)
    assert bar.value() > 0
    assert view.transform is t


def test_a_middle_drag_over_the_strip_pans_the_profile(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _trim_on(dock, key)
    QCoreApplication.processEvents()
    view, strip = dock.view, dock.trim_strip
    t = view.transform
    view.transform = t.with_window(20.0, 40.0, t.time_lo, t.time_hi)
    lo = view.transform.trace_lo
    label = strip.title_label
    mid, none = Qt.MouseButton.MiddleButton, Qt.MouseButton.NoButton
    _send_mouse(label, QEvent.Type.MouseButtonPress, QPoint(200, 5), mid, mid)
    _send_mouse(label, QEvent.Type.MouseMove, QPoint(120, 5), none, mid)
    _send_mouse(label, QEvent.Type.MouseButtonRelease, QPoint(120, 5), mid, none)
    assert view.transform.trace_lo != lo


def test_a_left_press_on_the_strip_never_reaches_the_profile(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _trim_on(dock, key)
    QCoreApplication.processEvents()
    dock.view.set_trim_rows(dock.view.trim_rows, 0)
    left = Qt.MouseButton.LeftButton
    _send_mouse(dock.trim_strip.foot_label, QEvent.Type.MouseButtonPress, QPoint(5, 5), left, left)
    _send_mouse(
        dock.trim_strip.foot_label,
        QEvent.Type.MouseButtonRelease,
        QPoint(5, 5),
        left,
        Qt.MouseButton.NoButton,
    )
    assert dock.view.trim_selected == 0


def _overlaid(qgis_app, width, height, rows):
    """A bare view with a strip of `rows` rows over it, shown at `width` x `height`."""
    view = ProfileView()
    strip = TrimStrip(view)
    view.set_bottom_overlay(strip)
    strip.set_rows(
        [StripRow(10 * i, 10 * i + 5, "suggested", "spin", REASON) for i in range(rows)], None, ""
    )
    view.resize(width, height)
    view.show()
    strip.show()
    view.place_overlay()
    QCoreApplication.processEvents()
    return view, strip


@pytest.mark.parametrize("width", [400, 1400])
def test_the_foot_text_is_never_clipped(qgis_app, width):
    view, strip = _overlaid(qgis_app, width, 700, 1)
    try:
        foot = strip.foot_label
        assert foot.height() >= foot.heightForWidth(foot.width())
        assert foot.geometry().bottom() < strip.height()
        # No more room than it needs: at most a line of slack.
        assert strip.height() <= strip.heightForWidth(strip.width()) + 1
    finally:
        view.deleteLater()


def test_the_strip_is_at_most_half_the_image_and_its_rows_scroll(qgis_app):
    view, strip = _overlaid(qgis_app, 900, 360, 4)
    try:
        r = view.image_rect()
        assert strip.height() <= r.height() // 2
        foot = strip.foot_label
        assert foot.height() >= foot.heightForWidth(foot.width())  # the foot still reads
        scroll = strip._scroll
        assert scroll.height() >= strip.rows()[0].sizeHint().height()  # at least a row
        assert scroll.verticalScrollBar().maximum() > 0  # the rest scroll
    finally:
        view.deleteLater()


def test_a_capped_list_still_shows_the_selected_row(qgis_app):
    # Fix round 2: rows rebuilt with the last one selected (a Trim or Undo, an edge drag) are
    # laid out at the list's full height, then the cap shrinks the list; the selected row
    # must still be in sight.
    view, strip = _overlaid(qgis_app, 900, 360, 4)
    try:
        rows = [
            StripRow(10 * i, 10 * i + 5, "trimmed" if i == 0 else "suggested", "spin", REASON)
            for i in range(4)
        ]
        strip.set_rows(rows, 3, "")
        view.place_overlay()
        QCoreApplication.processEvents()
        port = strip._scroll.viewport()
        row = strip.rows()[3]
        top = row.mapTo(port, QPoint(0, 0)).y()
        assert strip._scroll.verticalScrollBar().maximum() > 0  # the list is capped
        assert top >= 0 and top + row.height() <= port.height()
    finally:
        view.deleteLater()


def test_a_carry_marks_nothing_when_the_line_has_no_trace_axis(bare, monkeypatch):
    # Fix round 1: a distance no trace axis can be made from draws with no gaps, so there
    # is nothing to mark.
    session, dock, tmp_path = bare

    def refuse(distance):
        raise ValueError("a trace axis needs a distance that never turns back")

    monkeypatch.setattr(profile_dock_mod.TraceAxis, "from_distance", staticmethod(refuse))
    key = _open(session, _carried(tmp_path))
    assert dock.view.transform.axis is None
    _trim_on(dock, key)
    assert dock.view.carry_marks == []


def test_the_readout_clears_when_the_pointer_enters_the_strip(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _trim_on(dock, key)
    QCoreApplication.processEvents()
    view = dock.view
    send_hover(view, _pos(view, 100.0, 40.0))
    assert view.readout_text() != ""
    QCoreApplication.sendEvent(dock.trim_strip, QEvent(QEvent.Type.Enter))
    assert view.readout_text() == ""


def _carried(tmp_path, *, even=False):
    """A GPS line carried between traces 39 and 40: 2.1 m of GPS for one wheel step."""
    metres = {0: 0.0, 39: 3.9, 40: 6.0, N - 1: 7.9}
    track = [(t, LAT0 + m / M_PER_DEG, LON0, 4) for t, m in metres.items()]
    path = synthetic_gps_dzt(
        tmp_path / "raw", "FILE__003.DZT", track, n_traces=N, traces_per_metre=10.0
    )
    line = open_gps(path)
    if even:
        line = dataclasses.replace(line, placement=dataclasses.replace(line.placement, even=True))
    return line


def _gap_boundaries(line):
    return [int(i) + 1 for i in np.flatnonzero(gap_steps(line.distance_along()))]


def test_carries_stay_marked_while_trimming(bare):
    # Walkthrough F3: one column per trace hides the carry's gap, so a thin marker in the gap
    # hatch's colour sits on the boundary between the traces either side of each gap step.
    session, dock, tmp_path = bare
    line = _carried(tmp_path)
    marks = _gap_boundaries(line)
    assert marks == [40]
    key = _open(session, line)
    view = dock.view
    assert view.carry_marks == []  # drawn at true distance: the gap shows as a gap
    _trim_on(dock, key)
    QCoreApplication.processEvents()
    assert view.carry_marks == marks
    shot = view.grab_image()
    r = view.image_rect()
    x = r.left() + round(view.transform.x_of_trace(40.0))
    hatch = (NO_DATA_HATCH.red(), NO_DATA_HATCH.green(), NO_DATA_HATCH.blue())
    for y in (r.top() + 2, r.top() + 40, r.top() + 120):  # full height, above the strip
        c = shot.pixelColor(x, y)
        assert (c.red(), c.green(), c.blue()) == hatch, (x, y)
    # Thin: a column two pixels off is the radargram, not the marker.
    c = shot.pixelColor(x + 3, r.top() + 40)
    assert (c.red(), c.green(), c.blue()) != hatch
    dock.trim_button.click()
    assert view.carry_marks == []


def test_no_carry_marks_on_a_tape_line_or_an_even_one(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _trim_on(dock, key)
    assert dock.view.carry_marks == []
    dock.trim_button.click()
    key = _open(session, _carried(tmp_path, even=True))
    _trim_on(dock, key)
    assert dock.view.carry_marks == []


def test_outlines_show_only_while_on(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    QCoreApplication.processEvents()
    assert dock.view.trim_rows == []
    assert _orange_pixels(dock.view) == 0
    _trim_on(dock, key)
    assert dock.view.trim_rows == [TrimRow(20, 29, "suggested")]
    assert _orange_pixels(dock.view) > 0
    dock.trim_button.click()
    assert dock.view.trim_rows == []
    assert _orange_pixels(dock.view) == 0


def test_an_outline_is_at_least_eight_pixels_wide(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    session.trim(key, Trim(40, 40, "yours"))
    _trim_on(dock, key)
    rows = dock.view.trim_rows
    index = rows.index(TrimRow(40, 40, "trimmed"))
    a, b = dock.view.trim_row_span(index)
    assert b - a >= 8.0


# ---- the strip -------------------------------------------------------------------------


def test_strip_rows_and_copy(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _trim_on(dock, key)
    strip = dock.trim_strip
    assert strip.title_label.text() == "Traces to trim on this line"
    assert strip.count_label.text() == "1 to check"
    assert strip.foot_label.text() == FOOT
    (row,) = strip.rows()
    assert row.state_label.text() == "Suggested · Spin filler"
    assert row.range_label.text() == "traces 20–29"
    assert row.reason_label.text() == REASON
    assert [b.text() for b in row.buttons()] == ["Trim", "Not filler"]
    # Walkthrough F4: the buttons say what they mean.
    assert row.button("Trim").toolTip() == "Trim these traces: leave them out of everything"
    assert row.button("Not filler").toolTip() == (
        "These traces are real data: keep them and stop suggesting them"
    )
    row.button("Trim").click()
    (row,) = strip.rows()
    assert row.state_label.text() == "Trimmed · Spin filler"
    assert [b.text() for b in row.buttons()] == ["Undo"]
    assert strip.count_label.text() == "all decided"
    session.trim(key, Trim(45, 45, "yours"))
    rows = strip.rows()
    assert [r.state_label.text() for r in rows] == ["Trimmed · Spin filler", "Trimmed · Yours"]
    assert rows[1].range_label.text() == "trace 45"


def test_trim_button_trims_and_undo_restores(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _trim_on(dock, key)
    dock.trim_strip.rows()[0].button("Trim").click()
    assert session.line_for_key(key).trims == (Trim(20, 29, "spin", REASON),)
    assert dock.view.trim_rows == [TrimRow(20, 29, "trimmed")]
    assert dock._shown_radargram.n_traces == N - 10  # drawn again without the trimmed traces
    assert dock.view.trimmed_run(25) == (20, 29)
    dock.trim_strip.rows()[0].button("Undo").click()
    assert session.line_for_key(key).trims == ()
    assert dock.view.trim_rows == [TrimRow(20, 29, "suggested")]
    assert dock._shown_radargram.n_traces == N
    assert dock.view.trimmed_run(25) is None
    assert dock.trim_strip.count_label.text() == "1 to check"


def test_a_trim_on_a_line_still_loading_is_hatched(bare):
    session, dock, tmp_path = bare
    line = _tape(tmp_path)
    session.add_lines([line])
    key = session.keys()[-1]
    session.open_line(key)  # no samples yet: no stack source, so no stack_changed
    _trim_on(dock, key)
    dock.trim_strip.rows()[0].button("Trim").click()
    assert dock.view.trimmed_run(25) == (20, 29)
    session.set_profiles(key, line.load())
    assert dock._shown_radargram.n_traces == N - 10


def test_keep_moves_the_row_to_kept(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _trim_on(dock, key)
    dock.trim_strip.rows()[0].button("Not filler").click()
    line = session.line_for_key(key)
    assert line.kept == (Trim(20, 29, "spin", REASON),) and line.trims == ()
    (row,) = dock.trim_strip.rows()
    assert row.state_label.text() == "Not filler · Spin filler"
    assert [b.text() for b in row.buttons()] == ["Undo"]
    assert dock.trim_strip.count_label.text() == "all decided"
    assert dock.view.trim_rows == [TrimRow(20, 29, "kept")]
    row.button("Undo").click()
    assert session.line_for_key(key).kept == ()
    assert dock.view.trim_rows == [TrimRow(20, 29, "suggested")]


def test_selecting_a_row_scrolls_the_profile_to_it(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _trim_on(dock, key)
    view = dock.view
    t = view.transform
    view.transform = t.with_window(44.0, 58.0, t.time_lo, t.time_hi)
    (row,) = dock.trim_strip.rows()
    QTest.mouseClick(row, LEFT, NO_MOD, QPoint(4, row.height() // 2))
    t = view.transform
    assert t.trace_lo <= 20.0 and t.trace_hi >= 30.0
    assert t.trace_hi - t.trace_lo == pytest.approx(14.0)
    assert view.trim_selected == 0
    assert dock.trim_strip.selected == 0


# ---- gestures --------------------------------------------------------------------------


def test_drag_on_clean_profile_trims_as_yours(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _trim_on(dock, key)
    view = dock.view
    _drag(view, _x(view, 40.5), _x(view, 49.5))
    assert session.line_for_key(key).trims == (Trim(40, 49, "yours"),)
    assert session.selection == (-1, -1)  # a trim drag sets no selection
    rows = dock.trim_strip.rows()
    assert [(r.state_label.text(), r.range_label.text()) for r in rows] == [
        ("Suggested · Spin filler", "traces 20–29"),
        ("Trimmed · Yours", "traces 40–49"),
    ]


def test_a_click_on_an_outline_selects_it(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _trim_on(dock, key)
    view = dock.view
    QTest.mouseClick(view, LEFT, NO_MOD, _pos(view, _x(view, 25.5), 100))
    assert view.trim_selected == 0 and dock.trim_strip.selected == 0
    assert session.line_for_key(key).trims == ()
    QTest.mouseClick(view, LEFT, NO_MOD, _pos(view, _x(view, 45.5), 100))
    assert view.trim_selected is None
    assert session.line_for_key(key).trims == ()


def test_edge_drag_snaps_to_whole_traces_and_stops_at_a_neighbour(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    session.trim(key, Trim(40, 49, "yours"))
    _trim_on(dock, key)
    view = dock.view
    assert view.trim_rows == [TrimRow(20, 29, "suggested"), TrimRow(40, 49, "trimmed")]
    QTest.mouseClick(view, LEFT, NO_MOD, _pos(view, _x(view, 45.5), 100))
    assert view.trim_selected == 1
    _drag(view, _x(view, 40), _x(view, 35.4))
    assert session.line_for_key(key).trims == (Trim(35, 49, "yours"),)
    # A suggestion's edges move too, before it is trimmed.
    QTest.mouseClick(view, LEFT, NO_MOD, _pos(view, _x(view, 22.5), 100))
    assert view.trim_selected == 0
    _drag(view, _x(view, 30), _x(view, 26.3))
    assert view.trim_rows[0] == TrimRow(20, 25, "suggested")
    assert dock.trim_strip.rows()[0].range_label.text() == "traces 20–25"
    dock.trim_strip.rows()[0].button("Trim").click()
    assert session.line_for_key(key).trims == (
        Trim(20, 25, "spin", REASON),
        Trim(35, 49, "yours"),
    )
    # A trim's edge stops at the neighbouring trim.
    QTest.mouseClick(view, LEFT, NO_MOD, _pos(view, _x(view, 45.5), 100))
    assert view.trim_rows[view.trim_selected] == TrimRow(35, 49, "trimmed")
    _drag(view, _x(view, 35), _x(view, 10.2))
    assert session.line_for_key(key).trims == (
        Trim(20, 25, "spin", REASON),
        Trim(26, 49, "yours"),
    )


def test_a_trims_edge_passes_kept_and_suggested_rows(bare):
    """Spec §5.1: an edge drag stops only at a neighbouring trim; kept rows may overlap
    anything, and a suggestion is not a trim."""
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    session.trim(key, Trim(40, 49, "yours"))
    _trim_on(dock, key)
    view = dock.view
    dock.trim_strip.rows()[0].button("Not filler").click()
    assert TrimRow(20, 29, "kept") in view.trim_rows
    QTest.mouseClick(view, LEFT, NO_MOD, _pos(view, _x(view, 45.5), 100))
    assert view.trim_rows[view.trim_selected] == TrimRow(40, 49, "trimmed")
    _drag(view, _x(view, 40), _x(view, 10.2))
    assert session.line_for_key(key).trims == (Trim(10, 49, "yours"),)

    session.move_trim(key, 0, 40, 49)
    session.undo_keep(key, 0)
    assert view.trim_rows == [TrimRow(20, 29, "suggested"), TrimRow(40, 49, "trimmed")]
    QTest.mouseClick(view, LEFT, NO_MOD, _pos(view, _x(view, 45.5), 100))
    assert view.trim_selected == 1
    _drag(view, _x(view, 40), _x(view, 10.2))
    assert session.line_for_key(key).trims == (Trim(10, 49, "yours"),)


def test_a_narrowed_suggestion_once_trimmed_is_not_offered_again(bare):
    """Narrowed to a third and trimmed, the suggestion counts as decided: Trim on it again
    would trim the traces the user left out."""
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _trim_on(dock, key)
    view = dock.view
    QTest.mouseClick(view, LEFT, NO_MOD, _pos(view, _x(view, 22.5), 100))
    _drag(view, _x(view, 30), _x(view, 23.3))
    assert view.trim_rows == [TrimRow(20, 22, "suggested")]
    dock.trim_strip.rows()[0].button("Trim").click()
    assert session.line_for_key(key).trims == (Trim(20, 22, "spin", REASON),)
    assert [r.state_label.text() for r in dock.trim_strip.rows()] == ["Trimmed · Spin filler"]
    assert dock.trim_strip.count_label.text() == "all decided"
    assert view.trim_rows == [TrimRow(20, 22, "trimmed")]


def test_readout_suffix_over_a_suggestion(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    view = dock.view

    def over(trace):
        send_hover(view, _pos(view, _x(view, trace + 0.5), 100))
        return view.readout_text()

    assert "suggested" not in over(25)
    _trim_on(dock, key)
    assert over(25).endswith(" · suggested: spin filler")
    assert "(trace 25) · " in over(25)  # the usual read-out, then the suffix
    assert "suggested" not in over(45)


def test_time_cutoff_line_still_drags_while_trimming(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    session.append_step(key, build_step("time_cutoff", end_ns=60.0))
    dock.set_selected_step(0)
    _trim_on(dock, key)
    view = dock.view
    assert view.cutoff_ns is not None
    moved = []
    view.cutoff_dragged.connect(moved.append)
    t = view.transform
    x = _x(view, 45.5)
    y = t.y_of_time(view.cutoff_ns)
    QTest.mousePress(view, LEFT, NO_MOD, _pos(view, x, y))
    send_move_while_pressed(view, _pos(view, x, y + 40), LEFT)
    QTest.mouseRelease(view, LEFT, NO_MOD, _pos(view, x, y + 40))
    assert len(moved) == 1 and moved[0] > 60.0
    assert session.line_for_key(key).trims == ()


def test_a_site_close_turns_trim_traces_off(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _trim_on(dock, key)
    session.close_site()
    assert not dock.trim_button.isChecked() and not dock.trim_button.isEnabled()
    assert dock.trim_strip.isHidden()


# ---- real data -------------------------------------------------------------------------

needs_gps = pytest.mark.skipif(not GPS_LINES, reason="needs the with-dzg lines in tests/data/local")


@needs_gps
def test_file016_suggestion_appears_and_trims(qgis_app, tmp_path):
    (path,) = [p for p in GPS_LINES if p.stem == "FILE__016"]
    header = read_header(path)
    n = trace_count(path, header)
    log = read_dzg(dzg_for(path), n)
    first = next(f for f in log.fixes if f.quality == 4)
    line = Line.open(path, track_from_log(log, local_xy(first.lat, first.lon), CRS))
    session = SiteSession()
    dock = ProfileDock(session)
    dock.resize(900, 460)
    dock.show()
    try:
        session.new_site(tmp_path)
        session.set_site_crs(CRS)
        key = _open(session, line)
        _trim_on(dock, key)
        spin = [r for r in dock.view.trim_rows if r.first <= 355 and r.last >= 421]
        assert spin == [TrimRow(355, 421, "suggested")]
        index = dock.view.trim_rows.index(spin[0])
        row = dock.trim_strip.rows()[index]
        assert row.state_label.text() == "Suggested · Spin filler"
        row.button("Trim").click()
        assert [(t.first, t.last, t.kind) for t in session.line_for_key(key).trims] == [
            (355, 421, "spin")
        ]
        assert dock._shown_radargram.n_traces == n - 67
        assert dock.view.transform.axis is None and dock.view.transform.n_traces == n
    finally:
        dock.close_suggestions()
        dock.hide()
        dock.deleteLater()


@needs_gps
def test_file028s_carries_are_marked_while_trimming(qgis_app, tmp_path):
    # Walkthrough F3: traces 1271-1275 sit between two of FILE__028's long steps; with one
    # column per trace only the markers say so.
    (path,) = [p for p in GPS_LINES if p.stem == "FILE__028"]
    header = read_header(path)
    log = read_dzg(dzg_for(path), trace_count(path, header))
    first = next(f for f in log.fixes if f.quality == 4)
    line = Line.open(path, track_from_log(log, local_xy(first.lat, first.lon), CRS))
    session = SiteSession()
    dock = ProfileDock(session)
    dock.resize(900, 460)
    dock.show()
    try:
        session.new_site(tmp_path)
        session.set_site_crs(CRS)
        key = _open(session, line)
        assert dock.view.carry_marks == []
        _trim_on(dock, key)
        assert dock.view.carry_marks == [842, 856, 1270, 1271, 1276]
    finally:
        dock.close_suggestions()
        dock.hide()
        dock.deleteLater()
