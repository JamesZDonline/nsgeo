"""Where a site is on the map, for Open site... and New site (#205).

`site_extent` is the union of the site's grid footprints and GPS tracks,
moved from each one's own CRS into the canvas's; `zoom_to_site` shows it,
with a small margin. Only the plugin's two explicit actions call this: a
QGIS project that restores a site keeps the view it was saved with (#78).
"""

from __future__ import annotations

import numpy as np
from nsgeo.geometry import TrackPlacement
from nsgeo.model import Site
from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransformContext,
    QgsRectangle,
    QgsUnitTypes,
)

from nsgeo_qgis.site_geometry import EDGE_POINTS, transform_points

#: The margin around the site, as a share of its larger side, on each side.
MARGIN = 0.1
#: The least margin, in metres, so a single short line is not shown edge to edge.
MIN_MARGIN_M = 1.0


def _grid_outline(grid) -> np.ndarray:
    """A grid's outline in its own CRS, `EDGE_POINTS` a side: an edge moved
    into a neighbouring zone is not quite straight."""
    t = np.linspace(0.0, 1.0, EDGE_POINTS + 1)
    w, h = grid.size_x, grid.size_y
    local = np.concatenate(
        [
            np.column_stack([t * w, np.zeros_like(t)]),
            np.column_stack([np.full_like(t, w), t * h]),
            np.column_stack([t * w, np.full_like(t, h)]),
            np.column_stack([np.zeros_like(t), t * h]),
        ]
    )
    return np.asarray(grid.to_world(local), dtype=float)


def site_extent(
    site: Site, target: QgsCoordinateReferenceSystem, context: QgsCoordinateTransformContext
) -> QgsRectangle | None:
    """The bounds of `site`'s grids and GPS tracks in `crs`, or None when it has neither.

    A tape line lies on its grid, so only a GPS line adds anything. One that
    cannot be placed (`Line.trace_coords` raises ValueError) is left out, as
    the map leaves it out. A transform that cannot be made raises, as
    `transform_points` does. The least margin is a metre, in `target`'s
    units: a degree of margin would leave a site a speck in EPSG:4326.
    """
    crs = target.authid() or target.toWkt()
    parts: list[np.ndarray] = []
    for grid in site.grids:
        parts.append(transform_points(_grid_outline(grid), grid.crs, crs, context))
    frames = site.frames
    for line in site.lines:
        placement = line.placement
        if not isinstance(placement, TrackPlacement):
            continue
        try:
            xy = np.asarray(line.trace_coords(frames), dtype=float)
        except ValueError:
            continue
        parts.append(transform_points(xy, placement.crs, crs, context))
    if not parts:
        return None
    points = np.concatenate(parts)
    points = points[np.isfinite(points).all(axis=1)]
    if not len(points):
        return None
    xmin, ymin = points.min(axis=0)
    xmax, ymax = points.max(axis=0)
    least = MIN_MARGIN_M * QgsUnitTypes.fromUnitToUnitFactor(
        Qgis.DistanceUnit.Meters, target.mapUnits()
    )
    pad = max(MARGIN * max(xmax - xmin, ymax - ymin), least)
    return QgsRectangle(xmin - pad, ymin - pad, xmax + pad, ymax + pad)


def zoom_to_site(canvas, site: Site, context: QgsCoordinateTransformContext) -> bool:
    """Show `site` on `canvas`. False, with the view left alone, when there is
    nothing to show, or when the canvas has no CRS to move the site into."""
    target = canvas.mapSettings().destinationCrs()
    if not target.isValid():
        return False
    extent = site_extent(site, target, context)
    if extent is None:
        return False
    canvas.setExtent(extent)
    canvas.refresh()
    return True
