"""The Map panel's slice and mag map, drawn on their QGIS layers.

Holds `MapDrawing`, which `NsgeoPlugin.initGui` builds once the Slices, Mag
and Processing panels and the two map layers exist, and connects the
panels' and layers' signals to. It draws the Slices page's slice on the
slice layer and the Mag page's map on the mag layer, or clears them;
remembers the user's own colours when they edit a layer's style (#180);
opens each layer's Symbology page; keeps QGIS's Select Color Ramp open and
live on the slice (#183); and unticks Processing's mag Difference once the
map no longer shows one. The plugin creates the two layers and disposes
them in `unload` (slice_layer.py, `SliceLayer`). The ramp dialog is
ui/live_ramp.py, the mag drawing ui/mag_dock.py's `draw_mag_layer`, and
the style helpers own_colours.py.

Its slots guard their bodies, as plugin.py's module docstring explains;
"the module docstring" in the comments below means that one.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from qgis.core import Qgis, QgsCoordinateReferenceSystem, QgsRasterLayer
from qgis.PyQt import sip

from nsgeo_qgis import own_colours
from nsgeo_qgis.layers import SiteLayers
from nsgeo_qgis.map_link import crs_transform
from nsgeo_qgis.plugin_parts import Reporter
from nsgeo_qgis.slice_layer import SITE_LAYER_NAME, SliceLayer
from nsgeo_qgis.ui.live_ramp import LiveRamp
from nsgeo_qgis.ui.mag_dock import MagDock, draw_mag_layer
from nsgeo_qgis.ui.processing_dock import ProcessingDock
from nsgeo_qgis.ui.slices_dock import SlicesDock


class MapDrawing:
    """Draws the slice and the mag map on their layers; own colours, Symbology, live Ramp."""

    def __init__(
        self,
        iface: Any,
        layers: SiteLayers,
        slices_dock: SlicesDock,
        mag_dock: MagDock,
        processing_dock: ProcessingDock,
        slice_layer: SliceLayer,
        mag_layer: SliceLayer,
        reporter: Reporter,
    ) -> None:
        self.iface = iface
        self.layers: SiteLayers | None = layers
        self.slices_dock: SlicesDock | None = slices_dock
        self.mag_dock: MagDock | None = mag_dock
        self.processing_dock: ProcessingDock | None = processing_dock
        #: The plugin's two map layers: it creates them and disposes them in `unload`.
        self.slice_layer: SliceLayer | None = slice_layer
        self.mag_layer: SliceLayer | None = mag_layer
        self._reporter = reporter
        #: #183: QGIS's Select Color Ramp kept open and live on the slice.
        self._live_ramp: LiveRamp | None = LiveRamp(
            self._own_slice_layer,
            self.iface.mainWindow(),
            values=self._shown_slice,
            refit=self._refit_own_slice,
        )
        #: The scope the live ramp was opened in: it edits that scope's style.
        self._live_ramp_scope: str | None = None

    def cancel_live_ramp(self) -> None:
        """Close the live ramp for good. `unload` calls this while the slice
        layer it edits still exists."""
        if self._live_ramp is not None:
            self._live_ramp.cancel()
            self._live_ramp = None

    def dispose(self) -> None:
        """Drop the panels and the layers, where `unload` drops the panels."""
        self.slices_dock = None
        self.mag_dock = None
        self.processing_dock = None
        self.slice_layer = None
        self.mag_layer = None
        self.layers = None

    def on_slice_changed(self) -> None:
        try:
            dock, layer = self.slices_dock, self.slice_layer
            if dock is None or layer is None:
                return
            # #180: counts are always drawn in the plugin's colours. The limit
            # goes as a callable: under the user's own colours it is read only
            # to start their style from what was shown, since measuring it is a
            # pass over the cube.
            own = dock.own_colours_on() and not dock.coverage_check.isChecked()
            own_style = dock.own_style() if own else None
            limit = dock.display_limit
            if dock.scope() == "site":
                # M12 spec 4.5: one layer over every included grid, already
                # north-up on the site lattice.
                shown = dock.current_site_slice()
                if shown is None:
                    layer.clear()
                    return
                layer.update_north_up(
                    shown.array,
                    shown.lattice.geotransform,
                    shown.lattice.crs,
                    limit=limit,
                    colormap_name=dock.palette_combo.currentText(),
                    unipolar=dock.display_unipolar(),
                    subtitle=dock.readout.text(),
                    name=SITE_LAYER_NAME,
                    own=own,
                    own_style=own_style,
                )
            else:
                values, frame = dock.current_values(), dock.current_frame()
                if values is None or frame is None:
                    layer.clear()
                    return
                layer.update(
                    values,
                    frame,
                    limit=limit,
                    colormap_name=dock.palette_combo.currentText(),
                    unipolar=dock.display_unipolar(),
                    subtitle=dock.readout.text(),
                    counts=dock.coverage_check.isChecked(),
                    own=own,
                    own_style=own_style,
                )
            if own:
                dock.show_own_legend(own_colours.legend_text(layer.layer))
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            self._reporter.message(f"could not draw the slice: {exc}", Qgis.MessageLevel.Warning)
        finally:
            self._follow_live_ramp()

    def on_own_style_changed(self, text: str) -> None:
        """`SliceLayer.own_style_changed`: remember the style for the scope on
        screen, and say its range on the Legend line at once, since an edit in
        Layer Properties redraws nothing in the panel (#180). A slot."""
        try:
            dock, layer = self.slices_dock, self.slice_layer
            if dock is None or layer is None:
                return
            dock.set_own_style(text)
            dock.show_own_legend(own_colours.legend_text(layer.layer))
            self._follow_live_ramp()
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self._reporter.message(
                f"could not remember the slice colours: {exc}", Qgis.MessageLevel.Warning
            )

    def open_slice_symbology(self) -> None:
        """`SlicesDock.symbology_requested`: the slice layer's Symbology page
        (#180). A slot: never raises."""
        try:
            layer = self.slice_layer.layer if self.slice_layer is not None else None
            if layer is None or sip.isdeleted(layer):
                self._reporter.message(
                    "show a slice first: the Symbology page belongs to the slice layer.",
                    Qgis.MessageLevel.Warning,
                )
                return
            self.iface.showLayerProperties(layer, own_colours.SYMBOLOGY_PAGE)
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self._reporter.message(
                f"could not open the slice's Symbology page: {exc}", Qgis.MessageLevel.Warning
            )

    def on_mag_map_changed(self) -> None:
        """`MagDock.map_changed`: draw the dock's map on the Mag layer, or clear
        the layer when there is none (M19a). A slot: never raises."""
        try:
            dock, layer = self.mag_dock, self.mag_layer
            if dock is None or layer is None:
                return
            draw_mag_layer(dock, layer)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            self._reporter.message(f"could not draw the mag map: {exc}", Qgis.MessageLevel.Warning)

    def untick_mag_difference(self, *_: object) -> None:
        """The mag map no longer shows a difference: untick the page's button so
        the page and the map agree. A slot: never raises."""
        try:
            # The Mag panel (connected first) has already ended Difference, or kept it.
            if self.processing_dock is not None and (
                self.mag_dock is None or not self.mag_dock.difference_on()
            ):
                self.processing_dock.mag_page.diff_action.setChecked(False)
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self._reporter.message(f"could not untick Difference: {exc}", Qgis.MessageLevel.Warning)

    def clear_mag_layer(self) -> None:
        """`site_closed`: no mag map is left on the canvas. A slot."""
        try:
            if self.mag_layer is not None:
                self.mag_layer.clear()
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self._reporter.message(f"could not clear the mag map: {exc}", Qgis.MessageLevel.Warning)

    def on_mag_own_style_changed(self, text: str) -> None:
        """`SliceLayer.own_style_changed` on the Mag layer: remember the style
        (one choice for both mag scopes). A slot."""
        try:
            if self.mag_dock is not None:
                self.mag_dock.set_own_style(text)
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self._reporter.message(
                f"could not remember the mag colours: {exc}", Qgis.MessageLevel.Warning
            )

    def open_mag_symbology(self) -> None:
        """`MagDock.symbology_requested`: the Mag layer's Symbology page. A slot."""
        try:
            layer = self.mag_layer.layer if self.mag_layer is not None else None
            if layer is None or sip.isdeleted(layer):
                self._reporter.message(
                    "show a mag map first: the Symbology page belongs to the Mag layer.",
                    Qgis.MessageLevel.Warning,
                )
                return
            self.iface.showLayerProperties(layer, own_colours.SYMBOLOGY_PAGE)
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self._reporter.message(
                f"could not open the Mag layer's Symbology page: {exc}", Qgis.MessageLevel.Warning
            )

    def _own_slice_layer(self) -> QgsRasterLayer | None:
        """The slice layer while it wears the user's own colours, else None:
        what the live ramp edits (#183)."""
        layer = self.slice_layer
        if layer is None or not layer.shows_own_colours():
            return None
        return layer.layer

    def _shown_slice(self) -> np.ndarray | None:
        """The slice the slice layer shows, for the live ramp's histogram (#239)."""
        layer = self.slice_layer
        return layer.shown_array() if layer is not None else None

    def _refit_own_slice(self) -> bool:
        """Work the slice style's computed range out again (#240)."""
        layer = self.slice_layer
        return layer.refit_own() if layer is not None else False

    def open_live_ramp(self) -> None:
        """`SlicesDock.ramp_requested`: QGIS's Select Color Ramp, kept open
        and live on the slice (#183). A slot: never raises."""
        try:
            dock = self.slices_dock
            if self._live_ramp is None or dock is None:
                return
            if self._own_slice_layer() is None:
                self._reporter.message(
                    "show a slice in your own colours first: the ramp belongs to the slice layer.",
                    Qgis.MessageLevel.Warning,
                )
                return
            # Before open() builds a dialog: a dense ramp is cut down as it
            # opens (#294), and the recolour that follows must find the dialog
            # in this scope. One already open keeps the scope it was made for.
            if self._live_ramp.dialog is None:
                self._live_ramp_scope = dock.scope()
            if not self._live_ramp.open():
                self._reporter.message(
                    "Ramp… edits a gradient colour ramp. On the Symbology page, choose "
                    "Singleband pseudocolor with a gradient ramp first.",
                    Qgis.MessageLevel.Warning,
                )
                return
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self._reporter.message(
                f"could not open the colour ramp: {exc}", Qgis.MessageLevel.Warning
            )

    def _follow_live_ramp(self) -> None:
        """Keep an open live ramp in step with the slice on screen (#183):
        retitled for the slice's range, or closed keeping its edits once the
        slice no longer wears this scope's own colours. Never raises."""
        try:
            ramp, dock = self._live_ramp, self.slices_dock
            if ramp is None or ramp.dialog is None or dock is None:
                return
            if (
                not dock.own_colours_on()
                or dock.coverage_check.isChecked()
                or dock.scope() != self._live_ramp_scope
                or self._own_slice_layer() is None
            ):
                ramp.keep_and_close()
            else:
                ramp.follow()
        except Exception as exc:  # noqa: BLE001 -- reached from slots
            self._reporter.message(
                f"could not update the colour ramp: {exc}", Qgis.MessageLevel.Warning
            )

    def canvas_extent_in(self, crs: QgsCoordinateReferenceSystem) -> tuple[float, ...] | None:
        """The map view as (xmin, ymin, xmax, ymax) in `crs`, for a slice style
        whose min/max is computed over the current canvas (#180)."""
        canvas = self.iface.mapCanvas()
        extent = canvas.extent()
        transform = crs_transform(canvas.mapSettings().destinationCrs(), crs, self.layers.project)
        if transform is not None:
            extent = transform.transformBoundingBox(extent)
        return (extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum())
