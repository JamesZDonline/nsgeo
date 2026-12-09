"""Add data ▸ GPR…: one modeless dialog, two pages (M17b, #134, decision 15).

The Grid page places DZT files by a grid's tapes (what Import DZT… did), the
GPS page by their RTK tracks (what Import GPS lines… did). A "Place lines by:
Grid | GPS" switch swaps the pages; the files carry across, so choosing the
other way never means adding them again. Each page keeps its own `status`
line; this dialog owns the switch, the GPS-available note and the button box,
and takes the Import button's text and enabled state from the current page.

Modeless like GridDialog (plugin.py's open_add_data_dialog is the pattern; its
module docstring says why every slot guards its own body): the toolbar and the
Survey panel stay clickable while it is open, so each page re-checks the site
before it writes.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
from nsgeo.project import ProjectError
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCsException,
    QgsPointXY,
    QgsProject,
    QgsSettings,
)
from qgis.PyQt.QtCore import pyqtSignal
from qgis.PyQt.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from nsgeo_qgis.gps_import import count_with_gps, guess_tape_rows, neighbours
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.gps_import_dialog import GpsImportPage
from nsgeo_qgis.ui.grid_overlay import GridOverlay
from nsgeo_qgis.ui.import_dialog import GridImportPage
from nsgeo_qgis.ui.preset_box import _log

if TYPE_CHECKING:
    from qgis.gui import QgsMapCanvas

    from nsgeo_qgis.lookup import SizeSuggestion

GRID, GPS = "grid", "gps"
MODE_KEY = "nsgeo/addDataMode"  # QgsSettings; absent means GRID (decision 15)
GPS_NOTE_MANY = "{n} of {m} files have a GPS log beside them."
GPS_NOTE_ONE = "This file has a GPS log beside it."


def remembered_mode() -> str:
    value = QgsSettings().value(MODE_KEY, GRID)
    return value if value in (GRID, GPS) else GRID


def opening_mode(session: SiteSession, grid_id: str | None) -> str:
    """Decision 15: a grid whose lines are all GPS opens on GPS, all tape on
    Grid; a grid with no lines, a mix, no grid at all: the remembered mode."""
    if grid_id:
        try:
            keys = session.keys_on_grid(grid_id)
            kinds = {session.is_gps_line(k) for k in keys}
        except (KeyError, ProjectError):
            kinds = set()
        if kinds == {True}:
            return GPS
        if kinds == {False}:
            return GRID
    return remembered_mode()


class AddDataDialog(QDialog):
    #: One batch per Import: (text, is_warning). The first is plain news.
    imported = pyqtSignal(list)
    #: The Grid page's New GPR grid... button, relayed for the plugin.
    new_grid_requested = pyqtSignal()

    def __init__(
        self,
        session: SiteSession,
        *,
        grid_id: str | None = None,
        mode: str | None = None,
        gps_on_grid: bool = True,
        canvas: QgsMapCanvas | None = None,
        parent: QWidget | None = None,
    ) -> None:
        """`grid_id` targets the Grid page, and the GPS page too unless
        `gps_on_grid` is False, which keeps `grid_id` off the GPS page only
        (GPS lines then start on New grid, walkthrough W5). The toolbar no
        longer uses either: it passes no grid, and the Grid page opens on "—".
        A grid's own Add GPR data… targets both."""
        super().__init__(parent)
        self.session = session
        self.canvas = canvas
        #: On the map while this dialog is open (disposed whenever it finishes):
        #: in GPS mode the new grid the GPS page would make, dashed; in Grid
        #: mode the lines Import would add, the selected rows' highlighted (#230).
        self.overlay: GridOverlay | None = None if canvas is None else GridOverlay(canvas)
        self._gps_key: tuple[Path, ...] | None = None
        self._gps_count = 0
        #: True once the Grid page holds the hand-on of files to place by the tapes.
        self._handed_on = False
        self.resize(900, 560)
        layout = QVBoxLayout(self)

        switch = QHBoxLayout()
        switch.addWidget(QLabel("Place lines by"))
        self.grid_button = QPushButton("Grid")
        self.gps_button = QPushButton("GPS")
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        for b in (self.grid_button, self.gps_button):
            b.setCheckable(True)
            self._group.addButton(b)
            switch.addWidget(b)
        self.gps_note = QLabel("")
        self.gps_note.setStyleSheet("color: gray;")
        self.gps_note.setVisible(False)
        switch.addWidget(self.gps_note)
        # The stretch, not the note, takes the spare width: hiding the note
        # must not widen the buttons (walkthrough W2).
        switch.addStretch(1)
        layout.addLayout(switch)

        self.grid_page = GridImportPage(session, grid_id=grid_id)
        self.gps_page = GpsImportPage(session)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.grid_page)
        self.stack.addWidget(self.gps_page)
        layout.addWidget(self.stack, 1)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        assert ok is not None
        self.import_button: QPushButton = ok
        self.add_another_button = self.buttons.addButton(
            "Import and add another", QDialogButtonBox.ButtonRole.ActionRole
        )
        assert self.add_another_button is not None
        self.add_another_button.setToolTip(
            "Imports these lines and keeps the dialog open for the next grid's files"
        )
        self.add_another_button.clicked.connect(self._import_and_add_another)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        self.grid_button.clicked.connect(lambda: self._switch(GRID))
        self.gps_button.clicked.connect(lambda: self._switch(GPS))
        if grid_id and gps_on_grid:
            self.gps_page.retarget(grid_id)
        self.grid_page.changed.connect(self._page_changed)
        self.grid_page.new_grid_requested.connect(self.new_grid_requested)
        self.gps_page.changed.connect(self._page_changed)
        self.grid_page.table.itemSelectionChanged.connect(self._update_preview)
        if canvas is not None:
            canvas.destinationCrsChanged.connect(self._update_preview)
        self.finished.connect(self.dispose_overlay)
        self._mode = mode if mode in (GRID, GPS) else remembered_mode()
        self._show_mode()

    # ---- the switch -----------------------------------------------------------
    def mode(self) -> str:
        return self._mode

    def _page(self) -> Any:
        return self.grid_page if self._mode == GRID else self.gps_page

    def _switch(self, mode: str) -> None:
        # A slot (clicked): see plugin.py's module docstring.
        try:
            self.set_mode(mode)
        except Exception as exc:  # noqa: BLE001 -- a slot (clicked)
            self._page().status.setText(f"could not switch: {exc}")

    def set_mode(self, mode: str, *, carry: bool = True) -> None:
        """Show the page for `mode`, carrying the file list across (unless
        `carry` is False: the hand-on gives the Grid page its own files)."""
        if mode not in (GRID, GPS):
            raise ValueError(f"unknown mode {mode!r}")
        if mode != self._mode:
            src = self._page()
            self._mode = mode
            # Any switch leaves a hand-on: its banner and hidden rows go with it
            # (_hand_on re-applies them right after its own switch).
            self.grid_page.end_hand_on()
            if carry:
                self._handed_on = False  # the user chose a mode
                self._page().set_files(src.paths())
        self._show_mode()

    def _show_mode(self) -> None:
        grid = self._mode == GRID
        self.stack.setCurrentWidget(self.grid_page if grid else self.gps_page)
        self.grid_button.setChecked(grid)
        self.gps_button.setChecked(not grid)
        self.add_another_button.setVisible(grid)
        self._page_changed()

    def _page_changed(self) -> None:
        # A slot (the pages' `changed`): a failure here must not stop the page.
        try:
            page = self._page()
            self.setWindowTitle(page.title())
            self.import_button.setText(page.import_text())
            self.import_button.setEnabled(page.can_import())
            self.add_another_button.setEnabled(self._mode == GRID and page.can_import())
            self._update_note()
            self._update_preview()
        except Exception as exc:  # noqa: BLE001 -- a slot: see plugin.py's module docstring
            self._page().status.setText(f"could not update the dialog: {exc}")

    # ---- the preview -----------------------------------------------------------
    def _update_preview(self, *_: Any) -> None:
        """Draw the grid the GPS page would make, or the lines the Grid page
        would add, or nothing. A slot (`destinationCrsChanged`, the pages'
        `changed`, the Grid table's selection): never raises."""
        overlay = self.overlay
        if overlay is None or overlay.disposed:
            return
        try:
            outline = None
            lines: list[tuple[list[QgsPointXY], bool]] = []
            if self._mode == GPS and self.gps_page.target() is None:
                outline = self._outline(self.gps_page.proposal())
            elif self._mode == GRID:
                lines = self._lines()
            overlay.set_grid(outline)
            overlay.set_lines(lines)
        except Exception as exc:  # noqa: BLE001 -- a slot: see plugin.py's module docstring
            overlay.set_grid(None)
            overlay.set_lines([])
            self._page().status.setText(f"could not draw the preview: {exc}")

    def _outline(self, grid: Any) -> list[QgsPointXY] | None:
        """`grid`'s four corners in the canvas CRS, None when it cannot be placed there."""
        if grid is None:
            return None
        world = grid.to_world(
            np.array(
                [[0, 0], [grid.size_x, 0], [grid.size_x, grid.size_y], [0, grid.size_y]],
                dtype=float,
            )
        )
        return self._on_canvas(world, grid.crs)

    def _lines(self) -> list[tuple[list[QgsPointXY], bool]]:
        """The Grid page's lines in the canvas CRS, leaving out any that cannot be placed there."""
        preview = self.grid_page.preview()
        if preview is None:
            return []
        grid, lines = preview
        out = []
        for ends, selected in lines:
            points = self._on_canvas(ends, grid.crs)
            if points is not None:
                out.append((points, selected))
        return out

    def _on_canvas(self, world: Any, crs: str) -> list[QgsPointXY] | None:
        """(n, 2) points in `crs` as canvas-CRS points, None when they cannot be placed there."""
        if self.canvas is None:
            return None
        points = [QgsPointXY(float(x), float(y)) for x, y in world]
        target = self.canvas.mapSettings().destinationCrs()
        source = QgsCoordinateReferenceSystem(crs)
        if source != target:
            try:
                xform = QgsCoordinateTransform(source, target, QgsProject.instance())
                points = [xform.transform(p) for p in points]
            except QgsCsException:
                return None
        return points

    def dispose_overlay(self, *_: Any) -> None:
        """Take the preview off the map (idempotent). Also a slot on `finished`."""
        try:
            if self.overlay is not None:
                self.overlay.dispose()
        except Exception:  # noqa: BLE001 -- a slot (finished): log, never raise
            _log()

    def _update_note(self) -> None:
        """The GPS-available note: Grid mode only, from the Grid page's paths."""
        paths = tuple(self.grid_page.paths())
        if paths != self._gps_key:  # reading each DZG is not free: only when the list moved
            self._gps_key = paths
            self._gps_count = count_with_gps(paths)
        n, m = self._gps_count, len(paths)
        text = ""
        if n:
            text = GPS_NOTE_ONE if m == 1 else GPS_NOTE_MANY.format(n=n, m=m)
        self.gps_note.setText(text)
        self.gps_note.setVisible(self._mode == GRID and bool(text))

    # ---- files and target --------------------------------------------------------
    def add_files(self, paths: list[Path]) -> None:
        self._page().add_files(paths)

    def retarget(self, grid_id: str, *, gps: bool = True) -> None:
        """Point the dialog at `grid_id`, but only while it has no files (or no
        grid yet: the files then wait for one). `gps` False leaves the GPS
        page's target alone (no longer used by the toolbar: see `__init__`)."""
        if self._page().paths() and self.grid_page.grid_combo.currentData():
            return
        self.grid_page.retarget(grid_id)
        if gps and not self.gps_page.paths():
            self.gps_page.retarget(grid_id)

    def size_suggestion(self) -> SizeSuggestion | None:
        return self.grid_page.size_suggestion()

    def adopt_grid(self, grid_id: str) -> None:
        """Target the grid just made from the Grid page's button, keeping its
        files and edits. The GPS page is left alone."""
        self.grid_page.adopt_grid(grid_id)

    # ---- import ------------------------------------------------------------------
    def accept(self) -> None:
        # Reached from buttons.accepted (a signal) as well as called
        # directly, so every failure reports through the page's status line.
        page = self._page()
        try:
            if not page.import_lines():
                return
            if not self._handed_on:
                # the hand-on's tape Import is not a choice of mode (decision 15)
                QgsSettings().setValue(MODE_KEY, self._mode)
            self.imported.emit(list(page.messages))
            if self._mode == GPS and self._hand_on():
                return
        except Exception as exc:  # noqa: BLE001 -- a slot: see plugin.py's module docstring
            page.status.setText(f"could not import: {exc}")
            return
        super().accept()

    def _import_and_add_another(self, *_: Any) -> None:
        # A slot (clicked): reports through the page's status, never raises.
        page = self.grid_page
        try:
            if self._mode != GRID or not page.import_lines():
                return
            if not self._handed_on:
                QgsSettings().setValue(MODE_KEY, self._mode)
            self._handed_on = False
            self.imported.emit(list(page.messages))
            page.start_next()
        except Exception as exc:  # noqa: BLE001 -- a slot: see plugin.py's module docstring
            page.status.setText(f"could not import: {exc}")

    def _hand_on(self) -> bool:
        """After a GPS import that left files to place by the tapes: stay open,
        on the Grid page, with only those files and a guess for each from the
        lines either side of it, this import's and the grid's own. False when
        nothing was left over (the dialog closes as usual)."""
        result = self.gps_page.last_import
        if result is None or not result.leftovers:
            return False
        try:
            grid = self.session.grid(result.grid_id)
            mine = set(self.gps_page.imported_keys)
            grid_lines = [
                self.session.line_for_key(k)
                for k in self.session.keys_on_grid(result.grid_id)
                if k not in mine
            ]
            order, placed = neighbours(result.order, result.placed, grid_lines, grid)
            guesses = guess_tape_rows(order, placed, grid)
        except Exception:  # noqa: BLE001 -- the GPS import happened; rows start as Grid mode starts them
            _log()
            guesses = {}
        self.gps_page.set_files([])
        self.set_mode(GRID, carry=False)
        self.grid_page.hand_on(
            result.leftovers, result.grid_id, guesses, n_placed=len(result.placed)
        )
        self._handed_on = True
        self._gps_key = None
        self._page_changed()
        return True
