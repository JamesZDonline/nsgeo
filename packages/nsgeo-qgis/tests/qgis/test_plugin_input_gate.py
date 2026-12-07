"""`InputGate` (#185): while a velocity dialog is open, QGIS stays blocked as a
modal dialog would block it, except for the dialog itself and the few widgets
that may take the pointer (the Profile panel's view and its zoom buttons)."""

from __future__ import annotations

import pytest
from nsgeo_qgis.ui.input_gate import InputGate
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QPoint, QPointF, Qt
from qgis.PyQt.QtGui import QKeySequence, QShortcutEvent, QWheelEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import (
    QAction,
    QApplication,
    QDialog,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class _Wheeled(QWidget):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.wheels = 0

    def wheelEvent(self, event):  # noqa: N802
        self.wheels += 1
        event.accept()


class _Scene:
    def __init__(self) -> None:
        self.main = QMainWindow()
        body = QWidget()
        layout = QVBoxLayout(body)
        self.other = QPushButton("other")
        self.pointer = QPushButton("pointer")
        self.wheeled = _Wheeled(body)
        for w in (self.other, self.pointer, self.wheeled):
            layout.addWidget(w)
        self.main.setCentralWidget(body)
        self.action = QAction("act", self.main)
        self.main.addAction(self.action)
        self.dialog = QDialog(self.main)
        self.in_dialog = QPushButton("in dialog", self.dialog)
        self.main.show()
        self.dialog.show()
        self.clicks: list[str] = []
        for name in ("other", "pointer", "in_dialog"):
            getattr(self, name).clicked.connect(lambda *_, n=name: self.clicks.append(n))
        self.triggered: list[bool] = []
        self.action.triggered.connect(lambda *_: self.triggered.append(True))
        self.gate = InputGate(self.dialog, [self.pointer, self.wheeled], self.main)

    def close(self) -> None:
        if not sip.isdeleted(self.gate):
            self.gate.remove()
        self.main.deleteLater()


@pytest.fixture
def scene():
    s = _Scene()
    try:
        yield s
    finally:
        s.close()


def _wheel(widget):
    centre = QPointF(widget.width() / 2, widget.height() / 2)
    ev = QWheelEvent(
        centre,
        centre,
        QPoint(0, 0),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(widget, ev)


def test_with_the_gate_up_only_the_dialog_and_the_pointer_widgets_are_clicked(scene):
    scene.gate.install()

    for w in (scene.other, scene.pointer, scene.in_dialog):
        QTest.mouseClick(w, Qt.MouseButton.LeftButton)

    assert scene.clicks == ["pointer", "in_dialog"]


def test_the_pointer_widgets_take_the_wheel_but_no_key(scene):
    scene.gate.install()

    _wheel(scene.wheeled)
    QTest.keyClick(scene.pointer, Qt.Key.Key_Space)
    QTest.keyClick(scene.other, Qt.Key.Key_Space)
    QTest.keyClick(scene.in_dialog, Qt.Key.Key_Space)

    assert scene.wheeled.wheels == 1
    assert scene.clicks == ["in_dialog"]


def test_a_shortcut_outside_the_dialog_does_nothing(scene):
    scene.gate.install()

    QApplication.sendEvent(scene.action, QShortcutEvent(QKeySequence("Ctrl+K"), 0))

    assert scene.triggered == []


def test_the_main_window_cannot_be_closed_while_the_gate_is_up(scene):
    scene.gate.install()

    assert not scene.main.close()
    assert scene.main.isVisible()


def test_a_real_modal_on_top_takes_over(scene):
    # A message box the dialog (or anything else) opens with exec() blocks
    # by itself; the gate then lets everything through, so it never stands
    # between that box and its buttons, wherever it is parented.
    box = QDialog(scene.main)
    box.setWindowModality(Qt.WindowModality.ApplicationModal)
    box.show()
    scene.gate.install()
    try:
        QTest.mouseClick(scene.other, Qt.MouseButton.LeftButton)
    finally:
        box.hide()
        box.deleteLater()

    assert scene.clicks == ["other"]


def test_removing_the_gate_gives_everything_back(scene):
    scene.gate.install()
    scene.gate.remove()

    QTest.mouseClick(scene.other, Qt.MouseButton.LeftButton)
    QTest.keyClick(scene.other, Qt.Key.Key_Space)
    QApplication.sendEvent(scene.action, QShortcutEvent(QKeySequence("Ctrl+K"), 0))

    assert scene.clicks == ["other", "other"]
    assert scene.triggered == [True]


def test_the_gate_goes_with_its_dialog(scene):
    scene.gate.install()

    sip.delete(scene.dialog)  # and the gate, its child, with it
    QTest.mouseClick(scene.other, Qt.MouseButton.LeftButton)

    assert scene.clicks == ["other"]
