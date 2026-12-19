"""Antenna separation (#296) in the plugin's shared helpers: the fits the
velocity dialogs list are measured with their line's separation, and with the
air-wave lead when the line's stack sets a time zero; the Add step dialog's
header line gives a converted file's frequency. Synthetic files only."""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.model.survey import Line
from nsgeo.processing import build_step
from nsgeo.velocity import C_M_PER_NS
from nsgeo.velocity_fit import StoredFit, fit_at_zero, two_leg_time_ns
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.add_step_dialog import header_facts
from nsgeo_qgis.ui.velocity_fits import fits_at_line_zero, line_fit_model
from plugin_testing import synthetic_dzt

CONVERTED = (
    b" Converted from DT1:\r\nSTARTPOS=0.000\r\nFINALPOS=1.000\r\nUNITS=meters\r\n"
    b"FREQ=500\r\nANTSEP=0.230 PULSER VOLTAGE (V)=180\nDATA TYPE = I*2\n\x00"
)
S = 0.23
LEAD = S / C_M_PER_NS


@pytest.fixture
def session(qgis_app, tmp_path):
    s = SiteSession()
    s.new_site(tmp_path)
    s.set_site_crs("EPSG:32632")
    s.add_grid(Grid("A", (500.0, 700.0), 0.0, 5.0, 11.0, "EPSG:32632", 0.5))
    return s


def _converted_line(session, tmp_path) -> str:
    path = synthetic_dzt(tmp_path / "raw", "FILE__001.DZT", antenna="not specified", text=CONVERTED)
    line = Line.open(path, GridPlacement("A", "y", 1.0, 0.0, 1, "one"))
    assert line.antenna_sep_m == pytest.approx(S)
    session.add_lines([line])
    key = session.keys()[-1]
    session.set_profiles(key, line.load())
    return key


def _add_two_leg_fit(session, key) -> str:
    """A saved fit whose points are two-leg times for a reflector 0.1 m down."""
    metres = session.line_for_key(key).measuring_axis().metres
    traces = (30, 26, 34, 22, 38, 18, 42)
    x = metres[list(traces)]
    t = two_leg_time_ns(x, metres[30], 0.1, S, 0.12) - LEAD + 20.0
    fit = StoredFit(
        t0_ns=1.0,
        v_m_ns=0.1,
        v_stderr_m_ns=0.01,
        rms_ns=0.1,
        apex_trace=30,
        points=tuple((tr, float(ti)) for tr, ti in zip(traces, t)),
        fitted_at="2026-12-07T00:00:00+00:00",
    )
    return session.line_velocity.add_velocity_fit(key, fit)


def test_without_a_time_zero_the_fits_use_the_separation_and_no_lead(session, tmp_path):
    key = _converted_line(session, tmp_path)
    fit_id = _add_two_leg_fit(session, key)
    assert line_fit_model(session, key) == (pytest.approx(S), 0.0)
    fits, failed = fits_at_line_zero(session, key)
    assert failed == {}
    assert (fits[fit_id].antsep_m, fits[fit_id].lead_ns) == (pytest.approx(S), 0.0)


def test_under_a_time_zero_the_fits_add_the_air_wave_lead(session, tmp_path):
    key = _converted_line(session, tmp_path)
    fit_id = _add_two_leg_fit(session, key)
    session.append_step(key, build_step("time_zero", mode="sample", sample=51))
    assert line_fit_model(session, key) == (pytest.approx(S), pytest.approx(LEAD))
    fits, failed = fits_at_line_zero(session, key)
    assert failed == {}
    line = session.line_for_key(key)
    axis = line.measuring_axis()
    expected = fit_at_zero(
        line.velocity_fits[fit_id],
        axis.metres,
        session.line_zero(key),
        antsep_m=S,
        lead_ns=LEAD,
    )
    assert fits[fit_id].v_m_ns == pytest.approx(expected.v_m_ns, rel=1e-12)
    assert fits[fit_id].lead_ns == pytest.approx(LEAD)


def test_an_unset_line_measures_its_fits_as_before(session, tmp_path):
    key = _converted_line(session, tmp_path)
    fit_id = _add_two_leg_fit(session, key)
    session._replace_line(key, dataclasses.replace(session.line_for_key(key), antenna_sep_m=None))
    assert line_fit_model(session, key) == (0.0, 0.0)
    fits, _ = fits_at_line_zero(session, key)
    line = session.line_for_key(key)
    today = fit_at_zero(line.velocity_fits[fit_id], line.measuring_axis().metres, 0.0)
    assert fits[fit_id].v_m_ns == today.v_m_ns
    assert (fits[fit_id].antsep_m, fits[fit_id].lead_ns) == (0.0, 0.0)


def test_the_add_step_header_line_gives_a_converted_files_frequency(tmp_path):
    path = synthetic_dzt(tmp_path, "C.DZT", antenna="not specified", text=CONVERTED)
    facts = header_facts(Line.open(path, GridPlacement("A", "y", 0.0)).header)
    assert "antenna not specified, 500 MHz · sample interval" in facts


def test_the_add_step_header_line_is_unchanged_for_a_named_antenna(tmp_path):
    path = synthetic_dzt(tmp_path, "N.DZT")
    facts = header_facts(Line.open(path, GridPlacement("A", "y", 0.0)).header)
    assert "antenna HS350US · sample interval" in facts
    assert "MHz ·" not in facts.split("Nyquist")[0]


def test_line_fit_model_values_are_floats(session, tmp_path):
    key = _converted_line(session, tmp_path)
    antsep, lead = line_fit_model(session, key)
    assert isinstance(antsep, float) and isinstance(lead, float)
    assert np.isfinite([antsep, lead]).all()
