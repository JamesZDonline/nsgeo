"""The Mag panel's Export GeoTIFF…: the map it shows, written at once.

Holds `MagExportFlow`, which `NsgeoPlugin.initGui` builds right after
`ExportedLayers` and connects the Mag panel's `export_requested` to. It asks
where to save, asks before replacing an earlier export of that file shown in
the project, writes the map the panel shows on the GUI thread (one band, no
background task), and adds the file to the site's group directly below the
Mag layer, styled as the panel is. The mosaic and its settings come from
ui/mag_dock.py (`export_map`, `settings`), the writer is mag_export.py's
`write_mag_geotiff`, and adding the layer is exported_layers.py's
`ExportedLayers.add_export_layer`.

Its slot guards its body, as plugin.py's module docstring explains; "the
module docstring" in the comments below means that one.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from qgis.core import Qgis
from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox

from nsgeo_qgis.layers import SiteLayers
from nsgeo_qgis.mag_export import write_mag_geotiff
from nsgeo_qgis.plugin_parts import Reporter
from nsgeo_qgis.plugin_parts.exported_layers import ExportedLayers, norm_path
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.slice_layer import SliceLayer
from nsgeo_qgis.ui.busy import busy_cursor
from nsgeo_qgis.ui.mag_dock import MagDock


class MagExportFlow:
    """Writes the Mag panel's map as a GeoTIFF when its Export GeoTIFF… asks, and adds it."""

    def __init__(
        self,
        session: SiteSession,
        iface: Any,
        layers: SiteLayers,
        mag_dock: MagDock,
        mag_layer: SliceLayer,
        exported_layers: ExportedLayers,
        reporter: Reporter,
    ) -> None:
        self.session: SiteSession | None = session
        self.iface = iface
        self.layers: SiteLayers | None = layers
        self.mag_dock: MagDock | None = mag_dock
        self.mag_layer: SliceLayer | None = mag_layer
        self.exported_layers = exported_layers
        self._reporter = reporter

    def dispose(self) -> None:
        """Drop the Mag panel, the layers and the session, where `unload` drops the Mag panel."""
        self.mag_dock = None
        self.mag_layer = None
        self.layers = None
        self.session = None

    def export_mag(self) -> None:
        """`MagDock.export_requested`: write the map the panel shows as a GeoTIFF and
        add it above the Mag layer, styled as the panel is. On the GUI thread under
        the busy cursor: one band. A slot: never raises."""
        try:
            assert self.session is not None
            dock = self.mag_dock
            if not self.session.is_open or dock is None:
                return
            try:
                mosaic = dock.export_map()
            except ValueError as exc:
                self._reporter.message(str(exc), Qgis.MessageLevel.Warning)
                return
            if mosaic is None:
                return
            name = (
                f"mag-{dock.grid_combo.currentData()}.tif"
                if dock.scope() == "grid"
                else "mag-site.tif"
            )
            chosen, _ = QFileDialog.getSaveFileName(
                self.iface.mainWindow(),
                "Export the mag map",
                str(self.session.root / name),
                "GeoTIFF (*.tif)",
            )
            if not chosen:
                return
            path = Path(chosen)
            if path.suffix.lower() not in (".tif", ".tiff"):
                path = path.with_suffix(".tif")
            project = self.layers.project
            shown = [
                layer
                for layer in project.mapLayers().values()
                if norm_path(layer.source().split("|")[0]) == norm_path(path)
            ]
            if shown:
                answer = QMessageBox.question(
                    self.iface.mainWindow(),
                    "Replace export",
                    f"{path.name} is shown in the project. Replace it and its layer?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
            own = None
            if dock.own_colours_on():
                own = self.mag_layer.own_style_now() if self.mag_layer is not None else None
                own = own if own is not None else dock.own_style()
            spacings = []
            for grid_id in mosaic.grids:
                mag = self.session.mag.mag_file_on(grid_id)
                if mag is None:
                    raise ValueError(f"grid {grid_id} no longer has a magnetometer file")
                spacings.append(mag.setup.spacing_m)
            # Nothing below can fail before the write; the old layer goes right
            # before it (Windows refuses to overwrite a file a layer holds open).
            for layer in shown:
                project.removeMapLayer(layer.id())
            try:
                with busy_cursor():
                    write_mag_geotiff(path, mosaic, dock.settings(), spacings=spacings)
            except Exception as exc:  # noqa: BLE001 -- reported below, the file is partial
                path.unlink(missing_ok=True)
                self._reporter.message(
                    f"Could not export the mag map: {exc}", Qgis.MessageLevel.Critical
                )
                return
            notes: list[str] = []
            problem = self.exported_layers.add_export_layer(
                path,
                limit=mosaic.limit(),
                palette=dock.palette(),
                unipolar=False,
                temporal=None,
                notes=notes,
                own_style=own,
                centre=mosaic.centre(),
            )
            if problem is not None:
                self._reporter.message(
                    f"Could not export the mag map: {problem}", Qgis.MessageLevel.Warning
                )
                return
            self._reporter.message(" ".join([f"Exported {path.name}.", *notes]))
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self._reporter.message(
                f"Could not export the mag map: {exc}", Qgis.MessageLevel.Critical
            )
