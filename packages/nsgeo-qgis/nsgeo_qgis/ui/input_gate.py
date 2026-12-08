"""Blocking QGIS around a modeless dialog, except for chosen widgets (#185).

A velocity dialog used to be opened with `exec()`, whose application-modal
loop blocks every other window. While one is open the Profile panel must
still pan and zoom, and Qt drops all input to a window a modal dialog blocks,
so the dialog is shown modeless instead (see plugin.py's modal-dialog note)
and `InputGate` blocks the rest. Installed on the application, it drops the
input events, shortcuts and typed text included, of every widget outside the
dialog, except pointer events (buttons, moves, the wheel, and the pointer
coming and going; no keys) on the `pointer` widgets and their children. A
blocked widget does not see the pointer come or go either, as under `exec()`:
the map clears its hover preview when the pointer leaves it, which would drop
the line a review shows. The main window cannot be closed either. A blocked
press, key or close brings the dialog to the front, as a modal dialog's does.

While a real modal (a message box run with `exec()`) or a popup is up, the
gate lets everything through: Qt then blocks by itself, and the gate must not
stand between that window and its buttons, wherever it is parented.

The gate is a child of its dialog, so it goes with it; Qt removes the event
filter of a deleted object.
"""

from __future__ import annotations

from collections.abc import Sequence

from qgis.core import Qgis
from qgis.PyQt.QtCore import QEvent, QObject
from qgis.PyQt.QtGui import QWindow
from qgis.PyQt.QtWidgets import QApplication, QWidget

from nsgeo_qgis.log import log as _log

_T = QEvent.Type
# What the `pointer` widgets take: the buttons, the moves, the wheel, and the
# pointer coming and going.
_POINTER = frozenset(
    {
        _T.MouseButtonPress,
        _T.MouseButtonRelease,
        _T.MouseButtonDblClick,
        _T.MouseMove,
        _T.Wheel,
        _T.Enter,
        _T.Leave,
        _T.HoverEnter,
        _T.HoverMove,
        _T.HoverLeave,
    }
)
# Every input event the gate holds back from a widget outside the dialog.
_INPUT = _POINTER | frozenset(
    {
        _T.KeyPress,
        _T.KeyRelease,
        _T.InputMethod,
        _T.Shortcut,
        _T.ContextMenu,
        _T.DragEnter,
        _T.DragMove,
        _T.Drop,
        _T.TouchBegin,
        _T.TouchUpdate,
        _T.TouchEnd,
        _T.TabletPress,
        _T.TabletMove,
        _T.TabletRelease,
        _T.NativeGesture,
        _T.Gesture,
    }
)


def _within(widget: QWidget | None, root: QWidget) -> bool:
    """True when `widget` is `root` or under it, across windows (a popup or a
    message box parented to `root` counts)."""
    while widget is not None:
        if widget is root:
            return True
        widget = widget.parentWidget()
    return False


def _widget_of(obj: QObject) -> QWidget | None:
    """`obj` when it is a widget, else its nearest widget ancestor (an action's
    or a shortcut's owner); None when it has none."""
    while obj is not None:
        if isinstance(obj, QWidget):
            return obj
        obj = obj.parent()
    return None


class InputGate(QObject):
    """Blocks input to everything but `dialog`, and to `pointer` but its
    pointer events, from `install` to `remove`; `window` cannot be closed."""

    def __init__(self, dialog: QWidget, pointer: Sequence[QWidget], window: QWidget | None) -> None:
        super().__init__(dialog)
        self._dialog = dialog
        self._pointer = list(pointer)
        self._window = window
        self._installed = False
        self._failed = False

    def install(self) -> None:
        if not self._installed:
            QApplication.instance().installEventFilter(self)
            self._installed = True

    def remove(self) -> None:
        if self._installed:
            QApplication.instance().removeEventFilter(self)
            self._installed = False

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        try:
            return self._blocks(obj, event)
        except Exception as exc:  # noqa: BLE001 -- runs for every event: never raise into Qt
            if not self._failed:  # once: this runs for every event in QGIS
                self._failed = True
                _log(f"could not filter an event: {exc}", Qgis.MessageLevel.Warning)
            return False

    def _blocks(self, obj: QObject, event: QEvent) -> bool:
        kind = event.type()
        if kind == _T.Close:
            if self._window is None or obj is not self._window:
                return False
            event.ignore()  # a close event left accepted closes the window
            self._to_front()
            return True
        if kind not in _INPUT or isinstance(obj, QWindow):
            # A window hands its input on to its widgets, which are filtered.
            return False
        if QApplication.activeModalWidget() is not None or QApplication.activePopupWidget():
            return False
        widget = _widget_of(obj)
        if widget is not None:
            if _within(widget, self._dialog):
                return False
            if kind in _POINTER and any(_within(widget, w) for w in self._pointer):
                return False
        if kind in (_T.MouseButtonPress, _T.KeyPress):
            self._to_front()
        return True

    def _to_front(self) -> None:
        self._dialog.raise_()
        self._dialog.activateWindow()
