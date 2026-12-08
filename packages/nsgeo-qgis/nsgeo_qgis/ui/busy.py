"""A wait cursor, for the panels and dialogs that make the user wait."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QCursor
from qgis.PyQt.QtWidgets import QApplication


@contextmanager
def busy_cursor() -> Iterator[None]:
    """A wait cursor for the length of the block, restored even if it raises
    (building fill weights takes seconds at a fine cell)."""
    QApplication.setOverrideCursor(QCursor(Qt.CursorShape.WaitCursor))
    try:
        yield
    finally:
        QApplication.restoreOverrideCursor()
