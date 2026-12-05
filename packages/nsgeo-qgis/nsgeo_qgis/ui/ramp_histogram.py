"""The slice's histogram, drawn directly above QGIS's stop strip in Ramp… (#239).

QGIS's Select Color Ramp strip (`QgsGradientStopEditor`) always runs from 0 on
the left to 1 on the right of its width, less a small margin each side. Here
the slice's values are counted in bins over the colour range and drawn the
same width, inset by that margin (`STRIP_INSET`), so the strip's 0 sits under
the range's low end, its 1 under the high end, and each stop under the
amplitude it colours. The axis is labelled in amplitudes along the bottom.
Values outside the range have no place on that axis: the share below and above
it is written at each end ("8 % below", "2 % above").

Counts are drawn as they are or, with log counts on, as log(1 + count), which
keeps a radar slice's thin tails visible beside its tall peak near zero. Empty
cells (NaN) are not counted (`nsgeo.render.range_histogram`).

Signal/slot hazard: an exception in a Qt-invoked override never reaches the
caller (see `nsgeo_qgis.ui.profile_view`), so `paintEvent` guards its body.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from nsgeo.render import RangeHistogram, range_histogram
from qgis.PyQt.QtCore import QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QPainter, QPen
from qgis.PyQt.QtWidgets import QSizePolicy, QWidget

from nsgeo_qgis.log import log as _log
from nsgeo_qgis.ui.view_transform import nice_ticks

#: Pixels from each side of the widget to the stop strip's 0 and 1, as QGIS's
#: `QgsGradientStopEditor` paints its gradient (measured on QGIS 3.44; the
#: tests measure the strip itself on every QGIS that CI runs).
STRIP_INSET = 7
#: The panel's height.
HEIGHT_PX = 120
#: About this many pixels a bin.
BIN_PX = 2
_MIN_BINS = 8
_NOTE_PX = 16  # room at the top for the two end notes
_AXIS_PX = 18  # room at the bottom for the amplitude labels


class RampHistogram(QWidget):
    """The slice counted over the colour range, as wide as the stop strip."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(HEIGHT_PX)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        #: The slice last given, and its finite values, kept so that the
        #: same slice is not filtered again.
        self._source: np.ndarray | None = None
        self._finite: np.ndarray | None = None
        self._range: tuple[float, float] | None = None
        self._log = True
        self._shown: RangeHistogram | None = None

    # ---- what it shows ---------------------------------------------------------

    def set_values(self, values: np.ndarray | None) -> None:
        """The slice to count; None for none."""
        if self._take_values(values):
            self._recount()

    def set_range(self, lo: float, hi: float) -> None:
        """The colour range: the strip's 0 and 1."""
        if self._take_range(lo, hi):
            self._recount()

    def show_slice(self, values: np.ndarray | None, lo: float, hi: float) -> None:
        """A slice and its colour range at once: counted once if either
        changed, not at all if neither did. The live ramp calls this on
        every style change, and a stop moved changes neither (#239)."""
        changed = self._take_values(values)
        if self._take_range(lo, hi) or changed:
            self._recount()

    def _take_values(self, values: np.ndarray | None) -> bool:
        """Keep a new slice's finite values; False for the slice already kept
        (the same array object: the slice layer hands out the one it drew)."""
        if values is self._source:
            return False
        self._source = values
        if values is None:
            self._finite = None
        else:
            flat = np.asarray(values).ravel()
            self._finite = flat[np.isfinite(flat)]
        return True

    def _take_range(self, lo: float, hi: float) -> bool:
        wanted = (float(lo), float(hi))
        if wanted == self._range:
            return False
        self._range = wanted
        return True

    def set_log(self, on: bool) -> None:
        """Draw log(1 + count) rather than the count."""
        self._log = bool(on)
        self.update()

    def histogram(self) -> RangeHistogram | None:
        """What is drawn now; None with no slice or no range. Counted again
        first if the width has changed the number of bins: a hidden widget is
        resized without a resize event."""
        if self._shown is not None and len(self._shown.counts) != self._bins():
            self._recount()
        return self._shown

    def heights(self) -> np.ndarray:
        """Each bar's height as a share (0–1) of the tallest, as drawn."""
        shown = self.histogram()
        if shown is None:
            return np.zeros(0)
        counts = shown.counts.astype(float)
        if self._log:
            counts = np.log1p(counts)
        top = counts.max() if counts.size else 0.0
        return counts / top if top > 0 else np.zeros_like(counts)

    def edge_text(self) -> tuple[str, str]:
        """The notes at each end: the shares of the slice below and above the
        range; empty for none."""
        shown = self.histogram()
        if shown is None:
            return ("", "")
        return (_share(shown.below, "below"), _share(shown.above, "above"))

    def x_of(self, value: float) -> float:
        """The x, in this widget, of an amplitude on the axis."""
        lo, hi = self._range if self._range is not None else (0.0, 1.0)
        span = hi - lo
        share = (value - lo) / span if span > 0 else 0.0
        return STRIP_INSET + share * (self.width() - 2 * STRIP_INSET)

    def _bins(self) -> int:
        return max(_MIN_BINS, (self.width() - 2 * STRIP_INSET) // BIN_PX)

    def _recount(self) -> None:
        if self._finite is None or self._range is None:
            self._shown = None
        else:
            self._shown = range_histogram(self._finite, *self._range, self._bins(), finite=True)
        self.update()

    # ---- Qt overrides ------------------------------------------------------------

    def paintEvent(self, _event: Any) -> None:  # noqa: N802 -- Qt override
        try:
            painter = QPainter(self)
            try:
                self._paint(painter)
            finally:
                painter.end()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not draw the slice histogram: {exc}")

    def _paint(self, painter: QPainter) -> None:
        palette = self.palette()
        text = palette.windowText().color()
        left, right = float(STRIP_INSET), float(self.width() - STRIP_INSET)
        top, bottom = float(_NOTE_PX), float(self.height() - _AXIS_PX)
        painter.fillRect(QRectF(left, top, right - left, bottom - top), palette.base())
        heights = self.heights()
        if heights.size and self._range is not None:
            bar = QColor(palette.highlight().color())
            width = (right - left) / heights.size
            for index, share in enumerate(heights):
                if share > 0:
                    tall = max(1.0, share * (bottom - top))
                    painter.fillRect(QRectF(left + index * width, bottom - tall, width, tall), bar)
        if self._range is not None:
            lo, hi = self._range
            if lo < 0.0 < hi:
                zero = QPen(text)
                zero.setStyle(Qt.PenStyle.DashLine)
                painter.setPen(zero)
                x = self.x_of(0.0)
                painter.drawLine(QPointF(x, top), QPointF(x, bottom))
        painter.setPen(QPen(text))
        painter.drawLine(QPointF(left, bottom), QPointF(right, bottom))
        self._paint_axis(painter, bottom)
        self._paint_notes(painter, left, right)

    def _paint_axis(self, painter: QPainter, bottom: float) -> None:
        if self._range is None:
            return
        metrics = painter.fontMetrics()
        for tick in nice_ticks(*self._range, 5):
            x = self.x_of(float(tick))
            painter.drawLine(QPointF(x, bottom), QPointF(x, bottom + 3))
            label = f"{float(tick):g}"
            half = metrics.horizontalAdvance(label) / 2.0
            x = min(max(x - half, 0.0), self.width() - 2 * half)
            painter.drawText(QPointF(x, bottom + 4 + metrics.ascent()), label)

    def _paint_notes(self, painter: QPainter, left: float, right: float) -> None:
        below, above = self.edge_text()
        metrics = painter.fontMetrics()
        y = float(metrics.ascent())
        if below:
            painter.drawText(QPointF(left, y), below)
        if above:
            painter.drawText(QPointF(right - metrics.horizontalAdvance(above), y), above)


def _share(fraction: float, where: str) -> str:
    """A share as its note, such as 8 % below; <1 % for one that rounds to 0;
    empty for none."""
    if fraction <= 0.0 or not math.isfinite(fraction):
        return ""
    percent = round(fraction * 100.0)
    return f"<1 % {where}" if percent < 1 else f"{percent} % {where}"
