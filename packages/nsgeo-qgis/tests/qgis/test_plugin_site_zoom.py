"""#205: an explicit Open site... or New site moves the map onto the site.

Open site... zooms the canvas to the union of the site's grid footprints and
GPS tracks, moved from the site's CRS into the canvas's, with a small margin.
New site, which has nothing to show, does the same once its first grid (or
GPS line) arrives. A site with nothing placed leaves the view alone, and a
QGIS project read (#78) never moves it: only the two toolbar actions do.
"""

from __future__ import annotations

import pytest
from nsgeo.geometry.grid import Grid
from nsgeo_qgis.session import SURVEY_FILE, SiteSession
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsPointXY,
    QgsProject,
    QgsRectangle,
)
from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox

#: Two grids in UTM 16N, kilometres apart, so a view of one cannot hold the other.
GRID_A = Grid("A", (500_000.0, 4_000_000.0), 0.0, 20.0, 30.0, "EPSG:32616", 0.5)
GRID_B = Grid("B", (512_000.0, 4_009_000.0), 30.0, 40.0, 10.0, "EPSG:32616", 0.5)
#: Shown in Web Mercator, so every zoom really is a transform.
MERCATOR = QgsCoordinateReferenceSystem("EPSG:3857")


def _site(folder, *grids):
    folder.mkdir(parents=True, exist_ok=True)
    session = SiteSession()
    session.new_site(folder)
    for grid in grids:
        session.add_grid(grid)
    session.save()
    session.close_site()
    return folder / SURVEY_FILE


def _footprint(grid, canvas):
    """The grid's four corners, in the canvas's CRS."""
    import numpy as np

    local = np.array(
        [[0.0, 0.0], [grid.size_x, 0.0], [grid.size_x, grid.size_y], [0.0, grid.size_y]]
    )
    to_canvas = QgsCoordinateTransform(
        QgsCoordinateReferenceSystem(grid.crs),
        canvas.mapSettings().destinationCrs(),
        QgsProject.instance(),
    )
    return [to_canvas.transform(QgsPointXY(float(x), float(y))) for x, y in grid.to_world(local)]


def _holds(extent, points):
    return all(extent.contains(p) for p in points)


def _far_away():
    return QgsRectangle(-8_000_000.0, -1_000_000.0, -7_999_200.0, -999_400.0)


@pytest.fixture
def plugin(real_iface, monkeypatch, answer_modal):
    import nsgeo_qgis

    QgsProject.instance().clear()
    iface = real_iface(MERCATOR, _far_away())
    p = nsgeo_qgis.classFactory(iface)
    p.initGui()
    chosen = {}
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(chosen["path"]), ""))
    )
    monkeypatch.setattr(
        QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(chosen["path"]))
    )
    p.choose = lambda path: chosen.__setitem__("path", path)
    p.canvas = iface.mapCanvas()
    yield p
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
    p.unload()
    QgsProject.instance().clear()


def test_open_site_lands_the_map_on_the_new_sites_grids(plugin, tmp_path):
    site_a = _site(tmp_path / "a", GRID_A)
    site_b = _site(tmp_path / "b", GRID_B)

    plugin.choose(site_a)
    plugin.open_site()
    assert _holds(plugin.canvas.extent(), _footprint(GRID_A, plugin.canvas))

    plugin.canvas.setExtent(_far_away())  # pan away
    plugin.choose(site_b)
    plugin.open_site()

    extent = plugin.canvas.extent()
    assert _holds(extent, _footprint(GRID_B, plugin.canvas))
    assert not _holds(extent, _footprint(GRID_A, plugin.canvas))  # a zoom, not a zoom-out
    # A small margin: the view is not miles wider than the grid.
    assert extent.width() < 200.0 and extent.height() < 200.0


def test_open_site_covers_every_grid(plugin, tmp_path):
    plugin.choose(_site(tmp_path / "both", GRID_A, GRID_B))
    plugin.open_site()

    extent = plugin.canvas.extent()
    assert _holds(extent, _footprint(GRID_A, plugin.canvas))
    assert _holds(extent, _footprint(GRID_B, plugin.canvas))


def test_open_site_lands_on_a_gps_only_site_s_tracks(plugin, tmp_path):
    from plugin_testing import CRS, gps_line

    folder = tmp_path / "gps"
    folder.mkdir()
    session = SiteSession()
    session.new_site(folder)
    session.set_site_crs(CRS)
    line = gps_line(folder / "raw", "FILE__001.DZT", {25: 4, 175: 4})
    session.add_lines([line])
    session.save()
    session.close_site()
    plugin.choose(folder / SURVEY_FILE)

    plugin.open_site()

    to_canvas = QgsCoordinateTransform(
        QgsCoordinateReferenceSystem(CRS),
        plugin.canvas.mapSettings().destinationCrs(),
        QgsProject.instance(),
    )
    track = [to_canvas.transform(QgsPointXY(*map(float, xy))) for xy in line.trace_coords({})]
    extent = plugin.canvas.extent()
    assert _holds(extent, track)
    assert extent.width() < 200.0 and extent.height() < 200.0


def test_open_site_with_no_grids_leaves_the_view_alone(plugin, tmp_path):
    plugin.choose(_site(tmp_path / "empty"))
    before = plugin.canvas.extent()

    plugin.open_site()

    assert plugin.session.is_open
    assert plugin.canvas.extent() == before


def test_new_site_zooms_once_its_first_grid_is_added(plugin, tmp_path):
    folder = tmp_path / "new"
    folder.mkdir()
    plugin.choose(folder)
    before = plugin.canvas.extent()

    plugin.new_site()
    assert plugin.session.is_open
    assert plugin.canvas.extent() == before  # nothing to show yet

    plugin.session.add_grid(GRID_B)
    assert _holds(plugin.canvas.extent(), _footprint(GRID_B, plugin.canvas))

    plugin.canvas.setExtent(_far_away())  # pan away: a second grid does not pull the map back
    later = plugin.canvas.extent()
    plugin.session.add_grid(GRID_A)
    assert plugin.canvas.extent() == later


def test_a_site_opened_other_than_by_open_site_keeps_the_view(plugin, tmp_path):
    # The session's own open_site is what a restore or a test would call; only
    # the toolbar's Open site... is a request to look at the site.
    before = plugin.canvas.extent()
    plugin.session.open_site(_site(tmp_path / "a", GRID_A))
    assert plugin.canvas.extent() == before


def test_a_qgis_project_read_keeps_its_saved_view(plugin, tmp_path, monkeypatch):
    import nsgeo_qgis.plugin as plugin_module
    from qgis.PyQt.QtCore import QCoreApplication, QEvent

    # Earlier tests' canvases wait on deleteLater, still hooked to the
    # project's write and read; gone now, so the file holds this canvas's view.
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    plugin.choose(_site(tmp_path / "a", GRID_A))
    plugin.open_site()
    plugin.canvas.setExtent(_far_away())  # the view the project is saved with
    saved_view = plugin.canvas.extent()
    project = QgsProject.instance()
    saved = tmp_path / "saved.qgz"
    assert project.write(str(saved))
    plugin.canvas.setExtent(QgsRectangle(0.0, 0.0, 800.0, 600.0))  # look elsewhere meanwhile
    zooms = []
    monkeypatch.setattr(plugin_module, "zoom_to_site", lambda *a: zooms.append(a))

    # #78: a project read with the site open refreshes the site's tables
    # (`SiteLayers._on_project_read`) and brings the grids back on the map;
    # the canvas restores the file's view, and nothing of ours moves it on.
    assert project.read(str(saved))

    assert zooms == []
    extent = plugin.canvas.extent()
    assert extent.center().x() == pytest.approx(saved_view.center().x(), abs=1.0)
    assert extent.center().y() == pytest.approx(saved_view.center().y(), abs=1.0)


def test_a_lon_lat_canvas_gets_a_margin_of_metres_not_degrees(plugin, tmp_path):
    plugin.canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
    plugin.choose(_site(tmp_path / "b", GRID_B))

    plugin.open_site()

    extent = plugin.canvas.extent()
    assert _holds(extent, _footprint(GRID_B, plugin.canvas))
    assert extent.width() < 0.01 and extent.height() < 0.01  # under a kilometre


def test_a_failed_zoom_is_reported_and_not_tried_again(plugin, tmp_path, monkeypatch, message_log):
    import nsgeo_qgis.plugin as plugin_module

    tries = []

    def boom(*_a):
        tries.append(1)
        raise RuntimeError("kaboom")

    monkeypatch.setattr(plugin_module, "zoom_to_site", boom)
    plugin.choose(_site(tmp_path / "a", GRID_A))
    plugin.open_site()  # a slot: must report, never raise
    assert plugin.session.is_open
    assert any("could not move the map to the site: kaboom" in m for m in message_log)
    assert len(tries) == 1

    folder = tmp_path / "new"
    folder.mkdir()
    plugin.choose(folder)
    plugin.new_site()
    message_log.clear()
    plugin.session.add_grid(GRID_A)  # grids_changed: the pending zoom fails, reported
    assert any("kaboom" in m for m in message_log)
    plugin.session.add_grid(GRID_B)  # and is not tried again
    assert len(tries) == 2
