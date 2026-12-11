"""The Profile panel's Spectrum view (#34): each trace's frequency content in dB.

The spectrum is drawn as a radargram whose rows are frequency bins, so the view's
transform, zoom, ruler, trims and cursor work unchanged; these tests pin what
differs: the picture, the axes and read-out, what hides, the windows across a
toggle, and the toolbar modes that give way.
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.model import Line, Trim
from nsgeo.processing import Radargram, build_step, nyquist_mhz
from nsgeo.render import colormap, colormap_names
from nsgeo.spectrum import open_extent_mhz, spectrum_size, to_db, trace_spectra
from nsgeo_qgis.layers import SiteLayers
from nsgeo_qgis.plugin import PICK_TIP, SPECTRUM_PICK_TIP, VELOCITY_TIP
from nsgeo_qgis.render.qimage import RadargramImage, SpectrumImage
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.processing_dock import SPECTRUM_ON_CUT_TIP, SPECTRUM_TIP, VIEW_OFF_TIP
from nsgeo_qgis.ui.profile_dock import SPECTRUM_AXIS_TIP, ProfileDock, spectrum_rows
from nsgeo_qgis.ui.profile_view import (
    BAND_LINE_COLOUR,
    CUTOFF_COLOUR,
    PICK_COLOUR,
    ProfileView,
)
from plugin_testing import send_hover, synthetic_dzt
from qgis.core import QgsProject
from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QMessageBox


def _rgba(image, x: int, y: int) -> tuple[int, int, int, int]:
    c = image.pixelColor(x, y)
    return (c.red(), c.green(), c.blue(), c.alpha())


def _entry(name: str, i: int) -> tuple[int, int, int, int]:
    r, g, b = (int(v) for v in colormap(name)[i])
    return (r, g, b, 255)


DB = np.array([[0.0, -30.0], [-60.0, -90.0], [np.nan, -np.inf]])


def test_spectrum_image_maps_db_onto_the_range(qgis_app) -> None:
    image = SpectrumImage(Radargram(DB, 5.0, -2.5), 60.0, "amp_heat").image
    assert (image.width(), image.height()) == (2, 3)
    assert _rgba(image, 0, 0) == _entry("amp_heat", 255)
    assert _rgba(image, 1, 0) == _entry("amp_heat", 128)
    assert _rgba(image, 0, 1) == _entry("amp_heat", 0)
    assert _rgba(image, 1, 1) == _entry("amp_heat", 0)
    assert _rgba(image, 0, 2)[3] == 0
    assert _rgba(image, 1, 2) == _entry("amp_heat", 0)


def test_spectrum_image_with_display_changes_range(qgis_app) -> None:
    first = SpectrumImage(Radargram(DB, 5.0, -2.5), 60.0, "amp_heat")
    narrower = first.with_display(range_db=30.0)
    assert narrower.range_db == 30.0 and narrower.colormap_name == "amp_heat"
    assert _rgba(narrower.image, 1, 0) == _entry("amp_heat", 0)
    other = first.with_display(colormap_name="amp_white_high")
    assert _rgba(other.image, 0, 0) == _entry("amp_white_high", 255)


# ---- the view's spectrum mode ---------------------------------------------------
N_TR, N_BINS, DF = 10, 50, 5.0  # rows are 5 MHz bins, centred: t0 = -df/2


@pytest.fixture
def spectrum_view(qgis_app):
    v = ProfileView()
    v.resize(700, 400)
    v.show()
    v.set_axes(N_TR, N_BINS, -DF / 2, DF)
    db = -np.tile(np.arange(N_BINS, dtype=float)[:, None], (1, N_TR))
    db[4, 3] = -12.4
    db[6, 3] = np.nan
    v.set_image(SpectrumImage(Radargram(db, DF, -DF / 2), 60.0, "amp_heat").image)
    yield v, db
    v.hide()
    v.deleteLater()


def _hover_bin(v, trace: int, row: int) -> None:
    t, r = v.transform, v.image_rect()
    x = int(r.left() + t.x_of_trace(trace + 0.5))
    y = int(r.top() + t.y_of_time(t.t0_ns + (row + 0.5) * t.dt_ns))
    send_hover(v, QPoint(x, y))


def test_spectrum_axis_ticks_read_mhz(spectrum_view) -> None:
    v, db = spectrum_view
    v.set_axis_units("sample", "m")
    t = v.transform
    assert v._axis_ticks("sample", t) != v._time_ticks(t)
    v.set_spectrum(db)
    assert v.spectrum_mode
    assert v._axis_ticks("sample", t) == v._time_ticks(t)
    assert v._axis_ticks("m", t) == v._time_ticks(t)
    assert v._axis_caption("left") == "MHz ▾" and v._axis_caption("right") == "MHz ▾"
    v.set_spectrum(None)
    assert not v.spectrum_mode
    assert v._axis_caption("left") == "sample ▾"


def test_spectrum_readout(spectrum_view) -> None:
    v, db = spectrum_view
    v.set_spectrum(db)
    _hover_bin(v, 3, 4)
    assert v.readout_text() == "trace 3 · 20 MHz · -12 dB"
    _hover_bin(v, 3, 6)
    assert v.readout_text() == "trace 3 · 30 MHz"


def test_spectrum_readout_minus_infinity(spectrum_view) -> None:
    v, db = spectrum_view
    db = db.copy()
    db[2, 1] = -np.inf
    v.set_spectrum(db)
    _hover_bin(v, 1, 2)
    assert v.readout_text() == "trace 1 · 10 MHz · −∞ dB"


def _has_colour(image, colour, tol: int = 8) -> bool:
    arr = image.convertToFormat(image.Format.Format_RGB32)
    w, h = arr.width(), arr.height()
    ptr = arr.constBits()
    ptr.setsize(arr.sizeInBytes())
    px = np.frombuffer(ptr, dtype=np.uint8).reshape(h, arr.bytesPerLine() // 4, 4)[:, :w, :3]
    target = np.array([colour.blue(), colour.green(), colour.red()])
    return bool((np.abs(px.astype(int) - target).max(axis=2) <= tol).any())


def test_spectrum_hides_time_overlays(spectrum_view) -> None:
    v, db = spectrum_view
    v.set_picks([(2, 40.0), (5, 100.0)])
    v.set_slice_band(60.0, 90.0)
    v.set_cutoff(150.0)
    assert _has_colour(v.grab_image(), PICK_COLOUR)
    assert _has_colour(v.grab_image(), CUTOFF_COLOUR)
    v.set_spectrum(db)
    shown = v.grab_image()
    assert not _has_colour(shown, PICK_COLOUR)
    assert not _has_colour(shown, CUTOFF_COLOUR)
    assert v._slice_band_bounds(v.transform) is None
    v.set_spectrum(None)
    assert _has_colour(v.grab_image(), PICK_COLOUR)


def test_spectrum_cutoff_is_not_grabbed(spectrum_view) -> None:
    v, db = spectrum_view
    v.set_cutoff(100.0)
    v.set_spectrum(db)
    r = v.image_rect()
    y = v.transform.y_of_time(100.0)
    assert not v._near_cutoff(100.0, y)
    moved = []
    v.cutoff_dragged.connect(moved.append)
    QTest.mousePress(
        v,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + 100, int(r.top() + y)),
    )
    QTest.mouseRelease(
        v,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(r.left() + 100, int(r.top() + y) + 40),
    )
    assert moved == []


def test_spectrum_refuses_pick_and_velocity_clicks(spectrum_view) -> None:
    v, db = spectrum_view
    v.set_spectrum(db)
    picks, asked, points = [], [], []
    v.pick_requested.connect(lambda *a: picks.append(a))
    v.velocity_mode_requested.connect(lambda: asked.append(True))
    v.velocity_point_requested.connect(lambda *a: points.append(a))
    r = v.image_rect()
    p = QPoint(r.left() + 60, r.top() + 60)
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, p)
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, p)
    v.set_pick_mode(True)
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    v.set_pick_mode(False)
    v.set_velocity_fit_mode(True)
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    assert picks == [] and asked == [] and points == []


def test_band_lines_draw_only_in_spectrum(spectrum_view) -> None:
    v, db = spectrum_view
    v.set_band_lines([(100.0, "Low 100 MHz")])
    assert not _has_colour(v.grab_image(), BAND_LINE_COLOUR)
    v.set_spectrum(db)
    shown = v.grab_image()
    assert _has_colour(shown, BAND_LINE_COLOUR)
    r = v.image_rect()
    y = int(r.top() + v.transform.y_of_time(100.0))
    row = shown.copy(r.left(), y - 1, r.width(), 3)
    assert _has_colour(row, BAND_LINE_COLOUR)
    v.set_band_lines([])
    assert not _has_colour(v.grab_image(), BAND_LINE_COLOUR)


# ---- the dock's Spectrum button ---------------------------------------------------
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
    layers = SiteLayers(session, project=QgsProject.instance())
    yield session, dock, tmp_path
    layers.detach()
    QgsProject.instance().clear()
    dock.hide()
    dock.deleteLater()


def _line(tmp_path, name="FILE__001.DZT", offset=1.0):
    path = synthetic_dzt(tmp_path / "raw", name, n_traces=N, traces_per_metre=10.0)
    return Line.open(path, GridPlacement("A", "y", offset, 0.0, 1, name[:-4]))


def _open(session, line):
    session.add_lines([line])
    key = session.keys()[-1]
    session.open_line(key)
    session.set_profiles(key, line.load())
    return key


def _spectrum_of(dock):
    """What the dock's spectrum should be: that of the record the time view shows."""
    rg = dock.current_radargram()
    return spectrum_rows(rg)


def _whole_height(t) -> bool:
    return t.time_lo <= t.t0_ns + t.dt_ns / 2 and t.time_hi >= t.t_end - t.dt_ns / 2


def test_the_profile_bar_has_no_spectrum_button(bare) -> None:
    """Spectrum is turned on from the Processing panel's View menu, beside Difference: the
    Profile bar keeps its labels as they were before it."""
    from qgis.PyQt.QtWidgets import QAbstractButton, QLabel

    _session, dock, _ = bare
    assert not hasattr(dock, "spectrum_button")
    assert not [b for b in dock.findChildren(QAbstractButton) if b.text() == "Spectrum"]
    assert dock.slice_band_button.text() == "Show slice band"
    assert [lab for lab in dock.findChildren(QLabel) if lab.text() == "Display gain"]
    assert not dock.spectrum_active


def test_spectrum_renders_db_rows(bare) -> None:
    session, dock, tmp_path = bare
    _open(session, _line(tmp_path))
    rg = dock.current_radargram()
    dock.set_spectrum_mode(True)
    assert dock.spectrum_active and dock.view.spectrum_mode
    n_freq, df = spectrum_size(rg.n_samples, rg.dt_ns)
    t = dock.view.transform
    assert t.n_samples == n_freq
    assert t.dt_ns == pytest.approx(df)
    assert t.t0_ns == pytest.approx(-df / 2)
    assert isinstance(dock.image, SpectrumImage)
    np.testing.assert_allclose(
        dock.image.rg.data, to_db(trace_spectra(rg.data, rg.dt_ns)), equal_nan=True
    )
    assert dock.view._axis_caption("left") == "MHz ▾"
    dock.set_spectrum_mode(False)
    assert not dock.view.spectrum_mode
    assert isinstance(dock.image, RadargramImage)


def _lowpass(session, key, rg, fraction: float = 1 / 6) -> None:
    session.append_step(
        key, build_step("bandpass", low_mhz=0.0, high_mhz=nyquist_mhz(rg.dt_ns) * fraction)
    )


def test_spectrum_opens_on_the_60db_extent_and_fit_height_shows_nyquist(bare) -> None:
    session, dock, tmp_path = bare
    key = _open(session, _line(tmp_path))
    _lowpass(session, key, dock.current_radargram())
    dock.set_spectrum_mode(True)
    rows = _spectrum_of(dock)
    top = open_extent_mhz(rows.data, rows.dt_ns)
    t = dock.view.transform
    assert top < 0.6 * (t.t_end - t.dt_ns / 2)
    assert t.time_lo == pytest.approx(t.t0_ns)
    assert t.time_hi == pytest.approx(top + rows.dt_ns / 2)
    dock.view.fit_height()
    assert _whole_height(dock.view.transform)
    session.append_step(key, build_step("dewow", window_ns=4.0))  # a stack edit
    assert _whole_height(dock.view.transform)


def test_toggle_keeps_the_trace_window(bare) -> None:
    session, dock, tmp_path = bare
    _open(session, _line(tmp_path))
    view = dock.view
    t = view.transform
    view.transform = t.with_window(10.0, 30.0, t.time_lo, t.time_hi)
    dock.set_spectrum_mode(True)
    s = view.transform
    assert (s.trace_lo, s.trace_hi) == pytest.approx((10.0, 30.0))
    dock.set_spectrum_mode(False)
    back = view.transform
    assert (back.trace_lo, back.trace_hi) == pytest.approx((10.0, 30.0))
    assert _whole_height(back)


def test_held_windows_are_kept_per_mode(bare) -> None:
    session, dock, tmp_path = bare
    first = _open(session, _line(tmp_path))
    second_line = _line(tmp_path, "FILE__002.DZT", offset=2.0)
    view = dock.view
    t = view.transform
    view.transform = t.with_window(t.trace_lo, t.trace_hi, 20.0, 40.0)  # a time zoom
    _open(session, second_line)
    assert (view.transform.time_lo, view.transform.time_hi) == pytest.approx((20.0, 40.0))
    dock.set_spectrum_mode(True)
    s = view.transform
    view.transform = s.with_window(s.trace_lo, s.trace_hi, 300.0, 700.0)  # a frequency zoom
    session.open_line(first)
    f = view.transform
    assert (f.time_lo, f.time_hi) == pytest.approx((300.0, 700.0))
    # Back in time: a toggle opens on the whole record (never the 300-700 MHz window),
    # and that is what the next line on the ruler is held to.
    dock.set_spectrum_mode(False)
    assert _whole_height(view.transform)
    session.open_line(session.keys()[-1])
    assert _whole_height(view.transform)
    # And the frequency hold is still there for Spectrum.
    dock.set_spectrum_mode(True)
    s = view.transform
    view.transform = s.with_window(s.trace_lo, s.trace_hi, 400.0, 600.0)
    session.open_line(first)
    f = view.transform
    assert (f.time_lo, f.time_hi) == pytest.approx((400.0, 600.0))


def test_stack_edit_keeps_the_frequency_window(bare) -> None:
    session, dock, tmp_path = bare
    key = _open(session, _line(tmp_path))
    session.append_step(key, build_step("time_cutoff", end_ns=90.0))
    dock.set_spectrum_mode(True)
    s = dock.view.transform
    dock.view.transform = s.with_window(s.trace_lo, s.trace_hi, 200.0, 500.0)
    session.replace_step(key, 0, build_step("time_cutoff", end_ns=85.0))
    f = dock.view.transform
    assert (f.time_lo, f.time_hi) == pytest.approx((200.0, 500.0))


def test_trimmed_columns_are_blank_in_spectrum(bare) -> None:
    session, dock, tmp_path = bare
    key = _open(session, _line(tmp_path))
    line = dataclasses.replace(session.line_for_key(key), trims=(Trim(5, 9),))
    session._replace_line(key, line)
    session.set_profiles(key, line.load())
    dock.set_spectrum_mode(True)
    image = dock.image.image
    assert image.width() == N
    for x in range(5, 10):
        assert image.pixelColor(x, 3).alpha() == 0
    assert image.pixelColor(2, 3).alpha() == 255
    # The dB reference comes from the kept traces only: their strongest is 0 dB.
    assert np.nanmax(dock.image.rg.data) == pytest.approx(0.0)


def test_preview_shows_its_spectrum_and_returns(bare) -> None:
    session, dock, tmp_path = bare
    working = _open(session, _line(tmp_path))
    other_line = _line(tmp_path, "FILE__002.DZT", offset=2.0)
    session.add_lines([other_line])
    other = session.keys()[-1]
    session.set_profiles(other, other_line.load())
    session.open_line(working)
    dock.set_spectrum_mode(True)
    s = dock.view.transform
    dock.view.transform = s.with_window(s.trace_lo, s.trace_hi, 250.0, 650.0)
    session.set_preview(other, 3)
    assert "PREVIEW" in dock.windowTitle()
    assert dock.view.spectrum_mode and dock.spectrum_active
    session.set_preview(None)
    assert "PREVIEW" not in dock.windowTitle()
    assert dock.view.spectrum_mode
    back = dock.view.transform
    assert (back.time_lo, back.time_hi) == pytest.approx((250.0, 650.0))


def test_display_controls_swap(bare) -> None:
    session, dock, tmp_path = bare
    _open(session, _line(tmp_path))
    assert dock.percentile_slider.isVisible() and not dock.spectrum_range_slider.isVisible()
    assert dock.colormap_combo.isVisible() and not dock.spectrum_colormap_combo.isVisible()
    dock.set_spectrum_mode(True)
    assert not dock.percentile_slider.isVisible() and dock.spectrum_range_slider.isVisible()
    assert not dock.colormap_combo.isVisible() and dock.spectrum_colormap_combo.isVisible()
    assert dock.spectrum_range_slider.value() == 60
    assert dock.spectrum_range_label.text() == "60 dB"
    assert [
        dock.spectrum_colormap_combo.itemText(i)
        for i in range(dock.spectrum_colormap_combo.count())
    ] == colormap_names(unipolar=True)
    assert dock.spectrum_colormap_combo.currentText() == "amp_heat"
    before = dock.percentile_slider.value()
    dock.spectrum_range_slider.setValue(30)
    assert dock.spectrum_range_label.text() == "30 dB"
    assert dock.image.range_db == 30.0
    assert dock.percentile_slider.value() == before
    dock.set_spectrum_mode(False)
    assert dock.percentile_slider.isVisible() and not dock.spectrum_range_slider.isVisible()
    dock.set_spectrum_mode(True)
    assert dock.spectrum_range_slider.value() == 30  # kept for the session


def test_axis_menu_offers_back_to_time_view_in_spectrum(bare) -> None:
    session, dock, tmp_path = bare
    _open(session, _line(tmp_path))
    dock.set_spectrum_mode(True)
    asked = []
    dock.spectrum_off_requested.connect(lambda: asked.append(True))
    dock._on_axis_menu_requested("left", QPoint(0, 0))
    actions = [a for a in dock.axis_menu.actions() if not a.isSeparator()]
    back, units = actions[0], actions[1:]
    assert back.text() == "Back to time view" and back.isEnabled()
    assert [a.text() for a in units] == ["Time (ns)", "Samples", "Depth (m)"]
    assert all(not a.isEnabled() for a in units)
    assert all(a.toolTip() == SPECTRUM_AXIS_TIP for a in units)
    assert SPECTRUM_AXIS_TIP == "The unit menu comes back in the time view."
    back.trigger()
    assert not dock.spectrum_active and not dock.view.spectrum_mode
    assert asked == [True]
    dock._on_axis_menu_requested("left", QPoint(0, 0))
    actions = dock.axis_menu.actions()
    assert [a.text() for a in actions] == ["Time (ns)", "Samples", "Depth (m)"]
    assert actions[0].isEnabled()


def test_spectrum_waits_out_a_cut(bare) -> None:
    """On a cut the spectrum is off but still asked for; the next line shows it again."""
    session, dock, tmp_path = bare
    key = _open(session, _line(tmp_path))
    dock.set_spectrum_mode(True)
    cut = session.add_cut("A", [(501.0, 701.0), (510.0, 704.0)])
    session.open_line(cut)
    assert dock.spectrum_on and not dock.spectrum_active
    assert not dock.view.spectrum_mode
    session.open_line(key)
    assert dock.spectrum_on and dock.spectrum_active
    assert dock.view.spectrum_mode


def test_a_cut_keeps_the_spectrum_window_held(bare) -> None:
    """A cut is drawn in time, but showing one is not a toggle: the line opened after it
    gets its held frequency window back."""
    session, dock, tmp_path = bare
    first = _open(session, _line(tmp_path))
    dock.set_spectrum_mode(True)
    s = dock.view.transform
    dock.view.transform = s.with_window(s.trace_lo, s.trace_hi, 300.0, 700.0)
    session.open_line(session.add_cut("A", [(501.0, 701.0), (510.0, 704.0)]))
    session.open_line(first)
    f = dock.view.transform
    assert (f.time_lo, f.time_hi) == pytest.approx((300.0, 700.0))


def test_a_cut_preview_keeps_the_spectrum_window(bare) -> None:
    session, dock, tmp_path = bare
    _open(session, _line(tmp_path))
    cut = session.add_cut("A", [(501.0, 701.0), (510.0, 704.0)])
    dock.set_spectrum_mode(True)
    s = dock.view.transform
    dock.view.transform = s.with_window(s.trace_lo, s.trace_hi, 250.0, 650.0)
    session.set_preview(cut, 3)
    assert not dock.view.spectrum_mode
    session.set_preview(None)
    back = dock.view.transform
    assert dock.view.spectrum_mode
    assert (back.time_lo, back.time_hi) == pytest.approx((250.0, 650.0))


def test_a_line_after_a_cut_opens_on_its_60db_extent(bare) -> None:
    session, dock, tmp_path = bare
    first = _line(tmp_path)
    first_key = _open(session, first)
    _lowpass(session, first_key, first.header, fraction=1 / 2)
    dock.set_spectrum_mode(True)
    session.open_line(session.add_cut("A", [(501.0, 701.0), (510.0, 704.0)]))
    other_line = _line(tmp_path, "FILE__002.DZT", offset=2.0)
    session.add_lines([other_line])
    other = session.keys()[-1]
    session.set_profiles(other, other_line.load())
    _lowpass(session, other, other_line.header)
    session.open_line(other)
    rows = _spectrum_of(dock)
    top = open_extent_mhz(rows.data, rows.dt_ns)
    t = dock.view.transform
    assert top < 0.6 * (t.t_end - t.dt_ns / 2)
    assert t.time_hi == pytest.approx(top + rows.dt_ns / 2)


def test_the_next_line_on_a_grid_opens_on_its_own_60db_extent(bare) -> None:
    """The opening on the 60 dB extent is not a zoom: it is not held for the next line."""
    session, dock, tmp_path = bare
    first = _line(tmp_path)
    first_key = _open(session, first)
    _lowpass(session, first_key, first.header, fraction=1 / 2)
    dock.set_spectrum_mode(True)
    other_line = _line(tmp_path, "FILE__002.DZT", offset=2.0)
    session.add_lines([other_line])
    other = session.keys()[-1]
    session.set_profiles(other, other_line.load())
    _lowpass(session, other, other_line.header)
    session.open_line(other)
    rows = _spectrum_of(dock)
    top = open_extent_mhz(rows.data, rows.dt_ns)
    t = dock.view.transform
    assert t.time_hi == pytest.approx(top + rows.dt_ns / 2)


def test_a_line_not_yet_shown_drops_the_last_lines_band_lines(bare) -> None:
    session, dock, tmp_path = bare
    key = _open(session, _line(tmp_path))
    session.append_step(key, build_step("bandpass", low_mhz=100.0, high_mhz=800.0))
    dock.set_spectrum_mode(True)
    assert dock.view._band_lines
    loading = _line(tmp_path, "FILE__002.DZT", offset=2.0)
    session.add_lines([loading])
    session.open_line(session.keys()[-1])  # its samples are not loaded yet
    assert dock.view._band_lines == []


def test_spectrum_axis_caption_marks_its_menu(bare) -> None:
    """The axis menu holds Back to time view, so its caption keeps the menu mark."""
    session, dock, tmp_path = bare
    _open(session, _line(tmp_path))
    dock.set_spectrum_mode(True)
    assert dock.view._axis_caption("left") == "MHz ▾"
    assert dock.view._axis_caption("right") == "MHz ▾"


def test_band_lines_follow_the_stack(bare) -> None:
    session, dock, tmp_path = bare
    key = _open(session, _line(tmp_path))
    dock.set_spectrum_mode(True)
    session.append_step(key, build_step("bandpass", low_mhz=100.0, high_mhz=800.0))
    assert dock.view._band_lines == [(100.0, "Low 100 MHz"), (800.0, "High 800 MHz")]
    session.set_step_enabled(key, 0, False)
    assert dock.view._band_lines == []
    dock.set_spectrum_mode(False)
    session.set_step_enabled(key, 0, True)
    assert dock.view._band_lines == []


def test_difference_view_spectrum(bare) -> None:
    session, dock, tmp_path = bare
    key = _open(session, _line(tmp_path))
    session.append_step(key, build_step("bandpass", low_mhz=100.0, high_mhz=800.0))
    dock.set_spectrum_mode(True)
    dock.set_difference_index(0)
    removed = session.stack_for(key).difference(0)
    np.testing.assert_allclose(
        dock.image.rg.data, to_db(trace_spectra(removed.data, removed.dt_ns)), equal_nan=True
    )


def test_spectrum_mode_changed_emits_active_state(bare) -> None:
    session, dock, tmp_path = bare
    _open(session, _line(tmp_path))
    seen = []
    dock.spectrum_mode_changed.connect(seen.append)
    dock.set_spectrum_mode(True)
    dock.set_spectrum_mode(False)
    dock.set_spectrum_mode(True)
    session.open_line(session.add_cut("A", [(501.0, 701.0), (510.0, 704.0)]))
    assert seen == [True, False, True, False]


def test_gain_strip_stays_hidden_in_spectrum_and_returns(bare) -> None:
    session, dock, tmp_path = bare
    _open(session, _line(tmp_path))
    dock.show_gain_strip([[0.0, 1.0], [50.0, 2.0]], owner="curve")
    assert dock.gain_strip.isVisible()
    dock.set_spectrum_mode(True)
    assert not dock.gain_strip.isVisible()
    dock.show_gain_strip([[0.0, 1.0], [60.0, 3.0]], owner="curve")
    assert not dock.gain_strip.isVisible()
    dock.set_spectrum_mode(False)
    assert dock.gain_strip.isVisible()


# ---- the plugin: Pick and Velocity give way -----------------------------------------
def _plugin(fake_iface, tmp_path):
    import nsgeo_qgis

    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    s = plugin.session
    s.new_site(tmp_path)
    s.add_grid(Grid("A", (500.0, 700.0), 12.0, 5.0, 11.0, "EPSG:32616", 0.5))
    keys = []
    for i, name in enumerate(("FILE__001.DZT", "FILE__002.DZT")):
        p = synthetic_dzt(tmp_path / "raw", name, n_traces=60)
        line = Line.open(p, GridPlacement("A", "y", 0.5 + i, 0.0, 1, p.stem))
        s.add_lines([line])
        keys.append(s.keys()[-1])
        s.set_profiles(keys[-1], line.load())
    s.open_line(keys[0])
    return plugin, keys


def test_spectrum_turns_pick_and_velocity_off_and_greys_them(fake_iface, tmp_path, answer_modal):
    plugin, _keys = _plugin(fake_iface, tmp_path)
    try:
        plugin.act_pick.trigger()
        assert plugin.act_pick.isChecked() and plugin.profile_dock.view._pick_mode
        plugin.profile_dock.set_spectrum_mode(True)
        for act in (plugin.act_pick, plugin.act_velocity):
            assert not act.isChecked() and not act.isEnabled()
            assert act.toolTip() == SPECTRUM_PICK_TIP
        assert SPECTRUM_PICK_TIP == (
            "Picks and velocity fits are made in the time view: turn Spectrum off."
        )
        assert not plugin.profile_dock.view._pick_mode
        plugin.profile_dock.set_spectrum_mode(False)
        assert plugin.act_pick.isEnabled() and plugin.act_velocity.isEnabled()
        assert plugin.act_pick.toolTip() == PICK_TIP
        assert plugin.act_velocity.toolTip() == VELOCITY_TIP
    finally:
        answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
        plugin.unload()


def test_line_switch_keeps_pick_greyed_in_spectrum(fake_iface, tmp_path, answer_modal):
    plugin, keys = _plugin(fake_iface, tmp_path)
    try:
        plugin.profile_dock.set_spectrum_mode(True)
        plugin.session.open_line(keys[1])
        assert plugin.profile_dock.spectrum_active
        assert not plugin.act_pick.isEnabled() and not plugin.act_velocity.isEnabled()
    finally:
        answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
        plugin.unload()


def test_gain_strip_returns_when_spectrum_goes_off(fake_iface, tmp_path, answer_modal):
    plugin, _keys = _plugin(fake_iface, tmp_path)
    try:
        plugin.processing_dock.add_step("dewow")
        plugin.processing_dock.add_step_with_dialog("gain_curve")
        plugin.processing_dock.list.setCurrentRow(1)
        strip = plugin.profile_dock.gain_strip
        assert not strip.isHidden()
        plugin.profile_dock.set_spectrum_mode(True)
        assert strip.isHidden()
        plugin.profile_dock.set_spectrum_mode(False)
        assert not strip.isHidden()
    finally:
        answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
        plugin.unload()


# ---- the Processing panel's View menu ---------------------------------------------
@pytest.fixture
def proc(qgis_app, tmp_path):
    from nsgeo_qgis.ui.processing_dock import ProcessingDock

    session = SiteSession()
    dock = ProcessingDock(session)
    dock.resize(500, 700)
    dock.show()
    session.new_site(tmp_path)
    session.set_site_crs("EPSG:32632")
    session.add_grid(Grid("A", (500.0, 700.0), 12.0, 5.0, 11.0, "EPSG:32632", 0.5))
    layers = SiteLayers(session, project=QgsProject.instance())
    yield session, dock, tmp_path
    layers.detach()
    QgsProject.instance().clear()
    dock.hide()
    dock.deleteLater()


def _step_row(dock):
    # The line page is the first page of the dock's stack (M19b), so the step row
    # sits in the page the buttons belong to, not in the dock's own widget.
    page = dock.down_button.parentWidget().layout()
    for i in range(page.count()):
        lay = page.itemAt(i).layout()
        if lay is not None and lay.indexOf(dock.down_button) >= 0:
            return lay
    raise AssertionError("no step row")


def test_view_button_holds_difference_and_spectrum(proc) -> None:
    from qgis.PyQt.QtWidgets import QAbstractButton, QToolButton

    _session, dock, _ = proc
    row = _step_row(dock)
    assert row.indexOf(dock.view_button) == row.indexOf(dock.down_button) + 1
    assert dock.view_button.text() == "View"
    assert dock.view_button.popupMode() == QToolButton.ToolButtonPopupMode.InstantPopup
    assert dock.view_button.menu() is dock.view_menu
    assert dock.view_menu.actions() == [dock.diff_action, dock.spectrum_action]
    assert dock.diff_action.text() == "Difference"
    assert dock.spectrum_action.text() == "Spectrum"
    for action in (dock.diff_action, dock.spectrum_action):
        assert action.isCheckable() and not action.isChecked()
    assert dock.diff_action.toolTip() == (
        "Show what the selected step removed instead of the result"
    )
    assert (
        dock.spectrum_action.toolTip()
        == SPECTRUM_TIP
        == (
            "Spectrum: each trace's frequency content in dB, against the strongest on the "
            "line. Bandpass Low and High show as dashed lines."
        )
    )
    assert dock.view_menu.toolTipsVisible()
    # The line page has no stand-alone Difference button; the mag page keeps its own (M19b).
    line_page = dock.down_button.parentWidget()
    assert not [b for b in line_page.findChildren(QAbstractButton) if b.text() == "Difference"]


def test_view_button_is_checked_while_either_is_on_and_names_it(proc) -> None:
    session, dock, tmp_path = proc
    key = _open(session, _line(tmp_path))
    session.append_step(key, build_step("dewow"))
    dock.list.setCurrentRow(0)
    width = dock.view_button.sizeHint().width()
    seen = []
    BOTH_TIP = "View: Difference and Spectrum are on: the spectrum of what the step removed."  # noqa: N806
    for diff, spec, tip in (
        (False, False, VIEW_OFF_TIP),
        (True, False, "View: Difference is on."),
        (True, True, BOTH_TIP),
        (False, True, "View: Spectrum is on."),
        (False, False, VIEW_OFF_TIP),
    ):
        dock.diff_action.setChecked(diff)
        dock.spectrum_action.setChecked(spec)
        assert dock.view_button.isChecked() == (diff or spec)
        assert dock.view_button.toolTip() == tip
        assert dock.view_button.text() == "View"
        seen.append(dock.view_button.sizeHint().width())
    assert set(seen) == {width}
    assert VIEW_OFF_TIP == "Other views of the profile: Difference and Spectrum."


def test_clicking_view_does_not_change_its_check(proc) -> None:
    """The button only opens the menu: its pressed look follows the items."""
    session, dock, tmp_path = proc
    _open(session, _line(tmp_path))
    dock.view_button.setChecked(True)
    assert not dock.view_button.isChecked()
    dock.spectrum_action.setChecked(True)
    dock.view_button.setChecked(False)
    assert dock.view_button.isChecked()


def test_spectrum_item_needs_a_line_but_no_step(proc) -> None:
    session, dock, tmp_path = proc
    assert not dock.spectrum_action.isEnabled()
    assert not dock.view_button.isEnabled()
    _open(session, _line(tmp_path))
    assert dock.list.currentRow() < 0
    assert dock.spectrum_action.isEnabled() and not dock.diff_action.isEnabled()
    assert dock.view_button.isEnabled()
    seen = []
    dock.spectrum_toggled.connect(seen.append)
    dock.spectrum_action.trigger()
    dock.spectrum_action.trigger()
    assert seen == [True, False]


def test_spectrum_item_greyed_on_a_cut_keeps_its_check(proc) -> None:
    session, dock, tmp_path = proc
    key = _open(session, _line(tmp_path))
    dock.spectrum_action.setChecked(True)
    session.open_line(session.add_cut("A", [(501.0, 701.0), (510.0, 704.0)]))
    assert not dock.spectrum_action.isEnabled()
    assert dock.spectrum_action.toolTip() == SPECTRUM_ON_CUT_TIP
    assert SPECTRUM_ON_CUT_TIP == "Spectrum is for lines, not cuts."
    assert dock.spectrum_action.isChecked() and dock.view_button.isChecked()
    session.open_line(key)
    assert dock.spectrum_action.isEnabled() and dock.spectrum_action.isChecked()
    assert dock.spectrum_action.toolTip() == SPECTRUM_TIP


def test_spectrum_item_stays_on_across_lines(proc) -> None:
    session, dock, tmp_path = proc
    _open(session, _line(tmp_path))
    dock.spectrum_action.setChecked(True)
    _open(session, _line(tmp_path, "FILE__002.DZT", offset=2.0))
    assert dock.spectrum_action.isChecked()


def test_the_view_menu_keeps_the_processing_panels_minimum_width(proc) -> None:
    """Against the panel with the old Difference button in the View button's place, in
    this font and one 6% wider: the panel's minimum width is no larger, and no smaller
    either, since the Slices panel tabbed behind it is held to it (spec 8.2, #121)."""
    from qgis.PyQt.QtWidgets import QToolButton

    session, dock, tmp_path = proc
    key = _open(session, _line(tmp_path))
    session.append_step(key, build_step("dewow"))
    dock.list.setCurrentRow(0)
    for scale in (1.0, 1.06):
        font = dock.font()
        font.setPointSizeF(font.pointSizeF() * scale)
        dock.setFont(font)
        dock.spectrum_action.setChecked(True)
        dock.diff_action.setChecked(True)
        QTest.qWait(20)
        now = dock.minimumSizeHint().width()
        row = _step_row(dock)
        old = QToolButton()
        old.setText("Difference")
        old.setCheckable(True)
        row.insertWidget(row.indexOf(dock.view_button), old)
        dock.view_button.hide()
        QTest.qWait(20)
        before = dock.minimumSizeHint().width()
        old.hide()
        row.removeWidget(old)
        old.deleteLater()
        dock.view_button.show()
        dock.diff_action.setChecked(False)
        dock.spectrum_action.setChecked(False)
        assert now == before, scale


# ---- the plugin: the View menu drives the Profile panel ---------------------------
def test_view_spectrum_drives_the_profile(fake_iface, tmp_path, answer_modal):
    plugin, keys = _plugin(fake_iface, tmp_path)
    try:
        assert not plugin.processing_dock.spectrum_action.isChecked()  # off at start
        plugin.processing_dock.spectrum_action.trigger()
        assert plugin.profile_dock.spectrum_active and plugin.profile_dock.view.spectrum_mode
        assert not plugin.act_pick.isEnabled()
        plugin.session.open_line(keys[1])
        assert plugin.profile_dock.spectrum_active
        plugin.processing_dock.spectrum_action.trigger()
        assert not plugin.profile_dock.spectrum_active
        assert plugin.act_pick.isEnabled()
    finally:
        answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
        plugin.unload()


def test_back_to_time_view_turns_the_view_item_off(fake_iface, tmp_path, answer_modal):
    plugin, _keys = _plugin(fake_iface, tmp_path)
    try:
        pd, prof = plugin.processing_dock, plugin.profile_dock
        pd.spectrum_action.trigger()
        prof._on_axis_menu_requested("left", QPoint(0, 0))
        prof.axis_menu.actions()[0].trigger()
        assert not prof.spectrum_active
        assert not pd.spectrum_action.isChecked() and not pd.view_button.isChecked()
        assert plugin.act_pick.isEnabled()
    finally:
        answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
        plugin.unload()


def test_view_difference_and_spectrum_show_the_spectrum_of_what_was_removed(
    fake_iface, tmp_path, answer_modal
):
    plugin, keys = _plugin(fake_iface, tmp_path)
    try:
        pd, prof = plugin.processing_dock, plugin.profile_dock
        plugin.session.append_step(keys[0], build_step("bandpass", low_mhz=100.0, high_mhz=800.0))
        pd.list.setCurrentRow(0)
        pd.diff_action.trigger()
        pd.spectrum_action.trigger()
        assert prof._difference_index == 0 and prof.spectrum_active
        removed = plugin.session.stack_for(keys[0]).difference(0)
        np.testing.assert_allclose(
            prof.image.rg.data, to_db(trace_spectra(removed.data, removed.dt_ns)), equal_nan=True
        )
        pd.diff_action.trigger()
        assert prof._difference_index == -1 and prof.spectrum_active
    finally:
        answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
        plugin.unload()


def test_view_button_sync_logs_rather_than_raises(proc, monkeypatch) -> None:
    from nsgeo_qgis.ui import processing_dock as mod

    _session, dock, _ = proc
    logged = []
    monkeypatch.setattr(mod, "_log", lambda msg, *a, **k: logged.append(msg))

    def broken(*_a):
        raise RuntimeError("boom")

    monkeypatch.setattr(mod, "view_tip", broken)
    dock._sync_view_button()
    assert any("View" in m and "boom" in m for m in logged)


def test_plugin_spectrum_slots_log_rather_than_raise(
    fake_iface, tmp_path, answer_modal, monkeypatch
):
    from nsgeo_qgis import plugin as mod

    plugin, _keys = _plugin(fake_iface, tmp_path)
    logged = []
    monkeypatch.setattr(mod, "_log", lambda msg, *a, **k: logged.append(msg))
    try:
        dock = plugin.processing_dock
        plugin.processing_dock = None
        try:
            plugin._on_spectrum_off_requested()
        finally:
            plugin.processing_dock = dock

        def broken():
            raise RuntimeError("boom")

        monkeypatch.setattr(plugin, "_update_enabled", broken)
        plugin._on_spectrum_mode_changed(True)
        monkeypatch.undo()
        assert len([m for m in logged if "pectrum" in m]) == 2, logged
    finally:
        answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
        plugin.unload()
