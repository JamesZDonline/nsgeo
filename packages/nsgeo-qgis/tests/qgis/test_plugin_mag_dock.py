"""The Mag panel and the layer it draws: `Mag (live preview)`."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import numpy as np
import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.mag import MagFile, MagSetup
from nsgeo_qgis.layers import SiteLayers
from nsgeo_qgis.session import SURVEY_FILE, SiteSession
from nsgeo_qgis.slice_layer import MAG_LAYER_NAME, SliceLayer
from nsgeo_qgis.slices_plan import SliceFinish
from nsgeo_qgis.ui.mag_dock import MagDock, draw_mag_layer
from plugin_testing import synthetic_grad601
from qgis.core import QgsProject, QgsRectangle
from qgis.PyQt.QtCore import QCoreApplication
from qgis.PyQt.QtWidgets import QDockWidget, QGroupBox

REAL_MAG = Path(__file__).resolve().parents[3] / "nsgeo-core/tests/data/local/mag-data/example1.dat"


def _tick(dock):
    """Let the 120 ms debounce through."""
    dock._debounce.stop()
    dock._on_debounce()
    QCoreApplication.processEvents()


class World:
    def __init__(self, session):
        self.session = session
        self.project = QgsProject.instance()
        self.layers = SiteLayers(session, project=self.project)
        session.site_opened.emit()  # builds the site's layer group for the already-open site
        self.layer = SliceLayer(self.layers)
        self.dock = MagDock(session)
        self.dock.map_changed.connect(lambda: draw_mag_layer(self.dock, self.layer))
        self.layer.own_style_changed.connect(self.dock.set_own_style)
        self.errors = []
        self.dock.error.connect(self.errors.append)
        self.dock.show()
        QCoreApplication.processEvents()

    def drawn(self):
        return self.project.mapLayersByName(MAG_LAYER_NAME)

    def extent(self):
        return self.layer.layer.extent()

    def close(self):
        self.dock.hide()
        self.dock.deleteLater()
        self.layer.dispose()
        self.layers.detach()
        self.project.clear()


@pytest.fixture
def world(mag_site):
    session, _ = mag_site
    QgsProject.instance().clear()
    w = World(session)
    yield w
    w.close()


def test_this_grid_draws_the_chosen_grid_on_the_mag_layer(world):
    dock = world.dock
    assert dock.scope() == "grid"
    dock.show_grid("M1")
    assert world.layer.layer.name() == MAG_LAYER_NAME == "Mag (live preview)"
    assert world.extent().contains(QgsRectangle(100.0, 100.0, 104.0, 104.0))
    assert world.layer.layer.extent().width() < 8.0
    group = world.layers.group
    assert group.findLayer(world.layer.layer.id()) is not None
    assert world.layer.layer.customProperty("nsgeo/window") == "M1 · m1.dat"
    assert dock.subtitle() == "M1 · m1.dat"


def test_whole_site_draws_every_mag_grid_holding_a_file_and_no_gpr_grid(world, mag_site):
    session, root = mag_site
    session.mag.set_mag_file(
        MagFile.open(synthetic_grad601(root / "raw" / "mag", "m2.dat"), "M2", MagSetup())
    )
    dock = world.dock
    assert [dock.grid_combo.itemText(i) for i in range(dock.grid_combo.count())] == ["M1", "M2"]
    dock.set_scope("site")
    assert dock.current_map().grids == ("M1", "M2")
    extent = world.extent()
    assert extent.contains(QgsRectangle(100.0, 100.0, 108.0, 104.0))
    assert extent.xMaximum() < 120.0  # the GPR grid at (500, 700) is nowhere in it
    assert dock.subtitle() == "2 mag grids"


def test_the_default_colours_centre_on_the_median(world):
    dock = world.dock
    dock.show_grid("M1")
    assert dock.palette() == "grey_black_high"
    mosaic = dock.current_map()
    finite = mosaic.array[np.isfinite(mosaic.array)]
    renderer = world.layer.layer.renderer()
    centre = float(np.median(finite))
    assert mosaic.centre() == pytest.approx(centre)
    assert renderer.classificationMin() == pytest.approx(centre - mosaic.limit())
    assert renderer.classificationMax() == pytest.approx(centre + mosaic.limit())


def test_own_colours_are_kept_in_the_mag_scope(world):
    dock, session = world.dock, world.session
    dock.show_grid("M1")
    assert not dock.own_colours_on()
    dock.colours_combo.setCurrentIndex(1)
    assert dock.own_colours_on()
    assert session.slice_choices.slice_colours("mag")["own"] is True
    assert (
        session.slice_choices.slice_colours("grid") == {}
        and session.slice_choices.slice_colours("site") == {}
    )
    style = dock.own_style()
    assert isinstance(style, str) and style  # seeded from the palette and reported
    assert dock.symbology_button.isEnabled()
    dock.set_scope("site")
    assert dock.own_colours_on()  # one scope serves both buttons (P9)
    dock.set_own_style("<qgis/>")
    assert session.slice_choices.slice_colours("mag")["style"] == "<qgis/>"
    dock.colours_combo.setCurrentIndex(0)
    assert not dock.own_colours_on()
    assert not dock.symbology_button.isEnabled()


def test_cell_and_finish_changes_redraw_and_are_remembered(world, mag_site):
    session, root = mag_site
    dock = world.dock
    dock.show_grid("M1")
    drawn = []
    dock.map_changed.connect(lambda: drawn.append(1))
    before = dock.current_map().array.shape
    dock.cell_spin.setValue(0.25)
    assert drawn == []  # debounced
    _tick(dock)
    assert len(drawn) == 1
    assert dock.settings().cell == 0.25
    assert dock.current_map().array.shape != before
    dock.finish_panel.method_combo.setCurrentIndex(dock.finish_panel.method_combo.findData("none"))
    dock.finish_panel.smooth_x_spin.setValue(0.1)
    _tick(dock)
    assert dock.settings().finish.method == "none"
    dock.set_scope("site")
    assert dock.palette() == "grey_black_high"
    index = dock.palette_combo.findText("seismic")
    dock.palette_combo.setCurrentIndex(index)
    view = session.mag.mag_view()
    assert view["cell"] == 0.25 and view["scope"] == "site" and view["palette"] == "seismic"
    assert view["finish"]["method"] == "none" and view["finish"]["smooth_x_m"] == pytest.approx(0.1)
    session.save()
    world.close()
    session.close_site()
    session.open_site(root / SURVEY_FILE)
    QgsProject.instance().clear()
    again = World(session)
    try:
        assert again.dock.scope() == "site"
        assert again.dock.settings().cell == 0.25
        assert again.dock.settings().finish == SliceFinish("none", 0.75, 0.1, 0.0)
        assert again.dock.palette() == "seismic"
        assert again.dock.cell_spin.value() == 0.25
    finally:
        again.close()
        # `world`'s own teardown runs on an already-closed world: harmless.


def test_editing_a_mag_grid_moves_its_map(world):
    dock, session = world.dock, world.session
    dock.show_grid("M1")
    x0 = world.extent().xMinimum()
    old = session.grid("M1")
    session.replace_grid(dataclasses.replace(old, origin=(old.origin[0] + 10.0, old.origin[1])))
    assert world.extent().xMinimum() == pytest.approx(x0 + 10.0)


def test_an_empty_mag_grid_draws_nothing_and_says_why(world, mag_site):
    session, root = mag_site
    dock = world.dock
    dock.show_grid("M1")
    assert world.drawn()
    dock.show_grid("M2")
    assert dock.status() == "Grid M2 has no magnetometer file yet."
    assert dock.current_map() is None
    assert world.drawn() == []
    assert world.errors == []
    # A site with no mag at all.
    session.mag.remove_mag_file(session.mag.mag_key(session.mag.mag_file_on("M1")))
    dock.refresh()
    assert dock.status() == "Grid M2 has no magnetometer file yet."
    for grid in session.mag.mag_grids():
        session.remove_grid(grid.id)
    assert dock.status() == "Import a magnetometer file to see it here."
    assert world.drawn() == [] and world.errors == []
    dock.set_scope("site")
    assert dock.status() == "Import a magnetometer file to see it here."
    assert world.drawn() == []


def test_a_grid_in_another_crs_is_left_out_and_named(world, mag_site):
    session, root = mag_site
    session.add_grid(Grid("M3", (200.0, 100.0), 0.0, 4.0, 4.0, "EPSG:32617", 0.5, instrument="mag"))
    session.mag.set_mag_file(
        MagFile.open(synthetic_grad601(root / "raw" / "mag", "m3.dat"), "M3", MagSetup())
    )
    dock = world.dock
    dock.set_scope("site")
    assert dock.current_map().grids == ("M1",)
    assert dock.status() == "Left out of the whole site, being in another CRS: M3."
    assert world.drawn()


def test_a_left_out_grid_does_not_make_a_gpr_change_redraw(world, mag_site):
    session, root = mag_site
    session.add_grid(Grid("M3", (200.0, 100.0), 0.0, 4.0, 4.0, "EPSG:32617", 0.5, instrument="mag"))
    session.mag.set_mag_file(
        MagFile.open(synthetic_grad601(root / "raw" / "mag", "m3.dat"), "M3", MagSetup())
    )
    dock = world.dock
    dock.set_scope("site")
    assert dock.current_map().grids == ("M1",)
    serial = world.layer._serial
    old = session.grid("G1")
    session.replace_grid(dataclasses.replace(old, origin=(old.origin[0] + 1.0, old.origin[1])))
    assert world.layer._serial == serial


def test_the_panel_never_lists_a_gpr_grid(world):
    dock = world.dock
    ids = [dock.grid_combo.itemText(i) for i in range(dock.grid_combo.count())]
    assert "G1" not in ids and ids == ["M1", "M2"]
    assert not isinstance(dock, QDockWidget)
    assert (dock.grid_scope_button.text(), dock.site_scope_button.text()) == (
        "This grid",
        "Whole site",
    )


def test_it_draws_while_hidden_and_clears_on_close_site(world):
    dock, session = world.dock, world.session
    dock.hide()
    calls = []
    dock.map_changed.connect(lambda: calls.append(1))
    dock.show_grid("M1")
    assert world.drawn() and calls
    dock.show_grid("M2")  # no file: nothing to draw
    assert world.drawn() == []
    session.close_site()
    assert world.drawn() == []


def test_opening_a_site_draws_the_mag_map_while_hidden(mag_site):
    session, root = mag_site
    session.save()
    session.close_site()
    QgsProject.instance().clear()
    w = World(session)  # built on a closed session
    try:
        w.dock.hide()
        session.open_site(root / SURVEY_FILE)
        assert w.dock.grid_combo.currentData() == "M1"
        assert w.drawn()
        assert w.errors == []
    finally:
        w.close()


def test_a_difference_is_drawn_while_hidden(world):
    dock = world.dock
    dock.show_grid("M1")
    dock.hide()
    dock.set_difference("M1", 0)
    assert "difference" in world.layer.layer.customProperty("nsgeo/window")
    dock.show()
    dock.hide()
    assert "difference" in world.layer.layer.customProperty("nsgeo/window")


def test_a_mag_only_view_is_not_written_to_a_gpr_only_site(qgis_app, tmp_path):
    """A site that never had mag saves without a `mag_view` key, shown or not."""
    root = tmp_path / "gpr_only"
    root.mkdir()
    session = SiteSession()
    session.new_site(root)
    session.add_grid(Grid("G1", (500.0, 700.0), 0.0, 20.0, 20.0, "EPSG:32616", 1.0))
    session.save()
    QgsProject.instance().clear()
    w = World(session)
    try:
        w.dock.show()
        w.dock.cell_spin.setValue(0.25)
        w.dock.palette_combo.setCurrentIndex(1)
        w.dock.colours_combo.setCurrentIndex(1)
        w.dock.colours_combo.setCurrentIndex(0)
        w.dock.colours_combo.setCurrentIndex(1)
        w.dock.set_scope("site")
        _tick(w.dock)
        assert w.dock.status() == "Import a magnetometer file to see it here."
        session.save()
        text = (root / SURVEY_FILE).read_text()
        doc = json.loads(text)
        assert "mag_view" not in doc and not [k for k in doc if k.startswith("mag")]
        assert "mag" not in doc.get("slice_colours", {})
    finally:
        w.close()


@pytest.mark.skipif(not REAL_MAG.exists(), reason="no real mag files in tests/data/local")
def test_a_real_grid_draws(qgis_app, tmp_path):
    root = tmp_path / "real"
    root.mkdir()
    session = SiteSession()
    session.new_site(root)
    session.add_grid(
        Grid("R1", (400000.0, 4500000.0), 0.0, 30.0, 30.0, "EPSG:32616", 0.5, instrument="mag")
    )
    session.mag.set_mag_file(MagFile.open(REAL_MAG.resolve(), "R1", MagSetup()))
    QgsProject.instance().clear()
    w = World(session)
    try:
        w.dock.show_grid("R1")
        mosaic = w.dock.current_map()
        assert mosaic is not None and mosaic.grids == ("R1",)
        assert np.isfinite(mosaic.array).mean() > 0.8
        assert w.drawn() and w.errors == []
    finally:
        w.close()


def test_choosing_a_grid_by_navigation_is_not_remembered(world):
    dock, session = world.dock, world.session
    assert not session.dirty
    dock.show_grid("M2")
    assert dock.grid_combo.currentData() == "M2"
    assert not session.dirty and session.mag.mag_view() == {}
    assert dock.status() == "Grid M2 has no magnetometer file yet."
    dock.grid_combo.setCurrentIndex(dock.grid_combo.findData("M1"))  # the author's own choice
    assert session.mag.mag_view()["grid"] == "M1"


def test_show_grid_guards_itself(world, monkeypatch):
    def boom(*_a):
        raise RuntimeError("boom")

    monkeypatch.setattr(world.dock, "_sync_source", boom)
    dock = world.dock
    dock.show_grid("M2")  # must not raise
    assert world.errors and "boom" in world.errors[-1]


# ---- a closed panel leaves no stale map (final review I2) -------------------
def test_a_hidden_panel_redraws_when_a_drawn_grid_moves(world):
    dock, session = world.dock, world.session
    dock.show_grid("M1")
    x0 = world.extent().xMinimum()
    dock.hide()
    old = session.grid("M1")
    session.replace_grid(dataclasses.replace(old, origin=(old.origin[0] + 10.0, old.origin[1])))
    assert world.extent().xMinimum() == pytest.approx(x0 + 10.0)
    assert world.errors == []


def test_a_hidden_panel_clears_when_the_drawn_file_is_removed(world):
    dock, session = world.dock, world.session
    dock.show_grid("M1")
    assert world.drawn()
    dock.hide()
    session.mag.remove_mag_file(session.mag.mag_key(session.mag.mag_file_on("M1")))
    assert world.drawn() == []
    assert world.errors == []


def test_a_hidden_panel_redraws_when_the_drawn_file_is_replaced(world, mag_site):
    session, root = mag_site
    dock = world.dock
    dock.show_grid("M1")
    before = dock.current_map()
    dock.hide()
    session.mag.set_mag_file(
        MagFile.open(
            synthetic_grad601(root / "raw" / "mag", "m1b.dat", value=50.0), "M1", MagSetup()
        )
    )
    assert dock.current_map() is not before
    assert dock.subtitle() == "M1 · m1b.dat"
    assert world.layer.layer.customProperty("nsgeo/window") == "M1 · m1b.dat"


def test_a_hidden_panel_ignores_a_gpr_change_and_draws_a_new_file(world):
    dock, session = world.dock, world.session
    dock.show_grid("M1")
    serial = world.layer._serial
    dock.hide()
    old = session.grid("G1")
    session.replace_grid(dataclasses.replace(old, origin=(old.origin[0] + 1.0, old.origin[1])))
    assert world.layer._serial == serial  # nothing redrawn for a GPR grid
    dock.show_grid("M2")
    assert world.drawn() == []
    session.mag.set_mag_file(
        MagFile.open(synthetic_grad601(session.root / "raw" / "mag", "m2.dat"), "M2", MagSetup())
    )
    assert world.drawn()


def test_a_mag_change_redraws_only_when_something_drawn_changed(world):
    dock, session = world.dock, world.session
    dock.show_grid("M1")
    drawn = []
    dock.map_changed.connect(lambda: drawn.append(1))
    session.mag_changed.emit()  # nothing drawn has changed: the map is left alone
    assert drawn == []
    session.mag.change_mag_setup(
        "M1", dataclasses.replace(session.mag.mag_file_on("M1").setup, far_x=True)
    )
    assert drawn == [1]


# ---- the Cell spin's floor (final review I3) --------------------------------
def test_the_cell_cannot_go_below_the_reading_interval(world):
    dock = world.dock
    assert dock.cell_spin.minimum() == pytest.approx(0.125)
    dock.show_grid("M1")
    assert dock.cell_spin.minimum() == pytest.approx(0.125)
    dock.cell_spin.setValue(0.025)
    assert dock.cell_spin.value() == pytest.approx(0.125)
    assert dock.cell_spin.singleStep() == pytest.approx(0.025)


def test_a_remembered_cell_below_the_floor_is_raised(world, mag_site):
    session, _ = mag_site
    world.dock.show_grid("M1")
    session.mag.set_mag_view(cell=0.05)
    world.dock._on_site_opened()  # as a reopened site
    assert world.dock.cell_spin.value() == pytest.approx(0.125)
    assert world.dock.settings().cell == pytest.approx(0.125)


def test_the_floor_follows_the_finest_file_shown(world, mag_site):
    session, root = mag_site
    coarse = MagFile.open(
        synthetic_grad601(root / "raw" / "mag", "m2.dat"), "M2", MagSetup(readings_per_metre=4.0)
    )
    session.mag.set_mag_file(coarse)
    dock = world.dock
    dock.show_grid("M2")
    assert dock.cell_spin.minimum() == pytest.approx(0.25)
    dock.show_grid("M1")
    assert dock.cell_spin.minimum() == pytest.approx(0.125)
    dock.set_scope("site")  # the finest of the files shown
    assert dock.cell_spin.minimum() == pytest.approx(0.125)


def test_change_setup_is_offered_for_the_shown_file(world):
    dock = world.dock
    asked = []
    dock.setup_requested.connect(asked.append)
    dock.show_grid("M1")
    assert dock.setup_button.text() == "Change setup…"
    assert dock.setup_button.isEnabled()
    dock.setup_button.click()
    assert asked == ["M1"]
    dock.show_grid("M2")
    assert not dock.setup_button.isEnabled()


def _source_box(dock):
    (box,) = [b for b in dock.findChildren(QGroupBox) if b.title() == "Source"]
    return box


def test_whole_site_hides_the_source_box(world):
    """M19b walkthrough X1: Whole site draws every grid, so one grid's file, missing
    count and Change setup… would mislead there; nsgeo Survey has them."""
    dock = world.dock
    dock.show_grid("M1")
    assert _source_box(dock).isVisible()
    dock.set_scope("site")
    assert not _source_box(dock).isVisible()
    dock.set_scope("grid")
    assert _source_box(dock).isVisible()


def test_a_site_reopened_in_whole_site_starts_without_the_source_box(world, mag_site):
    session, _ = mag_site
    session.mag.set_mag_view(scope="site")
    session.site_opened.emit()
    QCoreApplication.processEvents()
    assert world.dock.scope() == "site"
    assert not _source_box(world.dock).isVisible()


def test_whole_site_gives_metres_only_for_a_spacing_every_file_shares(world, mag_site):
    session, root = mag_site
    dock = world.dock
    label = dock.finish_panel.max_distance_metres
    dock.show_grid("M2")  # M2 holds no file yet
    dock.set_scope("site")  # only M1's file is drawn: its spacing
    assert label.text() == f"= {dock.finish_panel.max_distance_spin.value() * 0.5:g} m"
    wide = MagFile.open(
        synthetic_grad601(root / "raw" / "mag", "m2.dat"), "M2", MagSetup(spacing_m=1.0)
    )
    session.mag.set_mag_file(wide)
    assert dock.current_map().grids == ("M1", "M2")
    assert label.text() == ""  # 0.5 m and 1.0 m: no one number of metres is true


def test_the_map_follows_the_grids_steps(world):
    dock = world.dock
    dock.show_grid("M1")

    def median():
        finite = dock.current_map().array
        return float(np.median(finite[np.isfinite(finite)]))

    assert median() == pytest.approx(0.0, abs=0.2)
    world.session.mag.set_mag_step_enabled("M1", 0, False)
    QCoreApplication.processEvents()
    assert median() == pytest.approx(6.5, abs=0.5)
    world.session.mag.set_mag_step_enabled("M1", 0, True)
    assert median() == pytest.approx(0.0, abs=0.2)


def _rewrite(path, **kwargs):
    import os

    before = path.stat().st_mtime_ns
    synthetic_grad601(path.parent, path.name, **kwargs)
    os.utime(path, ns=(before + 2_000_000_000, before + 2_000_000_000))


def test_a_file_edited_on_disk_is_drawn_afresh_and_a_reshaped_one_says_why(world):
    """#306 item 1: the next draw reads the `.dat` as it is on disk now."""
    dock = world.dock
    dock.show_grid("M1")
    world.session.mag.set_mag_step_enabled("M1", 0, False)  # the raw readings, for their level

    def median():
        finite = dock.current_map().array
        return float(np.median(finite[np.isfinite(finite)]))

    assert median() == pytest.approx(6.5, abs=0.5)
    path = world.session.mag.mag_file_on("M1").path
    _rewrite(path, value=10.0)
    dock.show_grid("M1")
    assert median() == pytest.approx(11.5, abs=0.5)
    _rewrite(path, rows=9)
    dock.show_grid("M1")
    assert dock.current_map() is None
    assert dock.status().startswith(
        "Could not draw the mag map: m1.dat has changed on disk: it now holds 9 traverses"
    )


def test_whole_site_leaves_a_refusing_grid_out_and_names_it(world, mag_site, monkeypatch):
    """#306 item 3: one grid's refusing step leaves that grid out, not the whole map."""
    from nsgeo.mag import Destripe

    def refuse(self, rec):
        raise ValueError("no good")

    monkeypatch.setattr(Destripe, "apply", refuse)
    session, root = mag_site
    m2 = synthetic_grad601(root / "raw" / "mag", "m2.dat")
    session.mag.set_mag_file(MagFile.open(m2, "M2", MagSetup()))
    session.mag.set_mag_step_enabled("M2", 1, True)
    dock = world.dock
    dock.set_scope("site")
    assert dock.current_map().grids == ("M1",)
    assert dock.status() == "Left out of the whole site, a step can't run: M2 (Destripe)."
    assert world.errors == []
    assert world.drawn()
    dock.set_scope("grid")
    dock.show_grid("M2")
    assert dock.current_map() is None
    assert dock.status() == "Could not draw the mag map: no good"


def _third_grid(session, root):
    m2 = synthetic_grad601(root / "raw" / "mag", "m2.dat")
    session.mag.set_mag_file(MagFile.open(m2, "M2", MagSetup()))
    session.add_grid(Grid("M3", (108.0, 100.0), 0.0, 4.0, 4.0, "EPSG:32616", 0.5, instrument="mag"))
    m3 = synthetic_grad601(root / "raw" / "mag", "m3.dat")
    session.mag.set_mag_file(MagFile.open(m3, "M3", MagSetup()))


def _count(signal):
    calls = []
    signal.connect(lambda *args: calls.append(args))
    return calls


def test_apply_to_mag_grids_redraws_once(world, mag_site):
    """#306 item 4: Apply to mag grids… writes every grid, then the map redraws once."""
    session, root = mag_site
    _third_grid(session, root)
    dock = world.dock
    dock.set_scope("site")
    assert dock.current_map().grids == ("M1", "M2", "M3")
    session.mag.set_mag_step_enabled("M1", 1, True)
    redraws = _count(dock.map_changed)
    session.mag.apply_mag_steps_to("M1", ["M2", "M3"])
    assert len(redraws) == 1
    drawn_steps = {grid_id: steps for grid_id, _key, _mag, steps in dock._drawn}
    assert drawn_steps["M2"] == drawn_steps["M3"] == drawn_steps["M1"]


def test_a_step_change_on_a_grid_not_drawn_does_not_redraw(world, mag_site):
    session, root = mag_site
    _third_grid(session, root)
    dock = world.dock
    dock.show_grid("M1")
    redraws = _count(dock.map_changed)
    session.mag.set_mag_step_enabled("M2", 1, True)
    assert redraws == []
    session.mag.set_mag_step_enabled("M1", 1, True)
    assert len(redraws) == 1


def test_a_failed_map_is_not_tried_again_for_a_grid_it_does_not_show(world, mag_site, monkeypatch):
    """This grid on a grid whose steps refuse: the map is None and says why. A step
    change on another grid (Apply to mag grids…) neither redraws nor warns again;
    one on the shown grid does (#306 item 4)."""
    from nsgeo.mag import Destripe

    def refuse(self, rec):
        raise ValueError("no good")

    monkeypatch.setattr(Destripe, "apply", refuse)
    session, root = mag_site
    _third_grid(session, root)
    dock = world.dock
    dock.show_grid("M2")
    session.mag.set_mag_step_enabled("M2", 1, True)
    assert dock.current_map() is None
    redraws = _count(dock.map_changed)
    errors = _count(dock.error)
    session.mag.apply_mag_steps_to("M2", ["M1", "M3"])
    assert redraws == [] and errors == []
    session.mag.set_mag_step_enabled("M2", 1, False)
    assert dock.current_map() is not None
    assert len(redraws) == 1


def test_a_step_change_on_a_refusing_grid_redraws(world, mag_site, monkeypatch):
    """A grid left out because it refused is redrawn when its steps change: the
    change may be the fix."""
    from nsgeo.mag import Destripe

    def refuse(self, rec):
        raise ValueError("no good")

    monkeypatch.setattr(Destripe, "apply", refuse)
    session, root = mag_site
    _third_grid(session, root)
    dock = world.dock
    dock.set_scope("site")
    session.mag.set_mag_step_enabled("M2", 1, True)
    assert dock.current_map().grids == ("M1", "M3")
    session.mag.set_mag_step_enabled("M2", 1, False)
    assert dock.current_map().grids == ("M1", "M2", "M3")
    assert dock.status() == ""


def test_a_step_change_on_a_grid_in_another_crs_does_not_redraw(world, mag_site):
    """It is left out whatever its steps, so Apply to mag grids still redraws once."""
    session, root = mag_site
    _third_grid(session, root)
    session.add_grid(Grid("M4", (200.0, 100.0), 0.0, 4.0, 4.0, "EPSG:32617", 0.5, instrument="mag"))
    m4 = synthetic_grad601(root / "raw" / "mag", "m4.dat")
    session.mag.set_mag_file(MagFile.open(m4, "M4", MagSetup()))
    dock = world.dock
    dock.set_scope("site")
    assert dock.current_map().left_out == ("M4",)
    redraws = _count(dock.map_changed)
    session.mag.set_mag_step_enabled("M4", 1, True)
    assert redraws == []
    session.mag.apply_mag_steps_to("M4", ["M1", "M2", "M3"])
    assert len(redraws) == 1


def test_a_hidden_panel_redraws_when_a_refused_grid_is_fixed(world, mag_site, monkeypatch):
    from nsgeo.mag import Destripe

    def refuse(self, rec):
        raise ValueError("no good")

    monkeypatch.setattr(Destripe, "apply", refuse)
    session, root = mag_site
    _third_grid(session, root)
    dock = world.dock
    dock.set_scope("site")
    session.mag.set_mag_step_enabled("M2", 1, True)
    assert dock.current_map().grids == ("M1", "M3")
    dock.hide()
    session.mag.set_mag_step_enabled("M2", 1, False)
    assert dock.current_map().grids == ("M1", "M2", "M3")


def test_whole_site_leaves_a_grid_whose_file_is_gone_out_and_names_it(world, mag_site):
    """The owner's answer on #306: a .dat deleted, moved or reshaped on disk leaves
    its grid out of the whole site, named; the other grids are still drawn."""
    session, root = mag_site
    _third_grid(session, root)
    dock = world.dock
    dock.set_scope("site")
    assert dock.current_map().grids == ("M1", "M2", "M3")
    (root / "raw" / "mag" / "m2.dat").rename(root / "raw" / "mag" / "m2.dat.away")
    dock.set_scope("grid")
    dock.set_scope("site")
    assert dock.current_map().grids == ("M1", "M3")
    assert dock.status() == "Left out of the whole site, its file can't be read: M2 (m2.dat)."
    assert world.errors == []
    (root / "raw" / "mag" / "m2.dat.away").rename(root / "raw" / "mag" / "m2.dat")
    dock.set_scope("grid")
    dock.set_scope("site")
    assert dock.current_map().grids == ("M1", "M2", "M3")
    assert dock.status() == ""
