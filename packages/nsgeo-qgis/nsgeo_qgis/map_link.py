"""MapLink: the map <-> profile link.

Deliberately NOT a QgsMapTool, which is why this module does not live in
`maptools/`. A map tool claims the canvas: while it is active the user
loses pan, identify and select, which is the wrong trade for an always-on
feature. `QgsMapCanvas.xyCoordinates` fires on mouse move regardless of
the active tool (verified against QGIS 3.44 with no tool set and with
QgsMapToolPan active), and a QgsVertexMarker attaches to the canvas scene
without owning the tool -- so the whole link coexists with whatever the
user is already doing.

Clicks are deliberately not intercepted. Catching one ambiently means an
event filter on the canvas viewport adjudicating every click in QGIS
against the active tool -- the same shape as the Plan 2 bug where a
right-click committed a left-drag selection in the profile. Selection
gives us a deliberate gesture for free instead (see `_on_selection`).

Cuts (cut spec §4.3, plan calls 9 and 10). While the cuts layer is QGIS's
current layer the link is in *cut mode* (the plugin sets it from
`iface.currentLayerChanged`): hovering finds a cut instead of a line, and the
pointer maps to a section column through the cut's distance
(`Cut.locate`, then `CutSections.column_at`). Line mode ignores cuts, and cut
mode ignores lines. The working cut stays open when the mode changes. Going
the other way, a column's world position (the section's `columns.world`, in
the grid's CRS) is transformed into the canvas CRS for the marker and band.

Every slot here catches its own exceptions: PyQt cannot propagate an
exception out of a slot invoked from C++, this build prints it and carries
on, and the CI container routes it to qFatal(). See `session.py`.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import numpy as np
from nsgeo.model import is_cut_key
from qgis.core import (
    NULL,
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsGeometry,
    QgsMessageLog,
    QgsPointXY,
    QgsVectorLayer,
    QgsWkbTypes,
)
from qgis.gui import QgsMapCanvas, QgsRubberBand, QgsVertexMarker
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor

from .layers import SiteLayers
from .session import SiteSession

if TYPE_CHECKING:
    from .cut_sections import CutSection, CutSections

# Shown when a pick's cut is no longer in the site (cut spec call 3).
CUT_GONE_TEXT = "This pick's cut no longer exists. The pick stays where it was drawn."
MARKER_COLOUR = QColor("#e67e22")
BAND_COLOUR = QColor("#e67e22")
MARKER_SIZE_PX = 9
BAND_WIDTH_PX = 3

# Sweeping the map must not thrash the renderer: a preview commits only
# once the pointer has settled for this long. Halved from 100 ms after a
# hands-on pass called that "too slow... about half that might be right" --
# 100 ms was a guess, this is a measurement of one person's hand. The
# renderer-thrash risk it guards against is much lower than it was: moving
# ALONG a displayed line no longer waits for this at all (see
# _track_displayed_line), so the dwell now governs only the switch to a
# different line, which is the one case that costs a load and a render.
HOVER_DWELL_MS = 50
# How close the pointer must come to a line before it counts as hovering
# it, in SCREEN pixels -- converted to map units per event, so the feel
# does not change with zoom.
HOVER_TOLERANCE_PX = 12


def _log(message: str, level: Qgis.MessageLevel = Qgis.MessageLevel.Warning) -> None:
    QgsMessageLog.logMessage(message, "nsgeo", level)


class _NoTransform(Exception):  # noqa: N818 -- a signal, not an error to report
    """A grid's CRS cannot be reached from the canvas's; already logged."""


def crs_transform(
    source: QgsCoordinateReferenceSystem, dest: QgsCoordinateReferenceSystem, project: Any
) -> QgsCoordinateTransform | None:
    """The transform from `source` to `dest`; None means "same CRS (or one is
    invalid): do not transform". Raises `RuntimeError` when there is no
    transform: `QgsCoordinateTransform.transform()` does not raise on an
    invalid one, it leaves the point unchanged. The one rule the map link and
    the plugin's Cut drawing share (cut spec §4.1, §4.3)."""
    if not source.isValid() or not dest.isValid() or source == dest:
        return None
    transform = QgsCoordinateTransform(source, dest, project)
    if not transform.isValid():
        raise RuntimeError(
            f"no coordinate transform between {source.authid() or source.toWkt()} and "
            f"{dest.authid() or dest.toWkt()}"
        )
    return transform


def _clamped_span(start: int, end: int, n: int) -> tuple[int, int] | None:
    """(lo, hi), inclusive, of a selection from `start` to `end` in either order,
    clamped to `n` items; None when nothing of it is inside."""
    lo = max(0, min(start, end))
    hi = min(n - 1, max(start, end))
    return None if lo > hi else (lo, hi)


class MapLink(QObject):
    #: The line keys the `lines` layer's selection became, for any change the
    #: user made (QGIS's Select tool), of any size (#57). Not emitted for one
    #: `select_lines` made.
    lines_selected = pyqtSignal(list)

    HOVER_DWELL_MS = HOVER_DWELL_MS
    HOVER_TOLERANCE_PX = HOVER_TOLERANCE_PX

    def __init__(
        self,
        session: SiteSession,
        layers: SiteLayers,
        canvas: QgsMapCanvas,
        parent: QObject | None = None,
        on_info: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.layers = layers
        self.canvas = canvas
        #: Where a message for the user goes (the plugin's message bar).
        self.on_info = on_info

        self._marker: QgsVertexMarker | None = QgsVertexMarker(canvas)
        self._marker.setIconType(QgsVertexMarker.ICON_CROSS)
        self._marker.setColor(MARKER_COLOUR)
        self._marker.setIconSize(MARKER_SIZE_PX)
        self._marker.setPenWidth(2)
        self._marker.setVisible(False)

        self._band: QgsRubberBand | None = QgsRubberBand(canvas, QgsWkbTypes.LineGeometry)
        self._band.setColor(BAND_COLOUR)
        self._band.setWidth(BAND_WIDTH_PX)

        # None means "not built". Holds every line's geometry already
        # transformed into the CANVAS's CRS, so neither the marker nor the
        # hit test has to transform anything per mouse move, and the hover
        # tolerance -- which is a pixel count times mapUnitsPerPixel -- is
        # in the same units as the distances it is compared against.
        self._geoms: dict[str, QgsGeometry] | None = None
        # The same for the cuts layer, keyed by `cut_key` (cut spec §4.3).
        self._cut_geoms: dict[str, QgsGeometry] | None = None
        # Canvas <-> grid-CRS transforms, per grid id; None means "same CRS".
        self._to_grid: dict[str, QgsCoordinateTransform | None] = {}
        self._to_canvas: dict[str, QgsCoordinateTransform | None] = {}
        # (grid id, to_grid) pairs with no transform: logged once, then answered
        # as "no column" until the next invalidation, not once per mouse move.
        self._no_transform: set[tuple[str, bool]] = set()
        # A section's columns in canvas CRS, built once per section object.
        self._columns_canvas: dict[str, list[QgsPointXY]] = {}
        self._cut_mode = False
        self._sections: CutSections | None = None
        # Depth counter: >0 while `select_lines` changes the layer's selection.
        self._applying_selection = 0

        self._last_point: QgsPointXY | None = None
        self._dwell = QTimer(self)
        self._dwell.setSingleShot(True)
        self._dwell.timeout.connect(self._on_dwell)
        canvas.xyCoordinates.connect(self._on_xy)
        # See eventFilter()'s own docstring for why this watches the
        # VIEWPORT, not the canvas widget itself, and why that is not the
        # click interception the module docstring rules out.
        canvas.viewport().installEventFilter(self)

        for signal in (
            session.trace_changed,
            session.selection_changed,
            session.preview_changed,
            session.line_opened,
        ):
            signal.connect(self._on_session_changed)
        for signal in (
            session.lines_changed,
            session.grids_changed,
            session.site_opened,
            session.cuts_changed,
        ):
            signal.connect(self._on_lines_changed)
        session.site_closed.connect(self._on_lines_changed)
        canvas.destinationCrsChanged.connect(self._on_lines_changed)
        # #78: a QGIS project read reopens the site's tables with no session
        # signal; without this the link stays bound to the layers it dropped.
        layers.tables_reopened.connect(self._on_lines_changed)

        # Selecting a feature in any of these is a deliberate gesture that
        # navigates (spec §3.4). `lines` promotes; `picks` and `marks`
        # jump to a line AND a trace. QGIS's own Select tool, no tool
        # slot of ours, no stolen clicks. This dict is the single place
        # that list is written down -- a `SELECTABLE` class constant used
        # to duplicate it, but both loops that matter (`_rebind_layer`,
        # `dispose`) already iterated `_selection_slots` itself rather
        # than the constant, which left `SELECTABLE` a second,
        # unchecked copy with only the `dict.fromkeys` seed below still
        # reading it. Final review, Minor 5: deleted, and `_bound` is now
        # seeded from this dict directly, so the two can never drift
        # apart again.
        self._selection_slots = {
            "lines": self._on_selection,
            "picks": self._on_pick_selection,
            "marks": self._on_mark_selection,
            "cuts": self._on_cut_selection,
        }
        # None means "not yet bound"; tracked per layer, and separately
        # from each `layers.layers[...]` lookup, for the reason
        # _rebind_layer gives. One NAMED slot per layer rather than a
        # lambda or `self.sender()`: a bound method is what
        # `disconnect()` can reliably take back off, and dispose() has to
        # be able to.
        self._bound: dict[str, QgsVectorLayer | None] = dict.fromkeys(self._selection_slots)
        self._rebind_layer()

    # ---- cache ------------------------------------------------------------
    def _invalidate(self) -> None:
        self._geoms = None
        self._cut_geoms = None
        self._to_grid.clear()
        self._to_canvas.clear()
        self._no_transform.clear()
        self._columns_canvas.clear()

    # ---- cut mode and sections -----------------------------------------------
    @property
    def cut_mode(self) -> bool:
        return self._cut_mode

    def set_cut_mode(self, on: bool) -> None:
        """Hover and select work on cuts (True) or on lines (False).

        Whatever is previewed belongs to the old mode, so it is cleared; the
        working line or cut is untouched (cut spec §4.3). The plugin calls
        this from the current-layer switch.
        """
        try:
            on = bool(on)
            if on == self._cut_mode:
                return
            self._cut_mode = on
            self._dwell.stop()
            self.session.clear_preview()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not change the map link's mode: {exc}", Qgis.MessageLevel.Critical)

    def set_sections(self, sections: CutSections | None) -> None:
        """The service the link asks for a cut's columns (cut spec call 14)."""
        old, self._sections = self._sections, sections
        if old is not None:
            with contextlib.suppress(TypeError, RuntimeError):
                old.section_changed.disconnect(self._on_section_changed)
        if sections is not None:
            sections.section_changed.connect(self._on_section_changed)
        self._columns_canvas.clear()

    def _on_section_changed(self, *_: Any) -> None:
        try:
            self._columns_canvas.clear()
            self._refresh()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not update the map link for a section: {exc}", Qgis.MessageLevel.Critical)

    def _canvas_crs(self) -> QgsCoordinateReferenceSystem:
        return self.canvas.mapSettings().destinationCrs()

    def _grid_transform(self, grid_id: str, *, to_grid: bool) -> QgsCoordinateTransform | None:
        """The canvas -> grid CRS transform (or the reverse); None for "same CRS".

        Raises `_NoTransform` (quietly, after logging the first time) rather than
        answering with an untransformed point, for the reason `crs_transform` gives.
        """
        cache = self._to_grid if to_grid else self._to_canvas
        if grid_id in cache:
            return cache[grid_id]
        if (grid_id, to_grid) in self._no_transform:
            raise _NoTransform
        grid_crs = QgsCoordinateReferenceSystem(self.session.grid(grid_id).crs)
        canvas_crs = self._canvas_crs()
        source, dest = (canvas_crs, grid_crs) if to_grid else (grid_crs, canvas_crs)
        try:
            transform = crs_transform(source, dest, self.layers.project)
        except RuntimeError as exc:
            _log(f"cuts on grid {grid_id} cannot follow the pointer: {exc}")
            self._no_transform.add((grid_id, to_grid))
            raise _NoTransform from exc
        cache[grid_id] = transform
        return transform

    def _cut_geometries(self) -> dict[str, QgsGeometry]:
        """Every cut's geometry in the canvas CRS, from the `cuts` layer."""
        if self._cut_geoms is not None:
            return self._cut_geoms
        geoms: dict[str, QgsGeometry] = {}
        layer = self._selectable_layer("cuts")
        if layer is not None:
            try:
                tr = self._transform(layer)
            except RuntimeError as exc:
                _log(
                    f"could not build the map link's cut geometry cache: {exc}",
                    Qgis.MessageLevel.Critical,
                )
                self._cut_geoms = geoms
                return geoms
            for feature in layer.getFeatures():
                geom = QgsGeometry(feature.geometry())
                if tr is not None:
                    geom.transform(tr)
                geoms[str(feature["cut_key"])] = geom
        self._cut_geoms = geoms
        return geoms

    def _cut_column(self, key: str, canvas_point: QgsPointXY) -> int | None:
        """The section column nearest `canvas_point`, a point on the cut (canvas
        CRS), or None when there is no source to say (plan call 9).

        Canvas CRS to grid CRS to grid metres, then `Cut.locate` for the
        distance along the cut: the canvas may be in another CRS than the grid.
        """
        if self._sections is None:
            return None
        try:
            cut = self.session.cut_for_key(key)
        except KeyError:
            return None
        try:
            transform = self._grid_transform(cut.grid_id, to_grid=True)
        except _NoTransform:
            return None
        mapped = transform.transform(canvas_point) if transform else canvas_point
        local = self.session.grid(cut.grid_id).to_local(
            np.array([[mapped.x(), mapped.y()]], dtype=float)
        )[0]
        distance, _off = cut.locate((float(local[0]), float(local[1])))
        return self._sections.column_at(key, distance)

    def _cut_columns(self, key: str) -> list[QgsPointXY] | None:
        """The columns of the cut's section as canvas points, or None without a section.

        Kept until the section changes (`section_changed`) or the canvas or the
        layers do (`_invalidate`), so a refresh does not ask `section()` again.
        Columns depend only on the cut and the frame, and `CutSections` announces
        every change to either (`_on_inputs_changed`); a cut whose section is
        dropped without that signal would keep its band here (#171 §5).
        """
        if self._sections is None:
            return None
        cached = self._columns_canvas.get(key)
        if cached is not None:
            return cached
        section = self._sections.section(key, build_cube=False)
        if isinstance(section, str):
            return None
        try:
            columns = self._section_canvas_points(section)
        except _NoTransform:
            return None
        self._columns_canvas[key] = columns
        return columns

    def _section_canvas_points(self, section: CutSection) -> list[QgsPointXY]:
        transform = self._grid_transform(section.source.grid_id, to_grid=False)
        points = [QgsPointXY(float(x), float(y)) for x, y in section.columns.world]
        if transform is None:
            return points
        return [transform.transform(p) for p in points]

    def _geometries(self) -> dict[str, QgsGeometry]:
        if self._geoms is not None:
            return self._geoms
        geoms: dict[str, QgsGeometry] = {}
        layer = self._lines_layer()
        if layer is not None:
            try:
                tr = self._transform(layer)
            except RuntimeError as exc:
                # Cache empty rather than half-built: a mix of transformed
                # and (because we bailed partway through the loop)
                # untransformed geometries would be worse than none, since
                # nothing downstream could tell the two apart. An empty
                # cache reads as "line not found" everywhere it is
                # consulted, which hides the marker and empties the band
                # instead of drawing either at the wrong scale.
                _log(
                    f"could not build the map link's geometry cache: {exc}",
                    Qgis.MessageLevel.Critical,
                )
                self._geoms = geoms
                return geoms
            for feature in layer.getFeatures():
                # A copy: the QgsFeature the iterator yields is reused, so
                # its geometry must not be held by reference.
                geom = QgsGeometry(feature.geometry())
                if tr is not None:
                    geom.transform(tr)
                geoms[str(feature["line_key"])] = geom
        self._geoms = geoms
        return geoms

    def _selectable_layer(self, name: str) -> QgsVectorLayer | None:
        layer = self.layers.layers.get(name)
        if layer is None or sip.isdeleted(layer):
            return None
        return layer

    def _lines_layer(self) -> QgsVectorLayer | None:
        return self._selectable_layer("lines")

    def _transform(self, layer: QgsVectorLayer) -> QgsCoordinateTransform | None:
        """`None` means "already in the canvas CRS, do not transform" --
        never "could not transform". `QgsCoordinateTransform.transform()`
        does not raise on an invalid transform (no PROJ path between the
        two CRSs): it reports success and leaves the geometry unchanged,
        which would relabel raw layer-CRS coordinates as canvas-CRS ones
        with nothing downstream able to tell. `SiteLayers._require_transform`
        hit this same defect class first; this follows its shape.

        `self.layers.project`, not `QgsProject.instance()`: `SiteLayers`
        was constructed with a specific (possibly non-default) project,
        and a transform built against the global singleton instead would
        silently disagree with it under any test or embedding that passes
        one in.
        """
        dest = self.canvas.mapSettings().destinationCrs()
        source = layer.crs()
        if not dest.isValid() or not source.isValid() or source == dest:
            return None
        transform = QgsCoordinateTransform(source, dest, self.layers.project)
        if not transform.isValid():
            raise RuntimeError(
                f"no coordinate transform from {source.authid() or source.toWkt()} to "
                f"{dest.authid() or dest.toWkt()}; refusing to draw untransformed geometry"
            )
        return transform

    # ---- ambient hover ------------------------------------------------------
    def _on_xy(self, point: QgsPointXY) -> None:
        """Fired on every mouse move over the canvas, whatever tool is
        active -- that is the whole reason this feature needs no tool slot.
        Records a position, restarts the dwell (which still governs
        switching to a DIFFERENT line -- see `_track_displayed_line`), and
        moves the cursor along whichever line is already on screen, which
        is free and must not wait for the dwell."""
        try:
            self._last_point = QgsPointXY(point)
            self._dwell.start(self.HOVER_DWELL_MS)
            self._track_displayed_line(self._last_point)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not track the pointer: {exc}", Qgis.MessageLevel.Critical)

    def _track_displayed_line(self, point: QgsPointXY) -> None:
        """Move the cursor along the line already on screen, without
        waiting for the dwell.

        The dwell exists to stop a sweep across the map loading line after
        line (spec §3.5). Moving along a line that is already displayed
        costs nothing -- its samples are loaded and its geometry is
        cached -- so making that wait for the dwell just made the cursor
        lurch. Only switching to a DIFFERENT line still pays the dwell,
        which is what the dwell was for.

        Leaving the dwell running (see `_on_xy`) is deliberate even though
        this method itself never clears anything: moving OFF the displayed
        line must still clear the preview on the dwell, not immediately,
        so that crossing a gap between two lines does not flicker the
        profile back to the working line and out again -- exactly the
        reason `_on_dwell` already routes its own "nothing hit" case
        through `clear_preview()` rather than clearing on every miss.
        """
        if self._marker is None or not self.session.is_open:
            return
        key = self.session.display_key
        if key is None or is_cut_key(key) != self._cut_mode:
            return  # a line in cut mode, or a cut in line mode: ignored (cut spec §4.3)
        tolerance = self.canvas.mapUnitsPerPixel() * self.HOVER_TOLERANCE_PX
        if self._cut_mode:
            geom = self._cut_geometries().get(key)
            if geom is None or geom.isEmpty():
                return
            near = self._nearest_on_cut(geom, point, tolerance)
            if near is None:
                return  # off this cut; the dwell decides what happens next
            column = self._cut_column(key, near)
            if column is None:
                return  # no source: no cursor to move
            index = column
        else:
            geom = self._geometries().get(key)
            if geom is None or geom.isEmpty():
                return
            sq_dist, index = geom.closestVertexWithContext(point)
            if index < 0 or sq_dist > tolerance * tolerance:
                return  # off this line; the dwell decides what happens next
        if key == self.session.current_key:
            self.session.set_trace(key, index)
        else:
            self.session.set_preview(key, index)

    def _on_dwell(self) -> None:
        try:
            # dispose()'s signal disconnect stops new xyCoordinates
            # emissions from reaching _on_xy, but a QTimer.timeout queued
            # before dispose() ran can still land after it -- the same
            # disposal sentinel _refresh() checks, since the canvas item
            # this slot's session writes would otherwise drive may already
            # be gone by the time it fires.
            if self._marker is None or self._band is None:
                return  # disposed
            point = self._last_point
            if point is None or not self.session.is_open:
                return
            hit = self._hit_test(point)
            if hit is None:
                # Clearing goes through the same dwell as previewing, so
                # crossing a gap between two lines does not flicker the
                # profile back to the working line and out again.
                self.session.clear_preview()
                return
            key, trace = hit
            if key == self.session.current_key:
                if trace < 0:
                    # A cut with no column to put a cursor on (no source): the
                    # pointer is still over the working cut, so any preview ends.
                    self.session.clear_preview()
                    return
                # The pointer is over the line already being worked on,
                # which is NOT a preview. The working line's cursor is
                # `current_trace`; routing it through `set_preview` would
                # give one line two sources of truth for one cursor, and
                # the map marker would then stop following a drag in the
                # profile. Any preview in progress ends here.
                self.session.clear_preview()
                self.session.set_trace(key, trace)
            else:
                self.session.set_preview(key, trace)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not preview the hovered line: {exc}", Qgis.MessageLevel.Critical)

    def eventFilter(self, _obj: QObject, event: Any) -> bool:  # noqa: N802 -- Qt's own name
        """Clear a stuck preview when the pointer leaves the canvas.

        Without this, nothing responds to the pointer leaving: a preview
        started near the canvas edge and then carried onto, say, the
        processing dock left the profile showing that line -- gain strip
        hidden, channel combo greyed -- until the pointer happened to come
        back over the map and a fresh dwell overwrote it. No wrong WRITE
        happens meanwhile (the banner stays up, which is the cue the spec
        asks for), but the view is stuck on a line nobody is pointing at
        any more.

        This is NOT the click interception the module docstring rules
        out. That prohibition is about adjudicating mouse BUTTON events
        against whatever map tool happens to be active -- one gesture,
        two claimants. `QEvent.Type.Leave` is not a click, is not a
        button event at all, and nothing else on the canvas is contesting
        it, so there is no adjudication to lose here.

        Installed on `canvas.viewport()`, not `canvas` itself (see the
        `installEventFilter` call in `__init__`). Verified by experiment
        against this Qt build (a QgsMapCanvas is a QGraphicsView, hence a
        QAbstractScrollArea): both the canvas widget and its viewport
        actually receive a real Enter/Leave pair when the pointer moves
        from inside the canvas to an entirely different dock -- Qt sends
        Enter/Leave to every widget between the old and new "under the
        pointer" leaf, ancestors included, not just the leaf itself. The
        viewport is still the right object to watch: it is inset from the
        canvas's own rect by that widget's 1px frame, and it is the
        viewport's own mouse tracking that `xyCoordinates` is built on, so
        a Leave here fires in the same instant `xyCoordinates` stops
        producing new positions -- filtering on `canvas` instead would
        leave a hairline gap (the pointer sitting in that 1px frame,
        still "in" the canvas, already producing no coordinates) where
        the preview would stay wrongly alive a moment longer.

        Stops the dwell too, not just clears the preview: a dwell already
        queued when the pointer left would otherwise fire right after and
        re-establish the very preview this just cleared.

        Returns `False` unconditionally: this only watches, it never
        consumes, so the event still reaches its ordinary handler.
        """
        try:
            if event.type() == QEvent.Type.Leave:
                self._dwell.stop()
                self._last_point = None
                self.session.clear_preview()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not clear the preview on pointer leave: {exc}", Qgis.MessageLevel.Critical)
        return False

    @staticmethod
    def _nearest_on_cut(
        geom: QgsGeometry, point: QgsPointXY, tolerance: float
    ) -> QgsPointXY | None:
        """The point on the cut nearest `point`, or None when it is further than `tolerance`.

        The nearest point on a segment, not the nearest vertex: a cut has a
        few vertices and a column every half cell between them.
        """
        sq_dist, nearest, _next, _side = geom.closestSegmentWithContext(point)
        if sq_dist < 0 or sq_dist > tolerance * tolerance:
            return None
        return QgsPointXY(nearest)

    def _hit_test(self, point: QgsPointXY) -> tuple[str, int] | None:
        if self._cut_mode:
            return self._hit_test_cuts(point)
        return self._hit_test_lines(point)

    def _hit_test_cuts(self, point: QgsPointXY) -> tuple[str, int] | None:
        """The (cut_key, column) under `point` in cut mode; the column is -1 with no source."""
        tolerance = self.canvas.mapUnitsPerPixel() * self.HOVER_TOLERANCE_PX
        best: tuple[float, str, QgsPointXY] | None = None
        for key, geom in self._cut_geometries().items():
            if geom.isEmpty():
                continue
            near = self._nearest_on_cut(geom, point, tolerance)
            if near is None:
                continue
            sq_dist = near.sqrDist(point)
            if best is None or sq_dist < best[0]:
                best = (sq_dist, key, near)
        if best is None:
            return None
        column = self._cut_column(best[1], best[2])
        return best[1], -1 if column is None else column

    def _hit_test_lines(self, point: QgsPointXY) -> tuple[str, int] | None:
        """The (line_key, trace) under `point`, or None if nothing is close
        enough. `point` is in canvas CRS, and so is the geometry cache.

        `closestVertexWithContext` returns a SQUARED distance, so the
        tolerance is squared to match rather than the distance rooted --
        getting this backwards silently widens the hit radius by 12x and
        is invisible to any test that hovers exactly on a line.

        Nearest *vertex* rather than nearest point on the segment: the
        vertex index is the trace index, which is the answer being asked
        for, and traces are centimetres apart, so the two differ by less
        than the pointer's own precision.
        """
        tolerance = self.canvas.mapUnitsPerPixel() * self.HOVER_TOLERANCE_PX
        limit = tolerance * tolerance
        best: tuple[float, str, int] | None = None
        for key, geom in self._geometries().items():
            if geom.isEmpty():
                continue
            sq_dist, index = geom.closestVertexWithContext(point)
            if index < 0 or sq_dist > limit:
                continue
            if best is None or sq_dist < best[0]:
                best = (sq_dist, key, index)
        return None if best is None else (best[1], best[2])

    def _rebind_layer(self) -> None:
        """Follow the selectable layers across rebuilds.

        A site reopen (`SiteLayers.detach()` clearing its registry, then
        `refresh()` rebuilding it -- the sequence `_on_site_opened` runs on
        every `site_closed`/`site_opened` pair) replaces the layer object
        outright: `ensure_tables()` only reuses `self.layers[name]` when
        the name is already present, and `detach()` empties that dict
        first. A plain `refresh()` on its own does not -- it truncates and
        refills the existing table in place -- so that path alone would
        not have caught a connection gone stale. A connection made once at
        construction and never renewed would point at a dead wrapper after
        such a reopen and promotion would silently stop working -- with no
        error, which is the worst kind of stop.

        M8: three layers, not one. `picks` and `marks` are rebound on the
        same signals and released by the same `dispose()`, because a
        reopen replaces all four layer objects together -- binding only
        `lines` across a reopen while leaving pick and mark navigation
        pointing at dead wrappers would fail exactly the way this method
        exists to prevent, just less visibly.
        """
        # Iterates `_selection_slots` itself -- the single source of
        # truth for which layers are selectable (see its own comment in
        # __init__) -- rather than looking each slot up by name from some
        # separate list: a name missing from `_selection_slots` would
        # raise `KeyError` here, and `dispose()` runs this same shape of
        # loop with a promise that nothing here may abort before its
        # scene-removal loop -- a `KeyError` would be exactly that
        # failure, just reached a different way than Item I4.
        for name, slot in self._selection_slots.items():
            old = self._bound.get(name)
            if old is not None and not sip.isdeleted(old):
                # Same two exceptions dispose() suppresses around this
                # same disconnect call, and for the same reason: a
                # RuntimeError from a wrapper that reports as not-deleted
                # but whose underlying C++ object is gone regardless must
                # not abort this method before the remaining layers are
                # bound below.
                with contextlib.suppress(TypeError, RuntimeError):
                    old.selectionChanged.disconnect(slot)
            layer = self._selectable_layer(name)
            self._bound[name] = layer
            if layer is not None:
                layer.selectionChanged.connect(slot)

    def _on_selection(self, *_: Any) -> None:
        """A preview becomes the working line when the user selects the
        line feature with QGIS's ordinary Select tool.

        No event filter, no tool of our own, no stolen clicks, and it
        composes with everything else QGIS does with selection. Promotion
        goes through `session.open_line` -- the same path the survey tree
        uses -- so opening from the map and opening from the tree cannot
        diverge.
        """
        try:
            layer = self._lines_layer()
            if layer is None or not self.session.is_open:
                return
            if self._applying_selection or self.layers.refilling_lines:
                # The panel's own selection being copied onto the map, or a refill
                # of the layer: neither is the user's gesture.
                return
            ids = layer.selectedFeatureIds()
            self._announce_selection(layer, ids)
            if len(ids) != 1:
                # A multi-selection has no single answer, and guessing one
                # is worse than doing nothing (spec §3.4). An empty
                # selection is the ordinary result of clicking empty map
                # and must not close the line the user is working on.
                return
            key = str(layer.getFeature(ids[0])["line_key"])
            if key in self.session.keys():  # noqa: SIM118 -- SiteSession.keys(), not a dict
                self.session.open_line(key)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not open the selected line: {exc}", Qgis.MessageLevel.Critical)

    def _announce_selection(self, layer: QgsVectorLayer, ids: list[int]) -> None:
        """Tell the Survey panel which lines the map now has selected (#57)."""
        features = [layer.getFeature(i) for i in ids]
        keys = [str(f["line_key"]) for f in features if f.isValid()]  # a stale id has none
        self.lines_selected.emit([k for k in keys if k in self.session.keys()])  # noqa: SIM118  # noqa: SIM118 -- SiteSession.keys()

    def select_lines(self, keys: list[str]) -> None:
        """Select exactly the features of `keys` on the `lines` layer, without
        announcing it or opening anything (#57). Keys with no feature (an
        unplaced line) are ignored. Features are looked up by `line_key` now:
        their ids change on every refill. Does nothing when the selection
        already is those features."""
        try:
            layer = self._lines_layer()
            if layer is None:
                return
            wanted = set(keys)
            ids = sorted(f.id() for f in layer.getFeatures() if str(f["line_key"]) in wanted)
            if sorted(layer.selectedFeatureIds()) == ids:
                return
            self._applying_selection += 1
            try:
                layer.selectByIds(ids)
            finally:
                self._applying_selection -= 1
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not select the lines on the map: {exc}", Qgis.MessageLevel.Critical)

    def _on_cut_selection(self, *_: Any) -> None:
        """Selecting a cut's feature opens it, as selecting a line opens the line."""
        try:
            layer = self._selectable_layer("cuts")
            if layer is None or not self.session.is_open:
                return
            ids = layer.selectedFeatureIds()
            if len(ids) != 1:
                return  # as `_on_selection`: no single answer, nothing to do
            key = str(layer.getFeature(ids[0])["cut_key"])
            if key in self.session.cut_keys():
                self.session.open_line(key)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not open the selected cut: {exc}", Qgis.MessageLevel.Critical)

    def _on_pick_selection(self, *_: Any) -> None:
        try:
            self._jump_to_feature("picks", "trace")
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not jump to the selected pick: {exc}", Qgis.MessageLevel.Critical)

    def _on_mark_selection(self, *_: Any) -> None:
        try:
            self._jump_to_feature("marks", "scan")
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not jump to the selected mark: {exc}", Qgis.MessageLevel.Critical)

    def _jump_to_feature(self, name: str, trace_field: str) -> None:
        """Open the selected feature's line and put the cursor on its
        trace (spec §3.4's closing promise, and §4.4 for marks).

        `open_line` first, `set_trace` second, and not the other way
        round: `set_trace` structurally ignores a key that is not
        `current_key`, so a trace set before the promotion would be
        silently dropped. That ordering is the whole reason this is one
        method rather than two call sites.

        Promotion goes through `session.open_line`, the same path the
        survey tree and the `lines` layer already use, so no two ways of
        opening a line can diverge.
        """
        layer = self._selectable_layer(name)
        if layer is None or not self.session.is_open:
            return
        ids = layer.selectedFeatureIds()
        if len(ids) != 1:
            # A multi-selection has no single answer, and guessing one is
            # worse than doing nothing (spec §3.4). An empty selection is
            # the ordinary result of clicking empty map and must not
            # close the line the user is working on.
            return
        feature = layer.getFeature(ids[0])
        key = str(feature["line_key"])
        if is_cut_key(key):
            self._jump_to_cut_pick(key, feature)
            return
        if key not in self.session.keys():  # noqa: SIM118 -- SiteSession.keys(), not a dict
            # Reachable by design, not just corruption: `remove_line`
            # deliberately leaves a line's picks and marks in place
            # rather than deleting authored data along with the line
            # that produced it, so selecting one of those orphans is an
            # ordinary consequence of removing a line, not a bug.
            # Returning bare here would be the same "silence is
            # indistinguishable from success" complaint this milestone
            # fixed for a refused pick write (`write_pick` logs when a
            # line cannot be placed) -- a click that visibly selected a
            # feature and then did nothing looks exactly like a working
            # jump that happened to land nowhere.
            _log(f"the selected {name[:-1]} names line {key!r}, which is no longer in the site")
            return
        self.session.open_line(key)
        trace = feature[trace_field]
        if trace == NULL:
            # `picks` is editable, so a hand-digitised row can carry a
            # line_key and nothing else. Opening its line is still the
            # right answer; `int(NULL)` raises, and this runs in a slot.
            return
        self.session.set_trace(key, int(trace))

    def _jump_to_cut_pick(self, key: str, feature: Any) -> None:
        """Select a cut's pick: open the cut and put the cursor on the column
        its distance falls on now (cut spec §4.5, call 12). A pick whose cut
        is gone says so and opens nothing (call 3)."""
        if key not in self.session.cut_keys():
            if self.on_info is not None:
                self.on_info(CUT_GONE_TEXT)
            return
        self.session.open_line(key)
        distance = feature["distance_m"]
        if distance == NULL or self._sections is None:
            return  # opening the cut is still the right answer
        column = self._sections.column_at(key, float(distance))
        if column is not None:
            self.session.set_trace(key, column)

    # ---- drawing ----------------------------------------------------------
    def _on_lines_changed(self, *_: Any) -> None:
        try:
            if self._marker is None or self._band is None:
                # disposed. Without this, a lines/grids/site signal landing
                # after dispose() would call _rebind_layer() again and
                # reconnect selectionChanged, silently undoing dispose()'s
                # own unbind and letting a disposed link start promoting
                # again -- the same class of leak _on_dwell and _refresh
                # already guard against below.
                return
            self._rebind_layer()
            self._invalidate()
            self._refresh()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not rebuild the map link: {exc}", Qgis.MessageLevel.Critical)

    def _on_session_changed(self, *_: Any) -> None:
        try:
            self._refresh()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not update the map link: {exc}", Qgis.MessageLevel.Critical)

    def _refresh(self) -> None:
        """Redraw both items from the session, whatever changed.

        Every signal lands here rather than each one updating its own item:
        the marker and the band both depend on which line is displayed AND
        on whether that line is a preview, so per-signal updates would have
        to re-derive the same answer in four places and could disagree.
        """
        if self._marker is None or self._band is None:
            return  # disposed
        key = self.session.display_key if self.session.is_open else None
        if key is None:
            self._marker.setVisible(False)
            self._band.reset(QgsWkbTypes.LineGeometry)
            return
        # `preview_key == current_key` is reachable -- the session allows
        # it and emits for it -- and it means the pointer is over the line
        # already being worked on, which is not a preview at all. This
        # module's own `_on_dwell` never produces that state (it routes a
        # hover over the working line through `clear_preview` + `set_trace`
        # instead, per Ruling 12), but `set_preview` is public and any
        # other caller can still reach it, so this stays defensive rather
        # than dead: testing `preview_key is not None` alone would blank
        # that line's own selection band the moment such a call landed.
        # ProfileDock reaches the same `preview_key == current_key` case in
        # its own `_on_preview_changed` (it takes the `_exit_preview()`
        # branch there, since a preview only ever ENTERS when
        # `key != self._working_key`) -- but the two do NOT agree on what
        # to show, deliberately: `_exit_preview()` leaves the cursor at
        # `current_trace`, not the fresher `preview_trace` this method
        # draws the marker at (verified directly: `set_preview(current_key,
        # 30)` on a line whose `current_trace` was 5 puts the map marker on
        # trace 30 and leaves the profile's cursor on trace 5). That is not
        # a bug to fix here: nothing on the hover path that drives this in
        # practice (`_on_dwell` above) ever calls `set_preview` with
        # `key == current_key` -- it always routes that case through
        # `clear_preview()` + `set_trace()` instead -- so this divergence
        # is reachable only by a caller that invokes
        # `session.set_preview(current_key, ...)` directly, which nothing
        # in this plugin does today.
        previewing = self.session.preview_key not in (None, self.session.current_key)
        if previewing:
            self._set_marker(key, self.session.preview_trace)
            # A preview has no selection of its own, and the working
            # line's selection belongs to a line that is not on screen.
            self._band.reset(QgsWkbTypes.LineGeometry)
            return
        # Not a preview, but the pointer can still be sitting on the
        # working line itself (preview_key == current_key == key): that is
        # a live mouse position, strictly fresher than whatever trace
        # navigation last set, so prefer it for the marker. session.py
        # guarantees preview_trace == -1 whenever preview_key is None, so
        # this one fallback also covers "no hover at all" -> current_trace,
        # same as before. The band is unaffected either way -- it is
        # always the working line's own selection here.
        trace = self.session.preview_trace
        if trace < 0:
            # set_preview(key) defaults trace to -1. On the working line
            # current_trace is still a real answer, so fall back to it
            # rather than hiding a cursor we know the position of.
            trace = self.session.current_trace
        self._set_marker(key, trace)
        self._set_band(key, *self.session.selection)

    def _set_marker(self, key: str, trace: int) -> None:
        assert self._marker is not None
        if is_cut_key(key):
            # The column's own world position (plan call 9); with no section
            # there is no column, so no cursor.
            columns = self._cut_columns(key) if trace >= 0 else None
            if columns is None or trace >= len(columns):
                self._marker.setVisible(False)
                return
            self._marker.setCenter(columns[trace])
            self._marker.setVisible(True)
            return
        geom = self._geometries().get(key)
        if geom is None or trace < 0 or trace >= self._n_vertices(geom):
            self._marker.setVisible(False)
            return
        self._marker.setCenter(QgsPointXY(geom.vertexAt(trace)))
        self._marker.setVisible(True)

    def _set_band(self, key: str, start: int, end: int) -> None:
        assert self._band is not None
        if is_cut_key(key):
            columns = self._cut_columns(key) if start >= 0 and end >= 0 else None
            span = None if columns is None else _clamped_span(start, end, len(columns))
            if columns is None or span is None or span[0] == span[1]:
                # Nothing to draw; one column is a point, and a band needs a segment.
                self._band.reset(QgsWkbTypes.LineGeometry)
                return
            picked = columns[span[0] : span[1] + 1]
            self._band.setToGeometry(QgsGeometry.fromPolylineXY(picked), None)
            return
        geom = self._geometries().get(key)
        span = None
        if geom is not None and start >= 0 and end >= 0:
            span = _clamped_span(start, end, self._n_vertices(geom))
        if geom is None or span is None:
            self._band.reset(QgsWkbTypes.LineGeometry)
            return
        points = [QgsPointXY(geom.vertexAt(i)) for i in range(span[0], span[1] + 1)]
        # layer=None: the cache is already in canvas CRS, so asking for a
        # transform here would apply one twice.
        self._band.setToGeometry(QgsGeometry.fromPolylineXY(points), None)

    @staticmethod
    def _n_vertices(geom: QgsGeometry) -> int:
        part = geom.constGet()
        return 0 if part is None else int(part.numPoints())

    # ---- teardown ---------------------------------------------------------
    def dispose(self) -> None:
        """Take both canvas items back off the scene, for good.

        Item I4 in Plan 2's final fix round: a QgsMapCanvasItem is owned by
        the canvas's QGraphicsScene, not by the Python wrapper, so dropping
        the reference leaks the item for the life of the QGIS session --
        the objects implicated in a shutdown segfault "once enough of them
        pile up alongside a QgsMapCanvas".

        Idempotent, because more than one finaliser can reach the same
        link. `item.scene()` rather than `self.canvas.scene()`: it removes
        the item from whatever scene actually holds it, and does not
        assume the canvas is still alive.

        Stopping the dwell timer is not enough on its own: the
        `canvas.xyCoordinates` connection made in `__init__` outlives
        disposal and would otherwise restart the timer on the very next
        mouse move, so it is disconnected here too. `disconnect()` raises
        `TypeError` rather than no-op on a connection that is already
        gone (a second `dispose()` call, or one made after the canvas
        itself tore its signals down) -- idempotency needs that caught,
        the same way the item removal below tolerates being called twice.
        Each selectable layer's `selectionChanged` connection (see
        `_rebind_layer`) is released the same way, so disposal stops the
        link promoting as well as drawing. The Leave-event filter
        installed on `canvas.viewport()` (see `eventFilter`) is removed
        the same way too: left in place, it would go on calling
        `session.clear_preview()` after disposal -- `session` is not
        something this method tears down, so that call would still land
        and could clear a preview that some other, still-live part of the
        plugin has since taken an interest in.

        That disconnect is itself guarded, in layers, because this
        method's own promise above -- it "does not assume the canvas is
        still alive" -- has to hold for `self.canvas` too, not just for
        the items: `sip.isdeleted` catches the cheap common case, a
        `TypeError` from `sip.isdeleted` itself means `self.canvas` is
        not even a sip-wrapped object any more (treated the same as
        "gone" -- this is the shape a test double standing in for an
        unreachable canvas takes), and `RuntimeError` is suppressed
        around the disconnect call for a wrapper that reports as
        not-deleted but whose underlying C++ object is gone regardless.
        In every case, a canvas that cannot be reached must never abort
        this method before the scene-removal loop below runs -- that
        would leave `_marker` and `_band` on the scene forever, which is
        exactly the Item I4 leak this method exists to prevent.
        """
        self._dwell.stop()
        try:
            canvas_gone = sip.isdeleted(self.canvas)
        except TypeError:
            canvas_gone = True
        if not canvas_gone:
            with contextlib.suppress(TypeError, RuntimeError):
                self.canvas.xyCoordinates.disconnect(self._on_xy)
            with contextlib.suppress(TypeError, RuntimeError):
                self.canvas.viewport().removeEventFilter(self)
        self.set_sections(None)
        # The selectable layers are rebound across every site reopen (see
        # _rebind_layer), so disposal has to release whichever instances
        # are currently bound -- guarded the same way as the canvas above,
        # and for the same reason: nothing here may abort before the
        # scene-removal loop below. Iterates `_selection_slots` itself,
        # the single source of truth for which layers are selectable (see
        # its own comment in __init__), rather than looking each slot up
        # by name from some separate list -- that could raise `KeyError`
        # for a name the two disagreed about, which would abort this
        # method before `_marker`/`_band` come off the scene -- the Item
        # I4 leak this method exists to prevent.
        for name, slot in self._selection_slots.items():
            layer = self._bound.get(name)
            self._bound[name] = None
            if layer is not None and not sip.isdeleted(layer):
                with contextlib.suppress(TypeError, RuntimeError):
                    layer.selectionChanged.disconnect(slot)
        items, self._marker, self._band = (self._marker, self._band), None, None
        for item in items:
            if item is None or sip.isdeleted(item):
                continue
            scene = item.scene()
            if scene is not None:
                # removeItem() hands ownership back to us, so dropping the
                # last reference (done above) is what actually frees it.
                scene.removeItem(item)
