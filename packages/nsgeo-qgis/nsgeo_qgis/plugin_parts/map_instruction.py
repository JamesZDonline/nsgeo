"""The one instruction on QGIS's message bar while a map pick or the Cut tool runs.

Holds `MapInstruction`, which `NsgeoPlugin.initGui` builds before the
toolbar. A pick of a grid dialog's corners or polygon on the map
(corner_picks.py's `_arm_pick`) and the Cut tool (cut_drawing.py) each show
their instruction through it, update it as the pick goes on, and take it off
the bar when they end. Only one runs at a time, so one message is enough.
"""

from __future__ import annotations

from typing import Any

from qgis.core import Qgis
from qgis.gui import QgsMessageBarItem
from qgis.PyQt import sip


class MapInstruction:
    """The running map pick's or Cut's instruction on the message bar."""

    def __init__(self, iface: Any) -> None:
        self.iface = iface
        #: The running map pick's instruction in the message bar, if any.
        #: Only one pick runs at a time (see `_arm_pick`).
        self._pick_message: QgsMessageBarItem | None = None

    def say_pick(self, text: str) -> None:
        """Show `text` as the running pick's instruction, replacing the last.

        One message for the whole pick, its text updated corner by corner.
        If the user closed it, a fresh one is pushed.
        """
        bar = self.iface.messageBar()
        item = self._pick_message
        if item is not None and not sip.isdeleted(item) and item in bar.items():
            item.setText(text)
            return
        item = bar.createMessage("nsgeo", text)
        bar.pushWidget(item, Qgis.MessageLevel.Info)
        self._pick_message = item

    def pop_pick_message(self) -> None:
        """Take the running pick's instruction off the message bar, if it is
        still there. Safe to call with no pick running."""
        item, self._pick_message = self._pick_message, None
        if item is None or sip.isdeleted(item):
            return
        bar = self.iface.messageBar()
        if item in bar.items():
            bar.popWidget(item)
