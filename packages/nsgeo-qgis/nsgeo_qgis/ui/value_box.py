"""A box that is the selected lines' value (Edit lines, #299, spec §4.4).

It shows one value, or an empty box with the range in grey when the selected lines
differ. Typing sets nothing until the edit is finished: Enter, Tab or leaving the box
(`commit`). Return and Enter are accepted here, so they never reach the dialog's
default button; Escape with typed text puts the shown value back and is accepted, and
without typed text it is ignored so the dialog sees it.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QLineEdit, QWidget

from nsgeo_qgis.edit_lines_panel import box_text


class ValueBox(QLineEdit):
    committed = pyqtSignal(float)
    refused = pyqtSignal(str)

    def __init__(
        self,
        parse: Callable[[str], float],
        decimals: int,
        *,
        word: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._parse = parse
        self._decimals = decimals
        self._word = word
        self._shown = ""
        self._typed = False
        self.textEdited.connect(self._on_edited)
        self.editingFinished.connect(self.commit)

    def _on_edited(self, _text: str) -> None:
        self._typed = True

    def show_values(self, values: Sequence[float]) -> None:
        """Show `values` (one value, or the range) and forget anything typed."""
        text, placeholder = box_text(values, self._decimals, word=self._word)
        self._shown = text
        self._typed = False
        self.setText(text)
        self.setPlaceholderText(placeholder)

    def typed(self) -> bool:
        """Whether the text was edited by the user since `show_values`."""
        return self._typed

    def commit(self) -> None:
        """Set the typed value. Nothing typed, nothing set; bad text is refused and the
        shown value comes back."""
        if not self._typed:
            return
        text = self.text()
        self._typed = False
        try:
            value = self._parse(text)
        except ValueError as exc:
            self.setText(self._shown)
            self.refused.emit(str(exc))
            return
        self.committed.emit(value)

    def keyPressEvent(self, event) -> None:  # noqa: N802 -- Qt override
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.commit()
            event.accept()
            return
        if key == Qt.Key.Key_Escape and self._typed:
            self.setText(self._shown)
            self._typed = False
            event.accept()
            return
        super().keyPressEvent(event)
