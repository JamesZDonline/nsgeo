"""Add data ▸ GPR… and Magnetometer…: the two import dialogs, and mag Change setup….

Holds `AddDataFlow`, which `NsgeoPlugin.initGui` builds once the Map panel
exists and connects the toolbar's Add data ▸ GPR… and Magnetometer…, the
Survey panel's import, mag import and mag setup requests, and the Mag page's
Change setup… to. It opens the modeless `AddDataDialog` (ui/add_data_dialog.py)
and `MagImportDialog` (ui/mag_import_dialog.py), one of each at a time, and
the modal `MagSetupDialog` (ui/mag_setup_dialog.py). The import dialogs' New
GPR grid… and New mag grid… open the grid dialog through grid_dialog_flow.py.
After a mag import, `show_mag_panel` turns the Map panel to its Magnetometer
page on the first grid.

Its slots guard their bodies, and its import dialogs are modeless, as
plugin.py's module docstring explains; "the module docstring" in the comments
below means that one.
"""

from __future__ import annotations

from typing import Any

from qgis.core import Qgis
from qgis.PyQt.QtWidgets import QDialog

from nsgeo_qgis.plugin_parts import Reporter
from nsgeo_qgis.plugin_parts.grid_dialog_flow import GridDialogFlow
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.add_data_dialog import AddDataDialog, opening_mode
from nsgeo_qgis.ui.mag_dock import MagDock
from nsgeo_qgis.ui.mag_import_dialog import MagImportDialog
from nsgeo_qgis.ui.mag_setup_dialog import MagSetupDialog
from nsgeo_qgis.ui.map_dock import MapDock
from nsgeo_qgis.ui.survey_dock import SurveyDock


class AddDataFlow:
    """Opens Add data's import dialogs and mag Change setup…, and reports what they did."""

    def __init__(
        self,
        session: SiteSession,
        iface: Any,
        grid_dialog_flow: GridDialogFlow,
        survey_dock: SurveyDock,
        map_dock: MapDock,
        mag_dock: MagDock,
        reporter: Reporter,
    ) -> None:
        self.session: SiteSession | None = session
        self.iface = iface
        self.grid_dialog_flow = grid_dialog_flow
        self.survey_dock: SurveyDock | None = survey_dock
        self.map_dock: MapDock | None = map_dock
        self.mag_dock: MagDock | None = mag_dock
        self._reporter = reporter
        #: The open Add data ▸ GPR… dialog, if any; `unload` rejects it.
        self.add_data_dialog: AddDataDialog | None = None
        #: The open Add data ▸ Magnetometer… dialog, if any; `unload` rejects it.
        self.mag_import_dialog: MagImportDialog | None = None

    def dispose(self) -> None:
        """Drop the panels and the session, where `unload` drops the panels."""
        self.survey_dock = None
        self.map_dock = None
        self.mag_dock = None
        self.session = None

    def show_mag_panel(self, grid_id: str) -> None:
        """Open the Map panel, in front, on the Magnetometer page at `grid_id` (an
        import calls this)."""
        try:
            panel, dock = self.map_dock, self.mag_dock
            if panel is None or dock is None:
                return
            panel.set_instrument("mag")
            dock.show_grid(grid_id)
            panel.setUserVisible(True)
            panel.raise_()
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self._reporter.message(
                f"could not show the Map panel: {exc}", Qgis.MessageLevel.Warning
            )

    def add_data_from_toolbar(self, *_: Any) -> None:
        # A slot (triggered). The Grid page opens on no grid ("—", the user
        # picks or makes one with New GPR grid…); GPS lines start on New grid
        # (walkthrough W5); the mode is the remembered one. #61's Survey-panel
        # default (SurveyDock.target_grid_id) is no longer used here.
        try:
            self.open_add_data_dialog(None)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            self._reporter.message(f"could not open Add data: {exc}", Qgis.MessageLevel.Warning)

    def add_mag_from_toolbar(self, *_: Any) -> None:
        # Add data ▸ Magnetometer…: into the mag grid the Survey panel points
        # at; None falls back to the first free one.
        try:
            dock = self.survey_dock
            self.open_mag_import_dialog(dock.target_mag_grid_id() if dock is not None else None)
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self._reporter.message(
                f"could not open the magnetometer import: {exc}", Qgis.MessageLevel.Warning
            )

    def open_mag_import_dialog(self, grid_id: str | None) -> None:
        """Modeless and single-instance, as `open_add_data_dialog` is. A slot."""
        try:
            self._open_mag_import_dialog(grid_id)
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self._reporter.message(
                f"could not open the magnetometer import: {exc}", Qgis.MessageLevel.Warning
            )

    def _open_mag_import_dialog(self, grid_id: str | None) -> None:
        assert self.session is not None
        if not self.session.is_open:
            return
        if self.mag_import_dialog is not None:
            self.mag_import_dialog.retarget(grid_id)
            self.mag_import_dialog.show()
            self.mag_import_dialog.raise_()
            self.mag_import_dialog.activateWindow()
            return
        dialog = MagImportDialog(self.session, grid_id=grid_id, parent=self.iface.mainWindow())

        def finished(_result: int) -> None:
            dialog.deleteLater()
            self.mag_import_dialog = None

        def clear_if_current() -> None:
            if self.mag_import_dialog is dialog:
                self.mag_import_dialog = None

        dialog.finished.connect(finished)
        dialog.destroyed.connect(clear_if_current)
        dialog.imported.connect(self._on_mag_imported)
        dialog.new_grid_requested.connect(self._new_mag_grid)
        self.mag_import_dialog = dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def open_mag_setup_dialog(self, grid_id: str) -> None:
        """Change setup… for a mag grid's file: modal, one decision. A slot."""
        try:
            assert self.session is not None
            if not self.session.is_open or self.session.mag.mag_file_on(grid_id) is None:
                return
            dialog = MagSetupDialog(self.session, grid_id, parent=self.iface.mainWindow())
            try:
                accepted = dialog.exec() == QDialog.DialogCode.Accepted
                if accepted and dialog.changed_grids:
                    if dialog.every_file:
                        self._reporter.message(
                            f"Setup changed for {len(dialog.changed_grids)} magnetometer files."
                        )
                    else:
                        name = self.session.mag.mag_file_on(grid_id)
                        self._reporter.message(
                            f"{name.path.name if name else grid_id}: setup changed."
                        )
            finally:
                dialog.deleteLater()
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self._reporter.message(f"could not change the setup: {exc}", Qgis.MessageLevel.Warning)

    def _new_mag_grid(self) -> None:
        """The import dialog's New mag grid…: the grid dialog as a magnetometer. A slot."""
        try:
            self.grid_dialog_flow.open_grid_dialog(None, instrument="mag")
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self._reporter.message(
                f"could not open the grid dialog: {exc}", Qgis.MessageLevel.Warning
            )

    def _new_gpr_grid(self) -> None:
        """Add data's New GPR grid…: the grid dialog as GPR, sized from the files,
        and the new grid becomes the import's target. A slot."""
        try:
            d = self.add_data_dialog
            if d is None:
                return
            open_one = self.grid_dialog_flow.grid_dialog
            if open_one is not None and self.grid_dialog_flow.owner is d:
                # Its own grid dialog is already open (perhaps hidden for a
                # corner pick or behind Add data): bring it forward, quietly.
                open_one.show()
                open_one.raise_()
                open_one.activateWindow()
                return
            self.grid_dialog_flow.open_grid_dialog(
                None,
                instrument="gpr",
                suggested=d.size_suggestion(),
                lock_instrument=True,
                on_added=lambda gid, d=d: self._adopt_new_grid(d, gid),
                on_closed=lambda d=d: self._reshow_add_data(d),
            )
            if open_one is None and self.grid_dialog_flow.grid_dialog is not None:
                self.grid_dialog_flow.owner = d
                # Owner's decision: Add data steps aside while its grid dialog
                # is open (hide, not close: it keeps its files and preview).
                d.hide()
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self._reporter.message(
                f"could not open the grid dialog: {exc}", Qgis.MessageLevel.Warning
            )

    def _reshow_add_data(self, dialog: AddDataDialog) -> None:
        """Bring Add data back once its grid dialog is gone, however it ended,
        and only while it is still the open Add data dialog. A slot."""
        try:
            if self.add_data_dialog is dialog:
                dialog.show()
                dialog.raise_()
                dialog.activateWindow()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            self._reporter.message(
                f"could not show Add data again: {exc}", Qgis.MessageLevel.Warning
            )

    def _adopt_new_grid(self, dialog: AddDataDialog, grid_id: str) -> None:
        """Select the grid just made on the dialog that asked for it, and only
        while that dialog is still the open one."""
        try:
            if self.add_data_dialog is dialog:
                dialog.adopt_grid(grid_id)
        except Exception as exc:  # noqa: BLE001 -- must not read as a failed save
            self._reporter.message(
                f"grid {grid_id} was added, but Add data could not switch to it: {exc}",
                Qgis.MessageLevel.Warning,
            )

    def _on_mag_imported(self, done: list) -> None:
        """After an import: one message naming every file, kept until the user
        closes it (they are easy to miss otherwise), then the Map panel (Magnetometer page) on the
        first grid. A slot."""
        try:
            assert self.session is not None
            lines = [
                f"{self.session.mag.mag_for_key(key).path.name}: {summary}"
                for key, _grid_id, summary in done
            ]
            if done:
                self._reporter.message(" ".join(lines), duration=0)
                self.show_mag_panel(done[0][1])
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self._reporter.message(f"could not report the import: {exc}", Qgis.MessageLevel.Warning)

    def add_data_from_survey(self, grid_id: str) -> None:
        # A slot (the Survey panel's import_requested): that grid, in the mode
        # its lines point to (decision 15).
        try:
            assert self.session is not None
            self.open_add_data_dialog(grid_id, opening_mode(self.session, grid_id))
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            self._reporter.message(f"could not open Add data: {exc}", Qgis.MessageLevel.Warning)

    def open_add_data_dialog(
        self, grid_id: str | None = None, mode: str | None = None, *, gps_on_grid: bool = True
    ) -> None:
        """Add data ▸ GPR…: modeless and single-instance, GridDialogFlow.open_grid_dialog()'s
        shape. An open dialog is raised, retargeted (only while its page has no
        files) and switched to `mode` when one is asked for. `gps_on_grid`
        False keeps `grid_id` off the GPS page; the toolbar no longer uses it
        (it opens with no grid at all: AddDataDialog's docstring)."""
        # Modeless -- see the module docstring and GridDialogFlow.open_grid_dialog():
        # single-instance tracking on self.add_data_dialog, lifecycle on
        # dialog.finished rather than after a blocking exec(), deleteLater()
        # plus a destroyed() guard against a dialog torn down some other way.
        assert self.session is not None
        if not self.session.is_open:
            return
        if self.add_data_dialog is not None:
            if grid_id is not None:
                self.add_data_dialog.retarget(grid_id, gps=gps_on_grid)
            if mode is not None:
                self.add_data_dialog.set_mode(mode)
            self.add_data_dialog.show()
            self.add_data_dialog.raise_()
            self.add_data_dialog.activateWindow()
            return
        dialog = AddDataDialog(
            self.session,
            grid_id=grid_id,
            mode=mode,
            gps_on_grid=gps_on_grid,
            canvas=self.iface.mapCanvas(),
            parent=self.iface.mainWindow(),
        )

        def imported(batch: list[tuple[str, bool]]) -> None:
            # A slot on dialog.imported (a pyqtSignal): see the module
            # docstring. The first item of a batch is plain news; the rest are
            # warnings when flagged.
            try:
                for i, (text, warning) in enumerate(batch):
                    warn = warning and i > 0
                    self._reporter.message(
                        text, Qgis.MessageLevel.Warning if warn else Qgis.MessageLevel.Info
                    )
            except Exception as exc:  # noqa: BLE001 -- see the module docstring
                self._reporter.message(
                    f"could not report the import: {exc}", Qgis.MessageLevel.Warning
                )

        def finished(result: int) -> None:
            # A slot on dialog.finished: see the module docstring. The page
            # already did the session write (and its own identity re-checks).
            try:
                dialog.dispose_overlay()  # the preview leaves the map, however it closed
            except Exception as exc:  # noqa: BLE001 -- see the module docstring
                self._reporter.message(
                    f"could not take the preview off the map: {exc}", Qgis.MessageLevel.Warning
                )
            finally:
                dialog.deleteLater()
                self.add_data_dialog = None

        def clear_if_current() -> None:
            # Same reasoning as GridDialogFlow.open_grid_dialog()'s clear_if_current: only
            # compare identity, never touch `dialog` (already gone by the
            # time destroyed() fires), and only clear the tracker if it
            # still points at *this* dialog.
            if self.add_data_dialog is dialog:
                self.add_data_dialog = None
            # The preview's canvas item belongs to the canvas: a dialog
            # destroyed without finished() still gives it back (idempotent,
            # held by a local reference since `dialog` is gone).
            if overlay is not None:
                try:
                    overlay.dispose()
                except Exception as exc:  # noqa: BLE001 -- a slot on destroyed
                    self._reporter.message(
                        f"could not take the preview off the map: {exc}",
                        Qgis.MessageLevel.Warning,
                    )

        overlay = dialog.overlay
        dialog.imported.connect(imported)
        dialog.new_grid_requested.connect(self._new_gpr_grid)
        dialog.finished.connect(finished)
        dialog.destroyed.connect(clear_if_current)
        self.add_data_dialog = dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
