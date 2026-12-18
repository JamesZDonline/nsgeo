"""Trim traces on the profile (#241): the button, its strip, the outlines and the drags.

The suggestions are faked (`find_repeats` patched) except in the real-data test, which reads
tests/data/local and asserts only trace numbers and counts.
"""

from __future__ import annotations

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
from nsgeo_qgis.ui.gps_import_dialog import lonlat_to_xy
from nsgeo_qgis.ui.profile_dock import ProfileDock
from nsgeo_qgis.ui.profile_view import NO_DATA_HATCH, ProfileView, TrimRow
from nsgeo_qgis.ui.ruler import metres_at
from nsgeo_qgis.ui.trace_axis import TraceAxis
from nsgeo_qgis.ui.trim_strip import CARRY_REASON, StripRow, TrimStrip
from plugin_testing import (
    CRS,
    LAT0,
    LON0,
    M_PER_DEG,
    carried_line,
    open_gps,
    send_hover,
    send_move_while_pressed,
    synthetic_dzt,
    synthetic_gps_dzt,
)
from qgis.core import QgsCoordinateReferenceSystem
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


def test_a_gps_line_is_laid_out_by_the_wheel_while_on(bare):
    # D5 as changed at the walkthrough (F3): while trimming a GPS line is spaced by the wheel,
    # 1/tpm a trace, with its carries as gaps; this line has none.
    session, dock, tmp_path = bare
    key = _open(session, _gps(tmp_path))
    assert isinstance(dock.view.transform.axis, TraceAxis)
    x_m = np.array(session.stack_for(key).source.trace_x_m, dtype=float)

    def unchanged():
        np.testing.assert_array_equal(session.stack_for(key).source.trace_x_m, x_m)
        line = session.line_for_key(key)
        np.testing.assert_array_equal(source_radargram(line, line.load()[0]).trace_x_m, x_m)

    _trim_on(dock, key)
    axis = dock.view.transform.axis
    assert isinstance(axis, TraceAxis)
    np.testing.assert_allclose(np.abs(np.diff(axis.distance)), 0.1)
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
    session.line_corrections.trim(key, Trim(45, 45, "yours"))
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


def _overlaid_one_row_short(qgis_app, rows):
    """`_overlaid`, then the view shrunk until half its image is a row short of the strip's
    whole height, so the list has to scroll. Sized from the strip itself, not a fixed number
    of pixels: row heights follow the fonts, which differ between machines."""
    view, strip = _overlaid(qgis_app, 900, 1200, rows)
    natural = strip.height()  # every row shows: half of 1200 is room enough
    row = strip.rows()[0].sizeHint().height()
    margin = view.height() - view.image_rect().height()
    view.resize(900, 2 * (natural - row) + margin)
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
    view, strip = _overlaid_one_row_short(qgis_app, 4)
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
    view, strip = _overlaid_one_row_short(qgis_app, 4)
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


def test_no_carry_gaps_when_the_line_has_no_trace_axis(bare, monkeypatch):
    # A distance no trace axis can be made from draws with no gaps, so trimming draws it one
    # column per trace, with no gaps either.
    session, dock, tmp_path = bare

    def refuse(distance, gaps=None):
        raise ValueError("a trace axis needs a distance that never turns back")

    monkeypatch.setattr(profile_dock_mod.TraceAxis, "from_distance", staticmethod(refuse))
    key = _open(session, _carried(tmp_path))
    assert dock.view.transform.axis is None
    _trim_on(dock, key)
    assert dock.view.transform.axis is None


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


TPM = 10.0
CARRY = 2.1  # metres of GPS between traces 39 and 40, for one wheel step


def _carried(tmp_path, **kw):
    """`plugin_testing.carried_line`: carried between traces 39 and 40 unless `first` says."""
    return carried_line(tmp_path, **kw)


def _centres_px(t):
    """Local x of each trace's centre on the transform's axis."""
    return np.array([t.x_of_trace(i + 0.5) for i in range(t.n_traces)])


def test_trimming_draws_a_carry_as_a_gap_on_the_wheel(bare):
    # Walkthrough F3, redone: while trimming, a GPS line is laid out by the wheel (1/tpm a
    # trace), with each carry of its true-distance drawing kept as a gap at its real length,
    # so the spin spreads out and what lines up with what across the carry still shows.
    session, dock, tmp_path = bare
    line = _carried(tmp_path)
    d = line.distance_along()
    assert np.flatnonzero(gap_steps(d)).tolist() == [39]
    assert np.all(np.abs(np.diff(d))[10:25] < 0.01)  # the spin, squeezed by the GPS
    carry = float(abs(d[40] - d[39]))  # its true-distance length
    assert carry == pytest.approx(CARRY, rel=0.01)
    key = _open(session, line)
    view = dock.view
    np.testing.assert_allclose(view.transform.axis.distance, d)  # true distance while off
    _trim_on(dock, key)
    QCoreApplication.processEvents()
    t = view.transform
    assert t.axis is not None
    w = t.axis.distance
    steps = np.abs(np.diff(w))
    expected = np.full(N - 1, 1.0 / TPM)
    expected[39] = carry
    np.testing.assert_allclose(steps, expected, rtol=1e-6, atol=1e-9)
    assert np.flatnonzero(gap_steps(w)).tolist() == [39]  # the carry, and only it
    # Evenly spaced by the wheel either side of the carry, spin included; the carry is its
    # real length on screen.
    px_per_m = t.width / abs(t._wwin[1] - t._wwin[0])
    gaps = np.diff(_centres_px(t))
    np.testing.assert_allclose(np.delete(gaps, 39), px_per_m / TPM, rtol=1e-6)
    assert gaps[39] == pytest.approx(carry * px_per_m, rel=1e-6)
    lo, hi = t.axis.drawn()
    a, b = t.x_of_walk(float(hi[39])), t.x_of_walk(float(lo[40]))
    assert b - a == pytest.approx((carry - 1.0 / TPM) * px_per_m, rel=1e-6)  # as at true distance
    # The carry is hatched: no trace under it, and only the hatch's two colours in it.
    mid = (a + b) / 2
    assert t.trace_at(mid) is None
    shot = view.grab_image()
    r = view.image_rect()
    hatch = {(NO_DATA_HATCH.red(), NO_DATA_HATCH.green(), NO_DATA_HATCH.blue()), (250, 250, 250)}
    seen = set()
    for y in range(r.top() + 30, r.top() + 150):
        c = shot.pixelColor(r.left() + round(mid), y)
        seen.add((c.red(), c.green(), c.blue()))
    assert seen <= hatch and len(seen) == 2
    # The read-out over the gap says so, as at true distance.
    send_hover(view, _pos(view, mid, 60.0))
    assert view.readout_text().endswith(" m along (gap)")
    dock.trim_button.click()
    np.testing.assert_allclose(view.transform.axis.distance, d)


def test_a_drag_across_a_carry_trims_only_real_traces(bare):
    session, dock, tmp_path = bare
    key = _open(session, _carried(tmp_path))
    _trim_on(dock, key)
    QCoreApplication.processEvents()
    view = dock.view
    t = view.transform
    centres = _centres_px(t)
    _drag(view, centres[37], centres[42])
    assert [(x.first, x.last) for x in session.line_for_key(key).trims] == [(37, 42)]
    session.line_corrections.undo_trim(key, 0)
    # From inside the gap: the traces start at the first one past it.
    lo, hi = view.transform.axis.drawn()
    t = view.transform
    in_gap = (t.x_of_walk(float(hi[39])) + t.x_of_walk(float(lo[40]))) / 2
    _drag(view, in_gap, _centres_px(t)[44])
    assert [(x.first, x.last) for x in session.line_for_key(key).trims] == [(40, 44)]


def _on_a_ruler(session):
    """Add grid G, its +Y north, from a metre south-west of the made-up place: a `_carried`
    line with `grid_id="G"` runs along its Y and is drawn on its ruler (M17c Plan B)."""
    x, y = lonlat_to_xy(QgsCoordinateReferenceSystem(CRS))(np.array([LON0]), np.array([LAT0]))
    session.add_grid(Grid("G", (float(x[0]) - 1.0, float(y[0]) - 1.0), 0.0, 4.0, 6.0, CRS, 0.5))
    return "G"


def _true_window(dock, key):
    """The view's window in true metres along the shown line."""
    t = dock.view.transform
    d = dock.session.line_for_key(key).distance_along()
    return sorted(float(metres_at(d, u)) for u in (t.trace_lo, t.trace_hi))


def test_toggling_trim_keeps_the_trace_window_on_a_ruled_gps_line(bare):
    # Fix round (F3 redo): the wheel and the true layout put the ruler's ends at different
    # traces, so a toggle must keep the line's own trace window, not re-read it in metres.
    session, dock, tmp_path = bare
    key = _open(session, _carried(tmp_path, grid_id=_on_a_ruler(session)))
    view = dock.view
    assert view.ruler is not None
    t = view.transform
    view.transform = t.with_window(42.0, 55.0, t.time_lo, t.time_hi)  # past the spin
    _trim_on(dock, key)
    assert (view.transform.trace_lo, view.transform.trace_hi) == pytest.approx((42.0, 55.0))
    dock.trim_button.click()
    assert (view.transform.trace_lo, view.transform.trace_hi) == pytest.approx((42.0, 55.0))


def test_a_held_window_lands_on_the_same_true_metres_while_trimming(bare):
    # The window carried from line to line on a grid is filed in true metres, whichever
    # layout is showing, so the next line opens on the same ground.
    session, dock, tmp_path = bare
    grid_id = _on_a_ruler(session)
    spun = _open(session, _carried(tmp_path, grid_id=grid_id))
    plain_line = _carried(tmp_path, name="FILE__004.DZT", spin=False, grid_id=grid_id)
    _trim_on(dock, spun)
    view = dock.view
    assert view.ruler is not None
    t = view.transform
    # Past the spin and before the carry, so the same ground is real traces on both lines.
    view.transform = t.with_window(27.0, 37.0, t.time_lo, t.time_hi)
    before = _true_window(dock, spun)
    plain = _open(session, plain_line)
    assert dock.trim_mode
    assert _true_window(dock, plain) == pytest.approx(before, abs=1e-6)


def test_scrolling_to_a_row_keeps_the_zoom_in_metres_on_a_carried_line(bare, monkeypatch):
    monkeypatch.setattr(suggestions_mod, "find_repeats", lambda *a, **k: [Suggestion(2, 6, REASON)])
    session, dock, tmp_path = bare
    key = _open(session, _carried(tmp_path))
    _trim_on(dock, key)
    view = dock.view
    t = view.transform
    view.transform = t.with_window(35.0, 45.0, t.time_lo, t.time_hi)  # across the carry
    wlo, whi = view.transform._wwin
    (row,) = [w for w in dock.trim_strip.rows() if w.row.state == "suggested"]
    QTest.mouseClick(row, LEFT, NO_MOD, QPoint(4, row.height() // 2))
    t = view.transform
    lo, hi = t.axis.drawn()
    assert t._wwin[0] <= lo[2] and hi[6] <= t._wwin[1]  # the row is in sight
    assert t._wwin[1] - t._wwin[0] == pytest.approx(whi - wlo)  # at the same zoom


def test_dragging_an_edge_into_a_carry_stops_at_its_boundary(bare):
    session, dock, tmp_path = bare
    key = _open(session, _carried(tmp_path))
    session.line_corrections.trim(key, Trim(30, 35, "yours"))
    session.line_corrections.trim(key, Trim(45, 50, "yours"))
    _trim_on(dock, key)
    view = dock.view
    t = view.transform
    lo, hi = t.axis.drawn()
    gap = [t.x_of_walk(float(hi[39])), t.x_of_walk(float(lo[40]))]

    def select(trace):
        QTest.mouseClick(view, LEFT, NO_MOD, _pos(view, _centres_px(view.transform)[trace], 100))

    select(32)
    for f in (0.1, 0.5, 0.9):  # anywhere in the gap
        _drag(view, t.x_of_walk(float(hi[35])), gap[0] + f * (gap[1] - gap[0]))
        assert session.line_for_key(key).trims[0] == Trim(30, 39, "yours"), f
        session.line_corrections.move_trim(key, 0, 30, 35)
        select(32)
    select(47)
    _drag(view, t.x_of_walk(float(lo[45])), (gap[0] + gap[1]) / 2)
    assert session.line_for_key(key).trims[1] == Trim(40, 50, "yours")


def test_the_ruler_builds_no_trace_axis_with_trim_traces_off(bare, monkeypatch):
    session, dock, tmp_path = bare
    line = _tape(tmp_path)
    _open(session, line)
    calls = []
    monkeypatch.setattr(ProfileDock, "_true_distance_axis", lambda self, *a, **k: calls.append(1))
    assert dock._ruler_for(line, line.distance_along()) is not None
    assert calls == []


def test_no_carry_gaps_on_a_tape_line_or_an_even_one(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _trim_on(dock, key)
    assert dock.view.transform.axis is None
    dock.trim_button.click()
    key = _open(session, _carried(tmp_path, even=True))
    _trim_on(dock, key)
    assert dock.view.transform.axis is None


def test_selecting_a_row_scrolls_a_carried_line_to_it(bare, monkeypatch):
    monkeypatch.setattr(
        suggestions_mod, "find_repeats", lambda *a, **k: [Suggestion(45, 50, REASON)]
    )
    session, dock, tmp_path = bare
    key = _open(session, _carried(tmp_path))
    _trim_on(dock, key)
    view = dock.view
    t = view.transform
    view.transform = t.with_window(0.0, 12.0, t.time_lo, t.time_hi)
    (row,) = [w for w in dock.trim_strip.rows() if w.row.state == "suggested"]
    QTest.mouseClick(row, LEFT, NO_MOD, QPoint(4, row.height() // 2))
    t = view.transform
    assert t.trace_lo <= 45.0 and t.trace_hi >= 51.0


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
    session.line_corrections.trim(key, Trim(40, 40, "yours"))
    _trim_on(dock, key)
    rows = dock.view.trim_rows
    index = rows.index(TrimRow(40, 40, "trimmed"))
    a, b = dock.view.trim_row_span(index)
    assert b - a >= 8.0


# ---- the strip -------------------------------------------------------------------------


def test_carry_rows_count_in_the_strip_before_suggestions_are_measured(bare, monkeypatch):
    session, dock, tmp_path = bare
    monkeypatch.setattr(dock.suggestion_service, "suggestions", lambda key: None)
    key = _open(session, _carried(tmp_path))
    dock.trim_button.click()
    assert dock.trim_button.isChecked()
    QCoreApplication.processEvents()
    assert [w.row.state for w in dock.trim_strip.rows()] == ["carry"]
    assert dock.trim_strip.count_label.text() == "1 to check"
    session.line_corrections.set_real_carry(key, 39, 40, True)
    assert dock.trim_strip.count_label.text() == ""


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
    session.line_corrections.trim(key, Trim(45, 45, "yours"))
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
    session.line_corrections.trim(key, Trim(40, 49, "yours"))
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
    session.line_corrections.trim(key, Trim(40, 49, "yours"))
    _trim_on(dock, key)
    view = dock.view
    dock.trim_strip.rows()[0].button("Not filler").click()
    assert TrimRow(20, 29, "kept") in view.trim_rows
    QTest.mouseClick(view, LEFT, NO_MOD, _pos(view, _x(view, 45.5), 100))
    assert view.trim_rows[view.trim_selected] == TrimRow(40, 49, "trimmed")
    _drag(view, _x(view, 40), _x(view, 10.2))
    assert session.line_for_key(key).trims == (Trim(10, 49, "yours"),)

    session.line_corrections.move_trim(key, 0, 40, 49)
    session.line_corrections.undo_keep(key, 0)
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
        (row,) = [w for w in dock.trim_strip.rows() if (w.row.first, w.row.last) == (355, 421)]
        assert row.state_label.text() == "Suggested · Spin filler"
        row.button("Trim").click()
        assert [(t.first, t.last, t.kind) for t in session.line_for_key(key).trims] == [
            (355, 421, "spin")
        ]
        assert dock._shown_radargram.n_traces == n - 67
        t = dock.view.transform
        assert t.n_traces == n
        assert np.flatnonzero(gap_steps(t.axis.distance)).tolist() == [362]  # the carry
    finally:
        dock.close_suggestions()
        dock.hide()
        dock.deleteLater()


@needs_gps
def test_file028s_carries_are_gaps_while_trimming(qgis_app, tmp_path):
    # Walkthrough F3, redone: FILE__028's carries are gaps on the wheel axis too, and the
    # lone trace 1270 sits between two of them, as at true distance.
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
        true_gaps = np.flatnonzero(gap_steps(dock.view.transform.axis.distance)).tolist()
        assert true_gaps == [841, 855, 1269, 1270, 1275]
        _trim_on(dock, key)
        w = dock.view.transform.axis.distance
        assert np.flatnonzero(gap_steps(w)).tolist() == true_gaps
        d = line.distance_along()
        steps = np.abs(np.diff(w))
        np.testing.assert_allclose(steps[true_gaps], np.abs(np.diff(d))[true_gaps])
        others = np.delete(steps, true_gaps)
        np.testing.assert_allclose(others, 1.0 / header.traces_per_metre)
    finally:
        dock.close_suggestions()
        dock.hide()
        dock.deleteLater()


def test_a_rejected_carry_is_drawn_with_no_gap(bare):
    session, dock, tmp_path = bare
    key = _open(session, _carried(tmp_path))
    view = dock.view
    assert np.flatnonzero(view.transform.axis.gaps).tolist() == [39]
    session.line_corrections.set_not_a_carry(key, 39, 40, True)
    QCoreApplication.processEvents()
    assert not view.transform.axis.gaps.any()
    _trim_on(dock, key)
    QCoreApplication.processEvents()
    assert not view.transform.axis.gaps.any()
    np.testing.assert_allclose(np.abs(np.diff(view.transform.axis.distance)), 1.0 / TPM)
    session.line_corrections.set_not_a_carry(key, 39, 40, False)
    QCoreApplication.processEvents()
    assert np.flatnonzero(view.transform.axis.gaps).tolist() == [39]
    dock.trim_button.click()
    assert np.flatnonzero(view.transform.axis.gaps).tolist() == [39]


def test_a_rejected_carry_on_a_grid_ruler_is_drawn_with_no_gap(bare):
    session, dock, tmp_path = bare
    x, y = lonlat_to_xy(QgsCoordinateReferenceSystem(CRS))(np.array([LON0]), np.array([LAT0]))
    session.add_grid(Grid("R", (float(x[0]) - 1.0, float(y[0]) - 1.0), 0.0, 4.0, 12.0, CRS, 0.5))
    key = _open(session, _carried(tmp_path, grid_id="R"))
    view = dock.view
    QCoreApplication.processEvents()
    assert view.ruler is not None and view.ruler.key == ("R", "y")  # on a ruler, or no proof

    def gaps():
        return np.flatnonzero(view.transform.axis.gaps).tolist()

    assert gaps() == [39]
    _trim_on(dock, key)
    QCoreApplication.processEvents()
    assert view.ruler is not None and gaps() == [39]
    session.line_corrections.set_not_a_carry(key, 39, 40, True)
    QCoreApplication.processEvents()
    assert view.ruler is not None and gaps() == []
    dock.trim_button.click()
    QCoreApplication.processEvents()
    assert view.ruler is not None and gaps() == []
    session.line_corrections.set_not_a_carry(key, 39, 40, False)
    QCoreApplication.processEvents()
    assert gaps() == [39]
    _trim_on(dock, key)
    QCoreApplication.processEvents()
    assert view.ruler is not None and gaps() == [39]


# ---- carry rows (#263) -----------------------------------------------------------------


def _carry_rows(dock):
    return [
        w for w in dock.trim_strip.rows() if w.row.state in ("carry", "real_carry", "not_carry")
    ]


def test_a_carry_is_a_row_with_not_a_carry(bare):
    session, dock, tmp_path = bare
    line = _carried(tmp_path)
    (c,) = line.carries()
    key = _open(session, line)
    _trim_on(dock, key)
    (widget,) = _carry_rows(dock)
    assert widget.state_label.text() == "Carry · GPS"
    assert widget.range_label.text() == "traces 39–40"
    assert widget.reason_label.text() == CARRY_REASON.format(gps=c.gps_m, wheel=c.wheel_m)
    assert [b.text() for b in widget.buttons()] == ["Real carry", "Not a carry"]
    assert widget.button("Real carry").toolTip() == (
        "The cart was carried here: keep the gap and stop asking"
    )
    assert widget.button("Not a carry").toolTip() == (
        "The cart was not carried here: place these traces by the GPS, with no gap"
    )
    # Counted in the header with the suggestion, and not outlined as a trim row.
    assert dock.trim_strip.count_label.text() == "2 to check"
    assert [(r.first, r.last) for r in dock.view.trim_rows] == [(20, 29)]


def test_not_a_carry_then_undo(bare):
    session, dock, tmp_path = bare
    key = _open(session, _carried(tmp_path))
    _trim_on(dock, key)
    (widget,) = _carry_rows(dock)
    widget.button("Not a carry").click()
    assert session.line_for_key(key).placement.not_carries == ((39, 40),)
    (widget,) = _carry_rows(dock)
    assert widget.state_label.text() == "Not a carry · GPS"
    assert widget.range_label.text() == "traces 39–40"
    assert [b.text() for b in widget.buttons()] == ["Undo"]
    widget.button("Undo").click()
    assert session.line_for_key(key).placement.not_carries == ()
    (widget,) = _carry_rows(dock)
    assert widget.state_label.text() == "Carry · GPS"


def test_selecting_a_carry_row_scrolls_to_it_and_outlines_its_range(bare, monkeypatch):
    session, dock, tmp_path = bare
    key = _open(session, _carried(tmp_path))
    _trim_on(dock, key)
    shown = []
    monkeypatch.setattr(dock.view, "show_traces", lambda a, b: shown.append((a, b)))
    rows = dock.trim_strip.rows()
    index = [w.row.state for w in rows].index("carry")
    dock.trim_strip.trim_row_selected.emit(index)
    assert shown == [(39, 40)]
    assert dock.view.trim_selected is None  # not one of the trim outlines
    assert dock.view.carry_outline == (39, 40)
    assert dock.trim_strip.selected == index
    # A trim row, or nothing, clears it.
    dock.trim_strip.trim_row_selected.emit(1 - index if index in (0, 1) else 0)
    assert dock.view.carry_outline is None
    dock.trim_strip.trim_row_selected.emit(index)
    assert dock.view.carry_outline == (39, 40)
    dock.trim_strip.trim_row_selected.emit(-1)
    assert dock.view.carry_outline is None


def test_outline_clicks_and_drags_reach_the_right_trim_past_a_carry_row(bare):
    session, dock, tmp_path = bare
    key = _open(session, _carried(tmp_path))
    session.line_corrections.trim(key, Trim(41, 45, "yours"))
    session.line_corrections.trim(key, Trim(50, 55, "yours"))
    _trim_on(dock, key)
    view = dock.view
    states = [(w.row.first, w.row.state) for w in dock.trim_strip.rows()]
    assert (
        states.index((39, "carry")) < states.index((41, "trimmed")) < states.index((50, "trimmed"))
    )
    t = view.transform
    centres = _centres_px(t)
    QTest.mouseClick(view, LEFT, NO_MOD, _pos(view, centres[52], 100))
    selected = dock.trim_strip.selected
    assert (
        dock.trim_strip.rows()[selected].row.first,
        dock.trim_strip.rows()[selected].row.last,
    ) == (50, 55)
    lo, hi = t.axis.drawn()
    _drag(view, t.x_of_walk(float(hi[55])), centres[57])
    assert [(x.first, x.last) for x in session.line_for_key(key).trims] == [(41, 45), (50, 57)]


def test_an_even_line_lists_its_carry_and_draws_one_column_per_trace(bare):
    session, dock, tmp_path = bare
    line = _carried(tmp_path, even=True, first=34)
    key = _open(session, line)
    _trim_on(dock, key)
    (widget,) = _carry_rows(dock)
    assert widget.range_label.text() == "traces 34–40"
    before = session.line_for_key(key).trace_coords(session.site.frames)
    widget.button("Not a carry").click()
    after = session.line_for_key(key).trace_coords(session.site.frames)
    assert np.any(np.abs(after[35:40] - before[35:40]) > 0)
    np.testing.assert_array_equal(after[[34, 40]], before[[34, 40]])
    assert dock.view.transform.axis is None


def test_a_tape_line_has_no_carry_rows(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _trim_on(dock, key)
    assert _carry_rows(dock) == []
    assert [w.row.state for w in dock.trim_strip.rows()] == ["suggested"]


def test_real_carry_then_undo_follows_in_the_strip_and_the_count(bare):
    session, dock, tmp_path = bare
    key = _open(session, _carried(tmp_path))
    _trim_on(dock, key)
    assert dock.trim_strip.count_label.text() == "2 to check"
    (widget,) = _carry_rows(dock)
    widget.button("Real carry").click()
    assert session.line_for_key(key).real_carries == ((39, 40),)
    (widget,) = _carry_rows(dock)
    assert widget.state_label.text() == "Real carry · GPS"
    assert [b.text() for b in widget.buttons()] == ["Undo"]
    assert dock.trim_strip.count_label.text() == "1 to check"
    widget.button("Undo").click()
    assert session.line_for_key(key).real_carries == ()
    (widget,) = _carry_rows(dock)
    assert widget.state_label.text() == "Carry · GPS"
    assert dock.trim_strip.count_label.text() == "2 to check"
    widget.button("Not a carry").click()
    _settled(dock, key)  # the placement changed: the suggestions are worked out again
    QCoreApplication.processEvents()
    assert dock.trim_strip.count_label.text() == "1 to check"


def test_the_strip_follows_a_real_carry_made_on_the_session(bare):
    session, dock, tmp_path = bare
    key = _open(session, _carried(tmp_path))
    _trim_on(dock, key)
    session.line_corrections.set_real_carry(key, 39, 40, True)
    (widget,) = _carry_rows(dock)
    assert widget.row.state == "real_carry"
    assert dock.trim_strip.count_label.text() == "1 to check"


def test_a_two_window_row_is_one_row_and_not_a_carry_closes_it(bare):
    session, dock, tmp_path = bare
    line = _carried(tmp_path, step=1.0)
    key = _open(session, line)
    _trim_on(dock, key)
    (widget,) = _carry_rows(dock)
    assert widget.range_label.text() == "traces 39–41"
    widget.button("Not a carry").click()
    assert session.line_for_key(key).placement.not_carries == ((39, 40), (40, 41))
    (widget,) = _carry_rows(dock)
    assert widget.row.state == "not_carry"
    widget.button("Undo").click()
    assert session.line_for_key(key).placement.not_carries == ()


def test_a_carry_outline_leaves_the_trim_outlines_to_their_clicks_and_drags(bare):
    session, dock, tmp_path = bare
    key = _open(session, _carried(tmp_path))
    session.line_corrections.trim(key, Trim(41, 45, "yours"))
    session.line_corrections.trim(key, Trim(50, 55, "yours"))
    _trim_on(dock, key)
    view = dock.view
    rows = dock.trim_strip.rows()
    carry = [w.row.state for w in rows].index("carry")
    dock.trim_strip.trim_row_selected.emit(carry)
    assert view.carry_outline == (39, 40)
    t = view.transform
    centres = _centres_px(t)
    # A click on a trim's outline selects the trim, and the carry outline goes.
    QTest.mouseClick(view, LEFT, NO_MOD, _pos(view, centres[52], 100))
    chosen = dock.trim_strip.rows()[dock.trim_strip.selected].row
    assert (chosen.first, chosen.last) == (50, 55)
    assert view.carry_outline is None
    # The carry row is listed before the trim: select it again, then an edge drag of the
    # trim (which a click selects) still moves it.
    dock.trim_strip.trim_row_selected.emit(carry)
    QTest.mouseClick(view, LEFT, NO_MOD, _pos(view, centres[52], 100))
    lo, hi = t.axis.drawn()
    _drag(view, t.x_of_walk(float(hi[55])), centres[57])
    assert [(x.first, x.last) for x in session.line_for_key(key).trims] == [(41, 45), (50, 57)]
    # A press inside the carry's outline starts a trim drag, not a selection of the carry.
    dock.trim_strip.trim_row_selected.emit(
        [w.row.state for w in dock.trim_strip.rows()].index("carry")
    )
    assert view.carry_outline == (39, 40)
    # Pressed on the hatch between traces 39 and 40, inside the outline, then dragged left.
    t = view.transform
    lo, hi = t.axis.drawn()
    inside = (t.x_of_walk(float(hi[39])) + t.x_of_walk(float(lo[40]))) / 2
    left, right = sorted((t.x_of_walk(float(lo[39])), t.x_of_walk(float(hi[40]))))
    assert left < inside < right
    _drag(view, inside, centres[35])
    trims = [(x.first, x.last) for x in session.line_for_key(key).trims]
    assert any(a <= 36 and 39 <= b <= 40 for a, b in trims), trims
