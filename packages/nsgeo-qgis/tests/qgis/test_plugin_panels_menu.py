"""#84: the toolbar's Panels button -- one entry per panel, three layouts.

"Open" below means not closed (`isHidden()` is False), which a panel
still is while it sits behind another tab. "In front" (`_in_front`) is
open AND the current tab of its group. The two differ only for panels
that share a tab group -- Processing and Map, or a panel tabbed with
one of QGIS's own -- and that difference is most of what these tests are
about.
"""

from __future__ import annotations

import time

import pytest
from nsgeo_qgis.plugin import NsgeoPlugin
from nsgeo_qgis.plugin_parts.panel_layout import _TABIFIED_KEY
from qgis.core import QgsSettings
from qgis.gui import QgsDockWidget
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QEvent, Qt
from qgis.PyQt.QtWidgets import QTabBar, QToolButton

PANELS = ("Survey", "Profile", "Processing", "Map", "Surfaces")
LAYOUTS = ("Profile work", "Map work", "Show all", "Default layout")


def _entries(plugin):
    return {a.text(): a for a in plugin.panel_layout.menu.actions() if a.text()}


def _docks(plugin):
    return dict(
        zip(
            PANELS,
            (
                plugin.survey_dock,
                plugin.profile_dock,
                plugin.processing_dock,
                plugin.map_dock,
                plugin.surfaces_dock,
            ),
        )
    )


def _open(plugin):
    return {name for name, dock in _docks(plugin).items() if not dock.isHidden()}


def _choose(plugin, text):
    _entries(plugin)[text].trigger()
    QCoreApplication.processEvents()


def _bar_of(dock):
    """The tab bar on screen that has a tab for `dock`, or None."""
    title = dock.windowTitle()
    for bar in dock.parentWidget().findChildren(QTabBar):
        if bar.isVisible() and title in [bar.tabText(i) for i in range(bar.count())]:
            return bar
    return None


def _in_front(dock):
    """Open, and the current tab of its tab group if it is in one.

    Read off the main window's own tab bars -- what is on the screen --
    and NOT `QgsDockWidget.isUserVisible()`: that is QGIS's record of the
    dock's `visibilityChanged` signals, the very thing the plugin calls
    `setUserVisible` on, so a test reading it would be checking the
    plugin's bookkeeping against itself.
    """
    if dock.isHidden():
        return False
    bar = _bar_of(dock)
    return bar is None or bar.tabText(bar.currentIndex()) == dock.windowTitle()


def _wait_for(condition, what):
    """Run events until `condition()` holds.

    Qt 6.10 lays out a newly shown window's docks, or a dock newly tabbed
    into one, a pass of the event loop later than Qt 6.9 did: after the
    first pass the tab bar is still hidden and the docks sit off-screen
    (measured in qgis/qgis:4.2 rebuilt on Qt 6.10.2). Waiting on the
    layout itself, not on a count of passes, holds for both.
    """
    deadline = time.monotonic() + 5
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        QCoreApplication.processEvents()


@pytest.fixture
def shown_plugin(fake_iface, qgis_app):
    """The plugin in a SHOWN main window, the Map panel tabbed onto Processing as
    on a first start.

    Shown, unlike most of this tier: which tab is in front, and the sizes
    a panel comes back at, only exist on a window that has been laid out.
    """
    QgsSettings().setValue(_TABIFIED_KEY, False)
    plugin = NsgeoPlugin(fake_iface)
    plugin.initGui()
    main = fake_iface.mainWindow()
    main.resize(1400, 900)
    main.show()
    try:
        # Also runs the tabify timer, which the tab bar is waiting on.
        _wait_for(lambda: _bar_of(plugin.processing_dock) is not None, "Map tabbed on")
        assert plugin.map_dock in main.tabifiedDockWidgets(plugin.processing_dock)
        assert _in_front(plugin.processing_dock)
        assert not _in_front(plugin.map_dock)
        yield plugin
    finally:
        plugin.unload()
        main.close()
        QgsSettings().setValue(_TABIFIED_KEY, False)


def test_the_panels_button_drops_down_the_five_panels_then_the_layouts(fake_iface):
    plugin = NsgeoPlugin(fake_iface)
    plugin.initGui()
    try:
        button = plugin.toolbar.widgetForAction(plugin.act_panels)
        assert isinstance(button, QToolButton)
        assert button.text() == "Panels"
        assert button.menu() is plugin.panel_layout.menu
        # One click opens the menu: the button does nothing else.
        assert button.popupMode() == QToolButton.ToolButtonPopupMode.InstantPopup
        actions = plugin.panel_layout.menu.actions()
        assert [a.text() for a in actions] == [*PANELS, "", *LAYOUTS]
        assert actions[5].isSeparator()
        assert all(a.isCheckable() for a in actions[:5])
        assert not any(a.isCheckable() for a in actions[6:])
    finally:
        plugin.unload()


def test_every_open_panel_is_ticked_even_the_one_behind_a_tab(shown_plugin):
    assert [a.isChecked() for a in shown_plugin.panel_layout.menu.actions()[:5]] == [True] * 5


def _open_mag_site(plugin, root):
    from nsgeo_qgis.session import SURVEY_FILE

    plugin.session.open_site(root / SURVEY_FILE)
    QCoreApplication.processEvents()


def test_show_mag_panel_opens_the_map_panel_on_the_magnetometer_page(shown_plugin, mag_site):
    _, root = mag_site
    _open_mag_site(shown_plugin, root)
    _choose(shown_plugin, "Map")  # shut: the entry was ticked, so this closes it
    assert shown_plugin.map_dock.isHidden()
    shown_plugin.add_data_flow.show_mag_panel("M2")
    assert not shown_plugin.map_dock.isHidden()
    assert _in_front(shown_plugin.map_dock)
    assert shown_plugin.map_dock.instrument() == "mag"
    assert shown_plugin.mag_dock.grid_combo.currentData() == "M2"
    shown_plugin.add_data_flow.show_mag_panel("M1")
    assert shown_plugin.mag_dock.grid_combo.currentData() == "M1"


def test_a_survey_click_on_a_mag_grid_leaves_a_closed_map_panel_closed_and_the_site_saved(
    shown_plugin, mag_site
):
    """M22 walk C1: a Map panel you closed stays closed until you bring it back;
    the click still turns it to the grid you chose."""
    _, root = mag_site
    _open_mag_site(shown_plugin, root)
    _choose(shown_plugin, "Map")
    assert shown_plugin.map_dock.isHidden()
    assert not shown_plugin.session.dirty
    shown_plugin.survey_dock.mag_grid_selected.emit("M2")
    QCoreApplication.processEvents()
    assert shown_plugin.map_dock.isHidden()
    assert shown_plugin.map_dock.instrument() == "mag"
    assert shown_plugin.mag_dock.grid_combo.currentData() == "M2"
    assert not shown_plugin.session.dirty
    assert shown_plugin.session.mag.mag_view() == {}


def _mag_behind_processing(plugin, root, grid_id):
    """The Map panel open on the Magnetometer page at `grid_id`, tabbed with
    Processing, Processing in front."""
    _open_mag_site(plugin, root)
    plugin.add_data_flow.show_mag_panel(grid_id)
    _wait_for(lambda: _bar_of(plugin.map_dock) is not None, "Map tabbed onto Processing")
    plugin.processing_dock.raise_()
    _wait_for(lambda: _in_front(plugin.processing_dock), "Processing in front")
    assert not _in_front(plugin.map_dock)
    assert plugin.map_dock.instrument() == "mag"


def test_a_survey_click_leaves_processing_in_front_of_an_open_mag_panel(shown_plugin, mag_site):
    """M19b walkthrough S2: a click on a mag grid shows its steps in Processing, so
    an open Map panel takes the grid without coming in front of Processing."""
    _, root = mag_site
    _mag_behind_processing(shown_plugin, root, "M2")
    shown_plugin.survey_dock.mag_grid_selected.emit("M1")
    QCoreApplication.processEvents()
    assert _in_front(shown_plugin.processing_dock)
    assert not shown_plugin.map_dock.isHidden()
    assert shown_plugin.map_dock.instrument() == "mag"
    assert shown_plugin.mag_dock.grid_combo.currentData() == "M1"


def test_a_survey_click_turns_an_open_gpr_page_to_mag_without_raising_the_panel(
    shown_plugin, mag_site
):
    """Ruling R1: with the Map panel open on the GPR page the mag page is hidden, so
    the panel's own state, not the mag page's, says whether the click must open it."""
    _, root = mag_site
    _mag_behind_processing(shown_plugin, root, "M2")
    shown_plugin.map_dock.set_instrument("gpr")
    assert shown_plugin.mag_dock.isHidden()
    assert not shown_plugin.map_dock.isHidden()
    assert _in_front(shown_plugin.processing_dock)
    shown_plugin.survey_dock.mag_grid_selected.emit("M1")
    QCoreApplication.processEvents()
    assert _in_front(shown_plugin.processing_dock)
    assert shown_plugin.map_dock.instrument() == "mag"
    assert shown_plugin.mag_dock.grid_combo.currentData() == "M1"


def test_a_survey_click_gives_a_closed_map_panel_the_grid_without_opening_it(
    shown_plugin, mag_site
):
    from nsgeo_qgis.slice_layer import MAG_LAYER_NAME
    from qgis.core import QgsProject, QgsRectangle

    _, root = mag_site
    _open_mag_site(shown_plugin, root)
    shown_plugin.add_data_flow.show_mag_panel("M2")  # M2 holds no file: nothing drawn
    _choose(shown_plugin, "Map")
    assert shown_plugin.map_dock.isHidden()
    assert shown_plugin.map_dock.instrument() == "mag"
    assert QgsProject.instance().mapLayersByName(MAG_LAYER_NAME) == []
    shown_plugin.survey_dock.mag_grid_selected.emit("M1")
    QCoreApplication.processEvents()
    assert shown_plugin.map_dock.isHidden()
    assert shown_plugin.mag_dock.grid_combo.currentData() == "M1"
    layers = QgsProject.instance().mapLayersByName(MAG_LAYER_NAME)
    assert len(layers) == 1  # the map shows the clicked grid with the panel closed
    assert layers[0].extent().contains(QgsRectangle(100.0, 100.0, 104.0, 104.0))


def test_a_gpr_click_switches_an_open_map_panel_and_keeps_its_grid(shown_plugin, mag_site):
    _, root = mag_site
    _mag_behind_processing(shown_plugin, root, "M2")
    kept = shown_plugin.slices_dock.grid_combo.currentText()
    shown_plugin.survey_dock.gpr_item_clicked.emit()
    QCoreApplication.processEvents()
    assert shown_plugin.map_dock.instrument() == "gpr"
    assert shown_plugin.slices_dock.grid_combo.currentText() == kept
    assert _in_front(shown_plugin.processing_dock)


def test_a_gpr_click_turns_a_closed_map_panel_to_gpr_and_leaves_it_closed(shown_plugin, mag_site):
    """M22 walk C1: the page follows Survey clicks whether the panel is open or
    not, so it opens on what was clicked last."""
    _, root = mag_site
    _open_mag_site(shown_plugin, root)
    shown_plugin.add_data_flow.show_mag_panel("M2")
    _choose(shown_plugin, "Map")
    assert shown_plugin.map_dock.isHidden()
    shown_plugin.survey_dock.gpr_item_clicked.emit()
    QCoreApplication.processEvents()
    assert shown_plugin.map_dock.isHidden()
    assert shown_plugin.map_dock.instrument() == "gpr"


def test_ticking_map_after_survey_clicks_opens_it_on_what_was_clicked_last(shown_plugin, mag_site):
    _, root = mag_site
    _open_mag_site(shown_plugin, root)
    _choose(shown_plugin, "Map")
    assert shown_plugin.map_dock.isHidden()
    shown_plugin.survey_dock.gpr_item_clicked.emit()
    shown_plugin.survey_dock.mag_grid_selected.emit("M1")
    QCoreApplication.processEvents()
    assert shown_plugin.map_dock.isHidden()
    _choose(shown_plugin, "Map")
    assert _in_front(shown_plugin.map_dock)
    assert shown_plugin.map_dock.instrument() == "mag"
    assert shown_plugin.mag_dock.grid_combo.currentData() == "M1"


def test_a_section_click_turns_a_closed_map_panel_and_leaves_it_closed(shown_plugin, mag_site):
    """M22 PR 3 walk S2: a click on a Survey section row turns the Map panel to that
    instrument's page, on the grid the page showed last, and never opens it."""
    _, root = mag_site
    _open_mag_site(shown_plugin, root)
    shown_plugin.add_data_flow.show_mag_panel("M2")
    _choose(shown_plugin, "Map")
    assert shown_plugin.map_dock.isHidden()
    shown_plugin.survey_dock.section_clicked.emit("gpr")
    QCoreApplication.processEvents()
    assert shown_plugin.map_dock.isHidden()
    assert shown_plugin.map_dock.instrument() == "gpr"
    shown_plugin.survey_dock.section_clicked.emit("mag")
    QCoreApplication.processEvents()
    assert shown_plugin.map_dock.isHidden()
    assert shown_plugin.map_dock.instrument() == "mag"
    assert shown_plugin.mag_dock.grid_combo.currentData() == "M2"


def test_a_section_click_turns_an_open_map_panel_and_leaves_processing_alone(
    shown_plugin, mag_site
):
    """Unlike a GPR grid click, the GPR heading leaves a mag grid's steps in
    Processing, and Processing stays in front."""
    _, root = mag_site
    _mag_behind_processing(shown_plugin, root, "M2")
    shown_plugin.survey_dock.mag_grid_selected.emit("M1")
    QCoreApplication.processEvents()
    steps = shown_plugin.session.mag.current_mag_grid
    assert steps is not None
    assert shown_plugin.processing_dock.stack.currentIndex() == 1
    shown_plugin.survey_dock.section_clicked.emit("gpr")
    QCoreApplication.processEvents()
    assert shown_plugin.map_dock.instrument() == "gpr"
    assert _in_front(shown_plugin.processing_dock)
    assert shown_plugin.session.mag.current_mag_grid == steps
    assert shown_plugin.processing_dock.stack.currentIndex() == 1


def test_the_map_follows_a_survey_click_while_the_map_panel_is_behind_a_tab(shown_plugin, mag_site):
    from nsgeo_qgis.slice_layer import MAG_LAYER_NAME
    from qgis.core import QgsProject, QgsRectangle

    _, root = mag_site
    _mag_behind_processing(shown_plugin, root, "M2")  # M2 holds no file: nothing drawn
    assert QgsProject.instance().mapLayersByName(MAG_LAYER_NAME) == []
    shown_plugin.survey_dock.mag_grid_selected.emit("M1")
    QCoreApplication.processEvents()
    assert not _in_front(shown_plugin.map_dock)
    layers = QgsProject.instance().mapLayersByName(MAG_LAYER_NAME)
    assert len(layers) == 1
    assert layers[0].extent().contains(QgsRectangle(100.0, 100.0, 104.0, 104.0))


def test_the_mag_panel_draws_its_layer_through_the_plugin_and_closing_the_site_clears_it(
    shown_plugin, mag_site
):
    from nsgeo_qgis.slice_layer import MAG_LAYER_NAME
    from qgis.core import QgsProject, QgsRectangle

    _, root = mag_site
    _open_mag_site(shown_plugin, root)
    shown_plugin.add_data_flow.show_mag_panel("M1")
    assert shown_plugin.map_dock.instrument() == "mag"
    _wait_for(lambda: shown_plugin.mag_dock.isVisible(), "the Mag panel showing")
    shown_plugin.mag_dock.refresh()
    layers = QgsProject.instance().mapLayersByName(MAG_LAYER_NAME)
    assert len(layers) == 1
    assert layers[0].extent().contains(QgsRectangle(100.0, 100.0, 104.0, 104.0))
    shown_plugin.session.close_site()
    QCoreApplication.processEvents()
    assert QgsProject.instance().mapLayersByName(MAG_LAYER_NAME) == []


def test_a_mixed_site_opens_with_the_mag_map_on_the_canvas(shown_plugin, mag_site):
    from nsgeo_qgis.slice_layer import MAG_LAYER_NAME
    from qgis.core import QgsProject, QgsRectangle

    _, root = mag_site
    _open_mag_site(shown_plugin, root)
    assert shown_plugin.map_dock.instrument() == "gpr"
    assert shown_plugin.mag_dock.grid_combo.currentData() == "M1"
    layers = QgsProject.instance().mapLayersByName(MAG_LAYER_NAME)
    assert len(layers) == 1
    assert layers[0].extent().contains(QgsRectangle(100.0, 100.0, 104.0, 104.0))


def test_a_mixed_site_draws_the_mag_map_with_the_map_panel_closed(shown_plugin, mag_site):
    from nsgeo_qgis.slice_layer import MAG_LAYER_NAME
    from qgis.core import QgsProject

    _, root = mag_site
    _choose(shown_plugin, "Map")  # shut
    assert shown_plugin.map_dock.isHidden()
    _open_mag_site(shown_plugin, root)
    assert shown_plugin.map_dock.isHidden()
    assert shown_plugin.mag_dock.grid_combo.currentData() == "M1"
    assert len(QgsProject.instance().mapLayersByName(MAG_LAYER_NAME)) == 1


def test_switching_to_gpr_leaves_the_mag_layer_as_it_was(shown_plugin, mag_site):
    from nsgeo_qgis.slice_layer import MAG_LAYER_NAME
    from qgis.core import QgsProject

    _, root = mag_site
    _open_mag_site(shown_plugin, root)
    shown_plugin.add_data_flow.show_mag_panel("M1")
    shown_plugin.mag_dock.refresh()
    assert len(QgsProject.instance().mapLayersByName(MAG_LAYER_NAME)) == 1
    serial = shown_plugin.mag_layer._serial
    shown_plugin.map_dock.set_instrument("gpr")
    QCoreApplication.processEvents()
    shown_plugin.map_dock.set_instrument("mag")
    QCoreApplication.processEvents()
    assert len(QgsProject.instance().mapLayersByName(MAG_LAYER_NAME)) == 1
    assert shown_plugin.mag_layer._serial == serial
    node = (
        QgsProject.instance()
        .layerTreeRoot()
        .findLayer(QgsProject.instance().mapLayersByName(MAG_LAYER_NAME)[0].id())
    )
    assert node is not None and node.isVisible()


def _old_layout(slices_area, slices_open):
    """A layout saved before M22: Processing on the right, Slices in
    `slices_area`, open or closed."""
    from qgis.PyQt.QtWidgets import QDockWidget, QMainWindow

    old = QMainWindow()
    processing = QDockWidget("nsgeo Processing", old)
    processing.setObjectName("nsgeoProcessingDock")
    slices = QDockWidget("nsgeo Slices", old)
    slices.setObjectName("nsgeoSlicesDock")
    mag = QDockWidget("nsgeo Mag", old)
    mag.setObjectName("nsgeoMagDock")
    old.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, processing)
    old.addDockWidget(slices_area, slices)
    old.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, mag)
    if slices_area == Qt.DockWidgetArea.RightDockWidgetArea:
        old.tabifyDockWidget(processing, slices)
    if not slices_open:
        slices.close()
    return old.saveState()


def test_a_layout_saved_before_m22_restores_the_map_panel_where_slices_was(shown_plugin):
    """A saved layout names the old Slices panel; the Map panel answers to that
    name, so it comes back where Slices was (Review Focus 1)."""
    main = shown_plugin.iface.mainWindow()
    # Map starts tabbed on the right; the old layout had Slices on the left.
    assert main.dockWidgetArea(shown_plugin.map_dock) == Qt.DockWidgetArea.RightDockWidgetArea
    blob = _old_layout(Qt.DockWidgetArea.LeftDockWidgetArea, slices_open=True)
    assert main.restoreState(blob)
    QCoreApplication.processEvents()
    assert main.dockWidgetArea(shown_plugin.map_dock) == Qt.DockWidgetArea.LeftDockWidgetArea
    assert not shown_plugin.map_dock.isHidden()


def test_a_closed_slices_in_a_layout_saved_before_m22_keeps_the_map_panel_closed(shown_plugin):
    main = shown_plugin.iface.mainWindow()
    blob = _old_layout(Qt.DockWidgetArea.RightDockWidgetArea, slices_open=False)
    assert main.restoreState(blob)
    QCoreApplication.processEvents()
    assert shown_plugin.map_dock.isHidden()
    _choose(shown_plugin, "Map")
    assert shown_plugin.map_dock in main.tabifiedDockWidgets(shown_plugin.processing_dock)
    _wait_for(lambda: _in_front(shown_plugin.map_dock), "Map in front")


def test_a_panel_entry_follows_its_panel_however_it_is_closed(shown_plugin):
    survey = _entries(shown_plugin)["Survey"]
    shown_plugin.survey_dock.close()  # the panel's own close button
    assert not survey.isChecked()
    shown_plugin.survey_dock.toggleViewAction().trigger()  # QGIS's View > Panels
    assert survey.isChecked()


def test_a_panel_entry_keeps_its_name_when_the_panel_retitles_itself(fake_iface):
    """The Profile panel's title names the open line, and a dock's own
    `toggleViewAction()` takes its text from the title: used as the menu
    entry, it would read "nsgeo Profile · FILE__001 · 6301 traces"."""
    plugin = NsgeoPlugin(fake_iface)
    plugin.initGui()
    try:
        plugin.profile_dock.setWindowTitle("nsgeo Profile · FILE__001 · 6301 traces")
        assert [a.text() for a in plugin.panel_layout.menu.actions()[:5]] == list(PANELS)
    finally:
        plugin.unload()


def test_unticking_a_panel_closes_it_even_behind_another_tab(shown_plugin):
    # Map starts open but behind Processing: QgsDockWidget's own
    # setUserVisible(False) does nothing to a panel in that state.
    _choose(shown_plugin, "Map")
    assert shown_plugin.map_dock.isHidden()
    assert not _entries(shown_plugin)["Map"].isChecked()


def test_ticking_a_closed_panel_brings_it_back_in_front_of_its_tab_group(fake_iface, shown_plugin):
    main = fake_iface.mainWindow()
    _choose(shown_plugin, "Map")
    _choose(shown_plugin, "Map")
    assert not shown_plugin.map_dock.isHidden()
    assert shown_plugin.map_dock in main.tabifiedDockWidgets(shown_plugin.processing_dock)
    # Qt alone would put it back BEHIND Processing, out of sight, so the
    # tick would look as if it had done nothing.
    assert _in_front(shown_plugin.map_dock)


def test_profile_work_leaves_survey_and_profile(shown_plugin):
    _choose(shown_plugin, "Profile work")
    assert _open(shown_plugin) == {"Survey", "Profile"}
    assert [a.isChecked() for a in shown_plugin.panel_layout.menu.actions()[:5]] == [
        True,
        True,
        False,
        False,
        False,
    ]


def test_map_work_leaves_survey_and_map_with_map_in_front(shown_plugin):
    _choose(shown_plugin, "Map work")
    assert _open(shown_plugin) == {"Survey", "Map"}
    assert _in_front(shown_plugin.map_dock)


def test_a_layout_brings_its_panels_in_front_of_a_qgis_panel_tabbed_with_them(fake_iface, qgis_app):
    """Survey tabbed behind one of QGIS's own panels, as anyone may have
    arranged it: Profile work is for working in Survey, so it brings Survey
    to the front -- and leaves QGIS's panel open behind it.

    Arranged before the window is shown, as QGIS's restored layout is, and
    on a profile where Map was tabbed on an earlier start. Not with
    `shown_plugin`: the first-start tabbing, done after the window is shown
    while another tab group is on it, segfaults Qt 6.10 about half the
    time -- on main as well, so not this feature's doing.
    """
    QgsSettings().setValue(_TABIFIED_KEY, True)
    plugin = NsgeoPlugin(fake_iface)
    plugin.initGui()
    main = fake_iface.mainWindow()
    layers = QgsDockWidget("Layers", main)
    layers.setObjectName("Layers")
    main.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, layers)
    main.tabifyDockWidget(plugin.survey_dock, layers)
    main.resize(1400, 900)
    main.show()
    try:
        _wait_for(lambda: _bar_of(layers) is not None, "Layers tabbed on")
        layers.raise_()
        QCoreApplication.processEvents()
        assert not _in_front(plugin.survey_dock)

        _choose(plugin, "Profile work")

        assert _in_front(plugin.survey_dock)
        assert not layers.isHidden()
    finally:
        plugin.unload()
        main.close()
        QgsSettings().setValue(_TABIFIED_KEY, False)


def test_show_all_after_profile_work_puts_every_panel_back_where_it_was(fake_iface, shown_plugin):
    main = fake_iface.mainWindow()
    # Off their defaults, so that "as before" means as the user left it.
    main.resizeDocks([shown_plugin.processing_dock], [430], Qt.Orientation.Horizontal)
    QCoreApplication.processEvents()
    right_width = shown_plugin.processing_dock.width()
    profile_height = shown_plugin.profile_dock.height()

    _choose(shown_plugin, "Profile work")
    _choose(shown_plugin, "Show all")

    assert _open(shown_plugin) == set(PANELS)
    assert shown_plugin.map_dock in main.tabifiedDockWidgets(shown_plugin.processing_dock)
    assert _in_front(shown_plugin.processing_dock)  # the start-up front tab
    assert shown_plugin.processing_dock.width() == right_width
    assert shown_plugin.profile_dock.height() == profile_height


def test_show_all_after_map_work_keeps_map_in_front(fake_iface, shown_plugin):
    main = fake_iface.mainWindow()
    main.resizeDocks([shown_plugin.profile_dock], [260], Qt.Orientation.Vertical)
    QCoreApplication.processEvents()
    profile_height = shown_plugin.profile_dock.height()

    _choose(shown_plugin, "Map work")
    _choose(shown_plugin, "Show all")

    assert _open(shown_plugin) == set(PANELS)
    assert shown_plugin.map_dock in main.tabifiedDockWidgets(shown_plugin.processing_dock)
    assert _in_front(shown_plugin.map_dock)
    # Map work closed Profile: it comes back at the height it was left at.
    assert shown_plugin.profile_dock.height() == profile_height


def test_a_panel_that_fails_to_open_is_reported_and_its_entry_stays_unticked(
    fake_iface, shown_plugin, monkeypatch
):
    _choose(shown_plugin, "Map")

    def refuse(*_args):
        raise RuntimeError("no room")

    monkeypatch.setattr(shown_plugin.map_dock, "setUserVisible", refuse)
    _choose(shown_plugin, "Map")
    assert not _entries(shown_plugin)["Map"].isChecked()
    item = fake_iface.messageBar().currentItem()
    assert item is not None and "no room" in item.text()


def test_a_layout_that_fails_is_reported(fake_iface, shown_plugin, monkeypatch):
    def refuse(*_args):
        raise RuntimeError("no room")

    monkeypatch.setattr(shown_plugin.profile_dock, "setUserVisible", refuse)
    _choose(shown_plugin, "Profile work")
    item = fake_iface.messageBar().currentItem()
    assert item is not None and "no room" in item.text()


def test_default_layout_docks_each_panel_in_its_place(fake_iface, shown_plugin):
    plugin = shown_plugin
    main = fake_iface.mainWindow()
    right = Qt.DockWidgetArea.RightDockWidgetArea
    main.addDockWidget(right, plugin.survey_dock)
    plugin.processing_dock.setFloating(True)
    main.splitDockWidget(plugin.map_dock, plugin.surfaces_dock, Qt.Orientation.Vertical)

    _choose(plugin, "Default layout")

    _wait_for(lambda: _bar_of(plugin.processing_dock) is not None, "the right tabs")
    assert main.dockWidgetArea(plugin.survey_dock) == Qt.DockWidgetArea.LeftDockWidgetArea
    assert main.dockWidgetArea(plugin.profile_dock) == Qt.DockWidgetArea.BottomDockWidgetArea
    for dock in (plugin.processing_dock, plugin.map_dock, plugin.surfaces_dock):
        assert main.dockWidgetArea(dock) == right
        assert not dock.isFloating()
    tabbed = main.tabifiedDockWidgets(plugin.processing_dock)
    assert plugin.map_dock in tabbed
    assert plugin.surfaces_dock in tabbed
    assert _in_front(plugin.processing_dock)


def test_default_layout_leaves_a_closed_panel_closed_and_it_opens_into_the_tabs(
    fake_iface, shown_plugin
):
    plugin = shown_plugin
    main = fake_iface.mainWindow()
    # Out of the tabs first, so that opening into them is Default layout's doing.
    main.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, plugin.map_dock)
    QCoreApplication.processEvents()
    assert plugin.map_dock not in main.tabifiedDockWidgets(plugin.processing_dock)
    _choose(plugin, "Map")
    assert plugin.map_dock.isHidden()

    _choose(plugin, "Default layout")
    assert plugin.map_dock.isHidden()

    _choose(plugin, "Map")
    _wait_for(lambda: _bar_of(plugin.map_dock) is not None, "Map in the tabs")
    assert plugin.map_dock in main.tabifiedDockWidgets(plugin.processing_dock)
    assert _in_front(plugin.map_dock)


def test_default_layout_leaves_a_qgis_panel_in_the_group_alone(fake_iface, shown_plugin):
    plugin = shown_plugin
    main = fake_iface.mainWindow()
    right = Qt.DockWidgetArea.RightDockWidgetArea
    layers = QgsDockWidget("Layers", main)
    layers.setObjectName("Layers")
    main.addDockWidget(right, layers)
    main.tabifyDockWidget(plugin.processing_dock, layers)
    _wait_for(lambda: _bar_of(layers) is not None, "Layers tabbed on")

    _choose(plugin, "Default layout")

    assert not layers.isHidden()
    assert not layers.isFloating()
    assert main.dockWidgetArea(layers) == right
    assert plugin.map_dock in main.tabifiedDockWidgets(plugin.processing_dock)


def test_a_default_layout_that_fails_is_reported(fake_iface, shown_plugin, monkeypatch):
    def refuse(*_args):
        raise RuntimeError("no room")

    monkeypatch.setattr(fake_iface.mainWindow(), "tabifyDockWidget", refuse)
    _choose(shown_plugin, "Map")
    assert shown_plugin.map_dock.isHidden()
    _choose(shown_plugin, "Default layout")
    assert shown_plugin.map_dock.isHidden()
    item = fake_iface.messageBar().currentItem()
    assert item is not None
    assert "could not put the panels back" in item.text()
    assert "no room" in item.text()


def test_unloading_removes_the_panels_button_and_its_menu(fake_iface, qgis_app):
    plugin = NsgeoPlugin(fake_iface)
    plugin.initGui()
    menu, button = plugin.panel_layout.menu, plugin.act_panels
    entries = list(menu.actions())
    plugin.unload()
    assert plugin.panel_layout.menu is None
    assert plugin.act_panels is None
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert sip.isdeleted(menu)
    assert sip.isdeleted(button)
    assert all(sip.isdeleted(a) for a in entries)


def test_the_3d_view_button_greys_until_a_site_opens(fake_iface, tmp_path):
    plugin = NsgeoPlugin(fake_iface)
    plugin.initGui()
    try:
        assert not plugin.act_view3d.isEnabled()
        folder = tmp_path / "site"
        folder.mkdir()
        plugin.session.new_site(folder)
        assert plugin.act_view3d.isEnabled()
        plugin.session.close_site()
        assert not plugin.act_view3d.isEnabled()
    finally:
        plugin.unload()
