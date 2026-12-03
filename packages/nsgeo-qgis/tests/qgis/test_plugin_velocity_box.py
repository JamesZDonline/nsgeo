"""Drag a box in velocity mode: the view's gesture and the dock's trace, through
the assembled plugin with real Qt mouse events."""

from __future__ import annotations

import numpy as np
import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.model.survey import Line
from nsgeo.processing import build_step
from nsgeo.processing.base import Radargram, retime_ns
from nsgeo.velocity_fit import refit
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.profile_dock import CROSSES_CARRY_BOX, ProfileDock
from plugin_testing import (
    CRS,
    send_hover,
    send_move_while_pressed,
    synthetic_dzt,
    walked_gps_line,
)
from qgis.PyQt.QtCore import QPoint, QRectF, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QMessageBox
from tests.planted import REAL_DT_NS, REAL_NOISE_RATIO, REAL_PERIOD_NS, Planted, plant
from tests.synthetic import write_dzt

GRID = Grid("A", (500.0, 700.0), 12.0, 5.0, 1.0, "EPSG:32616", 0.5)
NO_MOD = Qt.KeyboardModifier.NoModifier
LEFT = Qt.MouseButton.LeftButton
N_TRACES = 120
APEX = 60
V = 0.07
# The DZT header's start position is -11.086 ns, so the first rows are padded to
# put the planted time axis on the radar's clock.
PAD = 51
# What a box on noise alone says (spec §10), and the advice after a refusal.
NO_HYPERBOLA = "No hyperbola was found in the box."
SWITCH_OFF = "Switch it off in the processing stack to trace, or click the points by hand."


def _write_planted(folder, name, *, hyperbola: bool, direct_wave: bool = False):
    folder.mkdir(parents=True, exist_ok=True)
    planted = [Planted(APEX, 15.0, V)] if hyperbola else []
    # A direct wave across every trace at 2 ns gives a Time zero step's first
    # break something to land on, ahead of the hyperbola, as on a real line.
    layers = [(2.0, 1.0)] if direct_wave else None
    data, _, _ = plant(N_TRACES, 512, planted, noise_ratio=REAL_NOISE_RATIO, seed=3, layers=layers)
    data = np.vstack([np.zeros((PAD, N_TRACES)), data])
    scaled = (data * 1e8).astype(np.int32)
    path = folder / name
    write_dzt(path, scaled, traces_per_metre=60.0, range_ns=scaled.shape[0] * REAL_DT_NS)
    return path


@pytest.fixture
def plugin(fake_iface, tmp_path, answer_modal):
    import nsgeo_qgis

    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    s = plugin.session
    s.new_site(tmp_path)
    s.add_grid(GRID)
    paths = [
        _write_planted(tmp_path / "raw", "FILE__001.DZT", hyperbola=True),
        synthetic_dzt(tmp_path / "raw", "FILE__002.DZT", n_traces=N_TRACES),
    ]
    lines = [
        Line.open(p, GridPlacement("A", "y", float(i), 0.0)) for i, p in enumerate(paths, start=1)
    ]
    s.add_lines(lines)
    for key, line in zip(s.keys(), lines, strict=True):
        s.set_profiles(key, line.load())
    s.open_line(s.keys()[0])
    plugin.profile_dock.view.resize(500, 300)
    plugin.act_velocity.setChecked(True)
    plugin.act_velocity.triggered.emit(True)
    try:
        yield plugin
    finally:
        plugin.unload()


def _view(plugin):
    return plugin.profile_dock.view


def _px(v, trace, ns):
    """Local pixel (x, y) of a trace's centre and a time."""
    t = v.transform
    return t.x_of_trace(trace + 0.5), t.y_of_time(ns)


def _pos(v, x, y):
    r = v.image_rect()
    return QPoint(r.left() + round(x), r.top() + round(y))


def _drag(v, start, end):
    """A real press, move and release between two local pixel positions."""
    QTest.mousePress(v, LEFT, NO_MOD, _pos(v, *start))
    send_move_while_pressed(v, _pos(v, *end), LEFT)
    QTest.mouseRelease(v, LEFT, NO_MOD, _pos(v, *end))


def _box_around(v, traces=(30, 90), ns=(8.0, 30.0)):
    a = _px(v, traces[0], ns[0])
    b = _px(v, traces[1], ns[1])
    return a, b


def _click(v, x, y):
    QTest.mouseClick(v, LEFT, NO_MOD, _pos(v, x, y))


def test_a_drag_in_velocity_mode_traces_dots_into_the_working_set(plugin):
    v, dock = _view(plugin), plugin.profile_dock
    _drag(v, *_box_around(v))
    pts = dock.velocity_points()
    assert 4 <= len(pts) <= 10
    assert abs(pts[0][0] - APEX) <= 3  # the apex-nearest dot first
    assert "v = " in dock.velocity_readout.text()
    assert dock.save_fit_button.isEnabled()
    assert dock.velocity_fit_result().v_m_ns == pytest.approx(V, rel=0.1)


def test_a_wobble_shorter_than_the_drag_distance_places_one_dot(plugin):
    v, dock = _view(plugin), plugin.profile_dock
    x, y = _px(v, 40, 12.0)
    wobble = QApplication.startDragDistance() - 1
    _drag(v, (x, y), (x + wobble, y))
    pts = dock.velocity_points()
    assert len(pts) == 1
    assert pts[0][0] == v.transform.trace_index_at(round(x))
    assert pts[0][1] == pytest.approx(v.transform.time_of_y(round(y)), abs=0.1)


def test_a_box_replaces_the_working_dots(plugin):
    v, dock = _view(plugin), plugin.profile_dock
    for tr, ns in ((20, 10.0), (25, 12.0), (30, 14.0)):
        _click(v, *_px(v, tr, ns))
    hand = dock.velocity_points()
    assert len(hand) == 3
    _drag(v, *_box_around(v))
    after = dock.velocity_points()
    assert len(after) >= 4
    assert not set(hand) & set(after)


def _enable_step(plugin, name):
    s = plugin.session
    params = {"velocity_m_ns": 0.1} if name == "migrate_fk" else {}
    s.append_step(s.keys()[0], build_step(name, **params))


def _three_hand_dots(plugin):
    v = _view(plugin)
    for tr, ns in ((50, 17.0), (60, 15.0), (70, 17.0)):
        _click(v, *_px(v, tr, ns))
    return plugin.profile_dock.velocity_points()


def test_a_refused_box_keeps_the_hand_dots(plugin):
    v, dock = _view(plugin), plugin.profile_dock
    hand = _three_hand_dots(plugin)
    assert len(hand) == 3
    _enable_step(plugin, "migrate_fk")
    _drag(v, *_box_around(v))
    assert dock.velocity_points() == hand
    assert dock.velocity_note.text().startswith(
        "Cannot trace with Migration (Stolt f-k) on: it has already collapsed the hyperbolas."
    )
    assert "click the points by hand." in dock.velocity_note.text()


@pytest.mark.parametrize(
    "name,title",
    [
        ("amp_abs", "Absolute value"),
        ("amp_square", "Square of the amplitude"),
        ("amp_envelope", "Envelope"),
    ],
)
def test_each_amplitude_transform_refuses_with_its_title(plugin, name, title):
    v, dock = _view(plugin), plugin.profile_dock
    hand = _three_hand_dots(plugin)
    _enable_step(plugin, name)
    _drag(v, *_box_around(v))
    assert dock.velocity_points() == hand
    assert dock.velocity_note.text().startswith(
        f"Cannot trace with {title} on: it removes the edge the tracer follows. {SWITCH_OFF} "
    )


def test_a_difference_view_refuses(plugin):
    v, dock = _view(plugin), plugin.profile_dock
    plugin.session.append_step(plugin.session.keys()[0], build_step("dewow", window_ns=4.0))
    dock.set_difference_index(0)
    hand = _three_hand_dots(plugin)
    _drag(v, *_box_around(v))
    assert dock.velocity_points() == hand
    assert "Cannot trace a difference view. Turn the difference off to trace." in (
        dock.velocity_note.text()
    )


def test_a_box_on_empty_ground_says_why_and_keeps_the_dots(plugin):
    v, dock = _view(plugin), plugin.profile_dock
    hand = _three_hand_dots(plugin)
    _drag(v, *_box_around(v, traces=(5, 40), ns=(60.0, 90.0)))  # noise only
    assert dock.velocity_points() == hand
    assert dock.velocity_note.text().startswith(f"{NO_HYPERBOLA} ")


def test_a_right_click_discard_clears_the_box_note(plugin):
    # The note says why the last box drew nothing, and ends with the next
    # edit; a dot removed with a right-click is one.
    v, dock = _view(plugin), plugin.profile_dock
    hand = _three_hand_dots(plugin)
    _drag(v, *_box_around(v, traces=(5, 40), ns=(60.0, 90.0)))  # noise only
    reason = dock.velocity_note.text().split(". ")[0]  # the box's sentence comes first
    assert reason
    x, y = _px(v, 50, 17.0)
    QTest.mouseClick(v, Qt.MouseButton.RightButton, NO_MOD, _pos(v, x, y))
    assert dock.velocity_points() == hand[1:]
    assert reason not in dock.velocity_note.text()


def test_a_box_on_a_line_with_no_distance_calibration_says_so_plainly(plugin, tmp_path):
    # Time-triggered collection has no traces per metre. The read-out already
    # says so in plain words; a box says the same, not the core's message.
    s, v, dock = plugin.session, _view(plugin), plugin.profile_dock
    path = synthetic_dzt(tmp_path / "raw", "TIMEMODE.DZT", n_traces=N_TRACES, traces_per_metre=0.0)
    line = Line.open(path, GridPlacement("A", "y", 3.0, 0.0))
    s.add_lines([line])
    key = s.line_key(line)
    s.set_profiles(key, line.load())
    s.open_line(key)
    _drag(v, *_box_around(v))
    note = dock.velocity_note.text()
    assert note.startswith(
        "This line has no distance calibration (no traces per metre, as with time-triggered "
        "collection), so a hyperbola cannot be fitted."
    )
    assert "traces_per_metre" not in note
    assert dock.velocity_points() == []


def test_a_box_drawn_backwards_or_past_the_edge_is_normalised_and_clipped(plugin):
    v = _view(plugin)
    got = []
    v.velocity_box_drawn.connect(lambda *a: got.append(a))
    a, b = _box_around(v)
    _drag(v, b, a)  # bottom-right to top-left
    w = v.transform.width
    _drag(v, a, (w + 40, b[1]))  # past the image's right edge
    t = v.transform
    # The drag lands on whole pixels; the box reads its corners from those.
    first, last = (t.trace_index_at(round(x)) for x in (a[0], b[0]))
    top, bottom = (t.time_of_y(round(y)) for y in (a[1], b[1]))
    assert abs(first - 30) <= 1 and abs(last - 90) <= 1
    assert got == [(first, last, top, bottom), (first, N_TRACES - 1, top, bottom)]


def test_the_box_being_dragged_is_shown_normalised_and_clipped(plugin):
    v = _view(plugin)
    assert v.velocity_box_rect() is None
    a, b = _box_around(v)
    (ax, ay), (bx, by) = ((round(x), round(y)) for x, y in (a, b))
    QTest.mousePress(v, LEFT, NO_MOD, _pos(v, *b))
    assert v.velocity_box_rect() is None  # a press alone is not yet a box
    send_move_while_pressed(v, _pos(v, *a), LEFT)  # up and to the left
    assert v.velocity_box_rect() == QRectF(ax, ay, bx - ax, by - ay)
    w = v.transform.width
    send_move_while_pressed(v, _pos(v, w + 40, ay), LEFT)  # past the right edge
    assert v.velocity_box_rect() == QRectF(bx, ay, w - bx, by - ay)
    QTest.mouseRelease(v, LEFT, NO_MOD, _pos(v, w + 40, ay))
    assert v.velocity_box_rect() is None


def test_a_release_lost_mid_drag_abandons_the_box(plugin):
    # Focus stolen mid-drag: no release arrives, and the next move comes with
    # no button held. The box goes, and nothing is traced, then or later.
    v, dock = _view(plugin), plugin.profile_dock
    got: list = []
    v.velocity_box_drawn.connect(lambda *args: got.append(args))
    a, b = _box_around(v)
    QTest.mousePress(v, LEFT, NO_MOD, _pos(v, *a))
    send_move_while_pressed(v, _pos(v, *b), LEFT)
    assert v.velocity_box_rect() is not None
    send_hover(v, _pos(v, *b))
    assert v.velocity_box_rect() is None
    QTest.mouseRelease(v, LEFT, NO_MOD, _pos(v, *b))  # a stray late release
    assert got == []
    assert dock.velocity_points() == []
    _drag(v, a, b)  # the next box is traced as usual
    assert len(got) == 1
    assert len(dock.velocity_points()) >= 4


def _noise_box_note(plugin):
    """Four hand dots, enough to save, then a box on noise: the note says why
    it drew nothing."""
    v, dock = _view(plugin), plugin.profile_dock
    _three_hand_dots(plugin)
    _click(v, *_px(v, 80, 21.0))
    assert dock.save_fit_button.isEnabled()
    _drag(v, *_box_around(v, traces=(5, 40), ns=(60.0, 90.0)))
    assert dock.velocity_note.text().startswith(f"{NO_HYPERBOLA} ")


def test_saving_the_fit_clears_the_box_note(plugin):
    dock = plugin.profile_dock
    _noise_box_note(plugin)
    dock.save_fit_button.click()
    assert dock.velocity_points() == []
    assert NO_HYPERBOLA not in dock.velocity_note.text()


def test_switching_line_clears_the_box_note(plugin):
    s, dock = plugin.session, plugin.profile_dock
    _noise_box_note(plugin)
    s.open_line(s.keys()[1])
    assert NO_HYPERBOLA not in dock.velocity_note.text()
    s.open_line(s.keys()[0])
    assert NO_HYPERBOLA not in dock.velocity_note.text()


def test_turning_velocity_off_clears_the_box_note(plugin):
    dock = plugin.profile_dock
    _noise_box_note(plugin)
    for on in (False, True):
        plugin.act_velocity.setChecked(on)
        plugin.act_velocity.triggered.emit(on)
        assert NO_HYPERBOLA not in dock.velocity_note.text()


def test_a_saved_traced_fit_refits_to_the_velocity_shown(plugin):
    v, dock = _view(plugin), plugin.profile_dock
    _drag(v, *_box_around(v))
    shown = dock.velocity_fit_result()
    assert shown is not None
    dock.save_fit_button.click()
    key = plugin.session.keys()[0]
    stored = next(iter(plugin.session.line_for_key(key).velocity_fits.values()))
    distance = plugin.session.line_for_key(key).distance_along()
    again = refit(stored, distance, dock._line_zero())
    assert round(again.v_m_ns, 4) == round(shown.v_m_ns, 4)
    assert round(stored.v_m_ns, 4) == round(shown.v_m_ns, 4)


def test_a_traced_fit_on_a_line_with_time_zero_refits_on_the_lines_clock(plugin, tmp_path):
    # The tracer runs on the line's own clock and the dots are kept on the
    # radar clock. With Time zero at the direct wave's first break the two
    # differ, so the dots make a round trip that a line without Time zero
    # never makes.
    s, v, dock = plugin.session, _view(plugin), plugin.profile_dock
    path = _write_planted(tmp_path / "raw", "FILE__003.DZT", hyperbola=True, direct_wave=True)
    line = Line.open(path, GridPlacement("A", "y", 3.0, 0.0))
    s.add_lines([line])
    key = s.keys()[-1]
    s.set_profiles(key, line.load())
    s.append_step(key, build_step("time_zero", mode="first_break"))
    s.open_line(key)
    zero = dock._line_zero()
    assert zero > 1.0  # the first break, not the radar's own zero
    _drag(v, *_box_around(v))
    shown = dock.velocity_fit_result()
    assert shown is not None
    dock.save_fit_button.click()
    stored = next(iter(s.line_for_key(key).velocity_fits.values()))
    distance = s.line_for_key(key).distance_along()
    again = refit(stored, distance, dock._line_zero())
    assert again.v_m_ns == pytest.approx(shown.v_m_ns, rel=1e-9)
    # On the line's clock each dot lies on the planted edge, which plant puts
    # on t(x) on the planted rows: PAD rows down the file's radar clock.
    radar = Radargram.from_profile(line.load()[0]).times_ns()
    planted = np.sqrt(15.0**2 + 4.0 * (distance - distance[APEX]) ** 2 / V**2)
    edge = np.interp(PAD + planted / REAL_DT_NS, np.arange(radar.size), radar)
    for trace, t_radar in stored.points:
        assert retime_ns(t_radar, 0.0, zero) == pytest.approx(
            retime_ns(edge[trace], 0.0, zero), abs=REAL_PERIOD_NS / 8
        )


def test_a_traced_fit_without_time_zero_shows_the_radar_clock_note(plugin):
    # The tracer follows no Time zero rule (spec §6, revised), so a traced fit
    # gets no note of its own; with no Time zero step it gets the radar-clock
    # note a clicked fit gets.
    v, dock = _view(plugin), plugin.profile_dock
    _drag(v, *_box_around(v))
    assert dock.velocity_points()
    note = dock.velocity_note.text()
    assert note.startswith("Times are from the radar's own zero; the first break is at ")
    assert note.endswith("Add a Time zero step to measure from it.")
    assert "traced edge" not in note


def test_a_box_across_a_carry_is_refused(qgis_app, tmp_path):
    # A GPS line carried 1.5 m between traces 59 and 60 (one wheel step). The tracer
    # measures by the wheel, and a carry is a break it does not reach across (#262).
    session = SiteSession()
    dock = ProfileDock(session)
    try:
        dock.resize(900, 360)
        dock.show()
        session.new_site(tmp_path)
        session.set_site_crs(CRS)
        dock.set_velocity_fit_mode(True)
        wheel = 1.0 / 60.0
        carried = {0: 0.0, 59: 59 * wheel, 60: 59 * wheel + 1.5, N_TRACES - 1: 118 * wheel + 1.5}
        line = walked_gps_line(
            tmp_path / "raw", "FILE__001.DZT", carried, n_traces=N_TRACES, traces_per_metre=60.0
        )
        session.add_lines([line])
        key = session.line_key(line)
        session.open_line(key)
        session.set_profiles(key, line.load())
        hand = [(50, 17.0), (40, 18.0), (30, 20.0)]
        for tr, ns in hand:
            dock.view.velocity_point_requested.emit(tr, ns)
        before = dock.velocity_points()
        assert len(before) == 3
        dock.view.velocity_box_drawn.emit(30, 90, 8.0, 30.0)  # 59 -> 60 inside it
        assert dock.velocity_points() == before
        assert dock._box_note == CROSSES_CARRY_BOX
        assert dock.velocity_note.text().startswith(CROSSES_CARRY_BOX)
    finally:
        dock.hide()
        dock.deleteLater()
