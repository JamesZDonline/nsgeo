"""Trim traces (#241): the profile draws trimmed traces as the no-data hatch.

A trimmed column is NaN in the expanded radargram the picture is made from; the view hatches it,
names it in the read-out, refuses a pick on it and greys a pick or a fit point sitting on it.
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.model import Line, Trim
from nsgeo.velocity_fit import StoredFit
from nsgeo_qgis.layers import SiteLayers
from nsgeo_qgis.render.qimage import RadargramImage
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.profile_dock import ProfileDock
from nsgeo_qgis.ui.profile_view import BACKGROUND, NO_DATA_HATCH, PICK_COLOUR, TRIMMED_COLOUR
from plugin_testing import LAT0, LON0, M_PER_DEG, open_gps, send_hover, synthetic_dzt
from plugin_testing import synthetic_gps_dzt as _gps_dzt
from qgis.core import QgsProject
from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtTest import QTest

N = 60


@pytest.fixture
def bare(qgis_app, tmp_path):
    session = SiteSession()
    dock = ProfileDock(session)
    dock.resize(900, 360)
    dock.show()
    session.new_site(tmp_path)
    session.set_site_crs("EPSG:32632")
    session.add_grid(Grid("A", (500.0, 700.0), 12.0, 5.0, 11.0, "EPSG:32632", 0.5))
    layers = SiteLayers(session, project=QgsProject.instance())  # the pick store
    yield session, dock, tmp_path
    layers.detach()
    QgsProject.instance().clear()
    dock.hide()
    dock.deleteLater()


def _tape(tmp_path):
    path = synthetic_dzt(tmp_path / "raw", "FILE__001.DZT", n_traces=N, traces_per_metre=10.0)
    return Line.open(path, GridPlacement("A", "y", 1.0, 0.0, 1, "one"))


def _gps(tmp_path):
    track = [(t, LAT0 + t * 0.1 / M_PER_DEG, LON0, 4) for t in (0, N - 1)]
    path = _gps_dzt(tmp_path / "raw", "FILE__002.DZT", track, n_traces=N, traces_per_metre=10.0)
    return open_gps(path)


def _open(session, line):
    session.add_lines([line])
    key = session.keys()[-1]
    session.open_line(key)
    session.set_profiles(key, line.load())
    return key


def _retrim(session, dock, key, *trims):
    """Set the line's trims and draw it again, as a trim edit does."""
    line = dataclasses.replace(session.line_for_key(key), trims=tuple(trims))
    session._replace_line(key, line)
    session.set_profiles(key, line.load())
    dock._render()
    return line


def _colours(dock, trace_lo, trace_hi):
    """The colours in a block of pixels across traces `trace_lo`..`trace_hi` (inclusive)."""
    view = dock.view
    t = view.transform
    shot = view.grab_image()
    r = view.image_rect()
    x0 = t.x_of_trace(float(trace_lo)) if t.axis is None else t.x_of_traces(np.array([trace_lo]))[0]
    x1 = (
        t.x_of_trace(float(trace_hi + 1))
        if t.axis is None
        else t.x_of_traces(np.array([trace_hi + 1.0]))[0]
    )
    xa, xb = sorted((x0, x1))
    out = set()
    for x in np.linspace(xa + 1.5, xb - 1.5, 9):
        for y in np.linspace(20, r.height() - 20, 9):
            c = shot.pixelColor(int(r.left() + x), int(r.top() + y))
            out.add((c.red(), c.green(), c.blue()))
    return out


HATCH_COLOURS = {(c.red(), c.green(), c.blue()) for c in (NO_DATA_HATCH, BACKGROUND)}


@pytest.mark.parametrize("make", [_tape, _gps], ids=["tape", "gps"])
def test_trimmed_columns_are_hatched(bare, make):
    session, dock, tmp_path = bare
    key = _open(session, make(tmp_path))
    assert not _colours(dock, 20, 29) <= HATCH_COLOURS  # live data before the trim
    _retrim(session, dock, key, Trim(20, 29))
    inside = _colours(dock, 20, 29)
    assert inside <= HATCH_COLOURS
    assert (NO_DATA_HATCH.red(), NO_DATA_HATCH.green(), NO_DATA_HATCH.blue()) in inside
    assert not _colours(dock, 40, 49) <= HATCH_COLOURS
    assert not _colours(dock, 0, 9) <= HATCH_COLOURS


def test_the_shown_radargram_stays_compacted_and_the_picture_full_width(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _retrim(session, dock, key, Trim(20, 29))
    assert dock._shown_radargram.n_traces == N - 10
    assert dock._shown_radargram.trace_index is not None
    assert dock.view.transform.n_traces == N
    assert dock.image.rg.n_traces == N


def test_readout_over_trimmed_traces(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _retrim(session, dock, key, Trim(2, 4), Trim(7, 7))
    view = dock.view
    t = view.transform
    r = view.image_rect()

    def over(trace):
        send_hover(view, QPoint(r.left() + int(t.x_of_trace(trace + 0.5)), r.top() + 100))
        return view.readout_text()

    assert over(3).endswith("(trimmed: traces 2–4)")
    assert over(7).endswith("(trimmed: trace 7)")
    assert "trimmed" not in over(10)


def test_display_gain_ignores_trimmed_traces(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    before = dock.image.limit
    profile = session.profiles_for(key)[0]
    spiked = profile.data.copy()
    spiked[:, 20:30] = 1_000_000_000
    session.set_profiles(key, [dataclasses.replace(profile, data=spiked)])
    dock._render()
    assert dock.image.limit > 100 * before  # the spike is live data until it is trimmed
    _retrim_with(session, dock, key, [dataclasses.replace(profile, data=spiked)], Trim(20, 29))
    assert dock.image.limit == pytest.approx(before, rel=0.05)


def _retrim_with(session, dock, key, profiles, *trims):
    line = dataclasses.replace(session.line_for_key(key), trims=tuple(trims))
    session._replace_line(key, line)
    session.set_profiles(key, profiles)
    dock._render()


def test_a_blank_column_is_transparent_and_a_stray_nan_is_not():
    from nsgeo.processing import Radargram

    data = np.random.default_rng(1).normal(size=(8, 6))
    data[:, 2] = np.nan
    data[3, 4] = np.nan
    image = RadargramImage(Radargram(data=data, dt_ns=0.5, t0_ns=0.0)).image
    assert image.pixelColor(2, 1).alpha() == 0
    assert image.pixelColor(4, 3).alpha() == 255
    assert image.pixelColor(0, 1).alpha() == 255


def test_a_click_on_a_trimmed_column_picks_nothing(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _retrim(session, dock, key, Trim(20, 29))
    view = dock.view
    view.set_pick_mode(True)
    got = []
    view.pick_requested.connect(lambda tr, ns: got.append(tr))
    t = view.transform
    r = view.image_rect()
    for trace in (25, 40):
        p = QPoint(r.left() + int(t.x_of_trace(trace + 0.5)), r.top() + 100)
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    assert got == [40]


def _pick_colour(dock, trace, time_ns):
    view = dock.view
    t = view.transform
    shot = view.grab_image()
    r = view.image_rect()
    x = r.left() + t.x_of_trace(trace + 0.5)
    y = r.top() + t.y_of_time(time_ns)
    # The marker is a triangle whose tip is at (x, y) and whose body sits above it.
    c = shot.pixelColor(int(x), int(y) - 4)
    return (c.red(), c.green(), c.blue())


def test_a_pick_on_a_trimmed_trace_is_drawn_grey_and_comes_back_on_undo(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    session.picks.add_pick(key, 25, 10.0)
    session.picks.add_pick(key, 45, 10.0)
    dock._render()
    grey = (TRIMMED_COLOUR.red(), TRIMMED_COLOUR.green(), TRIMMED_COLOUR.blue())
    red = (PICK_COLOUR.red(), PICK_COLOUR.green(), PICK_COLOUR.blue())
    assert _pick_colour(dock, 25, 10.0) == red
    _retrim(session, dock, key, Trim(20, 29))
    assert _pick_colour(dock, 25, 10.0) == grey
    assert _pick_colour(dock, 45, 10.0) == red  # a pick off the trim is untouched
    assert len(session.picks.picks_for(key)) == 2  # kept, not deleted
    _retrim(session, dock, key)  # Undo
    assert _pick_colour(dock, 25, 10.0) == red


def test_every_trace_trimmed_shows_the_message(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    dock.gain_strip.show()
    dock._push_headroom()
    assert dock.gain_strip.headroom is not None
    session.line_corrections.trim(key, Trim(0, N - 1))
    assert dock.view._message == "Every trace on this line is trimmed"
    assert dock.view._image is None
    assert dock.image is None
    assert dock.gain_strip.headroom is None
    # A display change must not draw the untrimmed picture over the message again.
    dock.percentile_slider.setValue(900)
    dock.colormap_combo.setCurrentIndex(1)
    assert dock.view._image is None
    assert dock.view._message == "Every trace on this line is trimmed"
    assert dock.gain_strip.headroom is None
    session.line_corrections.undo_trim(key, 0)  # Undo: the line comes back
    assert dock.view._image is not None
    assert dock.gain_strip.headroom is not None


def test_opening_a_line_already_all_trimmed_shows_the_trim_message(bare):
    """Not "steps can't run": the line has no picture because every trace is trimmed,
    both when its samples arrive after it opens and when it opens with them loaded."""
    session, dock, tmp_path = bare
    line = dataclasses.replace(_tape(tmp_path), trims=(Trim(0, N - 1),))
    key = _open(session, line)  # opens, then its samples arrive (`_on_line_loaded`)
    assert dock.view._message == "Every trace on this line is trimmed"
    other_path = synthetic_dzt(tmp_path / "raw", "FILE__003.DZT", n_traces=N, traces_per_metre=10.0)
    other = Line.open(other_path, GridPlacement("A", "y", 2.0, 0.0, 1, "two"))
    _open(session, other)
    assert dock.view._image is not None
    session.open_line(key)  # its samples are already here (`_show_line`)
    assert dock.view._image is None
    assert dock.view._message == "Every trace on this line is trimmed"


def test_a_saved_velocity_fit_point_on_a_trimmed_trace_is_greyed_and_left_out_of_a_refit(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    # Five points on a hyperbola about trace 30 (0.1 m a trace), v = 0.1 m/ns
    v, t0 = 0.1, 20.0
    pts = tuple(
        (tr, float(np.sqrt(t0**2 + (2 * (tr - 30) * 0.1 / v) ** 2))) for tr in (30, 22, 38, 45, 15)
    )
    fit = StoredFit(t0, v, 0.001, 0.1, 30, pts, "2026-10-23T00:00:00+00:00")
    session.line_velocity.add_velocity_fit(key, fit)
    dock._render()
    assert _point_colour(dock, 22, pts[1][1] - dock.shown_zero_ns()) != (150, 150, 150)
    saved = dock._saved_velocity_curves()
    assert len(saved) == 1 and len(saved[0]) > 2
    shown = dock.shown_zero_ns()
    grey = (TRIMMED_COLOUR.red(), TRIMMED_COLOUR.green(), TRIMMED_COLOUR.blue())
    _retrim(session, dock, key, Trim(20, 24))  # the point at trace 22
    drawn = dock.view._saved_velocity_points
    assert [tr for tr, _ in drawn] == [30, 22, 38, 45, 15]
    # Only the trimmed point is marked; the others show as the curve, as before.
    assert _point_colour(dock, 38, pts[2][1] - shown) != grey
    assert dock.view.trimmed_run(22) is not None and dock.view.trimmed_run(38) is None
    trimmed_curve = dock._saved_velocity_curves()
    assert len(trimmed_curve) == 1 and len(trimmed_curve[0]) > 2  # refitted from four points
    assert trimmed_curve != saved
    assert _point_colour(dock, 22, pts[1][1] - shown) == grey
    _retrim(session, dock, key)  # Undo
    assert dock._saved_velocity_curves() == saved


def _point_colour(dock, trace, time_ns):
    view = dock.view
    t = view.transform
    shot = view.grab_image()
    r = view.image_rect()
    c = shot.pixelColor(
        int(r.left() + t.x_of_trace(trace + 0.5)), int(r.top() + t.y_of_time(time_ns))
    )
    return (c.red(), c.green(), c.blue())


def test_a_click_on_an_all_trimmed_line_picks_nothing_and_picks_are_grey(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    session.picks.add_pick(key, 30, 10.0)
    _retrim(session, dock, key, Trim(0, N - 1))
    view = dock.view
    assert view.trimmed_run(30) == (0, N - 1)
    view.set_pick_mode(True)
    got = []
    view.pick_requested.connect(lambda tr, ns: got.append(tr))
    t = view.transform
    r = view.image_rect()
    p = QPoint(r.left() + int(t.x_of_trace(30.5)), r.top() + 100)
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    assert got == []
    assert _pick_colour(dock, 30, 10.0) == (
        TRIMMED_COLOUR.red(),
        TRIMMED_COLOUR.green(),
        TRIMMED_COLOUR.blue(),
    )


def test_a_line_loading_after_a_trimmed_one_keeps_none_of_its_trims(bare):
    session, dock, tmp_path = bare
    first = _open(session, _tape(tmp_path))
    _retrim(session, dock, first, Trim(20, 29))
    assert dock.view.trimmed_run(25) is not None
    second_path = synthetic_dzt(
        tmp_path / "raw", "FILE__003.DZT", n_traces=N, traces_per_metre=10.0
    )
    second = Line.open(second_path, GridPlacement("A", "y", 2.0, 0.0, 1, "two"))
    session.add_lines([second])
    key = session.keys()[-1]
    session.open_line(key)  # its samples have not arrived
    assert dock.view.trimmed_run(25) is None
    view = dock.view
    view.set_pick_mode(True)
    got = []
    view.pick_requested.connect(lambda tr, ns: got.append(tr))
    t = view.transform
    r = view.image_rect()
    p = QPoint(r.left() + int(t.x_of_trace(25.5)), r.top() + 100)
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    assert got == [25]


def test_the_session_refuses_a_pick_on_a_trimmed_trace(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _retrim(session, dock, key, Trim(20, 29))
    with pytest.raises(ValueError, match="trimmed"):
        session.picks.add_pick(key, 25, 10.0)
    session.picks.add_pick(key, 40, 10.0)


def test_a_velocity_click_on_a_trimmed_column_adds_no_point(bare):
    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    _retrim(session, dock, key, Trim(20, 29))
    dock.view.set_velocity_fit_mode(True)
    view = dock.view
    t = view.transform
    r = view.image_rect()
    for trace in (25, 40):
        p = QPoint(r.left() + int(t.x_of_trace(trace + 0.5)), r.top() + 100)
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    assert [tr for tr, _ in dock.velocity_points()] == [40]


def test_the_dialog_applies_the_fit_the_profile_draws_when_a_point_is_trimmed(bare):
    from nsgeo_qgis.ui.velocity_fits import fits_at_line_zero

    session, dock, tmp_path = bare
    key = _open(session, _tape(tmp_path))
    v, t0 = 0.1, 20.0
    # The point on trace 22 is off the hyperbola, so leaving it out changes the velocity.
    pts = tuple(
        (tr, float(np.sqrt(t0**2 + (2 * (tr - 30) * 0.1 / v) ** 2)) + (5.0 if tr == 22 else 0.0))
        for tr in (30, 22, 38, 45, 15)
    )
    session.line_velocity.add_velocity_fit(
        key, StoredFit(t0, 0.2, 0.001, 0.1, 30, pts, "2026-10-23T00:00:00+00:00")
    )
    _retrim(session, dock, key, Trim(20, 24))
    fits, failed = fits_at_line_zero(session, key)
    (applied,) = fits.values()
    assert not failed
    assert applied.v_m_ns == pytest.approx(0.1, rel=1e-6)  # the four true points only
    assert applied.t0_ns == pytest.approx(20.0, rel=1e-6)
