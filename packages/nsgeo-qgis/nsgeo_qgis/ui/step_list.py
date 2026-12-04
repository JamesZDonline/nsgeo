"""What the line page and the mag page of the Processing panel share: the refusal
note's look and words, the Add step menu's group headings and the drag-reorder
index arithmetic. Here so neither page imports the other."""

from __future__ import annotations

from qgis.PyQt.QtGui import QColor, QPalette
from qgis.PyQt.QtWidgets import QLabel, QMenu, QWidgetAction

REFUSAL_TEXT = (
    "{title} (step {n}) can't run on this line: {reason} "
    "The profile won't update until this is fixed."
)
REFUSAL_COLOUR = QColor(163, 18, 44)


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
