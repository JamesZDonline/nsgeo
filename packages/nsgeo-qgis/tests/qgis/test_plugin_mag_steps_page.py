"""The Processing panel's mag page (M19b Task 3)."""

from __future__ import annotations

import numpy as np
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
        self.mag_dock.grid_chosen.connect(session.mag.open_mag_grid)
        self.page.difference_toggled.connect(self.mag_dock.follow_difference)  # as plugin.py does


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
    session.mag.open_mag_grid("M1")  # what plugin.py does for Survey's mag_grid_selected
    assert dock.stack.currentIndex() == 1
    assert session.mag.current_mag_grid == "M1"
    rows = _rows(page)
    assert rows[0].startswith("Zero the grid · moved ")
    assert rows[1:] == ["Destripe", "Despike"]
    assert page.list.item(0).checkState() == Qt.CheckState.Checked
    assert page.list.item(1).checkState() == Qt.CheckState.Unchecked
    assert page.list.item(2).checkState() == Qt.CheckState.Unchecked
    assert page.label.text() == "<b>Mag grid M1 · m1.dat</b>"


def test_picking_this_grid_in_the_mag_panel_shows_its_steps(mag_site):
    session, root = mag_site
    session.mag.set_mag_file(
        MagFile.open(synthetic_grad601(root / "raw" / "mag", "m2.dat"), "M2", MagSetup())
    )
    world = World(session)
    combo = world.mag_dock.grid_combo
    combo.setCurrentIndex(combo.findData("M2"))
    assert session.mag.current_mag_grid == "M2"
    assert world.dock.stack.currentIndex() == 1


def test_show_grid_alone_does_not_switch_the_panel(world):
    world.mag_dock.show_grid("M1")
    assert world.session.mag.current_mag_grid is None
    assert world.dock.stack.currentIndex() == 0


def test_opening_a_line_switches_back(world):
    session, dock = world.session, world.dock
    key = session.keys()[0]
    session.open_line(key)
    session.mag.open_mag_grid("M1")
    changed = Spy(session.processing_target_changed)
    session.open_line(key)  # the line already open: still switches back
    assert session.mag.current_mag_grid is None
    assert dock.stack.currentIndex() == 0
    assert len(changed.calls) == 1
    session.open_line(key)  # nothing to switch: nothing announced
    assert len(changed.calls) == 1
    session.mag.open_mag_grid("M1")
    session.open_line(session.keys()[1])
    assert dock.stack.currentIndex() == 0
    with pytest.raises(KeyError):
        session.mag.open_mag_grid("G1")


def test_unticking_a_row_turns_the_step_off(world):
    session, page = world.session, world.page
    session.mag.open_mag_grid("M1")
    changed = Spy(session.mag_steps_changed)
    page.list.item(0).setCheckState(Qt.CheckState.Unchecked)
    assert session.mag.mag_steps("M1")[0]["enabled"] is False
    assert changed.calls == [("M1",)]
    assert page.list.item(0).text() == "Zero the grid"


def test_add_remove_and_move_steps(world):
    session, page = world.session, world.page
    session.mag.open_mag_grid("M1")
    assert _menu_titles(page.add_menu) == ["Zero the grid", "Destripe", "Despike"]
    changed = Spy(session.mag_steps_changed)
    despike = next(a for a in page.add_menu.actions() if a.data() == "mag_despike")
    despike.trigger()
    assert page.list.count() == 4 and len(changed.calls) == 1
    assert page.list.currentRow() == 3
    page.up_button.click()
    page.up_button.click()
    assert [d["step"] for d in session.mag.mag_steps("M1")] == [
        "mag_zero",
        "mag_despike",
        "mag_destripe",
        "mag_despike",
    ]
    assert len(changed.calls) == 3
    assert page.list.currentRow() == 1
    page.remove_button.click()
    assert [d["step"] for d in session.mag.mag_steps("M1")] == [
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
    session.mag.open_mag_grid("M1")
    before = len(drawn.calls)
    page.add_step("mag_despike")
    assert len(drawn.calls) == before + 1


def test_editing_despike_in_the_form_saves_it(world):
    session, page = world.session, world.page
    session.mag.open_mag_grid("M1")
    page.list.setCurrentRow(2)
    assert page.form.step_name == "mag_despike"
    changed = Spy(session.mag_steps_changed)
    page.form.committed.emit({**session.mag.mag_steps("M1")[2]["params"], "threshold": 8.0})
    assert session.mag.mag_steps("M1")[2]["params"]["threshold"] == 8.0
    assert len(changed.calls) == 1
    assert page.form.step_name == "mag_despike"  # the echo did not tear the form down
    # A refused value leaves the step as it was and says why.
    page.form.committed.emit({**session.mag.mag_steps("M1")[2]["params"], "threshold": -1.0})
    assert session.mag.mag_steps("M1")[2]["params"]["threshold"] == 8.0
    assert page.status.text().startswith("Not saved: ")
    assert len(changed.calls) == 1


def test_a_grid_without_a_file_disables_everything(world):
    session, page = world.session, world.page
    session.mag.open_mag_grid("M2")
    assert page.label.text() == "Grid M2 has no magnetometer file yet."
    assert not page.list.isEnabled()
    for w in (
        page.add_button,
        page.presets_button,
        page.remove_button,
        page.up_button,
        page.down_button,
        page.diff_action,
    ):
        assert not w.isEnabled()
    assert page.form.step_name is None
    assert not page.apply_button.isEnabled()
    assert [e[1] for e in session.mag.mag_stack_for("M2").entries] == [True, False, False]
    assert _rows(page) == ["Zero the grid", "Destripe", "Despike"]


def test_with_no_other_grid_holding_a_file_apply_is_greyed_with_a_reason(world):
    world.session.mag.open_mag_grid("M1")
    button = world.page.apply_button
    assert not button.isEnabled()
    assert button.toolTip() == "No other magnetometer grid holds a file."


def _three_mag_grids(session, root):
    session.mag.set_mag_file(
        MagFile.open(synthetic_grad601(root / "raw" / "mag", "m2.dat"), "M2", MagSetup())
    )
    session.add_grid(Grid("M3", (108.0, 100.0), 0.0, 4.0, 4.0, "EPSG:32616", 0.5, instrument="mag"))
    session.mag.set_mag_file(
        MagFile.open(synthetic_grad601(root / "raw" / "mag", "m3.dat"), "M3", MagSetup())
    )


def test_apply_to_mag_grids_confirms_then_copies(mag_site, answer_modal):
    session, root = mag_site
    _three_mag_grids(session, root)
    world = World(session)
    page = world.page
    session.mag.open_mag_grid("M1")
    assert page.apply_button.isEnabled()
    session.mag.set_mag_step_enabled("M1", 1, True)
    gpr_before = session.grid("G1")
    calls = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.No)
    page.apply_button.click()
    assert len(calls) == 1
    assert calls[0][0][1] == "Apply to mag grids"
    assert calls[0][0][2] == (
        "Replace the steps on 2 other magnetometer grid(s) with this grid's steps?"
    )
    assert session.mag.mag_steps("M2")[1]["enabled"] is False
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    page.apply_button.click()
    assert session.mag.mag_steps("M2") == session.mag.mag_steps("M1")
    assert session.mag.mag_steps("M3") == session.mag.mag_steps("M1")
    assert page.status.text() == "Applied to 2 magnetometer grid(s)."
    assert session.grid("G1") is gpr_before


def test_mag_presets_save_apply_delete(world):
    session, page = world.session, world.page
    session.mag.open_mag_grid("M1")
    assert _menu_titles(page.presets_menu) == ["Save as preset…", "Apply preset", "Delete preset"]
    session.mag.set_mag_step_enabled("M1", 2, True)
    page.save_preset_named("with despike")
    assert session.mag.mag_preset_names() == ["with despike"]
    assert _menu_titles(page._apply_presets_menu) == ["with despike"]
    assert _menu_titles(page._delete_presets_menu) == ["with despike"]
    # The line page's presets menu does not list it.
    assert "with despike" not in _menu_titles(world.dock.presets_menu)
    session.mag.set_mag_step_enabled("M1", 2, False)
    page._apply_presets_menu.actions()[0].trigger()
    assert session.mag.mag_steps("M1")[2]["enabled"] is True
    page._delete_presets_menu.actions()[0].trigger()
    assert session.mag.mag_preset_names() == []
    assert not page._apply_presets_menu.isEnabled()


def test_the_gpr_page_presets_do_not_list_mag_ones_either_way(world):
    session = world.session
    session.mag.open_mag_grid("M1")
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
    session.mag.open_mag_grid("M1")
    session.mag.set_mag_step_enabled("M1", 2, True)
    assert page.list.item(2).text().startswith("⛔ Despike")
    assert not page.list.item(0).text().startswith("⛔")
    assert page.warnings._entries and "too few readings" in page.warnings._entries[0].text
    assert "step 3" in page.warnings._entries[0].text


def test_the_plugin_wires_survey_and_the_mag_panel_to_the_processing_panel(surface_plugin):
    plugin = surface_plugin
    session = plugin.session
    session.add_grid(Grid("M1", (100.0, 100.0), 0.0, 4.0, 4.0, "EPSG:32616", 0.5, instrument="mag"))
    plugin.survey_dock.mag_grid_selected.emit("M1")
    assert session.mag.current_mag_grid == "M1"
    assert plugin.processing_dock.stack.currentIndex() == 1
    session.open_line(session.keys()[0])
    assert plugin.processing_dock.stack.currentIndex() == 0
    plugin.mag_dock.grid_chosen.emit("M1")
    assert session.mag.current_mag_grid == "M1"


def test_a_gpr_click_in_survey_takes_processing_back_to_the_open_line(surface_plugin):
    """M22 walk C1: after a mag grid, a click on a GPR grid shows the steps of the line
    open in the Profile panel again, not the mag grid's."""
    plugin = surface_plugin
    session = plugin.session
    session.add_grid(Grid("M1", (100.0, 100.0), 0.0, 4.0, 4.0, "EPSG:32616", 0.5, instrument="mag"))
    key = session.keys()[0]
    session.open_line(key)
    plugin.survey_dock.mag_grid_selected.emit("M1")
    assert plugin.processing_dock.stack.currentIndex() == 1
    plugin.survey_dock.gpr_item_clicked.emit()
    assert session.mag.current_mag_grid is None
    assert plugin.processing_dock.stack.currentIndex() == 0
    assert session.current_key == key


def test_a_gpr_click_with_no_line_open_leaves_processing_empty(surface_plugin):
    plugin = surface_plugin
    session = plugin.session
    session.add_grid(Grid("M1", (100.0, 100.0), 0.0, 4.0, 4.0, "EPSG:32616", 0.5, instrument="mag"))
    assert session.current_key is None
    plugin.survey_dock.mag_grid_selected.emit("M1")
    assert plugin.processing_dock.stack.currentIndex() == 1
    plugin.survey_dock.gpr_item_clicked.emit()
    assert session.mag.current_mag_grid is None
    assert plugin.processing_dock.stack.currentIndex() == 0
    assert plugin.processing_dock.list.count() == 0


def test_a_gpr_click_still_turns_the_map_page_when_processing_cannot_follow(
    surface_plugin, monkeypatch
):
    """The click's two effects fail apart: a failure to leave the mag grid says
    so, and the Map panel still turns to the GPR page."""
    plugin = surface_plugin
    session = plugin.session
    session.add_grid(Grid("M1", (100.0, 100.0), 0.0, 4.0, 4.0, "EPSG:32616", 0.5, instrument="mag"))
    plugin.survey_dock.mag_grid_selected.emit("M1")
    assert plugin.map_dock.instrument() == "mag"
    shown = []
    monkeypatch.setattr(plugin, "message", lambda text, *a, **k: shown.append(text))

    def fail():
        raise RuntimeError("no steps")

    monkeypatch.setattr(session.mag, "leave_mag_grid", fail)
    plugin.survey_dock.gpr_item_clicked.emit()
    assert plugin.map_dock.instrument() == "gpr"
    assert shown == ["could not show the line's steps: no steps"]


def _finite(array):
    return array[np.isfinite(array)]


def test_difference_shows_what_zero_removed(world):
    session, page, mag = world.session, world.page, world.mag_dock
    session.mag.open_mag_grid("M1")
    page.list.setCurrentRow(0)
    page.diff_action.setChecked(True)
    shown = mag.current_map()
    assert shown is not None and shown.grids == ("M1",)
    raw = float(np.nanmedian(session.mag.mag_file_on("M1").readings()))
    finite = _finite(shown.array)
    assert finite.size
    assert np.allclose(finite, raw, atol=1e-3)
    assert mag.status() == "Difference: Zero the grid on grid M1 (before \u2212 after)."
    assert mag.status_label.text() == mag.status()


def test_difference_follows_the_selected_row_and_turns_off(mag_site):
    session, root = mag_site
    path = synthetic_grad601(root / "raw" / "mag", "m3.dat")
    text = path.read_bytes().decode("ascii").split("\r\n")
    cells = text[3].split("\t")
    cells[10] = "60.00"
    text[3] = "\t".join(cells)
    path.write_bytes("\r\n".join(text).encode("ascii"))
    session.mag.set_mag_file(MagFile.open(path, "M2", MagSetup()))
    world = World(session)
    page, mag = world.page, world.mag_dock
    session.mag.open_mag_grid("M2")
    session.mag.set_mag_step_enabled("M2", 2, True)
    mag.set_scope("site")
    mag.show()
    whole = mag.current_map()
    assert whole is not None and set(whole.grids) == {"M1", "M2"}
    page.list.setCurrentRow(0)
    page.diff_action.setChecked(True)
    zero = mag.current_map()
    assert zero.grids == ("M2",)
    page.list.setCurrentRow(2)
    shown = mag.current_map()
    assert shown.grids == ("M2",)
    assert "Despike" in mag.status()
    finite = _finite(shown.array)
    assert np.count_nonzero(np.abs(finite) > 1e-3) > 0
    assert np.count_nonzero(np.abs(finite) < 1e-6) > np.count_nonzero(np.abs(finite) > 1e-3)
    assert mag.scope() == "site"
    page.diff_action.setChecked(False)
    back = mag.current_map()
    assert set(back.grids) == {"M1", "M2"}
    assert back.array.shape == whole.array.shape
    assert mag.scope() == "site"


def test_difference_on_a_step_that_is_off_is_all_zero_and_says_so(world):
    session, page, mag = world.session, world.page, world.mag_dock
    session.mag.open_mag_grid("M1")
    page.list.setCurrentRow(2)  # Despike is off by default
    page.diff_action.setChecked(True)
    finite = _finite(mag.current_map().array)
    assert finite.size and np.all(finite == 0.0)
    assert mag.status().endswith(" The step is off.")


def test_difference_ends_on_a_switch_a_close_or_a_changed_list(world):
    session, page, mag = world.session, world.page, world.mag_dock
    for end in (
        lambda: session.open_line(session.keys()[0]),
        lambda: session.mag.append_mag_step("M1", "mag_despike"),
    ):
        session.mag.open_mag_grid("M1")
        page.list.setCurrentRow(0)
        page.diff_action.setChecked(True)
        assert mag._difference is not None
        end()
        assert mag._difference is None
    session.mag.open_mag_grid("M1")
    page.list.setCurrentRow(0)
    page.diff_action.setChecked(True)
    session.close_site()
    assert mag._difference is None and mag.current_map() is None


def test_the_plugin_unticks_difference_when_the_map_stops_showing_it(surface_plugin):
    plugin = surface_plugin
    session = plugin.session
    session.add_grid(Grid("M1", (100.0, 100.0), 0.0, 4.0, 4.0, "EPSG:32616", 0.5, instrument="mag"))
    session.mag.set_mag_file(
        MagFile.open(synthetic_grad601(session.root / "raw" / "mag", "pm1.dat"), "M1", MagSetup())
    )
    page = plugin.processing_dock.mag_page
    session.mag.open_mag_grid("M1")
    page.list.setCurrentRow(0)
    page.diff_action.setChecked(True)
    assert plugin.mag_dock._difference == ("M1", 0)
    session.mag.append_mag_step("M1", "mag_despike")
    assert not page.diff_action.isChecked()
    assert plugin.mag_dock._difference is None


def _plugin_with_mag(surface_plugin):
    plugin = surface_plugin
    session = plugin.session
    for gid, x, name in (("M1", 100.0, "pm1.dat"), ("M2", 104.0, "pm2.dat")):
        session.add_grid(Grid(gid, (x, 100.0), 0.0, 4.0, 4.0, "EPSG:32616", 0.5, instrument="mag"))
        session.mag.set_mag_file(
            MagFile.open(synthetic_grad601(session.root / "raw" / "mag", name), gid, MagSetup())
        )
    return plugin, session, plugin.processing_dock.mag_page


def test_an_edit_or_toggle_keeps_difference_on_and_redraws(surface_plugin):
    plugin, session, page = _plugin_with_mag(surface_plugin)
    session.mag.open_mag_grid("M1")
    page.list.setCurrentRow(2)
    page.diff_action.setChecked(True)
    drawn = Spy(plugin.mag_dock.map_changed)
    session.mag.set_mag_step_params(
        "M1", 2, {**session.mag.mag_steps("M1")[2]["params"], "threshold": 8.0}
    )
    assert plugin.mag_dock._difference == ("M1", 2) and page.diff_action.isChecked()
    assert len(drawn.calls) == 1
    session.mag.set_mag_step_enabled("M1", 2, True)
    assert plugin.mag_dock._difference == ("M1", 2) and page.diff_action.isChecked()
    assert len(drawn.calls) == 2


def test_adding_removing_or_moving_a_step_ends_difference_and_unticks(surface_plugin):
    plugin, session, page = _plugin_with_mag(surface_plugin)
    session.mag.open_mag_grid("M1")
    for change in (
        lambda: session.mag.append_mag_step("M1", "mag_despike"),
        lambda: session.mag.move_mag_step("M1", 0, 1),
        lambda: session.mag.remove_mag_step("M1", 3),
    ):
        page.list.setCurrentRow(0)
        page.diff_action.setChecked(True)
        assert plugin.mag_dock._difference is not None
        change()
        assert plugin.mag_dock._difference is None
        assert not page.diff_action.isChecked()


def test_removing_the_file_unticks_difference(surface_plugin):
    plugin, session, page = _plugin_with_mag(surface_plugin)
    session.mag.open_mag_grid("M1")
    page.list.setCurrentRow(0)
    page.diff_action.setChecked(True)
    assert plugin.mag_dock._difference is not None
    session.mag.remove_mag_file(session.mag.mag_key(session.mag.mag_file_on("M1")))
    assert plugin.mag_dock._difference is None
    assert not page.diff_action.isChecked()


def test_export_is_off_while_difference_is_on(surface_plugin):
    plugin, session, page = _plugin_with_mag(surface_plugin)
    session.mag.open_mag_grid("M1")
    plugin.mag_dock.refresh()
    button = plugin.mag_dock.export_button
    normal = button.toolTip()
    assert button.isEnabled()
    page.list.setCurrentRow(0)
    page.diff_action.setChecked(True)
    assert not button.isEnabled()
    assert button.toolTip() == "Turn Difference off to export the map."
    page.diff_action.setChecked(False)
    assert button.isEnabled()
    assert button.toolTip() == normal


def test_apply_to_mag_grids_leaves_difference_on(surface_plugin, answer_modal):
    plugin, session, page = _plugin_with_mag(surface_plugin)
    session.mag.open_mag_grid("M1")
    page.list.setCurrentRow(0)
    page.diff_action.setChecked(True)
    redraws = Spy(plugin.mag_dock.map_changed)
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    page.apply_button.click()
    assert plugin.mag_dock._difference == ("M1", 0) and page.diff_action.isChecked()
    assert redraws.calls == []  # other grids' steps: the difference on the map is unaffected


def test_difference_is_grey_and_leaves_the_own_colours_alone(surface_plugin):
    plugin, session, page = _plugin_with_mag(surface_plugin)
    mag, layer = plugin.mag_dock, plugin.mag_layer
    mag.show_grid("M1")
    mag.refresh()
    mag.colours_combo.setCurrentIndex(1)
    mag.refresh()
    assert layer.shows_own_colours()
    saved = dict(session.slice_choices.slice_colours("mag"))
    session.mag.open_mag_grid("M1")
    page.list.setCurrentRow(0)
    page.diff_action.setChecked(True)
    assert not layer.shows_own_colours()
    assert session.slice_choices.slice_colours("mag") == saved
    page.diff_action.setChecked(False)
    assert layer.shows_own_colours()
    assert session.slice_choices.slice_colours("mag") == saved


def test_a_file_gone_from_disk_still_shows_the_grids_own_rows(world, mag_site):
    """#306 item 2: the label, rows and buttons come from the session's saved
    steps, so a `.dat` missing mid-session cannot leave the last grid's showing."""
    session, root = mag_site
    page = world.page
    m2 = synthetic_grad601(root / "raw" / "mag", "m2.dat")
    session.mag.set_mag_file(MagFile.open(m2, "M2", MagSetup()))
    session.mag.append_mag_step("M2", "mag_despike")
    session.mag.open_mag_grid("M1")
    m2.unlink()
    session.mag.open_mag_grid("M2")
    assert page.label.text() == "<b>Mag grid M2 · m2.dat</b>"
    assert _rows(page) == ["Zero the grid", "Destripe", "Despike", "Despike"]
    assert page.add_button.isEnabled()
    assert page.presets_button.isEnabled()
    assert page.status.text().startswith("Could not read m2.dat: ")
    session.mag.open_mag_grid("M1")  # and back: no word left over
    assert page.status.text() == ""
    assert _rows(page)[0].startswith("Zero the grid · moved ")


def test_difference_sits_under_a_view_button_as_a_lines_does(world):
    """The owner's call on #306: the mag page's Difference moves under a View
    button, as on a line's page (#34), even with one item."""
    session, page = world.session, world.page
    session.mag.open_mag_grid("M1")
    assert page.view_button.text() == "View"
    assert [a.text() for a in page.view_menu.actions()] == ["Difference"]
    assert page.diff_action.toolTip() == (
        "Show on the Mag map what the selected step removed instead of the result"
    )
    page.list.setCurrentRow(-1)
    assert not page.view_button.isEnabled()
    page.list.setCurrentRow(0)
    assert page.view_button.isEnabled()
    assert not page.view_button.isChecked()
    assert page.view_button.toolTip() == "Other views of the map: Difference."
    page.diff_action.setChecked(True)
    assert page.view_button.isChecked()
    assert page.view_button.toolTip() == "View: Difference is on."
    assert world.mag_dock.difference_on()
    page.diff_action.setChecked(False)
    assert not page.view_button.isChecked()
    assert not world.mag_dock.difference_on()
