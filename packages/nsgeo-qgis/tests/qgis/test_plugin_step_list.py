"""The helpers the line page and the mag page of the Processing panel share (#306 item 6)."""

from __future__ import annotations

from nsgeo.processing import StepRefused
from nsgeo_qgis.ui.step_list import (
    REFUSAL_COLOUR,
    confirm_overwrite,
    mark_row,
    move_selected,
    refusal_note,
)
from qgis.PyQt.QtWidgets import QListWidget, QListWidgetItem, QMessageBox, QWidget

TEMPLATE = "{title} (step {n}) can't run here: {reason} Fix it."


def test_refusal_note_ends_the_reason_with_one_full_stop():
    assert refusal_note(TEMPLATE, StepRefused("too wide", 2, "Despike")) == (
        "Despike (step 3) can't run here: too wide. Fix it."
    )
    assert refusal_note(TEMPLATE, StepRefused("too wide.", 0, "Despike")) == (
        "Despike (step 1) can't run here: too wide. Fix it."
    )


def test_mark_row_marks_only_the_refused_row(qgis_app):
    item = QListWidgetItem("old")
    mark_row(item, "Despike · 2 readings replaced", "mag_despike", True, "the note")
    assert item.text() == "⛔ Despike · 2 readings replaced"
    assert item.foreground().color() == REFUSAL_COLOUR
    assert item.toolTip() == "mag_despike\n\nthe note"
    mark_row(item, "Despike", "mag_despike", False, "the note")
    assert item.text() == "Despike"
    assert item.foreground().style() == QListWidgetItem().foreground().style()
    assert item.toolTip() == "mag_despike"


def test_confirm_overwrite_asks_only_for_a_name_already_used(qgis_app, answer_modal):
    parent = QWidget()
    calls = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.No)
    assert confirm_overwrite(parent, " new ", ["kept"], "steps") is True
    assert calls == []
    assert confirm_overwrite(parent, " kept ", ["kept"], "steps") is False
    assert calls[0][0][1:] == (
        "Overwrite preset",
        "A preset named 'kept' already exists. Replace it with the current steps?",
    )
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    assert confirm_overwrite(parent, "kept", ["kept"], "stack") is True


def test_move_selected_moves_within_the_list_and_follows_the_row(qgis_app):
    view = QListWidget()
    view.addItems(["a", "b", "c"])
    moves = []
    view.setCurrentRow(0)
    move_selected(view, -1, lambda src, dst: moves.append((src, dst)))
    assert moves == []
    move_selected(view, 1, lambda src, dst: moves.append((src, dst)))
    assert moves == [(0, 1)]
    assert view.currentRow() == 1
    view.setCurrentRow(2)
    move_selected(view, 1, lambda src, dst: moves.append((src, dst)))
    assert moves == [(0, 1)]
    view.setCurrentRow(-1)
    move_selected(view, 1, lambda src, dst: moves.append((src, dst)))
    assert moves == [(0, 1)]
