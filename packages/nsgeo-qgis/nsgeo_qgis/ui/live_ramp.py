"""Move a slice's colour-ramp stops and watch it recolour as you drag (#183).

QGIS's own Select Color Ramp dialog (`QgsGradientColorRampDialog`) emits
`changed` each time a stop moves, but QGIS opens it modally and reads it only
on OK. Here it is shown modeless instead (`show()`, not `exec()`), and each
`changed` puts the ramp on the slice layer at once (`own_colours.set_ramp`).
The range and min/max settings stay as they are.

Above QGIS's stop strip nsgeo adds the slice's histogram (#239,
`RampHistogram`), as wide as the strip, so each stop sits under the amplitude
it colours; and above that, **Min** and **Max** boxes (#240) that move the
range's two ends live. Changing an end makes the range typed ("User
defined"), as typing it on the Symbology page does; a line says what the range
does now, and **Reset range** puts back the computed rule the
dialog opened with. The histogram and the boxes follow the depth slider.
**Log counts** (on to start) is kept for the QGIS session.

The layer's own style signal then reports each edit like any other
(`SliceLayer.own_style_changed`), so the ramp and range are remembered with the
survey as they move. OK keeps them. Cancel puts back the ramp, the range and
its rule as the dialog opened with them; a computed rule is then worked out
for the slice on screen.

Under the stop editor nsgeo adds **Fewer stops**: the ramp redrawn with as
many stops as the box beside it says, as close to the ramp as that many
allow (`own_colours.fewer_stops`). A ramp of hundreds of stops, such as
QGIS's Turbo, becomes a handful to drag. Ramp… does that by itself as it
opens on a ramp of more than 20 stops (#294), if the ramp is continuous and
opaque (`own_colours.wants_fewer_stops`), and a note beside the button says
so; Cancel puts the dense ramp back like any other change.

GUI thread only. Every slot guards its own body (see `plugin.py`'s docstring).
"""

from __future__ import annotations

import math
from collections.abc import Callable

import numpy as np
from qgis.core import QgsGradientColorRamp, QgsRasterLayer, QgsRasterMinMaxOrigin
from qgis.gui import QgsGradientColorRampDialog
from qgis.PyQt.QtCore import QObject, Qt
from qgis.PyQt.QtGui import QGuiApplication
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QWidget,
)

from nsgeo_qgis import own_colours
from nsgeo_qgis.log import log as _log
from nsgeo_qgis.ui.ramp_histogram import RampHistogram

#: The widest amplitude the Min and Max boxes take.
_BOX_LIMIT = 1e10
#: The most stops the Fewer stops box offers; a ramp with more is cut down as
#: Ramp… opens (#294).
_MOST_STOPS = 20


class LiveRamp(QObject):
    """At most one live ramp dialog over the slice layer.

    `layer` returns the slice layer while it wears the user's own colours,
    else None. It is asked again at each change, so the edits land on
    whichever layer shows the slice now. `values` returns the slice that layer
    shows, for the histogram; `refit` works a computed range out again for it
    (`SliceLayer.shown_array`, `SliceLayer.refit_own`).
    """

    def __init__(
        self,
        layer: Callable[[], QgsRasterLayer | None],
        parent: QWidget | None = None,
        *,
        values: Callable[[], np.ndarray | None] = lambda: None,
        refit: Callable[[], bool] = lambda: False,
    ) -> None:
        super().__init__(parent)
        self._layer = layer
        self._parent = parent
        self._values = values
        self._refit = refit
        self._original: QgsGradientColorRamp | None = None
        #: The range and its rule as the dialog opened with them (#240).
        self._original_range: tuple[float, float] | None = None
        self._original_rule: QgsRasterMinMaxOrigin | None = None
        self.dialog: QgsGradientColorRampDialog | None = None
        #: Log counts, kept from one opening to the next (#239).
        self.log_counts = True
        #: The Fewer stops row, while the dialog is open.
        self.stops_spin: QSpinBox | None = None
        self.fewer_button: QPushButton | None = None
        #: Says the ramp was cut down as the dialog opened (#294).
        self.fewer_note: QLabel | None = None
        #: The histogram, the range row and the status row, while it is open.
        self.histogram: RampHistogram | None = None
        self.min_box: QDoubleSpinBox | None = None
        self.max_box: QDoubleSpinBox | None = None
        self.log_check: QCheckBox | None = None
        self.rule_label: QLabel | None = None
        self.follow_button: QPushButton | None = None

    def open(self) -> bool:
        """Show the dialog on the slice's ramp, or bring the open one to the
        front. False when the slice's style has no gradient ramp to edit."""
        if self.dialog is not None:
            self.dialog.raise_()
            self.dialog.activateWindow()
            return True
        layer = self._layer()
        ramp = own_colours.source_ramp(layer)
        if ramp is None:
            return False
        self._original = ramp.clone()
        self._original_range = own_colours.style_range(layer)
        self._original_rule = own_colours.range_rule(layer)
        dialog = QgsGradientColorRampDialog(ramp, self._parent)
        dialog.setWindowTitle(own_colours.ramp_title(layer))
        dialog.changed.connect(self._on_changed)
        dialog.rejected.connect(self._on_rejected)
        dialog.finished.connect(self._on_finished)
        self.dialog = dialog
        self._add_range_and_histogram(dialog)
        self._add_fewer_stops(dialog)
        self._fewer_on_open(ramp)
        self.follow()
        dialog.show()
        return True

    def follow(self) -> None:
        """Bring the dialog up to date with the slice on screen: its title,
        the boxes, the histogram and the status line, since a computed range
        moves with each depth. A no-op with no dialog open."""
        if self.dialog is None:
            return
        layer = self._layer()
        self.dialog.setWindowTitle(own_colours.ramp_title(layer))
        shown = own_colours.style_range(layer) if layer is not None else None
        self._show_range(shown)
        if self.histogram is not None and shown is not None:
            self.histogram.show_slice(self._values(), *shown)
        if self.rule_label is not None:
            self.rule_label.setText(own_colours.range_rule_text(layer))
        if self.follow_button is not None:
            opened_computed = own_colours.is_computed(self._original_rule)
            self.follow_button.setVisible(
                opened_computed and not own_colours.follows_each_slice(layer)
            )

    def keep_and_close(self) -> None:
        """Close the dialog as OK would: the slice keeps the ramp as it is."""
        if self.dialog is not None:
            self.dialog.accept()

    def cancel(self) -> None:
        """Close the dialog as Cancel would: the ramp it opened with goes back."""
        if self.dialog is not None:
            self.dialog.reject()

    def _add_range_and_histogram(self, dialog: QgsGradientColorRampDialog) -> None:
        """Min, Log counts and Max; the status line; and the histogram, put
        just above QGIS's stop strip, in that order, at its width."""
        range_row = QWidget(dialog)
        row = QHBoxLayout(range_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.min_box, self.max_box = _range_box(range_row), _range_box(range_row)
        self.min_box.setToolTip("The amplitude at the ramp's left end (0)")
        self.max_box.setToolTip("The amplitude at the ramp's right end (1)")
        self.min_box.valueChanged.connect(self._on_min_changed)
        self.max_box.valueChanged.connect(self._on_max_changed)
        self.log_check = QCheckBox("Log counts", range_row)
        self.log_check.setToolTip(
            "Draw the histogram's counts on a log scale,\n"
            "so the thin tails show beside the peak near zero."
        )
        self.log_check.setChecked(self.log_counts)
        self.log_check.toggled.connect(self._on_log_toggled)
        row.addWidget(QLabel("Min", range_row))
        row.addWidget(self.min_box)
        row.addStretch(1)
        row.addWidget(self.log_check)
        row.addStretch(1)
        row.addWidget(QLabel("Max", range_row))
        row.addWidget(self.max_box)

        rule_row = QWidget(dialog)
        rules = QHBoxLayout(rule_row)
        rules.setContentsMargins(0, 0, 0, 0)
        self.rule_label = QLabel(rule_row)
        self.follow_button = QPushButton("Reset range", rule_row)
        self.follow_button.setToolTip(
            "Put back the computed range the slice had when this opened,\n"
            "worked out again for each depth."
        )
        self.follow_button.clicked.connect(self._on_follow_clicked)
        rules.addWidget(self.rule_label)
        rules.addStretch(1)
        rules.addWidget(self.follow_button)

        self.histogram = RampHistogram(dialog)
        self.histogram.set_log(self.log_counts)
        outer = dialog.layout()
        editor = dialog.findChild(QWidget, "mStopEditor")
        at = outer.indexOf(editor) if editor is not None else outer.count() - 1
        for offset, widget in enumerate((range_row, rule_row, self.histogram)):
            outer.insertWidget(max(at, 0) + offset, widget)

    def _show_range(self, shown: tuple[float, float] | None) -> None:
        """Put the style's range in the boxes, without it counting as an edit."""
        for box, value in zip(
            (self.min_box, self.max_box), shown if shown is not None else (None, None)
        ):
            if box is None:
                continue
            box.blockSignals(True)
            try:
                box.setEnabled(value is not None)
                if shown is not None:
                    span = shown[1] - shown[0]
                    box.setDecimals(_decimals(span))
                    box.setSingleStep(span / 100.0 if span > 0 else 0.01)
                    box.setValue(value)
            finally:
                box.blockSignals(False)

    def _on_min_changed(self, value: float) -> None:
        self._type_end(0, value)

    def _on_max_changed(self, value: float) -> None:
        self._type_end(1, value)

    def _type_end(self, end: int, value: float) -> None:
        """One box changed: that end typed in, the other kept as the style has
        it. An end that would leave no range is refused and the box put back."""
        try:
            layer = self._layer()
            shown = own_colours.style_range(layer) if layer is not None else None
            if shown is None:
                return
            ends = list(shown)
            ends[end] = float(value)
            if not ends[0] < ends[1]:
                self._show_range(shown)
                return
            if own_colours.set_typed_range(layer, *ends):
                layer.triggerRepaint()
            self.follow()
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            _log(f"could not move the slice's colour range: {exc}")

    def _on_follow_clicked(self) -> None:
        try:
            layer = self._layer()
            if layer is None or self._original_rule is None:
                return
            if own_colours.set_range_rule(layer, self._original_rule):
                self._refit()
                layer.triggerRepaint()
            self.follow()
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            _log(f"could not put the slice's computed range back: {exc}")

    def _on_log_toggled(self, on: bool) -> None:
        try:
            self.log_counts = bool(on)
            if self.histogram is not None:
                self.histogram.set_log(on)
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            _log(f"could not redraw the slice histogram: {exc}")

    def _add_fewer_stops(self, dialog: QgsGradientColorRampDialog) -> None:
        """The Fewer stops row, put just under QGIS's stop editor."""
        row = QWidget(dialog)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        spin = QSpinBox(row)
        spin.setRange(2, _MOST_STOPS)
        spin.setValue(7)
        spin.setSuffix(" stops")
        button = QPushButton("Fewer stops", row)
        button.setToolTip(
            "Redraw the ramp with this many stops, ends included,\n"
            "as close to it as that many allow."
        )
        button.clicked.connect(self._on_fewer_stops)
        layout.addWidget(button)
        layout.addWidget(spin)
        note = QLabel(row)
        note.setVisible(False)
        layout.addWidget(note)
        layout.addStretch(1)
        outer = dialog.layout()
        editor = dialog.findChild(QWidget, "mStopEditor")
        at = outer.indexOf(editor) + 1 if editor is not None else outer.count() - 1
        outer.insertWidget(max(at, 0), row)
        self.stops_spin, self.fewer_button, self.fewer_note = spin, button, note

    def _fewer_on_open(self, ramp: QgsGradientColorRamp) -> None:
        """A dense ramp opens cut to the Fewer stops box's count (#294). The
        original was copied first, so Cancel still puts it back."""
        try:
            if not own_colours.wants_fewer_stops(ramp, _MOST_STOPS):
                return
            if self._refit_stops() and self.fewer_note is not None and self.stops_spin is not None:
                self.fewer_note.setText(
                    f"The ramp's {len(ramp.stops()) + 2} stops were redrawn as "
                    f"{self.stops_spin.value()}. Cancel puts them back."
                )
                self.fewer_note.setVisible(True)
        except Exception as exc:  # noqa: BLE001 -- the dialog opens as it is
            _log(f"could not cut the colour ramp down as it opened: {exc}")

    def _on_fewer_stops(self) -> None:
        self._refit_stops()

    def _refit_stops(self) -> bool:
        """Fewer stops: the ramp redrawn with the box's count. False when it
        could not be; never raises."""
        try:
            if self.dialog is None or self.stops_spin is None:
                return False
            QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                fewer = own_colours.fewer_stops(self.dialog.ramp(), self.stops_spin.value())
            finally:
                QGuiApplication.restoreOverrideCursor()
            self.dialog.setRamp(fewer)  # emits `changed`: the slice follows
            return True
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            _log(f"could not refit the colour ramp: {exc}")
            return False

    def _put(self, ramp: QgsGradientColorRamp) -> None:
        layer = self._layer()
        if layer is not None and own_colours.set_ramp(layer, ramp):
            layer.triggerRepaint()

    def _on_changed(self) -> None:
        try:
            if self.dialog is not None:
                self._put(self.dialog.ramp())
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            _log(f"could not recolour the slice: {exc}")

    def _on_rejected(self) -> None:
        """Cancel: the ramp, the range and its rule as the dialog opened with
        them; a computed rule is worked out again for the slice on screen."""
        try:
            if self._original is not None:
                self._put(self._original)
            layer = self._layer()
            rule, shown = self._original_rule, self._original_range
            if layer is None or rule is None:
                return
            own_colours.set_range_rule(layer, rule)
            if shown is not None:
                own_colours.set_range(layer, *shown)
            if own_colours.is_computed(rule):
                self._refit()
            layer.triggerRepaint()
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            _log(f"could not put the slice's colour ramp back: {exc}")

    def _on_finished(self, _result: int) -> None:
        dialog, self.dialog, self._original = self.dialog, None, None
        self._original_range = self._original_rule = None
        self.stops_spin = self.fewer_button = self.fewer_note = None
        self.histogram = self.min_box = self.max_box = self.log_check = None
        self.rule_label = self.follow_button = None
        if dialog is not None:
            dialog.deleteLater()


def _range_box(parent: QWidget) -> QDoubleSpinBox:
    """A Min or Max box: typing applies on Enter or on leaving the box, the
    arrows and the wheel at once."""
    box = QDoubleSpinBox(parent)
    box.setRange(-_BOX_LIMIT, _BOX_LIMIT)
    box.setKeyboardTracking(False)
    box.setMinimumWidth(90)
    return box


def _decimals(span: float) -> int:
    """Enough decimals to show a range of `span` to about four figures."""
    if not (span > 0 and math.isfinite(span)):
        return 2
    return min(10, max(2, 3 - math.floor(math.log10(span))))
