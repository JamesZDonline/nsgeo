"""Reviewing a saved velocity fit on the profile (#185): selecting a fit in a
velocity dialog shows its line, as a preview when it is not the working line,
with its saved curves drawn and the view framed on the fit at 1:1 for the
fit's velocity. Closing the dialog puts the working line back as it was."""

from __future__ import annotations

import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.model.survey import Line
from nsgeo.model.trim import Trim
from nsgeo_qgis.ui.velocity_dialog import VelocityDialog
from plugin_testing import hyperbola_stored_fit, synthetic_dzt, synthetic_metres
from qgis.PyQt.QtWidgets import QDialog, QMessageBox

GRID_A = Grid("A", (500.0, 700.0), 12.0, 5.0, 11.0, "EPSG:32616", 0.5)
N_TRACES = 400  # 6.65 m at 60 traces a metre: room for a 1:1 window either side of the apex


@pytest.fixture
def plugin(fake_iface, tmp_path, answer_modal):
    """Three loaded lines on grid A, line 1 open, and a fourth not loaded. Line 1
    has a fit at apex 100, line 2 two fits (fit-2 at apex 200), line 3 none."""
    import nsgeo_qgis

    _delete_later_now()
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    s = plugin.session
    s.new_site(tmp_path)
    s.add_grid(GRID_A)
    lines = [
        Line.open(
            synthetic_dzt(tmp_path / "raw", f"FILE__00{i}.DZT", n_traces=N_TRACES),
            GridPlacement("A", "y", float(i), 0.0),
        )
        for i in (1, 2, 3, 4)
    ]
    s.add_lines(lines)
    for key, line in zip(s.keys()[:3], lines[:3], strict=True):
        s.set_profiles(key, line.load())
    k1, k2, _, k4 = s.keys()
    s.line_velocity.add_velocity_fit(k1, _stored(15.0, 0.1, apex=100))
    s.line_velocity.add_velocity_fit(k2, _stored(10.0, 0.095, apex=120))
    s.line_velocity.add_velocity_fit(k2, _stored(20.0, 0.09, apex=200))
    s.line_velocity.add_velocity_fit(k4, _stored(20.0, 0.09, apex=200))
    # A tall view, so 1:1 with the whole record down (about 5 m) is narrower
    # than the line; set before line 1's view is laid out.
    plugin.profile_dock.view.resize(300, 500)
    s.open_line(k1)
    try:
        yield plugin
    finally:
        plugin.unload()
        _delete_later_now()


def _delete_later_now():
    """Delete now what earlier tests' unloads left to `deleteLater`. Nothing
    runs an event loop between tests, so otherwise a whole plugin's panels
    are torn down inside the next `_wait()`, and the review's settle timer
    fires after the wait has ended."""
    from qgis.PyQt.QtCore import QCoreApplication, QEvent

    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _stored(t0, v, *, apex):
    return hyperbola_stored_fit(synthetic_metres(N_TRACES), t0, v, 0.002, apex=apex, n=4)


def _preview(plugin, key, trace=0):
    plugin.session.set_preview(key, trace)
    assert plugin.loader.wait_for(key)


def _assert_framed(plugin, key, fit_id):
    """The view is framed on `key`'s `fit_id` as the design says: the whole
    record down, 1:1 across at its velocity, centred on its apex column."""
    view = plugin.profile_dock.view
    t = view.transform
    fit = plugin.session.line_for_key(key).velocity_fits[fit_id]
    assert (t.time_lo, t.time_hi) == pytest.approx((t.t0_ns, t.t_end))
    across_m = float(
        view.metres_at_trace_units(t.trace_hi) - view.metres_at_trace_units(t.trace_lo)
    )
    down_m = (t.time_hi - t.time_lo) * fit.v_m_ns / 2
    assert across_m / t.width == pytest.approx(down_m / t.height, rel=1e-3)
    assert (t.trace_lo + t.trace_hi) / 2 == pytest.approx(fit.apex_trace + 0.5, abs=0.5)


def test_a_review_preview_draws_the_lines_saved_fits_with_the_fit_bold(plugin, message_log):
    k2 = plugin.session.keys()[1]
    dock, view = plugin.profile_dock, plugin.profile_dock.view
    _preview(plugin, k2)

    dock.review_fit(k2, "fit-2")

    assert len(view._saved_velocity_curves) == 2
    assert all(view._saved_velocity_curves)  # both measured: two drawn curves
    assert view._saved_velocity_highlight == 1
    apex = min(view._saved_velocity_curves[1], key=lambda p: p[1])
    assert apex[0] == pytest.approx(200, abs=1.0)
    assert len(view._saved_velocity_points) == 8  # both fits' clicks
    assert dock.windowTitle().startswith("nsgeo Profile · PREVIEW:")
    assert message_log == []


def test_a_map_hover_preview_still_draws_no_saved_fits(plugin, message_log):
    k2 = plugin.session.keys()[1]
    _preview(plugin, k2)

    view = plugin.profile_dock.view
    assert view._saved_velocity_curves == []
    assert view._saved_velocity_points == []
    assert message_log == []


def test_review_frames_the_fit_one_to_one_at_its_velocity(plugin, message_log):
    k2 = plugin.session.keys()[1]
    _preview(plugin, k2)

    plugin.profile_dock.review_fit(k2, "fit-2")

    _assert_framed(plugin, k2, "fit-2")
    assert message_log == []


def test_review_of_the_working_lines_fit_frames_it_with_no_preview(plugin, message_log):
    k1 = plugin.session.keys()[0]

    plugin.profile_dock.review_fit(k1, "fit-1")

    assert plugin.session.preview_key is None
    assert plugin.profile_dock.view._saved_velocity_highlight == 0
    _assert_framed(plugin, k1, "fit-1")
    assert message_log == []


def test_review_frames_a_line_once_its_load_lands(plugin, message_log):
    k4 = plugin.session.keys()[3]
    assert plugin.session.profiles_for(k4) is None
    dock = plugin.profile_dock
    plugin.session.set_preview(k4, 0)
    before = dock.view.transform

    dock.review_fit(k4, "fit-1")

    assert dock.view.transform == before  # nothing drawn to frame yet
    assert plugin.loader.wait_for(k4)
    _assert_framed(plugin, k4, "fit-1")
    assert message_log == []


def test_review_of_an_unmeasurable_fit_frames_its_points_with_no_curve(plugin, message_log):
    # A fit whose points the line can no longer measure: here, every one of
    # them on a trimmed trace (measured again, nothing is left to fit).
    s = plugin.session
    k2 = s.keys()[1]
    s.line_corrections.trim(k2, Trim(190, 215))
    _preview(plugin, k2)
    dock, view = plugin.profile_dock, plugin.profile_dock.view

    dock.review_fit(k2, "fit-2")

    assert view._saved_velocity_curves[1] == []  # no curve
    assert view._saved_velocity_highlight == 1
    fit = s.line_for_key(k2).velocity_fits["fit-2"]
    t = view.transform
    lo, hi = min(tr for tr, _ in fit.points), max(tr for tr, _ in fit.points)
    assert t.trace_lo <= lo and hi + 1 <= t.trace_hi
    assert (t.time_lo, t.time_hi) == pytest.approx((t.t0_ns, t.t_end))
    assert message_log == []


def test_end_review_puts_the_working_view_back(plugin, message_log):
    s = plugin.session
    k2 = s.keys()[1]
    dock, view = plugin.profile_dock, plugin.profile_dock.view
    view.zoom_at(3.0, 100.0, 50.0)
    before = view.transform
    dock.begin_review()
    _preview(plugin, k2)
    dock.review_fit(k2, "fit-2")
    assert view.transform != before

    s.clear_preview()
    dock.end_review()

    after = view.transform
    assert (after.trace_lo, after.trace_hi, after.time_lo, after.time_hi) == (
        before.trace_lo,
        before.trace_hi,
        before.time_lo,
        before.time_hi,
    )
    assert view._saved_velocity_highlight is None
    assert message_log == []


# ---- the dialogs drive the review: wait for the selection to settle ---------
# Grid A's dialog lists, by line then t0: line 1's fit-1, line 2's fit-1 (10 ns)
# and fit-2 (20 ns), and line 4's fit-1. Line 3 has none.


def _wait():
    from nsgeo_qgis.ui.fit_review import REVIEW_SETTLE_MS
    from qgis.PyQt.QtTest import QTest

    QTest.qWait(REVIEW_SETTLE_MS + 100)


def _window(view):
    t = view.transform
    return (t.trace_lo, t.trace_hi, t.time_lo, t.time_hi)


def test_grid_dialog_shows_a_picked_fit_on_another_line_after_the_wait(
    plugin, drive_dialog, message_log
):
    s = plugin.session
    k1, k2 = s.keys()[:2]
    dock, view = plugin.profile_dock, plugin.profile_dock.view
    view.zoom_at(2.0, 100.0, 50.0)
    before = _window(view)
    seen = {}

    def _drive(d):
        d.select_row(2)  # line 2's fit-2
        seen["at once"] = s.preview_key
        _wait()
        seen["after"] = (s.preview_key, s.current_key, view._saved_velocity_highlight)
        seen["title"] = dock.windowTitle()
        d.reject()

    drive_dialog(VelocityDialog, "show", _drive)
    plugin.velocity_flow.open_grid_velocity_dialog("A")

    assert seen["at once"] is None
    assert seen["after"] == (k2, k1, 1)
    assert seen["title"].startswith("nsgeo Profile · PREVIEW:")
    assert s.preview_key is None
    assert s.current_key == k1
    assert view._saved_velocity_highlight is None
    assert _window(view) == pytest.approx(before)
    assert message_log == []


def test_a_fit_on_the_shown_line_lights_at_once(plugin, drive_dialog, message_log):
    s = plugin.session
    view = plugin.profile_dock.view
    seen = []

    def _drive(d):
        d.select_row(0)  # line 1's fit-1: the working line
        seen.append((s.preview_key, view._saved_velocity_highlight))
        d.select_row(2)
        _wait()
        d.select_row(1)  # line 2's fit-1: line 2 is shown now
        seen.append((s.preview_key, view._saved_velocity_highlight))
        d.reject()

    drive_dialog(VelocityDialog, "show", _drive)
    plugin.velocity_flow.open_grid_velocity_dialog("A")

    k2 = s.keys()[1]
    assert seen == [(None, 0), (k2, 0)]
    assert message_log == []


def test_stepping_rows_shows_only_the_row_it_settles_on(plugin, drive_dialog, message_log):
    s = plugin.session
    k4 = s.keys()[3]
    emitted = []
    s.preview_changed.connect(lambda key, trace: emitted.append(key))
    seen = []

    def _drive(d):
        for row in (1, 3, 1, 3):  # line 2, line 4, line 2, line 4
            d.select_row(row)
        seen.append(list(emitted))
        _wait()
        seen.append(list(emitted))
        assert plugin.loader.wait_for(k4)
        seen.append(plugin.profile_dock.view._saved_velocity_highlight)
        d.reject()

    drive_dialog(VelocityDialog, "show", _drive)
    plugin.velocity_flow.open_grid_velocity_dialog("A")

    assert seen == [[], [k4], 0]
    assert emitted == [k4, ""]  # and cleared as the dialog closed
    assert message_log == []


def test_the_dialog_opens_on_the_applied_fits_line(plugin, drive_dialog, message_log):
    from nsgeo.velocity import VelocityModel
    from nsgeo_qgis.velocity_records import fit_record

    s = plugin.session
    k2 = s.keys()[1]
    fit = s.line_for_key(k2).velocity_fits["fit-2"]
    record = fit_record(s, [(k2, "fit-2", fit)], applied_at="2026-12-01T00:00:00Z")
    s.apply_grid_velocity("A", VelocityModel.constant(fit.v_m_ns), record)
    seen = []

    def _drive(d):
        seen.append((s.preview_key, plugin.profile_dock.view._saved_velocity_highlight))
        d.reject()

    drive_dialog(VelocityDialog, "show", _drive)
    plugin.velocity_flow.open_grid_velocity_dialog("A")

    assert seen == [(k2, 1)]  # no wait on open
    assert s.preview_key is None
    assert message_log == []


def test_a_lines_dialog_for_a_line_not_open_previews_it(plugin, drive_dialog, message_log):
    s = plugin.session
    k1, k2 = s.keys()[:2]
    seen = []

    def _drive(d):
        d.select_fit("fit-2")
        _wait()
        seen.append((s.preview_key, s.current_key))
        d.reject()

    drive_dialog(VelocityDialog, "show", _drive)
    plugin.velocity_flow.open_velocity_dialog(k2)

    assert seen == [(k2, k1)]
    assert s.preview_key is None
    assert message_log == []


def test_working_velocity_points_survive_a_review(plugin, drive_dialog, message_log):
    dock = plugin.profile_dock
    dock.set_velocity_fit_mode(True)
    dock._on_velocity_point_requested(150, 20.0)
    dock._on_velocity_point_requested(160, 22.0)
    points = dock.velocity_points()
    seen = []

    def _drive(d):
        d.select_row(2)
        _wait()
        seen.append(list(dock.view._velocity_points))
        d.reject()

    drive_dialog(VelocityDialog, "show", _drive)
    plugin.velocity_flow.open_grid_velocity_dialog("A")

    assert seen == [[]]  # hidden on the preview
    assert dock.velocity_points() == points
    assert len(dock.view._velocity_points) == 2  # drawn again
    assert message_log == []


def test_deleting_the_reviewed_fit_moves_the_review_on(
    plugin, drive_dialog, answer_modal, message_log
):
    s = plugin.session
    k2 = s.keys()[1]
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    view = plugin.profile_dock.view
    seen = []

    def _drive(d):
        d.select_row(2)  # line 2's fit-2
        _wait()
        d.delete_button.click()
        _wait()
        seen.append((d.highlighted_ref(), view._saved_velocity_highlight))
        seen.append(len([c for c in view._saved_velocity_curves if c]))
        d.reject()

    drive_dialog(VelocityDialog, "show", _drive)
    plugin.velocity_flow.open_grid_velocity_dialog("A")

    assert "fit-2" not in s.line_for_key(k2).velocity_fits
    assert seen[0] == (None, None)  # no applied fit to go back to: nothing lit
    assert seen[1] == 1  # line 2's one fit left
    assert s.preview_key is None
    assert message_log == []


def test_a_review_ends_when_the_dialog_is_applied(plugin, drive_dialog, message_log):
    s = plugin.session
    k2 = s.keys()[1]
    fit = s.line_for_key(k2).velocity_fits["fit-2"]

    def _drive(d):
        d.select_row(2)
        _wait()
        d.accept()

    drive_dialog(VelocityDialog, "show", _drive)
    plugin.velocity_flow.open_grid_velocity_dialog("A")

    assert s.preview_key is None
    assert s.grid("A").velocity.surface_velocity == pytest.approx(
        s.line_for_key(k2).velocity_fits["fit-2"].v_m_ns, abs=1e-3
    )
    assert fit.v_m_ns > 0
    assert plugin.profile_dock.view._saved_velocity_highlight is None
    assert message_log == []


# ---- what a review leaves behind ---------------------------------------------


def test_end_review_puts_the_working_view_back_after_a_fit_on_it(plugin, message_log):
    k1 = plugin.session.keys()[0]
    dock, view = plugin.profile_dock, plugin.profile_dock.view
    view.zoom_at(3.0, 100.0, 50.0)
    before = _window(view)
    dock.begin_review()
    dock.review_fit(k1, "fit-1")
    assert _window(view) != pytest.approx(before)

    dock.end_review()

    assert _window(view) == pytest.approx(before)
    assert message_log == []


def test_a_review_leaves_the_windows_held_for_other_lines_alone(plugin, message_log):
    # Framing a fit is not a zoom the user chose: the next line shown on that
    # ruler starts from the window it would have had without the review.
    s = plugin.session
    k2 = s.keys()[1]
    dock = plugin.profile_dock
    held = dict(dock._held)
    dock.begin_review()
    _preview(plugin, k2)
    dock.review_fit(k2, "fit-2")

    s.clear_preview()
    dock.end_review()

    assert dock._held == held
    assert message_log == []


def test_a_review_begun_over_a_hover_preview_does_not_put_that_view_on_the_working_line(
    plugin, message_log
):
    s = plugin.session
    k1, k2 = s.keys()[:2]
    dock, view = plugin.profile_dock, plugin.profile_dock.view
    _preview(plugin, k2)
    view.zoom_at(4.0, 300.0, 50.0)
    hovered = _window(view)
    dock.begin_review()  # the dialog opened with the pointer's preview still up
    s.clear_preview()
    dock.review_fit(k1, "fit-1")
    framed = _window(view)

    dock.end_review()

    assert _window(view) == pytest.approx(framed)  # left as it is
    assert _window(view) != pytest.approx(hovered)
    assert message_log == []


def test_an_unmeasurable_fit_is_framed_one_to_one_at_the_lines_velocity(plugin, message_log):
    s = plugin.session
    k2 = s.keys()[1]
    s.line_corrections.trim(k2, Trim(190, 215))
    _preview(plugin, k2)
    view = plugin.profile_dock.view

    plugin.profile_dock.review_fit(k2, "fit-2")

    t = view.transform
    v = s.resolved_velocity(k2).surface_velocity
    metres = view.metres_at_trace_units
    across_m = float(metres(t.trace_hi) - metres(t.trace_lo))
    down_m = (t.time_hi - t.time_lo) * v / 2
    assert (t.time_lo, t.time_hi) == pytest.approx((t.t0_ns, t.t_end))
    assert across_m / t.width == pytest.approx(down_m / t.height, rel=1e-3)
    assert message_log == []


def test_a_closed_review_ignores_a_late_selection(plugin, message_log):
    from nsgeo_qgis.ui.fit_review import FitReview

    s = plugin.session
    k2 = s.keys()[1]
    review = FitReview(s, plugin.profile_dock)
    review.close()

    review.show((k2, "fit-2"), at_once=True)

    assert s.preview_key is None
    assert plugin.profile_dock.view._saved_velocity_highlight is None
    assert message_log == []


# ---- the profile while a velocity dialog is open (#185, round 2) -------------
# The dialog is modeless: the Profile panel pans and zooms, and nothing else
# in QGIS takes input until it closes.


def _wheel(widget):
    from qgis.PyQt.QtCore import QPoint, QPointF, Qt
    from qgis.PyQt.QtGui import QWheelEvent
    from qgis.PyQt.QtWidgets import QApplication

    centre = QPointF(widget.width() / 2, widget.height() / 2)
    ev = QWheelEvent(
        centre,
        centre,
        QPoint(0, 0),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(widget, ev)


def _middle_drag(view):
    from plugin_testing import send_move_while_pressed
    from qgis.PyQt.QtCore import QPoint, Qt
    from qgis.PyQt.QtTest import QTest

    r = view.image_rect()
    a, b = QPoint(r.left() + 100, r.top() + 100), QPoint(r.left() + 140, r.top() + 130)
    QTest.mousePress(view, Qt.MouseButton.MiddleButton, Qt.KeyboardModifier.NoModifier, a)
    send_move_while_pressed(view, b, held_button=Qt.MouseButton.MiddleButton)
    QTest.mouseRelease(view, Qt.MouseButton.MiddleButton, Qt.KeyboardModifier.NoModifier, b)


def _click(widget, pos=None, mods=None):
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtTest import QTest

    mods = Qt.KeyboardModifier.NoModifier if mods is None else mods
    if pos is None:
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton, mods)
    else:
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton, mods, pos)


def _middle_of(view):
    from qgis.PyQt.QtCore import QPoint

    r = view.image_rect()
    return QPoint(r.left() + r.width() // 2, r.top() + r.height() // 2)


def test_the_velocity_dialog_is_shown_modeless(plugin, message_log):
    plugin.velocity_flow.open_grid_velocity_dialog("A")

    d = plugin.velocity_flow.velocity_dialog
    assert d is not None and d.isVisible()
    assert not d.isModal()
    d.reject()
    assert plugin.velocity_flow.velocity_dialog is None
    assert message_log == []


def test_the_profile_zooms_and_pans_while_a_velocity_dialog_is_open(plugin, message_log):
    s = plugin.session
    k2 = s.keys()[1]
    view = plugin.profile_dock.view
    plugin.velocity_flow.open_grid_velocity_dialog("A")
    d = plugin.velocity_flow.velocity_dialog
    d.select_row(2)  # line 2's fit-2
    _wait()
    framed = _window(view)

    _wheel(view)
    zoomed = _window(view)
    _middle_drag(view)

    assert zoomed != pytest.approx(framed)
    assert _window(view) != pytest.approx(zoomed)
    assert s.preview_key == k2  # still reviewing the fit
    assert view._saved_velocity_highlight == 1
    d.reject()
    assert message_log == []


def test_the_profiles_fit_and_one_to_one_buttons_work_while_open(plugin, message_log):
    from nsgeo_qgis.ui.view_transform import true_scale_window
    from qgis.PyQt.QtCore import QPoint

    dock, view = plugin.profile_dock, plugin.profile_dock.view
    for button in (dock.fit_button, dock.one_to_one_button):
        button.resize(80, 24)  # the dock is not laid out here
    plugin.velocity_flow.open_grid_velocity_dialog("A")
    _wheel(view)

    # Its default action, Fit: on the button's own part, clear of the menu arrow.
    _click(dock.fit_button, QPoint(4, dock.fit_button.height() // 2))

    clicked = _window(view)
    view.fit()
    assert clicked == pytest.approx(_window(view))
    _wheel(view)
    assert _window(view) != pytest.approx(clicked)
    assert dock.one_to_one_button.isEnabled()
    expected = true_scale_window(view.transform, *view._true_scale_inputs())
    _click(dock.one_to_one_button)
    assert _window(view) == pytest.approx(
        (expected.trace_lo, expected.trace_hi, expected.time_lo, expected.time_hi)
    )
    plugin.velocity_flow.velocity_dialog.reject()
    assert message_log == []


def test_no_velocity_point_or_pick_is_made_on_the_profile_while_open(plugin, message_log):
    from qgis.PyQt.QtCore import Qt

    s = plugin.session
    k1 = s.keys()[0]
    dock, view = plugin.profile_dock, plugin.profile_dock.view
    dock.set_velocity_fit_mode(True)
    picks = list(s.picks.picks_for(k1))
    plugin.velocity_flow.open_velocity_dialog(k1)
    assert view.navigate_only

    _click(view, _middle_of(view))  # a velocity point, in velocity mode
    _click(view, _middle_of(view), Qt.KeyboardModifier.ShiftModifier)  # a pick

    assert dock.velocity_points() == []
    assert s.picks.picks_for(k1) == picks
    plugin.velocity_flow.velocity_dialog.reject()
    assert not view.navigate_only
    _click(view, _middle_of(view))
    assert len(dock.velocity_points()) == 1  # and back once it is closed
    assert message_log == []


def test_the_rest_of_qgis_takes_no_input_while_open(plugin, message_log):
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtTest import QTest
    from qgis.PyQt.QtWidgets import QPushButton

    dock = plugin.profile_dock
    elsewhere = QPushButton("elsewhere", plugin.iface.mainWindow())
    clicks = []
    elsewhere.clicked.connect(lambda *_: clicks.append(True))
    assert dock.trim_button.isEnabled()
    plugin.velocity_flow.open_grid_velocity_dialog("A")
    try:
        _click(elsewhere)
        QTest.keyClick(elsewhere, Qt.Key.Key_Space)
        _click(dock.trim_button)  # on the Profile panel, but not a zoom

        assert clicks == []
        assert not dock.trim_button.isChecked()
        plugin.velocity_flow.velocity_dialog.reject()
        _click(elsewhere)
        assert clicks == [True]
    finally:
        elsewhere.deleteLater()
    assert message_log == []


def test_ok_still_applies_and_puts_the_working_line_back(plugin, message_log):
    s = plugin.session
    k1, k2 = s.keys()[:2]
    view = plugin.profile_dock.view
    view.zoom_at(2.0, 100.0, 50.0)
    before = _window(view)
    plugin.velocity_flow.open_grid_velocity_dialog("A")
    d = plugin.velocity_flow.velocity_dialog
    d.select_row(2)  # line 2's fit-2
    _wait()
    _wheel(view)

    d.accept()

    fit = s.line_for_key(k2).velocity_fits["fit-2"]
    assert s.grid("A").velocity.surface_velocity == pytest.approx(fit.v_m_ns, abs=1e-3)
    assert s.preview_key is None and s.current_key == k1
    assert _window(view) == pytest.approx(before)
    assert not view.navigate_only
    assert plugin.velocity_flow.velocity_dialog is None
    assert message_log == []


def test_cancel_after_zooming_on_the_working_line_puts_its_view_back(plugin, message_log):
    s = plugin.session
    k1 = s.keys()[0]
    view = plugin.profile_dock.view
    view.zoom_at(2.0, 100.0, 50.0)
    before = _window(view)
    velocity = s.resolved_velocity(k1).surface_velocity
    plugin.velocity_flow.open_velocity_dialog(k1)
    d = plugin.velocity_flow.velocity_dialog
    d.select_fit("fit-1")
    _wheel(view)
    _middle_drag(view)

    d.reject()

    assert _window(view) == pytest.approx(before)
    assert s.resolved_velocity(k1).surface_velocity == velocity
    assert message_log == []


def test_a_second_velocity_dialog_raises_the_open_one(plugin, message_log):
    plugin.velocity_flow.open_grid_velocity_dialog("A")
    first = plugin.velocity_flow.velocity_dialog

    plugin.velocity_flow.open_velocity_dialog(plugin.session.keys()[1])

    assert plugin.velocity_flow.velocity_dialog is first
    first.reject()
    assert message_log == []


def test_unload_with_a_velocity_dialog_open_closes_it(plugin, answer_modal, message_log):
    from qgis.PyQt.QtWidgets import QPushButton

    plugin.velocity_flow.open_grid_velocity_dialog("A")
    d = plugin.velocity_flow.velocity_dialog
    d.select_row(2)
    _wait()
    closed = []
    d.finished.connect(lambda result: closed.append(result))

    plugin.unload()

    assert closed == [QDialog.DialogCode.Rejected]
    assert plugin.velocity_flow.velocity_dialog is None
    elsewhere = QPushButton("elsewhere")
    clicks = []
    elsewhere.clicked.connect(lambda *_: clicks.append(True))
    _click(elsewhere)
    assert clicks == [True]  # the gate is gone
    elsewhere.deleteLater()


def test_the_pointer_leaving_the_map_keeps_the_reviewed_line(plugin, message_log):
    # The map clears its hover preview when the pointer leaves it; with the
    # dialog open, reaching the Profile panel must not drop the review's.
    from qgis.PyQt.QtCore import QEvent
    from qgis.PyQt.QtWidgets import QApplication

    s = plugin.session
    k2 = s.keys()[1]
    plugin.velocity_flow.open_grid_velocity_dialog("A")
    d = plugin.velocity_flow.velocity_dialog
    d.select_row(2)  # line 2's fit-2
    _wait()
    assert s.preview_key == k2

    QApplication.sendEvent(plugin.iface.mapCanvas().viewport(), QEvent(QEvent.Type.Leave))

    assert s.preview_key == k2
    d.reject()
    assert message_log == []


def test_the_trim_strip_is_off_while_a_velocity_dialog_is_open(plugin, message_log):
    dock = plugin.profile_dock
    plugin.velocity_flow.open_velocity_dialog(plugin.session.keys()[0])

    assert not dock.trim_strip.isEnabled()
    plugin.velocity_flow.velocity_dialog.reject()
    assert dock.trim_strip.isEnabled()
    assert message_log == []


def test_closing_the_site_closes_the_velocity_dialog(plugin, message_log):
    plugin.velocity_flow.open_grid_velocity_dialog("A")
    closed = []
    plugin.velocity_flow.velocity_dialog.finished.connect(closed.append)

    plugin.session.close_site()

    assert closed == [QDialog.DialogCode.Rejected]
    assert plugin.velocity_flow.velocity_dialog is None
    assert message_log == []
