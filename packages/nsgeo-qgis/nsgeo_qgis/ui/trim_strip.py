"""The trim strip (#241): the stretches of the open line to trim, over the profile.

It floats over the bottom of the profile view (`ProfileView.set_bottom_overlay`) with its own
background, so showing it never resizes the view; it and the velocity strip are never shown
together. One row per
stretch: a swatch, its state and kind, its traces, the reason, and Trim and Not filler for a
suggestion or Undo for a decision. Not filler is the user's word for a kept row (`kept` and
`keep` in the code and the saved file). The header counts the suggestions still to decide.

The strip only shows and asks: every edit goes through the dock to the session, and the dock
gives the strip its rows again. A row is named by its index in the rows last given.

Signal/slot hazard: an exception in a Qt-invoked override never reaches the caller (see
`nsgeo_qgis.ui.profile_view`), so the overrides that do real work guard their bodies.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from qgis.PyQt.QtCore import QCoreApplication, QPointF, QRectF, Qt, pyqtSignal
from qgis.PyQt.QtGui import QBrush, QColor, QPainter, QPen, QPixmap, QWheelEvent
from qgis.PyQt.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from nsgeo_qgis.log import log as _log
from nsgeo_qgis.qtcompat import event_pos
from nsgeo_qgis.ui.profile_view import NO_DATA_HATCH, TRIM_OUTLINE

TITLE_TEXT = "Traces to trim on this line"
FOOT_TEXT = (
    "Drag across the profile to mark traces of your own. Drag an outline's edge to move it; "
    "it snaps to whole traces."
)
ALL_DECIDED = "all decided"
STATE_NAMES = {
    "suggested": "Suggested",
    "trimmed": "Trimmed",
    "kept": "Not filler",
    "carry": "Carry",
    "real_carry": "Real carry",
    "not_carry": "Not a carry",
}
#: The states of a GPS carry row: listed in the strip. A selected one is outlined on the
#: profile, but the outline is inert: no handles, not a click target, never dragged.
CARRY_STATES = ("carry", "real_carry", "not_carry")
TRIM_BUTTON = "Trim"
KEEP_BUTTON = "Not filler"
REAL_CARRY_BUTTON = "Real carry"
NOT_A_CARRY_BUTTON = "Not a carry"
UNDO_BUTTON = "Undo"
#: A carry row's reason: the GPS distance across it and the wheel's for the same steps.
CARRY_REASON = "GPS {gps:.2f} m, wheel {wheel:.2f} m"
BUTTON_TIPS = {
    TRIM_BUTTON: "Trim these traces: leave them out of everything",
    KEEP_BUTTON: "These traces are real data: keep them and stop suggesting them",
    REAL_CARRY_BUTTON: "The cart was carried here: keep the gap and stop asking",
    NOT_A_CARRY_BUTTON: (
        "The cart was not carried here: place these traces by the GPS, with no gap"
    ),
}
KIND_NAMES = {"spin": "Spin filler", "yours": "Yours", "gps": "GPS"}
SWATCH_PX = 14
#: Rows shown before the list scrolls.
VISIBLE_ROWS = 4
SELECTED_STYLE = "#trimRow { background: rgba(48, 140, 198, 50); }"


@dataclass(frozen=True)
class StripRow:
    """One stretch: inclusive original trace numbers, its state (`suggested`, `trimmed`,
    `kept`, or for a GPS carry `carry`, `real_carry` or `not_carry`), its kind (`spin`,
    `yours` or `gps`) and why it was suggested."""

    first: int
    last: int
    state: str
    kind: str
    reason: str = ""

    @property
    def title(self) -> str:
        return f"{STATE_NAMES[self.state]} · {KIND_NAMES.get(self.kind, self.kind)}"

    @property
    def range_text(self) -> str:
        if self.last > self.first:
            return f"traces {self.first}–{self.last}"
        return f"trace {self.first}"


def count_text(rows: Sequence[StripRow], computed: bool) -> str:
    """`{n} to check` while suggestions or carry rows are undecided, else `all decided`;
    empty while the line's suggestions are still being worked out and nothing else is
    listed."""
    n = sum(row.state in ("suggested", "carry") for row in rows)
    if n:
        return f"{n} to check"
    return ALL_DECIDED if computed else ""


def swatch(state: str) -> QPixmap:
    """Dashed orange for a suggestion, the profile's hatch for a trim or a carry, white for a
    kept row or a rejected carry."""
    pixmap = QPixmap(SWATCH_PX, SWATCH_PX)
    pixmap.fill(QColor(0, 0, 0, 0))
    p = QPainter(pixmap)
    try:
        rect = QRectF(1, 1, SWATCH_PX - 2, SWATCH_PX - 2)
        if state == "suggested":
            p.setPen(QPen(TRIM_OUTLINE, 2.0, Qt.PenStyle.DashLine))
            p.drawRect(rect)
        elif state in ("trimmed", "carry", "real_carry"):
            p.fillRect(rect, QColor(221, 221, 221))
            p.fillRect(rect, QBrush(NO_DATA_HATCH.darker(140), Qt.BrushStyle.BDiagPattern))
            p.setPen(QPen(QColor(136, 136, 136), 1.0))
            p.drawRect(rect)
        else:
            p.fillRect(rect, QColor(255, 255, 255))
            p.setPen(QPen(QColor(187, 187, 187), 1.0))
            p.drawRect(rect)
    finally:
        p.end()
    return pixmap


class TrimStripRow(QFrame):
    """One row. A press anywhere on it but its buttons selects it."""

    def __init__(self, row: StripRow, on_press: Callable[[], None], parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("trimRow")
        self.row = row
        self._on_press = on_press
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 2, 6, 2)
        self.swatch = QLabel()
        self.swatch.setPixmap(swatch(row.state))
        self.state_label = QLabel(row.title)
        self.state_label.setMinimumWidth(150)
        self.range_label = QLabel(row.range_text)
        self.range_label.setMinimumWidth(100)
        self.reason_label = QLabel(row.reason)
        self.reason_label.setToolTip(row.reason)
        self.reason_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.swatch)
        layout.addWidget(self.state_label)
        layout.addWidget(self.range_label)
        layout.addWidget(self.reason_label, 1)
        names = {
            "suggested": (TRIM_BUTTON, KEEP_BUTTON),
            "carry": (REAL_CARRY_BUTTON, NOT_A_CARRY_BUTTON),
        }.get(row.state, (UNDO_BUTTON,))
        self._buttons = [QPushButton(name, self) for name in names]
        for button in self._buttons:
            button.setToolTip(BUTTON_TIPS.get(button.text(), ""))
            layout.addWidget(button)

    def buttons(self) -> list[QPushButton]:
        return list(self._buttons)

    def button(self, text: str) -> QPushButton:
        (found,) = [b for b in self._buttons if b.text() == text]
        return found

    def set_selected(self, flag: bool) -> None:
        self.setStyleSheet(SELECTED_STYLE if flag else "")

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802
        try:
            if event.button() == Qt.MouseButton.LeftButton:
                self._on_press()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not select the trim row: {exc}")
        super().mousePressEvent(event)


class TrimStrip(QWidget):
    """Title and count, the rows, and the foot text."""

    trim_row_selected = pyqtSignal(int)
    trim_requested = pyqtSignal(int)
    keep_requested = pyqtSignal(int)
    undo_requested = pyqtSignal(int)
    not_a_carry_requested = pyqtSignal(int)
    real_carry_requested = pyqtSignal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # It floats over the radargram: its own background keeps the rows readable. A left
        # or right press on it stays here (see the mouse handlers below); the wheel and the
        # middle button go on to the profile, so zoom and pan work over the strip.
        self.setAutoFillBackground(True)
        self._rows: list[TrimStripRow] = []
        #: The list's height for all its rows (up to `VISIBLE_ROWS`), and for one.
        self._list_wanted = 0
        self._list_least = 0
        self._selected: int | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 2, 0, 0)
        outer.setSpacing(0)
        frame = QFrame(self)
        frame.setFrameShape(QFrame.Shape.StyledPanel)
        self._frame = frame
        box = QVBoxLayout(frame)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(6, 3, 6, 3)
        self.title_label = QLabel(TITLE_TEXT)
        font = self.title_label.font()
        font.setBold(True)
        self.title_label.setFont(font)
        self.count_label = QLabel("")
        head.addWidget(self.title_label, 1)
        head.addWidget(self.count_label)
        box.addLayout(head)
        self._scroll = QScrollArea(frame)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._list = QWidget()
        self._list_layout = QVBoxLayout(self._list)
        self._list_layout.setContentsMargins(0, 0, 0, 0)
        self._list_layout.setSpacing(0)
        self._list_layout.addStretch(1)
        self._scroll.setWidget(self._list)
        box.addWidget(self._scroll)
        self.foot_label = QLabel(FOOT_TEXT)
        self.foot_label.setWordWrap(True)
        self.foot_label.setContentsMargins(6, 3, 6, 3)
        box.addWidget(self.foot_label)
        outer.addWidget(frame)

    @property
    def selected(self) -> int | None:
        return self._selected

    def rows(self) -> list[TrimStripRow]:
        return list(self._rows)

    def set_rows(self, rows: Sequence[StripRow], selected: int | None, count: str) -> None:
        """Show `rows` (the dock's order), `selected` (an index into them, or None) and the
        header's count. Unchanged rows are kept as they are."""
        if selected is not None and not 0 <= selected < len(rows):
            selected = None
        self.count_label.setText(count)
        if [w.row for w in self._rows] != list(rows):
            for widget in self._rows:
                self._list_layout.removeWidget(widget)
                widget.hide()
                widget.deleteLater()  # a button of it may be mid-click
            self._rows = []
            for index, row in enumerate(rows):
                widget = TrimStripRow(
                    row, lambda i=index: self.trim_row_selected.emit(i), self._list
                )
                for button in widget.buttons():
                    signal = {
                        TRIM_BUTTON: self.trim_requested,
                        KEEP_BUTTON: self.keep_requested,
                        REAL_CARRY_BUTTON: self.real_carry_requested,
                        NOT_A_CARRY_BUTTON: self.not_a_carry_requested,
                        UNDO_BUTTON: self.undo_requested,
                    }[button.text()]
                    button.clicked.connect(lambda _=False, i=index, s=signal: s.emit(i))
                self._list_layout.insertWidget(index, widget)
                # Shown now, not on the queued show a layout gives a new child: a row still
                # hidden takes no room, so the list could not be scrolled to it yet.
                widget.show()
                self._rows.append(widget)
            self._fit_height()
        self._selected = selected
        for index, widget in enumerate(self._rows):
            widget.set_selected(index == selected)
        self._reveal_selected()

    def _reveal_selected(self) -> None:
        """Scroll the list so the selected row shows. The layouts are brought up to date
        first: rows just rebuilt, or a list the view has just shrunk to its cap, have not been
        laid out yet, and scrolling to their old places would leave the row out of sight."""
        selected = self._selected
        if selected is None or not 0 <= selected < len(self._rows):
            return
        for layout in (self.layout(), self._frame.layout(), self._list_layout):
            if layout is not None:
                layout.activate()
        self._scroll.ensureWidgetVisible(self._rows[selected])

    def _fit_height(self) -> None:
        """Room for the rows, up to `VISIBLE_ROWS` of them; the list scrolls past that."""
        if not self._rows:
            self._list_wanted = self._list_least = 0
        else:
            each = max(w.sizeHint().height() for w in self._rows)
            self._list_wanted = each * min(len(self._rows), VISIBLE_ROWS) + 2
            self._list_least = each + 2
        self._set_list_height(self._list_wanted)

    def _set_list_height(self, h: int) -> None:
        if self._scroll.maximumHeight() == h:
            return  # unchanged: no layout pass, so placing the strip cannot loop
        self._scroll.setFixedHeight(h)
        # The strip is in no layout (it floats over the profile), so its height for a width
        # must be right at once for the view to place it: refresh the frame's now, not on a
        # later layout pass.
        self._frame.updateGeometry()
        # A list shrunk to the view's cap can hide the selected row.
        self._reveal_selected()

    def height_for(self, width: int, cap: int) -> int:
        """The strip's height at `width`, at most `cap`: the word-wrapped foot in full, and
        the rows; when they do not all fit, the list shrinks (to one row at the least) and
        scrolls."""
        current = self._scroll.maximumHeight()
        hfw = self.heightForWidth(width) if self.hasHeightForWidth() else -1
        natural = hfw if hfw > 0 else self.sizeHint().height()
        others = natural - current
        wanted = self._list_wanted
        if others + wanted > cap:
            wanted = max(min(self._list_wanted, self._list_least), cap - others)
        self._set_list_height(wanted)
        return min(others + wanted, cap)

    def wheelEvent(self, event: Any) -> None:  # noqa: N802
        """A wheel no child used (the list has nothing to scroll) zooms the profile under
        the pointer, as it would without the strip. Handed on explicitly, at the view's
        position, rather than left to Qt's propagation, which skips a synthetic event."""
        try:
            view = self.parentWidget()
            if view is None:
                event.ignore()
                return
            pos = QPointF(self.mapTo(view, event_pos(event).toPoint()))
            handed = QWheelEvent(
                pos,
                QPointF(view.mapToGlobal(pos.toPoint())),
                event.pixelDelta(),
                event.angleDelta(),
                event.buttons(),
                event.modifiers(),
                event.phase(),
                event.inverted(),
            )
            QCoreApplication.sendEvent(view, handed)
            event.setAccepted(handed.isAccepted())
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not pass the wheel to the profile: {exc}")

    # A left or right press, a drag or a release on the strip is the strip's: passed on, a
    # click on a row would reach the profile and deselect it. The middle button pans the
    # profile, so it carries on to the view.
    def _keep_unless_middle(self, event: Any) -> None:
        if (event.button() | event.buttons()) & Qt.MouseButton.MiddleButton:
            event.ignore()
        else:
            event.accept()

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802
        self._keep_unless_middle(event)

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802
        self._keep_unless_middle(event)

    def mouseDoubleClickEvent(self, event: Any) -> None:  # noqa: N802
        self._keep_unless_middle(event)

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802
        self._keep_unless_middle(event)
