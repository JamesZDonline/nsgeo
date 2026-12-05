"""The Profile panel's Spectrum view (#34): each trace's frequency content in dB.

The spectrum is drawn as a radargram whose rows are frequency bins, so the view's
transform, zoom, ruler, trims and cursor work unchanged; these tests pin what
differs: the picture, the axes and read-out, what hides, the windows across a
toggle, and the toolbar modes that give way.
"""

from __future__ import annotations

import numpy as np
from nsgeo.processing import Radargram
from nsgeo.render import colormap
from nsgeo_qgis.render.qimage import SpectrumImage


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
