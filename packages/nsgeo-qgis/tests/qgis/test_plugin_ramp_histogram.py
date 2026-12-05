"""#239: the slice's histogram, drawn above QGIS's stop strip in Ramp…"""

from __future__ import annotations

import numpy as np
import pytest
from nsgeo_qgis.ui.ramp_histogram import STRIP_INSET, RampHistogram


@pytest.fixture
def panel(qgis_app):
    made = RampHistogram()
    made.resize(300, made.height())
    yield made
    made.deleteLater()


def test_it_counts_the_slice_over_the_range_and_notes_what_falls_outside(panel):
    panel.set_values(np.array([[-2.0, -0.5, 0.5, 0.6, 3.0]]))
    panel.set_range(-1.0, 1.0)
    assert panel.histogram().counts.sum() == 3
    assert panel.edge_text() == ("20 % below", "20 % above")


def test_a_small_share_outside_is_not_rounded_away(panel):
    values = np.zeros(1000)
    values[0] = -5.0
    panel.set_values(values)
    panel.set_range(-1.0, 1.0)
    assert panel.edge_text() == ("<1 % below", "")


def test_its_bins_are_about_two_pixels_wide(panel):
    panel.set_values(np.zeros(10))
    panel.set_range(-1.0, 1.0)
    assert len(panel.histogram().counts) == (300 - 2 * STRIP_INSET) // 2
    panel.resize(500, panel.height())
    assert len(panel.histogram().counts) == (500 - 2 * STRIP_INSET) // 2


def test_log_counts_raise_the_short_bars(panel):
    values = np.concatenate([np.zeros(1000), np.full(10, 0.9)])
    panel.set_values(values)
    panel.set_range(-1.0, 1.0)
    panel.set_log(False)
    linear = panel.heights().copy()
    panel.set_log(True)
    log = panel.heights()
    tall, short = int(np.argmax(linear)), int(np.flatnonzero(linear)[-1])
    assert linear[tall] == log[tall] == 1.0
    assert log[short] > 3 * linear[short]


def test_an_empty_slice_draws_without_bars(panel):
    panel.set_values(np.full((4, 4), np.nan))
    panel.set_range(-1.0, 1.0)
    panel.grab()  # paints without raising
    assert panel.histogram().counts.sum() == 0
    assert not panel.heights().any()
    assert panel.edge_text() == ("", "")


def test_no_range_and_no_values_draw_without_raising(panel):
    panel.grab()
    assert panel.histogram() is None
    panel.set_range(2.0, 2.0)
    panel.set_values(np.arange(5.0))
    panel.grab()
    assert not panel.heights().any()


def test_its_ends_and_middle_line_up_with_qgis_stop_strip(qgis_app):
    """The histogram's axis is the strip's 0 to 1: each stop sits under the
    amplitude it colours. Measured on QGIS's own strip, so a change in its
    margins fails here rather than in the user's eye."""
    from qgis.core import QgsGradientColorRamp, QgsGradientStop
    from qgis.gui import QgsGradientStopEditor
    from qgis.PyQt.QtGui import QColor

    for width in (300, 501):
        editor = QgsGradientStopEditor()
        editor.resize(width, 60)
        editor.setGradientRamp(
            QgsGradientColorRamp(
                QColor(255, 0, 0),
                QColor(0, 0, 255),
                False,
                [QgsGradientStop(0.5, QColor(0, 255, 0))],
            )
        )
        image = editor.grab().toImage()
        row = [image.pixelColor(x, image.height() // 2) for x in range(image.width())]
        red = [x for x, c in enumerate(row) if c.red() > 250 and c.green() < 10 and c.blue() < 10]
        blue = [x for x, c in enumerate(row) if c.blue() > 250 and c.red() < 10 and c.green() < 10]
        green = [x for x, c in enumerate(row) if c.green() > 250 and c.red() < 10 and c.blue() < 10]
        panel = RampHistogram()
        panel.resize(width, panel.height())
        panel.set_range(-2.0, 6.0)
        assert panel.x_of(-2.0) == pytest.approx(min(red), abs=1)
        assert panel.x_of(6.0) == pytest.approx(max(blue), abs=1)
        assert panel.x_of(2.0) == pytest.approx(sum(green) / len(green), abs=1)
        panel.deleteLater()
        editor.deleteLater()


def test_showing_counts_once_and_not_again_for_the_same_slice_and_range(panel, monkeypatch):
    from nsgeo_qgis.ui import ramp_histogram

    counted = []
    real = ramp_histogram.range_histogram
    monkeypatch.setattr(
        ramp_histogram, "range_histogram", lambda *a, **k: counted.append(1) or real(*a, **k)
    )
    values = np.linspace(-1.0, 1.0, 50)
    panel.show_slice(values, -1.0, 1.0)
    assert counted == [1]
    panel.show_slice(values, -1.0, 1.0)
    panel.set_range(-1.0, 1.0)
    assert counted == [1], "nothing changed"
    panel.show_slice(values * 2, -0.5, 0.5)
    assert counted == [1, 1]
    assert panel.histogram().counts.sum() == np.count_nonzero(np.abs(values * 2) <= 0.5)
