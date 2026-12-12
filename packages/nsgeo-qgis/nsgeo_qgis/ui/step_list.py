"""What the line page and the mag page of the Processing panel share: the refusal
note's look, the marked row, the preset-overwrite question, the ↑/↓ move, the Add
step menu's group headings, the View button and the drag-reorder index arithmetic.
Here so neither page imports the other. Each page keeps its own wording (#306)."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from nsgeo.processing import StepRefused
from qgis.PyQt.QtCore import QEvent, QSize
from qgis.PyQt.QtGui import QBrush, QColor, QPalette
from qgis.PyQt.QtWidgets import (
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QToolButton,
    QWidget,
    QWidgetAction,
)

from nsgeo_qgis.log import log as _log

REFUSAL_COLOUR = QColor(163, 18, 44)


def refusal_note(template: str, refusal: StepRefused) -> str:
    """`template` (with `{title}`, `{n}` and `{reason}`) filled from `refusal`,
    the reason ending in one full stop."""
    reason = str(refusal)
    if not reason.endswith("."):
        reason += "."
    return template.format(title=refusal.title, n=refusal.index + 1, reason=reason)


def mark_row(item: QListWidgetItem, label: str, name: str, refused: bool, note: str) -> None:
    """Give a step's row its text and tooltip: ⛔, the refusal colour and the note
    when it is the step that refuses, the plain label and step name otherwise."""
    item.setText(("⛔ " if refused else "") + label)
    item.setForeground(QBrush(REFUSAL_COLOUR) if refused else QBrush())
    item.setToolTip(f"{name}\n\n{note}" if refused else name)


def confirm_overwrite(parent: QWidget, name: str, existing: Iterable[str], what: str) -> bool:
    """Whether to save preset `name`: True for a new name, else the author's
    answer to replacing it with the current `what` ("stack" or "steps")."""
    name = name.strip()
    if name not in existing:
        return True
    answer = QMessageBox.question(
        parent,
        "Overwrite preset",
        f"A preset named {name!r} already exists. Replace it with the current {what}?",
    )
    return bool(answer == QMessageBox.StandardButton.Yes)


def move_selected(view: QListWidget, delta: int, move: Callable[[int, int], None]) -> None:
    """Move the selected row by `delta` through `move(src, dst)` and keep it
    selected; nothing when no row is selected or it would leave the list."""
    row = view.currentRow()
    dst = row + delta
    if row < 0 or not 0 <= dst < view.count():
        return
    move(row, dst)
    view.setCurrentRow(dst)


def dest_index(start: int, row: int) -> int:
    """Translate QAbstractItemModel.rowsMoved's destination row (the row the
    item is inserted *before*, in pre-move numbering) into the index the
    item ends up at.

    A row moving down (`row > start`) is removed from `start` first, which
    shifts every later index down by one before the insertion, so it lands
    at `row - 1`. A row moving up (`row < start`) is unaffected by its own
    later removal, so it lands exactly at `row`.

    The tie (`row == start`) is not something a real `rowsMoved` ever
    reports: Qt's `beginMoveRows` rejects a same-parent destination inside
    `[start, start + 1]` (verified directly against a live
    `QListWidget.model()`: `moveRow(src=1, dest=1)` and
    `moveRow(src=1, dest=2)` both return `False` and emit nothing). Using
    `row <= start` here rather than `row < start` is defensive only, for
    that unreachable case -- it costs nothing, and lands it back at `start`
    instead of one short of it. What actually stops a same-position drop
    from spuriously calling `session.move_step` is `_on_rows_moved`'s own
    `dst != start` guard below, not this function.
    """
    return row if row <= start else row - 1


def menu_heading(text: str, menu: QMenu) -> QWidgetAction:
    """A group heading for the Add step menu, drawn by us.

    Not `QMenu.addSection`: Qt leaves a section's text to the style, and
    the Windows styles draw a bare separator in its place, so the group
    names would vanish on exactly the machines the plugin is shown on. A
    label draws on every style; disabled, it cannot be chosen.

    Disabling the action disables the label, whose disabled grey read as
    ghostly in the walkthrough, so the label's disabled text takes the
    ordinary text colour: a bold heading, still not a choice.
    """
    label = QLabel(text)
    font = label.font()
    font.setBold(True)
    label.setFont(font)
    palette = label.palette()
    palette.setColor(
        QPalette.ColorGroup.Disabled,
        QPalette.ColorRole.WindowText,
        palette.color(QPalette.ColorGroup.Active, QPalette.ColorRole.WindowText),
    )
    label.setPalette(palette)
    label.setContentsMargins(8, 4, 8, 2)
    action = QWidgetAction(menu)
    action.setDefaultWidget(label)
    action.setEnabled(False)
    return action


class ViewButton(QToolButton):
    """The View menu button of both pages (#34; the mag page's since #306). It is never
    narrower than the checkable Difference button it replaced, so the panel's minimum
    width is unchanged: the Slices panel, tabbed behind this one, is held to that minimum
    (spec 8.2, #121). The width is worked out again on a font or style change."""

    def __init__(self) -> None:
        super().__init__()
        self._floor = 0
        self._hold_floor()

    def _hold_floor(self) -> None:
        probe = QToolButton()
        try:
            probe.setFont(self.font())
            probe.setStyle(self.style())
            probe.setText("Difference")
            probe.setCheckable(True)
            self._floor = probe.sizeHint().width()
        finally:
            probe.deleteLater()
        self.updateGeometry()

    def sizeHint(self) -> QSize:  # noqa: N802
        hint = super().sizeHint()
        return QSize(max(hint.width(), self._floor), hint.height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        hint = super().minimumSizeHint()
        return QSize(max(hint.width(), self._floor), hint.height())

    def event(self, e: Any) -> bool:
        handled = super().event(e)
        try:
            if e.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
                self._hold_floor()
        except Exception as exc:  # an override that raises is a hard crash
            _log(f"View button width: {exc!r}")
        return handled
