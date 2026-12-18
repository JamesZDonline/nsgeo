"""GeoTIFFs on the map: their band times, and an export's file added as a layer.

Holds two parts `NsgeoPlugin.initGui` builds. `BandTimes`, built first, is
connected to `QgsProject`'s `layersAdded`, `readProject` and `cleared`:
every raster layer added to the project, whoever adds it, gets its band
times from its own file, and QGIS's Temporal Controller is fitted to it.
`ExportedLayers`, built with the map layers, adds an export's file to the
site's group with its style file, beside the Mag layer; the Slices and Mag
exports call it. `norm_path` compares a layer's source with an export's
path. The band windows themselves are read and written in slice_export.py
(`restore_band_times`, `fit_temporal_navigation`), the style file in
export_style.py.

Its slots guard their bodies, as plugin.py's module docstring explains;
"the module docstring" in the comments below means that one.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from qgis.core import (
    Qgis,
    QgsMessageLog,
    QgsProject,
    QgsRasterLayer,
    QgsTemporalNavigationObject,
)
from qgis.PyQt.QtCore import QTimer

from nsgeo_qgis.export_style import write_style
from nsgeo_qgis.layers import SiteLayers
from nsgeo_qgis.mag_export import is_mag_export
from nsgeo_qgis.slice_export import fit_temporal_navigation, restore_band_times
from nsgeo_qgis.slice_layer import (
    SliceLayer,
    apply_smooth_resampling,
    insert_above,
    insert_below,
)


def norm_path(path: str | Path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


class BandTimes:
    """Band times and the Temporal Controller for any GeoTIFF added to the project."""

    def __init__(self, iface: Any) -> None:
        self.iface = iface
        #: The timed layers added, in order: after a project is read, the last one still
        #: there is the one the Temporal Controller is fitted to again.
        self._timed_layer_ids: list[str] = []

    def on_layers_added(self, layers: Sequence[Any]) -> None:
        """Wire the band times of an added nsgeo export from its own file, and fit the
        Temporal Controller to it. Never raises: it is a slot, where exceptions vanish.

        Only `gdal` layers on an existing local `.tif`/`.tiff` are read (one GDAL metadata
        read each); a file with no recorded band windows, or a counts file, is left alone.
        An export or restore also wires and fits directly after adding
        (`ExportedLayers.add_export_layer`, `ExportFinish.restore_layers`): the second pass
        gives the same result, so it is harmless.
        """
        for layer in layers:
            try:
                if not isinstance(layer, QgsRasterLayer) or layer.providerType() != "gdal":
                    continue
                path = Path(layer.source().split("|")[0])
                if path.suffix.lower() not in (".tif", ".tiff") or not path.is_file():
                    continue
                if restore_band_times(layer, path) != "set":
                    continue
                self._timed_layer_ids.append(layer.id())
                self.fit_temporal_controller(layer)
            except Exception as exc:  # noqa: BLE001 -- a slot must never raise
                QgsMessageLog.logMessage(
                    f"could not set the band times of an added layer: {exc}",
                    "nsgeo",
                    Qgis.MessageLevel.Warning,
                )

    def forget_timed_layers(self) -> None:
        self._timed_layer_ids.clear()

    def on_project_read(self, *_args: Any) -> None:
        """A project was opened: QGIS's Temporal Controller panel restores its own mode from
        the project once the layers are read, which undoes a fit made while they loaded.
        Fit again, after that, to the last timed nsgeo layer."""
        QTimer.singleShot(0, self._refit_after_open)

    def _refit_after_open(self) -> None:
        try:
            project = QgsProject.instance()
            for layer_id in reversed(self._timed_layer_ids):
                layer = project.mapLayer(layer_id)
                if isinstance(layer, QgsRasterLayer):
                    self.fit_temporal_controller(layer)
                    return
        except Exception as exc:  # noqa: BLE001 -- a timer slot must never raise
            QgsMessageLog.logMessage(
                f"could not set up the Temporal Controller after opening: {exc}",
                "nsgeo",
                Qgis.MessageLevel.Warning,
            )

    def fit_temporal_controller(self, layer: QgsRasterLayer) -> None:
        """Set QGIS's Temporal Controller to step through `layer`'s bands, one per frame.

        Overrides whatever the controller held: the file was just made, put back, added or
        reopened, and a GPR project has no other timed layers. Skipped when the canvas has no
        navigation object (no canvas, or a test stub). Never raises: it runs where an exception
        would vanish, and the layer is already added.
        """
        try:
            canvas = self.iface.mapCanvas()
            navigation = canvas.temporalController() if canvas is not None else None
            if isinstance(navigation, QgsTemporalNavigationObject):
                fit_temporal_navigation(navigation, layer)
        except Exception as exc:  # noqa: BLE001 -- the layer is added; only the stepping is lost
            QgsMessageLog.logMessage(
                f"could not set up the Temporal Controller for {layer.name()}: {exc}",
                "nsgeo",
                Qgis.MessageLevel.Warning,
            )


class ExportedLayers:
    """Adds an export's file to the map with its style, beside the Mag layer."""

    def __init__(self, layers: SiteLayers, mag_layer: SliceLayer, band_times: BandTimes) -> None:
        self.layers: SiteLayers | None = layers
        #: The plugin's mag layer: it creates it and disposes it in `unload`.
        self.mag_layer: SliceLayer | None = mag_layer
        self.band_times = band_times

    def dispose(self) -> None:
        """Drop the site's layers and the mag layer, where `unload` drops the site's layers."""
        self.layers = None
        self.mag_layer = None

    def add_export_layer(
        self,
        path: Path,
        *,
        limit: float,
        palette: str,
        unipolar: bool,
        temporal: Callable[[Any], None] | None,
        notes: list[str] | None = None,
        own_style: str | None = None,
        centre: float = 0.0,
    ) -> str | None:
        """Style file, then the layer, then its temporal properties; None when it worked.

        The `.qml` is written first, so QGIS picks it up as the file's default
        style when the layer is made. The temporal properties go on after the layer
        is added (the style file stores them switched off). When the style file cannot be
        written, the previous export's one is removed (QGIS would apply its stretch to
        this file) and a sentence about it is appended to `notes`.
        """
        try:
            write_style(
                path,
                limit=limit,
                colormap_name=palette,
                unipolar=unipolar,
                own_style=own_style,
                centre=centre,
            )
        except Exception as exc:  # noqa: BLE001 -- the file is good; QGIS just draws it plainly
            QgsMessageLog.logMessage(
                f"could not write the style file for {path}: {exc}",
                "nsgeo",
                Qgis.MessageLevel.Warning,
            )
            stale_gone = True
            try:
                path.with_suffix(".qml").unlink(missing_ok=True)
            except OSError as unlink_exc:
                stale_gone = False
                QgsMessageLog.logMessage(
                    f"could not remove the old style file beside {path}: {unlink_exc}",
                    "nsgeo",
                    Qgis.MessageLevel.Warning,
                )
            if notes is not None:
                notes.append(
                    f"The style file for {path.name} could not be written, so it is drawn "
                    "in QGIS's own colours."
                    + ("" if stale_gone else " An older style file beside it could not be removed.")
                )
        layer = QgsRasterLayer(str(path), path.stem, "gdal")
        if not layer.isValid():
            return f"the exported GeoTIFF at {path} could not be reopened as a layer"
        self.add_exported_layer(layer)
        if temporal is not None:
            temporal(layer)
            self.band_times.fit_temporal_controller(layer)
        return None

    def add_exported_layer(self, layer: Any) -> None:
        """Show an exported GeoTIFF in the site's group: a GPR export directly above
        the Mag layer, a mag export directly below it (the Mag panel's changes stay
        visible), else below the tables; the live slice stays above both. With the group deleted
        by the user, on top of the Layers panel instead: never in the project
        with no place in the panel (#68)."""
        apply_smooth_resampling(layer)
        self.layers.project.addMapLayer(layer, False)
        group = self.layers.group
        if group is not None:
            anchor = self.mag_layer.layer if self.mag_layer is not None else None
            # A mag export (read from the file) goes under the Mag layer, on every path.
            place = insert_below if is_mag_export(layer.source().split("|")[0]) else insert_above
            place(group, layer, anchor)
        else:
            self.layers.project.layerTreeRoot().insertLayer(0, layer)
