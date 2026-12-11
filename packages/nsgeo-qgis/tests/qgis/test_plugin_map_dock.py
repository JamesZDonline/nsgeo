"""M22 (#244): the Map panel and its instrument switch."""

from __future__ import annotations

import pytest
from nsgeo.geometry.grid import Grid
from nsgeo_qgis.instruments import present
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.map_dock import MapDock
from plugin_testing import CRS, LAT0, LON0, M_PER_DEG, open_gps, synthetic_gps_dzt
from qgis.PyQt.QtWidgets import QWidget

GPR = Grid("G1", (500.0, 700.0), 0.0, 20.0, 20.0, CRS, 1.0)
MAG = Grid("M1", (100.0, 100.0), 0.0, 4.0, 4.0, CRS, 0.5, instrument="mag")


def _site(tmp_path, *grids):
    session = SiteSession()
    tmp_path.mkdir(parents=True, exist_ok=True)
    session.new_site(tmp_path)
    for grid in grids:
        session.add_grid(grid)
    return session


def _tab_texts(dock):
    return [dock.tabs.tabText(i) for i in range(dock.tabs.count())]


def _dock(session):
    gpr, mag = QWidget(), QWidget()
    dock = MapDock(session, [("gpr", "GPR", gpr), ("mag", "Magnetometer", mag)])
    return dock, gpr, mag


def test_the_map_panel_takes_the_slices_panels_place(mag_site):
    dock, _, _ = _dock(mag_site[0])
    assert dock.objectName() == "nsgeoSlicesDock"
    assert dock.windowTitle() == "nsgeo Map"


def test_present_lists_instruments_in_order(mag_site, tmp_path):
    assert present(mag_site[0]) == ["gpr", "mag"]
    assert present(_site(tmp_path / "a", GPR)) == ["gpr"]
    assert present(_site(tmp_path / "b", MAG)) == ["mag"]
    assert present(_site(tmp_path / "c")) == []
    loose = _site(tmp_path / "d")
    loose.set_site_crs(CRS)
    gps = synthetic_gps_dzt(
        tmp_path / "d" / "raw",
        "L.DZT",
        [(t, LAT0 + t * 0.1 / M_PER_DEG, LON0, 4) for t in (25, 175)],
        n_traces=200,
        traces_per_metre=10.0,
    )
    loose.add_lines([open_gps(gps)])
    assert present(loose) == ["gpr"]
    assert present(SiteSession()) == []


@pytest.mark.parametrize(("grids", "page"), [((GPR,), "gpr"), ((MAG,), "mag"), ((), "gpr")])
def test_no_switch_for_one_instrument_or_none(qgis_app, tmp_path, grids, page):
    session = SiteSession()
    dock, gpr, mag = _dock(session)
    tmp_path.mkdir(parents=True, exist_ok=True)
    session.new_site(tmp_path)
    for grid in grids:
        session.add_grid(grid)
    session.site_opened.emit()
    assert dock.switch.isHidden()
    assert dock.stack.currentWidget() is {"gpr": gpr, "mag": mag}[page]


def test_two_instruments_show_two_tabs(mag_site):
    """M22 walk A1: tabs, not push buttons, which lined up oddly with the
    pages' own This grid / Whole site buttons."""
    dock, gpr, mag = _dock(mag_site[0])
    dock.set_instruments(["gpr", "mag"])
    assert _tab_texts(dock) == ["GPR", "Magnetometer"]
    assert dock.tabs.isVisibleTo(dock.switch)
    assert dock.combo.isHidden()
    assert dock.instrument() == "gpr"
    assert dock.tabs.currentIndex() == 0
    dock.tabs.setCurrentIndex(1)
    assert dock.stack.currentWidget() is mag
    assert dock.instrument() == "mag"
    dock.set_instrument("gpr")
    assert dock.tabs.currentIndex() == 0
    assert dock.stack.currentWidget() is gpr


def test_three_instruments_show_a_dropdown(mag_site):
    pages = [
        (k, label, QWidget())
        for k, label in (("gpr", "GPR"), ("mag", "Magnetometer"), ("res", "Resistivity"))
    ]
    dock = MapDock(mag_site[0], pages)
    dock.set_instruments(["gpr", "mag", "res"])
    assert dock.tabs.isHidden()
    assert [dock.combo.itemText(i) for i in range(3)] == ["GPR", "Magnetometer", "Resistivity"]
    assert dock.instrument() == "gpr"
    dock.combo.setCurrentIndex(2)
    assert dock.stack.currentWidget() is pages[2][2]
    assert dock.instrument() == "res"
    assert dock.combo.currentData() == "res"


def test_a_site_opens_on_gpr_when_it_has_any(mag_site):
    session, _ = mag_site
    dock, _, _ = _dock(session)
    dock.set_instrument("mag")
    session.site_opened.emit()
    assert dock.instrument() == "gpr"


def test_a_mag_only_site_opens_on_mag(qgis_app, tmp_path):
    session = SiteSession()
    dock, _, _ = _dock(session)
    tmp_path.mkdir(parents=True, exist_ok=True)
    session.new_site(tmp_path)
    session.add_grid(MAG)
    session.site_opened.emit()
    assert dock.instrument() == "mag"


def test_the_switch_follows_grids_added_and_removed(qgis_app, tmp_path):
    session = _site(tmp_path, GPR)
    dock, _, _ = _dock(session)
    session.site_opened.emit()
    assert dock.switch.isHidden()
    session.add_grid(MAG)
    assert not dock.switch.isHidden()
    assert _tab_texts(dock) == ["GPR", "Magnetometer"]
    assert dock.instrument() == "gpr"
    dock.set_instrument("mag")
    assert dock.tabs.currentIndex() == 1
    session.remove_grid("M1")
    assert dock.switch.isHidden()
    assert dock.instrument() == "gpr"


def test_the_magnetometer_tab_stays_chosen_when_a_grid_is_added(qgis_app, tmp_path):
    """A grid change rebuilds the tabs; with both instruments still there, the
    Magnetometer tab stays the chosen one and its page stays shown."""
    session = _site(tmp_path, GPR, MAG)
    dock, _, mag = _dock(session)
    session.site_opened.emit()
    dock.tabs.setCurrentIndex(1)
    assert dock.instrument() == "mag"
    session.add_grid(Grid("G2", (540.0, 700.0), 0.0, 20.0, 20.0, CRS, 1.0))
    assert _tab_texts(dock) == ["GPR", "Magnetometer"]
    assert dock.tabs.currentIndex() == 1
    assert dock.instrument() == "mag"
    assert dock.stack.currentWidget() is mag


def test_closing_on_the_mag_page_then_opening_a_gpr_site_shows_gpr(mag_site, tmp_path):
    session, _ = mag_site
    dock, _, _ = _dock(session)
    session.site_opened.emit()
    assert not dock.switch.isHidden()
    dock.set_instrument("mag")
    assert dock.instrument() == "mag"
    session.close_site()
    assert dock.instrument() == "gpr"
    (tmp_path / "b").mkdir()
    session.new_site(tmp_path / "b")
    session.add_grid(GPR)
    session.site_opened.emit()
    assert dock.instrument() == "gpr"
    assert dock.switch.isHidden()


def test_an_unknown_instrument_does_nothing(qgis_app):
    dock, _, _ = _dock(SiteSession())
    dock.set_instrument("res")
    assert dock.instrument() == "gpr"


def test_removing_the_last_grid_on_the_mag_page_shows_gpr(qgis_app, tmp_path):
    session = _site(tmp_path, MAG)
    dock, gpr, _ = _dock(session)
    session.site_opened.emit()
    assert dock.instrument() == "mag"
    session.remove_grid("M1")
    assert dock.instrument() == "gpr"
    assert dock.stack.currentWidget() is gpr


def test_the_stack_is_as_wide_as_the_shown_page_only(qgis_app):
    from qgis.PyQt.QtCore import QSize

    class Sized(QWidget):
        def __init__(self, width):
            super().__init__()
            self._size = QSize(width, 100)

        def sizeHint(self):
            return self._size

    narrow, wide = Sized(300), Sized(500)
    dock = MapDock(SiteSession(), [("gpr", "GPR", narrow), ("mag", "Magnetometer", wide)])
    assert dock.stack.sizeHint().width() == 300
    dock.set_instruments(["gpr", "mag"])
    dock.set_instrument("mag")
    assert dock.stack.sizeHint().width() == 500
    dock.set_instrument("gpr")
    assert dock.stack.sizeHint().width() == 300


def test_a_failing_switch_is_reported_through_error(qgis_app, monkeypatch):
    dock, _, _ = _dock(SiteSession())
    dock.set_instruments(["gpr", "mag"])
    errors: list[str] = []
    dock.error.connect(errors.append)

    def refuse(_page):
        raise RuntimeError("no stack")

    monkeypatch.setattr(dock.stack, "setCurrentWidget", refuse)
    dock.tabs.setCurrentIndex(1)
    assert errors and "no stack" in errors[-1]
    dock.set_instrument("mag")
    assert len(errors) >= 2
