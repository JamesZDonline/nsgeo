"""The line velocity dialog, and the saved fits drawn on the profile."""

from __future__ import annotations

import csv

import numpy as np
import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.model.survey import Line
from nsgeo.processing import build_step
from nsgeo.velocity import VelocityModel
from nsgeo.velocity_display import (
    rdp_from_velocity,
    rdp_number,
    rdp_sigma,
    same_velocity,
    velocity_number,
)
from nsgeo.velocity_fit import (
    CROSSES_CARRY_FIT,
    StoredFit,
    applied_fit_note,
    fit_at_zero,
    fit_hyperbola,
)
from nsgeo.velocity_spread import apex_trend, fit_spread
from nsgeo_qgis.ui.velocity_dialog import VelocityDialog
from plugin_testing import (
    CARRIED_WALK,
    CRS,
    SQUEEZED_WALK,
    WALK_CLICKS,
    WALK_N,
    WALK_TPM,
    apply_fit,
    click_header_section,
    click_table_cell,
    fit_saved_on,
    hyperbola_stored_fit,
    synthetic_dzt,
    synthetic_metres,
    walked_gps_line,
)
from qgis.core import Qgis
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QDialog, QFileDialog, QMessageBox

GRID = Grid("A", (500.0, 700.0), 12.0, 5.0, 11.0, "EPSG:32616", 0.5)


@pytest.fixture
def plugin(fake_iface, tmp_path, answer_modal):
    import nsgeo_qgis

    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    s = plugin.session
    s.new_site(tmp_path)
    s.add_grid(GRID)
    lines = [
        Line.open(
            synthetic_dzt(tmp_path / "raw", f"FILE__00{i}.DZT", n_traces=60),
            GridPlacement("A", "y", float(i), 0.0),
        )
        for i in (1, 2)
    ]
    s.add_lines(lines)
    for key, line in zip(s.keys(), lines, strict=True):
        s.set_profiles(key, line.load())
    s.open_line(s.keys()[0])
    plugin.profile_dock.view.resize(500, 300)
    try:
        yield plugin
    finally:
        plugin.unload()


def _average_text(v, sg):
    """What the average line reads for a mean v and its standard error `sg`
    (None for one or two fits, which show no ±)."""
    if sg is None:
        return f"{velocity_number(v)} m/ns · RDP {rdp_number(rdp_from_velocity(v))}"
    return (
        f"{velocity_number(v)} ± {velocity_number(sg)} m/ns · "
        f"RDP {rdp_number(rdp_from_velocity(v))} ± {rdp_number(rdp_sigma(v, sg))}"
    )


def _stored(t0, v, sigma=0.002, apex=30, n=4):
    """A saved fit from real points on the synthetic lines' wheel: measured
    again, it gives these t0, v and σ (its rms is what the points give)."""
    return hyperbola_stored_fit(synthetic_metres(), t0, v, sigma, apex=apex, n=n)


def _dialog(plugin, key=None):
    from nsgeo_qgis.ui.velocity_dialog import VelocityDialog

    key = key or plugin.session.keys()[0]
    return VelocityDialog(plugin.session, key)


def _save_fits(plugin, spec):
    """Save one fit per (v, sigma) on the first line, and return their ids and
    the dialog."""
    s, key = plugin.session, plugin.session.keys()[0]
    ids = [
        s.line_velocity.add_velocity_fit(key, _stored(12.0 + 9 * i, v, sg))
        for i, (v, sg) in enumerate(spec)
    ]
    return ids, _dialog(plugin)


_FIVE = ((0.10, 0.002), (0.11, 0.002), (0.12, 0.002), (0.13, 0.002), (0.17, 0.002))


def _row_text(dialog, row):
    table = dialog.table
    return " ".join(
        table.item(row, c).text() for c in range(table.columnCount()) if table.item(row, c)
    )


def test_the_dialog_lists_every_saved_fit_for_the_line(plugin):
    s, key = plugin.session, plugin.session.keys()[0]
    shallow = _stored(18.0, 0.0900, 0.0021, n=5)
    deep = _stored(41.0, 0.1200, 0.0034, n=7)
    s.line_velocity.add_velocity_fit(key, shallow)
    s.line_velocity.add_velocity_fit(key, deep)

    dialog = _dialog(plugin)

    assert dialog.table.rowCount() == 2
    for expected in ("18.0", "0.090", f"{shallow.rms_ns:.2f}", "5"):
        assert expected in _row_text(dialog, 0), _row_text(dialog, 0)
    for expected in ("41.0", "0.120", f"{deep.rms_ns:.2f}", "7"):
        assert expected in _row_text(dialog, 1), _row_text(dialog, 1)


def test_fits_of_another_line_are_not_listed(plugin):
    s = plugin.session
    s.line_velocity.add_velocity_fit(s.keys()[1], _stored(18.0, 0.09))
    assert _dialog(plugin, s.keys()[0]).table.rowCount() == 0


def test_rows_are_sorted_by_t0_whatever_order_they_were_saved_in(plugin):
    s, key = plugin.session, plugin.session.keys()[0]
    late = s.line_velocity.add_velocity_fit(key, _stored(60.0, 0.11))
    early = s.line_velocity.add_velocity_fit(key, _stored(12.0, 0.09))
    mid = s.line_velocity.add_velocity_fit(key, _stored(35.0, 0.10))
    dialog = _dialog(plugin)
    assert [dialog.fit_id_at_row(r) for r in range(3)] == [early, mid, late]


def test_selecting_a_fit_and_accepting_applies_its_velocity(plugin, drive_dialog):
    s, key = plugin.session, plugin.session.keys()[0]
    s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.0900))
    wanted = s.line_velocity.add_velocity_fit(key, _stored(41.0, 0.1200))
    calls = drive_dialog(VelocityDialog, "show", lambda d: (d.select_fit(wanted), d.accept()))

    plugin.velocity_flow.open_velocity_dialog(key)

    assert len(calls) == 1
    line = s.line_for_key(key)
    assert line.velocity == VelocityModel.constant(_stored(41.0, 0.1200).v_m_ns)
    assert line.velocity.surface_velocity == pytest.approx(0.12, abs=1e-12)
    assert line.velocity_from_fit == wanted


def test_the_dialog_opens_seeded_with_the_resolved_velocity(plugin):
    s, key = plugin.session, plugin.session.keys()[0]
    s.line_velocity.apply_line_velocity(key, VelocityModel.constant(0.0777), None)
    assert _dialog(plugin).spin.value() == pytest.approx(0.0777, abs=5e-4)


def test_the_dialog_seeds_from_the_grid_when_the_line_has_no_override(plugin):
    s, key = plugin.session, plugin.session.keys()[0]
    s.apply_grid_velocity("A", VelocityModel.constant(0.0888), None)
    assert s.line_for_key(key).velocity is None
    assert _dialog(plugin).spin.value() == pytest.approx(0.0888, abs=5e-4)


def test_the_dialog_seeds_from_the_header_dielectric_with_no_line_or_grid_velocity(plugin):
    s, key = plugin.session, plugin.session.keys()[0]
    line = s.line_for_key(key)
    assert line.velocity is None and s.grid_for_line(line).velocity is None
    expected = VelocityModel.from_dielectric(line.header.epsr).surface_velocity
    assert _dialog(plugin).spin.value() == pytest.approx(expected, abs=5e-4)


def test_the_spin_box_is_a_three_decimal_velocity_bounded_at_the_speed_of_light_in_air(plugin):
    dialog = _dialog(plugin)
    spin = dialog.spin
    assert (spin.minimum(), spin.maximum(), spin.decimals(), spin.singleStep()) == (
        0.0,
        0.3,
        3,
        0.001,
    )


def test_typing_a_velocity_with_no_fit_selected_still_applies_and_leaves_no_pointer(
    plugin, drive_dialog
):
    s, key = plugin.session, plugin.session.keys()[0]
    fit_id = s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.09))
    apply_fit(s, key, fit_id)  # the override came from the fit...
    drive_dialog(VelocityDialog, "show", lambda d: (d.spin.setValue(0.0850), d.accept()))

    plugin.velocity_flow.open_velocity_dialog(key)  # ...and then the user types a different number

    line = s.line_for_key(key)
    assert line.velocity == VelocityModel.constant(0.085)
    assert line.velocity_from_fit is None  # a typed number has no fit behind it


def test_typing_over_a_selected_fit_drops_the_fit_as_the_source(plugin):
    s, key = plugin.session, plugin.session.keys()[0]
    fit_id = s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.0900))
    dialog = _dialog(plugin)
    dialog.select_fit(fit_id)
    assert dialog.selected_fit_id() == fit_id
    dialog.spin.setValue(0.0950)
    assert dialog.selected_fit_id() is None
    assert dialog.velocity() == VelocityModel.constant(0.095)


def test_retyping_the_selected_fits_own_velocity_keeps_the_fit_as_the_source(plugin):
    s, key = plugin.session, plugin.session.keys()[0]
    fit_id = s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.0900))
    dialog = _dialog(plugin)
    dialog.select_fit(fit_id)
    dialog.spin.setValue(0.0950)
    dialog.spin.setValue(0.0900)
    assert dialog.selected_fit_id() == fit_id


def test_a_measured_line_velocity_names_the_fit_it_came_from(plugin):
    from nsgeo_qgis.ui.profile_dock import velocity_source

    s, key = plugin.session, plugin.session.keys()[0]
    fit_id = s.line_velocity.add_velocity_fit(key, _stored(18.4, 0.09))
    s.line_velocity.apply_line_velocity(key, VelocityModel.constant(0.09), None)
    assert velocity_source(s, key) == "line override"  # typed: no pointer yet
    apply_fit(s, key, fit_id)
    assert velocity_source(s, key) == "line override (fit at 18.4 ns)"
    assert "fit at 18.4 ns" in plugin.profile_dock.velocity_label.text()


def test_a_pointer_to_a_fit_that_is_gone_leaves_the_bare_source(plugin):
    import dataclasses

    from nsgeo.velocity_source import SourceFit, VelocitySource
    from nsgeo_qgis.ui.profile_dock import velocity_source

    s, key = plugin.session, plugin.session.keys()[0]
    s.line_velocity.apply_line_velocity(key, VelocityModel.constant(0.09), None)
    line = s.line_for_key(key)
    # A record whose member names a fit id the line does not have, as a hand-edited file leaves it.
    stored = _stored(18.4, 0.09)
    member = SourceFit.of(key, "gone", "L", stored)
    record = VelocitySource.from_fits([member], applied_at=None)
    dangling = dataclasses.replace(line, velocity_source=record)
    assert dangling.velocity_from_fit is None
    s._lines_by_key[key] = dangling
    assert velocity_source(s, key) == "line override"


def test_clear_override_removes_the_line_velocity_and_the_pointer(plugin, drive_dialog):
    from nsgeo_qgis.ui.profile_dock import velocity_source

    s, key = plugin.session, plugin.session.keys()[0]
    fit_id = s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.09))
    apply_fit(s, key, fit_id)
    assert velocity_source(s, key) == "line override (fit at 18.0 ns)"
    drive_dialog(VelocityDialog, "show", lambda d: d.clear_button.click())

    plugin.velocity_flow.open_velocity_dialog(key)

    line = s.line_for_key(key)
    assert line.velocity is None
    assert line.velocity_from_fit is None
    assert velocity_source(s, key) == "header ε 14"  # falls back to the grid, then the header
    assert fit_id in line.velocity_fits  # the measurement itself is kept


def test_clear_override_is_reachable_with_no_override_set(plugin):
    dialog = _dialog(plugin)
    assert dialog.clear_button.isEnabled()
    dialog.clear_button.click()
    assert dialog.velocity() is None
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_cancel_changes_nothing(plugin, drive_dialog):
    s, key = plugin.session, plugin.session.keys()[0]
    before = s.line_for_key(key)
    drive_dialog(VelocityDialog, "show", lambda d: (d.spin.setValue(0.2), d.reject()))

    plugin.velocity_flow.open_velocity_dialog(key)

    assert s.line_for_key(key) == before
    assert s.line_for_key(key) is before  # not even replaced by an equal copy (#89)


def test_a_stale_key_is_reported_not_raised(plugin, fake_iface):
    # the autouse fixture fails on a swallowed error
    plugin.velocity_flow.open_velocity_dialog("no-such-line")
    assert "no-such-line" in fake_iface.messageBar().currentItem().text()


def test_a_line_whose_velocity_cannot_be_resolved_is_reported_not_raised(
    plugin, fake_iface, monkeypatch
):
    # A header with epsr 0 loads fine and makes resolved_velocity raise ValueError.
    def boom(key):
        raise ValueError("relative dielectric permittivity must be positive, got 0.0")

    monkeypatch.setattr(plugin.session, "resolved_velocity", boom)
    plugin.velocity_flow.open_velocity_dialog(plugin.session.keys()[0])
    assert "permittivity" in fake_iface.messageBar().currentItem().text()


def test_a_zero_velocity_cannot_be_applied(plugin):
    dialog = _dialog(plugin)
    dialog.spin.setValue(0.0)
    assert not dialog.apply_button.isEnabled()
    assert dialog.spin.specialValueText() == "required"
    dialog.spin.setValue(0.05)
    assert dialog.apply_button.isEnabled()


def test_applying_a_fit_stores_its_exact_velocity_not_the_spin_boxs_rounding(plugin):
    s, key = plugin.session, plugin.session.keys()[0]
    fit_id = s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.09004))
    dialog = _dialog(plugin)
    dialog.select_fit(fit_id)
    exact = s.line_for_key(key).velocity_fits[fit_id].v_m_ns
    assert exact == pytest.approx(0.09004, abs=1e-12)
    assert dialog.velocity() == VelocityModel.constant(exact)  # spin shows 0.0900


# ---- the far-from-the-others flag, pinned with literal numbers ---------------


def test_a_fit_far_from_four_others_is_flagged_and_ticking_does_not_move_it(plugin):
    # others 0.10..0.13: mean 0.115, SD 0.0129; the 5-fit limit is 3.56 SD = 0.046,
    # so 0.17 (0.055 out, 4.3 SD) is far
    ids, dialog = _save_fits(plugin, _FIVE)
    assert dialog.flagged_fit_ids() == {ids[4]}
    row = next(r for r in range(5) if dialog.fit_id_at_row(r) == ids[4])
    assert dialog.flag_text(row) == "far from the other fits"
    dialog.set_ticked([(plugin.session.keys()[0], ids[0]), (plugin.session.keys()[0], ids[1])])
    assert dialog.flagged_fit_ids() == {ids[4]}
    dialog.set_ticked([])
    assert dialog.flagged_fit_ids() == {ids[4]}
    assert dialog.flag_text(row) == "far from the other fits"


def test_four_fits_flag_nothing_however_far(plugin):
    _, dialog = _save_fits(plugin, [(0.10, 0.002)] * 3 + [(0.20, 0.002)])
    assert dialog.flagged_fit_ids() == frozenset()
    assert all(dialog.flag_text(r) == "" for r in range(4))


def test_a_poorly_constrained_fit_is_flagged(plugin):
    ids, dialog = _save_fits(plugin, [(0.1, 0.025), (0.1, 0.019)])
    by_id = {dialog.fit_id_at_row(r): dialog.flag_text(r) for r in range(2)}
    assert by_id[ids[0]] == "poorly constrained"
    assert by_id[ids[1]] == ""


def test_both_flags_read_far_then_poorly(plugin):
    spec = list(_FIVE[:4]) + [(0.17, 0.04)]
    ids, dialog = _save_fits(plugin, spec)
    row = next(r for r in range(5) if dialog.fit_id_at_row(r) == ids[4])
    assert dialog.flag_text(row) == "far from the other fits; poorly constrained"


def test_the_table_has_no_plus_minus(plugin):
    _save_fits(plugin, [(0.1, 0.002)])
    dialog = _dialog(plugin)
    headers = [
        dialog.table.horizontalHeaderItem(c).text() for c in range(dialog.table.columnCount())
    ]
    assert "v (m/ns)" in headers and "RDP" in headers
    assert not any("±" in h or "σ" in h for h in headers)
    assert "±" not in _row_text(dialog, 0)


def test_a_single_fit_is_never_flagged(plugin):
    s, key = plugin.session, plugin.session.keys()[0]
    s.line_velocity.add_velocity_fit(key, _stored(10.0, 0.09))
    assert _dialog(plugin).flagged_fit_ids() == frozenset()


# ---- saved fits drawn on the profile ---------------------------------------


def test_each_saved_fit_reaches_the_view_as_a_curve_separate_from_the_working_fit(plugin):
    s, key = plugin.session, plugin.session.keys()[0]
    view = plugin.profile_dock.view
    s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.09))
    s.line_velocity.add_velocity_fit(key, _stored(41.0, 0.12, apex=20))

    assert len(view._saved_velocity_curves) == 2
    assert all(len(c) >= 2 for c in view._saved_velocity_curves)
    assert view._velocity_curve == []  # the working fit is a different list
    apexes = sorted(min(c, key=lambda p: p[1])[0] for c in view._saved_velocity_curves)
    assert apexes[0] == pytest.approx(20, abs=0.5)
    assert apexes[1] == pytest.approx(30, abs=0.5)


def test_saved_curves_follow_the_open_line(plugin):
    s = plugin.session
    s.line_velocity.add_velocity_fit(s.keys()[0], _stored(18.0, 0.09))
    view = plugin.profile_dock.view
    assert len(view._saved_velocity_curves) == 1

    s.open_line(s.keys()[1])
    assert view._saved_velocity_curves == []

    s.open_line(s.keys()[0])
    assert len(view._saved_velocity_curves) == 1


def test_a_saved_curve_is_drawn_differently_from_the_working_fit_over_the_same_geometry(plugin):
    view = plugin.profile_dock.view
    curve = [(float(t), 10.0 + 0.5 * t) for t in range(60)]
    view.grab()  # warm-up: the first paint after a change is not the settled one
    view.set_saved_velocity_fits([curve])
    view.grab()
    saved_only = view.grab().toImage()
    view.set_saved_velocity_fits([])
    view.set_velocity_fit([], curve)
    view.grab()
    working_only = view.grab().toImage()
    view.set_velocity_fit([], [])
    none = view.grab().toImage()
    assert saved_only != none and working_only != none  # both really drew
    assert saved_only != working_only

    # Fainter, not merely different: the strongest pixel a saved curve leaves
    # is well short of the working curve's. A saved curve at full alpha would
    # reach the working curve's peak, whatever its line width.
    def _peak(img):
        peak = 0
        for y in range(img.height()):
            for x in range(img.width()):
                a, b = img.pixelColor(x, y), none.pixelColor(x, y)
                peak = max(
                    peak,
                    abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue()),
                )
        return peak

    assert _peak(saved_only) < 0.6 * _peak(working_only)


def test_drawing_the_saved_curves_changes_the_picture(plugin):
    s, key = plugin.session, plugin.session.keys()[0]
    view = plugin.profile_dock.view
    s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.09))
    with_curve = view.grab().toImage()
    view.set_saved_velocity_fits([])
    assert view.grab().toImage() != with_curve


# ---- deleting a saved fit ----------------------------------------------------


def _answer_delete(answer_modal, button):
    """Answer the delete prompt. Later questions (unload's save prompt) get
    the same answer, which is harmless in a throwaway site folder."""
    return answer_modal(QMessageBox, "question", button)


def test_delete_is_enabled_only_while_a_fit_is_selected(plugin):
    s, key = plugin.session, plugin.session.keys()[0]
    fit_id = s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.09))
    dialog = _dialog(plugin)
    assert not dialog.delete_button.isEnabled()

    dialog.select_fit(fit_id)
    assert dialog.delete_button.isEnabled()

    dialog.table.clearSelection()
    assert not dialog.delete_button.isEnabled()


def test_delete_asks_which_fit_then_removes_it_from_the_line_and_the_list(plugin, answer_modal):
    s, key = plugin.session, plugin.session.keys()[0]
    keep = s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.0900))
    bad = s.line_velocity.add_velocity_fit(key, _stored(41.0, 0.1500, 0.0040))
    asked = _answer_delete(answer_modal, QMessageBox.StandardButton.Yes)
    dialog = _dialog(plugin)
    dialog.select_fit(bad)

    dialog.delete_button.click()

    (args, _), *_ = asked
    assert "41.0 ns" in args[2] and "0.150" in args[2]  # names the fit being deleted
    assert set(s.line_for_key(key).velocity_fits) == {keep}
    assert dialog.table.rowCount() == 1
    assert dialog.fit_id_at_row(0) == keep
    assert not dialog.delete_button.isEnabled()  # nothing is selected any more


def test_answering_no_keeps_the_fit(plugin, answer_modal):
    s, key = plugin.session, plugin.session.keys()[0]
    fit_id = s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.09))
    _answer_delete(answer_modal, QMessageBox.StandardButton.No)
    dialog = _dialog(plugin)
    dialog.select_fit(fit_id)

    dialog.delete_button.click()

    assert fit_id in s.line_for_key(key).velocity_fits
    assert dialog.table.rowCount() == 1


def test_delete_asks_without_sigma(plugin, answer_modal):
    s, key = plugin.session, plugin.session.keys()[0]
    fit_id = s.line_velocity.add_velocity_fit(key, _stored(6.0, 0.128))
    asked = _answer_delete(answer_modal, QMessageBox.StandardButton.No)
    dialog = _dialog(plugin)
    dialog.select_fit(fit_id)

    dialog.delete_button.click()

    (args, _), *_ = asked
    assert args[2].splitlines()[0] == "Delete the fit at 6.0 ns (0.128 m/ns)?", args[2]
    assert "±" not in args[2]


def test_deleting_the_odd_fit_out_clears_the_far_flag_on_the_rest(plugin, answer_modal):
    ids, dialog = _save_fits(plugin, _FIVE)
    assert dialog.flagged_fit_ids() == {ids[4]}
    _answer_delete(answer_modal, QMessageBox.StandardButton.Yes)
    dialog.select_fit(ids[4])

    dialog.delete_button.click()

    assert dialog.flagged_fit_ids() == frozenset()
    assert all(dialog.flag_text(r) == "" for r in range(4))


def test_deleting_the_fit_behind_the_velocity_says_the_velocity_stays(plugin, answer_modal):
    from nsgeo_qgis.ui.profile_dock import velocity_source

    s, key = plugin.session, plugin.session.keys()[0]
    fit_id = s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.0900))
    apply_fit(s, key, fit_id)
    asked = _answer_delete(answer_modal, QMessageBox.StandardButton.Yes)
    dialog = _dialog(plugin)  # opens with the applied fit selected

    dialog.delete_button.click()

    (args, _), *_ = asked
    assert "line's velocity" in args[2]  # the prompt warns before, not after
    assert s.line_for_key(key).velocity == VelocityModel.constant(_stored(18.0, 0.0900).v_m_ns)
    assert velocity_source(s, key) == "line override"


def test_the_prompt_for_a_fit_not_behind_the_velocity_does_not_mention_the_velocity(
    plugin, answer_modal
):
    s, key = plugin.session, plugin.session.keys()[0]
    fit_id = s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.0900))
    asked = _answer_delete(answer_modal, QMessageBox.StandardButton.Yes)
    dialog = _dialog(plugin)
    dialog.select_fit(fit_id)

    dialog.delete_button.click()

    (args, _), *_ = asked
    assert "line's velocity" not in args[2]


def test_after_a_delete_the_spin_box_shows_the_lines_own_velocity_again(plugin, answer_modal):
    s, key = plugin.session, plugin.session.keys()[0]
    s.line_velocity.apply_line_velocity(key, VelocityModel.constant(0.0777), None)
    bad = s.line_velocity.add_velocity_fit(key, _stored(41.0, 0.1500))
    _answer_delete(answer_modal, QMessageBox.StandardButton.Yes)
    dialog = _dialog(plugin)
    dialog.select_fit(bad)
    assert dialog.spin.value() == pytest.approx(0.15)  # selecting copied the fit's velocity

    dialog.delete_button.click()

    assert dialog.spin.value() == pytest.approx(0.0777, abs=5e-4)  # not the deleted fit's number
    assert dialog.selected_fit_id() is None


def test_a_delete_stands_even_when_the_dialog_is_then_cancelled(plugin, answer_modal, drive_dialog):
    s, key = plugin.session, plugin.session.keys()[0]
    bad = s.line_velocity.add_velocity_fit(key, _stored(41.0, 0.15))
    _answer_delete(answer_modal, QMessageBox.StandardButton.Yes)
    drive_dialog(
        VelocityDialog, "show", lambda d: (d.select_fit(bad), d.delete_button.click(), d.reject())
    )

    plugin.velocity_flow.open_velocity_dialog(key)

    line = s.line_for_key(key)
    assert line.velocity_fits == {}
    assert line.velocity is None  # deleting set no velocity on the way


# ---- the selected fit, lit on the profile -------------------------------------


def _highlighted_apex(view):
    i = view._saved_velocity_highlight
    if i is None:
        return None
    return min(view._saved_velocity_curves[i], key=lambda p: p[1])[0]


def test_the_fit_selected_in_the_dialog_is_lit_on_the_profile_until_it_closes(plugin, drive_dialog):
    s, key = plugin.session, plugin.session.keys()[0]
    view = plugin.profile_dock.view
    s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.09, apex=30))
    shallow_left = s.line_velocity.add_velocity_fit(key, _stored(12.0, 0.12, apex=20))
    deep = s.line_velocity.add_velocity_fit(key, _stored(41.0, 0.10, apex=40))
    seen = []

    def _drive(d):
        d.select_fit(shallow_left)
        seen.append(_highlighted_apex(view))
        d.select_fit(deep)
        seen.append(_highlighted_apex(view))
        d.reject()

    drive_dialog(VelocityDialog, "show", _drive)

    plugin.velocity_flow.open_velocity_dialog(key)

    assert seen[0] == pytest.approx(20, abs=0.5)
    assert seen[1] == pytest.approx(40, abs=0.5)
    assert view._saved_velocity_highlight is None


def test_the_fit_behind_the_velocity_is_lit_as_the_dialog_opens(plugin, drive_dialog):
    s, key = plugin.session, plugin.session.keys()[0]
    view = plugin.profile_dock.view
    s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.09, apex=30))
    applied = s.line_velocity.add_velocity_fit(key, _stored(41.0, 0.12, apex=20))
    apply_fit(s, key, applied)
    seen = []
    drive_dialog(
        VelocityDialog, "show", lambda d: (seen.append(_highlighted_apex(view)), d.reject())
    )

    plugin.velocity_flow.open_velocity_dialog(key)

    assert seen == [pytest.approx(20, abs=0.5)]


def test_a_deleted_fit_is_no_longer_lit(plugin, answer_modal, drive_dialog):
    s, key = plugin.session, plugin.session.keys()[0]
    view = plugin.profile_dock.view
    s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.09, apex=30))
    bad = s.line_velocity.add_velocity_fit(key, _stored(41.0, 0.15, apex=20))
    _answer_delete(answer_modal, QMessageBox.StandardButton.Yes)
    seen = []

    def _drive(d):
        d.select_fit(bad)
        d.delete_button.click()
        seen.append((view._saved_velocity_highlight, len(view._saved_velocity_curves)))
        d.reject()

    drive_dialog(VelocityDialog, "show", _drive)

    plugin.velocity_flow.open_velocity_dialog(key)

    assert seen == [(None, 1)]


def test_a_dialog_for_a_line_the_profile_is_not_showing_lights_nothing(plugin, drive_dialog):
    s = plugin.session
    other = s.keys()[1]
    view = plugin.profile_dock.view
    s.line_velocity.add_velocity_fit(s.keys()[0], _stored(18.0, 0.09))
    fit_id = s.line_velocity.add_velocity_fit(other, _stored(41.0, 0.12))
    seen = []
    drive_dialog(
        VelocityDialog,
        "show",
        lambda d: (d.select_fit(fit_id), seen.append(view._saved_velocity_highlight), d.reject()),
    )

    plugin.velocity_flow.open_velocity_dialog(other)

    assert seen == [None]


def test_a_lit_saved_curve_is_drawn_stronger_than_an_unlit_one(plugin):
    view = plugin.profile_dock.view
    curve = [(float(t), 10.0 + 0.5 * t) for t in range(60)]
    view.set_saved_velocity_fits([])
    view.grab()  # warm-up: the first paint after a change is not the settled one
    none = view.grab().toImage()
    view.set_saved_velocity_fits([curve])
    view.grab()
    unlit = view.grab().toImage()
    view.set_saved_velocity_fits([curve], highlighted=0)
    view.grab()
    lit = view.grab().toImage()

    def _ink(img):
        """Summed colour change against the empty picture: more, stronger
        pixels means a bolder line."""
        total = 0
        for y in range(img.height()):
            for x in range(img.width()):
                a, b = img.pixelColor(x, y), none.pixelColor(x, y)
                total += abs(a.red() - b.red()) + abs(a.green() - b.green())
                total += abs(a.blue() - b.blue())
        return total

    assert _ink(lit) > 2 * _ink(unlit) > 0


def test_deleting_another_fit_leaves_the_applied_fit_selected_so_apply_keeps_it(
    plugin, answer_modal, drive_dialog
):
    s, key = plugin.session, plugin.session.keys()[0]
    applied = s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.09123456))
    other = s.line_velocity.add_velocity_fit(key, _stored(41.0, 0.15))
    apply_fit(s, key, applied)
    _answer_delete(answer_modal, QMessageBox.StandardButton.Yes)
    drive_dialog(
        VelocityDialog,
        "show",
        lambda d: (d.select_fit(other), d.delete_button.click(), d.accept()),
    )

    plugin.velocity_flow.open_velocity_dialog(key)

    line = s.line_for_key(key)
    assert line.velocity_from_fit == applied
    exact = _stored(18.0, 0.09123456).v_m_ns
    assert line.velocity == VelocityModel.constant(exact)  # not the box's 0.0912


def test_apply_after_deleting_the_fit_behind_the_velocity_keeps_the_velocity_exactly(
    plugin, answer_modal, drive_dialog
):
    s, key = plugin.session, plugin.session.keys()[0]
    applied = s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.09123456))
    apply_fit(s, key, applied)
    _answer_delete(answer_modal, QMessageBox.StandardButton.Yes)
    drive_dialog(VelocityDialog, "show", lambda d: (d.delete_button.click(), d.accept()))

    plugin.velocity_flow.open_velocity_dialog(key)

    line = s.line_for_key(key)
    exact = _stored(18.0, 0.09123456).v_m_ns
    assert line.velocity == VelocityModel.constant(exact)  # "stays as it is"
    assert line.velocity_from_fit is None


def test_an_untouched_apply_on_a_line_with_no_override_creates_none(
    plugin, drive_dialog, message_log
):
    """Spec 7.2 rule 1: an untouched Apply changes nothing. The box shows the
    velocity in force (the grid's or the header's) and Apply used to pin it,
    rounded to 4 dp, as the line's own override."""
    s, key = plugin.session, plugin.session.keys()[0]
    assert s.line_for_key(key).velocity is None
    drive_dialog(VelocityDialog, "show", lambda d: d.accept())

    plugin.velocity_flow.open_velocity_dialog(key)

    line = s.line_for_key(key)
    assert line.velocity is None and line.velocity_source is None
    assert message_log == []

    s.apply_grid_velocity("A", VelocityModel.constant(0.0912345), None)
    plugin.velocity_flow.open_velocity_dialog(key)
    line = s.line_for_key(key)
    assert line.velocity is None and line.velocity_source is None
    assert message_log == []


def test_an_untouched_apply_writes_nothing(plugin, drive_dialog, message_log):
    s, key = plugin.session, plugin.session.keys()[0]
    for override in (None, VelocityModel.constant(0.09123456)):
        s.line_velocity.apply_line_velocity(key, override, None)
        s._set_dirty(False)
        changed, dirtied = [], []
        s.lines_changed.connect(lambda changed=changed: changed.append(1))
        s.dirty_changed.connect(dirtied.append)
        drive_dialog(VelocityDialog, "show", lambda d: d.accept())

        plugin.velocity_flow.open_velocity_dialog(key)

        assert changed == [] and dirtied == []
        assert not s.dirty
        assert s.line_for_key(key).velocity == override
    assert message_log == []


def test_a_number_typed_on_a_line_with_no_override_sets_one(plugin, drive_dialog, message_log):
    s, key = plugin.session, plugin.session.keys()[0]
    drive_dialog(VelocityDialog, "show", lambda d: (d.spin.setValue(0.0950), d.accept()))

    plugin.velocity_flow.open_velocity_dialog(key)

    assert s.line_for_key(key).velocity == VelocityModel.constant(0.095)
    assert s.line_for_key(key).velocity_source is None
    assert message_log == []


def test_a_number_typed_over_the_untouched_override_still_applies(plugin, drive_dialog):
    s, key = plugin.session, plugin.session.keys()[0]
    s.line_velocity.apply_line_velocity(key, VelocityModel.constant(0.09123456), None)
    drive_dialog(VelocityDialog, "show", lambda d: (d.spin.setValue(0.0950), d.accept()))

    plugin.velocity_flow.open_velocity_dialog(key)

    assert s.line_for_key(key).velocity == VelocityModel.constant(0.095)


def test_a_lit_saved_curve_shows_over_a_working_curve_on_the_same_line(plugin):
    """Select the fit just saved from the working points, and the two curves
    coincide: the lit one must still be visible."""
    view = plugin.profile_dock.view
    curve = [(float(t), 10.0 + 0.5 * t) for t in range(60)]

    def _picture(working, saved, highlighted):
        view.set_velocity_fit([], working)
        view.set_saved_velocity_fits(saved, highlighted=highlighted)
        view.grab()  # warm-up: the first paint after a change is not the settled one
        return view.grab().toImage()

    def _ink(a, b):
        total = 0
        for y in range(a.height()):
            for x in range(a.width()):
                p, q = a.pixelColor(x, y), b.pixelColor(x, y)
                total += abs(p.red() - q.red()) + abs(p.green() - q.green())
                total += abs(p.blue() - q.blue())
        return total

    none = _picture([], [], None)
    lit_alone = _picture([], [curve], 0)
    unlit = _picture(curve, [curve], None)
    lit = _picture(curve, [curve], 0)
    # Lighting the curve changes at least a third as much ink as the lit curve
    # makes on its own: antialiased edges peeking out from under the working
    # curve are not "visible".
    assert _ink(lit, unlit) > _ink(lit_alone, none) / 3


def _hyperbola_fit(plugin, key=None):
    """A real hyperbola (t0 20 ns, v 0.1) saved on the radar clock with no step."""
    key = key or plugin.session.keys()[0]
    distance = plugin.session.line_for_key(key).distance_along()
    traces = (30, 15, 45, 5, 55)
    x = np.array([distance[t] for t in traces])
    t = np.sqrt(400.0 + (4.0 / 0.01) * (x - x[0]) ** 2)
    fitted = fit_hyperbola(x, t, x[0])
    return StoredFit(
        fitted.t0_ns,
        fitted.v_m_ns,
        fitted.v_stderr_m_ns,
        fitted.rms_ns,
        30,
        tuple((tr, float(ti)) for tr, ti in zip(traces, t, strict=True)),
        "2026-11-10T00:00:00+00:00",
    )


def _rescale(session, key, scale):
    """Set line `key`'s Scale, as the Edit lines table does."""
    from nsgeo_qgis.line_edit import LineEdit

    outcome = session.edit_lines([LineEdit(key, session.line_for_key(key).placement, scale=scale)])
    assert outcome.changed == (key,)


def test_the_dialog_lists_each_fit_at_the_lines_current_scale(plugin, message_log):
    # #161: a fit made at Scale 1 is measured at the line's new spacing. A
    # Scale stretches every distance alike, so the velocity stretches with it.
    s, key = plugin.session, plugin.session.keys()[0]
    stored = _hyperbola_fit(plugin)
    s.line_velocity.add_velocity_fit(key, stored)
    _rescale(s, key, 1.05)

    dialog = _dialog(plugin)

    assert dialog.table.item(0, 2).text().startswith(f"{velocity_number(stored.v_m_ns * 1.05)}")
    assert message_log == []


def test_a_saved_curve_stays_on_its_points_after_a_scale_change(plugin, message_log):
    # #161: the stored points are trace indices; the curve drawn through them
    # must still pass through them once the traces sit further apart.
    s, key = plugin.session, plugin.session.keys()[0]
    stored = _hyperbola_fit(plugin)
    s.line_velocity.add_velocity_fit(key, stored)
    _rescale(s, key, 1.05)

    (curve,) = plugin.profile_dock.view._saved_velocity_curves
    traces, times = np.array(curve).T
    for trace, t_ns in stored.points:
        assert np.interp(trace, traces, times) == pytest.approx(t_ns, abs=0.05)
    assert message_log == []


def test_an_applied_velocity_stays_put_and_is_flagged_after_a_scale_change(
    plugin, drive_dialog, message_log
):
    # #161, as time zero's decision 6: the applied value changes only when
    # the user applies again; the dialog says the fit now measures otherwise.
    s, key = plugin.session, plugin.session.keys()[0]
    stored = _hyperbola_fit(plugin)
    fit_id = s.line_velocity.add_velocity_fit(key, stored)
    apply_fit(s, key, fit_id)
    before = s.line_for_key(key)
    _rescale(s, key, 1.05)
    current = stored.v_m_ns * 1.05

    dialog = _dialog(plugin)

    assert (
        f"applied {velocity_number(stored.v_m_ns)}; now measures {velocity_number(current)}"
        in dialog.flag_text(0)
    )
    assert f"now gives {velocity_number(current)}" in dialog.source_note_text()
    assert s.line_for_key(key).velocity == before.velocity

    def _click_then_accept(d):
        d.table.cellClicked.emit(0, 2)
        d.accept()

    drive_dialog(VelocityDialog, "show", _click_then_accept)
    plugin.velocity_flow.open_velocity_dialog(key)
    line = s.line_for_key(key)
    assert line.velocity.surface_velocity == pytest.approx(current, rel=1e-9)
    assert line.velocity_from_fit == fit_id
    assert message_log == []


def test_the_dialog_lists_each_fit_at_the_lines_current_zero(plugin):
    s, key = plugin.session, plugin.session.keys()[0]
    stored = _hyperbola_fit(plugin)
    s.line_velocity.add_velocity_fit(key, stored)
    s.append_step(key, build_step("time_zero", mode="sample", sample=80))
    distance = s.line_for_key(key).distance_along()
    moved = fit_at_zero(stored, distance, s.line_zero(key))
    assert moved.v_m_ns != pytest.approx(stored.v_m_ns, abs=1e-5)

    dialog = _dialog(plugin)

    cell = dialog.table.item(0, 2).text()
    assert cell.startswith(f"{velocity_number(moved.v_m_ns)}")
    assert not cell.startswith(f"{velocity_number(stored.v_m_ns)}")


def test_the_dialog_flags_an_applied_velocity_its_fit_no_longer_measures(
    plugin, drive_dialog, message_log
):
    # Spec 7.2 rule 1 and 7.3: opening and applying changes nothing; adopting
    # the re-measured number takes a deliberate click on the row.
    s, key = plugin.session, plugin.session.keys()[0]
    stored = _hyperbola_fit(plugin)
    fit_id = s.line_velocity.add_velocity_fit(key, stored)
    apply_fit(s, key, fit_id)
    before = s.line_for_key(key)
    s.append_step(key, build_step("time_zero", mode="sample", sample=80))
    distance = s.line_for_key(key).distance_along()
    current = fit_at_zero(stored, distance, s.line_zero(key)).v_m_ns
    assert not same_velocity(current, stored.v_m_ns)
    assert applied_fit_note(stored.v_m_ns, current)

    dialog = _dialog(plugin)

    assert applied_fit_note(stored.v_m_ns, current) in dialog.flag_text(0)
    assert dialog.flag_text(0)
    assert dialog.highlighted_fit_id() == fit_id  # selected for the profile curve
    assert dialog.spin.value() == pytest.approx(stored.v_m_ns, abs=1e-4)  # box not filled
    drive_dialog(VelocityDialog, "show", lambda d: d.accept())
    plugin.velocity_flow.open_velocity_dialog(key)
    line = s.line_for_key(key)
    assert line.velocity == before.velocity
    assert line.velocity_source == before.velocity_source

    def _click_then_accept(d):
        d.table.cellClicked.emit(0, 2)
        d.accept()

    drive_dialog(VelocityDialog, "show", _click_then_accept)
    plugin.velocity_flow.open_velocity_dialog(key)
    line = s.line_for_key(key)
    assert line.velocity == VelocityModel.constant(current)
    assert line.velocity_from_fit == fit_id
    assert line.velocity_source.members[0].v_m_ns == current
    assert line.velocity_source != before.velocity_source
    assert message_log == []


def test_an_untouched_apply_keeps_a_single_fit_record_and_its_date(
    plugin, drive_dialog, message_log
):
    s, key = plugin.session, plugin.session.keys()[0]
    ids = _save_three(plugin)
    record = _record_of(plugin, ids[:1], applied_at="2026-11-01T00:00:00Z")
    drive_dialog(VelocityDialog, "show", lambda d: d.accept())
    plugin.velocity_flow.open_velocity_dialog(key)
    line = s.line_for_key(key)
    assert line.velocity_source == record
    assert line.velocity_source.applied_at == "2026-11-01T00:00:00Z"
    assert message_log == []


def test_ticking_and_unticking_through_the_table_updates_the_average(plugin, message_log):
    ids = _save_three(plugin)
    dialog = _dialog(plugin)
    dialog.table.item(2, 0).setCheckState(Qt.CheckState.Unchecked)
    v, sg = _expected_mean(_THREE[:2])
    assert dialog.average_text() == _average_text(v, sg)
    assert dialog.average_meta_text().startswith("2 fits · apex from 9.8 to 15.0 ns")
    assert dialog.all_check.checkState() == Qt.CheckState.PartiallyChecked
    assert dialog.ticked_refs() == _refs(plugin, ids[:2])
    dialog.table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
    dialog.table.item(1, 0).setCheckState(Qt.CheckState.Unchecked)
    assert dialog.average_text() == "No fits ticked"
    assert dialog.all_check.checkState() == Qt.CheckState.Unchecked
    dialog.table.item(1, 0).setCheckState(Qt.CheckState.Checked)
    assert dialog.average_meta_text() == "1 fit · apex 15.0 ns"
    assert message_log == []


def test_clicking_the_all_box_cycles_checked_and_unchecked(plugin, message_log):
    _save_three(plugin)
    dialog = _dialog(plugin)
    dialog.table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
    assert dialog.all_check.checkState() == Qt.CheckState.PartiallyChecked
    dialog.all_check.click()  # partly -> all
    assert dialog.all_check.checkState() == Qt.CheckState.Checked
    assert len(dialog.ticked_refs()) == 3
    assert dialog.average_meta_text().startswith("3 fits")
    dialog.all_check.click()  # all -> none
    assert dialog.all_check.checkState() == Qt.CheckState.Unchecked
    assert dialog.ticked_refs() == []
    assert dialog.average_text() == "No fits ticked"
    dialog.all_check.click()
    assert len(dialog.ticked_refs()) == 3
    assert message_log == []


def test_a_pick_is_kept_when_an_unusable_row_is_then_selected(plugin, message_log):
    import dataclasses

    s, key = plugin.session, plugin.session.keys()[0]
    good = s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.0912))
    bad = dataclasses.replace(
        _hyperbola_fit(plugin),
        points=tuple(
            (tr, 0.1 + 0.01 * i) for i, (tr, _) in enumerate(_hyperbola_fit(plugin).points)
        ),
    )
    bad_id = s.line_velocity.add_velocity_fit(key, bad)
    s.append_step(key, build_step("time_zero", mode="sample", sample=51))
    dialog = _dialog(plugin)
    assert (key, bad_id) in dialog._unusable  # keyed by line too: every line has a fit-1
    dialog.select_fit(good)
    held = dialog.spin.value()
    dialog.select_fit(bad_id)
    assert dialog.spin.value() == held  # still A's value
    _apply(plugin, dialog)
    assert s.line_for_key(key).velocity_from_fit == good
    assert message_log == []


def test_a_real_click_in_a_tick_cell_off_the_box_does_not_pick(plugin, shown, message_log):
    # The click selects the row (an unselected one), which is what used to
    # pick: a selection made from the tick column must not fill the box.
    from nsgeo.velocity_source import METHOD_FIT, METHOD_MEAN

    ids = _save_three(plugin)
    dialog = shown(_dialog(plugin))
    dialog.use_average_button.click()
    held = dialog.spin.value()

    click_table_cell(dialog.table, 2, 0, right_edge=True)  # the 0.0920 fit's tick cell

    assert dialog.table.item(2, 0).checkState() == Qt.CheckState.Checked  # off the box
    assert dialog.highlighted_fit_id() == ids[2]  # selected, for the curve
    assert dialog.spin.value() == held
    source = dialog.chosen_source()
    assert source.method == METHOD_MEAN
    assert [m.fit_id for m in source.members] == ids  # the average stays the record

    click_table_cell(dialog.table, 1, 2)  # a data cell does pick
    assert dialog.spin.value() == pytest.approx(0.0910)
    source = dialog.chosen_source()
    assert source.method == METHOD_FIT and source.members[0].fit_id == ids[1]
    assert message_log == []


def test_arrow_keys_in_the_tick_column_pick_the_fit_they_reach(plugin, shown, message_log):
    # Tab lands the keyboard on the tick column; Up and Down there must pick
    # as they do in any other column (#189). Only a mouse press on the tick
    # cell ticks without picking.
    from nsgeo.velocity_source import METHOD_FIT
    from qgis.PyQt.QtTest import QTest

    ids = _save_three(plugin)
    dialog = shown(_dialog(plugin))
    dialog.table.setFocus()
    dialog.table.setCurrentCell(0, 0)
    assert dialog.table.currentColumn() == 0

    QTest.keyClick(dialog.table, Qt.Key.Key_Down)

    assert dialog.table.currentRow() == 1 and dialog.table.currentColumn() == 0
    assert dialog.spin.value() == pytest.approx(0.0910)
    source = dialog.chosen_source()
    assert source.method == METHOD_FIT and source.members[0].fit_id == ids[1]

    QTest.keyClick(dialog.table, Qt.Key.Key_Down)
    assert dialog.spin.value() == pytest.approx(0.0920)
    assert message_log == []


def test_the_tick_column_is_only_as_wide_as_its_box(plugin, shown, message_log):
    # Most of a row is for picking: a click beside the box in a tick cell
    # ticks instead, so the cell must not run past what it holds (#189).
    _save_three(plugin)
    dialog = shown(_dialog(plugin))
    table = dialog.table
    # The header's minimum section size (36 to 51 px by style) once won.
    assert table.columnWidth(0) == table.sizeHintForColumn(0)
    assert message_log == []


def test_a_real_click_on_the_tick_columns_header_leaves_the_sort_indicator(
    plugin, shown, message_log
):
    ids = _save_three(plugin)
    dialog = shown(_dialog(plugin))
    header = dialog.table.horizontalHeader()
    assert header.sortIndicatorSection() == 1  # t0, the order the rows are in

    click_header_section(header, 0)

    assert header.sortIndicatorSection() == 1
    assert header.sortIndicatorOrder() == Qt.SortOrder.AscendingOrder
    assert [dialog.fit_id_at_row(r) for r in range(3)] == ids
    assert message_log == []


def test_use_average_after_a_time_zero_change_records_the_remeasured_numbers(plugin, message_log):
    s, key = plugin.session, plugin.session.keys()[0]
    stored = _hyperbola_fit(plugin)
    ids = [
        s.line_velocity.add_velocity_fit(key, stored),
        s.line_velocity.add_velocity_fit(key, stored),
    ]
    s.append_step(key, build_step("time_zero", mode="sample", sample=51))
    zero = s.line_zero(key)
    moved = fit_at_zero(stored, s.line_for_key(key).distance_along(), zero)
    assert moved.v_m_ns != pytest.approx(stored.v_m_ns, abs=1e-5)
    dialog = _dialog(plugin)
    dialog.use_average_button.click()
    _apply(plugin, dialog)
    line = s.line_for_key(key)
    record = line.velocity_source
    assert [m.fit_id for m in record.members] == ids
    for m in record.members:
        assert m.v_m_ns == moved.v_m_ns and m.t0_ns == moved.t0_ns
        assert m.zero_ns == moved.zero_ns == pytest.approx(zero)
    expected = fit_spread([moved.v_m_ns] * 2).mean
    assert line.velocity.surface_velocity == pytest.approx(expected, rel=1e-12)
    assert message_log == []


def test_the_dialog_shows_stored_values_when_the_line_cannot_be_read(plugin):
    from plugin_testing import connect_message_log

    logged = []
    disconnect = connect_message_log(lambda msg, tag, level: logged.append((msg, level)))
    s, key = plugin.session, plugin.session.keys()[0]
    stored = _hyperbola_fit(plugin)
    s.line_velocity.add_velocity_fit(key, stored)
    s.append_step(key, build_step("time_zero", mode="sample", sample=80))
    moved = fit_at_zero(stored, s.line_for_key(key).distance_along(), s.line_zero(key))
    assert not same_velocity(moved.v_m_ns, stored.v_m_ns)
    s.set_profiles(key, [])  # no source attached: the dialog must read the file
    s.line_for_key(key).path.rename(s.line_for_key(key).path.with_suffix(".gone"))

    try:
        dialog = _dialog(plugin)
    finally:
        disconnect()

    assert dialog.table.item(0, 2).text().startswith(f"{velocity_number(stored.v_m_ns)}")
    assert not [m for m, level in logged if level == Qgis.MessageLevel.Critical]


def test_a_line_with_no_cached_profiles_is_read_for_the_refit(plugin):
    s, key = plugin.session, plugin.session.keys()[0]
    stored = _hyperbola_fit(plugin)
    s.line_velocity.add_velocity_fit(key, stored)
    s.append_step(key, build_step("time_zero", mode="sample", sample=80))
    distance = s.line_for_key(key).distance_along()
    moved = fit_at_zero(stored, distance, s.line_zero(key))
    assert not same_velocity(moved.v_m_ns, stored.v_m_ns)
    s.set_profiles(key, [])  # nothing cached: the dialog loads the file itself
    assert s.line_zero(key) is None

    dialog = _dialog(plugin)

    cell = dialog.table.item(0, 2).text()
    assert cell.startswith(velocity_number(moved.v_m_ns))
    assert not cell.startswith(velocity_number(stored.v_m_ns))


def test_an_unrefittable_fit_is_listed_but_never_applied(plugin, drive_dialog):
    import dataclasses

    s, key = plugin.session, plugin.session.keys()[0]
    good = _hyperbola_fit(plugin)
    # Times so early that the zero at sample 51 leaves them non-positive.
    bad = dataclasses.replace(
        good, points=tuple((tr, 0.1 + 0.01 * i) for i, (tr, _) in enumerate(good.points))
    )
    fit_id = s.line_velocity.add_velocity_fit(key, bad)
    s.append_step(key, build_step("time_zero", mode="sample", sample=51))

    dialog = _dialog(plugin)
    seeded = dialog.spin.value()
    dialog.select_fit(fit_id)

    assert "cannot be measured: " in dialog.flag_text(0)
    assert (
        dialog.table.item(0, 2).text().startswith(f"{velocity_number(bad.v_m_ns)}")
    )  # stored values shown
    assert dialog.delete_button.isEnabled()
    assert dialog.highlighted_fit_id() == fit_id
    assert dialog.selected_fit_id() is None
    assert dialog.spin.value() == seeded  # its stored v was not loaded

    s.line_velocity.apply_line_velocity(key, VelocityModel.constant(0.09), None)
    drive_dialog(VelocityDialog, "show", lambda d: (d.select_fit(fit_id), d.accept()))
    plugin.velocity_flow.open_velocity_dialog(key)
    line = s.line_for_key(key)
    assert line.velocity == VelocityModel.constant(0.09)
    assert line.velocity_from_fit is None


# ---- tick boxes, the plain average and what Apply records -------------------

_THREE = ((9.8, 0.0900, 0.002), (15.0, 0.0910, 0.002), (22.4, 0.0920, 0.003))


def _save_three(plugin, fits=_THREE):
    s, key = plugin.session, plugin.session.keys()[0]
    return [s.line_velocity.add_velocity_fit(key, _stored(t0, v, sg)) for t0, v, sg in fits]


def _refs(plugin, ids, key=None):
    key = key or plugin.session.keys()[0]
    return [(key, i) for i in ids]


def _apply(plugin, dialog, key=None):
    key = key or plugin.session.keys()[0]
    plugin.session.line_velocity.apply_line_velocity(key, dialog.velocity(), dialog.chosen_source())


def _expected_mean(fits=_THREE):
    """The plain mean of `fits` as saved: their measured numbers, and the
    standard error the average line shows (None for fewer than three)."""
    saved = [_stored(t0, v, sg) for t0, v, sg in fits]
    spread = fit_spread([f.v_m_ns for f in saved])
    return spread.mean, (spread.se if len(saved) >= 3 else None)


def test_every_usable_fit_is_ticked_when_there_is_no_record(plugin, message_log):
    ids = _save_three(plugin)
    dialog = _dialog(plugin)
    assert dialog.ticked_refs() == _refs(plugin, ids)
    assert dialog.all_check.checkState() == Qt.CheckState.Checked
    assert message_log == []


def test_an_unusable_fit_cannot_be_ticked(plugin, message_log):
    import dataclasses

    s, key = plugin.session, plugin.session.keys()[0]
    good = _hyperbola_fit(plugin)
    bad = dataclasses.replace(
        good, points=tuple((tr, 0.1 + 0.01 * i) for i, (tr, _) in enumerate(good.points))
    )
    fit_id = s.line_velocity.add_velocity_fit(key, bad)
    s.append_step(key, build_step("time_zero", mode="sample", sample=51))

    dialog = _dialog(plugin)

    item = dialog.table.item(0, 0)
    assert not item.flags() & Qt.ItemFlag.ItemIsUserCheckable
    assert dialog.ticked_refs() == []
    dialog.all_check.setCheckState(Qt.CheckState.Checked)
    dialog.set_ticked([(key, fit_id)])
    assert dialog.ticked_refs() == []
    assert message_log == []


def test_the_average_reads_mean_count_and_depth_range(plugin, message_log):
    _save_three(plugin)
    dialog = _dialog(plugin)
    v, sg = _expected_mean()
    assert dialog.average_text() == _average_text(v, sg)
    assert dialog.average_meta_text().startswith("3 fits · apex from 9.8 to 22.4 ns")
    assert dialog.use_average_button.isEnabled()
    assert dialog.average_warning_text() == ""
    assert message_log == []


def test_unticking_all_reads_no_fits_ticked_and_disables_use_average(plugin, message_log):
    _save_three(plugin)
    dialog = _dialog(plugin)
    dialog.all_check.setCheckState(Qt.CheckState.Unchecked)
    assert dialog.ticked_refs() == []
    assert dialog.average_text() == "No fits ticked"
    assert not dialog.use_average_button.isEnabled()
    dialog.all_check.setCheckState(Qt.CheckState.Checked)
    assert len(dialog.ticked_refs()) == 3
    assert message_log == []


def test_a_partly_ticked_table_shows_the_all_box_partly_checked(plugin, message_log):
    ids = _save_three(plugin)
    dialog = _dialog(plugin)
    dialog.set_ticked(_refs(plugin, ids[:2]))
    assert dialog.all_check.checkState() == Qt.CheckState.PartiallyChecked
    assert dialog.average_meta_text().startswith("2 fits · apex from 9.8 to 15.0 ns")
    assert message_log == []


_RISING = ((5.0, 0.100, 0.002), (15.0, 0.112, 0.002), (25.0, 0.118, 0.002), (35.0, 0.131, 0.002))


def _depth_warning(fits, word):
    saved = [_stored(t0, v, sg) for t0, v, sg in fits]
    trend = apex_trend([(f.t0_ns, f.v_m_ns) for f in saved])
    return (
        f"Velocity {word} with apex time, from about {velocity_number(trend.v_lo)} "
        f"at {trend.t_lo:.1f} ns to {velocity_number(trend.v_hi)} at {trend.t_hi:.1f} ns; "
        "one number may not suit every depth."
    )


def test_a_clear_rise_with_apex_time_is_warned(plugin, message_log):
    _save_three(plugin, _RISING)
    dialog = _dialog(plugin)
    assert dialog.average_warning_text() == _depth_warning(_RISING, "rises")
    assert dialog.average_warning_text().startswith(
        "Velocity rises with apex time, from about 0.100 at 5.0 ns to 0.13"
    )
    assert dialog.depth_note_text() == ""
    assert dialog.use_average_button.isEnabled()  # a warning never blocks
    assert message_log == []


def test_a_falling_trend_says_falls(plugin, message_log):
    falling = tuple((t, v, sg) for (t, _, sg), v in zip(_RISING, (0.131, 0.118, 0.112, 0.100)))
    _save_three(plugin, falling)
    dialog = _dialog(plugin)
    assert dialog.average_warning_text() == _depth_warning(falling, "falls")
    assert dialog.average_warning_text().startswith("Velocity falls with apex time")
    assert message_log == []


def test_scatter_without_a_trend_is_not_warned(plugin, message_log):
    scatter = tuple(
        (t, v, 0.002) for t, v in zip((5.0, 15.0, 25.0, 35.0), (0.110, 0.125, 0.105, 0.122))
    )
    _save_three(plugin, scatter)
    dialog = _dialog(plugin)
    assert dialog.average_warning_text() == ""
    assert dialog.depth_note_text() == ""
    assert message_log == []


def test_two_or_three_ticked_say_too_few(plugin, message_log):
    ids = _save_three(plugin)
    dialog = _dialog(plugin)
    too_few = "Too few fits to check for a change with depth."
    assert dialog.depth_note_text() == too_few
    assert dialog.average_warning_text() == ""
    dialog.set_ticked(_refs(plugin, ids[:2]))
    assert dialog.depth_note_text() == too_few
    dialog.set_ticked(_refs(plugin, ids[:1]))
    assert dialog.depth_note_text() == ""
    dialog.set_ticked([])
    assert dialog.depth_note_text() == ""
    assert message_log == []


def test_a_zero_sigma_fit_ticked_still_averages(plugin, message_log, monkeypatch):
    import dataclasses

    from nsgeo_qgis.ui import velocity_fits

    # The plain mean ignores each fit's own σ, so a σ of 0 no longer blocks it.
    real = velocity_fits.fit_at_zero

    def zero_sigma(fit, *args, **kwargs):
        measured = real(fit, *args, **kwargs)
        if round(measured.t0_ns, 1) == 20.0:
            return dataclasses.replace(measured, v_stderr_m_ns=0.0)
        return measured

    monkeypatch.setattr(velocity_fits, "fit_at_zero", zero_sigma)
    _save_three(plugin, ((10.0, 0.090, 0.002), (20.0, 0.091, 0.0)))
    dialog = _dialog(plugin)
    v, sg = _expected_mean(((10.0, 0.090, 0.002), (20.0, 0.091, 0.002)))
    assert dialog.average_text() == _average_text(v, sg)
    assert dialog.use_average_button.isEnabled()
    assert message_log == []


def test_opening_the_dialog_computes_the_average_once(plugin, message_log, monkeypatch):
    from nsgeo_qgis.ui import velocity_dialog

    _save_three(plugin)
    real = velocity_dialog.fit_spread
    calls = []

    def counting(values):
        calls.append(list(values))
        return real(values)

    monkeypatch.setattr(velocity_dialog, "fit_spread", counting)
    _dialog(plugin)
    assert len(calls) == 1
    assert message_log == []


def test_the_columns_say_apex_and_rdp(plugin):
    dialog = _dialog(plugin)
    headers = [
        dialog.table.horizontalHeaderItem(c).text() for c in range(dialog.table.columnCount())
    ]
    assert headers == ["", "Apex (ns)", "v (m/ns)", "RDP", "rms (ns)", "points", ""]


def test_a_fit_shows_its_velocity_and_rdp_at_display_precision(plugin):
    s, key = plugin.session, plugin.session.keys()[0]
    s.line_velocity.add_velocity_fit(key, _stored(20.0, 0.1, 0.002))
    dialog = _dialog(plugin)
    assert dialog.table.item(0, 1).text() == "20.0"
    assert dialog.table.item(0, 2).text() == "0.100"
    assert dialog.table.item(0, 3).text() == "9.0"


def test_a_header_click_sorts_by_rdp(plugin):
    s, key = plugin.session, plugin.session.keys()[0]
    for i, v in enumerate((0.08, 0.10, 0.09)):
        s.line_velocity.add_velocity_fit(key, _stored(15.0 + 12 * i, v))
    dialog = _dialog(plugin)
    dialog.table.horizontalHeader().sectionClicked.emit(3)
    shown = [dialog.table.item(r, 2).text() for r in range(3)]
    assert shown == ["0.100", "0.090", "0.080"]  # RDP ascending is v descending


def test_a_picked_fit_is_applied_unrounded_at_three_decimals(plugin):
    s, key = plugin.session, plugin.session.keys()[0]
    fit_id = s.line_velocity.add_velocity_fit(key, _stored(20.0, 0.10234, 0.002))
    dialog = _dialog(plugin)
    dialog.select_fit(fit_id)
    assert dialog.spin.value() == pytest.approx(0.102)
    assert dialog.velocity().surface_velocity == pytest.approx(0.10234, abs=1e-6)
    assert [(m.line_key, m.fit_id) for m in dialog.chosen_source().members] == [(key, fit_id)]


def test_an_untouched_apply_keeps_a_velocity_with_more_decimals_than_the_box(plugin):
    s, key = plugin.session, plugin.session.keys()[0]
    fit_id = s.line_velocity.add_velocity_fit(key, _stored(20.0, 0.08, 0.002))
    first = _dialog(plugin)
    first.select_fit(fit_id)
    record = first.chosen_source()
    s.line_velocity.apply_line_velocity(key, VelocityModel.constant(0.08012345678), record)

    dialog = _dialog(plugin)
    _apply(plugin, dialog)

    line = s.line_for_key(key)
    assert line.velocity.surface_velocity == 0.08012345678
    assert line.velocity_source == record


def test_the_average_shows_rdp_too(plugin):
    _save_three(plugin)
    dialog = _dialog(plugin)
    v, sg = _expected_mean()
    assert dialog.average_text() == (
        f"{velocity_number(v)} ± {velocity_number(sg)} m/ns · "
        f"RDP {rdp_number(rdp_from_velocity(v))} ± {rdp_number(rdp_sigma(v, sg))}"
    )
    assert dialog.average_meta_text().endswith(" · v from 0.090 to 0.092")


def test_use_average_then_apply_records_the_ticked_fits_unrounded(plugin, message_log):
    s, key = plugin.session, plugin.session.keys()[0]
    ids = _save_three(plugin)
    dialog = _dialog(plugin)
    dialog.use_average_button.click()
    assert dialog.spin.value() == pytest.approx(_expected_mean()[0], abs=5e-4)
    _apply(plugin, dialog)

    line = s.line_for_key(key)
    assert line.velocity.surface_velocity == pytest.approx(_expected_mean()[0], rel=1e-12)
    from nsgeo.velocity_source import METHOD_MEAN

    assert line.velocity_source.method == METHOD_MEAN
    assert [(m.line_key, m.fit_id) for m in line.velocity_source.members] == _refs(plugin, ids)
    assert line.velocity_source.applied_at is not None
    assert message_log == []


def test_use_average_with_one_tick_records_a_fit(plugin, message_log):
    from nsgeo.velocity_source import METHOD_FIT

    s, key = plugin.session, plugin.session.keys()[0]
    ids = _save_three(plugin)
    dialog = _dialog(plugin)
    dialog.set_ticked(_refs(plugin, ids[1:2]))
    dialog.use_average_button.click()
    _apply(plugin, dialog)
    line = s.line_for_key(key)
    assert line.velocity_source.method == METHOD_FIT
    assert line.velocity_from_fit == ids[1]
    assert line.velocity == VelocityModel.constant(line.velocity_fits[ids[1]].v_m_ns)
    assert line.velocity.surface_velocity == pytest.approx(0.091, abs=1e-12)
    assert message_log == []


def test_a_picked_row_then_apply_records_that_fit(plugin, message_log):
    from nsgeo.velocity_source import METHOD_FIT

    s, key = plugin.session, plugin.session.keys()[0]
    ids = _save_three(plugin)
    dialog = _dialog(plugin)
    dialog.select_fit(ids[2])
    _apply(plugin, dialog)
    line = s.line_for_key(key)
    assert line.velocity_source.method == METHOD_FIT
    assert line.velocity_from_fit == ids[2]
    assert line.velocity == VelocityModel.constant(line.velocity_fits[ids[2]].v_m_ns)
    assert line.velocity.surface_velocity == pytest.approx(0.092, abs=1e-12)
    assert message_log == []


def _record_of(plugin, ids, applied_at="2026-11-01T00:00:00Z"):
    from nsgeo.velocity_source import SourceFit, VelocitySource

    s, key = plugin.session, plugin.session.keys()[0]
    line = s.line_for_key(key)
    members = [SourceFit.of(key, i, line.path.stem, line.velocity_fits[i]) for i in ids]
    record = VelocitySource.from_fits(members, applied_at=applied_at)
    s.line_velocity.apply_line_velocity(key, VelocityModel.constant(record.v_m_ns), record)
    return record


def test_an_untouched_apply_keeps_the_record_as_it_was(plugin, message_log, drive_dialog):
    s, key = plugin.session, plugin.session.keys()[0]
    ids = _save_three(plugin)
    record = _record_of(plugin, ids[:2])
    drive_dialog(VelocityDialog, "show", lambda d: d.accept())

    plugin.velocity_flow.open_velocity_dialog(key)

    line = s.line_for_key(key)
    assert line.velocity_source == record
    assert line.velocity == VelocityModel.constant(record.v_m_ns)  # not rounded to the box
    assert message_log == []


def test_a_number_typed_over_the_average_drops_the_record(plugin, message_log):
    s, key = plugin.session, plugin.session.keys()[0]
    _save_three(plugin)
    dialog = _dialog(plugin)
    dialog.use_average_button.click()
    dialog.spin.setValue(0.078)
    _apply(plugin, dialog)
    line = s.line_for_key(key)
    assert line.velocity == VelocityModel.constant(0.078)
    assert line.velocity_source is None
    assert message_log == []


def test_ticks_changed_after_use_average_without_a_second_press_drop_the_record(
    plugin, message_log
):
    s, key = plugin.session, plugin.session.keys()[0]
    ids = _save_three(plugin)
    dialog = _dialog(plugin)
    dialog.use_average_button.click()
    dialog.set_ticked(_refs(plugin, ids[:2]))
    _apply(plugin, dialog)
    assert s.line_for_key(key).velocity_source is None
    dialog = _dialog(plugin)
    dialog.set_ticked(_refs(plugin, ids[:2]))
    dialog.use_average_button.click()
    _apply(plugin, dialog)  # a second press records the two
    assert len(s.line_for_key(key).velocity_source.members) == 2
    assert message_log == []


def test_reopening_ticks_the_records_members(plugin, message_log):
    ids = _save_three(plugin)
    _record_of(plugin, ids[:2])
    dialog = _dialog(plugin)
    assert dialog.ticked_refs() == _refs(plugin, ids[:2])
    assert message_log == []


def test_the_note_names_a_deleted_member_and_a_time_zero_change(plugin, message_log):
    s, key = plugin.session, plugin.session.keys()[0]
    stored = _hyperbola_fit(plugin)
    first = s.line_velocity.add_velocity_fit(key, stored)
    second = s.line_velocity.add_velocity_fit(key, stored)
    _record_of(plugin, [first, second])
    assert "(applied 2026-11-01)" in _dialog(plugin).source_note_text()
    s.line_velocity.remove_velocity_fit(key, second)
    s.append_step(key, build_step("time_zero", mode="sample", sample=80))
    moved = fit_at_zero(stored, s.line_for_key(key).distance_along(), s.line_zero(key))

    note = _dialog(plugin).source_note_text()

    assert "This velocity is the average of 2 fits" in note
    assert "deleted" in note
    assert f"now gives {velocity_number(moved.v_m_ns)}" in note
    assert message_log == []


def test_a_record_with_every_member_unchanged_has_no_change_lines(plugin, message_log):
    ids = _save_three(plugin)
    _record_of(plugin, ids)
    note = _dialog(plugin).source_note_text()
    assert note == "This velocity is the average of 3 fits (applied 2026-11-01)."
    assert _dialog_without_record(plugin) is not None
    assert message_log == []


def _old_weighted_record(plugin, ids, v):
    """A record as a build before this change applied an average: method "weighted mean"."""
    from nsgeo.velocity_source import METHOD_WEIGHTED_MEAN, SourceFit, VelocitySource

    s, key = plugin.session, plugin.session.keys()[0]
    line = s.line_for_key(key)
    members = tuple(SourceFit.of(key, i, line.path.stem, line.velocity_fits[i]) for i in ids)
    record = VelocitySource(METHOD_WEIGHTED_MEAN, members, v, 0.001, "2026-11-01T00:00:00Z")
    s.line_velocity.apply_line_velocity(key, VelocityModel.constant(v), record)
    return record


def test_old_weighted_record_note_names_the_plain_mean(plugin, message_log):
    ids = _save_three(plugin, ((9.8, 0.10, 0.001), (15.0, 0.12, 0.010), (22.4, 0.14, 0.002)))
    _old_weighted_record(plugin, ids, 0.10809523809523809)
    mean = fit_spread([_stored(t, v).v_m_ns for t, v in ((9.8, 0.10), (15.0, 0.12), (22.4, 0.14))])
    note = _dialog(plugin).source_note_text()
    assert note.split("\n")[0] == (
        "This velocity is the average of 3 fits (applied 2026-11-01), weighted the old way; "
        f"these fits now average {velocity_number(mean.mean)}."
    )
    assert "0.120" in note
    assert message_log == []


def test_an_untouched_apply_on_an_old_record_keeps_it_and_the_site_version(plugin, message_log):
    import json

    from nsgeo_qgis.session import SURVEY_FILE

    s, key = plugin.session, plugin.session.keys()[0]
    ids = _save_three(plugin)
    record = _old_weighted_record(plugin, ids, 0.0911)
    dialog = _dialog(plugin)
    dialog.accept()  # Apply, touching nothing
    s.line_velocity.apply_line_velocity(key, dialog.velocity(), dialog.chosen_source())

    s.save(allow_absolute=True)

    line = s.line_for_key(key)
    assert line.velocity_source == record and line.velocity == VelocityModel.constant(0.0911)
    saved = json.loads((s.root / SURVEY_FILE).read_text())
    assert saved["schema_version"] == 3
    assert message_log == []


def test_old_record_whose_plain_mean_agrees_has_no_clause(plugin, message_log):
    ids = _save_three(plugin, ((9.8, 0.10, 0.002), (15.0, 0.12, 0.002), (22.4, 0.14, 0.002)))
    mean = fit_spread([_stored(t, v).v_m_ns for t, v in ((9.8, 0.10), (15.0, 0.12), (22.4, 0.14))])
    _old_weighted_record(plugin, ids, mean.mean)
    assert _dialog(plugin).source_note_text() == (
        "This velocity is the average of 3 fits (applied 2026-11-01), weighted the old way."
    )
    assert message_log == []


def test_old_record_with_no_members_left(plugin, message_log):
    s, key = plugin.session, plugin.session.keys()[0]
    ids = _save_three(plugin)
    _old_weighted_record(plugin, ids, 0.0911)
    for i in ids:
        s.line_velocity.remove_velocity_fit(key, i)
    note = _dialog(plugin).source_note_text()
    first = note.split("\n")[0]
    assert first == (
        "This velocity is the average of 3 fits (applied 2026-11-01), weighted the old way."
    )
    assert message_log == []


def test_a_new_mean_record_note_is_unchanged(plugin, message_log):
    ids = _save_three(plugin)
    _record_of(plugin, ids)
    first = _dialog(plugin).source_note_text().split("\n")[0]
    assert first == "This velocity is the average of 3 fits (applied 2026-11-01)."
    assert message_log == []


def _dialog_without_record(plugin):
    s, key = plugin.session, plugin.session.keys()[0]
    s.line_velocity.apply_line_velocity(key, VelocityModel.constant(0.09), None)
    dialog = _dialog(plugin)
    assert dialog.source_note_text() == ""
    return dialog


def test_clear_override_drops_velocity_and_record(plugin, message_log, drive_dialog):
    s, key = plugin.session, plugin.session.keys()[0]
    ids = _save_three(plugin)
    _record_of(plugin, ids)
    drive_dialog(VelocityDialog, "show", lambda d: d.clear_button.click())
    plugin.velocity_flow.open_velocity_dialog(key)
    line = s.line_for_key(key)
    assert line.velocity is None and line.velocity_source is None
    assert message_log == []


def test_deleting_a_member_says_so_in_the_confirmation_and_keeps_the_velocity(
    plugin, message_log, answer_modal
):
    s, key = plugin.session, plugin.session.keys()[0]
    ids = _save_three(plugin)
    record = _record_of(plugin, ids[:2])
    asked = _answer_delete(answer_modal, QMessageBox.StandardButton.Yes)
    dialog = _dialog(plugin)
    dialog.select_fit(ids[0])

    dialog.delete_button.click()

    (args, _), *_ = asked
    assert "average of 2 fits" in args[2] and "stays as it is" in args[2]
    line = s.line_for_key(key)
    assert line.velocity == VelocityModel.constant(record.v_m_ns)
    assert line.velocity_source == record
    assert "deleted" in dialog.source_note_text()
    assert dialog.ticked_refs() == _refs(plugin, ids[1:2])
    assert message_log == []


def test_the_profile_label_names_an_average_on_the_line(plugin, message_log):
    from nsgeo_qgis.ui.profile_dock import velocity_source

    s, key = plugin.session, plugin.session.keys()[0]
    ids = _save_three(plugin)
    _record_of(plugin, ids)
    assert velocity_source(s, key) == "line override, average of 3 fits"
    _record_of(plugin, ids[:1])
    assert velocity_source(s, key) == "line override (fit at 9.8 ns)"
    assert message_log == []


# ---- GPS lines: fits measured by the wheel, never across a carry (#262) --------


@pytest.fixture
def gps_site(qgis_app, tmp_path):
    """A site in the GPS lines' CRS. `add(walk, even=False)` adds a GPS line
    walked as `walk` and returns its key."""
    from nsgeo_qgis.session import SiteSession

    session = SiteSession()
    session.new_site(tmp_path)
    session.set_site_crs(CRS)
    session.add_grid(Grid("G", (0.0, 0.0), 0.0, 10.0, 15.0, CRS, 0.5))

    def add(walk, even=False, name="FILE__001.DZT"):
        line = walked_gps_line(
            tmp_path / "raw",
            name,
            walk,
            n_traces=WALK_N,
            traces_per_metre=WALK_TPM,
            even=even,
            grid_id="G",
        )
        session.add_lines([line])
        return session.line_key(line)

    return session, add


def _gps_dialog(session, key):
    from nsgeo_qgis.ui.velocity_dialog import VelocityDialog

    return VelocityDialog(session, key)


def _member_record(session, key, fit_id):
    """A one-fit record of `fit_id` as it is stored, as Apply wrote it before #262."""
    from nsgeo.velocity_source import SourceFit, VelocitySource

    line = session.line_for_key(key)
    member = SourceFit.of(key, fit_id, line.path.stem, line.velocity_fits[fit_id])
    return VelocitySource.from_fits([member], applied_at="2026-11-21T00:00:00Z")


@pytest.mark.parametrize("even", [False, True])
def test_a_gps_fit_is_listed_at_its_wheel_velocity(gps_site, even, message_log):
    session, add = gps_site
    key = add(SQUEEZED_WALK, even=even)
    old = fit_saved_on(session.line_for_key(key).distance_along())  # measured by the GPS
    assert old.v_m_ns == pytest.approx(0.04, rel=0.05)  # the squeeze made it slow
    session.line_velocity.add_velocity_fit(key, old)

    dialog = _gps_dialog(session, key)

    cell = dialog.table.item(0, 2).text()
    v = float(cell)
    assert v == pytest.approx(0.1, abs=5e-4)  # the wheel's, not the GPS's
    assert dialog.flag_text(0) == ""
    dialog.select_row(0)
    assert dialog.velocity().surface_velocity == pytest.approx(0.1, abs=5e-4)
    assert message_log == []


def test_an_applied_velocity_whose_fit_changed_is_flagged_not_changed(gps_site, message_log):
    session, add = gps_site
    key = add(SQUEEZED_WALK)
    old = fit_saved_on(session.line_for_key(key).distance_along())
    fit_id = session.line_velocity.add_velocity_fit(key, old)
    record = _member_record(session, key, fit_id)
    session.line_velocity.apply_line_velocity(key, VelocityModel.constant(old.v_m_ns), record)
    before = session.line_for_key(key)

    dialog = _gps_dialog(session, key)

    new = float(dialog.table.item(0, 2).text())
    note = dialog.source_note_text()
    assert f"FILE__001's fit at {old.t0_ns:.1f} ns now gives {velocity_number(new)}" in note
    assert "time zero changed" not in note
    # The row says so too, as neutrally: the zero did not change, the ruler did.
    assert (
        f"applied {velocity_number(old.v_m_ns)}; now measures {velocity_number(new)}"
        in dialog.flag_text(0)
    )
    assert "time zero" not in dialog.flag_text(0)
    dialog.accept()  # untouched: the applied velocity is flagged, never rewritten
    session.line_velocity.apply_line_velocity(key, dialog.velocity(), dialog.chosen_source())
    line = session.line_for_key(key)
    assert line.velocity == before.velocity == VelocityModel.constant(old.v_m_ns)
    assert line.velocity_source == record
    assert message_log == []


def test_a_fit_across_a_carry_is_listed_and_cannot_be_applied(gps_site, message_log):
    # Saved while the line was Even (no carries): on True distance its clicks lie
    # either side of the carry. It is listed, named, kept, and never applied.
    session, add = gps_site
    key = add(CARRIED_WALK)
    line = session.line_for_key(key)
    old = fit_saved_on(np.arange(WALK_N) / WALK_TPM)
    fit_id = session.line_velocity.add_velocity_fit(key, old)
    assert line.measuring_axis().crosses_carry(min(WALK_CLICKS), max(WALK_CLICKS))

    dialog = _gps_dialog(session, key)

    assert dialog.table.rowCount() == 1
    assert CROSSES_CARRY_FIT in dialog.flag_text(0)
    assert "time zero" not in dialog.flag_text(0)
    assert f"{velocity_number(old.v_m_ns)}" not in _row_text(
        dialog, 0
    )  # no stored velocity offered
    assert not dialog.table.item(0, 0).flags() & Qt.ItemFlag.ItemIsUserCheckable
    assert dialog.ticked_refs() == []
    assert not dialog.use_average_button.isEnabled()
    seeded = dialog.spin.value()
    dialog.select_fit(fit_id)
    assert dialog.highlighted_fit_id() == fit_id  # selectable, for Delete
    assert dialog.selected_fit_id() is None
    assert dialog.spin.value() == seeded  # its stored v is not loaded
    session.line_velocity.apply_line_velocity(key, dialog.velocity(), dialog.chosen_source())
    assert session.line_for_key(key).velocity is None
    assert list(session.line_for_key(key).velocity_fits) == [fit_id]  # kept
    assert message_log == []


def test_an_old_average_note_counts_only_the_usable_members(gps_site, message_log):
    # Three members of an old weighted record: one now crosses the carry, so the
    # clause "these fits now average" is the mean of the other two alone.
    import dataclasses

    from nsgeo.velocity_source import METHOD_WEIGHTED_MEAN, SourceFit, VelocitySource

    session, add = gps_site
    key = add(CARRIED_WALK)
    wheel = np.arange(WALK_N) / WALK_TPM
    odd = dataclasses.replace(fit_saved_on(wheel), v_m_ns=0.2)  # far from the others' 0.100
    across = session.line_velocity.add_velocity_fit(key, odd)
    left_a = session.line_velocity.add_velocity_fit(
        key, fit_saved_on(wheel, traces=(50, 40, 30, 20, 10))
    )
    left_b = session.line_velocity.add_velocity_fit(
        key, fit_saved_on(wheel, traces=(55, 45, 35, 25, 15))
    )
    line = session.line_for_key(key)
    members = tuple(
        SourceFit.of(key, i, line.path.stem, line.velocity_fits[i])
        for i in (across, left_a, left_b)
    )
    record = VelocitySource(METHOD_WEIGHTED_MEAN, members, 0.07, 0.001, "2026-11-01T00:00:00Z")
    session.line_velocity.apply_line_velocity(key, VelocityModel.constant(0.07), record)

    dialog = _gps_dialog(session, key)

    rows = {dialog.fit_id_at_row(r): r for r in range(dialog.table.rowCount())}
    assert CROSSES_CARRY_FIT in dialog.flag_text(rows[across])
    usable = [dialog._by_ref[(key, i)].v_m_ns for i in (left_a, left_b)]
    assert all(v == pytest.approx(0.1, abs=5e-4) for v in usable)
    assert dialog.source_note_text().splitlines()[0] == (
        "This velocity is the average of 3 fits (applied 2026-11-01), weighted the old way; "
        f"these fits now average {velocity_number(sum(usable) / 2)}."
    )
    assert message_log == []


def test_poorly_constrained_is_not_shown_on_a_fit_that_cannot_be_measured(
    gps_site, monkeypatch, message_log
):
    # Noise-free test points always fit tightly, so make the rule say yes for every fit:
    # a fit across a carry still gets only its carry note.
    import nsgeo_qgis.ui.velocity_dialog as vd

    monkeypatch.setattr(vd, "poorly_constrained", lambda *a, **k: True)
    session, add = gps_site
    key = add(CARRIED_WALK)
    wheel = np.arange(WALK_N) / WALK_TPM
    across = session.line_velocity.add_velocity_fit(key, fit_saved_on(wheel))
    beside = session.line_velocity.add_velocity_fit(
        key, fit_saved_on(wheel, traces=(50, 40, 30, 20, 10))
    )

    dialog = _gps_dialog(session, key)

    rows = {dialog.fit_id_at_row(r): r for r in range(dialog.table.rowCount())}
    assert dialog.flag_text(rows[across]) == CROSSES_CARRY_FIT
    assert "poorly constrained" in dialog.flag_text(rows[beside])  # the rule still bites
    assert message_log == []


def test_an_applied_fit_now_across_a_carry_is_named_in_the_note(gps_site, message_log):
    session, add = gps_site
    key = add(CARRIED_WALK)
    old = fit_saved_on(np.arange(WALK_N) / WALK_TPM)
    fit_id = session.line_velocity.add_velocity_fit(key, old)
    record = _member_record(session, key, fit_id)
    session.line_velocity.apply_line_velocity(key, VelocityModel.constant(old.v_m_ns), record)

    dialog = _gps_dialog(session, key)

    assert dialog.source_note_text().splitlines()[1] == (
        f"FILE__001's fit at {old.t0_ns:.1f} ns: {CROSSES_CARRY_FIT}"
    )
    assert CROSSES_CARRY_FIT in dialog.flag_text(0)
    assert dialog.velocity() == VelocityModel.constant(old.v_m_ns)  # untouched: kept
    assert dialog.chosen_source() == record
    assert message_log == []


def test_the_profile_label_names_an_applied_fit_that_now_crosses_a_carry(gps_site):
    from nsgeo_qgis.ui.profile_dock import velocity_source

    session, add = gps_site
    key = add(CARRIED_WALK)
    old = fit_saved_on(np.arange(WALK_N) / WALK_TPM)
    fit_id = session.line_velocity.add_velocity_fit(key, old)
    record = _member_record(session, key, fit_id)
    session.line_velocity.apply_line_velocity(key, VelocityModel.constant(old.v_m_ns), record)

    label = velocity_source(session, key)

    assert label == f"line override (its fit {CROSSES_CARRY_FIT})"
    assert "fit at" not in label


def _unknown_zero(session, key):
    """Give line `key` a Time zero step and take its file away: its zero
    cannot be found, so the dialog lists its fits as stored."""
    session.append_step(key, build_step("time_zero"))
    line = session.line_for_key(key)
    line.path.rename(line.path.with_suffix(".gone"))
    assert session.line_zero(key, load=True) is None


def test_a_fit_across_a_carry_is_flagged_even_when_the_zero_is_unknown(gps_site):
    session, add = gps_site
    key = add(CARRIED_WALK)
    wheel = np.arange(WALK_N) / WALK_TPM
    across = session.line_velocity.add_velocity_fit(key, fit_saved_on(wheel))
    one_side = fit_saved_on(wheel, traces=(50, 40, 30, 20, 10))
    beside = session.line_velocity.add_velocity_fit(key, one_side)
    _unknown_zero(session, key)

    dialog = _gps_dialog(session, key)

    rows = {dialog.fit_id_at_row(r): r for r in range(dialog.table.rowCount())}
    a, b = rows[across], rows[beside]
    assert CROSSES_CARRY_FIT in dialog.flag_text(a)  # a carry needs no zero to be found
    assert dialog.table.item(a, 2).text() == "—"
    assert dialog.table.item(a, 3).text() == "—"  # the RDP, as the velocity
    assert not dialog.table.item(a, 0).flags() & Qt.ItemFlag.ItemIsUserCheckable
    # The other fit as today with an unknown zero: its stored numbers, usable.
    assert dialog.flag_text(b) == ""
    assert dialog.table.item(b, 2).text().startswith(f"{velocity_number(one_side.v_m_ns)}")
    assert dialog.ticked_refs() == [(key, beside)]
    seeded = dialog.spin.value()
    dialog.select_fit(across)
    assert dialog.selected_fit_id() is None
    assert dialog.spin.value() == seeded
    session.line_velocity.apply_line_velocity(key, dialog.velocity(), dialog.chosen_source())
    assert session.line_for_key(key).velocity is None


def test_the_profile_label_names_the_carry_when_the_zero_is_unknown(gps_site):
    from nsgeo_qgis.ui.profile_dock import velocity_source

    session, add = gps_site
    key = add(CARRIED_WALK)
    old = fit_saved_on(np.arange(WALK_N) / WALK_TPM)
    fit_id = session.line_velocity.add_velocity_fit(key, old)
    record = _member_record(session, key, fit_id)
    session.line_velocity.apply_line_velocity(key, VelocityModel.constant(old.v_m_ns), record)
    session.append_step(key, build_step("time_zero"))
    assert session.line_zero(key) is None  # nothing attached: the label does not read the line

    assert velocity_source(session, key) == f"line override (its fit {CROSSES_CARRY_FIT})"


# ---- Export CSV… ---------------------------------------------------------------


def _save_as(answer_modal, path):
    return answer_modal(QFileDialog, "getSaveFileName", (str(path), "CSV (*.csv)"))


def _read_csv(path):
    with open(path, encoding="utf-8", newline="") as handle:
        header, *rows = csv.reader(handle)
    return header, [dict(zip(header, row, strict=True)) for row in rows]


def test_export_writes_every_fit_in_table_order(plugin, answer_modal, tmp_path, message_log):
    s, key = plugin.session, plugin.session.keys()[0]
    ids = [
        s.line_velocity.add_velocity_fit(key, _stored(18.0 + 10 * i, v, apex=apex))
        for i, (v, apex) in enumerate(((0.0900, 20), (0.1200, 30), (0.1000, 40)))
    ]
    dialog = _dialog(plugin)
    dialog.set_ticked([(key, ids[0]), (key, ids[1])])  # one unticked: still exported
    click_header_section(dialog.table.horizontalHeader(), 2)  # by v
    target = tmp_path / "out.csv"
    _save_as(answer_modal, target)

    dialog.export_button.click()

    header, rows = _read_csv(target)
    assert header[0] == "line" and len(rows) == 3
    assert [r["fit"] for r in rows] == [dialog.fit_id_at_row(r) for r in range(3)]
    assert [r["fit"] for r in rows] == [ids[0], ids[2], ids[1]]
    metres = synthetic_metres()
    for row, line in zip(range(3), rows, strict=True):
        assert line["v_m_ns"] == dialog.table.item(row, 2).text()
        assert line["apex_distance_m"] == f"{metres[int(line['apex_trace'])]:.2f}"
        assert line["flag"] == dialog.flag_text(row)
    assert message_log == []


def test_export_offers_the_line_name_in_the_site_folder(plugin, answer_modal, tmp_path):
    s, key = plugin.session, plugin.session.keys()[0]
    s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.09))
    calls = _save_as(answer_modal, tmp_path / "x.csv")
    dialog = _dialog(plugin)

    dialog.export_button.click()

    assert calls[0][0][2] == str(s.root / "FILE__001-velocity-fits.csv")
    assert calls[0][0][3] == "CSV (*.csv)"


def test_export_adds_csv_to_a_bare_name(plugin, answer_modal, tmp_path):
    s, key = plugin.session, plugin.session.keys()[0]
    s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.09))
    _save_as(answer_modal, tmp_path / "fits")
    dialog = _dialog(plugin)

    dialog.export_button.click()

    assert (tmp_path / "fits.csv").is_file()


def test_export_adds_csv_to_a_name_with_a_dot(plugin, answer_modal, tmp_path):
    s, key = plugin.session, plugin.session.keys()[0]
    s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.09))
    _save_as(answer_modal, tmp_path / "PP v1.2")
    dialog = _dialog(plugin)

    dialog.export_button.click()

    assert (tmp_path / "PP v1.2.csv").is_file()
    assert not (tmp_path / "PP v1.2").exists()


def test_export_changes_nothing(plugin, answer_modal, tmp_path):
    s, key = plugin.session, plugin.session.keys()[0]
    s.line_velocity.apply_line_velocity(key, VelocityModel.constant(0.0889), None)
    s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.09))
    line = s.line_for_key(key)
    before = (line.velocity, line.velocity_source, dict(line.velocity_fits))
    _save_as(answer_modal, tmp_path / "out.csv")
    dialog = _dialog(plugin)
    dialog.show()
    shown, result = dialog.isVisible(), dialog.result()

    dialog.export_button.click()

    line = s.line_for_key(key)
    assert (line.velocity, line.velocity_source, dict(line.velocity_fits)) == before
    assert dialog.isVisible() == shown and dialog.result() == result
    dialog.close()


def test_export_cancelled_writes_nothing(plugin, answer_modal):
    s, key = plugin.session, plugin.session.keys()[0]
    s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.09))
    answer_modal(QFileDialog, "getSaveFileName", ("", ""))
    dialog = _dialog(plugin)

    dialog.export_button.click()

    assert not list(s.root.glob("*.csv"))


def test_a_failed_export_says_why(plugin, answer_modal, tmp_path, message_log):
    s, key = plugin.session, plugin.session.keys()[0]
    s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.09))
    folder = tmp_path / "a folder.csv"
    folder.mkdir()
    _save_as(answer_modal, folder)
    warned = answer_modal(QMessageBox, "warning", QMessageBox.StandardButton.Ok)
    dialog = _dialog(plugin)
    dialog.show()

    dialog.export_button.click()

    assert len(warned) == 1 and str(folder) in warned[0][0][2]
    assert dialog.isVisible()
    assert message_log == []
    dialog.close()


def test_export_needs_a_fit(plugin, answer_modal):
    s, key = plugin.session, plugin.session.keys()[0]
    assert not _dialog(plugin).export_button.isEnabled()
    fit_id = s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.09))
    dialog = _dialog(plugin)
    assert dialog.export_button.isEnabled()

    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    dialog.select_fit(fit_id)
    dialog.delete_button.click()

    assert dialog.table.rowCount() == 0
    assert not dialog.export_button.isEnabled()


def test_export_with_no_distance_calibration_leaves_distance_blank(
    plugin, answer_modal, tmp_path, monkeypatch, message_log
):
    s, key = plugin.session, plugin.session.keys()[0]
    s.line_velocity.add_velocity_fit(key, _stored(18.0, 0.09))
    dialog = _dialog(plugin)

    def _no_axis(self):
        raise ValueError("no distance calibration")

    monkeypatch.setattr(Line, "measuring_axis", _no_axis)
    target = tmp_path / "out.csv"
    _save_as(answer_modal, target)

    dialog.export_button.click()

    _, rows = _read_csv(target)
    assert rows[0]["apex_distance_m"] == "" and rows[0]["v_m_ns"] != ""
    assert message_log == []


# ---- the plain mean and its scatter ---------------------------------------------


def test_three_ticked_fits_show_the_plain_mean_and_its_scatter(plugin):
    # The old weighted mean of these would be 0.1081.
    _save_three(plugin, ((9.8, 0.10, 0.001), (15.0, 0.12, 0.010), (22.4, 0.14, 0.002)))
    dialog = _dialog(plugin)
    v, se = _expected_mean(((9.8, 0.10, 0.001), (15.0, 0.12, 0.010), (22.4, 0.14, 0.002)))
    assert v == pytest.approx(0.12)
    assert dialog.average_text() == _average_text(v, se)
    assert dialog.average_text().startswith("0.120 ± 0.012 m/ns · RDP ")
    assert dialog.average_meta_text().endswith(" · v from 0.100 to 0.140")


def test_two_ticked_fits_show_no_plus_minus(plugin):
    _save_three(plugin, ((9.8, 0.109, 0.002), (15.0, 0.135, 0.002)))
    dialog = _dialog(plugin)
    v = fit_spread([0.109, 0.135]).mean
    assert dialog.average_text() == _average_text(v, None)
    assert dialog.average_text().startswith("0.122 m/ns")
    assert dialog.average_meta_text().endswith(" · apex from 9.8 to 15.0 ns · v 0.109 and 0.135")


def test_three_identical_fits_average_with_zero_spread(plugin, message_log):
    _save_three(plugin, ((9.8, 0.10, 0.002), (15.0, 0.10, 0.002), (22.4, 0.10, 0.002)))
    dialog = _dialog(plugin)
    assert dialog.average_text().startswith("0.100 ± 0.000 m/ns")
    assert message_log == []


def test_use_average_and_apply_stores_a_mean_record(plugin, message_log):
    s, key = plugin.session, plugin.session.keys()[0]
    _save_three(plugin, ((9.8, 0.10, 0.002), (15.0, 0.12, 0.002), (22.4, 0.14, 0.002)))
    dialog = _dialog(plugin)
    dialog.use_average_button.click()
    _apply(plugin, dialog)
    line = s.line_for_key(key)
    assert line.velocity.surface_velocity == pytest.approx(0.12, rel=1e-9)
    assert line.velocity_source.method == "mean"
    assert message_log == []
