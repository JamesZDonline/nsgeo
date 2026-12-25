"""The QGIS project's rasters as sources of ground heights (spec §6.2).

`raster_choices` lists the layers a grid's ground can be read from, and
`open_raster` turns the one a setting names into the core's `RasterReader`.
Only one-band files on this machine are ever read: a layer served over a
network is listed with the reason it cannot be chosen, and nothing is asked
of its server. A raster is matched by its file path only (P7), so a
same-named file elsewhere is never used in its place.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from nsgeo.elevation import ElevationSetting
from nsgeo.ground import RasterReader, bilinear, nearest_within
from osgeo import gdal
from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsLineString,
    QgsProject,
    QgsRasterLayer,
    QgsRectangle,
)

from nsgeo_qgis.plugin_parts.exported_layers import norm_path
from nsgeo_qgis.slices_plan import slice_dir_pid

NOT_A_FILE = "save it as a file first"
NO_CRS = "it has no coordinate system"

#: A block of more cells than this is read as two halves of the points.
_MAX_CELLS = 4_000_000
#: GDAL drivers and file prefixes that fetch from a server.
_NETWORK_DRIVERS = frozenset({"DAAS", "EEDAI", "HTTP", "OGCAPI", "PLMOSAIC", "WCS", "WMS", "WMTS"})
_NETWORK_PATHS = ("/vsicurl", "/vsis3", "/vsigs", "/vsiaz", "/vsiadls", "/vsioss", "/vsiswift")


@dataclass(frozen=True)
class RasterChoice:
    layer_id: str
    name: str
    path: str
    problem: str  # "" when it can be chosen
    stated_unit: str  # a key of `nsgeo.elevation.UNITS`, or "" when not stated
    datum: str  # "" when not stated


def stated_unit(text: str) -> str:
    """The unit a band's unit label names, or "" for one that names none."""
    words = " ".join(text.lower().replace("_", " ").replace("-", " ").split())
    if words in ("us survey foot", "us survey feet", "us survey ft", "us ft", "ftus", "foot us"):
        return "us-ft"
    if words in ("m", "metre", "metres", "meter", "meters"):
        return "m"
    if words in ("ft", "foot", "feet"):
        return "ft"
    return ""


def _vertical(crs: QgsCoordinateReferenceSystem) -> tuple[str, str]:
    """The unit and datum a compound CRS states for heights, or ("", "")."""
    vertical = crs.verticalCrs()
    if not vertical.isValid():
        return "", ""
    units = {
        Qgis.DistanceUnit.Meters: "m",
        Qgis.DistanceUnit.Feet: "ft",
        Qgis.DistanceUnit.FeetUSSurvey: "us-ft",
    }
    return units.get(vertical.mapUnits(), ""), vertical.description()


def _is_network(text: str) -> bool:
    return text.startswith(("http://", "https://", "ftp://")) or any(
        prefix in text for prefix in _NETWORK_PATHS
    )


def _choice(layer: QgsRasterLayer) -> RasterChoice | None:
    """How `layer` is listed, or None when it is not."""
    source = layer.source()
    path = source.split("|")[0]
    refused = RasterChoice(layer.id(), layer.name(), path, NOT_A_FILE, "", "")
    # A network layer is known by its provider and path, before anything that could
    # ask its server for something.
    if layer.providerType() != "gdal" or _is_network(path):
        return refused
    if not layer.isValid() or layer.bandCount() != 1:
        return None
    if any(slice_dir_pid(part) is not None for part in Path(path).parts):
        return None  # a Slices preview
    if not Path(path).is_file():
        return refused
    with gdal.ExceptionMgr(useExceptions=True):
        try:
            dataset = gdal.Open(path)
            # A local file can still be a description of a server, or a VRT over one.
            network = dataset.GetDriver().ShortName in _NETWORK_DRIVERS or any(
                _is_network(name) for name in dataset.GetFileList() or ()
            )
            band = dataset.GetRasterBand(1)
            tags = [*dataset.GetMetadata(), *band.GetMetadata()]
            unit = stated_unit(band.GetUnitType() or "")
        except RuntimeError:
            return None
        finally:
            band = dataset = None
    if network:
        return refused
    if any(tag.startswith("NSGEO_") for tag in tags):
        return None  # nsgeo's own slice, mag and export layers
    vertical_unit, datum = _vertical(layer.crs())
    problem = "" if layer.crs().isValid() else NO_CRS
    return RasterChoice(layer.id(), layer.name(), path, problem, vertical_unit or unit, datum)


def raster_choices(project: QgsProject) -> list[RasterChoice]:
    """The project's raster layers that a ground could come from, by name."""
    found = [
        _choice(layer)
        for layer in project.mapLayers().values()
        if isinstance(layer, QgsRasterLayer)
    ]
    return sorted((c for c in found if c is not None), key=lambda c: (c.name.lower(), c.layer_id))


def open_raster(project: QgsProject, setting: ElevationSetting) -> RasterReader | None:
    """The reader for `setting`'s raster, or None when no usable layer has its path."""
    if not setting.raster_path:
        return None
    wanted = norm_path(setting.raster_path)
    for choice in raster_choices(project):
        if not choice.problem and norm_path(choice.path) == wanted:
            return _reader(project, choice.layer_id)
    return None


def _transformed(
    transform: QgsCoordinateTransform,
    points: np.ndarray,
    direction: Qgis.TransformDirection = Qgis.TransformDirection.Forward,
) -> np.ndarray:
    line = QgsLineString(points[:, 0].tolist(), points[:, 1].tolist())
    line.transform(transform, direction)
    return np.array([(line.xAt(i), line.yAt(i)) for i in range(line.numPoints())]).reshape(-1, 2)


def _reader(project: QgsProject, layer_id: str) -> RasterReader:
    def read(points: np.ndarray, crs: str, fill_m: float) -> tuple[np.ndarray, np.ndarray]:
        layer = project.mapLayer(layer_id)
        if not isinstance(layer, QgsRasterLayer):
            raise ValueError("the raster is no longer in the project")
        transform = QgsCoordinateTransform(
            QgsCoordinateReferenceSystem(crs),
            # A compound CRS would also change the heights.
            layer.crs().horizontalCrs(),
            project.transformContext(),
        )
        return _read(layer, transform, np.asarray(points, dtype=float), fill_m)

    return read


def _read(
    layer: QgsRasterLayer,
    transform: QgsCoordinateTransform,
    points: np.ndarray,
    fill_m: float,
) -> tuple[np.ndarray, np.ndarray]:
    heights = np.full(len(points), np.nan)
    filled = np.zeros(len(points), dtype=bool)
    if not len(points):
        return heights, filled
    at = _transformed(transform, points)
    # The points moved by the fill distance each way, in the raster's CRS: how far
    # the block reaches beyond them, whatever units the raster's CRS has.
    by_east, by_north = (
        np.max(
            [np.abs(_transformed(transform, points + sign * step) - at) for sign in (1, -1)],
            axis=0,
        )
        for step in (np.array([fill_m, 0.0]), np.array([0.0, fill_m]))
    )
    reach = np.hypot(by_east, by_north).max(axis=0)
    dx, dy = layer.rasterUnitsPerPixelX(), layer.rasterUnitsPerPixelY()
    extent = layer.extent()
    west, north = extent.xMinimum(), extent.yMaximum()
    low, high = at.min(axis=0) - reach, at.max(axis=0) + reach
    # Snapped to whole cells, so the block holds the raster's own cells.
    first_col = max(int(np.floor((low[0] - west) / dx)) - 1, 0)
    last_col = min(int(np.ceil((high[0] - west) / dx)) + 1, layer.width())
    first_row = max(int(np.floor((north - high[1]) / dy)) - 1, 0)
    last_row = min(int(np.ceil((north - low[1]) / dy)) + 1, layer.height())
    n_cols, n_rows = last_col - first_col, last_row - first_row
    if n_cols <= 0 or n_rows <= 0:
        return heights, filled
    if n_cols * n_rows > _MAX_CELLS and len(points) > 1:
        half = len(points) // 2
        parts = [_read(layer, transform, p, fill_m) for p in (points[:half], points[half:])]
        return (
            np.concatenate([h for h, _ in parts]),
            np.concatenate([f for _, f in parts]),
        )
    block_west, block_north = west + first_col * dx, north - first_row * dy
    block = layer.dataProvider().block(
        1,
        QgsRectangle(block_west, block_north - n_rows * dy, block_west + n_cols * dx, block_north),
        n_cols,
        n_rows,
    )
    if not block.isValid():
        raise ValueError(block.error().summary() or "its cells could not be read")
    if not block.hasNoDataValue():
        block.convert(Qgis.DataType.Float64)
        block.setNoDataValue(np.nan)
        block.applyNoDataValues(layer.dataProvider().userNoDataValues(1))
    cells = np.ma.filled(np.ma.asarray(block.as_numpy(), dtype=float), np.nan)
    cols = (at[:, 0] - block_west) / dx - 0.5
    rows = (block_north - at[:, 1]) / dy - 0.5
    heights = bilinear(cells, cols, rows)
    missing = ~np.isfinite(heights)
    if not missing.any():
        return heights, filled

    # Only the cells that could be near enough to a trace without a height.
    near = np.zeros(cells.shape, dtype=bool)
    span_col, span_row = int(np.ceil(reach[0] / dx)) + 1, int(np.ceil(reach[1] / dy)) + 1
    for col, row in {(int(round(c)), int(round(r))) for c, r in zip(cols[missing], rows[missing])}:
        near[
            max(row - span_row, 0) : max(row + span_row + 1, 0),
            max(col - span_col, 0) : max(col + span_col + 1, 0),
        ] = True
    good_rows, good_cols = np.nonzero(near & np.isfinite(cells))
    if not good_rows.size:
        return heights, filled
    centers = np.column_stack(
        [block_west + (good_cols + 0.5) * dx, block_north - (good_rows + 0.5) * dy]
    )
    # Back in the points' CRS, so the fill distance is in meters.
    centers = _transformed(transform, centers, Qgis.TransformDirection.Reverse)
    heights[missing] = nearest_within(points[missing], centers, cells[good_rows, good_cols], fill_m)
    filled[missing] = np.isfinite(heights[missing])
    return heights, filled
