"""The Processing panel's mag page (M19b Task 3)."""

from __future__ import annotations

import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.mag import MagFile, MagSetup
from nsgeo.mag.steps import Despike
from nsgeo_qgis.ui.mag_dock import MagDock
from nsgeo_qgis.ui.processing_dock import ProcessingDock
from plugin_testing import synthetic_grad601
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QMessageBox, QWidgetAction


class Spy:
    def __init__(self, signal):
        self.calls: list = []
        signal.connect(lambda *a: self.calls.append(a))


class World:
    """The Processing dock and the Mag dock over `mag_site`, wired as the plugin wires them."""

    def __init__(self, session):
        self.session = session
        self.dock = ProcessingDock(session)
        self.page = self.dock.mag_page
        self.mag_dock = MagDock(session)
        self.mag_dock.grid_chosen.connect(session.open_mag_grid)


@pytest.fixture
def world(mag_site):
    session, _ = mag_site
    return World(session)


def _rows(page):
    return [page.list.item(i).text() for i in range(page.list.count())]


def _menu_titles(menu):
    return [a.text() for a in menu.actions() if not isinstance(a, QWidgetAction) and a.text()]


def test_clicking_a_mag_grid_in_survey_shows_its_steps(world):
    session, dock, page = world.session, world.dock, world.page
    assert dock.stack.currentIndex() == 0
    session.open_mag_grid("M1")  # what plugin.py does for Survey's mag_grid_selected
    assert dock.stack.currentIndex() == 1
    assert session.current_mag_grid == "M1"
    rows = _rows(page)
    assert rows[0].startswith("Zero the grid · moved ")
    assert rows[1:] == ["Destripe", "Despike"]
    assert page.list.item(0).checkState() == Qt.CheckState.Checked
    assert page.list.item(1).checkState() == Qt.CheckState.Unchecked
    assert page.list.item(2).checkState() == Qt.CheckState.Unchecked
    assert page.label.text() == "<b>Mag grid M1 · m1.dat</b>"


def test_picking_this_grid_in_the_mag_panel_shows_its_steps(mag_site):
    session, root = mag_site
    session.set_mag_file(
        MagFile.open(synthetic_grad601(root / "raw" / "mag", "m2.dat"), "M2", MagSetup())
    )
    world = World(session)
    combo = world.mag_dock.grid_combo
    combo.setCurrentIndex(combo.findData("M2"))
    assert session.current_mag_grid == "M2"
    assert world.dock.stack.currentIndex() == 1


def test_show_grid_alone_does_not_switch_the_panel(world):
    world.mag_dock.show_grid("M1")
    assert world.session.current_mag_grid is None
    assert world.dock.stack.currentIndex() == 0


def test_opening_a_line_switches_back(world):
    session, dock = world.session, world.dock
    key = session.keys()[0]
    session.open_line(key)
    session.open_mag_grid("M1")
    changed = Spy(session.processing_target_changed)
    session.open_line(key)  # the line already open: still switches back
    assert session.current_mag_grid is None
    assert dock.stack.currentIndex() == 0
    assert len(changed.calls) == 1
    session.open_line(key)  # nothing to switch: nothing announced
    assert len(changed.calls) == 1
    session.open_mag_grid("M1")
    session.open_line(session.keys()[1])
    assert dock.stack.currentIndex() == 0
    with pytest.raises(KeyError):
        session.open_mag_grid("G1")


def test_unticking_a_row_turns_the_step_off(world):
    session, page = world.session, world.page
    session.open_mag_grid("M1")
    changed = Spy(session.mag_steps_changed)
    page.list.item(0).setCheckState(Qt.CheckState.Unchecked)
    assert session.mag_steps("M1")[0]["enabled"] is False
    assert changed.calls == [("M1",)]
    assert page.list.item(0).text() == "Zero the grid"


def test_add_remove_and_move_steps(world):
    session, page = world.session, world.page
    session.open_mag_grid("M1")
    assert _menu_titles(page.add_menu) == ["Zero the grid", "Destripe", "Despike"]
    changed = Spy(session.mag_steps_changed)
    despike = next(a for a in page.add_menu.actions() if a.data() == "mag_despike")
    despike.trigger()
    assert page.list.count() == 4 and len(changed.calls) == 1
    assert page.list.currentRow() == 3
    page.up_button.click()
    page.up_button.click()
    assert [d["step"] for d in session.mag_steps("M1")] == [
        "mag_zero",
        "mag_despike",
        "mag_destripe",
        "mag_despike",
    ]
    assert len(changed.calls) == 3
    assert page.list.currentRow() == 1
    page.remove_button.click()
    assert [d["step"] for d in session.mag_steps("M1")] == [
        "mag_zero",
        "mag_destripe",
        "mag_despike",
    ]
    assert len(changed.calls) == 4
    assert page.list.count() == 3


def test_every_change_redraws_the_map(world):
    session, page, mag = world.session, world.page, world.mag_dock
    mag.show_grid("M1")
    drawn = Spy(mag.map_changed)
    mag.show()
    session.open_mag_grid("M1")
    before = len(drawn.calls)
    page.add_step("mag_despike")
    assert len(drawn.calls) == before + 1


def test_editing_despike_in_the_form_saves_it(world):
    session, page = world.session, world.page
    session.open_mag_grid("M1")
    page.list.setCurrentRow(2)
    assert page.form.step_name == "mag_despike"
    changed = Spy(session.mag_steps_changed)
    page.form.committed.emit({**session.mag_steps("M1")[2]["params"], "threshold": 8.0})
    assert session.mag_steps("M1")[2]["params"]["threshold"] == 8.0
    assert len(changed.calls) == 1
    assert page.form.step_name == "mag_despike"  # the echo did not tear the form down
    # A refused value leaves the step as it was and says why.
    page.form.committed.emit({**session.mag_steps("M1")[2]["params"], "threshold": -1.0})
    assert session.mag_steps("M1")[2]["params"]["threshold"] == 8.0
    assert page.status.text().startswith("Not saved: ")
    assert len(changed.calls) == 1


def test_a_grid_without_a_file_disables_everything(world):
    session, page = world.session, world.page
    session.open_mag_grid("M2")
    assert page.label.text() == "Grid M2 has no magnetometer file yet."
    assert not page.list.isEnabled()
    for w in (
        page.add_button,
        page.presets_button,
        page.remove_button,
        page.up_button,
        page.down_button,
        page.diff_button,
    ):
        assert not w.isEnabled()
    assert page.form.step_name is None
    assert not page.apply_button.isEnabled()
    assert [e[1] for e in session.mag_stack_for("M2").entries] == [True, False, False]
    assert _rows(page) == ["Zero the grid", "Destripe", "Despike"]


def test_with_no_other_grid_holding_a_file_apply_is_greyed_with_a_reason(world):
    world.session.open_mag_grid("M1")
    button = world.page.apply_button
    assert not button.isEnabled()
    assert button.toolTip() == "No other magnetometer grid holds a file."


def _three_mag_grids(session, root):
    session.set_mag_file(
        MagFile.open(synthetic_grad601(root / "raw" / "mag", "m2.dat"), "M2", MagSetup())
    )
    session.add_grid(Grid("M3", (108.0, 100.0), 0.0, 4.0, 4.0, "EPSG:32616", 0.5, instrument="mag"))
    session.set_mag_file(
        MagFile.open(synthetic_grad601(root / "raw" / "mag", "m3.dat"), "M3", MagSetup())
    )


def test_apply_to_mag_grids_confirms_then_copies(mag_site, answer_modal):
    session, root = mag_site
    _three_mag_grids(session, root)
    world = World(session)
    page = world.page
    session.open_mag_grid("M1")
    assert page.apply_button.isEnabled()
    session.set_mag_step_enabled("M1", 1, True)
    gpr_before = session.grid("G1")
    calls = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.No)
    page.apply_button.click()
    assert len(calls) == 1
    assert calls[0][0][1] == "Apply to mag grids"
    assert calls[0][0][2] == (
        "Replace the steps on 2 other magnetometer grid(s) with this grid's steps?"
    )
    assert session.mag_steps("M2")[1]["enabled"] is False
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    page.apply_button.click()
    assert session.mag_steps("M2") == session.mag_steps("M1")
    assert session.mag_steps("M3") == session.mag_steps("M1")
    assert page.status.text() == "Applied to 2 magnetometer grid(s)."
    assert session.grid("G1") is gpr_before


def test_mag_presets_save_apply_delete(world):
    session, page = world.session, world.page
    session.open_mag_grid("M1")
    assert _menu_titles(page.presets_menu) == ["Save as preset…", "Apply preset", "Delete preset"]
    session.set_mag_step_enabled("M1", 2, True)
    page.save_preset_named("with despike")
    assert session.mag_preset_names() == ["with despike"]
    assert _menu_titles(page._apply_presets_menu) == ["with despike"]
    assert _menu_titles(page._delete_presets_menu) == ["with despike"]
    # The line page's presets menu does not list it.
    assert "with despike" not in _menu_titles(world.dock.presets_menu)
    session.set_mag_step_enabled("M1", 2, False)
    page._apply_presets_menu.actions()[0].trigger()
    assert session.mag_steps("M1")[2]["enabled"] is True
    page._delete_presets_menu.actions()[0].trigger()
    assert session.mag_preset_names() == []
    assert not page._apply_presets_menu.isEnabled()


def test_the_gpr_page_presets_do_not_list_mag_ones_either_way(world):
    session = world.session
    session.open_mag_grid("M1")
    world.page.save_preset_named("mag only")
    session.site.presets["gpr only"] = []
    session.presets_changed.emit()
    assert _menu_titles(world.page._apply_presets_menu) == ["mag only"]
    assert "mag only" not in _menu_titles(world.dock.presets_menu)
    assert "gpr only" in _menu_titles(world.dock.presets_menu)


def test_a_step_that_refuses_marks_its_row(world, monkeypatch):
    session, page = world.session, world.page

    def refuse(self, rec):
        raise ValueError("too few readings")

    monkeypatch.setattr(Despike, "apply", refuse)
    session.open_mag_grid("M1")
    session.set_mag_step_enabled("M1", 2, True)
    assert page.list.item(2).text().startswith("⛔ Despike")
    assert not page.list.item(0).text().startswith("⛔")
    assert page.warnings._entries and "too few readings" in page.warnings._entries[0].text
    assert "step 3" in page.warnings._entries[0].text


def test_the_plugin_wires_survey_and_the_mag_panel_to_the_processing_panel(surface_plugin):
    plugin = surface_plugin
    session = plugin.session
    session.add_grid(Grid("M1", (100.0, 100.0), 0.0, 4.0, 4.0, "EPSG:32616", 0.5, instrument="mag"))
    plugin.survey_dock.mag_grid_selected.emit("M1")
    assert session.current_mag_grid == "M1"
    assert plugin.processing_dock.stack.currentIndex() == 1
    session.open_line(session.keys()[0])
    assert plugin.processing_dock.stack.currentIndex() == 0
    plugin.mag_dock.grid_chosen.emit("M1")
    assert session.current_mag_grid == "M1"
