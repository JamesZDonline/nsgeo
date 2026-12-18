"""The toolbar's Cut tool: draw a path on the map, and the cut it becomes.

Holds `CutDrawing`, which `NsgeoPlugin.initGui` builds before the toolbar:
the Cut toggle connects to `toggle_cut_tool`, and the plugin then hands it
the toggle as `action` (unticked when another map tool takes the canvas).
While the toggle is on it keeps a `CutTool` on the map canvas; each path
drawn is added as a cut to the grid under its first point and opened. It
also keeps the map link's cut mode on exactly while the cuts layer is
QGIS's current layer. The tool itself is maptools/cut_tool.py, its message
bar instruction map_instruction.py, and the cut mode map_link.py's
`set_cut_mode`.

Its slots guard their bodies, as plugin.py's module docstring explains;
"the module docstring" in the comments below means that one.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np
from qgis.core import Qgis, QgsCoordinateReferenceSystem, QgsCsException, QgsPointXY
from qgis.PyQt import sip
from qgis.PyQt.QtWidgets import QAction

from nsgeo_qgis.layers import SiteLayers
from nsgeo_qgis.map_link import MapLink, crs_transform
from nsgeo_qgis.maptools.cut_tool import CutTool
from nsgeo_qgis.plugin_parts import Reporter
from nsgeo_qgis.plugin_parts.map_instruction import MapInstruction
from nsgeo_qgis.session import SiteSession

OUTSIDE_TEXT = "Start a cut inside a grid."
TOO_FEW_TEXT = "A cut needs two different points."
CUT_REFUSED_TEXT = "The cut could not be added: {reason}"
CUT_OPEN_FAILED_TEXT = "{name} was added but could not be opened: {reason}"
NO_GRID_REACHABLE_TEXT = (
    "The map's coordinate system cannot be transformed to any grid's, so a cut cannot be "
    "placed. Check the project's coordinate system."
)
CUT_HINT_TEXT = (
    "Cut: click to add points; right-click or Enter to finish; "
    "Backspace removes the last point; Esc cancels."
)


class CutDrawing:
    """The Cut toggle's map tool, the cuts it draws, and cut mode following the current layer."""

    def __init__(
        self,
        iface: Any,
        session: SiteSession,
        layers: SiteLayers,
        map_link: MapLink,
        map_instruction: MapInstruction,
        reporter: Reporter,
    ) -> None:
        self.iface = iface
        self.session: SiteSession | None = session
        self.layers: SiteLayers | None = layers
        self.map_link: MapLink | None = map_link
        self.map_instruction = map_instruction
        self._reporter = reporter
        #: The toolbar's Cut toggle, unticked when another map tool takes the
        #: canvas. Set by `initGui` once the toolbar has built it.
        self.action: QAction | None = None
        #: The Cut map tool while the toggle is on (cut spec §4.1).
        self._cut_tool: CutTool | None = None

    def dispose(self) -> None:
        """Drop the toggle, the map link, the layers and the session, where
        `unload` drops the map link."""
        self.action = None
        self.map_link = None
        self.layers = None
        self.session = None

    # ---- the Cut tool (cut spec §4.1, decision 11) --------------------------
    def toggle_cut_tool(self, checked: bool) -> None:
        """The Cut toolbar toggle: on sets the map tool and makes the cuts
        layer current (so the map works on cuts); off unsets the tool."""
        try:
            if self.layers is None or self.session is None:
                return
            if not checked:
                self.drop_cut_tool()
                return
            if self._cut_tool is not None:
                return
            canvas = self.iface.mapCanvas()
            tool = CutTool(canvas)
            tool.drawn.connect(self._on_cut_drawn)
            tool.failed.connect(self._on_cut_failed)
            self._cut_tool = tool  # before setMapTool: on_map_tool_set compares against it
            canvas.setMapTool(tool)
            # Esc and Enter reach the tool only through the canvas's key events.
            canvas.setFocus()
            self.map_instruction.say_pick(CUT_HINT_TEXT)
            cuts = self.layers.layers.get("cuts")
            if cuts is not None and not sip.isdeleted(cuts):
                self.iface.setActiveLayer(cuts)
        except Exception as exc:  # noqa: BLE001 -- a QAction.triggered slot
            self._reporter.message(
                f"could not start the Cut tool: {exc}", Qgis.MessageLevel.Warning
            )

    def drop_cut_tool(self) -> None:
        """Unset and release the Cut tool, if there is one. Safe to repeat."""
        tool, self._cut_tool = self._cut_tool, None
        if tool is None or sip.isdeleted(tool):
            return
        try:
            canvas = self.iface.mapCanvas()
            if not sip.isdeleted(canvas) and canvas.mapTool() is tool:
                canvas.unsetMapTool(tool)
        finally:
            self.map_instruction.pop_pick_message()
            tool.dispose()
            tool.deleteLater()

    def on_map_tool_set(self, new_tool: Any, _old_tool: Any = None) -> None:
        """Another map tool took the canvas: the Cut toggle follows."""
        try:
            if self._cut_tool is None or new_tool is self._cut_tool:
                return
            if self.action is not None:
                self.action.setChecked(False)
            self.drop_cut_tool()
        except Exception as exc:  # noqa: BLE001 -- a signal slot: see the module docstring
            self._reporter.message(
                f"could not follow the map tool: {exc}", Qgis.MessageLevel.Warning
            )

    def _on_cut_failed(self, reason: str) -> None:
        self._reporter.message(f"drawing a cut failed: {reason}", Qgis.MessageLevel.Critical)

    def _cut_grid_and_vertices(self, points: Sequence[QgsPointXY]) -> tuple[str, list[Any]] | str:
        """The grid the FIRST point is inside (the first in survey order when
        several are), and all the points as that grid's metres; else the reason
        there is none to show: `OUTSIDE_TEXT` when the first point is in no grid
        (cut spec call 6), `NO_GRID_REACHABLE_TEXT` when no grid's CRS can be
        reached from the canvas at all, so nothing could be inside (#171 §4).

        Only the first point chooses the grid; the rest are transformed after,
        so a later point that will not transform cannot pass over the grid the
        first click is in (that raises, and the caller says so). Points are in
        the canvas CRS, the grid's metres are in the grid's own CRS.
        """
        assert self.session is not None and self.layers is not None
        site = self.session.site
        assert site is not None
        canvas_crs = self.iface.mapCanvas().mapSettings().destinationCrs()
        first = points[0]
        reached = False
        for grid in self.session.gpr_grids():
            try:
                transform = crs_transform(
                    canvas_crs, QgsCoordinateReferenceSystem(grid.crs), self.layers.project
                )
                head = transform.transform(first) if transform else first
            except (RuntimeError, QgsCsException):
                continue  # this grid's CRS cannot be reached from the click: it is not in this grid
            reached = True
            x, y = grid.to_local(np.array([[head.x(), head.y()]], dtype=float))[0]
            if not (0.0 <= x <= grid.size_x and 0.0 <= y <= grid.size_y):
                continue
            try:
                mapped = [transform.transform(p) if transform else p for p in points]
            except QgsCsException as exc:
                raise RuntimeError(
                    f"part of the path cannot be placed on {grid.id}'s coordinate system: {exc}"
                ) from exc
            world = np.array([(q.x(), q.y()) for q in mapped], dtype=float)
            return grid.id, [(float(a), float(b)) for a, b in grid.to_local(world)]
        return OUTSIDE_TEXT if reached or not self.session.gpr_grids() else NO_GRID_REACHABLE_TEXT

    def _on_cut_drawn(self, points: list[QgsPointXY]) -> None:
        """A finished path: add the cut to the first grid its first point is
        in, and open it. The tool stays on for the next one."""
        try:
            if self.session is None or not self.session.is_open:
                return
            found = self._cut_grid_and_vertices(points)
            if isinstance(found, str):
                self._reporter.message(found, Qgis.MessageLevel.Warning)
                return
            grid_id, vertices = found
            try:
                key = self.session.add_cut(grid_id, vertices)
            except ValueError as exc:
                # `Cut.new` refuses a non-finite vertex with a ValueError too (#171 §4).
                finite = all(math.isfinite(c) for vertex in vertices for c in vertex)
                text = TOO_FEW_TEXT if finite else CUT_REFUSED_TEXT.format(reason=exc)
                self._reporter.message(text, Qgis.MessageLevel.Warning)
                return
        except Exception as exc:  # noqa: BLE001 -- a signal slot: see the module docstring
            self._reporter.message(f"could not add the cut: {exc}", Qgis.MessageLevel.Critical)
            return
        try:
            self.session.open_line(key)
        except Exception as exc:  # noqa: BLE001 -- the cut is in the survey: say so (#171 §4)
            try:
                name = self.session.cut_for_key(key).name
            except KeyError:
                name = key
            self._reporter.message(
                CUT_OPEN_FAILED_TEXT.format(name=name, reason=exc), Qgis.MessageLevel.Critical
            )

    # ---- the current layer (plan call 10) -----------------------------------
    def on_current_layer_changed(self, layer: Any) -> None:
        try:
            self._set_cut_mode_for(layer)
        except Exception as exc:  # noqa: BLE001 -- a signal slot: see the module docstring
            self._reporter.message(
                f"could not follow the current layer: {exc}", Qgis.MessageLevel.Warning
            )

    def sync_cut_mode(self, *_: Any) -> None:
        try:
            self._set_cut_mode_for(self.iface.activeLayer())
        except Exception as exc:  # noqa: BLE001 -- a signal slot: see the module docstring
            self._reporter.message(
                f"could not follow the current layer: {exc}", Qgis.MessageLevel.Warning
            )

    def _set_cut_mode_for(self, layer: Any) -> None:
        """Cut mode is on exactly while the cuts layer is current. Layer ids
        are compared, not objects: a CRS rebuild replaces the layer object."""
        if self.map_link is None or self.layers is None or self.session is None:
            return
        cuts = self.layers.layers.get("cuts")
        on = (
            self.session.is_open
            and layer is not None
            and cuts is not None
            and not sip.isdeleted(cuts)
            and layer.id() == cuts.id()
        )
        self.map_link.set_cut_mode(bool(on))
