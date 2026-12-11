"""ValueBox: a box that is the selected lines' value (#299, spec §4.4)."""

from __future__ import annotations

import pytest
from nsgeo_qgis.edit_lines_panel import parse_number
from nsgeo_qgis.ui.value_box import ValueBox
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QDialog, QDialogButtonBox, QVBoxLayout


@pytest.fixture
def parts(qgis_app):
    dialog = QDialog()
    layout = QVBoxLayout(dialog)
    box = ValueBox(parse_number, 4)
    layout.addWidget(box)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
    buttons.accepted.connect(dialog.accept)
    layout.addWidget(buttons)
    committed: list[float] = []
    refused: list[str] = []
    box.committed.connect(committed.append)
    box.refused.connect(refused.append)
    dialog.show()
    box.setFocus()
    yield dialog, box, committed, refused
    dialog.hide()
    dialog.deleteLater()


def test_show_values_shows_one_value_or_a_range(parts):
    _, box, _, _ = parts
    box.show_values([1.031, 1.031])
    assert box.text() == "1.0310"
    box.show_values([1.0, 1.034])
    assert box.text() == ""
    assert box.placeholderText() == "1.0000 – 1.0340 (mixed)"


def test_enter_commits_and_does_not_reach_the_default_button(parts):
    dialog, box, committed, _ = parts
    box.show_values([1.0])
    box.selectAll()
    QTest.keyClicks(box, "0.2")
    assert box.typed()
    QTest.keyClick(box, Qt.Key.Key_Return)
    assert committed == [0.2]
    assert dialog.isVisible()
    assert dialog.result() != QDialog.DialogCode.Accepted
    assert not box.typed()


def test_keypad_enter_commits_too(parts):
    dialog, box, committed, _ = parts
    QTest.keyClicks(box, "0.4")
    QTest.keyClick(box, Qt.Key.Key_Enter)
    assert committed == [0.4]
    assert dialog.isVisible()


def test_escape_with_typed_text_restores_the_box_and_keeps_the_dialog(parts):
    dialog, box, committed, _ = parts
    box.show_values([0.5])
    box.selectAll()
    QTest.keyClicks(box, "9")
    QTest.keyClick(box, Qt.Key.Key_Escape)
    assert box.text() == "0.5000"
    assert not box.typed()
    assert dialog.isVisible()
    assert committed == []


def test_escape_without_typed_text_reaches_the_dialog(parts):
    dialog, box, _, _ = parts
    box.show_values([0.5])
    QTest.keyClick(box, Qt.Key.Key_Escape)
    assert dialog.result() == QDialog.DialogCode.Rejected
    assert not dialog.isVisible()


def test_bad_text_is_refused_and_the_box_restored(parts):
    _, box, committed, refused = parts
    box.show_values([0.5])
    box.selectAll()
    QTest.keyClicks(box, "abc")
    box.commit()
    assert refused == ["'abc' is not a number; unchanged"]
    assert committed == []
    assert box.text() == "0.5000"
    assert not box.typed()


def test_nothing_typed_commits_nothing(parts):
    _, box, committed, refused = parts
    box.show_values([0.5])
    box.commit()
    assert committed == [] and refused == []


def test_leaving_the_box_commits(parts):
    _, box, committed, _ = parts
    QTest.keyClicks(box, "0.7")
    box.editingFinished.emit()
    assert committed == [0.7]
    box.editingFinished.emit()
    assert committed == [0.7]  # a second finish with nothing typed is not a commit
