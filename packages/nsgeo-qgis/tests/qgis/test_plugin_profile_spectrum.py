"""The Profile panel's Spectrum view (#34): each trace's frequency content in dB.

The spectrum is drawn as a radargram whose rows are frequency bins, so the view's
transform, zoom, ruler, trims and cursor work unchanged; these tests pin what
differs: the picture, the axes and read-out, what hides, the windows across a
toggle, and the toolbar modes that give way.
"""

from __future__ import annotations

import numpy as np
import pytest
from nsgeo.processing import Radargram
from nsgeo.render import colormap
from nsgeo_qgis.render.qimage import SpectrumImage
from nsgeo_qgis.ui.profile_view import (
    BAND_LINE_COLOUR,
    CUTOFF_COLOUR,
    PICK_COLOUR,
    ProfileView,
)
from plugin_testing import send_hover
from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtTest import QTest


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
    assert v._axis_caption("left") == "MHz" and v._axis_caption("right") == "MHz"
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
