"""RGB byte array -> QImage, and a cache keyed on (radargram, display settings).

Everything numeric happens in nsgeo.render. Display gain (percentile,
colormap) is not a processing step and is never recorded in a stack.
"""

from __future__ import annotations

import numpy as np
from nsgeo.processing import Radargram
from nsgeo.render import (
    DEFAULT_COLORMAP,
    PercentileClip,
    colormap,
    decimate_columns,
    to_rgb8,
    to_rgba8,
)
from qgis.PyQt.QtGui import QImage


def rgb_to_qimage(rgb: np.ndarray) -> QImage:
    """Wrap an (H, W, 3) uint8 array as an RGB888 QImage that owns its memory.

    `QImage(buffer, ...)` never copies the buffer it is given -- it just
    points at it, so the QImage would show garbage (or crash) the moment
    `rgb`'s array is garbage collected. `.copy()` forces Qt to allocate its
    own storage and copy the pixels in before this function returns, so the
    caller may drop every reference to `rgb` immediately afterwards.

    `np.ascontiguousarray` also guarantees the row stride handed to QImage
    (`3 * w`) is the array's *actual* stride: QImage.Format_RGB888 wants
    each row 32-bit aligned, but that only matters when Qt has to invent a
    stride of its own. Passing the true, explicit stride of a C-contiguous
    buffer sidesteps that entirely -- there is no default for Qt to get
    wrong, and no padding for the copy to reproduce incorrectly.
    """
    rgb = np.ascontiguousarray(rgb, dtype=np.uint8)
    h, w, _ = rgb.shape
    return QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()


def rgba_to_qimage(rgba: np.ndarray) -> QImage:
    """Wrap an (H, W, 4) uint8 array as a straight-alpha RGBA8888 QImage that owns its memory.

    A section has real nodata (cut spec §3): its blank pixels carry alpha 0, so
    the profile's hatch shows through them. Copied for the reason
    `rgb_to_qimage` gives, and with the true row stride (`4 * w`).
    """
    rgba = np.ascontiguousarray(rgba, dtype=np.uint8)
    h, w, _ = rgba.shape
    return QImage(rgba.data, w, h, 4 * w, QImage.Format.Format_RGBA8888).copy()


class RadargramImage:
    """One radargram rendered once per display setting. Pan and zoom draw
    sub-rectangles of `image`; only a new radargram or a display change
    re-runs numpy.

    `reference` is the radargram the display limit is measured on; it is
    `rg` itself unless the caller passes another (the dock passes the stack
    with its gain curves switched off, so the scale holds still while a
    curve is dragged)."""

    def __init__(
        self,
        rg: Radargram,
        percentile: float = 99.0,
        colormap_name: str = DEFAULT_COLORMAP,
        max_width: int = 8192,
        reference: Radargram | None = None,
    ) -> None:
        self.rg = rg
        self.reference = rg if reference is None else reference
        self.percentile = percentile
        self.colormap_name = colormap_name
        self.max_width = max_width
        self.limit = PercentileClip(percentile).limit(self.reference.data)
        self._image: QImage | None = None

    @property
    def image(self) -> QImage:
        if self._image is None:
            data = decimate_columns(self.rg.data, self.max_width)
            rgb = to_rgb8(data, self.limit, colormap(self.colormap_name))
            # A column with no finite sample is a trimmed trace (`expanded`): no data, so
            # transparent and the profile's hatch shows. A stray NaN inside a live column
            # stays the neutral grey `to_index8` gives it.
            blank = ~np.isfinite(data).any(axis=0)
            if blank.any():
                alpha = np.where(blank, 0, 255).astype(np.uint8)
                alpha = np.broadcast_to(alpha, data.shape)[..., None]
                self._image = rgba_to_qimage(np.concatenate([rgb, alpha], axis=-1))
            else:
                self._image = rgb_to_qimage(rgb)
        return self._image

    def with_display(
        self, percentile: float | None = None, colormap_name: str | None = None
    ) -> RadargramImage:
        return RadargramImage(
            self.rg,
            self.percentile if percentile is None else percentile,
            self.colormap_name if colormap_name is None else colormap_name,
            self.max_width,
            self.reference,
        )

    def with_radargram(self, rg: Radargram, reference: Radargram | None = None) -> RadargramImage:
        return RadargramImage(rg, self.percentile, self.colormap_name, self.max_width, reference)


class SpectrumImage:
    """A spectrum (#34) rendered once per display setting, as `RadargramImage` renders a
    radargram. `rg.data` is dB against the strongest on the line (0 at most, NaN for a
    trace with no spectrum); its rows are frequency bins.

    The value drawn is `dB + range_db` on a single-sided table with limit `range_db`: 0 dB
    is the table's top colour, and `-range_db` or weaker its bottom one. -inf (an exact
    zero) is drawn at the bottom colour, opaque. NaN is transparent, so a trimmed trace
    shows the profile's hatch, as it does in the time view."""

    def __init__(
        self, rg: Radargram, range_db: float, colormap_name: str, max_width: int = 8192
    ) -> None:
        if not range_db > 0:
            raise ValueError(f"range_db must be positive, got {range_db}")
        self.rg = rg
        self.range_db = float(range_db)
        self.colormap_name = colormap_name
        self.max_width = max_width
        self._image: QImage | None = None

    @property
    def image(self) -> QImage:
        if self._image is None:
            data = decimate_columns(self.rg.data, self.max_width)
            values = np.where(np.isneginf(data), -self.range_db, data) + self.range_db
            rgba = to_rgba8(values, self.range_db, colormap(self.colormap_name), unipolar=True)
            self._image = rgba_to_qimage(rgba)
        return self._image

    def with_display(
        self, range_db: float | None = None, colormap_name: str | None = None
    ) -> SpectrumImage:
        return SpectrumImage(
            self.rg,
            self.range_db if range_db is None else range_db,
            self.colormap_name if colormap_name is None else colormap_name,
            self.max_width,
        )

    def with_radargram(self, rg: Radargram) -> SpectrumImage:
        return SpectrumImage(rg, self.range_db, self.colormap_name, self.max_width)
