"""Reading ground heights from the project's rasters (M20, #216)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from nsgeo.elevation import ElevationSetting
from osgeo import gdal, osr
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsPointXY,
    QgsProject,
    QgsRasterLayer,
    QgsRasterRange,
)

GRID_CRS = "EPSG:32616"
#: The plane the test rasters hold, over a 20 x 20 m patch at (500, 700).
WEST, NORTH, SIZE = 500.0, 720.0, 20.0


def plane(x, y):
    return 100.0 + 0.08 * (np.asarray(x) - WEST) + 0.05 * (np.asarray(y) - 700.0)


def points(n: int = 200, *, margin: float = 2.0) -> np.ndarray:
    rng = np.random.default_rng(1)
    return rng.uniform(
        (WEST + margin, 700.0 + margin), (WEST + SIZE - margin, NORTH - margin), (n, 2)
    )


def _transform(src: str, dst: str) -> QgsCoordinateTransform:
    return QgsCoordinateTransform(
        QgsCoordinateReferenceSystem(src), QgsCoordinateReferenceSystem(dst), QgsProject.instance()
    )


def tilted_dem(
    path: Path,
    *,
    crs: str = GRID_CRS,
    cell: float = 1.0,
    holes: tuple = (),
    unit: str = "",
    nodata: float = -999999.0,
    declared: bool = True,
    bands: int = 1,
    tags: dict | None = None,
) -> Path:
    """A float32 GeoTIFF in `crs` holding `plane` of each cell center's place in
    the grid CRS. `cell` is in `crs`'s own units; `holes` are (col, row) cells
    without data, which the file says only when `declared`."""
    if crs == GRID_CRS:
        xs, ys = (WEST, WEST + SIZE), (700.0, NORTH)
    else:
        to = _transform(GRID_CRS, crs.split("+")[0])
        corners = [
            to.transform(QgsPointXY(x, y)) for x in (WEST, WEST + SIZE) for y in (700.0, NORTH)
        ]
        xs = (min(c.x() for c in corners), max(c.x() for c in corners))
        ys = (min(c.y() for c in corners), max(c.y() for c in corners))
    cols = int(np.ceil((xs[1] - xs[0]) / cell))
    rows = int(np.ceil((ys[1] - ys[0]) / cell))
    cx, cy = np.meshgrid(
        xs[0] + (np.arange(cols) + 0.5) * cell, ys[1] - (np.arange(rows) + 0.5) * cell
    )
    if crs == GRID_CRS:
        gx, gy = cx, cy
    else:
        back = _transform(crs.split("+")[0], GRID_CRS)
        at = [back.transform(QgsPointXY(x, y)) for x, y in zip(cx.ravel(), cy.ravel())]
        gx = np.array([p.x() for p in at]).reshape(cx.shape)
        gy = np.array([p.y() for p in at]).reshape(cy.shape)
    values = plane(gx, gy).astype(np.float32)
    for col, row in holes:
        values[row, col] = nodata
    ds = gdal.GetDriverByName("GTiff").Create(str(path), cols, rows, bands, gdal.GDT_Float32)
    ds.SetGeoTransform((xs[0], cell, 0.0, ys[1], 0.0, -cell))
    if crs:
        srs = osr.SpatialReference()
        srs.SetFromUserInput(crs)
        ds.SetProjection(srs.ExportToWkt())
    for i in range(1, bands + 1):
        band = ds.GetRasterBand(i)
        if declared:
            band.SetNoDataValue(nodata)
        band.WriteArray(values)
        if unit:
            band.SetUnitType(unit)
    if tags:
        ds.SetMetadata(tags)
    ds = None
    return path


@pytest.fixture
def project(qgis_app):
    project = QgsProject.instance()
    project.clear()
    yield project
    project.clear()


def add(project: QgsProject, source, name: str = "Hill DEM", provider: str = "gdal"):
    layer = QgsRasterLayer(str(source), name, provider)
    project.addMapLayer(layer)
    return layer


def reader(project: QgsProject, path: Path):
    from nsgeo_qgis.elevation_rasters import open_raster

    found = open_raster(project, ElevationSetting(raster_path=str(path)))
    assert found is not None
    return found


def test_the_reader_matches_the_plane(project, tmp_path):
    dem = tilted_dem(tmp_path / "dem.tif")
    add(project, dem)
    at = points()

    heights, filled = reader(project, dem)(at, GRID_CRS, 2.0)

    assert np.abs(heights - plane(at[:, 0], at[:, 1])).max() < 0.001
    assert not filled.any()


#: A 3 x 3 cell hole: columns 8-10 and rows 8-10, so x 508-511 and y 709-712.
HOLE = tuple((c, r) for c in (8, 9, 10) for r in (8, 9, 10))


def test_a_hole_takes_the_nearest_good_cell_within_the_distance(project, tmp_path):
    dem = tilted_dem(tmp_path / "dem.tif", holes=HOLE)
    add(project, dem)
    read = reader(project, dem)
    middle = np.array([[509.5, 710.5]])  # 2 m from the nearest good cell center

    heights, filled = read(middle, GRID_CRS, 2.0)
    assert np.isfinite(heights).all() and filled.all()
    heights, filled = read(middle, GRID_CRS, 0.5)
    assert np.isnan(heights).all() and not filled.any()

    past = np.array([[WEST + SIZE + 1.5, 705.5]])  # 2 m past the last cell center
    heights, filled = read(past, GRID_CRS, 2.0)
    assert heights == pytest.approx(plane(WEST + SIZE - 0.5, 705.5), abs=0.001)
    assert filled.all()
    heights, filled = read(past, GRID_CRS, 1.0)
    assert np.isnan(heights).all() and not filled.any()


def test_a_no_data_value_set_in_qgis_is_a_hole(project, tmp_path):
    dem = tilted_dem(tmp_path / "dem.tif", holes=HOLE, nodata=-9999.0, declared=False)
    layer = add(project, dem)
    layer.dataProvider().setUserNoDataValue(1, [QgsRasterRange(-9999.0, -9999.0)])
    read = reader(project, dem)
    at = np.array([[509.5, 710.5], [507.9, 710.5]])  # in the hole, and beside it

    heights, filled = read(at, GRID_CRS, 2.0)

    assert np.abs(heights - plane(at[:, 0], at[:, 1])).max() < 0.2
    assert filled.tolist() == [True, False]
    heights, _ = read(at[:1], GRID_CRS, 0.5)
    assert np.isnan(heights).all()


def test_ground_at_zero_is_a_height_where_no_value_is_declared(project, tmp_path):
    dem = tilted_dem(tmp_path / "dem.tif", holes=HOLE, nodata=0.0, declared=False)
    add(project, dem)

    heights, filled = reader(project, dem)(np.array([[509.5, 710.5]]), GRID_CRS, 2.0)

    assert heights.tolist() == [0.0] and not filled.any()


@pytest.mark.parametrize("declared", [True, False], ids=["no-data value", "none declared"])
def test_cells_that_cannot_be_read_are_an_error_not_a_ground(project, tmp_path, declared):
    dem = tilted_dem(tmp_path / "dem.tif", cell=0.1, declared=declared)
    with dem.open("r+b") as file:
        file.truncate(dem.stat().st_size // 4)
    add(project, dem)
    read = reader(project, dem)

    with pytest.raises(ValueError, match="."):
        read(np.array([[510.0, 702.0]]), GRID_CRS, 2.0)


def test_the_fill_reaches_its_whole_distance_in_a_turned_crs(project, tmp_path):
    # Polar stereographic, whose axes are turned 45 degrees against the grid's here.
    crs = (
        "+proj=stere +lat_0=90 +lat_ts=70 +lon_0=-132 +k=1 +x_0=0 +y_0=0 "
        "+datum=WGS84 +units=m +no_defs"
    )
    to = QgsCoordinateTransform(
        QgsCoordinateReferenceSystem(GRID_CRS),
        QgsCoordinateReferenceSystem.fromProj(crs),
        QgsProject.instance(),
    )
    at = np.array([[500000.0, 7800000.0]])
    here = to.transform(QgsPointXY(*at[0]))
    east = to.transform(QgsPointXY(at[0, 0] + 1.0, at[0, 1]))
    assert abs(east.x() - here.x()) == pytest.approx(abs(east.y() - here.y()), rel=0.05)
    # Data only in one column of 0.5 m cells, 9 m along the raster's own x axis.
    cells = np.full((81, 81), -9999.0, dtype=np.float32)
    cells[:, 40 + 18] = 55.0
    path = tmp_path / "turned.tif"
    ds = gdal.GetDriverByName("GTiff").Create(str(path), 81, 81, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((here.x() - 20.25, 0.5, 0.0, here.y() + 20.25, 0.0, -0.5))
    srs = osr.SpatialReference()
    srs.SetFromUserInput(crs)
    ds.SetProjection(srs.ExportToWkt())
    ds.GetRasterBand(1).SetNoDataValue(-9999.0)
    ds.GetRasterBand(1).WriteArray(cells)
    ds = None
    add(project, path)
    read = reader(project, path)

    heights, filled = read(at, GRID_CRS, 10.0)
    assert heights.tolist() == [55.0] and filled.all()
    heights, filled = read(at, GRID_CRS, 8.0)
    assert np.isnan(heights).all() and not filled.any()


@pytest.mark.parametrize(
    ("crs", "cell"), [("EPSG:32617", 1.0), ("EPSG:4326", 1e-5)], ids=["another", "degrees"]
)
def test_a_raster_in_another_crs_agrees_and_fills_in_meters(project, tmp_path, crs, cell):
    dem = tilted_dem(tmp_path / "dem.tif", crs=crs, cell=cell)
    add(project, dem)
    read = reader(project, dem)
    at = points(margin=4.0)

    heights, filled = read(at, GRID_CRS, 2.0)

    assert np.abs(heights - plane(at[:, 0], at[:, 1])).max() < 0.02
    assert not filled.any()
    # East of the raster, which covers the patch and no more than a cell or two
    # beyond it (its rows are turned against the grid's).
    edge = np.array([[WEST + SIZE, 710.0]])
    step = np.arange(0.0, 30.0, 0.25)
    past = edge + np.column_stack([step, np.zeros(step.size)])
    heights, filled = read(past, GRID_CRS, 2.0)
    first_filled = step[filled][0]
    last_known = step[np.isfinite(heights)][-1]
    # The last good cell center is at most a cell before the first filled trace.
    assert 1.0 <= last_known - first_filled <= 3.5


def test_what_is_listed(project, tmp_path):
    from nsgeo_qgis.elevation_rasters import raster_choices
    from nsgeo_qgis.slices_plan import slice_dir_prefix

    add(project, tilted_dem(tmp_path / "dem.tif"), "good")
    add(project, tilted_dem(tmp_path / "rgb.tif", bands=3), "three bands")
    add(project, tilted_dem(tmp_path / "ours.tif", tags={"NSGEO_SITE_CELL_M": "0.1"}), "export")
    preview = tmp_path / f"{slice_dir_prefix(123)}abc"
    preview.mkdir()
    add(project, tilted_dem(preview / "slice.tif"), "preview")
    add(project, "type=xyz&url=http://127.0.0.1:1/{z}/{x}/{y}.png", "tiles", "wms")
    add(project, "url=http://127.0.0.1:1/wcs&identifier=x", "coverage", "wcs")
    add(project, "/vsicurl/http://127.0.0.1:1/x.tif", "remote")
    add(project, tilted_dem(tmp_path / "bare.tif", crs=""), "no crs")

    choices = {c.name: c for c in raster_choices(project)}

    assert sorted(choices) == ["coverage", "good", "no crs", "remote", "tiles"]
    assert choices["good"].problem == ""
    assert choices["good"].path == str(tmp_path / "dem.tif")
    for name in ("tiles", "coverage", "remote"):
        assert choices[name].problem == "save it as a file first"
    assert choices["no crs"].problem == "it has no coordinate system"


def test_no_network_layer_is_ever_read(project, monkeypatch):
    from nsgeo_qgis.elevation_rasters import open_raster, raster_choices
    from qgis.core import QgsRasterDataProvider

    layer = add(project, "type=xyz&url=http://127.0.0.1:1/{z}/{x}/{y}.png", "tiles", "wms")

    def refuse(*args, **kwargs):
        pytest.fail("a network layer was read")

    monkeypatch.setattr(QgsRasterDataProvider, "block", refuse)
    monkeypatch.setattr(type(layer.dataProvider()), "block", refuse)

    assert [c.problem for c in raster_choices(project)] == ["save it as a file first"]
    assert open_raster(project, ElevationSetting(raster_path=layer.source())) is None


@pytest.mark.parametrize(
    ("text", "unit"),
    [
        ("US survey foot", "us-ft"),
        ("metre", "m"),
        ("m", "m"),
        ("ft", "ft"),
        ("", ""),
        ("counts", ""),
    ],
)
def test_the_stated_unit(project, tmp_path, text, unit):
    from nsgeo_qgis.elevation_rasters import raster_choices, stated_unit

    assert stated_unit(text) == unit
    add(project, tilted_dem(tmp_path / "dem.tif", unit=text))
    (choice,) = raster_choices(project)
    assert (choice.stated_unit, choice.datum) == (unit, "")


@pytest.mark.parametrize(
    ("vertical", "unit", "datum"),
    [
        ("5703", "m", "NAVD88 height"),
        ("6360", "us-ft", "NAVD88 height (ftUS)"),
        ("8228", "ft", "NAVD88 height (ft)"),
    ],
)
def test_a_vertical_crs_wins_over_the_bands_unit(project, tmp_path, vertical, unit, datum):
    from nsgeo_qgis.elevation_rasters import raster_choices

    add(project, tilted_dem(tmp_path / "dem.tif", crs=f"{GRID_CRS}+{vertical}", unit="counts"))

    (choice,) = raster_choices(project)

    assert (choice.stated_unit, choice.datum) == (unit, datum)


def test_a_raster_that_is_gone_is_not_loaded(project, tmp_path):
    from nsgeo_qgis.elevation_rasters import open_raster

    dem = tilted_dem(tmp_path / "dem.tif")
    setting = ElevationSetting(raster_path=str(dem))
    layer = add(project, dem)
    assert open_raster(project, setting) is not None

    project.removeMapLayer(layer.id())
    assert open_raster(project, setting) is None
    # A file of the same name somewhere else is never used in its place (P7).
    (tmp_path / "other").mkdir()
    add(project, tilted_dem(tmp_path / "other" / "dem.tif"))
    assert open_raster(project, setting) is None
    assert open_raster(project, ElevationSetting()) is None
