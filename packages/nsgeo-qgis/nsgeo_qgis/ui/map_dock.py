"""The nsgeo Map panel: one panel for the Slices and Mag pages, behind an
instrument switch (#244). The switch shows only for a site with two or more
instruments: tabs for two, a dropdown for three or more."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from qgis.gui import QgsDockWidget
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QSizePolicy,
    QStackedWidget,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from nsgeo_qgis.instruments import present
from nsgeo_qgis.log import log
from nsgeo_qgis.session import SiteSession


class MapDock(QgsDockWidget):
    #: What went wrong in a slot, for the plugin's message bar.
    error = pyqtSignal(str)

    def __init__(
        self,
        session: SiteSession,
        pages: Sequence[tuple[str, str, QWidget]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("nsgeo Map", parent)
        # The Slices panel's name, so a saved layout puts the Map panel where
        # the Slices panel was.
        self.setObjectName("nsgeoSlicesDock")
        self.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea
        )
        self.session = session
        self._labels = {key: label for key, label, _page in pages}
        self._offered: list[str] = []
        self._first = pages[0][0]
        self._current = self._first

        self.stack = QStackedWidget()
        # Tabs, not push buttons: a row of buttons lined up oddly with each
        # page's own This grid / Whole site buttons (M22 walk A1).
        self.tabs = QTabBar()
        self.tabs.setDocumentMode(True)
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        self.combo = QComboBox()
        self.switch = QWidget()
        row = QHBoxLayout(self.switch)
        row.setContentsMargins(0, 0, 0, 0)
        for _key, _label, page in pages:
            self.stack.addWidget(page)
        row.addWidget(self.tabs)
        row.addWidget(self.combo)
        row.addStretch(1)
        self.tabs.currentChanged.connect(self._guarded(self._on_tab))
        self.combo.currentIndexChanged.connect(self._guarded(self._on_combo))
        self._pages = {key: page for key, _label, page in pages}

        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.switch)
        column.addWidget(self.stack)
        self.setWidget(body)

        self.set_instruments([])
        session.site_opened.connect(self._guarded(self._on_site_opened))
        session.grids_changed.connect(self._guarded(self._on_site_changed))
        session.lines_changed.connect(self._guarded(self._on_site_changed))
        session.site_closed.connect(self._guarded(self._on_site_closed))

    def _guarded(self, slot: Callable[..., None]) -> Callable[..., None]:
        def run(*args: object) -> None:
            try:
                slot(*args)
            except Exception as exc:  # noqa: BLE001 -- a slot must not raise into Qt
                log(f"Map panel: {exc!r}")
                self.error.emit(f"Map panel: {exc}")

        return run

    def instrument(self) -> str:
        return self._current

    def set_instrument(self, key: str) -> None:
        """Show `key`'s page, offered or not. An unknown key does nothing."""
        try:
            self._show(key)
        except Exception as exc:  # noqa: BLE001
            log(f"Map panel: {exc!r}")
            self.error.emit(f"Map panel: {exc}")

    def set_instruments(self, keys: Sequence[str]) -> None:
        """Offer `keys`: no switch for 0 or 1, tabs for 2, a dropdown for 3+."""
        self._offered = [k for k in keys if k in self._pages]
        n = len(self._offered)
        self.tabs.blockSignals(True)
        while self.tabs.count():
            self.tabs.removeTab(0)
        if n == 2:
            for key in self._offered:
                self.tabs.setTabData(self.tabs.addTab(self._labels[key]), key)
        self.tabs.blockSignals(False)
        self.tabs.setVisible(n == 2)
        self.combo.blockSignals(True)
        self.combo.clear()
        for key in self._offered:
            self.combo.addItem(self._labels[key], key)
        self.combo.blockSignals(False)
        self.combo.setVisible(n >= 3)
        self.switch.setVisible(n >= 2)
        if not self._offered:
            self._show(self._first)
        elif self._current not in self._offered:
            self._show(self._offered[0])
        else:
            self._sync()

    def _show(self, key: str) -> None:
        page = self._pages.get(key)
        if page is None or key == self._current:
            self._sync()
            return
        self._current = key
        self.stack.setCurrentWidget(page)
        self._sync()

    def _sync(self) -> None:
        """Put the tabs and the combo on the shown page, without a signal."""
        self.tabs.blockSignals(True)
        self.tabs.setCurrentIndex(
            next(
                (i for i in range(self.tabs.count()) if self.tabs.tabData(i) == self._current),
                -1,
            )
        )
        self.tabs.blockSignals(False)
        self.stack.setCurrentWidget(self._pages[self._current])
        # A stack is as big as its biggest page; only the shown page counts,
        # so a GPR-only site's panel is no wider for the hidden Mag page.
        for key, page in self._pages.items():
            if key == self._current:
                page.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
            else:
                page.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.stack.updateGeometry()
        self.combo.blockSignals(True)
        self.combo.setCurrentIndex(
            self._offered.index(self._current) if self._current in self._offered else -1
        )
        self.combo.blockSignals(False)

    def _on_tab(self, index: int) -> None:
        key = self.tabs.tabData(index)
        if key:
            self._show(key)

    def _on_combo(self, index: int) -> None:
        key = self.combo.itemData(index)
        if key:
            self._show(key)

    def _on_site_opened(self) -> None:
        keys = present(self.session)
        self.set_instruments(keys)
        self._show(keys[0] if keys else "gpr")

    def _on_site_changed(self) -> None:
        self.set_instruments(present(self.session))

    def _on_site_closed(self) -> None:
        self.set_instruments([])
        self._show("gpr")
