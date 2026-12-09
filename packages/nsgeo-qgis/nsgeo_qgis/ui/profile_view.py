"""The profile viewer: a QWidget that paints a cached radargram image
through a ViewTransform, with axes, a cursor, a selection band, picks, a
slice band and the draggable handle line (the time cutoff's end time, or
the first row Time zero keeps).

Each vertical axis shows its own unit (ns, samples or metres of depth;
`set_axis_units`), and a press on either axis strip asks for the unit menu
(`axis_menu_requested`) instead of starting any other gesture. While the
pointer is over the image a read-out gives the position under it in those
units (`readout_text`).

Trim traces (#241): while its mode is on (`set_trim_mode`), the strip's stretches
(`set_trim_rows`) are outlined the full record height, a suggestion dashed orange with a
`spin? a–b` chip. A click on an outline selects it (`trim_row_clicked`); a selected one is
solid, with a handle on each edge that drags and snaps to whole traces, a trim's stopping
only at a neighbouring trim (`trim_edge_moved`). A drag across clean profile marks traces to trim
(`trim_dragged`) instead of setting the selection. The handle line is grabbed first, as in
every mode. The view only draws and reports: the dock decides what an outline is.

While trimming, the dock lays a GPS line out by the wheel with its carries kept as gaps
(`trace_axis.wheel_with_carries`), so the view draws it on a trace axis as at true distance:
the outlines, drags, handles and read-out all work in that axis's columns.

The trim strip floats over the bottom of the image (`set_bottom_overlay`): the image's width,
above the distance axis, its own height for that width but at most half the image's (its rows
scroll), so showing or hiding it never resizes the view or changes its scale, and every axis
stays visible. The wheel and the middle button pass through it to the view. A selected
outline's handles sit in the middle of the part of the image the strip leaves uncovered, and
the pointer entering the strip clears the read-out.

Measured: drawing a sub-rectangle of the cached image costs about 3 ms per
frame at any zoom, so pan and zoom never touch numpy.

Signal/slot hazard: an exception raised inside a slot connected via
`connect()`, or inside a Qt-invoked virtual method override (`paintEvent`,
`wheelEvent`, `mouseMoveEvent`, ...), never reaches whatever emitted the
signal or dispatched the event -- PyQt reports it to `sys.excepthook` and
the call that triggered it (`emit()`, `QApplication.sendEvent`, the real
event loop) returns as if nothing had gone wrong (see `nsgeo_qgis.plugin`'s
module docstring for the general note, and `nsgeo_qgis.ui.survey_dock` for
the `_log`-and-guard pattern this file copies). `ViewTransform.zoomed`/
`panned` route through `with_window`, which raises `ValueError` on a
non-finite window; a degenerate wheel or drag delta can also blow up the
arithmetic *before* that guard is even reached (`OverflowError` from
`1.25 ** steps` on an extreme `angleDelta`, `ZeroDivisionError` from a zoom
factor that underflows to exactly `0.0` -- both verified directly, neither
is a `ValueError`). `wheelEvent` and `mouseMoveEvent` are the two places a
raw mouse/wheel event feeds such a value straight into the transform, so
both guard their own bodies broadly (`except Exception`, not just
`ValueError`) and fall back to leaving `self.transform` at its last good
value rather than let the widget silently stop responding to input.
`mousePressEvent` and `mouseReleaseEvent` feed nothing into the transform,
but they carry the cutoff grab and the selection commit, so they guard
their bodies the same way.

A line on a grid ruler (`set_axes(..., ruler=...)`) is fitted to the ruler's
extent in that line's own trace units, and drawn mirrored when it was walked
toward the grid's low end, so every line on a grid reads low-to-high left to
right. The ruler can be wider than the data, so the window may show blank
space, hatched and inert (`trace_at` is None there). The trace index never
changes meaning: only the picture flips, and every signal, pick and selection
still counts traces in recorded order. Mirroring is a painter transform around
the one `drawImage`, never a mirrored copy of the image.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import Any, NamedTuple

import numpy as np
from nsgeo.velocity import VelocityModel
from qgis.core import Qgis
from qgis.PyQt.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, Qt, pyqtSignal
from qgis.PyQt.QtGui import QBrush, QColor, QImage, QKeySequence, QPainter, QPen, QPolygonF
from qgis.PyQt.QtWidgets import QApplication, QWidget

from nsgeo_qgis.log import log as _log
from nsgeo_qgis.qtcompat import event_pos
from nsgeo_qgis.ui.ruler import (
    Ruler,
    is_reversed,
    metres_at,
    trace_units_at,
)
from nsgeo_qgis.ui.trace_axis import TraceAxis
from nsgeo_qgis.ui.view_transform import (
    ViewTransform,
    fit_frame_window,
    nice_ticks,
    true_scale_window,
)

# The axis captions ("ns" / "m") get a row of their own above the image,
# CAPTION_ROW tall; a tick label is a 16-px rect centred on its tick, so the
# topmost one overhangs the image by 8 px. MARGIN_TOP holds both, which is
# what keeps a "0" tick at the very top (an active `time_zero` step) off the
# caption without hiding the label (issue #7).
CAPTION_ROW = 14
AXIS_UNITS = ("ns", "sample", "m")
MARGIN_LEFT, MARGIN_RIGHT, MARGIN_TOP, MARGIN_BOTTOM = 56, 56, CAPTION_ROW + 8, 28
BACKGROUND = QColor(250, 250, 250)
AXIS_COLOUR = QColor(60, 60, 60)
# Ruler space with no trace under it: a light hatch over the background, so it
# cannot be read as data in any colour table.
NO_DATA_HATCH = QColor(200, 200, 200)
#: A pick or fit point sitting on a trimmed trace: kept, but out of every product.
TRIMMED_COLOUR = QColor(150, 150, 150)
CURSOR_COLOUR = QColor(255, 159, 26)
SELECTION_COLOUR = QColor(48, 140, 198, 60)
SELECTION_EDGE = QColor(48, 140, 198)
PICK_COLOUR = QColor(224, 66, 27)
# How close (pixels) a right-click must land to a fit point to discard it.
VELOCITY_DISCARD_PX = 12.0
# How close (pixels) a right-click must land to a pick's point to delete it (#36).
PICK_GRAB_PX = 10.0
DRAG_THRESHOLD_PX = 3

# Spec 9.3's one overlay. Distinct from SELECTION_COLOUR, which is a
# vertical trace range: these two can be on screen together and must not
# read as the same thing.
SLICE_BAND_COLOUR = QColor(80, 200, 255, 48)
SLICE_BAND_EDGE = QColor(80, 200, 255, 170)
MIN_BAND_PX = 2.0
# The time-cutoff line (late-time clip). Magenta, so it reads as neither the
# cyan slice band, the blue selection nor the orange cursor; the dim veil
# over everything below it says "this part is hidden", not just "a line".
CUTOFF_COLOUR = QColor(214, 39, 140)
CUTOFF_DIM = QColor(250, 250, 250, 170)
CUTOFF_GRAB_PX = 5
CUTOFF_TAG_PAD_X = 5
CUTOFF_TAG_PAD_Y = 2
# Trim traces (#241): a stretch's outline is orange #e08a00, dashed for a suggestion and solid
# once selected, never narrower than TRIM_MIN_PX on screen; a selected one has an 8-px handle
# on each edge that snaps to whole traces.
TRIM_OUTLINE = QColor(0xE0, 0x8A, 0x00)
TRIM_FILL = QColor(0xE0, 0x8A, 0x00, 26)
TRIM_DRAG_FILL = QColor(0xE0, 0x8A, 0x00, 70)
TRIMMED_OUTLINE = QColor(85, 85, 85)
KEPT_OUTLINE = QColor(150, 150, 150)
TRIM_CHIP = QColor(0xC2, 0x74, 0x00)
TRIM_MIN_PX = 8.0
TRIM_HANDLE_PX = 8.0
TRIM_HANDLE_H = 36.0
TRIM_STATES = ("suggested", "trimmed", "kept")
SUGGESTED_SUFFIX = " \u00b7 suggested: spin filler"
#: A Bandpass step's Low and High drawn on the spectrum (#34): green, so they read as
#: none of the orange cursor, blue selection, cyan slice band or magenta cutoff, and
#: stand off every single-sided table.
BAND_LINE_COLOUR = QColor(40, 190, 90)


class TrimRow(NamedTuple):
    """One stretch on the trim strip, as the profile outlines it: inclusive original trace
    numbers and one of `TRIM_STATES`."""

    first: int
    last: int
    state: str


def trim_chip_text(first: int, last: int) -> str:
    return f"spin? {first}\u2013{last}"


def cutoff_label(end_ns: float, velocity: VelocityModel | None) -> str:
    """The line's caption: its time, and its depth when a velocity is known."""
    label = f"{end_ns:.1f} ns"
    if velocity is not None:
        depth = float(velocity.depth_at(np.array([end_ns]))[0])
        label += f" \u00b7 {depth:.2f} m"
    return label


def _centres(t: ViewTransform, points: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
    """Local (x, y) of (trace, time) points at their column centres. With a
    trace axis the trace -> x map runs as one array pass; without, today's
    per-point code."""
    if t.axis is None or not points:
        return [(t.x_of_trace(trace + 0.5), t.y_of_time(time_ns)) for trace, time_ns in points]
    xs = t.x_of_traces(np.array([trace for trace, _ in points], dtype=float) + 0.5)
    return [(float(x), t.y_of_time(time_ns)) for x, (_, time_ns) in zip(xs, points, strict=True)]


class ProfileView(QWidget):
    trace_hovered = pyqtSignal(int)
    range_selected = pyqtSignal(int, int)
    selection_cleared = pyqtSignal()
    pick_requested = pyqtSignal(int, float)  # trace index, two-way time (ns)
    velocity_point_requested = pyqtSignal(int, float)  # trace index, two-way time (ns)
    velocity_point_discarded = pyqtSignal(int)  # index into the last points list
    # A right-click (Pick mode) or Shift+right-click on a pick (#36): its index in the
    # list last given to `set_picks`. The view only says which marker; the dock knows
    # the row.
    pick_delete_requested = pyqtSignal(int)
    # The platform's Undo key while the view has focus (#36).
    undo_key_pressed = pyqtSignal()
    # A box dragged in velocity mode: first trace, last trace, top ns, bottom ns,
    # on the drawn axis, ordered and clipped to the radargram.
    velocity_box_drawn = pyqtSignal(int, int, float, float)
    # Declared for the Ctrl/Cmd shortcut, which asks for velocity mode to be switched on.
    velocity_mode_requested = pyqtSignal()
    view_changed = pyqtSignal()
    # Emitted once, on the release that ends a drag of the handle line, with
    # the snapped value: the end time (ns) for a cutoff, the row top for a
    # row handle. Always emitted, even for an unmoved line:
    # the no-op guard lives with the consumer.
    cutoff_dragged = pyqtSignal(float)
    axis_menu_requested = pyqtSignal(str, QPoint)
    # Trim traces (#241). A drag across clean profile, as inclusive trace numbers; an
    # outline's edge moved, as (row index, first, last); a click on an outline (its row
    # index) or off every outline (-1).
    trim_dragged = pyqtSignal(int, int)
    trim_edge_moved = pyqtSignal(int, int, int)
    trim_row_clicked = pyqtSignal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        # A click gives the view the keyboard, for Ctrl+Z (#36).
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._hover: tuple[float, float] | None = None  # pointer on the image, for the read-out
        self.setMinimumSize(240, 120)
        self.transform: ViewTransform | None = None
        self._image: QImage | None = None
        self._distance: np.ndarray | None = None
        self._ruler: Ruler | None = None
        self._velocity: VelocityModel | None = None
        self._axis_units: tuple[str, str] = ("ns", "m")
        self._direction = 1
        self._cursor = -1
        self._selection = (-1, -1)
        self._picks: list[tuple[int, float]] = []
        # Trimmed traces as merged, ascending (first, last) runs of original trace numbers.
        self._trimmed: list[tuple[int, int]] = []
        self._saved_velocity_points: list[tuple[int, float]] = []
        self._slice_band: tuple[float, float] | None = None
        self._cutoff_ns: float | None = None
        # "end": the time cutoff (dims below the line, snaps to a boundary).
        # "start": Time zero's row handle (dims above, snaps to a row top).
        self._cutoff_kind = "end"
        # The value the line had when a drag of it began; not None means a
        # drag is in progress. Kept so a drag whose release never arrives
        # (see `_handle_mouse_move`) can put the line back.
        self._cutoff_grab: float | None = None
        # Where that drag's press landed, and the line's offset from it (both
        # local y). Read only while `_cutoff_grab` is set.
        self._cutoff_press_y = 0.0
        self._cutoff_offset = 0.0
        self._pick_mode = False
        # The marker a right-click would delete now, outlined (#36): an index into
        # `_picks`, or None.
        self._hover_pick: int | None = None
        self._velocity_mode = False
        # While a velocity dialog is open (#185): the middle-button pan and the
        # wheel zoom, and no other gesture.
        self._navigate_only = False
        # The velocity gesture: where a left press began (local x, y), and the
        # box dragged from it once the pointer has travelled far enough.
        self._box_press: tuple[float, float] | None = None
        self._box_rect: QRectF | None = None
        # The working hyperbola fit, in VIEW units (trace index, ns). The
        # view only paints it: converting to metres and fitting are the
        # dock's business, never this widget's.
        self._velocity_points: list[tuple[int, float]] = []
        self._velocity_curve: list[tuple[float, float]] = []
        self._saved_velocity_curves: list[list[tuple[float, float]]] = []
        self._saved_velocity_highlight: int | None = None
        self._press: QPointF | None = None
        self._pan_last: QPointF | None = None
        self._dragging = False
        self._message = "no line open"
        # Trim traces (#241): the mode, the stretches outlined and the selected one.
        self._trim_mode = False
        self._trim_rows: list[TrimRow] = []
        self._trim_selected: int | None = None
        # The selected GPS carry row's range: drawn, never hit-tested (#263).
        self._carry_outline: tuple[int, int] | None = None
        # A drag across clean profile: where it was pressed (local x, y) and the traces it
        # covers once it has moved past the threshold.
        self._trim_press: tuple[float, float] | None = None
        self._trim_span: tuple[int, int] | None = None
        # An edge drag: [row index, side ("first"/"last"), first, last, lowest first,
        # highest last, press x]. `first` and `last` are live while it runs.
        self._edge_drag: list[Any] | None = None
        # A widget floating over the bottom of the image (the trim strip), or None.
        self._overlay: QWidget | None = None
        # Spectrum mode (#34): the drawn dB, rows being frequency bins, or None for the
        # time view. The bandpass lines are (MHz, label), drawn only in that mode.
        self._spectrum: np.ndarray | None = None
        self._band_lines: list[tuple[float, str]] = []

    # ---- the bottom overlay -------------------------------------------------
    def set_bottom_overlay(self, widget: QWidget) -> None:
        """Float `widget` over the bottom of the image, the image's width, at its own
        height for that width, never more than half the image's (a widget with a
        `height_for(width, cap)` fits itself into that). It becomes the view's child;
        showing, hiding or resizing it never changes the view's size or its transform."""
        if self._overlay is not None:
            self._overlay.removeEventFilter(self)
        self._overlay = widget
        widget.setParent(self)
        widget.installEventFilter(self)
        self.place_overlay()

    def covered_height(self) -> int:
        """Pixels of the image's bottom the overlay hides: 0 when it is hidden."""
        w = self._overlay
        return w.height() if w is not None and not w.isHidden() else 0

    def place_overlay(self) -> None:
        """Fit the overlay to the bottom of the image again (its rows or the view changed)."""
        w = self._overlay
        if w is None:
            return
        r = self.image_rect()
        cap = max(1, r.height() // 2)  # half the picture, and the handles, stay in sight
        fit = getattr(w, "height_for", None)
        if callable(fit):
            h = fit(r.width(), cap)
        else:
            hfw = w.heightForWidth(r.width()) if w.hasHeightForWidth() else -1
            h = min(hfw if hfw > 0 else w.sizeHint().height(), cap)
        h = max(1, h)
        w.setGeometry(r.left(), r.bottom() + 1 - h, r.width(), h)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        try:
            if obj is self._overlay:
                kind = event.type()
                if kind in (QEvent.Type.Show, QEvent.Type.LayoutRequest):
                    self.place_overlay()
                if kind in (QEvent.Type.Show, QEvent.Type.Hide):
                    self.update()  # the handles move with the uncovered part
                elif kind == QEvent.Type.Enter and self._hover is not None:
                    self._hover = None  # the pointer left the image for the strip
                    self.update(QRect(0, 0, self.width(), MARGIN_TOP))
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not place the trim strip: {exc}", Qgis.MessageLevel.Warning)
        return super().eventFilter(obj, event)

    def event(self, event: QEvent) -> bool:
        # The overlay is in no layout, so a change to its size hint (a row added) reaches
        # the view as a LayoutRequest.
        try:
            if event.type() == QEvent.Type.LayoutRequest:
                self.place_overlay()
            elif (
                event.type() == QEvent.Type.ShortcutOverride
                and event.matches(QKeySequence.StandardKey.Undo)
                and self._has_own_focus()
            ):
                # Claim Undo before QGIS's own Undo action sees it, so Ctrl+Z here
                # reaches `keyPressEvent` (#36). Only while the view has focus.
                event.accept()
                return True
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not handle a view event: {exc}", Qgis.MessageLevel.Warning)
        return super().event(event)

    def _has_own_focus(self) -> bool:
        """Whether a key event here is the view's own: not one passed up from a child
        that has focus, such as a button on the trim strip, whose Ctrl+Z is not a pick
        undo (#36)."""
        # The window's focus child, not QApplication's: that one is None while the
        # window is inactive, and a key event passed up still came from the child.
        focus = self.window().focusWidget()
        return focus is None or focus is self or not self.isAncestorOf(focus)

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802
        try:
            if event.matches(QKeySequence.StandardKey.Undo) and self._has_own_focus():
                if not self._navigate_only:  # a pick undo is a pick edit
                    self.undo_key_pressed.emit()
                event.accept()
                return
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not handle the key: {exc}", Qgis.MessageLevel.Warning)
        super().keyPressEvent(event)

    # ---- state ------------------------------------------------------------
    def image_rect(self) -> QRect:
        return QRect(
            MARGIN_LEFT,
            MARGIN_TOP,
            max(1, self.width() - MARGIN_LEFT - MARGIN_RIGHT),
            max(1, self.height() - MARGIN_TOP - MARGIN_BOTTOM),
        )

    def set_axes(
        self,
        n_traces: int,
        n_samples: int,
        t0_ns: float,
        dt_ns: float,
        distance_along: np.ndarray | None = None,
        ruler: Ruler | None = None,
        *,
        axis: TraceAxis | None = None,
    ) -> None:
        self._trimmed = []  # the caller sets the new line's trims with `set_trimmed`
        # C1c: `ViewTransform.__post_init__` checks `dt_ns` for finiteness only,
        # not positivity -- `dt_ns == 0.0` is finite and constructs a transform
        # that only explodes later, inside `source_rect()` (`(time_lo - t0_ns) /
        # dt_ns`), which paintEvent's own guard below cannot see coming since it
        # only checks n_traces/n_samples, not dt_ns. Not reachable from real
        # data today (`nsgeo.io.dzt.parse_header` and `Radargram.__post_init__`
        # both already reject `dt_ns <= 0`), but `set_axes` is a public entry
        # point with no caller between it and a header value, so it enforces
        # its own contract rather than trust every future caller to.
        if not (math.isfinite(t0_ns) and math.isfinite(dt_ns) and dt_ns > 0):
            _log(
                f"set_axes: need finite t0_ns and positive finite dt_ns, got {t0_ns}, "
                f"{dt_ns}; axes left unchanged"
            )
            return
        # C1a: a `distance_along` of the wrong length reaches `_distance_ticks`
        # unvalidated and raises `ValueError: fp and xp are not of the same
        # length` from `np.interp` -- inside `paintEvent`, where an escaping
        # exception is the hard-segfault hazard `paintEvent`'s own try/finally
        # below exists to catch. Rejecting the mismatch here, before it is ever
        # stored, means a caller's bug shows up as a logged warning at the
        # call site instead of a crash on the next repaint.
        if distance_along is not None:
            distance_along = np.asarray(distance_along, dtype=float)
            if distance_along.ndim != 1 or distance_along.shape[0] != n_traces:
                _log(
                    f"set_axes: distance_along has shape {distance_along.shape}, "
                    f"expected ({n_traces},); ignoring it"
                )
                distance_along = None
        # M17c: a trace axis lays a GPS line out in metres. One of the wrong
        # length is dropped here, as a wrong-length distance is above.
        if axis is not None and axis.distance.size != n_traces:
            _log(
                f"set_axes: trace axis has {axis.distance.size} traces, "
                f"expected {n_traces}; ignoring it"
            )
            axis = None
        r = self.image_rect()
        # A ruler needs a distance axis of at least two traces to place
        # anything on it; without one the view is today's.
        if ruler is not None and (distance_along is None or n_traces < 2):
            ruler = None
        # A constant (or non-finite) distance axis has no spacing to place
        # traces by: its bounds are infinite and would not build a transform.
        # The ruler's two ends in trace units, read through the metre helper
        # pair (spec 3.1), so the pair is the only road between the two.
        self._distance = distance_along
        bounds = (math.nan, math.nan)
        if ruler is not None and distance_along is not None:
            with np.errstate(divide="ignore", invalid="ignore"):
                ends = sorted(
                    float(self.trace_units_at_metres(m)) for m in (ruler.lo_m, ruler.hi_m)
                )
            bounds = (ends[0], ends[1])
            lo, hi = bounds
            if not (math.isfinite(lo) and math.isfinite(hi) and lo < hi):
                ruler = None
        if ruler is not None and distance_along is not None:
            self.transform = ViewTransform.fit(
                n_traces,
                n_samples,
                t0_ns,
                dt_ns,
                r.width(),
                r.height(),
                bounds=bounds,
                mirrored=is_reversed(distance_along),
                axis=axis,
            )
        else:
            self.transform = ViewTransform.fit(
                n_traces, n_samples, t0_ns, dt_ns, r.width(), r.height(), axis=axis
            )
        self._ruler = ruler
        self._message = "loading…"
        self.view_changed.emit()
        self.update()

    @property
    def ruler(self) -> Ruler | None:
        return self._ruler

    def metres_at_trace_units(self, u: Any) -> Any:
        """Metres along the line at the `ViewTransform` horizontal coordinate `u`
        (a number or an array); None without a distance of at least 2 traces.
        The one road from trace units to metres. The pair is where M17c swaps
        traces for distance."""
        if self._distance is None or len(self._distance) < 2:
            return None
        return metres_at(self._distance, u)

    def trace_units_at_metres(self, m: Any) -> Any:
        """The inverse of `metres_at_trace_units`; None likewise."""
        if self._distance is None or len(self._distance) < 2:
            return None
        return trace_units_at(self._distance, m)

    def window_m(self) -> tuple[float, float] | None:
        """The window's two ends in metres along the grid, ascending; None
        without a ruler."""
        if self._ruler is None or self._distance is None or self.transform is None:
            return None
        t = self.transform
        a = float(self.metres_at_trace_units(t.trace_lo))
        b = float(self.metres_at_trace_units(t.trace_hi))
        return (min(a, b), max(a, b))

    def set_window_m(self, lo_m: float, hi_m: float, time_lo: float, time_hi: float) -> None:
        """Set the window from metres along the grid (and a time window);
        `with_window` clamps it. Does nothing without a ruler."""
        if self._ruler is None or self._distance is None or self.transform is None:
            return
        a = float(self.trace_units_at_metres(lo_m))
        b = float(self.trace_units_at_metres(hi_m))
        self.transform = self.transform.with_window(min(a, b), max(a, b), time_lo, time_hi)
        self.view_changed.emit()
        self.update()

    def set_image(self, image: QImage | None) -> None:
        self._image = image
        self.update()

    def set_message(self, text: str | None) -> None:
        """What the view says where there is no image (a cut with no section,
        cut spec §4.3). None goes back to the "loading…" `set_axes` leaves."""
        self._message = "loading…" if text is None else text
        self.update()

    def set_spectrum(self, db: np.ndarray | None) -> None:
        """Enter spectrum mode with the drawn dB (rows are frequency bins, on the axes
        the dock set: `t0_ns` and `dt_ns` are then in MHz), or leave it with None. In it
        both vertical axes read MHz, the read-out gives the frequency and dB under the
        pointer, every overlay that is a time (picks, velocity, slice band, cutoff line)
        is hidden, and a pick or velocity click records nothing."""
        self._spectrum = None if db is None else np.asarray(db, dtype=float)
        if self._spectrum is not None:
            self._cutoff_grab = None
            self._cancel_velocity_box()
        self.update()

    @property
    def spectrum_mode(self) -> bool:
        return self._spectrum is not None

    def set_band_lines(self, lines: Sequence[tuple[float, str]]) -> None:
        """Bandpass edges as (MHz, label), drawn dashed across the spectrum only."""
        self._band_lines = [(float(f), str(text)) for f, text in lines]
        self.update()

    def set_axis_units(self, left: str, right: str) -> None:
        """Which unit each vertical axis shows: one of `AXIS_UNITS`. Raises
        `ValueError` for anything else, leaving both sides as they were."""
        for unit in (left, right):
            if unit not in AXIS_UNITS:
                raise ValueError(f"axis unit {unit!r} is not one of {AXIS_UNITS}")
        self._axis_units = (left, right)
        self.update()

    @property
    def axis_units(self) -> tuple[str, str]:
        return self._axis_units

    @property
    def has_velocity(self) -> bool:
        return self._velocity is not None

    def set_velocity(self, model: VelocityModel | None) -> None:
        self._velocity = model
        self.update()

    def set_direction(self, direction: int) -> None:
        self._direction = direction
        self.update()

    def set_cursor(self, trace: int) -> None:
        if trace != self._cursor:
            self._cursor = trace
            self.update()

    def set_selection(self, a: int, b: int) -> None:
        self._selection = (min(a, b), max(a, b)) if a >= 0 and b >= 0 else (-1, -1)
        self.update()

    def clear_selection(self) -> None:
        self.set_selection(-1, -1)

    def set_slice_band(self, lo_ns: float, hi_ns: float) -> None:
        """Draw the active slice's time window across this radargram.

        Spec 9.3: the only new thing the slice adds to the profile view.
        It answers "is this anomaly real, or is the fill inventing a
        feature between two lines?" by pointing at the depths the slice
        averaged, on data that was never filled.
        """
        if not all(math.isfinite(v) for v in (lo_ns, hi_ns)):
            # Cheap cluster (M11 final review): logged, not silent -- a
            # degenerate window (a NaN/inf `lo_ns`/`hi_ns`, e.g. from a
            # zero-thickness or off-axis slice) is exactly the kind of
            # input this guard's own analysis argues should leave a trace
            # rather than just vanish.
            _log(f"set_slice_band: non-finite window {lo_ns}..{hi_ns}; band cleared instead")
            self._slice_band = None
        else:
            self._slice_band = (min(lo_ns, hi_ns), max(lo_ns, hi_ns))
        self.update()

    def clear_slice_band(self) -> None:
        self._slice_band = None
        self.update()

    @property
    def cutoff_ns(self) -> float | None:
        """The time of the line drawn now (the cutoff's end, or Time zero's row
        top), live during a drag; None when hidden."""
        return self._cutoff_ns

    def set_cutoff(self, end_ns: float | None, kind: str = "end") -> None:
        """Show the cutoff line at `end_ns`, or hide it with None.

        `kind` is "end" (the time cutoff: dims below the line) or "start"
        (Time zero's row handle: dims above it, snaps to a row top and is
        tagged with its row).

        A drag in progress is abandoned (no emit): the caller has just
        said where the line is, and the release that follows must not
        overwrite that with a stale gesture.
        """
        self._cutoff_grab = None
        if kind not in ("end", "start"):
            _log(f"set_cutoff: unknown kind {kind!r}; line hidden instead")
            kind, end_ns = "end", None
        self._cutoff_kind = kind
        if end_ns is not None and not math.isfinite(end_ns):
            _log(f"set_cutoff: non-finite end time {end_ns}; line hidden instead")
            end_ns = None
        self._cutoff_ns = end_ns
        self.update()

    def set_trimmed(self, ranges: Sequence[tuple[int, int]]) -> None:
        """The trimmed traces, as inclusive (first, last) runs of trace numbers. They are
        hatched at their drawn width, the read-out names them, a click on one picks nothing,
        and picks and saved-fit points on them are drawn grey. Overlapping or touching runs
        are merged."""
        merged: list[tuple[int, int]] = []
        for first, last in sorted((min(a, b), max(a, b)) for a, b in ranges):
            if merged and first <= merged[-1][1] + 1:
                merged[-1] = (merged[-1][0], max(merged[-1][1], last))
            else:
                merged.append((first, last))
        if merged != self._trimmed:
            self._trimmed = merged
            self.update()

    def trimmed_run(self, trace: int) -> tuple[int, int] | None:
        """The trimmed run holding `trace`, or None."""
        for first, last in self._trimmed:
            if first <= trace <= last:
                return (first, last)
        return None

    # ---- trim traces (#241) -------------------------------------------------
    @property
    def trim_mode(self) -> bool:
        return self._trim_mode

    def set_trim_mode(self, flag: bool) -> None:
        """While on, a plain drag across clean profile marks traces to trim (`trim_dragged`)
        instead of setting the selection, a click on an outline selects it, and a selected
        outline's edges drag. The handle line still drags first: it is grabbed on the line."""
        self._trim_mode = bool(flag)
        self._cancel_trim_gestures()
        if not self._pick_mode and not self._velocity_mode:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    @property
    def trim_rows(self) -> list[TrimRow]:
        return list(self._trim_rows)

    @property
    def trim_selected(self) -> int | None:
        return self._trim_selected

    def set_trim_rows(self, rows: Sequence[TrimRow], selected: int | None) -> None:
        """The stretches to outline, and which one (an index into `rows`) is selected. An
        edge drag in progress is abandoned when the rows change: the caller has just said
        where they are."""
        new = [TrimRow(int(r.first), int(r.last), str(r.state)) for r in rows]
        if selected is not None and not 0 <= selected < len(new):
            selected = None
        if new != self._trim_rows:
            self._edge_drag = None
        if (new, selected) != (self._trim_rows, self._trim_selected):
            self._trim_rows = new
            self._trim_selected = selected
            self.update()

    @property
    def carry_outline(self) -> tuple[int, int] | None:
        return self._carry_outline

    def set_carry_outline(self, span: tuple[int, int] | None) -> None:
        """Outline the traces `span` (first, last) as a selected trim is, solid, with no
        handles and no fill. It is not one of `trim_rows` and is never hit-tested, so a press
        inside it still starts a trim drag. None clears it."""
        new = None if span is None else (int(span[0]), int(span[1]))
        if new != self._carry_outline:
            self._carry_outline = new
            self.update()

    def _cancel_trim_gestures(self) -> None:
        if self._trim_press is not None or self._edge_drag is not None:
            self.update()
        self._trim_press = None
        self._trim_span = None
        self._edge_drag = None

    def _trace_edges(self, t: ViewTransform, first: int, last: int) -> tuple[float, float]:
        """Local x of the boundary before `first` and the one after `last`, unordered (a
        mirrored view puts `first` on the right)."""
        if t.axis is not None:
            lo, hi = t.axis.drawn()
            n = t.n_traces
            return (
                t.x_of_walk(float(lo[min(max(first, 0), n - 1)])),
                t.x_of_walk(float(hi[min(max(last, 0), n - 1)])),
            )
        return t.x_of_trace(float(first)), t.x_of_trace(float(last + 1))

    def _row_extent(self, t: ViewTransform, first: int, last: int) -> tuple[float, float]:
        """Local (left, right) of a stretch on screen, widened about its centre to at least
        `TRIM_MIN_PX`."""
        a, b = sorted(self._trace_edges(t, first, last))
        if b - a < TRIM_MIN_PX:
            c = (a + b) / 2
            a, b = c - TRIM_MIN_PX / 2, c + TRIM_MIN_PX / 2
        return a, b

    def _live_row(self, index: int) -> TrimRow:
        """Row `index`, with an edge drag's live edges when it is the one being dragged."""
        row = self._trim_rows[index]
        d = self._edge_drag
        if d is not None and d[0] == index:
            return TrimRow(d[2], d[3], row.state)
        return row

    def trim_row_span(self, index: int) -> tuple[float, float] | None:
        """Local (left, right) pixels of outline `index`, or None with nothing drawn."""
        t = self.transform
        if t is None or t.n_traces <= 0 or not 0 <= index < len(self._trim_rows):
            return None
        row = self._live_row(index)
        return self._row_extent(t, row.first, row.last)

    def _row_has_handles(self, index: int | None) -> bool:
        return (
            index is not None
            and 0 <= index < len(self._trim_rows)
            and self._trim_rows[index].state in ("suggested", "trimmed")
        )

    def _edge_at(self, x: float, y: float) -> tuple[int, str] | None:
        """The selected outline's edge under local (x, y), as (row index, side)."""
        t = self.transform
        index = self._trim_selected
        if t is None or not self._row_has_handles(index) or not 0 <= y < t.height:
            return None
        assert index is not None
        row = self._trim_rows[index]
        a, b = self._row_extent(t, row.first, row.last)
        xa, xb = self._trace_edges(t, row.first, row.last)
        left_side = "first" if xa <= xb else "last"
        right_side = "last" if left_side == "first" else "first"
        reach = TRIM_HANDLE_PX / 2 + 1
        da, db = abs(x - a), abs(x - b)
        if min(da, db) > reach:
            return None
        return (index, left_side) if da <= db else (index, right_side)

    def _trim_row_at(self, x: float) -> int | None:
        """The outline under local `x`: the selected one first, then the narrowest."""
        t = self.transform
        if t is None:
            return None
        hits = []
        for i, row in enumerate(self._trim_rows):
            a, b = self._row_extent(t, row.first, row.last)
            if a <= x <= b:
                hits.append((i != self._trim_selected, row.last - row.first, i))
        return min(hits)[2] if hits else None

    def _start_edge_drag(self, index: int, side: str, x: float) -> None:
        """Grab an edge. It may not cross its own other edge, nor a stretch that lies wholly
        to that side of it. A trim's edge stops only at another trim (spec §5.1: trims never
        overlap one another, and kept rows may overlap anything); a suggestion is no trim."""
        row = self._trim_rows[index]
        assert self.transform is not None
        lowest, highest = 0, self.transform.n_traces - 1
        trims_only = row.state == "trimmed"
        for i, other in enumerate(self._trim_rows):
            if i == index or (trims_only and other.state != "trimmed"):
                continue
            if other.last < row.first:
                lowest = max(lowest, other.last + 1)
            elif other.first > row.last:
                highest = min(highest, other.first - 1)
        self._edge_drag = [index, side, row.first, row.last, lowest, highest, x]

    def _drag_edge(self, x: float) -> None:
        d = self._edge_drag
        assert d is not None and self.transform is not None
        index, side, _, _, lowest, highest, press_x = d
        row = self._trim_rows[index]
        first, last = row.first, row.last
        if abs(x - press_x) > DRAG_THRESHOLD_PX:
            boundary = round(self.transform.trace_of_x(x))
            if side == "first":
                first = min(max(boundary, lowest), last)
            else:
                last = max(min(boundary - 1, highest), first)
        if (first, last) != (d[2], d[3]):
            d[2], d[3] = first, last
            self.update()

    def show_traces(self, first: int, last: int) -> None:
        """Scroll so traces `first..last` are in the window, keeping its width (widened when
        the stretch is wider). Nothing moves when they are in view already."""
        t = self.transform
        if t is None:
            return
        if t.axis is not None:
            # A GPS line while trimming: keep the zoom in metres, not in traces, which a carry
            # in or out of the window would change.
            lo_w, hi_w = t.axis.drawn()
            n = t.n_traces
            wa = float(lo_w[min(max(first, 0), n - 1)])
            wb = float(hi_w[min(max(last, 0), n - 1)])
            wlo, whi = sorted(t._walk_window())
            if wlo <= wa and wb <= whi:
                return
            span = max(whi - wlo, (wb - wa) * 1.2)
            centre = (wa + wb) / 2
            self.transform = t.with_walk_window(
                centre - span / 2, centre + span / 2, t.time_lo, t.time_hi
            )
            self.view_changed.emit()
            self.update()
            return
        lo, hi = float(first), float(last + 1)
        if t.trace_lo <= lo and hi <= t.trace_hi:
            return
        span = max(t.trace_hi - t.trace_lo, (hi - lo) * 1.2)
        centre = (lo + hi) / 2
        self.transform = t.with_window(centre - span / 2, centre + span / 2, t.time_lo, t.time_hi)
        self.view_changed.emit()
        self.update()

    def set_saved_velocity_points(self, points: list[tuple[int, float]]) -> None:
        """The clicked points of the line's saved fits as (trace, ns), drawn small
        beneath the working fit; one on a trimmed trace is grey."""
        self._saved_velocity_points = list(points)
        self.update()

    def set_picks(self, picks: list[tuple[int, float]]) -> None:
        self._picks = list(picks)
        # The indices name the old list; the next move outlines afresh.
        self._hover_pick = None
        self.update()

    def set_pick_mode(self, flag: bool) -> None:
        self._pick_mode = flag
        self._set_hover_pick(None)
        self.setCursor(Qt.CursorShape.CrossCursor if flag else Qt.CursorShape.ArrowCursor)

    @property
    def navigate_only(self) -> bool:
        return self._navigate_only

    def set_navigate_only(self, flag: bool) -> None:
        """While on, the view pans (middle-button drag) and zooms (the wheel)
        and takes no other gesture: no pick, pick deletion or Undo, velocity
        point or box, trim, selection, cutoff drag or axis menu, and the
        bottom overlay (the trim strip) is disabled. A gesture under way is
        dropped."""
        self._navigate_only = bool(flag)
        if self._overlay is not None:  # the trim strip: trimming waits too
            self._overlay.setEnabled(not self._navigate_only)
        if self._navigate_only:
            self._abandon_stale_cutoff_grab()
            self._cancel_velocity_box()
            self._cancel_trim_gestures()
            self._press = None
            self._dragging = False

    def set_velocity_fit_mode(self, flag: bool) -> None:
        self._velocity_mode = bool(flag)
        self._set_hover_pick(None)
        self._cancel_velocity_box()
        self.setCursor(Qt.CursorShape.CrossCursor if flag else Qt.CursorShape.ArrowCursor)

    def set_velocity_fit(
        self, points: list[tuple[int, float]], curve: list[tuple[float, float]]
    ) -> None:
        self._velocity_points = list(points)
        self._velocity_curve = list(curve)
        self.update()

    def set_saved_velocity_fits(
        self, curves: list[list[tuple[float, float]]], highlighted: int | None = None
    ) -> None:
        """The line's already-measured fits as (trace, ns) curves, drawn faint
        beneath the working fit, which `set_velocity_fit` carries. The curve
        at index `highlighted` is drawn bold, dashed and blue, over the
        working fit: the fit selected in the velocity dialog, so its row can
        be matched to its curve."""
        self._saved_velocity_curves = [list(c) for c in curves]
        self._saved_velocity_highlight = highlighted
        self.update()

    def clear(self) -> None:
        self.transform = None
        self._ruler = None
        self._image = None
        self._cursor = -1
        self._selection = (-1, -1)
        self._picks = []
        self._hover_pick = None
        self._trimmed = []
        self._saved_velocity_points = []
        self._velocity_points = []
        self._velocity_curve = []
        self._saved_velocity_curves = []
        self._saved_velocity_highlight = None
        self._slice_band = None
        self._cutoff_ns = None
        self._cutoff_kind = "end"
        self._cutoff_grab = None
        self._cancel_velocity_box()
        self._trim_rows = []
        self._trim_selected = None
        self._carry_outline = None
        self._cancel_trim_gestures()
        self._message = "no line open"
        # A hover over the line left the resize cursor up, and only the next
        # hover over the image would reset it; with no line open there is
        # no image to hover.
        self.setCursor(
            Qt.CursorShape.CrossCursor
            if self._pick_mode or self._velocity_mode
            else Qt.CursorShape.ArrowCursor
        )
        self.update()

    # ---- view changes -----------------------------------------------------
    def fit(self) -> None:
        if self.transform is None:
            return
        t = self.transform
        r = self.image_rect()
        self.transform = ViewTransform.fit(
            t.n_traces,
            t.n_samples,
            t.t0_ns,
            t.dt_ns,
            r.width(),
            r.height(),
            bounds=t.bounds,
            mirrored=t.mirrored,
            axis=t.axis,
        )
        self.view_changed.emit()
        self.update()

    def fit_width(self) -> None:
        """Every trace across; the time zoom is kept."""
        if self.transform is None:
            return
        self.transform = self.transform.fit_width()
        self.view_changed.emit()
        self.update()

    def fit_height(self) -> None:
        """The whole record down; the zoom along the line is kept."""
        if self.transform is None:
            return
        self.transform = self.transform.fit_height()
        self.view_changed.emit()
        self.update()

    def _window_metres_per_trace_unit(self) -> float | None:
        """Metres per trace unit across the current window, or None without a
        transform or metres along the line. May be zero or non-finite where
        the radar stood still across the window."""
        t = self.transform
        if t is None:
            return None
        lo, hi = self.metres_at_trace_units(t.trace_lo), self.metres_at_trace_units(t.trace_hi)
        if lo is None or hi is None:
            return None
        return abs(float(hi) - float(lo)) / (t.trace_hi - t.trace_lo)

    def _true_scale_inputs(self) -> tuple[float, float] | None:
        """(metres per trace unit across, ns per metre down) for the current
        window, or None where a true scale cannot be worked out."""
        t = self.transform
        if t is None or self._velocity is None:
            return None
        per_unit = self._window_metres_per_trace_unit()
        if per_unit is None or not (math.isfinite(per_unit) and per_unit > 0):
            return None
        ns_per_metre = self._ns_per_metre_at((t.time_lo + t.time_hi) / 2)
        if ns_per_metre is None:
            return None
        return per_unit, ns_per_metre

    def _ns_per_metre_at(self, time_ns: float) -> float | None:
        """Two-way ns per metre of depth at `time_ns`, by the line's velocity;
        None without a transform or a velocity, or where it does not deepen."""
        t = self.transform
        if t is None or self._velocity is None:
            return None
        h = t.dt_ns
        tm = max(time_ns, h)
        z = self._velocity.depth_at
        slope = (float(z(tm + h)) - float(z(tm - h))) / (2 * h)
        if not (math.isfinite(slope) and slope > 0):
            return None
        return 1.0 / slope

    def true_scale_window_is_flat(self) -> bool:
        """True where metres and a velocity are there but the window spans no
        distance along the line (the radar stood still): the one missing input
        that is neither of those two."""
        t = self.transform
        if t is None or self._velocity is None:
            return False
        per_unit = self._window_metres_per_trace_unit()
        if per_unit is None:
            return False
        return not (math.isfinite(per_unit) and per_unit > 0)

    def can_true_scale(self) -> bool:
        """True with a transform, a velocity and metres along the line, and a
        non-zero, finite metre span across the current window."""
        return self._true_scale_inputs() is not None

    def true_scale(self) -> None:
        """A metre down as long as a metre along, at the line's velocity."""
        inputs = self._true_scale_inputs()
        if inputs is None or self.transform is None:
            return
        self.transform = true_scale_window(self.transform, *inputs)
        self.view_changed.emit()
        self.update()

    def frame_fit(
        self,
        apex_unit: float,
        keep_units: tuple[float, float],
        v_m_ns: float | None,
    ) -> None:
        """Frame a reviewed velocity fit (#185, `fit_frame_window`): the whole
        record down, across at 1:1 for `v_m_ns`, or for the line's velocity
        when the fit has none, centred on `apex_unit` (a column centre)."""
        t = self.transform
        if t is None:
            return
        metres_at: Callable[[float], float] | None = None
        units_at: Callable[[float], float] | None = None
        if t.axis is not None:
            metres_at, units_at = t.axis.walk_at, t.axis.units_at_walk
        elif self._distance is not None and len(self._distance) >= 2:
            metres_at, units_at = self.metres_at_trace_units, self.trace_units_at_metres
        if v_m_ns is not None and v_m_ns > 0:
            ns_per_metre: float | None = 2.0 / v_m_ns
        else:
            ns_per_metre = self._ns_per_metre_at((t.t0_ns + t.t_end) / 2)  # the record's middle
        self.transform = fit_frame_window(
            t, apex_unit, keep_units, ns_per_metre, metres_at, units_at
        )
        self.view_changed.emit()
        self.update()

    def put_transform(self, t: ViewTransform) -> None:
        """Show exactly `t`, a window this view held before (a review's end)."""
        self.transform = t
        self.view_changed.emit()
        self.update()

    def zoom_at(
        self, factor: float, x: float, y: float, *, across: bool = True, down: bool = True
    ) -> None:
        """Zoom about (x, y); `across=False` or `down=False` keeps that axis."""
        if self.transform is None:
            return
        self.transform = self.transform.zoomed(factor, x, y, across=across, down=down)
        self.view_changed.emit()
        self.update()

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.place_overlay()
        if self.transform is not None:
            r = self.image_rect()
            self.transform = self.transform.resized(r.width(), r.height())
            self.view_changed.emit()

    def grab_image(self) -> QImage:
        return self.grab().toImage()

    # ---- painting ---------------------------------------------------------
    def paintEvent(self, _event: Any) -> None:  # noqa: N802
        # C1: paintEvent is a Qt-invoked virtual method override -- the one
        # where an escaping exception is not merely invisible (see the module
        # docstring), it is a live process hazard. `QPainter(self)` binds the
        # painter to this widget; if anything below raises before
        # `painter.end()` runs, the painter stays bound (Qt's own words:
        # "Cannot destroy paint device that is being painted") and the
        # *next* repaint segfaults the process -- measured directly, not
        # theorised: the first escaped exception only warns, the second
        # crashes. `try/finally` is what turns a crash into a blank widget;
        # `except Exception` alone (as wheelEvent/mouseMoveEvent use) is not
        # enough here, because it does not guarantee `painter.end()` runs.
        # Three concrete inputs reach this from the public `set_axes`
        # signature alone -- a `distance_along` of the wrong length, the
        # empty-trace-axis state defect (a) exists to make safe, and (were
        # `dt_ns <= 0` ever able to reach this far) `source_rect()` dividing
        # by a zero `dt_ns` -- all three now also rejected earlier, in
        # `set_axes` itself (C1a/C1c) and `_distance_ticks` (C1b), so this is
        # defence in depth, not the only guard.
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), BACKGROUND)
            r = self.image_rect()
            t = self.transform
            if t is None:
                painter.setPen(AXIS_COLOUR)
                painter.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), self._message)
                return
            # Task 13 makes an empty trace or sample axis (n_traces == 0 or
            # n_samples == 0) a legal ViewTransform state, not an error -- so
            # it must be handled *before* any division, not turned into one.
            # The original shape here computed
            # `self._image.width() / t.n_traces` unconditionally, ahead of
            # this check: a live ZeroDivisionError inside paintEvent.
            # Checking emptiness first and falling through to the same
            # "no image" message branch below keeps the empty-axis contract
            # intact while still being safe to paint.
            if self._image is not None and t.n_traces > 0 and t.n_samples > 0:
                # m4: `sx` is the *average* traces-per-decimated-column
                # (`n_traces / image.width()`, inverted). `decimate_columns`
                # bins a ragged tail (when `n_traces` is not an exact
                # multiple of its block size) into a narrower last column,
                # so the true per-column trace count is not perfectly
                # uniform whenever a line is wide enough to decimate at all
                # (`max_width`, default 8192). The resulting few-tenths-of-a-
                # pixel error is invisible at a fit zoom and only reaches a
                # couple of image columns' worth of misregistration zoomed
                # in near the tail -- and is unreachable with real data
                # today regardless (lines here are 606-666 traces, nowhere
                # near `max_width`). Not fixed exactly here: doing so needs
                # `decimate_columns`'s own block size, which `paintEvent`
                # does not otherwise need to know.
                sx = self._image.width() / t.n_traces
                sy = self._image.height() / t.n_samples
                # The ruler can be wider than the data: hatch the whole image
                # rect, then draw only the part of the window that has traces.
                painter.fillRect(r, QBrush(NO_DATA_HATCH, Qt.BrushStyle.BDiagPattern))
                x, y, w, h = t.source_rect()
                if t.axis is not None:
                    self._paint_spans(painter, r, t, sx, sy)
                elif w > 0:
                    x0, x1 = t.target_span()
                    target = QRectF(r.left() + x0, r.top(), x1 - x0, r.height())
                    src = QRectF(x * sx, y * sy, w * sx, h * sy)
                    if t.mirrored:
                        # Flip about the target's centre: the image keeps its
                        # recorded order, only the picture reverses.
                        painter.save()
                        painter.translate(target.left() + target.right(), 0)
                        painter.scale(-1, 1)
                        painter.drawImage(target, self._image, src)
                        painter.restore()
                    else:
                        painter.drawImage(target, self._image, src)
                self._paint_trimmed(painter, r, t)
            else:
                painter.setPen(AXIS_COLOUR)
                painter.drawText(r, int(Qt.AlignmentFlag.AlignCenter), self._message)
            painter.setClipRect(r)
            self._paint_slice_band(painter, r, t)
            self._paint_cutoff(painter, r, t)
            self._paint_selection(painter, r, t)
            self._paint_trim_rows(painter, r, t)
            if self._spectrum is None:
                self._paint_picks(painter, r, t)
                self._paint_velocity_fit(painter, r, t)
                self._paint_velocity_box(painter, r)
            else:
                self._paint_band_lines(painter, r, t)
            self._paint_cursor(painter, r, t)
            painter.setClipping(False)
            self._paint_axes(painter, r, t)
            self._paint_readout(painter, r)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring and C1 above
            _log(f"could not paint the profile view: {exc}")
        finally:
            painter.end()

    def _trimmed_spans(self, t: ViewTransform) -> list[tuple[float, float]]:
        """Local (left, right) pixels of each trimmed run at its drawn width."""
        spans = []
        if t.axis is not None:
            lo, hi = t.axis.drawn()
        for first, last in self._trimmed:
            if first >= t.n_traces:
                continue
            last = min(last, t.n_traces - 1)
            if t.axis is not None:
                a, b = t.x_of_walk(float(lo[first])), t.x_of_walk(float(hi[last]))
            else:
                a, b = t.x_of_trace(float(first)), t.x_of_trace(float(last + 1))
            spans.append((min(a, b), max(a, b)))
        return spans

    def _paint_trimmed(self, p: QPainter, r: QRect, t: ViewTransform) -> None:
        for a, b in self._trimmed_spans(t):
            p.fillRect(
                QRectF(r.left() + a, r.top(), b - a, r.height()).intersected(QRectF(r)),
                QBrush(NO_DATA_HATCH, Qt.BrushStyle.BDiagPattern),
            )

    def _paint_trim_rows(self, p: QPainter, r: QRect, t: ViewTransform) -> None:
        """The trim strip's stretches, the full record height: a suggestion dashed orange with
        its chip, a trim thin grey, a kept row dotted grey; the selected one solid orange with
        a handle on each edge when its edges can move. A selected carry row gets a separate,
        inert outline (no handles, not a click target). Then a trim drag's band."""
        if t.n_traces > 0:
            for i in range(len(self._trim_rows)):
                self._paint_trim_row(p, r, t, i)
            if self._carry_outline is not None:
                a, b = self._row_extent(t, *self._carry_outline)
                p.setPen(QPen(TRIM_OUTLINE, 2.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(QRectF(r.left() + a, r.top() + 1.5, b - a, r.height() - 3.0))
        if self._trim_span is not None:
            first, last = self._trim_span
            a, b = self._row_extent(t, first, last)
            p.fillRect(QRectF(r.left() + a, r.top(), b - a, r.height()), TRIM_DRAG_FILL)

    def _paint_trim_row(self, p: QPainter, r: QRect, t: ViewTransform, index: int) -> None:
        row = self._live_row(index)
        a, b = self._row_extent(t, row.first, row.last)
        rect = QRectF(r.left() + a, r.top() + 1.5, b - a, r.height() - 3.0)
        selected = index == self._trim_selected
        if selected:
            pen = QPen(TRIM_OUTLINE, 2.5)
        elif row.state == "suggested":
            pen = QPen(TRIM_OUTLINE, 2.0, Qt.PenStyle.DashLine)
        elif row.state == "trimmed":
            pen = QPen(TRIMMED_OUTLINE, 1.5)
        else:
            pen = QPen(KEPT_OUTLINE, 1.5, Qt.PenStyle.DotLine)
        if row.state == "suggested":
            p.fillRect(rect, TRIM_FILL)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(rect)
        if selected and self._row_has_handles(index):
            p.setPen(QPen(TRIM_OUTLINE, 2.0))
            p.setBrush(QColor(255, 255, 255))
            # The middle of what the trim strip leaves uncovered.
            mid = r.top() + max(r.height() - self.covered_height(), TRIM_HANDLE_H) / 2
            for x in (rect.left(), rect.right()):
                p.drawRoundedRect(
                    QRectF(
                        x - TRIM_HANDLE_PX / 2,
                        mid - TRIM_HANDLE_H / 2,
                        TRIM_HANDLE_PX,
                        TRIM_HANDLE_H,
                    ),
                    2.0,
                    2.0,
                )
            p.setBrush(Qt.BrushStyle.NoBrush)
        if row.state == "suggested":
            text = trim_chip_text(row.first, row.last)
            fm = self.fontMetrics()
            w = fm.horizontalAdvance(text) + 12
            h = fm.height() + 2
            chip = QRectF(rect.center().x() - w / 2, r.top() + 4, w, h)
            p.fillRect(chip, TRIM_CHIP)
            p.setPen(QColor(255, 255, 255))
            p.drawText(chip, int(Qt.AlignmentFlag.AlignCenter), text)

    def _paint_spans(self, p: QPainter, r: QRect, t: ViewTransform, sx: float, sy: float) -> None:
        """A GPS line's runs of equal columns, each at its own metres; what lies
        between them is the hatch already laid down. Each span is flipped about
        its own target when the view is mirrored."""
        _, y, _, h = t.source_rect()
        for x0, x1, c0, c1 in t.paint_spans():
            target = QRectF(r.left() + x0, r.top(), x1 - x0, r.height())
            src = QRectF(c0 * sx, y * sy, (c1 - c0) * sx, h * sy)
            if t.mirrored:
                p.save()
                p.translate(target.left() + target.right(), 0)
                p.scale(-1, 1)
                p.drawImage(target, self._image, src)
                p.restore()
            else:
                p.drawImage(target, self._image, src)

    def readout_text(self) -> str:
        """What is under the pointer, in the axes' units; "" off the image, over
        blank ruler space or while there is no image to point at. While a range
        selection is being dragged it reads the selection's length instead."""
        t = self.transform
        if t is None or self._image is None:
            return ""
        if self._dragging and self._selection != (-1, -1):  # W5: the drag's own length,
            # which goes on reading while the pointer is off the image (no hover)
            a, b = self._selection
            m_a = self.metres_at_trace_units(a + 0.5)
            m_b = self.metres_at_trace_units(b + 0.5)
            if m_a is None or m_b is None:
                return f"{b - a + 1} traces selected (trace {a}\u2013{b})"
            return f"{abs(float(m_b) - float(m_a)):.2f} m selected (trace {a}\u2013{b})"
        if self._hover is None:
            return ""
        x, y = self._hover
        if not (0 <= x < t.width and 0 <= y < t.height):  # stale: the view has been resized
            return ""
        i = t.trace_at(x)
        if i is None:
            if t.axis is None:
                return ""
            lo, hi = t.axis.drawn()
            if not lo[0] <= t.walk_of_x(x) < hi[-1]:
                return ""  # blank ruler space past the line, not a gap in it
            m = self.metres_at_trace_units(t.trace_of_x(x))
            if m is None:
                return ""
            return f"{float(m):.2f} m along (gap)"
        m = self.metres_at_trace_units(i + 0.5)
        run = self.trimmed_run(i)
        if run is not None:
            a, b = run
            what = f"traces {a}\u2013{b}" if b > a else f"trace {a}"
            note = f"(trimmed: {what})"
            return note if m is None else f"{float(m):.2f} m along {note}"
        s = t.sample_index_at(y)
        if self._spectrum is not None:
            return self._spectrum_readout(m, i, s, t)
        time_ns = t.t0_ns + s * t.dt_ns
        suggested = any(
            row.state == "suggested" and row.first <= i <= row.last for row in self._trim_rows
        )
        parts = [f"trace {i}" if m is None else f"{float(m):.2f} m along (trace {i})"]
        shown: list[str] = []
        for unit in self._axis_units:
            if unit in shown:
                continue
            shown.append(unit)
            if unit == "ns":
                parts.append(f"{time_ns:.2f} ns")
            elif unit == "sample":
                parts.append(f"sample {s}")
            elif self._velocity is not None and time_ns >= 0:
                depth = float(self._velocity.depth_at(np.array(time_ns)))
                parts.append(f"{depth:.2f} m deep")
        return " \u00b7 ".join(parts) + (SUGGESTED_SUFFIX if suggested else "")

    def _spectrum_readout(self, m: Any, i: int, s: int, t: ViewTransform) -> str:
        """Trace, frequency (the bin's centre) and dB under the pointer; no dB for a cell
        with no spectrum."""
        freq = t.t0_ns + (s + 0.5) * t.dt_ns
        parts = [f"trace {i}" if m is None else f"{float(m):.2f} m along (trace {i})"]
        parts.append(f"{freq:.0f} MHz")
        db = self._spectrum
        assert db is not None
        if 0 <= s < db.shape[0] and 0 <= i < db.shape[1]:
            value = float(db[s, i])
            if value == -math.inf:
                parts.append("\u2212\u221e dB")
            elif math.isfinite(value):
                parts.append(f"{value:.0f} dB")
        return " \u00b7 ".join(parts)

    def _paint_readout(self, p: QPainter, r: QRect) -> None:
        text = self.readout_text()
        if not text:
            return
        p.setPen(AXIS_COLOUR)
        font = p.font()
        font.setPointSize(9)
        p.setFont(font)
        p.drawText(
            QRectF(r.left(), 0, r.width(), MARGIN_TOP),
            int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            text,
        )

    def leaveEvent(self, event: Any) -> None:  # noqa: N802
        try:
            self._hover = None
            self._hover_pick = None
            self.update()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not clear the read-out: {exc}", Qgis.MessageLevel.Warning)
        super().leaveEvent(event)

    def _paint_cursor(self, p: QPainter, r: QRect, t: ViewTransform) -> None:
        if self._cursor < 0:
            return
        x = r.left() + t.x_of_trace(self._cursor + 0.5)
        p.setPen(QPen(CURSOR_COLOUR, 1.5))
        p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))

    # Cheap cluster (M11 final review): `_slice_band_bounds`/`_paint_
    # slice_band` moved ahead of `_selection_bounds`/`_paint_selection` --
    # `paintEvent` calls them in exactly this order (slice band, then
    # selection, then picks), and reading order matching paint order is
    # worth keeping now that there are three layers to keep straight, not
    # one accidental reason to prefer either ordering over the other.
    def _slice_band_bounds(self, t: ViewTransform) -> tuple[float, float] | None:
        """Local (unoffset) y-bounds of the band, or None when there is
        none. Factored out the same way `_selection_bounds` is, and for
        the same reason: a plain pair a test can assert on without
        rendering a pixel.

        A one-level window has zero time extent -- it averages a single
        sample, and saying otherwise would overstate what was averaged --
        so the floor is applied HERE, in pixels, rather than by widening
        the window the readout reports. None in spectrum mode too: the band is a time.
        """
        if self._slice_band is None or self._spectrum is not None:
            return None
        y0 = t.y_of_time(self._slice_band[0])
        y1 = t.y_of_time(self._slice_band[1])
        if y1 - y0 < MIN_BAND_PX:
            centre = (y0 + y1) / 2.0
            y0, y1 = centre - MIN_BAND_PX / 2.0, centre + MIN_BAND_PX / 2.0
        return y0, y1

    def _paint_slice_band(self, p: QPainter, r: QRect, t: ViewTransform) -> None:
        bounds = self._slice_band_bounds(t)
        if bounds is None:
            return
        y0, y1 = r.top() + bounds[0], r.top() + bounds[1]
        p.fillRect(QRectF(r.left(), y0, r.width(), y1 - y0), SLICE_BAND_COLOUR)
        p.setPen(QPen(SLICE_BAND_EDGE, 1, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(r.left(), y0), QPointF(r.right(), y0))
        p.drawLine(QPointF(r.left(), y1), QPointF(r.right(), y1))

    def _cutoff_y(self, t: ViewTransform) -> float | None:
        """Local (unoffset) y of the cutoff line, or None when hidden (and always in
        spectrum mode, where it is a time on a frequency axis). Clamped into the record,
        so a cutoff past it (or a line carried over onto a shorter one) sits on the
        bottom edge rather than off the widget."""
        if self._cutoff_ns is None or self._spectrum is not None:
            return None
        return t.y_of_time(min(max(self._cutoff_ns, t.t0_ns), t.t_end))

    def _cutoff_text(self, t: ViewTransform) -> str:
        """The tag's text: the time cutoff's time (and depth), or a row
        handle's row, with its time while it is being dragged."""
        assert self._cutoff_ns is not None
        if self._cutoff_kind != "start":
            return cutoff_label(self._cutoff_ns, self._velocity)
        k = round((self._cutoff_ns - t.t0_ns) / t.dt_ns) if t.dt_ns else 0
        if self._cutoff_grab is not None:
            # `or 0.0`: float residue on the relabelled clock must not print -0.00.
            t_ns = round(self._cutoff_ns, 2) or 0.0
            return f"sample {k} \u00b7 {t_ns:.2f} ns"
        return f"Time zero \u00b7 sample {k}"

    def _cutoff_label_rect(self, r: QRect, t: ViewTransform) -> QRectF | None:
        """The label's tag, or None when the line is hidden. Sized to the
        text plus padding, right-aligned. Factored out the same way
        `_selection_bounds` is, and for the same reason: a plain rect a
        test can assert on without rendering a pixel."""
        y = self._cutoff_y(t)
        if self._cutoff_ns is None or y is None:
            return None
        text = self._cutoff_text(t)
        fm = self.fontMetrics()
        w = fm.horizontalAdvance(text) + 2 * CUTOFF_TAG_PAD_X
        h = fm.height() + 2 * CUTOFF_TAG_PAD_Y
        yy = r.top() + y
        # Above the line, unless that would put it above the image, where
        # the paint clip hides it: a line dragged up to keep one sample
        # sits within a tag's height of the top.
        top = yy - h - 2 if yy - h - 2 >= r.top() else yy + 2
        return QRectF(max(r.left(), r.right() + 1 - 3 - w), top, w, h)

    def _paint_band_lines(self, p: QPainter, r: QRect, t: ViewTransform) -> None:
        """The Bandpass edges, dashed across the image, each labelled at the right edge
        above its line (below it when that would leave the image)."""
        if not self._band_lines:
            return
        fm = self.fontMetrics()
        for freq, text in self._band_lines:
            yy = r.top() + t.y_of_time(freq)
            if not r.top() - 1 <= yy <= r.bottom() + 1:
                continue
            p.setPen(QPen(BAND_LINE_COLOUR, 2, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(r.left(), yy), QPointF(r.right(), yy))
            w = fm.horizontalAdvance(text) + 2 * CUTOFF_TAG_PAD_X
            h = fm.height() + 2 * CUTOFF_TAG_PAD_Y
            top = yy - h - 2 if yy - h - 2 >= r.top() else yy + 2
            tag = QRectF(max(r.left(), r.right() + 1 - 3 - w), top, w, h)
            p.fillRect(tag, BAND_LINE_COLOUR)
            p.setPen(QColor(255, 255, 255))
            p.drawText(tag, int(Qt.AlignmentFlag.AlignCenter), text)

    def _paint_cutoff(self, p: QPainter, r: QRect, t: ViewTransform) -> None:
        y = self._cutoff_y(t)
        tag = self._cutoff_label_rect(r, t)
        if y is None or tag is None or self._cutoff_ns is None:
            return
        yy = r.top() + y
        if self._cutoff_kind == "start":
            p.fillRect(QRectF(r.left(), r.top(), r.width(), max(0.0, yy - r.top())), CUTOFF_DIM)
        else:
            p.fillRect(QRectF(r.left(), yy, r.width(), r.bottom() + 1 - yy), CUTOFF_DIM)
        p.setPen(QPen(CUTOFF_COLOUR, 2))
        p.drawLine(QPointF(r.left(), yy), QPointF(r.right(), yy))
        # White on a magenta tag: magenta text straight onto the radargram
        # was hard to read.
        p.fillRect(tag, CUTOFF_COLOUR)
        p.setPen(QColor(255, 255, 255))
        p.drawText(
            tag,
            int(Qt.AlignmentFlag.AlignCenter),
            self._cutoff_text(t),
        )

    def _near_cutoff(self, x: float, y: float) -> bool:
        """True when a local point is inside the image and within the grab
        distance of the line. The image bound matters for the same reason
        as the pick gesture's: the handlers run for the axis margins too."""
        if self.transform is None:
            return False
        line = self._cutoff_y(self.transform)
        if line is None:
            return False
        inside = 0 <= x < self.transform.width and 0 <= y < self.transform.height
        return inside and abs(y - line) <= CUTOFF_GRAB_PX

    def _selection_bounds(self, t: ViewTransform) -> tuple[float, float] | None:
        """Local (unoffset by `r.left()`) x-bounds of the selection band, or
        `None` when there is no selection. `b + 1`, not `b`: the selection
        is inclusive of trace `b`, so its far edge (the right one, or the
        screen-left one when mirrored) is the *start* of the next trace -- factored out so
        this is a plain value comparable in a test without rendering a pixel."""
        a, b = self._selection
        if a < 0:
            return None
        x0, x1 = t.x_of_trace(a), t.x_of_trace(b + 1)
        return (min(x0, x1), max(x0, x1))

    def _paint_selection(self, p: QPainter, r: QRect, t: ViewTransform) -> None:
        bounds = self._selection_bounds(t)
        if bounds is None:
            return
        x0, x1 = r.left() + bounds[0], r.left() + bounds[1]
        p.fillRect(QRectF(x0, r.top(), x1 - x0, r.height()), SELECTION_COLOUR)
        p.setPen(QPen(SELECTION_EDGE, 1, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(x0, r.top()), QPointF(x0, r.bottom()))
        p.drawLine(QPointF(x1, r.top()), QPointF(x1, r.bottom()))

    def _pick_positions(self, t: ViewTransform) -> list[tuple[float, float]]:
        """Local (unoffset) (x, y) of each pick marker's centre. Factored
        out the same way `_selection_bounds` is, and for the same reason:
        a plain list of coordinates a test can assert on directly."""
        return _centres(t, self._picks)

    def _paint_picks(self, p: QPainter, r: QRect, t: ViewTransform) -> None:
        plain, lit = QPen(QColor(255, 255, 255), 1), QPen(CURSOR_COLOUR, 2)
        positions = self._pick_positions(t)
        for i, ((trace, _), (x, y)) in enumerate(zip(self._picks, positions, strict=True)):
            p.setPen(lit if i == self._hover_pick else plain)
            p.setBrush(TRIMMED_COLOUR if self.trimmed_run(trace) else PICK_COLOUR)
            xx, yy = r.left() + x, r.top() + y
            p.drawPolygon(QPointF(xx, yy), QPointF(xx - 5, yy - 9), QPointF(xx + 5, yy - 9))

    def pick_at(self, x: float, y: float) -> int | None:
        """The pick nearest the local point (`x`, `y`) within `PICK_GRAB_PX` of its point
        (the marker's tip), as an index into the list last given to `set_picks`, or None.
        Nearest in SCREEN space, as for the velocity discard: trace and ns scale apart.
        None on the spectrum, which draws no picks: a pick is a time (#34)."""
        if self.transform is None or self._spectrum is not None:
            return None
        t = self.transform
        nearest: tuple[float, int] | None = None
        for i, (px, py) in enumerate(self._pick_positions(t)):
            if not (0 <= px < t.width and 0 <= py <= t.height):
                continue  # clipped away by the paint: a pick nobody can see
            d = math.hypot(px - x, py - y)
            if d <= PICK_GRAB_PX and (nearest is None or d < nearest[0]):
                nearest = (d, i)
        return None if nearest is None else nearest[1]

    def hovered_pick(self) -> int | None:
        """The pick a right-click would delete now, outlined on the profile (#36)."""
        return self._hover_pick

    def _deletes_picks(self, modifiers: Any) -> bool:
        """Whether a right-click deletes a pick: in Pick mode, or with Shift held."""
        return self._pick_mode or bool(modifiers & Qt.KeyboardModifier.ShiftModifier)

    def _set_hover_pick(self, index: int | None) -> None:
        if index != self._hover_pick:
            self._hover_pick = index
            self.update()

    def velocity_box_rect(self) -> QRectF | None:
        """The box being dragged, in the view's local pixels (the same frame as
        the transform), or None when no box is being drawn."""
        return None if self._box_rect is None else QRectF(self._box_rect)

    def _cancel_velocity_box(self) -> None:
        self._box_press = None
        if self._box_rect is not None:
            self._box_rect = None
            self.update()

    def _paint_velocity_box(self, p: QPainter, r: QRect) -> None:
        if self._box_rect is None:
            return
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(SELECTION_EDGE, 1, Qt.PenStyle.DashLine))
        p.drawRect(self._box_rect.translated(r.left(), r.top()))

    def _velocity_positions(self, t: ViewTransform) -> list[tuple[float, float]]:
        """Local (x, y) of each working fit point, in list order, so an
        index into this list is the index `velocity_point_discarded` emits."""
        return _centres(t, self._velocity_points)

    def _paint_velocity_fit(self, p: QPainter, r: QRect, t: ViewTransform) -> None:
        faint = QColor(CURSOR_COLOUR)
        faint.setAlpha(90)
        lit = self._saved_velocity_highlight
        if lit is not None and not 0 <= lit < len(self._saved_velocity_curves):
            lit = None

        def _draw(curve: list[tuple[float, float]]) -> None:
            # One polyline, not a line per segment: a fit's samples crowd at
            # its bend (#278), and each drawLine would restart a dashed pen
            # on a dash, drawing the selected fit solid.
            p.drawPolyline(
                QPolygonF([QPointF(r.left() + x, r.top() + y) for x, y in _centres(t, curve)])
            )

        p.setPen(QPen(faint, 1))
        for i, saved in enumerate(self._saved_velocity_curves):
            if i != lit and len(saved) >= 2:
                _draw(saved)
        if len(self._velocity_curve) >= 2:
            p.setPen(QPen(CURSOR_COLOUR, 2))
            _draw(self._velocity_curve)
        # The lit fit last, over the working curve too, and in the selection
        # blue: select the fit just saved from the working points and the two
        # curves coincide, so a lit curve beneath it, or in its orange, would
        # not show at all.
        if lit is not None and len(self._saved_velocity_curves[lit]) >= 2:
            p.setPen(QPen(SELECTION_EDGE, 2, Qt.PenStyle.DashLine))
            _draw(self._saved_velocity_curves[lit])
        p.setPen(QPen(QColor(255, 255, 255), 1))
        # Only a saved fit's point on a trimmed trace is drawn: it is left out of the fit.
        for (trace, _), (x, y) in zip(
            self._saved_velocity_points, _centres(t, self._saved_velocity_points), strict=True
        ):
            if self.trimmed_run(trace) is None:
                continue
            p.setBrush(TRIMMED_COLOUR)
            p.drawEllipse(QPointF(r.left() + x, r.top() + y), 3.0, 3.0)
        p.setBrush(SELECTION_EDGE)
        for x, y in self._velocity_positions(t):
            p.drawEllipse(QPointF(r.left() + x, r.top() + y), 4.0, 4.0)

    def _paint_axes(self, p: QPainter, r: QRect, t: ViewTransform) -> None:
        p.setPen(AXIS_COLOUR)
        font = p.font()
        font.setPointSize(8)
        p.setFont(font)
        # left and right: each in the unit chosen for it
        left_unit, right_unit = self._axis_units
        p.drawLine(r.topLeft(), r.bottomLeft())
        for label, y in self._axis_ticks(left_unit, t):
            yy = r.top() + y
            p.drawLine(QPointF(r.left() - 4, yy), QPointF(r.left(), yy))
            p.drawText(
                QRectF(0, yy - 8, r.left() - 6, 16),
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                label,
            )
        p.drawText(
            QRectF(0, 0, r.left() - 6, CAPTION_ROW),
            int(Qt.AlignmentFlag.AlignRight),
            self._axis_caption("left"),
        )
        p.drawLine(r.topRight(), r.bottomRight())
        for label, y in self._axis_ticks(right_unit, t):
            yy = r.top() + y
            p.drawLine(QPointF(r.right(), yy), QPointF(r.right() + 4, yy))
            p.drawText(
                QRectF(r.right() + 6, yy - 8, MARGIN_RIGHT - 8, 16),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                label,
            )
        p.drawText(
            QRectF(r.right() + 6, 0, MARGIN_RIGHT - 8, CAPTION_ROW),
            int(Qt.AlignmentFlag.AlignLeft),
            self._axis_caption("right"),
        )
        # bottom: distance along the line, or trace index
        p.drawLine(r.bottomLeft(), r.bottomRight())
        for label, x in self._distance_ticks(t):
            xx = r.left() + x
            p.drawLine(QPointF(xx, r.bottom()), QPointF(xx, r.bottom() + 4))
            p.drawText(
                QRectF(xx - 30, r.bottom() + 6, 60, 14), int(Qt.AlignmentFlag.AlignHCenter), label
            )
        p.drawText(
            QRectF(r.left(), r.bottom() + 14, r.width(), 14),
            int(Qt.AlignmentFlag.AlignHCenter),
            self._distance_caption(),
        )

    def _axis_caption(self, side: str) -> str:
        """The caption above a vertical axis: its unit and the menu mark. In spectrum mode
        the unit is MHz, and the menu holds Back to time view."""
        if self._spectrum is not None:
            return "MHz \u25be"
        return f"{self._axis_units[0 if side == 'left' else 1]} \u25be"

    def _time_ticks(self, t: ViewTransform) -> list[tuple[str, float]]:
        """Left-axis (two-way time) tick labels and pixel y-positions.

        Factored out of `_paint_axes` alongside `_depth_ticks`/
        `_distance_ticks` so the value computation -- which tick values, at
        which y -- is unit-testable directly, the same way those two
        already were, rather than only provable by rendering pixels."""
        return [
            (f"{tick:g}", t.y_of_time(float(tick))) for tick in nice_ticks(t.time_lo, t.time_hi)
        ]

    def _axis_ticks(self, unit: str, t: ViewTransform) -> list[tuple[str, float]]:
        """Tick labels and pixel y-positions for a vertical axis in `unit`.
        Depth is blank without a velocity. In spectrum mode either side reads MHz,
        whose rows the transform holds as it holds time."""
        if self._spectrum is not None:
            return self._time_ticks(t)
        if unit == "sample":
            return self._sample_ticks(t)
        if unit == "m":
            return self._depth_ticks(t) if self._velocity is not None else []
        return self._time_ticks(t)

    def _sample_ticks(self, t: ViewTransform) -> list[tuple[str, float]]:
        """Whole sample numbers, each on its row's centre (row s spans
        t0 + s*dt to t0 + (s+1)*dt)."""
        s_lo = (t.time_lo - t.t0_ns) / t.dt_ns - 0.5
        s_hi = (t.time_hi - t.t0_ns) / t.dt_ns - 0.5
        return [
            (str(int(s)), t.y_of_time(t.t0_ns + (float(s) + 0.5) * t.dt_ns))
            for s in nice_ticks(s_lo, s_hi)
            if 0 <= s <= t.n_samples - 1
        ]

    def axis_strip_at(self, x: float, y: float) -> str | None:
        """ "left" or "right" for image-local (x, y) in the margin beside the
        image, where a press picks that axis's unit; else None."""
        t = self.transform
        if t is None or not (-MARGIN_TOP <= y < t.height):
            return None
        if x < 0:
            return "left"
        if x >= t.width:
            return "right"
        return None

    def _distance_unit_label(self) -> str:
        return "m" if self._distance is not None else "trace"

    def _distance_caption(self) -> str:
        if self._ruler is not None:
            return f"m along grid \u00b7 walked {self._direction_arrow()}"
        return f"{self._distance_unit_label()} along line {self._direction_arrow()}"

    def _direction_arrow(self) -> str:
        return "→" if self._direction == 1 else "←"

    def _depth_ticks(self, t: ViewTransform) -> list[tuple[str, float]]:
        assert self._velocity is not None
        # No depth above time 0 on the shown clock.
        lo = max(t.time_lo, 0.0)
        if not t.time_hi > lo:
            return []
        times = np.linspace(lo, t.time_hi, 512)
        depths = self._velocity.depth_at(times)
        out = []
        for d in nice_ticks(float(depths[0]), float(depths[-1])):
            time_ns = float(np.interp(d, depths, times))
            out.append((f"{d:g}", t.y_of_time(time_ns)))
        return out

    def depth_tick_labels(self) -> list[str]:
        if self.transform is None or self._velocity is None:
            return []
        return [label for label, _ in self._depth_ticks(self.transform)]

    def _distance_ticks(self, t: ViewTransform) -> list[tuple[str, float]]:
        lo, hi = t.trace_lo, t.trace_hi
        # C1b: n_traces == 0 is a legal, empty-axis ViewTransform (Task 13;
        # also defect (a)). `set_axes` already rejects a `distance_along`
        # whose length disagrees with `n_traces` (C1a), but a *correctly*
        # zero-length array for a zero-trace axis passes that check and
        # still reaches `np.interp` below with an empty `xp`, raising
        # `ValueError: array of sample points is empty`. Falling back to the
        # same trace-tick branch as "no distance set" is correct either way:
        # there is nothing to tick in metres along zero traces.
        if self._distance is None or t.n_traces == 0:
            return [(f"{tick:g}", t.x_of_trace(float(tick))) for tick in nice_ticks(lo, hi)]
        # One trace has no spacing to extrapolate metres from (`trace_to_metres`
        # reads two samples); the old interpolation gave no ticks either.
        if t.n_traces < 2:
            return []
        # The window's ends in metres, read off the extrapolating map so the
        # ticks run on across blank space; each tick sits on its column centre.
        m_lo, m_hi = (float(self.metres_at_trace_units(v)) for v in (lo, hi))
        return [
            (f"{tick:g}", t.x_of_trace(float(self.trace_units_at_metres(float(tick)))))
            for tick in nice_ticks(min(m_lo, m_hi), max(m_lo, m_hi))
        ]

    # ---- mouse ------------------------------------------------------------
    def _local(self, event: Any) -> tuple[float, float]:
        pos = event_pos(event)
        r = self.image_rect()
        return pos.x() - r.left(), pos.y() - r.top()

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802
        if self.transform is None:
            return
        try:
            self._handle_mouse_press(event)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring:
            # a Qt-invoked virtual method, guarded for the reason
            # mouseMoveEvent's own comment gives.
            _log(f"could not handle the mouse press: {exc}", Qgis.MessageLevel.Warning)

    def _abandon_stale_cutoff_grab(self) -> None:
        if self._cutoff_grab is not None:
            self._cutoff_ns = self._cutoff_grab
            self._cutoff_grab = None
            self.update()

    def _handle_mouse_press(self, event: Any) -> None:
        assert self.transform is not None  # only called from mousePressEvent's own guard
        x, y = self._local(event)
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pan_last = event_pos(event)
            return
        if self._navigate_only:
            return
        if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
            side = self.axis_strip_at(x, y)
            if side is not None:
                # A press on an axis picks its unit and nothing else: no
                # selection, pick, velocity gesture or cutoff grab starts.
                self.axis_menu_requested.emit(side, self.mapToGlobal(event_pos(event).toPoint()))
                return
        if event.button() == Qt.MouseButton.RightButton and self._deletes_picks(event.modifiers()):
            # Delete a pick (#36). Ahead of the velocity discard, which a held Shift
            # turns away from: Shift+right-click is about picks, hit or miss. Nothing
            # here touches a left gesture's state, so a right-click landing mid-drag
            # leaves that drag to finish (Plan 2's I4).
            inside = 0 <= x < self.transform.width and 0 <= y < self.transform.height
            index = self.pick_at(x, y) if inside else None
            if index is not None:
                self.pick_delete_requested.emit(index)
            return
        if event.button() == Qt.MouseButton.RightButton and self._velocity_mode:
            self._abandon_stale_cutoff_grab()
            # Nearest in SCREEN space: the points live in trace/ns, whose
            # scales differ, so only pixels say which one the user meant.
            nearest = None
            for i, (px, py) in enumerate(self._velocity_positions(self.transform)):
                d = math.hypot(px - x, py - y)
                if d <= VELOCITY_DISCARD_PX and (nearest is None or d < nearest[0]):
                    nearest = (d, i)
            if nearest is not None:
                self.velocity_point_discarded.emit(nearest[1])
            return
        if event.button() == Qt.MouseButton.LeftButton:
            # A grab still set here lost its release (focus stolen mid-
            # drag) and no button-less move has cleaned it up yet. Abandon
            # it before deciding what this press is, or its stale state
            # would follow the next gesture and emit from the wrong one.
            self._abandon_stale_cutoff_grab()
            self._cancel_velocity_box()
            self._cancel_trim_gestures()
            mods = event.modifiers()
            shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
            # Ctrl (Cmd on a Mac: Qt maps it to ControlModifier unless
            # AA_MacDontSwapCtrlAndMeta is set) without Shift is the velocity
            # shortcut: it beats Pick mode and a held Shift is what turns it
            # into the ordinary click, so Ctrl+Shift falls through below.
            ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
            ctrl_velocity = ctrl and not shift
            ctrl_shift = ctrl and shift
            if self._spectrum is not None and (
                shift or ctrl or self._pick_mode or self._velocity_mode
            ):
                # A pick or a fit point is a time: on the spectrum it records nothing.
                return
            if ctrl_velocity and not self._velocity_mode:
                # A press in an axis margin changes no mode.
                if not (0 <= x < self.transform.width and 0 <= y < self.transform.height):
                    return
                # The plugin answers synchronously (a direct connection on this
                # thread) by switching velocity mode on, or by declining.
                # Switching it on shows the velocity strip, which shrinks this
                # view and so re-fits the transform: carry the press through
                # data coordinates so it lands where it was clicked.
                trace_f = self.transform.trace_of_x(x)
                time_ns = self.transform.time_of_y(y)
                self.velocity_mode_requested.emit()
                if not self._velocity_mode or self.transform is None:
                    return
                x = self.transform.x_of_trace(trace_f)
                y = self.transform.y_of_time(time_ns)
            if (self._pick_mode or shift) and not ctrl_velocity and not ctrl_shift:
                # Only inside the radargram itself. This handler runs for
                # the whole widget, axis margins included, and
                # `time_of_y` does not clamp -- a shift click on the
                # depth-axis label reaches here with a negative local y
                # and would author a pick at a time before the record
                # starts. `add_pick` clamps such a time into the record,
                # which is precisely what makes the bad pick look
                # plausible once written. Hover already applies the same
                # bound (`_handle_mouse_move`'s `0 <= x < width`); this
                # is that rule for the other axis and the other gesture.
                if not (0 <= x < self.transform.width and 0 <= y < self.transform.height):
                    return
                trace = self.transform.trace_at(x)
                # Blank space on the ruler is inert, and so is a trimmed trace.
                if trace is not None and self.trimmed_run(trace) is None:
                    self.pick_requested.emit(trace, self.transform.time_of_y(y))
                return
            if self._velocity_mode and not ctrl_shift:
                # Same bounds guard as the pick branch above, for the same
                # reason: `time_of_y` does not clamp, so a click on the
                # axis margin would author a point before the record starts.
                if not (0 <= x < self.transform.width and 0 <= y < self.transform.height):
                    return
                # Nothing is emitted yet: a click is told from a drag on release.
                self._box_press = (x, y)
                self._box_rect = None
                return
            line = self._cutoff_y(self.transform)
            if line is not None and self._near_cutoff(x, y):
                # Not `_press`: its release would commit or clear a
                # selection, which a drag of this line must never do.
                self._cutoff_grab = self._cutoff_ns
                self._cutoff_press_y = y
                self._cutoff_offset = line - y
                return
            if self._trim_mode:
                # A selected outline's edge, then an outline, then clean profile: a drag
                # there marks traces to trim instead of setting the selection.
                if not (0 <= x < self.transform.width and 0 <= y < self.transform.height):
                    return
                edge = self._edge_at(x, y)
                if edge is not None:
                    self._start_edge_drag(edge[0], edge[1], x)
                    return
                index = self._trim_row_at(x)
                if index is not None:
                    self.trim_row_clicked.emit(index)
                    return
                self._trim_press = (x, y)
                self._trim_span = None
                return
            self._press = event_pos(event)
            self._dragging = False

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802
        if self.transform is None:
            return
        try:
            self._handle_mouse_move(event)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring:
            # mouseMoveEvent is a Qt-invoked virtual method, not an ordinary
            # Python call; an exception escaping it never reaches anything
            # outside PyQt's own exception hook, and the widget would look
            # like it silently stopped tracking the mouse (panned()/hover
            # both stop firing, with no visible error). Catching here keeps
            # self.transform at its last good value and the pointer state
            # usable instead.
            _log(f"could not update the view while dragging: {exc}", Qgis.MessageLevel.Warning)

    def _handle_mouse_move(self, event: Any) -> None:
        assert self.transform is not None  # only called from mouseMoveEvent's own guard
        pos = event_pos(event)
        x, y = self._local(event)
        inside = 0 <= x < self.transform.width and 0 <= y < self.transform.height
        before = self.readout_text()
        self._hover = (x, y) if inside else None
        if self.readout_text() != before:  # repaint just the strip that holds it
            self.update(QRect(0, 0, self.width(), MARGIN_TOP))
        if self._pan_last is not None:
            # I3: `_pan_last` was only ever cleared by a *middle-button*
            # mouseReleaseEvent. A middle-press followed by an unrelated
            # left-press/release (or any release path other than a middle
            # one) left it set, and this check ran before any button state
            # was consulted -- so the very next mouse move, with no button
            # held at all, was read as an in-progress pan and moved the
            # view. Measured: middle-press, left-press, left-release, one
            # button-less move -- panned 14.4 traces. Checking the event's
            # *actual current* buttons() here (rather than trusting
            # `_pan_last`'s own bookkeeping to have been cleared by every
            # path that should clear it) is authoritative regardless of
            # which release path got there, including one this file cannot
            # see coming (focus lost mid-drag, no release event at all).
            if not (event.buttons() & Qt.MouseButton.MiddleButton):
                self._pan_last = None
            else:
                d = pos - self._pan_last
                self._pan_last = pos
                self.transform = self.transform.panned(d.x(), d.y())
                self.view_changed.emit()
                self.update()
                return
        if self._box_press is not None:
            # Same lesson again: a release lost mid-drag leaves the press armed.
            if not (event.buttons() & Qt.MouseButton.LeftButton):
                self._cancel_velocity_box()
            else:
                self._drag_velocity_box(x, y)
                return
        if self._cutoff_grab is not None:
            # Same lesson as `_pan_last` above: trust the event's actual
            # buttons, not the bookkeeping. A release lost mid-drag (focus
            # change) would otherwise leave the line glued to the pointer.
            if not (event.buttons() & Qt.MouseButton.LeftButton):
                self._cutoff_ns = self._cutoff_grab
                self._cutoff_grab = None
                self.update()
            else:
                # The grab zone is +-CUTOFF_GRAB_PX, so most presses land off
                # the line's own pixel. Snapping the line to the pointer
                # moved it on the first move, and a press, a wobble and a
                # release where it began wrote an edit nobody made. So the
                # line holds its exact start value until the pointer has
                # travelled past the drag threshold, and from then on moves
                # by the pointer's travel, keeping the press-to-line offset.
                if abs(y - self._cutoff_press_y) <= DRAG_THRESHOLD_PX:
                    self._cutoff_ns = self._cutoff_grab
                else:
                    snap = (
                        self.transform.snap_row
                        if self._cutoff_kind == "start"
                        else self.transform.snap_cutoff
                    )
                    self._cutoff_ns = snap(self.transform.time_of_y(y + self._cutoff_offset))
                self.update()
                return
        if self._edge_drag is not None:
            # As above: a release lost mid-drag leaves the edge where it was.
            if not (event.buttons() & Qt.MouseButton.LeftButton):
                self._cancel_trim_gestures()
            else:
                self._drag_edge(x)
                return
        if self._trim_press is not None:
            if not (event.buttons() & Qt.MouseButton.LeftButton):
                self._cancel_trim_gestures()
            else:
                px = self._trim_press[0]
                if abs(x - px) > DRAG_THRESHOLD_PX:
                    span = self.transform.traces_between(px, x)
                    if span != self._trim_span:
                        self._trim_span = span
                        self.update()
                return
        if self._press is not None:
            if abs(pos.x() - self._press.x()) > DRAG_THRESHOLD_PX:
                self._dragging = True
                span = self.transform.traces_between(self._press.x() - self.image_rect().left(), x)
                if span is None:  # the drag has only crossed blank space
                    self.clear_selection()
                else:
                    self.set_selection(*span)
            return
        armed = inside and not self._navigate_only and self._deletes_picks(event.modifiers())
        self._set_hover_pick(self.pick_at(x, y) if armed else None)
        # Pick wins the press over the grab, so in pick mode the line must
        # not advertise a drag. Navigating only, nothing but the arrow.
        if self._navigate_only:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        elif self._near_cutoff(x, y) and not (self._pick_mode or self._velocity_mode):
            self.setCursor(Qt.CursorShape.SizeVerCursor)
        elif self._trim_mode and self._edge_at(x, y) is not None:
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        else:
            self.setCursor(
                Qt.CursorShape.CrossCursor
                if (self._pick_mode or self._velocity_mode)
                else Qt.CursorShape.ArrowCursor
            )
        if 0 <= x < self.transform.width:
            trace = self.transform.trace_at(x)
            if trace is not None:
                self.trace_hovered.emit(trace)

    def _drag_velocity_box(self, x: float, y: float) -> None:
        assert self.transform is not None and self._box_press is not None
        px, py = self._box_press
        reach = QApplication.startDragDistance()
        if self._box_rect is None and abs(x - px) <= reach and abs(y - py) <= reach:
            return  # a wobble: still a click
        w, h = float(self.transform.width), float(self.transform.height)
        x0, x1 = sorted((min(max(px, 0.0), w), min(max(x, 0.0), w)))
        y0, y1 = sorted((min(max(py, 0.0), h), min(max(y, 0.0), h)))
        self._box_rect = QRectF(x0, y0, x1 - x0, y1 - y0)
        self.update()

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802
        try:
            self._handle_mouse_release(event)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring:
            # a Qt-invoked virtual method, guarded for the reason
            # mouseMoveEvent's own comment gives.
            _log(f"could not handle the mouse release: {exc}", Qgis.MessageLevel.Warning)

    def _handle_mouse_release(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pan_last = None
            return
        # I4: this branch used to run for *any* released button, not just
        # the left one that starts a drag in mousePressEvent -- so a right
        # click landing anywhere while a left-drag was in progress (`_press`
        # still set from the left press) ended and committed that drag as
        # if it were the left button's own release. Measured: left-press at
        # x=100, drag to x=300, then press-and-release the *right* button --
        # `range_selected` fired `(28, 86)` from a button the user never
        # used to start the selection. Left is the only button
        # mousePressEvent ever arms `_press`/`_dragging` for, so it is the
        # only one release should act on here.
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._box_press is not None and self.transform is not None:
            px, py = self._box_press
            box = self._box_rect
            self._box_press = None
            self._box_rect = None
            self.update()
            t = self.transform
            if box is None:
                trace = t.trace_at(px)
                if trace is not None and self.trimmed_run(trace) is None:
                    self.velocity_point_requested.emit(trace, t.time_of_y(py))
            else:
                a, b = t.trace_index_at(box.left()), t.trace_index_at(box.right())
                self.velocity_box_drawn.emit(
                    min(a, b), max(a, b), t.time_of_y(box.top()), t.time_of_y(box.bottom())
                )
            return
        if self._cutoff_grab is not None:
            self._cutoff_grab = None
            if self._cutoff_ns is not None:
                self.cutoff_dragged.emit(self._cutoff_ns)
            return
        if self._edge_drag is not None:
            index, _, first, last = self._edge_drag[:4]
            self._edge_drag = None
            self.update()
            row = self._trim_rows[index]
            if (first, last) != (row.first, row.last):
                self.trim_edge_moved.emit(index, first, last)
            return
        if self._trim_press is not None:
            span = self._trim_span
            self._cancel_trim_gestures()
            if span is not None:
                self.trim_dragged.emit(*span)
            else:
                self.trim_row_clicked.emit(-1)  # a click on clean profile
            return
        if self._press is not None and self.transform is not None:
            was_dragging = self._dragging
            if self._dragging and self._selection != (-1, -1):
                a, b = self._selection
                self.range_selected.emit(a, b)
            elif self._dragging:
                # A drag that only crossed blank space counts as a click.
                self.clear_selection()
                self.selection_cleared.emit()
            elif not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
                # A plain click -- press and release with no drag in
                # between -- clears the selection. The conventional
                # gesture in a viewer like this one, and the author's own
                # walkthrough finding: nothing in the UI called
                # `SiteSession.clear_selection()`, so once a range was
                # dragged its band was permanent for the life of the
                # line. `range_selected` cannot express this itself:
                # `SiteSession.set_selection` clamps both ends into range
                # and can never produce the `(-1, -1)` cleared sentinel,
                # precisely so a caller cannot forge it by dragging off an
                # edge -- clearing gets its own signal instead.
                #
                # Finding 4 (M7 walkthrough re-review): Shift is pick
                # territory (`mousePressEvent`'s own `_pick_mode or shift`
                # guard), but that guard only ever looks at the modifier
                # at PRESS time -- a plain press (no modifier, so `_press`
                # got armed) followed by a release with Shift now held
                # used to fall straight into this branch and clear the
                # selection anyway. Checking the modifier here too keeps
                # the release path consistent with the press path: a
                # Shift held at the moment of release is declined the
                # same way a Shift held at the moment of press is, rather
                # than let releasing it a moment too late turn an
                # accidental modifier into data loss. No pick is fired
                # here either -- `mousePressEvent` already decided this
                # gesture was not a pick when it armed `_press`, and nothing
                # about the release should relitigate that.
                self.clear_selection()
                self.selection_cleared.emit()
            self._press = None
            self._dragging = False
            if was_dragging:  # the "... m selected" read-out must not outlive the drag
                self.update(QRect(0, 0, self.width(), MARGIN_TOP))

    def wheelEvent(self, event: Any) -> None:  # noqa: N802
        """The wheel zooms both ways about the pointer; with Ctrl held it
        zooms along the line only, with Shift held time only (both held:
        both ways)."""
        if self.transform is None:
            return
        try:
            x, y = self._local(event)
            mods = event.modifiers()
            ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
            shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
            delta = event.angleDelta()
            # Some systems (macOS, some Linux mice) turn Shift+wheel into a
            # sideways scroll, so with Shift a sideways-only delta counts.
            # Without it a sideways scroll (a trackpad swipe) still does nothing.
            notch = delta.y() or (delta.x() if shift else 0)
            steps = notch / 120.0
            if steps:
                self.zoom_at(1.25**steps, x, y, across=ctrl or not shift, down=shift or not ctrl)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring:
            # wheelEvent is a Qt-invoked virtual method; an uncaught
            # exception here never reaches anything outside PyQt's own
            # exception hook, and the widget would silently stop responding
            # to the wheel from then on. An extreme angleDelta (a fast
            # trackpad fling, or a synthetic event) can raise here two
            # different ways before ViewTransform's own ValueError guard is
            # even reached: `1.25 ** steps` overflows (OverflowError) for a
            # huge positive delta, or underflows to exactly 0.0 for a huge
            # negative one, which then divides a span by zero
            # (ZeroDivisionError) inside zoomed() -- both verified directly.
            # `except Exception`, not just `ValueError`, is why.
            _log(f"could not zoom: {exc}", Qgis.MessageLevel.Warning)
