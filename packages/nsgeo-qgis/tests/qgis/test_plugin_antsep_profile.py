"""The antenna separation (#296) in the Profile panel: the working fit, the
saved fits it draws and measures, Save fit's record, the read-out and the
radar-clock note all use the line's separation, with the air wave's lead when
the line's stack sets a time zero. At 0 m the panel fits as before. Synthetic
files only."""

from __future__ import annotations

import math

import numpy as np
import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.model.survey import Line
from nsgeo.processing import build_step, first_break_ns, retime_ns
from nsgeo.velocity import C_M_PER_NS
from nsgeo.velocity_display import VELOCITY_DECIMALS
from nsgeo.velocity_fit import HyperbolaFit, fit_at_zero, fit_hyperbola, two_leg_time_ns
from nsgeo_qgis.ui import profile_dock as profile_dock_mod
from plugin_testing import synthetic_dzt
from qgis.PyQt.QtWidgets import QMessageBox

# As test_plugin_velocity_fit's: 60 traces = 1 m, a grid as long as its lines.
GRID = Grid("A", (500.0, 700.0), 12.0, 5.0, 1.0, "EPSG:32616", 0.5)
TRACES_PER_M = 60.0
TRUE_V = 0.1
TRUE_T0 = 20.0
APEX_TRACE = 30
S = 0.23
LEAD = S / C_M_PER_NS


@pytest.fixture
def plugin(fake_iface, tmp_path, answer_modal):
    import nsgeo_qgis

    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    s = plugin.session
    s.new_site(tmp_path)
    s.add_grid(GRID)
    line = Line.open(
        synthetic_dzt(tmp_path / "raw", "FILE__001.DZT", n_traces=60),
        GridPlacement("A", "y", 1.0, 0.0),
    )
    s.add_lines([line])
    key = s.keys()[0]
    s.set_profiles(key, line.load())
    s.open_line(key)
    plugin.profile_dock.view.resize(500, 300)
    try:
        yield plugin
    finally:
        plugin.unload()


def _hyperbola_ns(trace: int) -> float:
    dx = (trace - APEX_TRACE) / TRACES_PER_M
    return math.sqrt(TRUE_T0**2 + (4.0 / TRUE_V**2) * dx**2)


def _velocity_on(plugin, *, antsep=S, time_zero=False):
    s = plugin.session
    key = s.keys()[0]
    if antsep is not None:
        s.line_velocity.set_antenna_sep([key], antsep)
    if time_zero:
        s.append_step(key, build_step("time_zero", mode="sample", sample=51))
    plugin.act_velocity.setChecked(True)
    plugin.act_velocity.triggered.emit(True)
    return plugin.profile_dock


def _click_hyperbola(plugin, traces=(APEX_TRACE, 15, 45, 5, 55)):
    for tr in traces:
        plugin.profile_dock.view.velocity_point_requested.emit(tr, _hyperbola_ns(tr))


def _expected(dock, antsep, lead):
    x_m, t_ns = dock.velocity_points_in_metres()
    return fit_hyperbola(x_m, t_ns, float(x_m[0]), antsep_m=antsep, lead_ns=lead)


def _two_leg_line_ns(fit, x_m):
    """The two-leg time of `fit`'s reflector at `x_m`, on the line's clock:
    worked out here from the fit's own numbers, not by `hyperbola_time`."""
    depth = math.sqrt(((fit.t0_ns + fit.lead_ns) * fit.v_m_ns / 2) ** 2 - (fit.antsep_m / 2) ** 2)
    return two_leg_time_ns(x_m, fit.apex_x_m, depth, fit.antsep_m, fit.v_m_ns) - fit.lead_ns


def test_the_working_fit_uses_the_separation_and_no_lead_without_a_time_zero(plugin):
    dock = _velocity_on(plugin)
    _click_hyperbola(plugin)
    fit = dock.velocity_fit_result()
    expected = _expected(dock, S, 0.0)
    assert (fit.antsep_m, fit.lead_ns) == (pytest.approx(S), 0.0)
    assert fit.v_m_ns == pytest.approx(expected.v_m_ns, rel=1e-12)
    assert fit.v_m_ns < _expected(dock, 0.0, 0.0).v_m_ns  # a shallow fit reads slower


def test_under_a_time_zero_the_working_fit_adds_the_air_wave_lead(plugin):
    dock = _velocity_on(plugin, time_zero=True)
    _click_hyperbola(plugin)
    fit = dock.velocity_fit_result()
    assert fit is not None, dock.velocity_readout.text()
    expected = _expected(dock, S, LEAD)
    assert fit.lead_ns == pytest.approx(LEAD)
    assert fit.v_m_ns == pytest.approx(expected.v_m_ns, rel=1e-12)


def test_the_read_out_names_the_separation(plugin):
    dock = _velocity_on(plugin)
    _click_hyperbola(plugin)
    assert "· separation 0.23 m" in dock.velocity_readout.text()


def test_at_0_m_the_panel_fits_and_reads_out_as_before(plugin):
    dock = _velocity_on(plugin, antsep=None)
    _click_hyperbola(plugin)
    x_m, t_ns = dock.velocity_points_in_metres()
    today = fit_hyperbola(x_m, t_ns, float(x_m[0]))
    assert dock.velocity_fit_result() == today
    assert "separation" not in dock.velocity_readout.text()


def test_the_drawn_curve_follows_the_two_leg_times(plugin):
    dock = _velocity_on(plugin)
    _click_hyperbola(plugin)
    fit = dock.velocity_fit_result()
    curve = dock.view._velocity_curve
    distance = plugin.session.line_for_key(plugin.session.keys()[0]).distance_along()
    shown, zero = dock.shown_zero_ns(), dock._line_zero()
    for tr, t in curve[:: len(curve) // 12]:
        x = float(np.interp(tr, np.arange(len(distance)), distance))
        assert float(retime_ns(t, shown, zero)) == pytest.approx(_two_leg_line_ns(fit, x), abs=1e-6)


def test_save_fit_records_the_model_and_the_saved_state_measures_with_it(plugin):
    s = plugin.session
    key = s.keys()[0]
    dock = _velocity_on(plugin, time_zero=True)
    _click_hyperbola(plugin)
    fit = dock.velocity_fit_result()
    dock.save_fit_button.click()
    (stored,) = s.line_for_key(key).velocity_fits.values()
    assert (stored.antsep_m, stored.lead_ns) == (pytest.approx(S), pytest.approx(LEAD))
    assert stored.v_m_ns == fit.v_m_ns
    saved = dock._saved_fit_now()
    assert saved.v_m_ns == pytest.approx(fit.v_m_ns, rel=1e-9)
    assert (saved.antsep_m, saved.lead_ns) == (pytest.approx(S), pytest.approx(LEAD))


def test_saved_fit_curves_follow_the_separation_and_are_measured_again_when_it_changes(plugin):
    s = plugin.session
    key = s.keys()[0]
    dock = _velocity_on(plugin)
    _click_hyperbola(plugin)
    dock.save_fit_button.click()
    line = s.line_for_key(key)
    axis = line.measuring_axis()
    traces = np.arange(len(axis.metres))
    (stored,) = line.velocity_fits.values()

    def check(antsep):
        zero = dock._line_zero()
        at = fit_at_zero(
            stored, axis.metres, zero, line.trimmed_traces(), axis.carries, antsep_m=antsep
        )
        model = HyperbolaFit(
            apex_x_m=float(np.interp(at.apex_trace, traces, axis.metres)),
            t0_ns=at.t0_ns,
            v_m_ns=at.v_m_ns,
            v_stderr_m_ns=at.v_stderr_m_ns,
            rms_ns=at.rms_ns,
            n_points=len(at.points),
            antsep_m=antsep,
        )
        (curve,) = dock._saved_velocity_curves()
        shown = dock.shown_zero_ns()
        for tr, t in curve[:: len(curve) // 12]:
            x = float(np.interp(tr, traces, axis.metres))
            assert float(retime_ns(t, shown, zero)) == pytest.approx(
                _two_leg_line_ns(model, x), abs=1e-6
            )
        return at

    first = check(S)
    s.line_velocity.set_antenna_sep([key], 0.4)
    second = check(0.4)
    assert second.v_m_ns != first.v_m_ns


def test_the_override_label_measures_its_fit_with_the_model(plugin):
    s = plugin.session
    key = s.keys()[0]
    dock = _velocity_on(plugin, time_zero=True)
    _click_hyperbola(plugin)
    dock.save_fit_button.click()
    line = s.line_for_key(key)
    (stored,) = line.velocity_fits.values()
    axis = line.measuring_axis()
    expected = fit_at_zero(
        stored,
        axis.metres,
        s.line_zero(key),
        line.trimmed_traces(),
        axis.carries,
        antsep_m=S,
        lead_ns=LEAD,
    )
    assert profile_dock_mod._fit_t0_at_line_zero(s, key, line, stored) == expected.t0_ns


def test_an_unsaved_fit_applied_records_its_saved_twin_measured_with_the_model(plugin):
    s = plugin.session
    key = s.keys()[0]
    dock = _velocity_on(plugin, time_zero=True)
    _click_hyperbola(plugin)
    dock.save_fit_button.click()
    _click_hyperbola(plugin)  # the same clicks again: the saved fit's twin
    dock.apply_line_button.click()
    line = s.line_for_key(key)
    (member,) = line.velocity_source.members
    assert member.v_m_ns == line.velocity.surface_velocity
    assert (member.antsep_m, member.lead_ns) == (pytest.approx(S), pytest.approx(LEAD))


def test_the_radar_clock_note_measures_from_the_first_break_with_the_air_wave_lead(plugin):
    s = plugin.session
    key = s.keys()[0]
    dock = _velocity_on(plugin)
    _click_hyperbola(plugin)
    first_break = first_break_ns(s.stack_for(key, insert=False).source)
    x_m, _ = dock.velocity_points_in_metres()
    t = np.array([float(retime_ns(t, 0.0, first_break)) for _, t in dock.velocity_points()])
    v_break = fit_hyperbola(x_m, t, float(x_m[0]), antsep_m=S, lead_ns=LEAD).v_m_ns
    v_now = dock.velocity_fit_result().v_m_ns
    text = dock.velocity_note.text()
    assert f"{v_break:.{VELOCITY_DECIMALS}f} m/ns ({(v_break / v_now - 1) * 100:+.1f}%)" in text
