from __future__ import annotations

import json

import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.model.survey import Line
from nsgeo.processing import build_step
from nsgeo.velocity import VelocityModel
from nsgeo.velocity_fit import StoredFit
from nsgeo.velocity_source import SourceFit, VelocitySource
from nsgeo_qgis.session import SURVEY_FILE, SiteSession
from nsgeo_qgis.ui.survey_dock import (
    CUT_ONE_PICK_TEXT,
    CUT_PICKS_TEXT,
    DELETE_CUT_TEXT,
    ROLE_ID,
    ROLE_KIND,
    SurveyDock,
)
from plugin_testing import synthetic_dzt
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QPoint, Qt
from qgis.PyQt.QtGui import QKeyEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileDialog,
    QInputDialog,
    QMenu,
    QMessageBox,
    QTreeWidgetItemIterator,
)

GRID = Grid(
    "A", (500.0, 700.0), 12.0, 5.0, 11.0, "EPSG:32616", 0.5, velocity=VelocityModel.constant(0.08)
)


@pytest.fixture
def dock(qgis_app, tmp_path):
    session = SiteSession()
    dock = SurveyDock(session)
    session.new_site(tmp_path)
    session.add_grid(GRID)
    lines = []
    for i in range(3):
        p = synthetic_dzt(tmp_path / "raw", f"FILE__00{i + 1}.DZT")
        lines.append(
            Line.open(p, GridPlacement("A", "y", i * 0.5, 0.0, 1 if i % 2 == 0 else -1, p.stem))
        )
    session.add_lines(lines)
    yield session, dock
    # `_click` shows this parentless dock; one left shown for the garbage
    # collector to destroy segfaults at interpreter exit (measured: exit
    # 139 after an otherwise passing `-k` run). Same teardown as
    # test_plugin_profile_dock.py's shown dock.
    dock.hide()
    dock.deleteLater()


def test_tree_mirrors_site_grids_and_lines(dock):
    session, dock = dock
    root = dock.tree.topLevelItem(0)
    assert root.text(0) == session.site_name
    grid_item = root.child(0)
    assert grid_item.data(0, ROLE_KIND) == "grid" and grid_item.data(0, ROLE_ID) == "A"
    assert "0.080" in grid_item.text(0)
    assert grid_item.childCount() == 3
    line_item = grid_item.child(1)
    assert line_item.data(0, ROLE_KIND) == "line"
    assert line_item.data(0, ROLE_ID) == "raw/FILE__002.DZT"
    assert (
        "FILE__002" in line_item.text(0)
        and "0.50" in line_item.text(0)
        and "↓" in line_item.text(0)
    )


def test_tree_follows_session_changes(dock):
    session, dock = dock
    session.remove_line("raw/FILE__003.DZT")
    assert dock.tree.topLevelItem(0).child(0).childCount() == 2
    session.add_grid(Grid("B", (0.0, 0.0), 0.0, 1.0, 1.0, "EPSG:32616", 0.5))
    assert dock.tree.topLevelItem(0).childCount() == 2
    assert "empty" in dock.tree.topLevelItem(0).child(1).text(0)


def _unfold(item):
    """Open every grid above `item`, as a user must before clicking a line
    in it: grids start collapsed (#133), and a folded row has an empty
    visualItemRect, so a click aimed at it would land on another row."""
    parent = item.parent()
    while parent is not None:
        parent.setExpanded(True)
        parent = parent.parent()


def _click(dock, item, modifier=Qt.KeyboardModifier.NoModifier):
    """A real left click on `item`, through the tree's own mouse handling,
    so the selection it makes is the one a user's click would make.

    Shown first: a never-shown dock's tree viewport is a few pixels tall
    (measured: 90x6), so the click would land outside it and hit nothing.
    """
    if not dock.isVisible():
        dock.resize(400, 600)
        dock.show()
    _unfold(item)
    pos = dock.tree.visualItemRect(item).center()
    QTest.mouseClick(dock.tree.viewport(), Qt.MouseButton.LeftButton, modifier, pos)


def test_clicking_a_line_opens_it_and_selection_follows_the_session(dock):
    session, dock = dock
    item = dock.item_for_key("raw/FILE__002.DZT")
    _click(dock, item)
    assert session.current_key == "raw/FILE__002.DZT"
    session.open_line("raw/FILE__003.DZT")
    assert dock.tree.currentItem() is dock.item_for_key("raw/FILE__003.DZT")


def test_status_shows_dirty_state(dock):
    session, dock = dock
    assert "modified" in dock.status.text()
    session.save()
    assert "modified" not in dock.status.text()
    assert "survey.nsgeo.json" in dock.status.text()


def test_line_velocity_override_is_marked(dock):
    session, dock = dock
    session.line_velocity.apply_line_velocity(
        "raw/FILE__001.DZT", VelocityModel.constant(0.095), None
    )
    assert "v 0.095*" in dock.item_for_key("raw/FILE__001.DZT").text(0)


def _fit(t0, v=0.09, sd=0.003):
    return StoredFit(t0, v, sd, 0.2, 30, ((30, t0), (15, t0 + 1.0)), "t")


def test_line_with_no_fits_shows_no_fit_mark(dock):
    session, dock = dock
    item = dock.item_for_key("raw/FILE__001.DZT")
    assert "fit" not in item.text(0)
    assert "saved fit" not in item.toolTip(0)


def test_line_fit_count_singular_and_plural_after_the_override_marker(dock):
    session, dock = dock
    key = "raw/FILE__001.DZT"
    session.line_velocity.apply_line_velocity(key, VelocityModel.constant(0.095), None)
    session.line_velocity.add_velocity_fit(key, _fit(20.0))
    assert dock.item_for_key(key).text(0).endswith(" · v 0.095* · 1 fit")
    session.line_velocity.add_velocity_fit(key, _fit(25.0))
    session.line_velocity.add_velocity_fit(key, _fit(30.0))
    assert dock.item_for_key(key).text(0).endswith(" · v 0.095* · 3 fits")


def test_line_tooltip_lists_fits_shallowest_first(dock):
    session, dock = dock
    key = "raw/FILE__002.DZT"
    session.line_velocity.add_velocity_fit(key, _fit(31.0, 0.0825, 0.0022))
    session.line_velocity.add_velocity_fit(key, _fit(15.64, 0.0898, 0.0033))
    session.line_velocity.add_velocity_fit(key, _fit(16.1, 0.0905, 0.0036))
    path = str(session.line_for_key(key).path)
    assert dock.item_for_key(key).toolTip(0) == (
        f"{path}\n3 saved fits, as measured when saved:\n"
        "  apex 15.6 ns · 0.090 m/ns\n"
        "  apex 16.1 ns · 0.090 m/ns\n"
        "  apex 31.0 ns · 0.083 m/ns"
    )


def test_line_tooltip_singular(dock):
    session, dock = dock
    key = "raw/FILE__002.DZT"
    session.line_velocity.add_velocity_fit(key, _fit(20.0, 0.09, 0.003))
    tip = dock.item_for_key(key).toolTip(0)
    assert tip.endswith("\n1 saved fit, as measured when saved:\n  apex 20.0 ns · 0.090 m/ns")


def test_grid_row_totals_fits_and_lines_with_singulars(dock):
    session, dock = dock
    assert "fit" not in _grid_item(dock, "A").text(0)
    session.line_velocity.add_velocity_fit("raw/FILE__001.DZT", _fit(20.0))
    assert _grid_item(dock, "A").text(0).endswith(" · 1 fit on 1 line")
    session.line_velocity.add_velocity_fit("raw/FILE__001.DZT", _fit(25.0))
    assert _grid_item(dock, "A").text(0).endswith(" · 2 fits on 1 line")
    session.line_velocity.add_velocity_fit("raw/FILE__002.DZT", _fit(25.0))
    session.line_velocity.add_velocity_fit("raw/FILE__003.DZT", _fit(25.0))
    assert _grid_item(dock, "A").text(0).endswith(" · 4 fits on 3 lines")


def test_a_grid_row_counts_only_its_own_lines_fits(dock, tmp_path):
    # A second grid with a fitted line of its own: neither grid's total may
    # take in the other's, which a count over the whole site would.
    session, dock = dock
    session.add_grid(Grid("B", (600.0, 700.0), 12.0, 5.0, 11.0, "EPSG:32616", 0.5))
    p = synthetic_dzt(tmp_path / "raw", "FILE__004.DZT")
    session.add_lines([Line.open(p, GridPlacement("B", "y", 0.0, 0.0, 1, p.stem))])
    session.line_velocity.add_velocity_fit("raw/FILE__001.DZT", _fit(20.0))
    session.line_velocity.add_velocity_fit("raw/FILE__004.DZT", _fit(20.0))
    session.line_velocity.add_velocity_fit("raw/FILE__004.DZT", _fit(25.0))
    assert _grid_item(dock, "A").text(0).endswith(" · 1 fit on 1 line")
    assert _grid_item(dock, "B").text(0).endswith(" · 2 fits on 1 line")


def test_grid_row_names_where_its_velocity_came_from(dock):
    from nsgeo.velocity_source import SourceFit, VelocitySource

    session, dock = dock
    members = []
    for name in ("FILE__001", "FILE__002", "FILE__003"):
        key = f"raw/{name}.DZT"
        for t0 in (20.0, 25.0):
            fit_id = session.line_velocity.add_velocity_fit(key, _fit(t0, 0.0898))
            fit = session.line_for_key(key).velocity_fits[fit_id]
            members.append(SourceFit.of(key, fit_id, name, fit))
    average = VelocitySource.from_fits(members, applied_at="2026-11-12T00:00:00Z")
    session.apply_grid_velocity("A", VelocityModel.constant(average.v_m_ns), average)
    assert (
        _grid_item(dock, "A").text(0).endswith(" · v 0.090 (average of 6 fits) · 6 fits on 3 lines")
    )

    one = VelocitySource.from_fits([members[4]], applied_at=None)
    session.apply_grid_velocity("A", VelocityModel.constant(one.v_m_ns), one)
    assert (
        _grid_item(dock, "A").text(0).endswith(" · v 0.090 (fit on FILE__003) · 6 fits on 3 lines")
    )

    session.apply_grid_velocity("A", VelocityModel.constant(0.0898), None)
    assert _grid_item(dock, "A").text(0).endswith(" · v 0.090 · 6 fits on 3 lines")


def test_removing_a_fit_updates_line_and_grid_rows(dock):
    session, dock = dock
    key = "raw/FILE__001.DZT"
    fid = session.line_velocity.add_velocity_fit(key, _fit(20.0))
    session.line_velocity.remove_velocity_fit(key, fid)
    assert "fit" not in dock.item_for_key(key).text(0)
    assert "fit" not in _grid_item(dock, "A").text(0)
    assert "saved fit" not in dock.item_for_key(key).toolTip(0)


def test_context_actions_remove_lines_and_grids(dock):
    session, dock = dock
    dock.remove_line_action("raw/FILE__001.DZT", confirm=False)
    assert "raw/FILE__001.DZT" not in session.keys()  # noqa: SIM118 -- SiteSession.keys(), not a dict
    # A grid that still has lines goes, and takes them with it (#31).
    dock.remove_grid_action("A", confirm=False)
    assert session.site.grids == []
    assert session.keys() == []


def test_closing_the_site_empties_the_tree(dock):
    session, dock = dock
    session.close_site()
    assert dock.tree.topLevelItemCount() == 0
    assert dock.status.text() == "no site open"


def test_plugin_wires_the_dock_and_file_actions(fake_iface, tmp_path):
    import nsgeo_qgis

    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    assert plugin.survey_dock in fake_iface.docks
    assert plugin.survey_dock.allowedAreas() & Qt.DockWidgetArea.LeftDockWidgetArea
    # I1: Task 15's entire profile-dock construction block in `initGui`
    # (and its teardown in `unload`) had no assertion at all -- deleting
    # the four lines that build, wire, add and track `ProfileDock`, or the
    # `for dock in self.docks: ...` teardown loop, both left the full
    # 258-test suite green. The plugin could ship with no profile dock at
    # all and nothing would notice.
    assert plugin.profile_dock in fake_iface.docks
    plugin.session.new_site(tmp_path)
    plugin.session.add_grid(GRID)
    assert plugin.site_files.save_with_prompt() is True
    assert not plugin.session.dirty
    plugin.unload()
    assert plugin.survey_dock is None
    assert fake_iface.docks == [] and plugin.profile_dock is None


# ---- additional coverage: the "Get these right" requirements and the
# signal/slot failure-path hazard (see the module docstring in survey_dock.py
# and plugin.py) that the brief's own test list does not exercise. ----------


def test_time_triggered_lines_appear_in_the_tree_marked_not_omitted(dock, tmp_path):
    # GridPlacement.distance_along raises ValueError for a time-triggered
    # acquisition (traces_per_metre <= 0). Such a line has no geometry, but
    # it is still part of the site: it must show up here, distinguishable
    # from a placeable line, rather than silently vanishing from the tree
    # or taking the whole rebuild down with it.
    session, dock = dock
    p = synthetic_dzt(tmp_path / "raw", "FILE__TIME.DZT", traces_per_metre=0.0)
    line = Line.open(p, GridPlacement("A", "y", 2.0, 0.0, 1, p.stem))
    session.add_lines([line])
    grid_item = dock.tree.topLevelItem(0).child(0)
    assert grid_item.childCount() == 4  # not omitted
    item = dock.item_for_key("raw/FILE__TIME.DZT")
    assert item is not None
    assert "unplaced" in item.text(0)


def test_rebuild_survives_an_unexpected_error_and_leaves_an_honest_empty_tree(dock, monkeypatch):
    # A signal handler's exception never reaches whatever emitted the
    # signal (PyQt prints it to stderr and emit() returns as if nothing
    # happened), so rebuild() must catch its own failures: a half-built
    # tree would look complete and be silently wrong, which is worse than
    # an obviously empty one with a visible error.
    session, dock = dock

    def boom(_line):
        raise RuntimeError("simulated bug while building a line item")

    monkeypatch.setattr(dock, "_line_item", boom)
    session.add_grid(Grid("C", (0.0, 0.0), 0.0, 1.0, 1.0, "EPSG:32616", 0.5))
    assert dock.tree.topLevelItemCount() == 0
    assert "error" in dock.status.text().lower()


def test_remove_line_action_reraises_rather_than_silently_dropping_a_missing_key(dock):
    # Symmetric with remove_grid_action's already-tested ValueError path:
    # a programmatic caller (confirm=False) must see the failure, not have
    # it disappear along with the (nonexistent) line.
    session, dock = dock
    with pytest.raises(KeyError):
        dock.remove_line_action("raw/NOPE.DZT", confirm=False)


def test_new_site_reports_unexpected_errors_without_crashing_or_losing_state(
    fake_iface, tmp_path, monkeypatch
):
    import nsgeo_qgis

    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    monkeypatch.setattr(
        QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(tmp_path))
    )

    def boom(*_a, **_k):
        raise OSError("simulated read-only filesystem")

    monkeypatch.setattr(plugin.session, "new_site", boom)
    plugin.site_files.new_site()  # must not raise: this is a QAction.triggered slot
    assert not plugin.session.is_open
    item = fake_iface.messageBar().currentItem()
    assert item is not None and "simulated read-only filesystem" in item.text()
    plugin.unload()


def test_save_with_prompt_reports_unexpected_errors_and_keeps_the_site_dirty(
    fake_iface, tmp_path, monkeypatch, answer_modal
):
    import nsgeo_qgis

    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    plugin.session.new_site(tmp_path)
    plugin.session.add_grid(GRID)
    assert plugin.session.dirty

    def boom(**_kw):
        raise OSError("simulated disk-full error")

    monkeypatch.setattr(plugin.session, "save", boom)
    assert plugin.site_files.save_with_prompt() is False
    assert plugin.session.dirty  # never silently marked clean on a failed save
    item = fake_iface.messageBar().currentItem()
    assert item is not None and "simulated disk-full error" in item.text()
    # The site is still dirty, so unload() asks Save or Discard; the
    # test_unload_* tests below pin that prompt. Discard it here: without
    # unload() the site's layers stay in the project and steer later tests
    # (#270: a Grid dialog in another file opened on this test's `grids`).
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
    plugin.unload()


def test_unload_releases_every_toolbar_and_menu_action(fake_iface, qgis_app):
    # Task 5 fixed this leak for the menu's About action (removePluginMenu
    # alone drops the Python reference but never deletes the underlying
    # QAction). The toolbar actions this task adds are not children of the
    # toolbar itself (QToolBar.addAction does not reparent), so unload()
    # must deleteLater() each of them explicitly too, not just tear down
    # the toolbar that displayed them.
    #
    # Asserting only that the bookkeeping lists end up empty would stay
    # green even if the deleteLater() calls themselves were deleted --
    # deleteLater() is deferred, and (measured directly) a plain
    # processEvents() does not dispatch a DeferredDelete event; only
    # sendPostedEvents(None, QEvent.DeferredDelete) forces it through so
    # sip.isdeleted() can tell "scheduled" apart from "actually deleted".
    import nsgeo_qgis

    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    assert plugin.toolbar_actions and plugin.menu_actions
    assert plugin.act_new is not None
    toolbar_action = plugin.toolbar_actions[0]
    menu_action = plugin.menu_actions[0]

    plugin.unload()
    qgis_app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    assert plugin.toolbar_actions == []
    assert plugin.menu_actions == []
    assert plugin.act_new is None
    assert sip.isdeleted(toolbar_action)
    assert sip.isdeleted(menu_action)


def test_line_velocity_requested_is_wired_and_reports_a_line_that_cannot_be_found(fake_iface):
    # Finding 2 (review round 1): this signal was emitted by the context
    # menu's "Set velocity override..." action but never connected to
    # anything -- a permanent, silent no-op with no message, no log line,
    # nothing. Now routed to open_velocity_dialog, which says so when the
    # key it was handed names no line (here: no site is open at all).
    import nsgeo_qgis

    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    plugin.survey_dock.line_velocity_requested.emit("raw/FILE__001.DZT")
    item = fake_iface.messageBar().currentItem()
    assert item is not None and item.text() == "no site is open"
    plugin.unload()


def test_unload_does_not_offer_a_cancel_that_would_be_ignored(fake_iface, tmp_path, answer_modal):
    # Finding 1 (review round 1): unload() cannot veto QGIS unloading the
    # plugin, so a "Save / Discard / Cancel" prompt whose Cancel answer
    # is then silently discarded would let a user press a button labelled
    # Cancel and lose the site anyway. Pin the button set directly rather
    # than trust that no one re-adds Cancel later.
    import nsgeo_qgis

    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    plugin.session.new_site(tmp_path)
    plugin.session.add_grid(GRID)
    assert plugin.session.dirty

    calls = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
    plugin.unload()

    assert len(calls) == 1
    buttons = calls[0][0][3]
    assert buttons & QMessageBox.StandardButton.Save
    assert buttons & QMessageBox.StandardButton.Discard
    assert not (buttons & QMessageBox.StandardButton.Cancel)
    assert plugin.survey_dock is None  # unload proceeded regardless of the answer


def _dismissed_by(buttons, dismiss):
    """Show a real QMessageBox with `buttons`, try to `dismiss` it, and
    return (still showing, the button Qt answered with)."""
    box = QMessageBox(QMessageBox.Icon.Question, "Unsaved changes", "Save?", buttons)
    box.show()
    QApplication.processEvents()
    dismiss(box)
    QTest.qWait(300)  # margin: on macOS Esc animates the escape button's click
    still_showing = box.isVisible()
    answer = box.standardButton(box.clickedButton()) if box.clickedButton() else None
    box.done(0)
    box.deleteLater()
    return still_showing, answer


def _press_escape(box):
    QTest.keyClick(box, Qt.Key.Key_Escape)


def _close_window(box):
    box.close()


@pytest.mark.parametrize("dismiss", [_press_escape, _close_window], ids=["escape", "close"])
def test_only_the_unload_prompt_cannot_be_dismissed(fake_iface, tmp_path, answer_modal, dismiss):
    # #24, decided: the unload Save|Discard prompt has no escape button, so
    # Esc and the window close button do nothing there. Deliberately: QGIS
    # unloads the plugin whatever the answer, and an Esc that silently
    # meant Discard would throw away work on a reflex keypress. New and
    # Open keep Cancel, and Qt uses it as their escape button, so
    # dismissing those prompts cancels the action. Pinned on the button
    # sets each caller really passes, shown in a real QMessageBox.
    import nsgeo_qgis

    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    plugin.session.new_site(tmp_path)
    plugin.session.add_grid(GRID)
    calls = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Cancel)
    plugin.site_files.new_site()
    plugin.site_files.open_site()
    plugin.unload()
    assert len(calls) == 3  # New, Open, unload: each asked exactly once
    new_buttons, open_buttons, unload_buttons = (args[3] for args, _ in calls)

    assert _dismissed_by(unload_buttons, dismiss) == (True, None)
    for buttons in (new_buttons, open_buttons):
        assert _dismissed_by(buttons, dismiss) == (False, QMessageBox.StandardButton.Cancel)


def test_unload_saves_a_dirty_site_when_the_user_chooses_save(fake_iface, tmp_path, answer_modal):
    import nsgeo_qgis

    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    plugin.session.new_site(tmp_path)
    plugin.session.add_grid(GRID)
    session = plugin.session  # plugin.session is None after unload(); keep our own handle
    assert session.dirty

    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Save)
    plugin.unload()

    assert not session.dirty
    assert plugin.session is None


def test_unload_warns_explicitly_when_the_chosen_save_then_fails(
    fake_iface, tmp_path, answer_modal, monkeypatch
):
    # Finding 1's other half: Save was chosen, but the save itself fails.
    # unload() cannot retry or abort at that point (QGIS is unloading the
    # plugin regardless), so the failure must be reported as data loss,
    # not merely as "could not save the site" -- a message identical to
    # save_with_prompt()'s normal failure message would not tell the user
    # their edits are gone rather than merely unsaved-for-now.
    import nsgeo_qgis

    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    plugin.session.new_site(tmp_path)
    plugin.session.add_grid(GRID)

    def boom(**_kw):
        raise OSError("simulated disk-full error")

    monkeypatch.setattr(plugin.session, "save", boom)
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Save)
    plugin.unload()  # must not raise or hang despite the failed save

    assert plugin.survey_dock is None  # unload still proceeded
    item = fake_iface.messageBar().currentItem()
    assert item is not None and "unsaved changes will be lost" in item.text()


# ---- final review, C4: "New site" and "Open site" must protect unsaved
# work the way unload() already does. Deleting each of their
# `if self.session.dirty and not self.save_with_prompt(ask_first=True)`
# guards left the whole qgis tier green at 357 passed, and so did
# deleting save_with_prompt()'s own `allow_cancel and answer == Cancel ->
# return False`. open_site() had no test at all; new_site()'s one test ran
# against a clean session, so the guard short-circuited before it was ever
# exercised. What is lost is grids, line placements and processing stacks
# -- the survey source of truth. Six tests, mirroring the unload trio
# above: Cancel aborts, Discard proceeds without saving, Save writes
# first. -------------------------------------------------------------


def _plugin_with_a_dirty_site(fake_iface, root):
    """The unload trio's own setup, factored out: a plugin with a real
    site open and one unsaved grid in it."""
    import nsgeo_qgis

    root.mkdir(parents=True, exist_ok=True)
    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    plugin.session.new_site(root)  # writes survey.nsgeo.json with no grids
    plugin.session.add_grid(GRID)
    assert plugin.session.dirty
    return plugin


def _grid_ids_on_disk(root):
    return [g["id"] for g in json.loads((root / SURVEY_FILE).read_text())["grids"]]


def test_new_site_cancelled_leaves_the_dirty_site_exactly_as_it_was(
    fake_iface, tmp_path, answer_modal
):
    plugin = _plugin_with_a_dirty_site(fake_iface, tmp_path)
    calls = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Cancel)

    plugin.site_files.new_site()

    # Cancel means cancel: the same site is still open, still dirty, still
    # holding the grid that made it dirty, and nothing was written.
    assert plugin.session.root == tmp_path.resolve()
    assert plugin.session.dirty
    assert [g.id for g in plugin.session.site.grids] == ["A"]
    assert _grid_ids_on_disk(tmp_path) == []
    # And the folder chooser was never reached. That assertion is free
    # rather than absent: conftest's `_no_unhandled_modals` turns an
    # unexpected `QFileDialog.getExistingDirectory` into an AssertionError,
    # and new_site() calls it outside its own try/except, so a guard that
    # let execution through would come straight back out of the call above
    # instead of being caught and reported as "could not create the new
    # site".
    assert len(calls) == 1
    buttons = calls[0][0][3]
    assert buttons & QMessageBox.StandardButton.Save
    assert buttons & QMessageBox.StandardButton.Discard
    # Unlike unload()'s prompt (pinned above as *not* offering Cancel),
    # this one genuinely can abort its own action, so Cancel belongs here.
    assert buttons & QMessageBox.StandardButton.Cancel
    plugin.unload()


def test_new_site_discarding_abandons_the_old_site_without_saving_it(
    fake_iface, tmp_path, monkeypatch, answer_modal
):
    plugin = _plugin_with_a_dirty_site(fake_iface, tmp_path / "first")
    fresh = tmp_path / "second"
    fresh.mkdir()
    monkeypatch.setattr(
        QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(fresh))
    )
    calls = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)

    plugin.site_files.new_site()

    assert len(calls) == 1
    assert plugin.session.root == fresh.resolve()
    assert [g.id for g in plugin.session.site.grids] == []
    # Discard has to mean discard just as literally as Cancel means
    # cancel: the abandoned site must not have been quietly saved on the
    # way out.
    assert _grid_ids_on_disk(tmp_path / "first") == []
    plugin.unload()


def test_new_site_saves_the_old_site_first_when_the_user_chooses_save(
    fake_iface, tmp_path, monkeypatch, answer_modal
):
    plugin = _plugin_with_a_dirty_site(fake_iface, tmp_path / "first")
    fresh = tmp_path / "second"
    fresh.mkdir()
    monkeypatch.setattr(
        QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(fresh))
    )
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Save)

    plugin.site_files.new_site()

    assert plugin.session.root == fresh.resolve()
    # The grid reached disk before the switch, not after it: the old
    # session object is gone by now, so this is the only place it could
    # have been written.
    assert _grid_ids_on_disk(tmp_path / "first") == ["A"]
    plugin.unload()


def test_open_site_cancelled_leaves_the_dirty_site_exactly_as_it_was(
    fake_iface, tmp_path, answer_modal
):
    plugin = _plugin_with_a_dirty_site(fake_iface, tmp_path / "first")
    other = SiteSession()
    (tmp_path / "second").mkdir()
    other.new_site(tmp_path / "second")
    calls = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Cancel)

    plugin.site_files.open_site()

    assert plugin.session.root == (tmp_path / "first").resolve()
    assert plugin.session.dirty
    assert [g.id for g in plugin.session.site.grids] == ["A"]
    assert _grid_ids_on_disk(tmp_path / "first") == []
    # As in the new_site case above: `QFileDialog.getOpenFileName` is
    # forbidden by default in this tier, so "the file chooser was never
    # reached" is asserted by the call not raising.
    assert len(calls) == 1
    buttons = calls[0][0][3]
    assert buttons & QMessageBox.StandardButton.Save
    assert buttons & QMessageBox.StandardButton.Discard
    assert buttons & QMessageBox.StandardButton.Cancel
    plugin.unload()


def test_open_site_discarding_abandons_the_old_site_without_saving_it(
    fake_iface, tmp_path, monkeypatch, answer_modal
):
    plugin = _plugin_with_a_dirty_site(fake_iface, tmp_path / "first")
    other = SiteSession()
    (tmp_path / "second").mkdir()
    other.new_site(tmp_path / "second")
    target = tmp_path / "second" / SURVEY_FILE
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(target), ""))
    )
    calls = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)

    plugin.site_files.open_site()

    assert len(calls) == 1
    assert plugin.session.root == (tmp_path / "second").resolve()
    assert _grid_ids_on_disk(tmp_path / "first") == []
    plugin.unload()


def test_opening_a_project_with_a_refused_setting_turns_the_step_off_and_says_so(
    fake_iface, tmp_path, monkeypatch, message_log
):
    import nsgeo_qgis

    session = SiteSession()
    session.new_site(tmp_path)
    session.add_grid(GRID)
    dzt = synthetic_dzt(tmp_path / "raw", "FILE__001.DZT")
    session.add_lines([Line.open(dzt, GridPlacement("A", "y", 0.0, 0.0, 1, dzt.stem))])
    session.save()
    target = tmp_path / SURVEY_FILE
    doc = json.loads(target.read_text())
    doc["lines"][0]["stack"] = [
        {"step": "dewow", "params": {}},
        {"step": "gain_agc", "params": {"eps": 0}},
    ]
    target.write_text(json.dumps(doc))
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(target), ""))
    )
    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()

    plugin.site_files.open_site()

    assert plugin.session.site is not None
    (key,) = plugin.session.site.stacks
    entries = plugin.session.stack_for(key).entries
    assert [on for _, on in entries] == [True, False]
    assert any(
        "FILE__001.DZT (grid A): Automatic gain control is turned off. Its Epsilon was 0" in m
        for m in message_log
    )
    assert (
        "1 processing step in this project had settings that cannot work. "
        "It was turned off, reset or removed; the nsgeo log says what changed."
    ) in message_log
    assert not plugin.session.dirty
    plugin.unload()


def test_open_site_saves_the_old_site_first_when_the_user_chooses_save(
    fake_iface, tmp_path, monkeypatch, answer_modal
):
    plugin = _plugin_with_a_dirty_site(fake_iface, tmp_path / "first")
    other = SiteSession()
    (tmp_path / "second").mkdir()
    other.new_site(tmp_path / "second")
    target = tmp_path / "second" / SURVEY_FILE
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(target), ""))
    )
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Save)

    plugin.site_files.open_site()

    assert plugin.session.root == (tmp_path / "second").resolve()
    assert _grid_ids_on_disk(tmp_path / "first") == ["A"]
    plugin.unload()


# ---- final review, I8: the survey tree's context menu was dead to the
# suite. `menu.exec` could be replaced with `pass` and all 364 tests
# passed, so which actions appear for a site, a grid or a line, and the
# lambda wiring each one to its slot, were unverified -- the same defect
# class as this branch's own "menu whose entire click path was dead while
# 22 tests passed", except that here the path was never even entered.
# Both destructive confirmations survived removal too (364 passed each):
# every existing test calls remove_line_action/remove_grid_action with
# confirm=False, which bypasses the gate outright, so answering anything
# but Yes still removed the line -- and session.remove_line drops the
# line's processing stack with it. ------------------------------------


def _action(menu, text):
    return next(a for a in menu.actions() if a.text() == text)


def _texts(menu):
    return [a.text() for a in menu.actions() if not a.isSeparator()]


_BULK = ("Apply preset", "Apply steps", "Set velocity for", "Clear velocity")


def _texts_before_bulk(menu):
    """`_texts` without the bulk items (#58), for tests that pin the older ones."""
    return [t for t in _texts(menu) if not t.startswith(_BULK)]


def _right_click(dock, item):
    """Right-click `item` (or empty space, for None) and return the menu
    that was built for it.

    Goes through the real `customContextMenuRequested` signal rather than
    calling the slot, so the connection is pinned too; the caller must
    have installed `answer_modal(QMenu, "exec", None)` first, since this
    tier forbids the real `QMenu.exec` (it would block forever offscreen).
    """
    if item is not None:
        _unfold(item)
    pos = dock.tree.visualItemRect(item).center() if item is not None else QPoint(0, 10_000)
    dock.tree.customContextMenuRequested.emit(pos)
    return dock.context_menu


def test_the_context_menu_offers_the_right_actions_for_each_kind_of_item(
    dock, answer_modal, message_log
):
    session, dock = dock
    exec_calls = answer_modal(QMenu, "exec", None)
    root = dock.tree.topLevelItem(0)
    grid_item, line_item = root.child(0), root.child(0).child(0)
    menu = dock.context_menu

    assert _texts(_right_click(dock, root)) == ["Add grid…"]
    # Empty space below the tree is the site's menu too -- there is
    # nowhere else to reach "Add grid…" from when the site has no grids.
    assert _texts(_right_click(dock, None)) == ["Add grid…"]

    assert _texts(_right_click(dock, grid_item)) == [
        "Edit grid…",
        "Edit lines…",
        "Add GPR data…",
        "Set velocity…",
        "Remove grid",
    ]
    assert menu.actions()[-2].isSeparator()  # the destructive one stands apart

    assert _texts(_right_click(dock, line_item)) == [
        "Open",
        "Edit line…",
        "Set velocity override…",
        "Move to grid",
        "Remove line from site",
    ]
    assert menu.actions()[-2].isSeparator()

    # exec() was actually reached, at the right place, once per
    # right-click: replacing it with `pass` leaves the menu built and
    # correct but never shown, which is exactly how this path stayed dead.
    assert len(exec_calls) == 4
    assert exec_calls[-1][0] == (
        dock.tree.viewport().mapToGlobal(dock.tree.visualItemRect(line_item).center()),
    )
    # One menu throughout, not one per right-click (see its comment in
    # __init__), and nothing was swallowed: _on_context_menu wraps its
    # whole body in `except Exception -> _log`, so a failure in there --
    # including this tier's own forbidden-modal AssertionError -- would be
    # written to the message log instead of reaching this test.
    assert dock.context_menu is menu
    assert message_log == []


def test_every_context_menu_action_is_wired_to_the_slot_it_names(dock, answer_modal, message_log):
    session, dock = dock
    answer_modal(QMenu, "exec", None)
    # Both destructive actions are triggered for real below; No is the
    # answer, so this test proves the wiring and the next two prove the
    # gate.
    questions = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.No)
    root = dock.tree.topLevelItem(0)
    grid_item, line_item = root.child(0), root.child(0).child(0)
    key = dock.key_of(line_item)
    fired: list[tuple[str, object]] = []
    dock.add_grid_requested.connect(lambda: fired.append(("add_grid", None)))
    dock.edit_grid_requested.connect(lambda g: fired.append(("edit_grid", g)))
    dock.import_requested.connect(lambda g: fired.append(("import", g)))
    dock.grid_velocity_requested.connect(lambda g: fired.append(("grid_velocity", g)))
    dock.line_velocity_requested.connect(lambda k: fired.append(("line_velocity", k)))

    _action(_right_click(dock, root), "Add grid…").trigger()
    menu = _right_click(dock, grid_item)
    for text in ("Edit grid…", "Add GPR data…", "Set velocity…", "Remove grid"):
        _action(menu, text).trigger()
    menu = _right_click(dock, line_item)
    for text in ("Open", "Set velocity override…", "Remove line from site"):
        _action(menu, text).trigger()

    assert fired == [
        ("add_grid", None),
        ("edit_grid", "A"),
        ("import", "A"),
        ("grid_velocity", "A"),
        ("line_velocity", key),
    ]
    assert session.current_key == key  # "Open" went through _open_line
    assert len(questions) == 2  # "Remove grid" and "Remove line from site"
    assert [g.id for g in session.site.grids] == ["A"]
    assert key in session.keys()  # noqa: SIM118 -- SiteSession.keys(), not a dict
    assert message_log == []


def test_removing_a_line_from_the_menu_takes_no_for_an_answer(dock, answer_modal, message_log):
    session, dock = dock
    key = "raw/FILE__001.DZT"
    session.append_step(key, build_step("dewow"))
    answer_modal(QMenu, "exec", None)
    no = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.No)

    _action(_right_click(dock, dock.item_for_key(key)), "Remove line from site").trigger()

    assert len(no) == 1
    assert key in session.keys()  # noqa: SIM118 -- SiteSession.keys(), not a dict
    # The stack matters as much as the line: session.remove_line() drops
    # the line's processing stack with it, and a stack is authored work
    # that nothing else on disk holds until the next save.
    assert [entry[0].name for entry in session.stack_for(key).entries] == ["dewow"]
    assert message_log == []

    # ...and Yes still removes it, so the assertions above are about the
    # answer rather than about the action never doing anything.
    yes = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    _action(_right_click(dock, dock.item_for_key(key)), "Remove line from site").trigger()
    assert len(yes) == 1
    assert key not in session.keys()  # noqa: SIM118 -- SiteSession.keys(), not a dict
    assert key not in session.site.stacks


def test_removing_a_grid_from_the_menu_takes_no_for_an_answer(dock, answer_modal, message_log):
    session, dock = dock
    session.add_grid(Grid("B", (0.0, 0.0), 0.0, 1.0, 1.0, "EPSG:32616", 0.5))
    answer_modal(QMenu, "exec", None)
    no = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.No)
    b_item = dock.tree.topLevelItem(0).child(1)
    assert dock.grid_id_of(b_item) == "B"

    _action(_right_click(dock, b_item), "Remove grid").trigger()

    assert len(no) == 1
    assert [g.id for g in session.site.grids] == ["A", "B"]
    assert message_log == []

    yes = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    b_item = dock.tree.topLevelItem(0).child(1)
    _action(_right_click(dock, b_item), "Remove grid").trigger()
    assert len(yes) == 1
    assert [g.id for g in session.site.grids] == ["A"]


# ---- #31: remove many lines at once, and a grid that still has lines ------
# Reported from the M7 walkthrough: removing a 40-line grid took 40
# separate confirmations. Whatever goes, the one confirmation has to say
# exactly what, and that the radar files themselves are left alone.

KEYS = [f"raw/FILE__00{i}.DZT" for i in (1, 2, 3)]


def _select(dock, *items):
    dock.tree.clearSelection()
    for item in items:
        item.setSelected(True)


def _grid_item(dock, grid_id):
    root = dock.tree.topLevelItem(0)
    return next(
        root.child(i) for i in range(root.childCount()) if dock.grid_id_of(root.child(i)) == grid_id
    )


def _add_grid_b_with_a_line(session, tmp_path):
    session.add_grid(Grid("B", (600.0, 700.0), 0.0, 5.0, 11.0, "EPSG:32616", 0.5))
    p = synthetic_dzt(tmp_path / "raw", "FILE__009.DZT")
    session.add_lines([Line.open(p, GridPlacement("B", "y", 0.0, 0.0, 1, p.stem))])
    return "raw/FILE__009.DZT"


def _press(dock, key):
    QTest.keyClick(dock.tree, key)


def test_the_tree_selects_many_items_at_once(dock):
    session, dock = dock
    assert dock.tree.selectionMode() == QAbstractItemView.SelectionMode.ExtendedSelection


def test_ctrl_and_shift_clicks_select_lines_without_opening_them(dock, message_log):
    session, dock = dock
    first, second, third = (dock.item_for_key(k) for k in KEYS)

    _click(dock, first)
    assert session.current_key == KEYS[0]

    # Building a selection must not load every file it touches: opening a
    # line reads its DZT, and the open line is what the profile shows.
    _click(dock, third, Qt.KeyboardModifier.ControlModifier)
    assert {dock.key_of(i) for i in dock.tree.selectedItems()} == {KEYS[0], KEYS[2]}
    assert session.current_key == KEYS[0]

    _click(dock, first)  # a plain click starts over with just that line
    _click(dock, third, Qt.KeyboardModifier.ShiftModifier)
    assert {dock.key_of(i) for i in dock.tree.selectedItems()} == set(KEYS)
    assert session.current_key == KEYS[0]

    _click(dock, second)  # ...and a plain click inside a selection opens that line
    assert [dock.key_of(i) for i in dock.tree.selectedItems()] == [KEYS[1]]
    assert session.current_key == KEYS[1]
    assert message_log == []


def test_delete_removes_every_selected_line_after_one_confirmation(dock, answer_modal):
    session, dock = dock
    for key in KEYS:
        session.append_step(key, build_step("dewow"))
    _select(dock, dock.item_for_key(KEYS[0]), dock.item_for_key(KEYS[2]))

    no = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.No)
    _press(dock, Qt.Key.Key_Delete)
    assert len(no) == 1
    assert session.keys() == KEYS

    yes = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    _press(dock, Qt.Key.Key_Delete)

    assert len(yes) == 1
    text = yes[0][0][2]
    assert "2 lines" in text and KEYS[0] in text and KEYS[2] in text
    assert KEYS[1] not in text
    assert session.keys() == [KEYS[1]]
    assert list(session.site.stacks) == [KEYS[1]]


def test_backspace_removes_the_selection_too(dock, answer_modal):
    # A Mac keyboard's "delete" key sends Backspace.
    session, dock = dock
    _select(dock, dock.item_for_key(KEYS[1]))
    yes = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    _press(dock, Qt.Key.Key_Backspace)
    assert len(yes) == 1
    assert KEYS[1] not in session.keys()  # noqa: SIM118 -- SiteSession.keys(), not a dict


def test_delete_with_nothing_removable_selected_asks_nothing(dock):
    # The site row is not removable; nothing selected is nothing to do.
    # Either would raise here if it reached a prompt: this tier forbids
    # an unanswered QMessageBox.question.
    session, dock = dock
    _select(dock, dock.tree.topLevelItem(0))
    _press(dock, Qt.Key.Key_Delete)
    dock.tree.clearSelection()
    _press(dock, Qt.Key.Key_Delete)
    assert session.keys() == KEYS


def test_the_tree_keeps_delete_from_an_application_shortcut(dock):
    # QGIS binds keys of its own; a ShortcutOverride the tree accepts is
    # what makes Delete reach the tree instead of whatever QGIS action
    # shares the key while the tree has focus.
    session, dock = dock
    for key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
        event = QKeyEvent(QEvent.Type.ShortcutOverride, key, Qt.KeyboardModifier.NoModifier)
        event.setAccepted(False)
        QApplication.sendEvent(dock.tree, event)
        assert event.isAccepted()
    # ...but only the bare key: Ctrl+Delete is still QGIS's to have.
    event = QKeyEvent(
        QEvent.Type.ShortcutOverride, Qt.Key.Key_Delete, Qt.KeyboardModifier.ControlModifier
    )
    event.setAccepted(False)
    QApplication.sendEvent(dock.tree, event)
    assert not event.isAccepted()


def test_removing_a_grid_names_its_lines_and_takes_them_with_it(dock, answer_modal, message_log):
    session, dock = dock
    answer_modal(QMenu, "exec", None)
    yes = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)

    _action(_right_click(dock, _grid_item(dock, "A")), "Remove grid").trigger()

    assert len(yes) == 1
    text = yes[0][0][2]
    assert "grid A and its 3 lines" in text
    assert "radar files" in text and "not touched" in text
    assert "until you choose Save site" in text
    assert session.site.grids == []
    assert session.keys() == []
    assert message_log == []


def test_the_menu_on_a_selection_offers_one_removal_for_all_of_it(dock, answer_modal, message_log):
    session, dock = dock
    answer_modal(QMenu, "exec", None)
    first, second = dock.item_for_key(KEYS[0]), dock.item_for_key(KEYS[1])
    _select(dock, first, second)

    menu = _right_click(dock, first)
    assert _texts_before_bulk(menu) == [
        "Edit 2 lines…",
        "Move 2 lines to grid",
        "Remove 2 lines from site",
    ]
    assert menu.actions()[-2].isSeparator()  # the destructive one stands apart

    yes = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    _action(menu, "Remove 2 lines from site").trigger()
    assert len(yes) == 1
    assert session.keys() == [KEYS[2]]
    assert message_log == []


def test_right_clicking_outside_the_selection_gets_that_items_own_menu(dock, answer_modal):
    session, dock = dock
    answer_modal(QMenu, "exec", None)
    _select(dock, dock.item_for_key(KEYS[0]), dock.item_for_key(KEYS[1]))
    assert _texts(_right_click(dock, dock.item_for_key(KEYS[2]))) == [
        "Open",
        "Edit line…",
        "Set velocity override…",
        "Move to grid",
        "Remove line from site",
    ]


def test_a_shift_range_across_grids_removes_lines_never_the_grid_it_crosses(
    dock, tmp_path, answer_modal
):
    # A Shift-range from grid A into grid B sweeps up grid B's own row on
    # the way. Removing a grid deletes its geometry as well as its lines,
    # so a selection holding any line removes lines only: a grid goes only
    # when nothing but grids is selected.
    session, dock = dock
    b_key = _add_grid_b_with_a_line(session, tmp_path)
    _click(dock, dock.item_for_key(KEYS[1]))
    _click(dock, dock.item_for_key(b_key), Qt.KeyboardModifier.ShiftModifier)
    assert _grid_item(dock, "B").isSelected()  # the hazard this test is about
    yes = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)

    _press(dock, Qt.Key.Key_Delete)

    text = yes[0][0][2]
    assert "3 lines" in text and "grid" not in text
    assert [g.id for g in session.site.grids] == ["A", "B"]
    assert session.keys() == [KEYS[0]]


def test_a_shift_click_with_nothing_selected_never_takes_a_grid(dock, answer_modal):
    # From a fresh tree the range runs from the site row down, through
    # grid A's row, to the clicked line.
    session, dock = dock
    dock.tree.clearSelection()
    _click(dock, dock.item_for_key(KEYS[0]), Qt.KeyboardModifier.ShiftModifier)
    yes = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)

    _press(dock, Qt.Key.Key_Delete)

    assert [g.id for g in session.site.grids] == ["A"]
    assert KEYS[0] not in session.keys()  # noqa: SIM118 -- SiteSession.keys(), not a dict
    assert len(session.keys()) == 2
    assert len(yes) == 1


def test_selected_grids_go_together_with_all_their_lines(dock, tmp_path, answer_modal):
    session, dock = dock
    _add_grid_b_with_a_line(session, tmp_path)
    _select(dock, _grid_item(dock, "A"), _grid_item(dock, "B"))
    answer_modal(QMenu, "exec", None)
    menu = _right_click(dock, _grid_item(dock, "A"))
    assert _texts(menu) == ["Remove 2 grids and their lines from site"]
    yes = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)

    _action(menu, "Remove 2 grids and their lines from site").trigger()

    text = yes[0][0][2]
    assert "grid A and its 3 lines" in text and "grid B and its 1 line" in text
    assert session.site.grids == []
    assert session.keys() == []


def test_ctrl_click_with_nothing_selected_selects_without_opening(dock, message_log):
    # The state a user starts in: a site just opened, or a removal just
    # done. A Ctrl-click there must start a selection, not open the line
    # (and opening it then let the held Ctrl toggle it straight back out).
    session, dock = dock
    dock.tree.clearSelection()
    _click(dock, dock.item_for_key(KEYS[1]), Qt.KeyboardModifier.ControlModifier)
    _click(dock, dock.item_for_key(KEYS[2]), Qt.KeyboardModifier.ControlModifier)
    assert [dock.key_of(i) for i in dock.tree.selectedItems()] == [KEYS[1], KEYS[2]]
    assert session.current_key is None
    assert message_log == []


def test_a_line_opened_while_ctrl_is_held_is_selected_not_toggled(dock):
    # Opening a line from elsewhere (the map) moves the tree to it; a
    # modifier key still held at that moment must not turn that move into
    # a toggle that leaves the opened line unselected. The Ctrl press is a
    # real key event: Qt reads the held modifiers from its own C++ state,
    # which patching QApplication.keyboardModifiers from Python never
    # reaches.
    session, dock = dock
    # Already selected, next to another selected line: a toggle would
    # deselect the opened line and leave the other one.
    _select(dock, dock.item_for_key(KEYS[0]), dock.item_for_key(KEYS[2]))
    QTest.keyPress(dock.tree, Qt.Key.Key_Control, Qt.KeyboardModifier.ControlModifier)
    try:
        session.open_line(KEYS[2])
        selected = [dock.key_of(i) for i in dock.tree.selectedItems()]
    finally:
        QTest.keyRelease(dock.tree, Qt.Key.Key_Control)
    assert selected == [KEYS[2]]


def test_a_plain_click_on_a_gpr_line_grid_or_cut_announces_gpr(dock):
    session, dock = dock
    session.add_cut("A", _CUT)
    heard = []
    dock.gpr_item_clicked.connect(lambda: heard.append(1))
    _click(dock, dock.item_for_key(KEYS[0]))
    assert len(heard) == 1
    _click(dock, _grid_item(dock, "A"))
    assert len(heard) == 2
    cuts_item = _grid_item(dock, "A").child(0)
    assert dock.kind_of(cuts_item.child(0)) == "cut"
    _click(dock, cuts_item.child(0))
    assert len(heard) == 3


def test_a_mag_row_or_the_site_row_does_not_announce_gpr(mag_dock):
    session, dock = mag_dock
    heard = []
    dock.gpr_item_clicked.connect(lambda: heard.append(1))
    grids = _mag_items(dock)
    _click(dock, grids["M2"])
    _click(dock, grids["M1"].child(0))
    _click(dock, dock.tree.topLevelItem(0))
    assert heard == []


def test_a_ctrl_click_announces_nothing(dock):
    session, dock = dock
    heard = []
    dock.gpr_item_clicked.connect(lambda: heard.append(1))
    QTest.keyPress(dock.tree, Qt.Key.Key_Control, Qt.KeyboardModifier.ControlModifier)
    try:
        _click(dock, dock.item_for_key(KEYS[1]), Qt.KeyboardModifier.ControlModifier)
    finally:
        QTest.keyRelease(dock.tree, Qt.Key.Key_Control)
    assert heard == []


def test_right_clicking_the_site_row_in_a_selection_still_offers_add_grid(dock, answer_modal):
    session, dock = dock
    answer_modal(QMenu, "exec", None)
    root = dock.tree.topLevelItem(0)
    _select(dock, root, dock.item_for_key(KEYS[0]), dock.item_for_key(KEYS[1]))
    assert _texts(_right_click(dock, root)) == ["Add grid…"]


def test_a_long_selection_is_summarised_not_listed_in_full(dock, tmp_path, answer_modal):
    session, dock = dock
    extra = []
    for i in range(12):
        p = synthetic_dzt(tmp_path / "raw", f"EXTRA_{i:02d}.DZT")
        extra.append(Line.open(p, GridPlacement("A", "y", 2.0 + i * 0.5, 0.0, 1, p.stem)))
    session.add_lines(extra)
    keys = session.keys()
    _select(dock, *(dock.item_for_key(k) for k in keys))
    yes = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)

    _press(dock, Qt.Key.Key_Delete)

    text = yes[0][0][2]
    assert "15 lines" in text
    assert keys[0] in text and keys[-1] not in text
    assert "and 5 more" in text
    assert session.keys() == []


def test_removing_one_line_says_so_in_the_singular(dock, answer_modal):
    session, dock = dock
    yes = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    dock.remove_line_action(KEYS[0])
    text = yes[0][0][2]
    assert text.startswith(f"Remove {KEYS[0]} from the site?")
    assert "The radar file on disk is not touched" in text and "picks on this line" in text


def test_a_shift_click_ranges_from_a_line_opened_elsewhere(dock):
    # Opening a line from the map moves the tree to it; the next
    # Shift-click must range from there, not from the last line clicked
    # in the tree. Only QAbstractItemView.setCurrentIndex moves Qt's
    # Shift anchor -- a setCurrentItem with an explicit selection command
    # goes straight to the selection model and leaves the anchor behind.
    session, dock = dock
    _click(dock, dock.item_for_key(KEYS[0]))
    session.open_line(KEYS[2])
    _click(dock, dock.item_for_key(KEYS[1]), Qt.KeyboardModifier.ShiftModifier)
    assert sorted(dock.key_of(i) for i in dock.tree.selectedItems()) == [KEYS[1], KEYS[2]]


def test_the_removal_prompt_lists_lines_in_tree_order_not_click_order(dock, answer_modal):
    session, dock = dock
    dock.tree.clearSelection()
    for key in (KEYS[2], KEYS[0], KEYS[1]):
        _click(dock, dock.item_for_key(key), Qt.KeyboardModifier.ControlModifier)
    yes = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    _press(dock, Qt.Key.Key_Delete)
    assert "\n".join(KEYS) in yes[0][0][2]


# ---- Edit lines and Move to grid (line editing spec §3 call 7) -------------


def _add_grid_b(session, tmp_path, with_line=False):
    session.add_grid(Grid("B", (0.0, 0.0), 0.0, 10.0, 10.0, "EPSG:32616", 0.5))
    if with_line:
        p = synthetic_dzt(tmp_path / "raw", "FILE__009.DZT")
        session.add_lines([Line.open(p, GridPlacement("B", "y", 1.0, 0.0, 1, p.stem))])


def test_edit_lines_is_greyed_on_a_grid_with_no_lines(dock, answer_modal, tmp_path):
    session, dock = dock
    answer_modal(QMenu, "exec", None)
    _add_grid_b(session, tmp_path)
    fired = []
    dock.edit_lines_requested.connect(lambda g, k: fired.append((g, k)))
    menu = _right_click(dock, _grid_item(dock, "B"))
    assert not _action(menu, "Edit lines…").isEnabled()
    menu = _right_click(dock, _grid_item(dock, "A"))
    _action(menu, "Edit lines…").trigger()
    assert fired == [("A", [])]


def test_edit_line_and_edit_n_lines_ask_for_the_table_with_those_rows(dock, answer_modal):
    session, dock = dock
    answer_modal(QMenu, "exec", None)
    fired = []
    dock.edit_lines_requested.connect(lambda g, k: fired.append((g, k)))
    _action(_right_click(dock, dock.item_for_key(KEYS[0])), "Edit line…").trigger()
    assert fired == [("A", [KEYS[0]])]
    _select(dock, dock.item_for_key(KEYS[0]), dock.item_for_key(KEYS[1]))
    menu = _right_click(dock, dock.item_for_key(KEYS[0]))
    assert _texts(menu)[0] == "Edit 2 lines…"
    _action(menu, "Edit 2 lines…").trigger()
    assert fired[-1] == ("A", [KEYS[0], KEYS[1]])


def test_a_selection_spanning_grids_offers_move_but_no_edit(dock, answer_modal, tmp_path):
    session, dock = dock
    answer_modal(QMenu, "exec", None)
    _add_grid_b(session, tmp_path, with_line=True)
    b_key = session.keys_on_grid("B")[0]
    _select(dock, dock.item_for_key(KEYS[0]), dock.item_for_key(b_key))
    menu = _right_click(dock, dock.item_for_key(KEYS[0]))
    assert _texts_before_bulk(menu) == ["Move 2 lines to grid", "Remove 2 lines from site"]


def test_the_move_submenu_lists_every_grid_and_greys_the_one_they_are_on(
    dock, answer_modal, tmp_path
):
    session, dock = dock
    answer_modal(QMenu, "exec", None)
    _add_grid_b(session, tmp_path)
    fired = []
    dock.move_lines_requested.connect(lambda k, g: fired.append((k, g)))
    menu = _right_click(dock, dock.item_for_key(KEYS[0]))
    assert _action(menu, "Move to grid").menu() is dock.move_menu
    assert _texts(dock.move_menu) == ["A", "B"]
    assert not _action(dock.move_menu, "A").isEnabled()
    assert _action(dock.move_menu, "B").isEnabled()
    _action(dock.move_menu, "B").trigger()
    assert fired == [([KEYS[0]], "B")]
    _select(dock, dock.item_for_key(KEYS[0]), dock.item_for_key(KEYS[1]))
    menu = _right_click(dock, dock.item_for_key(KEYS[0]))
    assert _action(menu, "Move 2 lines to grid").menu() is dock.move_menu
    assert dock.move_menu.title() == "Move 2 lines to grid"


def test_the_move_submenu_leaves_nothing_behind(dock, answer_modal):
    session, dock = dock
    answer_modal(QMenu, "exec", None)
    n = len(dock.findChildren(QMenu))
    for _ in range(5):
        _right_click(dock, dock.item_for_key(KEYS[0]))
    assert len(dock.findChildren(QMenu)) == n
    assert dock.context_menu.findChildren(QMenu) == []


def test_a_grid_row_plus_one_line_reads_in_the_singular(dock, answer_modal):
    session, dock = dock
    answer_modal(QMenu, "exec", None)
    _select(dock, _grid_item(dock, "A"), dock.item_for_key(KEYS[0]))
    menu = _right_click(dock, dock.item_for_key(KEYS[0]))
    assert _texts_before_bulk(menu) == [
        "Edit 1 line…",
        "Move 1 line to grid",
        "Remove 1 line from site",
    ]


def test_a_grid_is_greyed_only_when_every_selected_line_is_already_on_it(
    dock, answer_modal, tmp_path
):
    session, dock = dock
    answer_modal(QMenu, "exec", None)
    _add_grid_b(session, tmp_path, with_line=True)
    b_key = session.keys_on_grid("B")[0]
    _select(dock, dock.item_for_key(KEYS[0]), dock.item_for_key(b_key))
    _right_click(dock, dock.item_for_key(KEYS[0]))
    assert _action(dock.move_menu, "A").isEnabled() and _action(dock.move_menu, "B").isEnabled()
    _select(dock, dock.item_for_key(KEYS[0]), dock.item_for_key(KEYS[1]))
    _right_click(dock, dock.item_for_key(KEYS[0]))
    assert not _action(dock.move_menu, "A").isEnabled()
    assert _action(dock.move_menu, "B").isEnabled()


# ---- #133: grids start collapsed -------------------------------------------
def _row_is_showing(dock, item):
    """Every ancestor open, so the row is drawn rather than folded away."""
    parent = item.parent()
    while parent is not None:
        if not parent.isExpanded():
            return False
        parent = parent.parent()
    return True


def test_a_grid_starts_collapsed(dock):
    session, dock = dock
    assert dock.tree.topLevelItem(0).isExpanded()
    assert not _grid_item(dock, "A").isExpanded()


def test_a_reopened_site_starts_with_its_grids_collapsed(dock):
    session, dock = dock
    _grid_item(dock, "A").setExpanded(True)
    session.save()
    path = session.json_path
    session.close_site()
    session.open_site(path)
    assert not _grid_item(dock, "A").isExpanded()


def test_a_grid_the_user_opened_stays_open_across_a_rebuild(dock, tmp_path):
    session, dock = dock
    _grid_item(dock, "A").setExpanded(True)
    _add_grid_b_with_a_line(session, tmp_path)
    assert _grid_item(dock, "A").isExpanded()
    assert not _grid_item(dock, "B").isExpanded()


def test_opening_a_line_in_a_collapsed_grid_shows_its_row(dock, message_log):
    session, dock = dock
    dock.resize(400, 600)
    dock.show()
    assert not _grid_item(dock, "A").isExpanded()
    session.open_line(KEYS[1])
    item = dock.item_for_key(KEYS[1])
    assert _row_is_showing(dock, item)
    assert dock.tree.currentItem() is item
    assert message_log == []


def test_a_line_opened_while_the_panel_is_hidden_is_showing_when_it_is_shown(dock, message_log):
    # The Survey panel is often a tab behind QGIS's Layers panel when a
    # line is opened from the map. Qt only scrolls to (and so expands
    # the grid of) a new current row while the view is visible, so a
    # hidden panel would come back with the open line folded away.
    session, dock = dock
    assert not dock.isVisible()
    session.open_line(KEYS[1])
    dock.resize(400, 600)
    dock.show()
    assert _row_is_showing(dock, dock.item_for_key(KEYS[1]))
    assert message_log == []


def test_a_corrected_line_shows_its_scale_and_destagger(dock):
    from nsgeo_qgis.line_edit import LineEdit

    session, dock = dock
    keys = session.keys_on_grid("A")
    session.edit_lines(
        [
            LineEdit(
                keys[1],
                seen=session.line_for_key(keys[1]).placement,
                scale=0.954,
                travel_shift=0.24,
            )
        ],
        grid_id="A",
    )
    grid_item = dock.tree.topLevelItem(0).child(0)
    assert "· ×0.954" in grid_item.child(1).text(0)
    assert "· destagger +0.24 m" in grid_item.child(1).text(0)
    for i in (0, 2):
        text = grid_item.child(i).text(0)
        assert "×" not in text and "destagger" not in text


# --- M15, cut spec §4.2 and plan call 12: cuts in the tree -----------------

_CUT = [(1.0, 1.0), (6.0, 1.0)]


def test_a_grid_with_cuts_lists_them_under_a_cuts_item_before_its_lines(dock):
    session, dock = dock
    root = dock.tree.topLevelItem(0)
    assert all(dock.kind_of(root.child(0).child(i)) == "line" for i in range(3))  # none yet
    first = session.add_cut("A", _CUT)
    second = session.add_cut("A", _CUT)
    grid_item = _grid_item(dock, "A")
    assert grid_item.childCount() == 4
    cuts_item = grid_item.child(0)
    assert dock.kind_of(cuts_item) == "cuts" and cuts_item.text(0) == "Cuts"
    assert [dock.kind_of(cuts_item.child(i)) for i in range(2)] == ["cut", "cut"]
    assert [cuts_item.child(i).data(0, ROLE_ID) for i in range(2)] == [first, second]
    assert [cuts_item.child(i).text(0) for i in range(2)] == ["Cut 1", "Cut 2"]
    assert dock.kind_of(grid_item.child(1)) == "line"
    assert dock.item_for_key(second) is cuts_item.child(1)
    assert dock.item_for_key(KEYS[0]) is grid_item.child(1)
    session.remove_cut(first)
    session.remove_cut(second)
    assert _grid_item(dock, "A").childCount() == 3  # no Cuts item once none are left


def test_rename_cut_asks_for_a_name_and_renames(dock, answer_modal):
    session, dock = dock
    key = session.add_cut("A", _CUT)
    answer_modal(QMenu, "exec", None)
    asked = answer_modal(QInputDialog, "getText", ("Lower line", True))
    menu = _right_click(dock, dock.item_for_key(key))
    assert _texts(menu) == ["Open", "Rename cut…", "Delete cut"]
    _action(menu, "Rename cut…").trigger()
    assert len(asked) == 1
    assert session.cut_for_key(key).name == "Lower line"
    assert dock.item_for_key(key).text(0) == "Lower line"
    asked.clear()
    answer_modal(QInputDialog, "getText", ("   ", True))
    _action(_right_click(dock, dock.item_for_key(key)), "Rename cut…").trigger()
    assert session.cut_for_key(key).name == "Lower line"
    answer_modal(QInputDialog, "getText", ("Other", False))
    _action(_right_click(dock, dock.item_for_key(key)), "Rename cut…").trigger()
    assert session.cut_for_key(key).name == "Lower line"


def test_delete_cut_asks_and_says_its_picks_stay(dock, answer_modal, monkeypatch):
    session, dock = dock
    key = session.add_cut("A", _CUT)
    answer_modal(QMenu, "exec", None)
    no = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.No)
    _action(_right_click(dock, dock.item_for_key(key)), "Delete cut").trigger()
    assert no[0][0][2] == DELETE_CUT_TEXT.format(name="Cut 1")
    assert session.cut_keys() == [key]

    monkeypatch.setattr(
        session.picks, "picks_for", lambda k: [object(), object()] if k == key else []
    )
    no.clear()
    _action(_right_click(dock, dock.item_for_key(key)), "Delete cut").trigger()
    assert no[0][0][2] == DELETE_CUT_TEXT.format(name="Cut 1") + CUT_PICKS_TEXT.format(n=2)
    assert session.cut_keys() == [key]

    monkeypatch.setattr(session.picks, "picks_for", lambda k: [object()])
    no.clear()
    _action(_right_click(dock, dock.item_for_key(key)), "Delete cut").trigger()
    assert no[0][0][2] == DELETE_CUT_TEXT.format(name="Cut 1") + CUT_ONE_PICK_TEXT

    yes = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    _action(_right_click(dock, dock.item_for_key(key)), "Delete cut").trigger()
    assert len(yes) == 1
    assert session.cut_keys() == []


def test_the_delete_key_on_a_cut_deletes_it_after_the_same_prompt(dock, answer_modal):
    session, dock = dock
    key = session.add_cut("A", _CUT)
    _unfold(dock.item_for_key(key))
    _select(dock, dock.item_for_key(key))
    no = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.No)
    _press(dock, Qt.Key.Key_Delete)
    assert no[0][0][2] == DELETE_CUT_TEXT.format(name="Cut 1") and session.cut_keys() == [key]
    yes = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    _press(dock, Qt.Key.Key_Delete)
    assert yes[0][0][2] == DELETE_CUT_TEXT.format(name="Cut 1")
    assert session.cut_keys() == [] and session.keys() == KEYS


def _remove_grid_prompt(dock, answer_modal, grid_id="A"):
    answer_modal(QMenu, "exec", None)
    no = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.No)
    _action(_right_click(dock, _grid_item(dock, grid_id)), "Remove grid").trigger()
    return no[0][0][2]


def test_removing_a_grid_with_cuts_says_so(dock, answer_modal, monkeypatch):
    session, dock = dock
    session.add_cut("A", _CUT)
    session.add_cut("A", _CUT)
    # Zero picks: the sentence ends at the cuts, inside the grid question.
    text = _remove_grid_prompt(dock, answer_modal)
    assert text.startswith(
        "Remove grid A and its 3 lines from the site? Its 2 cuts are deleted too.\n\n"
    )
    # Several picks, several cuts.
    monkeypatch.setattr(session.picks, "picks_for", lambda k: [object(), object()])
    text = _remove_grid_prompt(dock, answer_modal)
    assert "from the site? Its 2 cuts are deleted too; their 4 picks stay on the map." in text
    monkeypatch.setattr(
        session.picks, "picks_for", lambda k: [object()] if k == session.cut_keys()[0] else []
    )
    text = _remove_grid_prompt(dock, answer_modal)
    assert "Its 2 cuts are deleted too; their 1 pick stays on the map." in text
    # One cut: singular throughout.
    one = session.cut_keys()[0]
    session.remove_cut(session.cut_keys()[1])
    monkeypatch.setattr(session.picks, "picks_for", lambda k: [object(), object(), object()])
    text = _remove_grid_prompt(dock, answer_modal)
    assert "Its 1 cut is deleted too; its 3 picks stay on the map." in text
    monkeypatch.setattr(session.picks, "picks_for", lambda k: [object()])
    text = _remove_grid_prompt(dock, answer_modal)
    assert "Its 1 cut is deleted too; its 1 pick stays on the map." in text
    assert session.cut_keys() == [one]


def test_removing_several_grids_with_cuts_says_their(dock, tmp_path, answer_modal, monkeypatch):
    session, dock = dock
    _add_grid_b_with_a_line(session, tmp_path)
    session.add_cut("A", _CUT)
    session.add_cut("B", _CUT)
    monkeypatch.setattr(session.picks, "picks_for", lambda k: [object()])
    _select(dock, _grid_item(dock, "A"), _grid_item(dock, "B"))
    answer_modal(QMenu, "exec", None)
    no = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.No)
    dock.remove_selected_action()
    text = no[0][0][2]
    assert "Their 2 cuts are deleted too; their 2 picks stay on the map." in text
    assert "Its 2" not in text


def test_a_range_of_lines_never_sweeps_in_the_cuts_it_crosses(dock, tmp_path, answer_modal):
    session, dock = dock
    _add_grid_b_with_a_line(session, tmp_path)
    cut = session.add_cut("B", _CUT)
    b_line = session.keys_on_grid("B")[0]
    # (a) a range from A's second line into B, whose Cuts item it passes.
    _unfold(dock.item_for_key(cut))
    dock.tree.clearSelection()
    _click(dock, dock.item_for_key(KEYS[1]))
    _click(dock, dock.item_for_key(b_line), Qt.KeyboardModifier.ShiftModifier)
    grids, keys = dock._selected_targets()
    assert grids == [] and cut not in keys and b_line in keys
    answer_modal(QMenu, "exec", None)
    menu = _right_click(dock, dock.item_for_key(b_line))
    assert _texts_before_bulk(menu)[-2:] == ["Move 3 lines to grid", "Remove 3 lines from site"]
    yes = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    _press(dock, Qt.Key.Key_Delete)
    assert "Cut 1" not in yes[0][0][2]
    assert session.cut_keys() == [cut]
    assert b_line not in session.keys()  # noqa: SIM118 -- SiteSession.keys(), not a dict


def test_a_fresh_shift_click_on_a_line_beside_a_cut_removes_lines_only(dock, answer_modal):
    session, dock = dock
    cut = session.add_cut("A", _CUT)
    _unfold(dock.item_for_key(cut))
    dock.tree.clearSelection()
    _click(dock, dock.item_for_key(KEYS[0]), Qt.KeyboardModifier.ShiftModifier)
    assert dock.item_for_key(cut).isSelected()  # the range does cross the cut
    yes = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    _press(dock, Qt.Key.Key_Delete)
    assert "Cut 1" not in yes[0][0][2]
    assert session.cut_keys() == [cut]
    assert KEYS[0] not in session.keys()  # noqa: SIM118 -- SiteSession.keys(), not a dict


def test_with_only_cuts_selected_delete_deletes_them(dock, answer_modal):
    session, dock = dock
    first = session.add_cut("A", _CUT)
    second = session.add_cut("A", _CUT)
    _unfold(dock.item_for_key(first))
    _select(dock, dock.item_for_key(first), dock.item_for_key(second))
    yes = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    _press(dock, Qt.Key.Key_Delete)
    assert len(yes) == 1 and "2 cuts" in yes[0][0][2]
    assert session.cut_keys() == [] and session.keys() == KEYS


def test_open_on_a_cut_opens_it(dock):
    session, dock = dock
    key = session.add_cut("A", _CUT)
    opened = []
    session.line_opened.connect(opened.append)
    _action(_right_click(dock, dock.item_for_key(key)), "Open").trigger()
    assert session.current_key == key and opened == [key]
    assert dock.tree.currentItem() is dock.item_for_key(key)


def test_the_import_target_falls_back_to_an_open_cuts_grid(dock, message_log):
    """An open cut is not a line: its grid answers, and nothing is logged (task 2 hand-off)."""
    session, dock = dock
    key = session.add_cut("A", _CUT)
    session.open_line(key)
    dock.tree.clearSelection()
    assert dock.target_grid_id() == "A"
    session.open_line(KEYS[0])
    dock.tree.clearSelection()
    assert dock.target_grid_id() == "A"
    assert not [m for m in message_log if "could not read the selected grid" in m]


def test_a_plain_click_on_a_cut_opens_it_and_a_ctrl_click_does_not(dock, message_log):
    session, dock = dock
    key = session.add_cut("A", _CUT)
    other = session.add_cut("A", _CUT)
    opened = []
    session.line_opened.connect(opened.append)
    _click(dock, dock.item_for_key(key))
    assert session.current_key == key and opened == [key]
    assert dock.tree.currentItem() is dock.item_for_key(key)
    _click(dock, dock.item_for_key(other), Qt.KeyboardModifier.ControlModifier)
    assert opened == [key]  # building a selection opens nothing
    _click(dock, dock.item_for_key(other))
    assert session.current_key == other and opened == [key, other]
    assert message_log == []


# ---- M19a: magnetometer grids in the Survey panel ------------------------------


@pytest.fixture
def mag_dock(mag_site):
    session, root = mag_site
    dock = SurveyDock(session)
    yield session, dock
    dock.hide()
    dock.deleteLater()


# ---- M17a P13: GPS lines in the Survey panel ----------------------------------------

#: a 29.8 m walk (299 traces at 10 a metre) with a 1.8 m stretch without RTK
_GAP_FIXES = {10: 4, 100: 4, 110: 1, 118: 4, 280: 4}
_STRAIGHT_FIXES = {10: 4, 280: 4}


@pytest.fixture
def gps_dock(qgis_app, tmp_path):
    """A grid-free site (no grid, so no tape lines) holding three GPS lines."""
    from plugin_testing import CRS, gps_line

    session = SiteSession()
    dock = SurveyDock(session)
    session.new_site(tmp_path)
    session.set_site_crs(CRS)
    session.add_lines(
        [
            gps_line(tmp_path / "raw", "FILE__001.DZT", _GAP_FIXES, n_traces=299),
            gps_line(
                tmp_path / "raw", "FILE__002.DZT", _STRAIGHT_FIXES, n_traces=299, travel_shift=0.24
            ),
            gps_line(tmp_path / "raw", "FILE__003.DZT", _STRAIGHT_FIXES, n_traces=299),
        ]
    )
    yield session, dock
    dock.hide()
    dock.deleteLater()


def _mag_items(dock):
    """The tree's grid rows by id, and the one file row under M1."""
    grids = {}
    it = QTreeWidgetItemIterator(dock.tree)
    while it.value():
        if dock.kind_of(it.value()) == "grid":
            grids[dock.grid_id_of(it.value())] = it.value()
        it += 1
    return grids


def test_a_mag_grid_shows_its_file_as_one_row(mag_dock):
    from nsgeo.mag import MagFile, MagSetup
    from plugin_testing import synthetic_grad601

    session, dock = mag_dock
    grids = _mag_items(dock)
    assert grids["M1"].text(0) == "M1 · 4 × 4 m"
    assert grids["M2"].text(0) == "M2 · 4 × 4 m · empty"
    (file_row,) = [grids["M1"].child(i) for i in range(grids["M1"].childCount())]
    assert file_row.text(0) == "m1.dat · 8 traverses × 32 readings"
    assert file_row.data(0, ROLE_KIND) == "magfile"
    assert grids["M2"].childCount() == 0
    # The GPR grid is as it was: no instrument wording.
    assert "magnetometer" not in grids["G1"].text(0)
    # Missing readings are counted in the file row.
    path = synthetic_grad601(session.root / "raw" / "mag", "m2.dat", missing=((0, 4, 8),))
    session.mag.set_mag_file(MagFile.open(path, "M2", MagSetup()))
    grids = _mag_items(dock)
    assert grids["M2"].text(0) == "M2 · 4 × 4 m"
    assert grids["M2"].child(0).text(0) == "m2.dat · 8 traverses × 32 readings · 8 missing"


def test_a_mag_grid_menu_offers_mag_data_not_gpr(mag_dock, answer_modal, message_log):
    session, dock = mag_dock
    answer_modal(QMenu, "exec", None)
    asked = []
    dock.mag_import_requested.connect(asked.append)
    grids = _mag_items(dock)
    menu = _right_click(dock, grids["M2"])
    assert _texts(menu) == ["Edit grid…", "Edit lines…", "Add magnetometer data…", "Remove grid"]
    assert menu.actions()[-2].isSeparator()
    _action(menu, "Add magnetometer data…").trigger()
    assert asked == ["M2"]
    # The file row's actions.
    menu = _right_click(dock, grids["M1"].child(0))
    assert _texts(menu) == ["Edit lines…", "Change setup…", "Remove file from site"]
    # A GPR grid still offers GPR data.
    assert "Add GPR data…" in _texts(_right_click(dock, grids["G1"]))
    assert message_log == []


def test_a_mag_file_row_offers_change_setup(mag_dock, answer_modal, message_log):
    session, dock = mag_dock
    answer_modal(QMenu, "exec", None)
    asked = []
    dock.mag_setup_requested.connect(asked.append)
    grids = _mag_items(dock)
    menu = _right_click(dock, grids["M1"].child(0))
    assert _texts(menu) == ["Edit lines…", "Change setup…", "Remove file from site"]
    _action(menu, "Change setup…").trigger()
    assert asked == ["M1"]
    assert message_log == []


def test_a_mag_grid_and_its_file_offer_edit_lines(mag_dock, answer_modal, message_log):
    session, dock = mag_dock
    answer_modal(QMenu, "exec", None)
    asked = []
    dock.edit_lines_requested.connect(lambda gid, keys: asked.append((gid, keys)))
    grids = _mag_items(dock)
    menu = _right_click(dock, grids["M1"])
    assert _texts(menu) == ["Edit grid…", "Edit lines…", "Add magnetometer data…", "Remove grid"]
    assert _action(menu, "Edit lines…").isEnabled()
    _action(menu, "Edit lines…").trigger()
    assert asked == [("M1", [])]
    menu = _right_click(dock, grids["M1"].child(0))
    _action(menu, "Edit lines…").trigger()
    assert asked[-1] == ("M1", [])
    # Nothing to edit on the empty M2.
    assert not _action(_right_click(dock, grids["M2"]), "Edit lines…").isEnabled()
    assert message_log == []


def test_clicking_a_mag_row_selects_its_grid(mag_dock):
    session, dock = mag_dock
    picked = []
    dock.mag_grid_selected.connect(picked.append)
    grids = _mag_items(dock)
    _click(dock, grids["M2"])
    assert picked == ["M2"] and dock.target_mag_grid_id() == "M2"
    _click(dock, grids["M1"].child(0))
    assert picked == ["M2", "M1"] and dock.target_mag_grid_id() == "M1"
    # Neither opens a line, and the DZT import has no target on a mag row.
    assert session.current_key is None
    assert dock.target_grid_id() is None
    _click(dock, grids["G1"])
    assert dock.target_grid_id() == "G1" and dock.target_mag_grid_id() is None
    assert picked == ["M2", "M1"]


def test_removing_a_mag_grid_takes_its_file_after_asking(mag_dock, answer_modal):
    from nsgeo.project import load_site

    session, dock = mag_dock
    calls = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    dock.remove_grid_action("M1")
    assert calls[0][0][2] == "Remove grid M1 and its magnetometer file m1.dat?"
    assert session.mag.mag_files() == []
    assert [g.id for g in session.mag.mag_grids()] == ["M2"]
    session.save()
    assert [g.id for g in load_site(session.json_path).grids] == ["G1", "M2"]


def test_declining_keeps_the_mag_grid_and_its_file(mag_dock, answer_modal):
    session, dock = mag_dock
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.No)
    dock.remove_grid_action("M1")
    assert session.mag.mag_file_on("M1") is not None


def test_a_file_row_removes_only_the_file(mag_dock, answer_modal):
    session, dock = mag_dock
    calls = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    item = _mag_items(dock)["M1"].child(0)
    dock.tree.setCurrentItem(item)
    item.setSelected(True)
    dock.remove_selected_action()
    assert "m1.dat" in calls[0][0][2]
    assert session.mag.mag_files() == []
    assert "M1" in [g.id for g in session.mag.mag_grids()]


def _add_tape_line(session, tmp_path):
    session.add_grid(GRID)
    p = synthetic_dzt(tmp_path / "raw", "FILE__009.DZT")
    session.add_lines([Line.open(p, GridPlacement("A", "y", 0.0, 0.0, 1, p.stem))])
    return "raw/FILE__009.DZT"


def test_a_gps_line_row_reads_gps_length_and_gaps(gps_dock):
    session, dock = gps_dock
    assert dock.item_for_key(KEYS[0]).text(0) == "FILE__001 · GPS · 29.8 m · 1.8 m without RTK"
    # a line with no gap says nothing about RTK
    assert dock.item_for_key(KEYS[2]).text(0) == "FILE__003 · GPS · 29.8 m"


def test_a_destaggered_gps_line_row_names_it(gps_dock):
    session, dock = gps_dock
    assert dock.item_for_key(KEYS[1]).text(0) == "FILE__002 · GPS · 29.8 m · destagger +0.24 m"
    session.line_corrections.set_travel_shift([KEYS[0]], -0.1)
    assert (
        dock.item_for_key(KEYS[0]).text(0)
        == "FILE__001 · GPS · 29.8 m · 1.8 m without RTK · destagger -0.10 m"
    )


def test_a_gps_line_row_keeps_the_velocity_and_fit_suffixes_after_destagger(gps_dock):
    session, dock = gps_dock
    session.line_velocity.apply_line_velocity(KEYS[1], VelocityModel.constant(0.1), None)
    text = dock.item_for_key(KEYS[1]).text(0)
    assert text == "FILE__002 · GPS · 29.8 m · destagger +0.24 m · v 0.100*"


def test_a_gps_line_sits_under_the_site_when_it_names_no_grid(gps_dock):
    session, dock = gps_dock
    root = dock.tree.topLevelItem(0)
    assert [dock.key_of(root.child(i)) for i in range(root.childCount())] == KEYS


def test_a_gps_line_menu_offers_destagger_move_and_fit(gps_dock, answer_modal, message_log):
    session, dock = gps_dock
    answer_modal(QMenu, "exec", None)
    menu = _right_click(dock, dock.item_for_key(KEYS[0]))
    assert _texts(menu) == [
        "Open",
        "Set velocity override…",
        "Set destagger…",
        "Move to grid",
        "Fit a grid to this track…",
        "Remove line from site",
    ]
    assert menu.actions()[-2].isSeparator()
    fired = []
    dock.destagger_requested.connect(fired.append)
    _action(menu, "Set destagger…").trigger()
    assert fired == [[KEYS[0]]]
    fits = []
    dock.fit_tracks_requested.connect(fits.append)
    _action(menu, "Fit a grid to this track…").trigger()
    assert fits == [[KEYS[0]]]
    assert message_log == []


def test_move_to_grid_is_greyed_on_a_site_with_no_grid_and_wakes_with_one(
    gps_dock, answer_modal, tmp_path
):
    session, dock = gps_dock
    answer_modal(QMenu, "exec", None)
    menu = _right_click(dock, dock.item_for_key(KEYS[0]))
    assert not _action(menu, "Move to grid").isEnabled()
    _add_tape_line(session, tmp_path)
    menu = _right_click(dock, dock.item_for_key(KEYS[0]))
    assert _action(menu, "Move to grid").isEnabled()


def test_a_gps_line_in_a_grid_sits_under_that_grids_item(gps_dock, tmp_path):
    from plugin_testing import CRS

    session, dock = gps_dock
    session.add_grid(Grid("A", (0.0, 0.0), 0.0, 10.0, 10.0, CRS, 0.5))
    session.move_lines([KEYS[0]], "A")
    assert session.line_for_key(KEYS[0]).placement.grid_id == "A"
    grid_item = _grid_item(dock, "A")
    under = [dock.key_of(grid_item.child(i)) for i in range(grid_item.childCount())]
    assert KEYS[0] in under
    root = dock.tree.topLevelItem(0)
    loose = [dock.key_of(root.child(i)) for i in range(root.childCount())]
    assert KEYS[0] not in loose


def test_moving_a_gps_line_from_its_menu_goes_through_move_lines(
    gps_dock, answer_modal, tmp_path, message_log
):
    session, dock = gps_dock
    answer_modal(QMenu, "exec", None)
    _add_tape_line(session, tmp_path)
    menu = _right_click(dock, dock.item_for_key(KEYS[0]))
    sub = _action(menu, "Move to grid").menu()
    # A line in no grid is "on" none: every grid is offered.
    assert [(a.text(), a.isEnabled()) for a in sub.actions()] == [("A", True)]
    moves = []
    dock.move_lines_requested.connect(lambda k, g: moves.append((k, g)))
    sub.actions()[0].trigger()
    assert moves == [([KEYS[0]], "A")]
    assert message_log == []


def test_a_gps_only_selection_offers_destagger_move_and_fit(gps_dock, answer_modal, message_log):
    session, dock = gps_dock
    answer_modal(QMenu, "exec", None)
    first, second = dock.item_for_key(KEYS[0]), dock.item_for_key(KEYS[1])
    _select(dock, first, second)
    menu = _right_click(dock, first)
    assert _texts_before_bulk(menu) == [
        "Set destagger for 2 GPS lines…",
        "Move 2 lines to grid",
        "Fit a grid to these 2 tracks…",
        "Remove 2 lines from site",
    ]
    assert menu.actions()[3].isSeparator()
    fired, fits = [], []
    dock.destagger_requested.connect(fired.append)
    dock.fit_tracks_requested.connect(fits.append)
    _action(menu, "Set destagger for 2 GPS lines…").trigger()
    _action(menu, "Fit a grid to these 2 tracks…").trigger()
    assert fired == [[KEYS[0], KEYS[1]]]
    assert fits == [[KEYS[0], KEYS[1]]]
    assert message_log == []


def test_a_mixed_selection_in_no_one_grid_offers_move_and_removal(
    gps_dock, tmp_path, answer_modal, message_log
):
    session, dock = gps_dock
    answer_modal(QMenu, "exec", None)
    tape = _add_tape_line(session, tmp_path)
    first, second = dock.item_for_key(KEYS[0]), dock.item_for_key(tape)
    _unfold(second)
    _select(dock, first, second)
    menu = _right_click(dock, first)
    assert _texts_before_bulk(menu) == ["Move 2 lines to grid", "Remove 2 lines from site"]
    assert message_log == []


def test_a_mixed_selection_on_one_grid_offers_edit_and_move(
    gps_dock, tmp_path, answer_modal, message_log
):
    session, dock = gps_dock
    answer_modal(QMenu, "exec", None)
    from plugin_testing import CRS

    # one grid in the site's CRS (a GPS line only joins a grid in its own CRS)
    session.add_grid(Grid("S", (0.0, 0.0), 0.0, 10.0, 10.0, CRS, 0.5))
    p = synthetic_dzt(tmp_path / "raw", "FILE__009.DZT")
    session.add_lines([Line.open(p, GridPlacement("S", "y", 0.0, 0.0, 1, p.stem))])
    tape = "raw/FILE__009.DZT"
    session.move_lines([KEYS[0]], "S")
    first, second = dock.item_for_key(KEYS[0]), dock.item_for_key(tape)
    _unfold(first)
    _select(dock, first, second)
    menu = _right_click(dock, first)
    assert _texts_before_bulk(menu) == [
        "Edit 2 lines…",
        "Move 2 lines to grid",
        "Remove 2 lines from site",
    ]
    assert message_log == []


def test_a_tape_only_selection_still_offers_edit_and_move(dock, answer_modal):
    session, dock = dock
    answer_modal(QMenu, "exec", None)
    first, second = dock.item_for_key(KEYS[0]), dock.item_for_key(KEYS[1])
    _select(dock, first, second)
    assert _texts_before_bulk(_right_click(dock, first)) == [
        "Edit 2 lines…",
        "Move 2 lines to grid",
        "Remove 2 lines from site",
    ]


def _plugin_with_gps_site(fake_iface, tmp_path, shifts):
    import nsgeo_qgis
    from plugin_testing import CRS, gps_line

    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    plugin.session.new_site(tmp_path)
    plugin.session.set_site_crs(CRS)
    plugin.session.add_lines(
        [
            gps_line(tmp_path / "raw", f"FILE__00{i + 1}.DZT", _STRAIGHT_FIXES, 299, travel_shift=s)
            for i, s in enumerate(shifts)
        ]
    )
    return plugin


def test_set_destagger_starts_at_the_shared_value_and_applies_to_all(
    fake_iface, tmp_path, answer_modal
):
    plugin = _plugin_with_gps_site(fake_iface, tmp_path, [0.24, 0.24])
    asked = answer_modal(QInputDialog, "getDouble", (0.31, True))

    plugin.survey_dock.destagger_requested.emit(KEYS[:2])

    assert len(asked) == 1
    (_parent, title, label, value, low, high, decimals, _flags, step), _ = asked[0]
    assert title == "Destagger"
    assert label == (
        "Move every trace forward along the way its line was walked, for 2 GPS line(s), by (m):"
    )
    assert (value, low, high, decimals) == (0.24, -2.0, 2.0, 2)
    assert step == 0.01
    assert [plugin.session.line_for_key(k).placement.travel_shift for k in KEYS[:2]] == [0.31] * 2
    assert fake_iface.messageBar().currentItem().text() == (
        "destagger set to +0.31 m on 2 GPS line(s)"
    )
    plugin.session.save()
    plugin.unload()


def test_set_destagger_starts_at_zero_when_the_lines_differ(fake_iface, tmp_path, answer_modal):
    plugin = _plugin_with_gps_site(fake_iface, tmp_path, [0.24, 0.0])
    asked = answer_modal(QInputDialog, "getDouble", (0.0, False))

    plugin.survey_dock.destagger_requested.emit(KEYS[:2])

    assert asked[0][0][3] == 0.0
    # cancelled: nothing changes and nothing is said
    assert plugin.session.line_for_key(KEYS[0]).placement.travel_shift == 0.24
    assert plugin.session.line_for_key(KEYS[1]).placement.travel_shift == 0.0
    plugin.session.save()
    plugin.unload()


def test_set_destagger_names_one_line_in_the_label_and_the_message(
    fake_iface, tmp_path, answer_modal
):
    plugin = _plugin_with_gps_site(fake_iface, tmp_path, [0.0])
    asked = answer_modal(QInputDialog, "getDouble", (-0.5, True))
    plugin.survey_dock.destagger_requested.emit(KEYS[:1])
    assert "for 1 GPS line(s), by (m):" in asked[0][0][2]
    assert fake_iface.messageBar().currentItem().text() == (
        "destagger set to -0.50 m on 1 GPS line(s)"
    )
    plugin.session.save()
    plugin.unload()


# ---- bulk actions on a selection, and Remove naming what goes (#58, #221) ---


MODEL = VelocityModel.constant(0.095)


def _presets(session):
    """Two presets: 'Migrate' (an enabled Migration step at 0.1) and 'Plain'."""
    session.append_step(KEYS[0], build_step("migrate_fk", velocity_m_ns=0.1))
    session.save_preset("Migrate", KEYS[0])
    session.remove_step(KEYS[0], 0)
    session.append_step(KEYS[0], build_step("dewow"))
    session.save_preset("Plain", KEYS[0])
    session.remove_step(KEYS[0], 0)


def _with_fit_record(session, key):
    fit_id = session.line_velocity.add_velocity_fit(key, _fit(30.0))
    member = SourceFit.of(key, fit_id, "FILE", _fit(30.0))
    session.line_velocity.apply_line_velocity(
        key, VelocityModel.constant(0.09), VelocitySource.from_fits([member], None)
    )


def _selected_menu(dock, keys):
    _select(dock, *(dock.item_for_key(k) for k in keys))
    return _right_click(dock, dock.item_for_key(keys[0]))


def test_a_selection_menu_offers_the_bulk_items_per_kind(dock, answer_modal, tmp_path):
    session, dock = dock
    answer_modal(QMenu, "exec", None)
    _presets(session)
    session.open_line(KEYS[0])
    menu = _selected_menu(dock, KEYS)
    assert _texts(menu) == [
        "Edit 3 lines…",
        "Move 3 lines to grid",
        "Apply preset to 3 lines",
        "Apply steps from FILE__001 to 2 lines…",
        "Set velocity for 3 lines…",
        "Clear velocity override on 3 lines",
        "Remove 3 lines from site",
    ]
    assert [a.isSeparator() for a in menu.actions()] == [
        False,
        False,
        True,
        False,
        False,
        True,
        False,
        False,
        True,
        False,
    ]
    sub = _action(menu, "Apply preset to 3 lines").menu()
    assert [a.text() for a in sub.actions()] == ["Migrate", "Plain"]
    # Across grids: no Edit, Move stays.
    _add_grid_b(session, tmp_path, with_line=True)
    b_key = session.keys_on_grid("B")[0]
    menu = _selected_menu(dock, [KEYS[0], b_key])
    assert _texts(menu) == [
        "Move 2 lines to grid",
        "Apply preset to 2 lines",
        "Apply steps from FILE__001 to 1 line…",
        "Set velocity for 2 lines…",
        "Clear velocity override on 2 lines",
        "Remove 2 lines from site",
    ]


def test_the_bulk_items_follow_gps_and_mixed_selections(gps_dock, answer_modal, tmp_path):
    session, dock = gps_dock
    answer_modal(QMenu, "exec", None)
    menu = _selected_menu(dock, KEYS[:2])
    assert _texts(menu) == [
        "Set destagger for 2 GPS lines…",
        "Move 2 lines to grid",
        "Fit a grid to these 2 tracks…",
        "Apply preset to 2 lines",
        "Apply steps from the open line…",
        "Set velocity for 2 lines…",
        "Clear velocity override on 2 lines",
        "Remove 2 lines from site",
    ]
    _add_tape_line(session, tmp_path)
    menu = _selected_menu(dock, [KEYS[0], "raw/FILE__009.DZT"])
    assert _texts(menu) == [
        "Move 2 lines to grid",
        "Apply preset to 2 lines",
        "Apply steps from the open line…",
        "Set velocity for 2 lines…",
        "Clear velocity override on 2 lines",
        "Remove 2 lines from site",
    ]
    assert not menu.actions()[0].isSeparator()


def test_bulk_items_grey_out_as_the_spec_says(dock, answer_modal):
    session, dock = dock
    answer_modal(QMenu, "exec", None)
    menu = _selected_menu(dock, KEYS)
    assert not _action(menu, "Apply preset to 3 lines").isEnabled()
    assert not _action(menu, "Apply steps from the open line…").isEnabled()
    assert not _action(menu, "Clear velocity override on 3 lines").isEnabled()
    assert _action(menu, "Set velocity for 3 lines…").isEnabled()
    _presets(session)
    session.line_velocity.apply_line_velocity(KEYS[1], MODEL, None)
    session.open_line(KEYS[0])
    menu = _selected_menu(dock, KEYS)
    assert _action(menu, "Apply preset to 3 lines").isEnabled()
    assert _action(menu, "Apply steps from FILE__001 to 2 lines…").isEnabled()
    assert _action(menu, "Clear velocity override on 3 lines").isEnabled()


def test_apply_steps_is_greyed_when_a_cut_is_open_or_no_one_else_is_selected(dock, answer_modal):
    session, dock = dock
    answer_modal(QMenu, "exec", None)
    session.open_line(KEYS[0])
    _select(dock, dock.item_for_key(KEYS[0]), _grid_item(dock, "A"))
    menu = _right_click(dock, dock.item_for_key(KEYS[0]))
    assert not _action(menu, "Apply steps from the open line…").isEnabled()
    cut = session.add_cut("A", [(1.0, 1.0), (6.0, 1.0)])
    session.open_line(cut)
    menu = _selected_menu(dock, KEYS)
    assert not _action(menu, "Apply steps from the open line…").isEnabled()


def test_apply_preset_action_asks_with_the_count_and_reaches_exactly_the_selection(
    dock, answer_modal
):
    session, dock = dock
    _presets(session)
    session.save()
    reports = []
    dock.report.connect(reports.append)
    others = session.stack_for(KEYS[2])
    no = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.No)
    assert dock.apply_preset_action(KEYS[:2], "Migrate") == []
    assert not session.dirty and reports == []
    assert len(no) == 1
    yes = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    assert dock.apply_preset_action(KEYS[:2], "Migrate") == KEYS[:2]
    text = yes[0][0][2]
    assert text.startswith("Replace the processing of 2 lines with preset Migrate?")
    assert "Its Migration (Stolt f-k) step uses 0.100 m/ns, the velocity it was saved with." in text
    for k in KEYS[:2]:
        assert session.stack_for(k).to_dicts() == session.site.presets["Migrate"]
    assert session.stack_for(KEYS[2]) is others and session.dirty
    assert reports == ["preset Migrate applied to 2 lines"]
    dock.apply_preset_action(KEYS, "Plain")
    assert yes[1][0][2] == "Replace the processing of 3 lines with preset Plain?"
    assert reports[-1] == "preset Plain applied to 3 lines"


def test_apply_steps_action_leaves_the_open_line_out(dock, answer_modal):
    session, dock = dock
    session.append_step(KEYS[0], build_step("migrate_fk", velocity_m_ns=0.1))
    session.open_line(KEYS[0])
    session.save()
    reports = []
    dock.report.connect(reports.append)
    no = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.No)
    assert dock.apply_steps_action(KEYS) == []
    assert not session.dirty and len(no) == 1
    yes = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    assert dock.apply_steps_action(KEYS) == KEYS[1:]
    text = yes[0][0][2]
    assert text.startswith("Replace the processing of 2 lines with the steps on FILE__001?")
    assert "FILE__001 itself is left as it is." in text
    assert "Its Migration (Stolt f-k) step uses 0.100 m/ns." in text
    for k in KEYS[1:]:
        assert session.stack_for(k).to_dicts() == session.stack_for(KEYS[0]).to_dicts()
    assert reports == ["steps from FILE__001 applied to 2 lines"]
    # Not selected: no "left as it is" line.
    dock.apply_steps_action(KEYS[1:])
    assert "itself is left" not in yes[1][0][2]


def test_clear_velocity_action_names_how_many_and_the_fits(dock, answer_modal):
    session, dock = dock
    _with_fit_record(session, KEYS[0])
    session.line_velocity.apply_line_velocity(KEYS[1], MODEL, None)
    session.save()
    reports, changes = [], []
    dock.report.connect(reports.append)
    session.lines_changed.connect(lambda: changes.append(1))
    no = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.No)
    assert dock.clear_velocity_action(KEYS) == []
    assert not session.dirty and len(no) == 1
    yes = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    assert dock.clear_velocity_action(KEYS) == KEYS[:2]
    text = yes[0][0][2]
    assert text.startswith(
        "Clear the velocity override on 2 of these 3 lines? "
        "They go back to their grid's velocity, or the one in the file's header."
    )
    assert "1 of them has a velocity from its saved fits; the fits stay saved." in text
    assert all(session.line_for_key(k).velocity is None for k in KEYS)
    assert session.line_for_key(KEYS[0]).velocity_fits  # the fits stay
    assert len(changes) == 1
    assert reports == ["velocity override cleared on 2 lines"]
    assert dock.clear_velocity_action(KEYS) == []  # nothing left: asks nothing
    assert len(yes) == 1


def test_set_velocity_item_requests_the_plugin_dialog(dock, answer_modal):
    session, dock = dock
    answer_modal(QMenu, "exec", None)
    fired = []
    dock.bulk_velocity_requested.connect(fired.append)
    menu = _selected_menu(dock, KEYS)
    _action(menu, "Set velocity for 3 lines…").trigger()
    assert fired == [KEYS]


def test_the_bulk_items_never_offer_a_cut_key(dock, answer_modal):
    session, dock = dock
    answer_modal(QMenu, "exec", None)
    c1 = session.add_cut("A", [(1.0, 1.0), (6.0, 1.0)])
    c2 = session.add_cut("A", [(1.0, 2.0), (6.0, 2.0)])
    _select(dock, dock.item_for_key(c1), dock.item_for_key(c2))
    menu = _right_click(dock, dock.item_for_key(c1))
    assert _texts(menu) == ["Remove 2 cuts from site"]
    assert dock.selected_line_keys() == []
    _select(dock, dock.item_for_key(KEYS[1]), dock.item_for_key(c1), dock.item_for_key(KEYS[0]))
    assert dock.selected_line_keys() == [KEYS[0], KEYS[1]]


def test_removal_text_names_what_goes_with_one_line(dock):
    session, dock = dock
    key = KEYS[0]
    assert "Also removed" not in dock._removal_text([], [key])
    session.append_step(key, build_step("dewow"))
    session.line_velocity.apply_line_velocity(key, MODEL, None)
    for t in (30.0, 40.0):
        session.line_velocity.add_velocity_fit(key, _fit(t))
    text = dock._removal_text([], [key])
    assert (
        "Also removed: its processing steps, its velocity override and its 2 saved velocity fits."
        in text
    )
    assert text.index("Also removed") < text.index("The radar file on disk")
    session.remove_step(key, 0)  # a stack with no step is nothing to lose
    session.line_velocity.apply_line_velocity(key, None, None)
    assert "Also removed: its 2 saved velocity fits." in dock._removal_text([], [key])


def test_removal_text_names_what_goes_with_several_lines(dock):
    session, dock = dock
    for k in KEYS[:2]:
        session.append_step(k, build_step("dewow"))
    session.line_velocity.apply_line_velocity(KEYS[0], MODEL, None)
    for t in (30.0, 40.0):
        session.line_velocity.add_velocity_fit(KEYS[0], _fit(t))
    session.line_velocity.add_velocity_fit(KEYS[1], _fit(30.0))
    text = dock._removal_text([], KEYS)
    assert (
        "Also removed: processing steps on 2 of them, velocity override on 1, "
        "and 3 saved velocity fits on 2." in text
    )
    assert text.index(KEYS[2]) < text.index("Also removed")


def test_removal_text_names_what_goes_with_a_grid(dock):
    session, dock = dock
    session.append_step(KEYS[0], build_step("dewow"))
    session.append_step(KEYS[1], build_step("dewow"))
    assert "Also removed: processing steps on 2 of them." in dock._removal_text(["A"], [])


def test_removal_text_says_nothing_extra_when_nothing_goes(dock):
    session, dock = dock
    assert "Also removed" not in dock._removal_text([], KEYS)
    assert "Also removed" not in dock._removal_text(["A"], [])


def test_remove_defaults_to_no_only_when_a_fit_would_go(dock, answer_modal):
    session, dock = dock
    answer_modal(QMenu, "exec", None)
    calls = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.No)

    def default_of(call):
        args, kwargs = call
        return kwargs.get("defaultButton", args[4] if len(args) > 4 else None)

    dock.remove_line_action(KEYS[1])
    dock.remove_grid_action("A")
    dock.remove_selected_action()
    assert [default_of(c) for c in calls[:2]] == [QMessageBox.StandardButton.Yes] * 2
    session.line_velocity.add_velocity_fit(KEYS[0], _fit(30.0))
    dock.remove_line_action(KEYS[0])
    dock.remove_line_action(KEYS[1])
    dock.remove_grid_action("A")
    assert [default_of(c) for c in calls[-3:]] == [
        QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.Yes,
        QMessageBox.StandardButton.No,
    ]
    _select(dock, dock.item_for_key(KEYS[0]), dock.item_for_key(KEYS[1]))
    dock.remove_selected_action()
    assert default_of(calls[-1]) == QMessageBox.StandardButton.No
    assert len(session.keys()) == 3  # every answer was No


def test_bulk_velocity_dialog_sets_the_number_and_warns_about_fits(
    fake_iface, tmp_path, answer_modal
):
    import nsgeo_qgis

    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    try:
        session = plugin.session
        session.new_site(tmp_path)
        session.add_grid(GRID)
        session.add_lines(
            [
                Line.open(
                    p := synthetic_dzt(tmp_path / "raw", f"FILE__00{i}.DZT"),
                    GridPlacement("A", "y", i * 0.5, 0.0, 1, p.stem),
                )
                for i in (1, 2, 3)
            ]
        )
        _with_fit_record(session, KEYS[0])
        session.save()
        calls = answer_modal(QInputDialog, "getDouble", (0.095, False))
        plugin.survey_dock.bulk_velocity_requested.emit(KEYS)
        (args, _kw) = calls[0]
        label = args[2]
        assert label.startswith("Velocity for 3 lines (m/ns):")
        assert (
            "1 of these lines has a velocity from its saved fits; it will be replaced. "
            "The fits stay saved on the lines." in label
        )
        assert "Migration steps keep their own velocity." in label
        assert args[3:7] == (
            0.09,
            0.0,
            0.3,
            3,
        )  # the shared override is the line's own: only one has one
        assert not session.dirty  # Cancel changes nothing
        assert session.line_for_key(KEYS[0]).velocity_source is not None

        calls = answer_modal(QInputDialog, "getDouble", (0.095, True))
        plugin.survey_dock.bulk_velocity_requested.emit(KEYS)
        for k in KEYS:
            line = session.line_for_key(k)
            assert line.velocity == VelocityModel.constant(0.095)
            assert line.velocity_source is None
        assert session.line_for_key(KEYS[0]).velocity_fits
        assert fake_iface.messageBar().currentItem().text() == "velocity 0.095 m/ns set on 3 lines"
        # Everyone at 0.095 with no record: the box starts there, and no warning.
        plugin.survey_dock.bulk_velocity_requested.emit(KEYS)
        assert calls[1][0][3] == 0.095 and "saved fits" not in calls[1][0][2]
        # Two with records: plural wording.
        _with_fit_record(session, KEYS[1])
        _with_fit_record(session, KEYS[2])
        plugin.survey_dock.bulk_velocity_requested.emit(KEYS)
        assert (
            "2 of these lines have a velocity from their saved fits; it will be replaced."
            in (calls[2][0][2])
        )
    finally:
        plugin.session.save()  # unload would ask about unsaved changes
        plugin.unload()


# --- #57: one line selection with the map -----------------------------------

CTRL = Qt.KeyboardModifier.ControlModifier


def _selected_keys(dock):
    return dock.selected_line_keys()


def _recorded(dock):
    got = []
    dock.line_selection_changed.connect(got.append)
    return got


def test_select_lines_selects_exactly_those_rows_unfolds_their_grids_and_opens_nothing(dock):
    session, dock = dock
    session.open_line(KEYS[0])
    grid_item = _grid_item(dock, "A")
    grid_item.setExpanded(False)
    opened = []
    session.line_opened.connect(opened.append)

    dock.select_lines([KEYS[2], KEYS[1]])

    assert _selected_keys(dock) == [KEYS[1], KEYS[2]]  # tree order
    assert [it for it in dock.tree.selectedItems() if dock.key_of(it) is None] == []
    assert grid_item.isExpanded()
    assert opened == [] and session.current_key == KEYS[0]


def test_select_lines_does_not_announce_back(dock):
    session, dock = dock
    got = _recorded(dock)

    dock.select_lines(KEYS)
    dock.select_lines([KEYS[0]])
    dock.select_lines([])

    assert got == []
    assert _selected_keys(dock) == []


def test_a_shift_click_after_select_lines_ranges_from_the_selected_row(dock):
    session, dock = dock
    dock.select_lines([KEYS[1]])

    _click(dock, dock.item_for_key(KEYS[2]), Qt.KeyboardModifier.ShiftModifier)

    assert _selected_keys(dock) == [KEYS[1], KEYS[2]]


def test_a_ctrl_click_announces_the_new_line_selection(dock):
    session, dock = dock
    dock.select_lines(KEYS)
    got = _recorded(dock)
    opened = []
    session.line_opened.connect(opened.append)

    _click(dock, dock.item_for_key(KEYS[1]), CTRL)
    assert got[-1] == [KEYS[0], KEYS[2]]
    _click(dock, dock.item_for_key(KEYS[0]), CTRL)
    assert got[-1] == [KEYS[2]]  # one line left: still nothing opens
    assert opened == [] and session.current_key is None


def test_a_grid_or_cut_selection_announces_no_lines(dock):
    session, dock = dock
    cut = session.add_cut("A", _CUT)
    dock.select_lines([KEYS[0]])
    got = _recorded(dock)

    _click(dock, _grid_item(dock, "A"))
    assert got[-1] == []
    dock.select_lines([KEYS[0]])
    _click(dock, dock.item_for_key(cut))
    assert got[-1] == []


def test_the_line_selection_survives_a_rebuild(dock):
    session, dock = dock
    session.open_line(KEYS[1])
    dock.select_lines(KEYS)
    got = _recorded(dock)

    session.line_velocity.set_lines_velocity(KEYS, VelocityModel.constant(0.1))

    assert _selected_keys(dock) == KEYS
    assert dock.tree.currentItem() is dock.item_for_key(KEYS[1])
    assert got[-1] == KEYS  # announced once the rebuild is done, for the map


def test_a_rebuild_with_no_line_selected_follows_the_open_line(dock):
    session, dock = dock
    session.open_line(KEYS[1])
    dock.select_lines([])
    session.line_velocity.set_lines_velocity([KEYS[0]], VelocityModel.constant(0.1))
    assert _selected_keys(dock) == [KEYS[1]]


def test_opening_a_line_makes_it_the_selection_and_announces_it(dock):
    session, dock = dock
    dock.select_lines(KEYS)
    got = _recorded(dock)

    session.open_line(KEYS[2])

    assert _selected_keys(dock) == [KEYS[2]]
    assert got[-1] == [KEYS[2]]


def test_opening_a_cut_announces_an_empty_line_selection(dock):
    session, dock = dock
    cut = session.add_cut("A", _CUT)
    dock.select_lines(KEYS)
    got = _recorded(dock)

    session.open_line(cut)

    assert got[-1] == []
    assert _selected_keys(dock) == []


def test_a_rebuild_keeps_a_grid_the_user_folded_and_its_selected_lines(dock):
    session, dock = dock
    dock.select_lines([KEYS[0], KEYS[1]])  # from the map: unfolds the grid
    grid_item = _grid_item(dock, "A")
    assert grid_item.isExpanded()
    grid_item.setExpanded(False)  # folded by hand

    session.line_velocity.set_lines_velocity([KEYS[0], KEYS[1]], VelocityModel.constant(0.1))

    assert not _grid_item(dock, "A").isExpanded()
    assert _selected_keys(dock) == [KEYS[0], KEYS[1]]


@pytest.mark.parametrize("how", ["new_site", "close_site"])
def test_a_site_switch_with_lines_selected_and_none_open_rebuilds_cleanly(
    dock, message_log, tmp_path, how
):
    session, dock = dock
    assert session.current_key is None  # nothing open: a map rectangle opens nothing
    dock.select_lines(KEYS[:2])
    assert len(dock.selected_line_keys()) == 2
    if how == "new_site":
        (tmp_path / "other").mkdir()
        session.new_site(tmp_path / "other")
    else:
        session.close_site()
    assert [m for m in message_log if "could not rebuild" in m] == []
    assert message_log == []
    assert "survey tree error" not in dock.status.text()
    assert dock.selected_line_keys() == []


def test_the_menu_and_removal_text_ignore_selected_keys_that_are_not_lines(
    dock, answer_modal, message_log, monkeypatch
):
    session, dock = dock
    answer_modal(QMenu, "exec", None)
    monkeypatch.setattr(dock, "_selected_targets", lambda: ([], ["mag/FILE_M.dat"]))
    item = dock.item_for_key(KEYS[0])
    _select(dock, item, dock.item_for_key(KEYS[1]))
    menu = _right_click(dock, item)
    assert _texts(menu) == ["Remove 1 line from site"]
    assert dock._fits_would_go([], ["mag/FILE_M.dat"]) is False
    assert dock._lines_going([], ["mag/FILE_M.dat"]) == []
    assert message_log == []


# ---- M19a meets M17b: no line is offered a magnetometer grid ---------------------------


def test_move_to_grid_never_offers_a_mag_grid(mag_dock, answer_modal):
    session, dock = mag_dock
    answer_modal(QMenu, "exec", None)
    key = session.keys_on_grid("G1")[0]
    menu = _right_click(dock, dock.item_for_key(key))
    assert _action(menu, "Move to grid").menu() is dock.move_menu
    assert _texts(dock.move_menu) == ["G1"]


def test_move_to_grid_is_greyed_when_every_grid_is_a_mag_grid(gps_dock, answer_modal):
    from plugin_testing import CRS

    session, dock = gps_dock
    answer_modal(QMenu, "exec", None)
    session.add_grid(Grid("M", (0.0, 0.0), 0.0, 30.0, 30.0, CRS, 0.5, instrument="mag"))
    menu = _right_click(dock, dock.item_for_key(KEYS[0]))
    move = _action(menu, "Move to grid")
    assert _texts(dock.move_menu) == [] and not move.isEnabled()


# ---- M22: Survey sections per instrument (#244) --------------------------------


def _children(item):
    return [item.child(i) for i in range(item.childCount())]


def _sections(dock):
    return {
        dock.tree.topLevelItem(0).child(i).data(0, ROLE_ID): dock.tree.topLevelItem(0).child(i)
        for i in range(dock.tree.topLevelItem(0).childCount())
        if dock.kind_of(dock.tree.topLevelItem(0).child(i)) == "section"
    }


def test_a_gpr_only_site_has_no_section_rows(dock):
    session, dock = dock
    root = dock.tree.topLevelItem(0)
    assert [dock.kind_of(c) for c in _children(root)] == ["grid"]
    assert _sections(dock) == {}


def test_a_mixed_site_has_gpr_then_magnetometer_sections(mag_dock):
    session, dock = mag_dock
    root = dock.tree.topLevelItem(0)
    kids = _children(root)
    assert [c.text(0) for c in kids] == ["GPR", "Magnetometer"]
    assert [c.data(0, ROLE_ID) for c in kids] == ["gpr", "mag"]
    assert [dock.kind_of(c) for c in kids] == ["section", "section"]
    gpr, mag = kids
    assert [dock.grid_id_of(c) for c in _children(gpr)] == ["G1"]
    assert [dock.grid_id_of(c) for c in _children(mag)] == ["M1", "M2"]
    assert not any(c.text(0).endswith("· magnetometer") for c in _children(mag))
    assert gpr.isExpanded() and mag.isExpanded()


def test_lines_on_no_grid_sit_at_the_end_of_the_gpr_section(gps_dock):
    from plugin_testing import CRS

    session, dock = gps_dock
    session.add_grid(Grid("A", (0.0, 0.0), 0.0, 10.0, 10.0, CRS, 0.5))
    session.add_grid(Grid("M1", (20.0, 0.0), 0.0, 4.0, 4.0, CRS, 0.5, instrument="mag"))
    assert list(_sections(dock)) == ["gpr", "mag"]
    kids = _children(_sections(dock)["gpr"])
    assert [dock.kind_of(c) for c in kids] == ["grid", "line", "line", "line"]
    assert [dock.key_of(c) for c in kids[1:]] == KEYS


def test_a_mag_only_site_has_a_magnetometer_section(qgis_app, tmp_path):
    session = SiteSession()
    dock = SurveyDock(session)
    session.new_site(tmp_path)
    session.add_grid(Grid("M1", (0.0, 0.0), 0.0, 4.0, 4.0, "EPSG:32616", 0.5, instrument="mag"))
    root = dock.tree.topLevelItem(0)
    assert [c.text(0) for c in _children(root)] == ["Magnetometer"]
    assert [dock.grid_id_of(c) for c in _children(root.child(0))] == ["M1"]
    dock.hide()
    dock.deleteLater()


def test_section_folding_survives_a_rebuild(mag_dock):
    session, dock = mag_dock
    sections = _sections(dock)
    sections["mag"].setExpanded(False)
    _mag_items(dock)["G1"].setExpanded(True)
    _mag_items(dock)["M1"].setExpanded(True)
    session.grids_changed.emit()
    sections = _sections(dock)
    assert not sections["mag"].isExpanded()
    assert sections["gpr"].isExpanded()
    assert _mag_items(dock)["G1"].isExpanded()
    assert _mag_items(dock)["M1"].isExpanded()
    assert not _mag_items(dock)["M2"].isExpanded()


def test_a_section_click_names_its_instrument_and_does_nothing_else(
    mag_dock, answer_modal, message_log
):
    """M22 PR 3 walk S2: a click on a section row names its instrument, so the Map
    panel can turn to that page. No grid is chosen, no line opens, and Delete and
    the context menu do nothing."""
    session, dock = mag_dock
    named, picked, heard, opened = [], [], [], []
    dock.section_clicked.connect(named.append)
    dock.mag_grid_selected.connect(picked.append)
    dock.gpr_item_clicked.connect(lambda: heard.append(1))
    session.line_opened.connect(opened.append)
    exec_calls = answer_modal(QMenu, "exec", None)
    questions = answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    for section in _sections(dock).values():
        _click(dock, section)
        assert dock.tree.currentItem() is section
        _press(dock, Qt.Key.Key_Delete)
        menu = _right_click(dock, section)
        assert menu.actions() == []
    assert named == ["gpr", "mag"]
    assert picked == [] and heard == [] and opened == []
    assert questions == [] and exec_calls == []
    assert len(session.mag.mag_grids()) == 2 and session.mag.mag_files() != []
    assert message_log == []


def test_a_ctrl_or_shift_click_on_a_section_row_names_nothing(mag_dock):
    """A Ctrl- or Shift-click is building a selection, as on any other row."""
    _, dock = mag_dock
    named = []
    dock.section_clicked.connect(named.append)
    for modifier in (Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier):
        for section in _sections(dock).values():
            _click(dock, section, modifier)
    assert named == []


def test_a_real_right_click_on_a_section_row_names_nothing(mag_dock, answer_modal):
    """A right button press and release through the tree's own mouse handling:
    only a left click turns the Map panel's page. (_right_click emits the menu
    signal alone, so it cannot show this.)"""
    _, dock = mag_dock
    answer_modal(QMenu, "exec", None)
    named = []
    dock.section_clicked.connect(named.append)
    dock.resize(400, 600)
    dock.show()
    for section in _sections(dock).values():
        pos = dock.tree.visualItemRect(section).center()
        QTest.mouseClick(
            dock.tree.viewport(), Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, pos
        )
    assert named == []


def test_selection_removal_and_follow_current_work_inside_sections(mag_dock, answer_modal):
    session, dock = mag_dock
    sections = _sections(dock)
    dock.resize(400, 600)
    dock.show()  # a tree unfolds to the current row only while it is shown
    sections["gpr"].setExpanded(False)
    _mag_items(dock)["G1"].setExpanded(False)
    keys = session.keys()
    session.open_line(keys[0])
    assert sections["gpr"].isExpanded() and _mag_items(dock)["G1"].isExpanded()
    assert dock.tree.currentItem() is dock.item_for_key(keys[0])
    dock.select_lines([keys[1]])
    assert dock.selected_line_keys() == [keys[1]]
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    item = _mag_items(dock)["M2"]
    _select(dock, item)
    dock.remove_selected_action()
    assert [g.id for g in session.mag.mag_grids()] == ["M1"]


def test_removing_the_last_mag_grid_drops_the_section_quietly(mag_dock, answer_modal, message_log):
    session, dock = mag_dock
    section = _sections(dock)["mag"]
    file_row = _mag_items(dock)["M1"].child(0)
    dock.tree.setCurrentItem(file_row)
    file_row.setSelected(True)
    section.setExpanded(False)
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    dock.remove_grid_action("M1")
    dock.remove_grid_action("M2")
    assert "mag" not in _sections(dock) and "gpr" not in _sections(dock)
    # As for any removed row today: nothing, or the site row, is current.
    assert dock.tree.currentItem() in (None, dock.tree.topLevelItem(0))
    assert message_log == []
