"""Add data: one dialog, a Grid page and a GPS page, the switch between them
(M17b Task 4, #134, decision 15)."""

from __future__ import annotations

import dataclasses
import math

import pytest
from nsgeo.geometry import Grid, GridPlacement
from nsgeo.model.survey import Line
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.add_data_dialog import (
    GPS,
    GRID,
    MODE_KEY,
    AddDataDialog,
    opening_mode,
)
from nsgeo_qgis.ui.import_dialog import COL_DIR, COL_NOTE, COL_OFFSET, COL_START
from plugin_testing import synthetic_dzt, synthetic_gps_dzt
from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsProject, QgsSettings
from qgis.PyQt.QtCore import QEvent, QPoint
from qgis.PyQt.QtWidgets import QMessageBox

LAT0, LON0 = 45.2, 10.5
M_PER_DEG = 6_371_000.0 * 3.141592653589793 / 180.0
GRID_A = Grid("A", (500_000.0, 5_000_000.0), 0.0, 5.0, 11.0, "EPSG:32632", 0.5)
CHOOSE_GRID = "Choose a grid, or make one with New GPR grid…"


def name_it(dialog, name="N1"):
    """Name the new grid a GPS import makes and type its spacing (one file: nothing to measure)."""
    dialog.gps_page.name_edit.setText(name)
    dialog.gps_page.spacing.setValue(0.5)


def gps_file(folder, name, fixes=True):
    track = [(t, LAT0 + t * 0.1 / M_PER_DEG, LON0, 4) for t in (25, 75, 125, 175)] if fixes else []
    return synthetic_gps_dzt(folder, name, track, traces_per_metre=10.0)


@pytest.fixture(autouse=True)
def _mode_memory(qgis_app):
    """Nothing remembered at the start (conftest puts the user's value back)."""
    QgsSettings().remove(MODE_KEY)
    yield
    qgis_app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture(autouse=True)
def _project_utm(qgis_app):
    project = QgsProject.instance()
    old = project.crs()
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:32632"))
    yield
    project.setCrs(old)


@pytest.fixture
def session(qgis_app, tmp_path):
    s = SiteSession()
    (tmp_path / "site").mkdir()
    s.new_site(tmp_path / "site")
    s.add_grid(GRID_A)
    return s


@pytest.fixture
def bare_session(qgis_app, tmp_path):
    s = SiteSession()
    (tmp_path / "site").mkdir()
    s.new_site(tmp_path / "site")
    return s


# ---- the switch ----------------------------------------------------------------


def test_grid_is_checked_first_when_nothing_is_remembered(session):
    d = AddDataDialog(session, grid_id="A")
    assert d.mode() == GRID
    assert d.grid_button.isChecked() and not d.gps_button.isChecked()
    assert (d.grid_button.text(), d.gps_button.text()) == ("Grid", "GPS")
    d.reject()


def test_set_mode_swaps_the_page_retitles_and_hides_the_note(session, tmp_path):
    d = AddDataDialog(session, grid_id="A", mode=GRID)
    d.show()
    d.add_files([gps_file(tmp_path / "raw", "FILE__001.DZT")])
    assert d.gps_note.isVisibleTo(d)
    d.set_mode(GPS)
    assert d.mode() == GPS and d.gps_button.isChecked() and not d.grid_button.isChecked()
    assert d.gps_page.isVisibleTo(d) and not d.grid_page.isVisibleTo(d)
    assert not d.gps_note.isVisibleTo(d)
    assert d.windowTitle() == d.gps_page.title() == "Add GPR data into A"  # opened on A
    d.set_mode(GRID)
    assert d.windowTitle() == "Add GPR data into A"
    d.reject()


def test_the_switch_buttons_keep_their_place_as_the_note_comes_and_goes(session, tmp_path):
    # Walkthrough W2: hiding the GPS note must not widen or move the buttons.
    d = AddDataDialog(session, grid_id="A", mode=GRID)
    d.show()
    QgsApplication.processEvents()
    before = (d.grid_button.geometry(), d.gps_button.geometry())
    d.add_files([gps_file(tmp_path / "raw", "FILE__001.DZT")])
    QgsApplication.processEvents()
    assert d.gps_note.isVisible()
    assert (d.grid_button.geometry(), d.gps_button.geometry()) == before
    d.set_mode(GPS)
    QgsApplication.processEvents()
    assert not d.gps_note.isVisible()
    assert (d.grid_button.geometry(), d.gps_button.geometry()) == before
    d.reject()


def test_the_switch_buttons_are_exclusive(session):
    d = AddDataDialog(session, grid_id="A", mode=GRID)
    d.gps_button.click()
    assert d.mode() == GPS and not d.grid_button.isChecked()
    d.gps_button.click()  # clicking the checked one does not uncheck it
    assert d.gps_button.isChecked()
    d.grid_button.click()
    assert d.mode() == GRID and not d.gps_button.isChecked()
    d.reject()


def test_the_import_button_follows_the_current_page(session, tmp_path):
    d = AddDataDialog(session, grid_id="A", mode=GRID)
    assert not d.import_button.isEnabled()
    d.add_files([synthetic_dzt(tmp_path / "raw", f"FILE__00{i}.DZT") for i in (1, 2)])
    assert d.import_button.text() == "Import 2 line(s) into A" and d.import_button.isEnabled()
    d.set_mode(GPS)  # tape-only files: GPS has nothing ready, so they are handed on
    assert d.import_button.text() == "Hand on 2 file(s) to Grid"
    assert d.import_button.isEnabled()
    d.reject()


# ---- carrying the files across -------------------------------------------------


def test_the_files_and_their_edits_cross_the_switch_both_ways(session, tmp_path):
    files = [synthetic_dzt(tmp_path / "raw", f"FILE__00{i}.DZT", n_traces=60) for i in (1, 2, 3)]
    d = AddDataDialog(session, grid_id="A", mode=GRID)
    d.add_files(files)
    g = d.grid_page
    g.set_offset(1, 3.25)
    g.set_direction(2, -1 if g.rows[2].direction == 1 else 1)
    flipped = g.rows[2].direction
    d.set_mode(GPS)
    assert [p.name for p in d.gps_page.paths()] == [f.name for f in files]
    d.set_mode(GRID)
    assert d.grid_page.rows[1].offset == 3.25 and d.grid_page.rows[1].offset_edited
    assert d.grid_page.rows[2].direction == flipped and d.grid_page.rows[2].direction_edited
    d.reject()


def test_removing_a_file_on_the_gps_page_drops_it_from_the_grid_page(session, tmp_path):
    files = [synthetic_dzt(tmp_path / "raw", f"FILE__00{i}.DZT", n_traces=60) for i in (1, 2, 3)]
    d = AddDataDialog(session, grid_id="A", mode=GRID)
    d.add_files(files)
    d.grid_page.set_offset(2, 4.5)
    d.set_mode(GPS)
    d.gps_page.table.selectRow(0)
    d.gps_page.remove_selected()
    d.set_mode(GRID)
    assert [r.path.name for r in d.grid_page.rows] == ["FILE__002.DZT", "FILE__003.DZT"]
    assert d.grid_page.rows[1].offset == 4.5 and d.grid_page.rows[1].offset_edited
    d.reject()


def test_the_gps_pages_destagger_survives_a_round_trip(session, tmp_path):
    d = AddDataDialog(session, grid_id="A", mode=GPS)
    d.gps_page.shift.setValue(0.25)
    d.set_mode(GRID)
    d.set_mode(GPS)
    assert d.gps_page.shift.value() == 0.25
    d.reject()


# ---- the GPS note ------------------------------------------------------------------


def test_the_note_counts_files_with_a_usable_dzg(session, tmp_path):
    raw = tmp_path / "raw"
    d = AddDataDialog(session, grid_id="A", mode=GRID)
    d.show()
    assert not d.gps_note.isVisibleTo(d)
    d.add_files(
        [
            gps_file(raw, "FILE__001.DZT"),
            gps_file(raw, "FILE__002.DZT"),
            synthetic_dzt(raw, "FILE__003.DZT"),
        ]
    )
    assert d.gps_note.text() == "2 of 3 files have a GPS log beside them."
    assert d.gps_note.isVisibleTo(d)
    d.reject()


def test_a_dzg_with_no_rtk_fix_does_not_count(session, tmp_path):
    raw = tmp_path / "raw"
    d = AddDataDialog(session, grid_id="A", mode=GRID)
    d.show()
    d.add_files([gps_file(raw, "FILE__001.DZT", fixes=False)])
    assert not d.gps_note.isVisibleTo(d)
    d.reject()


def test_one_file_with_a_log_reads_in_the_singular(session, tmp_path):
    d = AddDataDialog(session, grid_id="A", mode=GRID)
    d.show()
    d.add_files([gps_file(tmp_path / "raw", "FILE__001.DZT")])
    assert d.gps_note.text() == "This file has a GPS log beside it."
    d.reject()


def test_the_note_never_shows_in_gps_mode(session, tmp_path):
    d = AddDataDialog(session, grid_id="A", mode=GPS)
    d.show()
    d.add_files([gps_file(tmp_path / "raw", "FILE__001.DZT")])
    assert not d.gps_note.isVisibleTo(d)
    d.reject()


# ---- a site with no grid -----------------------------------------------------------


def test_grid_mode_on_a_site_with_no_grid_says_so_and_gps_is_still_offered(bare_session, tmp_path):
    d = AddDataDialog(bare_session, mode=GRID)
    assert d.grid_page.status.text() == CHOOSE_GRID
    assert not d.import_button.isEnabled()
    assert d.windowTitle() == "Add GPR data"
    d.add_files([synthetic_dzt(tmp_path / "raw", "FILE__001.DZT")])
    assert not d.import_button.isEnabled()
    assert d.gps_button.isEnabled()
    d.set_mode(GPS)
    assert d.mode() == GPS
    d.reject()


# ---- mode memory -------------------------------------------------------------------


def test_a_grid_import_remembers_grid_and_a_gps_import_remembers_gps(session, tmp_path):
    raw = tmp_path / "raw"
    d = AddDataDialog(session, mode=GPS)
    d.add_files([gps_file(raw, "FILE__001.DZT")])
    name_it(d)
    d.accept()
    assert QgsSettings().value(MODE_KEY) == GPS
    d = AddDataDialog(session, grid_id="A", mode=GRID)
    d.add_files([synthetic_dzt(raw, "FILE__002.DZT")])
    d.accept()
    assert QgsSettings().value(MODE_KEY) == GRID


def test_cancel_and_a_refused_import_write_nothing(session, tmp_path):
    d = AddDataDialog(session, grid_id="A", mode=GPS)
    d.add_files([gps_file(tmp_path / "raw", "FILE__001.DZT")])
    d.reject()
    assert QgsSettings().value(MODE_KEY, None) is None
    d = AddDataDialog(session, grid_id="A", mode=GRID)
    d.accept()  # nothing to import
    assert QgsSettings().value(MODE_KEY, None) is None
    d.reject()


def _grid(gid, east):
    return Grid(gid, (east, 5_000_000.0), 0.0, 5.0, 11.0, "EPSG:32632", 0.5)


def test_opening_mode_follows_what_a_grid_holds(session, tmp_path):
    for gid, east in (("B", 600_000.0), ("C", 700_000.0)):
        session.add_grid(_grid(gid, east))
    raw = tmp_path / "raw"
    gps = AddDataDialog(session, mode=GPS)
    gps.add_files([gps_file(raw, "FILE__001.DZT")])
    name_it(gps)
    gps.accept()
    (gps_key,) = session.keys()
    session.move_lines([gps_key], "B")  # B: all GPS
    tape_path = synthetic_dzt(raw, "FILE__002.DZT")
    session.add_lines([Line.open(tape_path, GridPlacement("C", "y", 0.25, 0.0, 1, "t"))])
    for remembered in (GRID, GPS):
        QgsSettings().setValue(MODE_KEY, remembered)
        assert opening_mode(session, "B") == GPS  # all GPS
        assert opening_mode(session, "C") == GRID  # all tape
        assert opening_mode(session, "A") == remembered  # empty
        assert opening_mode(session, None) == remembered  # no grid
    session.move_lines([gps_key], "C")  # C: tape and GPS
    QgsSettings().setValue(MODE_KEY, GPS)
    assert opening_mode(session, "C") == GPS
    QgsSettings().setValue(MODE_KEY, GRID)
    assert opening_mode(session, "C") == GRID  # mixed: the remembered mode


# ---- the plugin --------------------------------------------------------------------


@pytest.fixture
def plugin(fake_iface, tmp_path, answer_modal):
    import nsgeo_qgis

    p = nsgeo_qgis.classFactory(fake_iface)
    p.initGui()
    yield p
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
    p.unload()


def test_the_toolbar_has_an_add_data_button_in_place_of_the_two_imports(
    fake_iface, tmp_path, answer_modal
):
    import nsgeo_qgis
    from qgis.PyQt.QtWidgets import QToolButton

    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    button = plugin.toolbar.widgetForAction(plugin.act_add_data)
    assert isinstance(button, QToolButton) and button.text() == "Add data"
    assert button.popupMode() == QToolButton.ToolButtonPopupMode.InstantPopup
    assert button.toolTip() == (
        "Add survey data to the site: GPR lines placed by a grid's tapes or by GPS, "
        "or magnetometer grid files."
    )
    assert [a.text() for a in button.menu().actions()] == ["GPR…", "Magnetometer…"]
    actions = plugin.toolbar_actions
    assert actions.index(plugin.act_add_data) == actions.index(plugin.act_add_grid) + 1
    texts = [a.text() for a in plugin.toolbar.actions()]
    assert "Import DZT…" not in texts and "Import GPS lines…" not in texts
    assert not plugin.act_add_data.isEnabled()
    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    assert plugin.act_add_data.isEnabled()
    plugin.session.close_site()
    assert not plugin.act_add_data.isEnabled()
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
    plugin.unload()
    assert plugin.act_add_data is None and plugin.add_data_flow.add_data_dialog is None
    assert plugin.act_add_mag is None and plugin.add_data_flow.mag_import_dialog is None


def test_gpr_opens_one_dialog_and_a_second_press_raises_it(plugin, tmp_path):
    plugin.act_add_gpr.trigger()
    assert plugin.add_data_flow.add_data_dialog is None  # no site: nothing opens
    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    plugin.session.add_grid(GRID_A)
    plugin.act_add_gpr.trigger()
    first = plugin.add_data_flow.add_data_dialog
    assert first is not None and first.isVisible() and first.mode() == GRID
    plugin.act_add_gpr.trigger()
    assert plugin.add_data_flow.add_data_dialog is first
    first.reject()
    assert plugin.add_data_flow.add_data_dialog is None


def test_the_survey_panels_add_gpr_data_opens_it_on_that_grid_in_its_mode(plugin, tmp_path):
    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    plugin.session.add_grid(GRID_A)
    plugin.session.add_grid(_grid("B", 600_000.0))
    plugin.survey_dock.import_requested.emit("B")
    d = plugin.add_data_flow.add_data_dialog
    assert d is not None and d.grid_page.grid_combo.currentData() == "B"
    d.reject()
    path = gps_file(tmp_path / "raw", "FILE__001.DZT")
    dlg = AddDataDialog(plugin.session, mode=GPS)
    dlg.add_files([path])
    name_it(dlg)
    dlg.accept()
    (key,) = plugin.session.keys()
    plugin.session.move_lines([key], "B")
    plugin.survey_dock.import_requested.emit("B")
    d = plugin.add_data_flow.add_data_dialog
    assert d is not None and d.mode() == GPS  # B holds only GPS lines
    QgsSettings().setValue(MODE_KEY, GRID)
    plugin.survey_dock.import_requested.emit("A")  # raised, no files: switched to A's mode
    assert plugin.add_data_flow.add_data_dialog is d and d.mode() == GRID
    assert d.grid_page.grid_combo.currentData() == "A"
    d.reject()


def test_the_toolbar_opens_the_grid_page_on_no_grid_and_gps_on_new_grid(
    plugin, tmp_path, monkeypatch
):
    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    plugin.session.add_grid(GRID_A)
    monkeypatch.setattr(plugin.survey_dock, "target_grid_id", lambda: "A")
    QgsSettings().setValue(MODE_KEY, GPS)
    plugin.act_add_gpr.trigger()
    d = plugin.add_data_flow.add_data_dialog
    assert d.mode() == GPS
    assert d.grid_page.grid_combo.currentData() is None and d.gps_page.target() is None
    plugin.survey_dock.import_requested.emit("A")  # a grid's own Add GPR data…: that grid
    assert d.grid_page.grid_combo.currentData() == "A" and d.gps_page.target() == "A"
    d.reject()


def test_new_gpr_grid_opens_a_gpr_grid_dialog_sized_from_the_files(plugin, tmp_path):
    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    plugin.add_data_flow.open_add_data_dialog(None, GRID)
    d = plugin.add_data_flow.add_data_dialog
    d.add_files(
        [synthetic_dzt(tmp_path / "raw", "FILE__001.DZT", n_traces=296, traces_per_metre=10.0)]
    )
    d.grid_page.new_grid_button.click()
    g = plugin.grid_dialog_flow.grid_dialog
    assert g is not None and g.instrument == "gpr" and not g.instrument_combo.isEnabled()
    assert (g.size_x.value(), g.size_y.value()) == (1.0, 30.0)
    assert (
        g.files_hint.text()
        == "From the files: longest line 29.60 m; 1 line(s) × 0.5 m = 0.50 m across"
    )
    g.reject()
    d.reject()


def test_ok_makes_the_new_grid_the_imports_target_even_with_files_and_a_grid(plugin, tmp_path):
    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    plugin.session.add_grid(GRID_A)
    plugin.add_data_flow.open_add_data_dialog("A", GRID)
    d = plugin.add_data_flow.add_data_dialog
    d.add_files([synthetic_dzt(tmp_path / "raw", "FILE__001.DZT")])
    d.grid_page.new_grid_button.click()
    g = plugin.grid_dialog_flow.grid_dialog
    g.id_edit.setText("G2")
    g.accept()
    assert d.grid_page.grid_combo.currentData() == "G2"
    assert d.import_button.text() == "Import 1 line(s) into G2"
    d.reject()


def test_new_gpr_grid_with_no_files_opens_at_the_usual_size_and_still_adopts(plugin, tmp_path):
    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    plugin.add_data_flow.open_add_data_dialog(None, GRID)
    d = plugin.add_data_flow.add_data_dialog
    d.grid_page.new_grid_button.click()
    g = plugin.grid_dialog_flow.grid_dialog
    assert (g.size_x.value(), g.size_y.value()) == (10.0, 10.0)
    assert g.files_hint.isHidden() and not g.instrument_combo.isEnabled()
    g.id_edit.setText("G1")
    g.accept()
    assert d.grid_page.grid_combo.currentData() == "G1"
    d.reject()


def test_new_gpr_grid_is_refused_while_another_grid_dialog_is_open(plugin, tmp_path):
    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    shown = []
    plugin.message = lambda text, level=None, **kw: shown.append(text)  # type: ignore[method-assign]
    plugin.grid_dialog_flow.open_grid_dialog(None)
    other = plugin.grid_dialog_flow.grid_dialog
    plugin.add_data_flow.open_add_data_dialog(None, GRID)
    plugin.add_data_flow.add_data_dialog.grid_page.new_grid_button.click()
    assert plugin.grid_dialog_flow.grid_dialog is other and shown == [
        "Close the open grid dialog first."
    ]
    assert other.isVisible()
    assert plugin.add_data_flow.add_data_dialog.isVisible()
    other.reject()
    plugin.add_data_flow.add_data_dialog.reject()


def test_new_gpr_grid_hides_add_data_until_its_grid_dialog_closes(plugin, tmp_path):
    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    plugin.add_data_flow.open_add_data_dialog(None, GRID)
    d = plugin.add_data_flow.add_data_dialog
    d.grid_page.new_grid_button.click()
    g = plugin.grid_dialog_flow.grid_dialog
    assert d.isHidden() and g.isVisible()
    g.id_edit.setText("G2")
    g.accept()
    assert d.isVisible() and d.grid_page.grid_combo.currentData() == "G2"
    d.grid_page.new_grid_button.click()
    g = plugin.grid_dialog_flow.grid_dialog
    assert d.isHidden()
    g.reject()
    assert d.isVisible() and d.grid_page.grid_combo.currentData() == "G2"
    d.reject()


def test_a_second_new_gpr_grid_click_raises_its_own_dialog_without_a_message(plugin, tmp_path):
    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    shown = []
    plugin.message = lambda text, level=None, **kw: shown.append(text)  # type: ignore[method-assign]
    plugin.add_data_flow.open_add_data_dialog(None, GRID)
    d = plugin.add_data_flow.add_data_dialog
    d.grid_page.new_grid_button.click()
    g = plugin.grid_dialog_flow.grid_dialog
    g.hide()  # as while a corner is picked
    d.grid_page.new_grid_button.click()
    assert plugin.grid_dialog_flow.grid_dialog is g and g.isVisible()
    assert shown == []
    g.reject()
    d.reject()


def test_a_slot_failure_on_new_gpr_grid_is_reported_not_raised(plugin, tmp_path, monkeypatch):
    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    shown = []
    plugin.message = lambda text, level=None, **kw: shown.append(text)  # type: ignore[method-assign]
    plugin.add_data_flow.open_add_data_dialog(None, GRID)
    d = plugin.add_data_flow.add_data_dialog

    def boom(*_a, **_k):
        raise RuntimeError("no suggestion")

    monkeypatch.setattr(d, "size_suggestion", boom)
    d.grid_page.new_grid_button.click()
    assert any("no suggestion" in m for m in shown)
    d.reject()


def test_adopting_a_new_grid_ends_a_hand_on(session, tmp_path):
    d, _ = handed_on_dialog(session, tmp_path)
    d.accept()
    page = d.grid_page
    assert page.banner.isVisibleTo(d) and not page.first_offset.isVisibleTo(d)
    session.add_grid(dataclasses.replace(GRID_A, id="N1"))
    page.adopt_grid("N1")
    assert not page.banner.isVisibleTo(d)
    assert page.first_offset.isVisibleTo(d)
    assert page.direction_alternate.isVisibleTo(d)
    d.reject()


def test_a_grid_made_after_add_data_closed_is_added_and_retargets_nothing(plugin, tmp_path):
    from qgis.core import Qgis

    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    shown = []
    plugin.message = lambda text, level=None, **kw: shown.append((text, level))  # type: ignore[method-assign]
    plugin.add_data_flow.open_add_data_dialog(None, GRID)
    plugin.add_data_flow.add_data_dialog.grid_page.new_grid_button.click()
    g = plugin.grid_dialog_flow.grid_dialog
    plugin.add_data_flow.add_data_dialog.reject()
    plugin.add_data_flow.open_add_data_dialog(None, GRID)  # a different dialog now
    reopened = plugin.add_data_flow.add_data_dialog
    g.id_edit.setText("G2")
    g.accept()
    assert plugin.session.grid("G2") is not None
    assert reopened.grid_page.grid_combo.currentData() is None
    assert not [t for t, lvl in shown if lvl == Qgis.MessageLevel.Critical]
    reopened.reject()


def test_a_failed_switch_still_adds_the_grid_and_warns(plugin, tmp_path, monkeypatch):
    from qgis.core import Qgis

    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    plugin.add_data_flow.open_add_data_dialog(None, GRID)
    d = plugin.add_data_flow.add_data_dialog

    def boom(grid_id):
        raise RuntimeError("boom")

    monkeypatch.setattr(d, "adopt_grid", boom)
    shown = []
    plugin.message = lambda text, level=None, **kw: shown.append((text, level))  # type: ignore[method-assign]
    d.grid_page.new_grid_button.click()
    g = plugin.grid_dialog_flow.grid_dialog
    g.id_edit.setText("G2")
    g.accept()
    assert plugin.session.grid("G2") is not None
    assert (
        "grid G2 was added, but Add data could not switch to it: boom",
        Qgis.MessageLevel.Warning,
    ) in shown
    assert not [t for t, lvl in shown if lvl == Qgis.MessageLevel.Critical]
    assert not [t for t, _ in shown if "could not save the grid" in t]
    d.reject()


def test_imported_batches_reach_the_message_bar(plugin, tmp_path):
    from qgis.core import Qgis

    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    plugin.session.add_grid(GRID_A)
    shown: list = []
    plugin.message = lambda text, level=None, title="nsgeo": shown.append((text, level))  # type: ignore[method-assign]
    plugin.add_data_flow.open_add_data_dialog("A", GRID)
    d = plugin.add_data_flow.add_data_dialog
    d.add_files([synthetic_dzt(tmp_path / "raw", "FILE__001.DZT")])
    d.accept()
    assert [t for t, _ in shown] == ["imported 1 line(s)"]
    assert shown[0][1] == Qgis.MessageLevel.Info


def test_a_dialog_destroyed_without_finished_is_cleared_too(plugin, tmp_path):
    from qgis.PyQt.QtWidgets import QApplication

    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    plugin.session.add_grid(GRID_A)
    plugin.add_data_flow.open_add_data_dialog("A", GRID)
    dialog = plugin.add_data_flow.add_data_dialog
    dialog.setParent(None)
    dialog.deleteLater()
    QApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)
    assert plugin.add_data_flow.add_data_dialog is None
    plugin.add_data_flow.open_add_data_dialog("A", GRID)
    assert (
        plugin.add_data_flow.add_data_dialog is not None
        and plugin.add_data_flow.add_data_dialog is not dialog
    )


# ---- the grids move under an open dialog -------------------------------------------


def test_retarget_goes_ahead_while_the_dialog_has_files_but_no_grid(bare_session, tmp_path):
    d = AddDataDialog(bare_session, mode=GRID)
    d.add_files([synthetic_dzt(tmp_path / "raw", "FILE__001.DZT")])
    bare_session.add_grid(GRID_A)
    bare_session.add_grid(_grid("B", 600_000.0))
    assert d.grid_page.grid_combo.currentData() is None  # on "—": nothing chosen it
    d.retarget("A")  # files but no grid: goes ahead
    assert d.grid_page.grid_combo.currentData() == "A"
    d.retarget("B")  # files and a grid now: left alone
    assert d.grid_page.grid_combo.currentData() == "A"
    d.reject()
    d = AddDataDialog(bare_session, mode=GRID)
    d.add_files([synthetic_dzt(tmp_path / "raw", "FILE__002.DZT")])
    d.retarget("B")
    assert d.grid_page.grid_combo.currentData() == "B"
    d.reject()


def test_an_added_grid_leaves_a_chosen_target_and_its_edits_alone(session, tmp_path):
    d = AddDataDialog(session, grid_id="A", mode=GRID)
    d.add_files([synthetic_dzt(tmp_path / "raw", f"FILE__00{i}.DZT") for i in (1, 2)])
    d.grid_page.set_offset(1, 3.25)
    session.add_grid(_grid("B", 600_000.0))
    assert d.grid_page.grid_combo.count() == 3
    assert d.grid_page.grid_combo.currentData() == "A"
    assert d.grid_page.rows[1].offset == 3.25
    d.reject()


# ---- a page that never picks a grid by itself ---------------------------------------


def test_opened_without_a_grid_the_page_starts_on_none_even_when_the_site_has_grids(
    session, tmp_path
):
    d = AddDataDialog(session, mode=GRID)
    combo = d.grid_page.grid_combo
    assert [combo.itemText(i) for i in range(combo.count())] == ["—", "A"]
    assert combo.currentData() is None and d.grid_page.status.text() == CHOOSE_GRID
    d.add_files([synthetic_dzt(tmp_path / "raw", "FILE__001.DZT")])
    assert not d.import_button.isEnabled() and d.import_button.text() == "Import 1 line(s)"
    combo.setCurrentIndex(1)
    assert d.import_button.isEnabled() and d.grid_page.status.text() == ""
    d.reject()


def test_without_a_grid_the_spacing_is_half_a_metre_and_reversed_lines_have_no_start(
    bare_session, tmp_path
):
    d = AddDataDialog(bare_session, mode=GRID)
    page = d.grid_page
    assert page.spacing.value() == 0.5
    d.add_files([synthetic_dzt(tmp_path / "raw", f"FILE__00{i}.DZT") for i in (1, 2)])
    assert [page.table.item(r, COL_OFFSET).text() for r in (0, 1)] == ["0.25", "0.75"]
    assert page.table.item(1, COL_DIR).text() == "−1"
    assert (page.table.item(0, COL_START).text(), page.table.item(1, COL_START).text()) == (
        "0.00",
        "—",
    )
    assert "reversed direction" not in page.table.item(1, COL_NOTE).text()
    d.reject()


def test_a_grid_added_elsewhere_joins_the_list_but_is_not_chosen(bare_session, tmp_path):
    d = AddDataDialog(bare_session, mode=GRID)
    d.add_files([synthetic_dzt(tmp_path / "raw", "FILE__001.DZT")])
    bare_session.add_grid(GRID_A)
    assert d.grid_page.grid_combo.findData("A") == 1
    assert d.grid_page.grid_combo.currentData() is None and not d.import_button.isEnabled()
    assert d.grid_page.status.text() == CHOOSE_GRID
    d.reject()


def test_a_chosen_grid_removed_goes_back_to_none_and_says_so(session, tmp_path):
    session.add_grid(_grid("B", 600_000.0))
    d = AddDataDialog(session, grid_id="A", mode=GRID)
    d.add_files([synthetic_dzt(tmp_path / "raw", "FILE__001.DZT")])
    session.remove_grid("A")
    assert d.grid_page.grid_combo.currentData() is None
    assert d.grid_page.status.text() == "Grid A no longer exists. " + CHOOSE_GRID
    d.accept()
    assert session.keys() == [] and "no longer exists" in d.grid_page.status.text()
    d.reject()


def test_the_gps_page_opens_on_the_grid_the_dialog_was_opened_for(session):
    d = AddDataDialog(session, grid_id="A", mode=GPS)
    assert d.gps_page.target() == "A" and d.gps_page.target_combo.currentText() == "A"
    d.reject()
    d = AddDataDialog(session, mode=GPS)
    assert d.gps_page.target() is None  # New grid
    d.retarget("A")
    assert d.gps_page.target() == "A"
    d.reject()


# ---- files GPS cannot place: the hand-on (M17b Task 6) ---------------------------
from qgis.PyQt.QtGui import QColor  # noqa: E402

COS_LAT = math.cos(math.radians(LAT0))
DLON = 0.5 / (M_PER_DEG * COS_LAT)  # half a metre east, in degrees of longitude
AMBER = QColor("#fbf3df")


def survey(folder, missing=(3, 6), n=10, lost=()):
    """`n` files one half-metre apart, due north; the files at `missing` have no DZG,
    and the files at `lost` have every fix without RTK (quality 5)."""
    paths = []
    for i in range(n):
        name = f"FILE__{i:03d}.DZT"
        if i in missing:
            paths.append(synthetic_dzt(folder, name, traces_per_metre=10.0))
        else:
            q = 5 if i in lost else 4
            track = [
                (t, LAT0 + t * 0.1 / M_PER_DEG, LON0 + i * DLON, q) for t in (25, 75, 125, 175)
            ]
            paths.append(synthetic_gps_dzt(folder, name, track, traces_per_metre=10.0))
    return paths


def cell(page, r, col):
    return page.table.item(r, col)


def handed_on_dialog(session, tmp_path, canvas=None):
    batches: list[list] = []
    d = AddDataDialog(session, mode=GPS, canvas=canvas)
    d.imported.connect(batches.append)
    d.add_files(survey(tmp_path / "raw"))
    d.gps_page.target_combo.setCurrentIndex(0)  # New grid
    d.gps_page.name_edit.setText("G4")
    return d, batches


def test_files_gps_cannot_place_are_handed_on_to_grid_mode_with_a_guess(session, tmp_path):
    d, batches = handed_on_dialog(session, tmp_path)
    d.accept()
    assert len(session.site.lines) == 8
    assert d.result() == 0  # not accepted: the dialog stays open
    assert d.mode() == GRID
    page = d.grid_page
    assert page.grid_combo.currentData() == "G4"
    assert [r.path.name for r in page.rows] == ["FILE__003.DZT", "FILE__006.DZT"]
    assert [r.offset for r in page.rows] == pytest.approx([1.75, 3.25], abs=0.02)
    assert [r.direction for r in page.rows] == [-1, -1]
    for r in range(2):
        for col in (COL_OFFSET, COL_DIR):
            assert cell(page, r, col).background().color() == AMBER
    assert cell(page, 0, COL_NOTE).text() == "between FILE__002 and FILE__004"
    assert cell(page, 1, COL_NOTE).text() == "between FILE__005 and FILE__007"
    assert page.banner.isVisibleTo(d)
    assert page.banner.text() == (
        "8 GPS line(s) are in G4. Place the other 2 file(s) by the tapes, "
        "or Cancel to leave them out. Offsets and directions are guessed from the GPS lines "
        "either side of each one."
    )
    assert not page.first_offset.isVisibleTo(d)
    assert not page.direction_alternate.isVisibleTo(d)
    texts = [t for t, _ in batches[0]]
    assert texts[0].startswith("imported 8 GPS line(s) into new grid G4")
    assert not any("not imported" in t for t in texts)
    assert d.import_button.text() == "Import 2 line(s) into G4"


def test_switching_mode_ends_the_hand_on_on_the_grid_page_too(session, tmp_path):
    d, _ = handed_on_dialog(session, tmp_path)
    d.accept()
    page = d.grid_page
    assert page.banner.isVisibleTo(d) and not page.first_offset.isVisibleTo(d)
    d.set_mode(GPS)
    d.set_mode(GRID)
    assert not page.banner.isVisibleTo(d)
    assert page.first_offset.isVisibleTo(d)
    assert page.direction_alternate.isVisibleTo(d)
    d.reject()


def test_importing_the_handed_on_files_adds_tape_lines_and_closes(session, tmp_path):
    d, batches = handed_on_dialog(session, tmp_path)
    d.accept()
    d.accept()
    lines = session.site.lines
    assert len(lines) == 10
    tape = [ln for ln in lines if isinstance(ln.placement, GridPlacement)]
    assert len(tape) == 2 and {ln.placement.grid_id for ln in tape} == {"G4"}
    assert d.result() == 1  # accepted
    assert len(batches) == 2


def test_cancel_after_the_hand_on_leaves_the_gps_lines_and_adds_nothing(session, tmp_path):
    d, _ = handed_on_dialog(session, tmp_path)
    d.accept()
    d.reject()
    assert len(session.site.lines) == 8
    assert not any(isinstance(ln.placement, GridPlacement) for ln in session.site.lines)


def test_editing_a_guessed_offset_clears_its_amber_and_note(session, tmp_path):
    d, _ = handed_on_dialog(session, tmp_path)
    d.accept()
    page = d.grid_page
    page.set_offset(0, 2.0)
    assert cell(page, 0, COL_OFFSET).background().color() != AMBER
    assert cell(page, 0, COL_NOTE).text() == ""
    assert cell(page, 1, COL_NOTE).text() != ""


def test_editing_a_guessed_direction_clears_the_rows_guess(session, tmp_path):
    d, _ = handed_on_dialog(session, tmp_path)
    d.accept()
    page = d.grid_page
    page.set_direction(0, 1)
    assert page.rows[0].guess == ""
    assert cell(page, 0, COL_DIR).background().color() != AMBER
    assert cell(page, 0, COL_NOTE).text() == ""
    assert page.rows[1].guess != ""


def test_an_already_in_the_site_refusal_is_not_handed_on(session, tmp_path):
    raw = tmp_path / "raw"
    paths = survey(raw, missing=())
    d = AddDataDialog(session, mode=GPS)
    d.add_files(paths)
    d.gps_page.name_edit.setText("G4")
    d.accept()
    assert d.result() == 1
    (extra,) = survey(tmp_path / "more", missing=(), n=1)
    d2 = AddDataDialog(session, mode=GPS)
    d2.add_files([paths[0], extra])
    d2.gps_page.target_combo.setCurrentIndex(d2.gps_page.target_combo.findData("G4"))
    d2.accept()
    assert len(session.site.lines) == 11
    assert d2.result() == 1 and d2.mode() == GPS  # closed as before: nothing to hand on


def test_the_hand_on_import_does_not_change_the_remembered_mode(session, tmp_path):
    d, _ = handed_on_dialog(session, tmp_path)
    d.accept()
    assert QgsSettings().value(MODE_KEY) == GPS
    d.accept()  # the tape Import of the leftovers
    assert QgsSettings().value(MODE_KEY) == GPS


def test_a_failing_guess_still_hands_the_files_on_without_one(session, tmp_path, monkeypatch):
    import nsgeo_qgis.ui.add_data_dialog as mod

    def boom(*_a, **_k):
        raise RuntimeError("no guess today")

    monkeypatch.setattr(mod, "guess_hand_on", boom)
    d, batches = handed_on_dialog(session, tmp_path)
    d.accept()
    assert len(session.site.lines) == 8 and d.mode() == GRID
    assert [r.path.name for r in d.grid_page.rows] == ["FILE__003.DZT", "FILE__006.DZT"]
    assert all(r.guess == "" for r in d.grid_page.rows)
    assert "could not import" not in d.gps_page.status.text()
    assert len(batches) == 1


def test_a_dzt_that_cannot_be_read_stays_in_the_gps_summary_not_the_hand_on(session, tmp_path):
    paths = survey(tmp_path / "raw")
    bad = tmp_path / "raw" / "FILE__099.DZT"
    bad.write_bytes(b"not a dzt")
    d = AddDataDialog(session, mode=GPS)
    batches: list[list] = []
    d.imported.connect(batches.append)
    d.add_files([*paths, bad])
    d.gps_page.name_edit.setText("G4")
    d.accept()
    assert [r.path.name for r in d.grid_page.rows] == ["FILE__003.DZT", "FILE__006.DZT"]
    texts = [t for t, _ in batches[0]]
    assert any(t.startswith("not imported: FILE__099.DZT (could not read it") for t in texts)
    assert not any("FILE__003" in t and "not imported" in t for t in texts)


# ---- a line that lost its RTK fix (M17d) -----------------------------------------


def lost_dialog(session, tmp_path):
    batches: list[list] = []
    d = AddDataDialog(session, mode=GPS)
    d.imported.connect(batches.append)
    paths = survey(tmp_path / "raw", missing=(), lost=(4,))
    d.add_files(paths)
    d.gps_page.target_combo.setCurrentIndex(0)  # New grid
    d.gps_page.name_edit.setText("G4")
    return d, batches, paths


def test_a_line_that_lost_rtk_is_handed_on_with_a_guess(session, tmp_path):
    d, batches, _ = lost_dialog(session, tmp_path)
    assert d.import_button.text() == "Import 9 line(s) into new grid G4, hand on 1 to Grid"
    d.accept()
    assert len(session.site.lines) == 9
    assert d.result() == 0 and d.mode() == GRID
    page = d.grid_page
    assert [r.path.name for r in page.rows] == ["FILE__004.DZT"]
    assert page.rows[0].guess == "between FILE__003 and FILE__005"
    for col in (COL_OFFSET, COL_DIR):
        assert cell(page, 0, col).background().color() == AMBER
    assert page.banner.text() == (
        "9 GPS line(s) are in G4. Place the other 1 file(s) by the tapes, or Cancel to leave "
        "them out. Offsets and directions are guessed from the GPS lines either side of each one."
    )
    texts = [t for t, _ in batches[0]]
    assert texts[0].startswith("imported 9 GPS line(s) into new grid G4")
    assert not any("not imported" in t for t in texts)


def test_a_lost_line_set_to_gps_fixes_goes_in_with_the_gps_lines(session, tmp_path):
    d, _, paths = lost_dialog(session, tmp_path)
    d.gps_page.set_place_by(paths[4], "GPS fixes")
    assert d.import_button.text() == "Import 10 line(s) into new grid G4"
    d.accept()
    assert len(session.site.lines) == 10
    assert d.result() == 1  # closed: nothing to hand on


def test_a_replacement_line_is_guessed_between_the_grids_lines(session, tmp_path):
    d = AddDataDialog(session, mode=GPS)
    d.add_files(survey(tmp_path / "raw", missing=(4,)))
    d.gps_page.target_combo.setCurrentIndex(0)  # New grid
    d.gps_page.name_edit.setText("G4")
    d.accept()
    assert len(session.site.lines) == 9 and d.mode() == GRID
    d.reject()  # leave FILE__004 out
    redo = survey(tmp_path / "redo", missing=(), n=5, lost=(4,))[4]
    batches: list[list] = []
    d2 = AddDataDialog(session, mode=GPS)
    d2.imported.connect(batches.append)
    d2.add_files([redo])
    d2.gps_page.target_combo.setCurrentIndex(d2.gps_page.target_combo.findData("G4"))
    assert d2.import_button.text() == "Hand on 1 file(s) to Grid"
    d2.accept()
    assert len(session.site.lines) == 9
    assert d2.result() == 0 and d2.mode() == GRID
    page = d2.grid_page
    assert [r.path for r in page.rows] == [redo]
    assert page.rows[0].guess == "between FILE__003 and FILE__005"
    assert page.banner.text() == (
        "Place 1 file(s) in G4 by the tapes, or Cancel to leave them out. Offsets and "
        "directions are guessed from the GPS lines either side of each one."
    )
    assert not any("imported 0 GPS line(s)" in t for batch in batches for t, _ in batch)


def test_a_replacement_in_the_folder_selected_again_is_guessed_between_the_grids_lines(
    session, tmp_path
):
    raw = tmp_path / "raw"
    d = AddDataDialog(session, mode=GPS)
    d.add_files(survey(raw, missing=(4,)))
    d.gps_page.target_combo.setCurrentIndex(0)  # New grid
    d.gps_page.name_edit.setText("G4")
    d.accept()
    d.reject()  # leave FILE__004 out
    paths = survey(raw, missing=(), lost=(4,))  # FILE__004 walked again, into the same folder
    d2 = AddDataDialog(session, mode=GPS)
    d2.add_files(paths)
    d2.gps_page.target_combo.setCurrentIndex(d2.gps_page.target_combo.findData("G4"))
    assert d2.import_button.text() == "Hand on 1 file(s) to Grid"
    d2.accept()
    assert len(session.site.lines) == 9 and d2.mode() == GRID
    page = d2.grid_page
    assert [r.path for r in page.rows] == [paths[4]]
    assert page.rows[0].guess == "between FILE__003 and FILE__005"


# ---- the Grid-mode preview (#230) -------------------------------------------------

GRID_B = Grid("B", (500_020.0, 5_000_000.0), 30.0, 6.0, 9.0, "EPSG:32632", 0.5)


@pytest.fixture
def canvas(qgis_app):
    from qgis.gui import QgsMapCanvas

    c = QgsMapCanvas()
    c.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:3857"))  # not the grid's
    yield c
    c.deleteLater()


def expected_lines(d, canvas):
    """Each ready row's ends, as Import would place them, in the canvas CRS."""
    from nsgeo_qgis.lookup import preview_lines
    from qgis.core import QgsCoordinateTransform, QgsPointXY

    page = d.grid_page
    grid = page._grid()
    xform = QgsCoordinateTransform(
        QgsCoordinateReferenceSystem(grid.crs),
        canvas.mapSettings().destinationCrs(),
        QgsProject.instance(),
    )
    return [
        [xform.transform(QgsPointXY(float(x), float(y))) for x, y in ends]
        for _, ends in preview_lines(page.rows, page.options(), grid)
    ]


def drawn(d):
    return [points for points, _ in d.overlay.lines]


def highlighted(d):
    return [selected for _, selected in d.overlay.lines]


def assert_lines(got, want):
    assert len(got) == len(want)
    for g_line, w_line in zip(got, want):
        assert len(g_line) == len(w_line) == 2
        for g, w in zip(g_line, w_line):
            assert g.x() == pytest.approx(w.x(), abs=1e-6)
            assert g.y() == pytest.approx(w.y(), abs=1e-6)


def tape_files(tmp_path, n):
    """`n` tape files, the i-th one (i + 1) * 60 traces long."""
    return [
        synthetic_dzt(tmp_path / "raw", f"FILE__00{i}.DZT", n_traces=60 * (i + 1)) for i in range(n)
    ]


def tape_dialog(session, canvas, tmp_path, n=3):
    d = AddDataDialog(session, grid_id="A", mode=GRID, canvas=canvas)
    d.add_files(tape_files(tmp_path, n))
    return d


def test_grid_mode_draws_each_ready_line_where_import_would_put_it(session, canvas, tmp_path):
    d = AddDataDialog(session, grid_id="A", mode=GRID, canvas=canvas)
    assert d.overlay.lines == []
    d.add_files(tape_files(tmp_path, 3))
    want = expected_lines(d, canvas)
    assert len(want) == 3
    assert_lines(drawn(d), want)
    assert highlighted(d) == [False, False, False]
    d.grid_page.set_include(1, False)
    assert len(drawn(d)) == 2
    assert_lines(drawn(d), expected_lines(d, canvas))
    d.reject()


def test_the_lines_of_the_selected_rows_are_highlighted(session, canvas, tmp_path):
    d = tape_dialog(session, canvas, tmp_path)
    table = d.grid_page.table
    table.selectRow(1)
    assert highlighted(d) == [False, True, False]
    table.clearSelection()
    assert highlighted(d) == [False, False, False]
    d.grid_page.set_include(0, False)  # an excluded row is not drawn: the rest keep their rows
    table.selectRow(2)
    assert highlighted(d) == [False, True]
    d.reject()


def test_the_drawing_follows_the_cells_the_placement_and_the_target_grid(session, canvas, tmp_path):
    session.add_grid(GRID_B)
    d = tape_dialog(session, canvas, tmp_path)
    page = d.grid_page
    before = drawn(d)
    page.set_offset(1, 3.25)
    assert_lines(drawn(d), expected_lines(d, canvas))
    assert drawn(d)[1][0].x() != pytest.approx(before[1][0].x(), abs=1e-3)
    page.set_direction(0, -1)
    assert_lines(drawn(d), expected_lines(d, canvas))
    page.direction_reverse.click()
    assert_lines(drawn(d), expected_lines(d, canvas))
    page.first_offset.setValue(2.0)
    assert_lines(drawn(d), expected_lines(d, canvas))
    page.grid_combo.setCurrentIndex(page.grid_combo.findData("B"))
    assert page._grid().id == "B"
    assert_lines(drawn(d), expected_lines(d, canvas))
    d.reject()


def test_an_edit_to_the_target_grid_moves_the_drawing(session, canvas, tmp_path):
    import dataclasses

    d = tape_dialog(session, canvas, tmp_path)
    before = drawn(d)
    session.replace_grid(dataclasses.replace(GRID_A, origin=(500_010.0, 5_000_000.0)))
    assert_lines(drawn(d), expected_lines(d, canvas))
    assert drawn(d)[0][0].x() != pytest.approx(before[0][0].x(), abs=1e-3)
    d.reject()


def test_a_resized_target_grid_moves_a_reversed_line_as_import_would(session, canvas, tmp_path):
    import dataclasses

    from nsgeo_qgis.lookup import preview_lines, recompute_offsets
    from qgis.core import QgsCoordinateTransform, QgsPointXY

    d = tape_dialog(session, canvas, tmp_path, n=2)  # row 1 runs back from the far edge
    session.replace_grid(dataclasses.replace(GRID_A, size_y=15.0))
    page = d.grid_page
    rows = [dataclasses.replace(r) for r in page.rows]
    recompute_offsets(rows, page.options())  # what Import does before it writes
    grid = page._grid()
    xform = QgsCoordinateTransform(
        QgsCoordinateReferenceSystem(grid.crs),
        canvas.mapSettings().destinationCrs(),
        QgsProject.instance(),
    )
    want = [
        [xform.transform(QgsPointXY(float(x), float(y))) for x, y in ends]
        for _, ends in preview_lines(rows, page.options(), grid)
    ]
    assert_lines(drawn(d), want)
    d.reject()


def test_a_removed_target_grid_draws_nothing_while_import_refuses(session, canvas, tmp_path):
    session.add_grid(GRID_B)
    d = tape_dialog(session, canvas, tmp_path)
    assert d.overlay.lines
    session.remove_grid("A")  # the combo goes back to "—", and nothing is drawn
    assert d.grid_page.grid_combo.currentData() is None
    assert d.overlay.lines == []
    index = d.grid_page.grid_combo.findData("B")
    d.grid_page.grid_combo.setCurrentIndex(index)
    d.grid_page.grid_combo.activated.emit(index)  # a pick
    assert len(d.overlay.lines) == 3
    d.reject()


def test_the_imported_lines_land_on_the_drawn_ends(session, canvas, tmp_path):
    from nsgeo.io import read_header, trace_count
    from qgis.core import QgsCoordinateTransform, QgsPointXY

    d = tape_dialog(session, canvas, tmp_path)
    d.grid_page.set_offset(1, 3.25)
    d.grid_page.set_direction(2, 1)
    shown = drawn(d)
    d.accept()
    assert d.result() == 1
    frames = {g.id: g for g in session.site.grids}
    xform = QgsCoordinateTransform(
        QgsCoordinateReferenceSystem(GRID_A.crs),
        canvas.mapSettings().destinationCrs(),
        QgsProject.instance(),
    )
    lines = sorted(session.site.lines, key=lambda ln: ln.path.name)
    assert len(lines) == len(shown) == 3
    for line, ends in zip(lines, shown):
        header = read_header(line.path)
        n = trace_count(line.path, header)
        xy = line.placement.trace_coords(n, header, frames)[[0, -1]]
        want = [xform.transform(QgsPointXY(float(x), float(y))) for x, y in xy]
        assert_lines([ends], [want])


def test_a_crs_change_on_the_canvas_redraws_the_lines(session, canvas, tmp_path):
    d = tape_dialog(session, canvas, tmp_path)
    canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
    assert_lines(drawn(d), expected_lines(d, canvas))
    d.reject()


def test_gps_mode_draws_no_lines_and_grid_mode_no_new_grid(session, canvas, tmp_path):
    d = tape_dialog(session, canvas, tmp_path)
    assert d.overlay.lines and d.overlay.grid is None
    d.set_mode(GPS)
    assert d.overlay.lines == []
    d.set_mode(GRID)
    assert len(d.overlay.lines) == 3
    d.reject()


def test_no_target_grid_draws_nothing(bare_session, canvas, tmp_path):
    d = AddDataDialog(bare_session, mode=GRID, canvas=canvas)
    d.add_files([synthetic_dzt(tmp_path / "raw", "FILE__001.DZT")])
    assert d.overlay.lines == []
    d.reject()


def test_the_hand_on_draws_the_guessed_lines(session, canvas, tmp_path):
    d, _ = handed_on_dialog(session, tmp_path, canvas)
    d.accept()
    assert d.mode() == GRID
    assert len(drawn(d)) == 2
    assert_lines(drawn(d), expected_lines(d, canvas))
    d.reject()


def test_the_lines_are_painted_dashed_blue_and_the_selected_ones_magenta(real_canvas):
    from nsgeo_qgis.ui.grid_overlay import GridOverlay
    from qgis.core import QgsPointXY, QgsRectangle
    from qgis.PyQt.QtGui import QColor, QImage, QPainter
    from qgis.PyQt.QtWidgets import QStyleOptionGraphicsItem

    canvas = real_canvas(
        QgsCoordinateReferenceSystem("EPSG:32632"), QgsRectangle(0.0, 0.0, 10.0, 10.0)
    )
    overlay = GridOverlay(canvas)

    def colours(lines):
        overlay.set_lines(lines)
        image = QImage(canvas.width(), canvas.height(), QImage.Format.Format_ARGB32)
        image.fill(QColor(0, 0, 0, 0))
        painter = QPainter(image)
        overlay.item.paint(painter, QStyleOptionGraphicsItem(), None)
        painter.end()
        return {
            image.pixelColor(x, y).name()
            for x in range(image.width())
            for y in range(image.height())
            if image.pixelColor(x, y).alpha() == 255
        }

    a = [QgsPointXY(3.0, 2.0), QgsPointXY(3.0, 8.0)]
    b = [QgsPointXY(6.0, 8.0), QgsPointXY(6.0, 2.0)]
    plain = colours([(a, False), (b, False)])
    assert "#0050ff" in plain and "#ff00ff" not in plain
    picked = colours([(a, False), (b, True)])
    assert "#0050ff" in picked and "#ff00ff" in picked
    assert colours([]) == set()
    overlay.dispose()


@pytest.mark.parametrize("how", ["accept", "reject", "close"])
def test_the_lines_leave_the_map_however_the_dialog_finishes(session, canvas, tmp_path, how):
    d = tape_dialog(session, canvas, tmp_path)
    d.show()  # as the plugin does: close() on a dialog never shown does not finish it
    overlay = d.overlay
    assert overlay.lines
    getattr(d, how)()
    assert overlay.disposed
    if how == "accept":
        assert len(session.site.lines) == 3


# ---- M19a: magnetometer data from the same menu -----------------------------------


def test_magnetometer_opens_the_mag_dialog_and_a_second_press_raises_it(plugin, mag_site):
    from nsgeo_qgis.session import SURVEY_FILE

    _, root = mag_site
    plugin.act_add_mag.trigger()
    assert plugin.add_data_flow.mag_import_dialog is None  # no site: nothing opens
    plugin.session.open_site(root / SURVEY_FILE)
    plugin.act_add_mag.trigger()
    first = plugin.add_data_flow.mag_import_dialog
    assert first is not None and first.isVisible()
    assert first.windowTitle() == "Add magnetometer data"
    plugin.act_add_mag.trigger()
    assert plugin.add_data_flow.mag_import_dialog is first
    assert plugin.add_data_flow.add_data_dialog is None  # GPR's dialog stays shut
    first.reject()
    assert plugin.add_data_flow.mag_import_dialog is None


def test_neither_gpr_page_offers_a_magnetometer_grid(mag_site):
    """GPS lines never join a mag grid (decision 15), nor do tape lines (M19a);
    a new grid's name still may not take a mag grid's."""
    session, _ = mag_site
    d = AddDataDialog(session, grid_id="M1", mode=GPS)
    for combo in (d.gps_page.target_combo, d.grid_page.grid_combo):
        assert combo.findData("G1") >= 0
        assert combo.findData("M1") < 0 and combo.findData("M2") < 0
    assert d.gps_page.target() is None  # New grid, not the mag grid it was opened for
    name_it(d, "M2")
    assert d.gps_page._name_problem() == "A grid named M2 already exists."
    d.reject()


def test_the_grid_page_has_a_new_gpr_grid_button_beside_the_target_grid(session):
    d = AddDataDialog(session, mode=GRID)
    page, seen = d.grid_page, []
    assert page.new_grid_button.text() == "New GPR grid…"
    assert (
        page.new_grid_button.toolTip() == "Opens the grid dialog sized from the files in the table"
    )
    d.new_grid_requested.connect(lambda: seen.append(True))
    page.new_grid_button.click()
    assert seen == [True]
    d.reject()


def test_the_size_suggestion_comes_from_the_ticked_rows(bare_session, tmp_path):
    d = AddDataDialog(bare_session, mode=GRID)
    raw = tmp_path / "raw"
    d.add_files(
        [
            synthetic_dzt(raw, "FILE__001.DZT", n_traces=296, traces_per_metre=10.0),
            synthetic_dzt(raw, "FILE__002.DZT", n_traces=200, traces_per_metre=10.0),
            synthetic_dzt(raw, "FILE__003.DZT", n_traces=200, traces_per_metre=10.0),
        ]
    )
    s = d.size_suggestion()
    assert (s.size_x, s.size_y, s.spacing) == (2.0, 30.0, 0.5)
    assert s.text == "longest line 29.60 m; 3 line(s) × 0.5 m = 1.50 m across"
    d.grid_page.set_include(0, False)  # a redone line
    assert d.size_suggestion().text == "longest line 20.00 m; 2 line(s) × 0.5 m = 1.00 m across"
    d.reject()


def test_no_files_no_suggestion(bare_session):
    d = AddDataDialog(bare_session, mode=GRID)
    assert d.size_suggestion() is None
    d.reject()


def test_adopting_a_new_grid_targets_it_and_keeps_the_rows_and_their_edits(session, tmp_path):
    d = AddDataDialog(session, grid_id="A", mode=GRID)
    d.add_files([synthetic_dzt(tmp_path / "raw", f"FILE__00{i}.DZT") for i in (1, 2)])
    d.grid_page.set_offset(1, 3.25)
    session.add_grid(_grid("B", 600_000.0))
    d.adopt_grid("B")
    assert d.grid_page.grid_combo.currentData() == "B" and d.grid_page.rows[1].offset == 3.25
    assert d.import_button.text() == "Import 2 line(s) into B"
    assert d.windowTitle() == "Add GPR data into B"
    assert d.gps_page.target() == "A"
    d.reject()


def test_the_grid_page_runs_files_then_target_then_settings(qgis_app, session):
    d = AddDataDialog(session, mode=GRID)
    d.show()
    qgis_app.processEvents()
    page = d.grid_page

    def top(w):
        return w.mapTo(page, QPoint(0, 0)).y()

    def middle(w):
        return w.mapTo(page, w.rect().center()).y()

    assert top(page.add_button) < top(page.table) < top(page.grid_combo)
    assert top(page.grid_combo) < top(page.axis_combo) < top(page.preset_box) < top(page.status)
    for b in (page.remove_button, page.up_button, page.down_button):
        assert abs(middle(b) - middle(page.add_button)) <= 4  # one row, above the table
    assert abs(middle(page.new_grid_button) - middle(page.grid_combo)) <= 4  # beside the target
    d.reject()


# ---- Import and add another ----------------------------------------------------


def test_import_and_add_another_is_on_the_grid_page_only(session, tmp_path):
    d = AddDataDialog(session, grid_id="A", mode=GRID)
    b = d.add_another_button
    assert b.text() == "Import and add another"
    assert b.toolTip() == "Imports these lines and keeps the dialog open for the next grid's files"
    assert not b.isEnabled()
    d.add_files(tape_files(tmp_path, 2))
    assert b.isEnabled() and b.isEnabled() == d.import_button.isEnabled()
    d.set_mode(GPS)
    assert b.isHidden()
    d.set_mode(GRID)
    assert not b.isHidden()
    d.reject()


def test_import_and_add_another_imports_then_empties_the_page_for_the_next_grid(
    session, canvas, tmp_path
):
    d = AddDataDialog(session, grid_id="A", mode=GRID, canvas=canvas)
    page = d.grid_page
    page.spacing.setValue(0.25)
    page.start_along.setValue(0.5)
    page.direction_forward.setChecked(True)
    page.label_number.setChecked(True)
    d.add_files(tape_files(tmp_path, 2))
    assert len(d.overlay.lines) == 2
    batches: list = []
    finished: list = []
    d.imported.connect(batches.append)
    d.finished.connect(finished.append)
    d.add_another_button.click()
    assert len(page.imported_keys) == 2
    assert set(page.imported_keys) <= set(session.keys())
    assert batches == [[("imported 2 line(s)", False)]]
    assert finished == []
    assert page.rows == [] and page.grid_combo.currentData() is None
    assert page.status.text() == "Imported 2 line(s) into A. " + CHOOSE_GRID
    assert page.spacing.value() == 0.25 and page.start_along.value() == 0.5
    assert page.direction_forward.isChecked() and page.label_number.isChecked()
    assert not d.import_button.isEnabled() and not d.add_another_button.isEnabled()
    assert d.windowTitle() == "Add GPR data"
    assert d.overlay.lines == []
    assert QgsSettings().value(MODE_KEY) == GRID
    d.reject()


def test_a_failed_import_and_add_another_changes_nothing(session, tmp_path):
    d = AddDataDialog(session, grid_id="A", mode=GRID)
    batches: list = []
    d.imported.connect(batches.append)
    files = tape_files(tmp_path, 2)
    d.add_files(files)
    d.add_another_button.click()
    page = d.grid_page
    page.grid_combo.setCurrentIndex(page.grid_combo.findData("A"))
    d.add_files(files)
    d.add_another_button.click()
    assert "is already in the site" in page.status.text()
    assert len(page.rows) == 2 and page.grid_combo.currentData() == "A"
    assert len(batches) == 1
    d.reject()


def test_import_and_add_another_ends_a_hand_on(session, tmp_path):
    d, _ = handed_on_dialog(session, tmp_path)
    d.accept()
    assert d.grid_page.banner.isVisibleTo(d)
    d.add_another_button.click()
    assert not d.grid_page.banner.isVisibleTo(d)
    assert d.grid_page.rows == []
    assert d.result() == 0
    assert QgsSettings().value(MODE_KEY) == GPS
    d.reject()


def test_new_gpr_grid_after_import_and_add_another_targets_the_new_grid(plugin, tmp_path):
    (tmp_path / "site").mkdir()
    plugin.session.new_site(tmp_path / "site")
    plugin.add_data_flow.open_add_data_dialog(None, GRID)
    d = plugin.add_data_flow.add_data_dialog
    d.add_files([synthetic_dzt(tmp_path / "raw1", "FILE__001.DZT")])
    d.grid_page.new_grid_button.click()
    plugin.grid_dialog_flow.grid_dialog.id_edit.setText("B")
    plugin.grid_dialog_flow.grid_dialog.accept()
    assert d.grid_page.grid_combo.currentData() == "B"
    d.add_another_button.click()
    assert d.grid_page.grid_combo.currentData() is None
    d.add_files([synthetic_dzt(tmp_path / "raw2", "FILE__001.DZT")])
    d.grid_page.new_grid_button.click()
    assert d.isHidden()
    plugin.grid_dialog_flow.grid_dialog.id_edit.setText("C")
    plugin.grid_dialog_flow.grid_dialog.accept()
    assert plugin.add_data_flow.add_data_dialog is d
    assert d.isVisible() and d.grid_page.grid_combo.currentData() == "C"
    d.reject()
