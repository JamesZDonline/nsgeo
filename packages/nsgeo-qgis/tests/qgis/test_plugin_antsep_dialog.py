"""The antenna separation field of the velocity dialogs (#296).

A line's dialog shows its separation and where the value came from, offers a
converted file's header value to a line not set, and saves a value with its
own Set button at once, as Delete fit does: Cancel does not undo it and Apply
or Clear never touch it. The listed fits are measured again at once; an
applied velocity keeps its number. A grid's dialog does the same for every
line on the grid. Synthetic files only."""

from __future__ import annotations

import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.model.survey import Line
from nsgeo.velocity import VelocityModel
from nsgeo.velocity_display import velocity_number
from nsgeo.velocity_fit import applied_fit_note, fit_at_zero
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.velocity_dialog import VelocityDialog
from plugin_testing import hyperbola_stored_fit, synthetic_dt1, synthetic_dzt, synthetic_metres
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QMessageBox

CONVERTED = (
    b" Converted from DT1:\r\nSTARTPOS=0.000\r\nFINALPOS=1.000\r\nUNITS=meters\r\n"
    b"FREQ=500\r\nANTSEP=0.230 PULSER VOLTAGE (V)=180\nDATA TYPE = I*2\n\x00"
)
HINT = "Set your antenna's transmitter–receiver separation from its manual to correct shallow fits."
FREQUENCY = "Antenna: not specified, 500 MHz from the header text"


@pytest.fixture
def session(qgis_app, tmp_path):
    s = SiteSession()
    s.new_site(tmp_path)
    s.set_site_crs("EPSG:32632")
    s.add_grid(Grid("A", (500.0, 700.0), 0.0, 5.0, 11.0, "EPSG:32632", 0.5))
    s.add_grid(Grid("B", (600.0, 700.0), 0.0, 5.0, 11.0, "EPSG:32632", 0.5))
    return s


def _add(session, tmp_path, name, offset, *, converted=True, unset=False) -> str:
    """A line on grid A, from a converted file (its header gives 0.23 m) or a
    named antenna's; `unset` takes the header's value off it, as on a line
    that was in a project before this build."""
    kw = {"antenna": "not specified", "text": CONVERTED} if converted else {}
    path = synthetic_dzt(tmp_path / "raw", name, **kw)
    line = Line.open(path, GridPlacement("A", "y", offset, 0.0, 1, name[:-4]))
    session.add_lines([line])
    key = session.keys()[-1]
    session.set_profiles(key, line.load())
    if unset:
        session.line_velocity.set_antenna_sep([key], None)
    session._set_dirty(False)
    return key


def _fit(session, key) -> str:
    """A shallow saved fit on `key`, at 18 ns, 0.10 m/ns at 0 m."""
    return session.line_velocity.add_velocity_fit(
        key, hyperbola_stored_fit(synthetic_metres(), 18.0, 0.10, 0.002)
    )


def _measured(session, key, fit_id, antsep):
    line = session.line_for_key(key)
    axis = line.measuring_axis()
    return fit_at_zero(
        line.velocity_fits[fit_id],
        axis.metres,
        session.line_zero(key),
        line.trimmed_traces(),
        axis.carries,
        antsep_m=antsep,
        lead_ns=0.0,
    )


def _v_cell(dialog, row=0) -> str:
    return dialog.table.item(row, dialog._column["v"]).text()


# ---- a line's dialog ------------------------------------------------------------
def test_a_line_set_from_its_header_says_so(session, tmp_path):
    key = _add(session, tmp_path, "FILE__001.DZT", 1.0)
    dialog = VelocityDialog(session, key)
    assert dialog.antsep_spin.value() == pytest.approx(0.23)
    assert dialog.antsep_note_text() == "from the file's header"
    assert not dialog.set_antsep_button.isEnabled()
    assert dialog.antenna_text() == FREQUENCY
    assert dialog.antsep_hint_text() == ""


def test_an_unset_line_is_offered_its_header_value_and_nothing_changes_until_set(session, tmp_path):
    key = _add(session, tmp_path, "FILE__001.DZT", 1.0, unset=True)
    dialog = VelocityDialog(session, key)
    assert dialog.antsep_spin.value() == pytest.approx(0.23)
    assert dialog.antsep_note_text() == "0.230 m from the file's header — Set to use it"
    assert session.line_for_key(key).antenna_sep_m is None
    assert not session.dirty
    assert dialog.set_antsep_button.isEnabled()

    dialog.set_antsep_button.click()

    assert session.line_for_key(key).antenna_sep_m == session.line_for_key(key).header.antsep_m
    assert dialog.antsep_note_text() == "from the file's header"
    assert not dialog.set_antsep_button.isEnabled()


def test_a_value_typed_is_saved_only_by_set_and_is_set_by_you(session, tmp_path):
    key = _add(session, tmp_path, "FILE__001.DZT", 1.0)
    dialog = VelocityDialog(session, key)
    dialog.antsep_spin.setValue(0.3)
    assert session.line_for_key(key).antenna_sep_m == pytest.approx(0.23)
    assert dialog.set_antsep_button.isEnabled()

    dialog.set_antsep_button.click()

    assert session.line_for_key(key).antenna_sep_m == pytest.approx(0.3)
    assert dialog.antsep_note_text() == "set by you"
    assert session.dirty


def test_a_named_antenna_not_set_says_so_and_is_hinted(session, tmp_path):
    key = _add(session, tmp_path, "FILE__001.DZT", 1.0, converted=False)
    dialog = VelocityDialog(session, key)
    assert dialog.antsep_spin.value() == 0.0
    assert dialog.antsep_note_text() == "0 m, not set"
    assert dialog.antenna_text() == "Antenna: HS350US"
    assert dialog.antsep_hint_text() == HINT
    assert not dialog.set_antsep_button.isEnabled()

    dialog.antsep_spin.setValue(0.1)
    dialog.set_antsep_button.click()

    assert dialog.antsep_hint_text() == ""
    assert dialog.antsep_note_text() == "set by you"


def test_a_line_in_another_format_starts_unset_with_no_offer_and_can_be_set(session, tmp_path):
    path = synthetic_dt1(tmp_path / "raw", "LINE01.DT1", step=0.1)
    # A DT1 header carries no dielectric, so the line gets a velocity of its own.
    velocity = VelocityModel.constant(0.1)
    line = Line.open(path, GridPlacement("A", "y", 2.0, 0.0, 1, "LINE01"), velocity)
    session.add_lines([line])
    key = session.keys()[-1]
    session.set_profiles(key, line.load())
    dialog = VelocityDialog(session, key)
    assert dialog.antsep_spin.value() == 0.0
    assert dialog.antsep_note_text() == "0 m, not set"
    assert dialog.antenna_text() == "Antenna: 100 MHz"
    assert dialog.antsep_hint_text() == HINT
    assert not dialog.set_antsep_button.isEnabled()

    dialog.antsep_spin.setValue(0.25)
    dialog.set_antsep_button.click()

    assert session.line_for_key(key).antenna_sep_m == 0.25
    assert dialog.antsep_note_text() == "set by you"


@pytest.mark.parametrize("key_name", ["Key_Return", "Key_Enter"])
def test_enter_in_the_separation_field_sets_it_and_never_closes_the_dialog(
    session, tmp_path, key_name
):
    key = _add(session, tmp_path, "FILE__001.DZT", 1.0, converted=False)
    session.line_velocity.apply_line_velocity(key, VelocityModel.constant(0.0777), None)
    dialog = VelocityDialog(session, key)
    dialog.show()
    try:
        assert dialog.apply_button.isEnabled()  # the default button Enter would press
        dialog.antsep_spin.setFocus()
        dialog.antsep_spin.selectAll()
        QTest.keyClicks(dialog.antsep_spin, "0.23")
        QTest.keyClick(dialog.antsep_spin, getattr(Qt.Key, key_name))
        assert dialog.isVisible() and dialog.result() == 0
        assert session.line_for_key(key).antenna_sep_m == pytest.approx(0.23)
        assert session.line_for_key(key).velocity == VelocityModel.constant(0.0777)
        QTest.keyClick(dialog.antsep_spin, getattr(Qt.Key, key_name))  # nothing left to set
        assert dialog.isVisible()
    finally:
        dialog.close()


def test_set_saves_at_once_and_cancel_keeps_it(session, tmp_path):
    key = _add(session, tmp_path, "FILE__001.DZT", 1.0, converted=False)
    dialog = VelocityDialog(session, key)
    dialog.antsep_spin.setValue(0.25)
    dialog.set_antsep_button.click()
    dialog.reject()
    assert session.line_for_key(key).antenna_sep_m == pytest.approx(0.25)


def test_set_measures_the_listed_fits_again(session, tmp_path):
    key = _add(session, tmp_path, "FILE__001.DZT", 1.0, converted=False)
    fit_id = _fit(session, key)
    dialog = VelocityDialog(session, key)
    today = _measured(session, key, fit_id, 0.0)
    assert _v_cell(dialog) == velocity_number(today.v_m_ns)
    dialog.set_ticked([(key, fit_id)])

    dialog.antsep_spin.setValue(0.23)
    dialog.set_antsep_button.click()

    after = _measured(session, key, fit_id, 0.23)
    assert after.v_m_ns < today.v_m_ns  # a shallow fit reads slower with the separation
    assert _v_cell(dialog) == velocity_number(after.v_m_ns) != velocity_number(today.v_m_ns)
    assert dialog.ticked_refs() == [(key, fit_id)]
    assert dialog.average_text().startswith(velocity_number(after.v_m_ns))


def test_an_applied_velocity_keeps_its_number_and_says_what_its_fit_now_measures(session, tmp_path):
    key = _add(session, tmp_path, "FILE__001.DZT", 1.0, converted=False)
    fit_id = _fit(session, key)
    first = VelocityDialog(session, key)
    first.select_fit(fit_id)
    session.line_velocity.apply_line_velocity(key, first.velocity(), first.chosen_source())
    applied = session.line_for_key(key).velocity
    dialog = VelocityDialog(session, key)

    dialog.antsep_spin.setValue(0.23)
    dialog.set_antsep_button.click()

    after = _measured(session, key, fit_id, 0.23)
    assert session.line_for_key(key).velocity == applied
    assert dialog.flag_text(0) == applied_fit_note(applied.surface_velocity, after.v_m_ns)
    assert f"now gives {velocity_number(after.v_m_ns)}" in dialog.source_note_text()
    # The box still holds the velocity in force: an untouched Apply changes nothing.
    assert dialog.velocity() == applied
    assert dialog.chosen_source() == session.line_for_key(key).velocity_source


# ---- a grid's dialog ------------------------------------------------------------
def test_the_grid_shows_mixed_when_its_lines_differ(session, tmp_path):
    a = _add(session, tmp_path, "FILE__001.DZT", 1.0)
    b = _add(session, tmp_path, "FILE__002.DZT", 2.0, converted=False)
    dialog = VelocityDialog(session, grid_id="A")
    assert dialog.antsep_spin.text() == "mixed"
    assert not dialog.set_antsep_button.isEnabled()
    assert dialog.antenna_text() == f"Antennas: {FREQUENCY[len('Antenna: ') :]}; HS350US"

    dialog.antsep_spin.setValue(0.2)
    assert dialog.set_antsep_button.isEnabled()
    assert session.line_for_key(b).antenna_sep_m is None
    dialog.set_antsep_button.click()

    assert session.line_for_key(a).antenna_sep_m == pytest.approx(0.2)
    assert session.line_for_key(b).antenna_sep_m == pytest.approx(0.2)
    assert dialog.antsep_spin.text() != "mixed"
    assert dialog.antsep_note_text() == "set by you"


def test_an_unset_line_counts_as_0_m_against_a_line_set_to_0(session, tmp_path):
    a = _add(session, tmp_path, "FILE__001.DZT", 1.0, converted=False)
    _add(session, tmp_path, "FILE__002.DZT", 2.0, converted=False)
    session.line_velocity.set_antenna_sep([a], 0.0)
    dialog = VelocityDialog(session, grid_id="A")
    assert dialog.antsep_spin.text() != "mixed"
    assert dialog.antsep_spin.value() == 0.0


def test_lines_alike_to_the_millimetre_shown_are_not_mixed(session, tmp_path):
    """The field shows millimetres, and decides "mixed" and whether Set has
    anything to do at the same precision."""
    a = _add(session, tmp_path, "FILE__001.DZT", 1.0, converted=False)
    b = _add(session, tmp_path, "FILE__002.DZT", 2.0, converted=False)
    session.line_velocity.set_antenna_sep([a], 0.2286)
    session.line_velocity.set_antenna_sep([b], 0.229)
    dialog = VelocityDialog(session, grid_id="A")
    assert dialog.antsep_spin.text() != "mixed"
    assert dialog.antsep_spin.value() == pytest.approx(0.229)
    assert not dialog.set_antsep_button.isEnabled()


def test_the_grid_offers_its_files_shared_header_value_when_every_line_is_unset(session, tmp_path):
    keys = [_add(session, tmp_path, f"FILE__00{i}.DZT", float(i), unset=True) for i in (1, 2)]
    dialog = VelocityDialog(session, grid_id="A")
    assert dialog.antsep_spin.value() == pytest.approx(0.23)
    assert (
        dialog.antsep_note_text() == "0.230 m from the files' headers — Set to use it on every line"
    )
    assert all(session.line_for_key(k).antenna_sep_m is None for k in keys)

    dialog.set_antsep_button.click()

    assert all(session.line_for_key(k).antenna_sep_m == pytest.approx(0.23) for k in keys)
    assert dialog.antsep_note_text() == "from the files' headers"


def test_no_offer_when_the_unset_lines_headers_do_not_all_agree(session, tmp_path):
    _add(session, tmp_path, "FILE__001.DZT", 1.0, unset=True)
    _add(session, tmp_path, "FILE__002.DZT", 2.0, converted=False)
    dialog = VelocityDialog(session, grid_id="A")
    assert dialog.antsep_spin.value() == 0.0
    assert dialog.antsep_note_text() == "0 m, not set"
    assert dialog.antsep_hint_text() == HINT


def test_apply_and_clear_change_no_separation(session, tmp_path):
    a = _add(session, tmp_path, "FILE__001.DZT", 1.0)
    b = _add(session, tmp_path, "FILE__002.DZT", 2.0, converted=False)
    dialog = VelocityDialog(session, grid_id="A")
    dialog.antsep_spin.setValue(0.4)
    dialog.spin.setValue(0.11)
    dialog.accept()
    session.apply_grid_velocity("A", dialog.velocity(), dialog.chosen_source())
    assert session.line_for_key(a).antenna_sep_m == pytest.approx(0.23)
    assert session.line_for_key(b).antenna_sep_m is None

    dialog = VelocityDialog(session, grid_id="A")
    dialog.antsep_spin.setValue(0.4)
    dialog.clear_button.click()
    session.apply_grid_velocity("A", dialog.velocity(), dialog.chosen_source())
    assert session.grid("A").velocity is None
    assert session.line_for_key(a).antenna_sep_m == pytest.approx(0.23)
    assert session.line_for_key(b).antenna_sep_m is None


def test_a_grid_with_no_velocity_can_still_take_a_separation(session, tmp_path):
    a = _add(session, tmp_path, "FILE__001.DZT", 1.0, converted=False)
    dialog = VelocityDialog(session, grid_id="A")
    assert not dialog.apply_button.isEnabled()  # no velocity yet: "required"
    dialog.antsep_spin.setValue(0.23)
    dialog.set_antsep_button.click()
    assert session.line_for_key(a).antenna_sep_m == pytest.approx(0.23)
    assert session.grid("A").velocity is None


def test_set_on_a_grid_measures_every_line_s_fits_again(session, tmp_path):
    a = _add(session, tmp_path, "FILE__001.DZT", 1.0, converted=False)
    b = _add(session, tmp_path, "FILE__002.DZT", 2.0, converted=False)
    fa, fb = _fit(session, a), _fit(session, b)
    dialog = VelocityDialog(session, grid_id="A")
    dialog.antsep_spin.setValue(0.23)
    dialog.set_antsep_button.click()
    rows = {dialog.row_ref(r): r for r in range(dialog.table.rowCount())}
    for key, fit_id in ((a, fa), (b, fb)):
        after = _measured(session, key, fit_id, 0.23)
        assert _v_cell(dialog, rows[(key, fit_id)]) == velocity_number(after.v_m_ns)


def test_a_grid_without_lines_cannot_set_a_separation(session, tmp_path):
    _add(session, tmp_path, "FILE__001.DZT", 1.0)
    dialog = VelocityDialog(session, grid_id="B")
    assert not dialog.antsep_spin.isEnabled()
    assert not dialog.set_antsep_button.isEnabled()


# ---- in the plugin ----------------------------------------------------------------
@pytest.fixture
def plugin(fake_iface, tmp_path, answer_modal):
    import nsgeo_qgis

    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    s = plugin.session
    s.new_site(tmp_path)
    s.set_site_crs("EPSG:32632")
    s.add_grid(Grid("A", (500.0, 700.0), 0.0, 5.0, 11.0, "EPSG:32632", 0.5))
    key = _add(s, tmp_path, "FILE__001.DZT", 1.0, converted=False)
    _fit(s, key)
    s.open_line(key)
    plugin.profile_dock.view.resize(500, 300)
    try:
        yield plugin
    finally:
        plugin.unload()


def test_set_in_the_plugin_s_dialog_is_kept_when_it_is_cancelled(plugin, drive_dialog, message_log):
    s = plugin.session
    key = s.keys()[0]

    def _drive(d):
        d.antsep_spin.setValue(0.23)
        d.set_antsep_button.click()
        d.reject()

    drive_dialog(VelocityDialog, "show", _drive)
    plugin.velocity_flow.open_velocity_dialog(key)

    assert s.line_for_key(key).antenna_sep_m == pytest.approx(0.23)
    assert s.line_for_key(key).velocity is None
    assert message_log == []


def test_an_untouched_apply_keeps_the_velocity_after_a_set(plugin, drive_dialog):
    s = plugin.session
    key = s.keys()[0]
    s.line_velocity.apply_line_velocity(key, VelocityModel.constant(0.0777), None)

    def _drive(d):
        d.antsep_spin.setValue(0.23)
        d.set_antsep_button.click()
        d.accept()

    drive_dialog(VelocityDialog, "show", _drive)
    plugin.velocity_flow.open_velocity_dialog(key)

    assert s.line_for_key(key).velocity == VelocityModel.constant(0.0777)
    assert s.line_for_key(key).antenna_sep_m == pytest.approx(0.23)
