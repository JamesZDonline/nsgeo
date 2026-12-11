"""Velocity fits with an antenna separation (#296).

A transmitter and receiver `S` apart see a point reflector at depth d along two
legs, and a Time zero step puts 0 ns at the direct (air) wave, which left the
transmitter `S / c` earlier. The points here are those two-leg times on such a
clock, made in the test; no survey data.
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from nsgeo.velocity import C_M_PER_NS
from nsgeo.velocity_fit import (
    MAX_ANTSEP_M,
    StoredFit,
    fit_at_zero,
    fit_hyperbola,
    fit_lead_ns,
    hyperbola_time,
    refit,
    two_leg_time_ns,
)

S = 0.23
V = 0.12
LEAD = S / C_M_PER_NS
APEX = 5.0


def _two_leg_points(
    depth: float, *, antsep: float = S, lead: float = LEAD, n: int = 25
) -> tuple[np.ndarray, np.ndarray]:
    """`n` points across the hyperbola out to 3 ns of moveout, timed on a clock
    whose 0 is `lead` after transmission."""
    t_apex = float(two_leg_time_ns(APEX, APEX, depth, antsep, V))
    half = np.linspace(0.0, 3.0, 4001)
    reach = half[two_leg_time_ns(APEX + half, APEX, depth, antsep, V) <= t_apex + 3.0][-1]
    x = np.linspace(APEX - reach, APEX + reach, n)
    return x, two_leg_time_ns(x, APEX, depth, antsep, V) - lead


def test_zero_separation_gives_todays_numbers():
    """Recorded from the fit before the separation existed. Separation 0 runs
    that same code, so these hold on every platform to rounding."""
    x = np.array([2.0, 3.5, 5.0, 6.5, 8.0])
    t = np.sqrt(20.0**2 + (4.0 / 0.1**2) * (x - 5.0) ** 2)
    fit = fit_hyperbola(x, t, 5.0, search_m=0.0, antsep_m=0.0, lead_ns=0.0)
    assert fit.apex_x_m == 5.0
    assert fit.t0_ns == pytest.approx(20.000000000000007, rel=1e-12)
    assert fit.v_m_ns == pytest.approx(0.1, rel=1e-12)
    assert fit.v_stderr_m_ns == pytest.approx(0.0, abs=1e-12)
    assert fit.rms_ns == pytest.approx(0.0, abs=1e-12)
    assert fit.n_points == 5

    rng = np.random.default_rng(296)
    x = np.linspace(3.0, 7.0, 21)
    t = np.sqrt(12.0**2 + (4.0 / 0.11**2) * (x - 5.03) ** 2) + rng.normal(0.0, 0.08, x.size)
    fit = fit_hyperbola(x, t, 4.9, antsep_m=0.0, lead_ns=0.0)
    assert fit.apex_x_m == pytest.approx(5.03, abs=1e-12)
    assert fit.t0_ns == pytest.approx(12.015260284273374, rel=1e-12)
    assert fit.v_m_ns == pytest.approx(0.11020296266115877, rel=1e-12)
    assert fit.v_stderr_m_ns == pytest.approx(0.00010149769155695347, rel=1e-9)
    assert fit.rms_ns == pytest.approx(0.06375335197384313, rel=1e-12)
    assert fit.n_points == 21
    assert (fit.antsep_m, fit.lead_ns) == (0.0, 0.0)
    assert fit == fit_hyperbola(x, t, 4.9)

    x = np.linspace(3.0, 7.0, 9)
    t = np.sqrt(10.0**2 + (4.0 / 0.35**2) * (x - 5.0) ** 2)
    with pytest.raises(ValueError, match="exceeds the speed of light"):
        fit_hyperbola(x, t, 5.0, antsep_m=0.0, lead_ns=0.0)


@pytest.mark.parametrize("depth", [0.05, 0.10, 0.20, 0.40, 0.60])
def test_two_leg_points_give_back_their_velocity_and_apex(depth):
    x, t = _two_leg_points(depth)
    fit = fit_hyperbola(x, t, APEX + 0.1, antsep_m=S, lead_ns=LEAD)
    assert fit.v_m_ns == pytest.approx(V, rel=1e-6)
    assert fit.apex_x_m == pytest.approx(APEX, abs=1e-9)
    # t0 is the apex time on the line's own clock, where the drawn curve peaks.
    assert fit.t0_ns == pytest.approx(2.0 * math.hypot(depth, S / 2.0) / V - LEAD, rel=1e-6)
    assert fit.rms_ns == pytest.approx(0.0, abs=1e-6)
    assert (fit.antsep_m, fit.lead_ns) == (S, LEAD)
    assert fit.n_points == x.size


def test_the_fixed_apex_fit_needs_only_three_points():
    x, t = _two_leg_points(0.2, n=3)
    fit = fit_hyperbola(x, t, APEX, search_m=0.0, antsep_m=S, lead_ns=LEAD)
    assert fit.v_m_ns == pytest.approx(V, rel=1e-6)


def test_the_zero_offset_model_reads_fast_on_two_leg_points_from_the_first_break():
    """The case for the lead: the separation alone removes only part of the error."""
    x, t = _two_leg_points(0.05)
    assert fit_hyperbola(x, t, APEX).v_m_ns / V == pytest.approx(1.27, abs=0.02)
    assert fit_hyperbola(x, t, APEX, antsep_m=S).v_m_ns / V == pytest.approx(1.22, abs=0.02)
    assert fit_hyperbola(x, t, APEX, antsep_m=S, lead_ns=LEAD).v_m_ns == pytest.approx(V, rel=1e-6)


def test_times_from_transmission_need_no_lead():
    x, t = _two_leg_points(0.1, lead=0.0)
    fit = fit_hyperbola(x, t, APEX, antsep_m=S)
    assert fit.v_m_ns == pytest.approx(V, rel=1e-6)
    assert fit.lead_ns == 0.0


def test_hyperbola_time_draws_the_two_leg_curve_through_its_points():
    x, t = _two_leg_points(0.1)
    fit = fit_hyperbola(x, t, APEX, antsep_m=S, lead_ns=LEAD)
    assert hyperbola_time(fit, x) == pytest.approx(t, abs=1e-6)
    assert float(hyperbola_time(fit, fit.apex_x_m)) == pytest.approx(fit.t0_ns, abs=1e-9)
    far = np.array([APEX - 4.0, APEX + 4.0])
    assert hyperbola_time(fit, far) == pytest.approx(
        two_leg_time_ns(far, APEX, 0.1, S, V) - LEAD, rel=1e-6
    )


def test_noisy_two_leg_points_give_a_positive_finite_sigma():
    x, t = _two_leg_points(0.3, n=31)
    rng = np.random.default_rng(7)
    noisy = t + rng.normal(0.0, 0.05, t.size)
    fit = fit_hyperbola(x, noisy, APEX, antsep_m=S, lead_ns=LEAD)
    assert 0.0 < fit.v_stderr_m_ns < 0.2 * fit.v_m_ns
    assert fit.v_m_ns == pytest.approx(V, rel=0.1)
    assert fit.rms_ns == pytest.approx(0.05, rel=0.5)


def test_sigma_tracks_the_scatter_of_repeated_noisy_fits():
    """The Jacobian's sigma is the spread a real repeat would show, within a
    factor that 200 repeats can tell."""
    x, t = _two_leg_points(0.3, n=31)
    rng = np.random.default_rng(11)
    vs, sigmas = [], []
    for _ in range(200):
        fit = fit_hyperbola(
            x, t + rng.normal(0.0, 0.05, t.size), APEX, search_m=0.0, antsep_m=S, lead_ns=LEAD
        )
        vs.append(fit.v_m_ns)
        sigmas.append(fit.v_stderr_m_ns)
    assert float(np.median(sigmas)) == pytest.approx(float(np.std(vs)), rel=0.25)


def test_upward_opening_points_are_refused_at_a_separation():
    x = np.linspace(4.0, 6.0, 9)
    t = 10.0 - 0.5 * (x - APEX) ** 2
    with pytest.raises(ValueError, match="open upward"):
        fit_hyperbola(x, t, APEX, antsep_m=S, lead_ns=LEAD)


def test_points_all_one_distance_from_the_apex_are_refused_at_a_separation():
    x = np.array([4.0, 6.0, 4.0, 6.0])
    t = np.array([5.0, 5.0, 5.0, 5.0])
    with pytest.raises(ValueError, match="same distance from the apex"):
        fit_hyperbola(x, t, APEX, search_m=0.0, antsep_m=S, lead_ns=LEAD)


def test_too_flat_points_are_refused_at_a_separation():
    x, t = _two_leg_points(0.5, lead=0.0)
    flat = 10.0 + (t - t.min()) * 0.1  # ten times flatter: faster than light
    with pytest.raises(ValueError, match="exceeds the speed of light"):
        fit_hyperbola(x, flat, APEX, antsep_m=S)


@pytest.mark.parametrize("antsep", [-0.01, MAX_ANTSEP_M + 0.01, math.nan, math.inf])
def test_a_separation_out_of_range_is_refused(antsep):
    x, t = _two_leg_points(0.2)
    with pytest.raises(ValueError, match="antenna separation"):
        fit_hyperbola(x, t, APEX, antsep_m=antsep)


@pytest.mark.parametrize("lead", [-0.1, math.nan, math.inf])
def test_a_lead_out_of_range_is_refused(lead):
    x, t = _two_leg_points(0.2)
    with pytest.raises(ValueError, match="lead"):
        fit_hyperbola(x, t, APEX, antsep_m=S, lead_ns=lead)


def test_the_largest_separation_is_accepted():
    x, t = _two_leg_points(1.0, antsep=MAX_ANTSEP_M, lead=0.0)
    fit = fit_hyperbola(x, t, APEX, antsep_m=MAX_ANTSEP_M)
    assert fit.v_m_ns == pytest.approx(V, rel=1e-6)


def test_fit_lead_is_the_air_wave_time_only_under_a_time_zero_step():
    assert fit_lead_ns(0.23, True) == pytest.approx(0.23 / C_M_PER_NS)
    assert fit_lead_ns(0.23, False) == 0.0
    assert fit_lead_ns(0.0, True) == 0.0


# --- Saved fits (#296): a fit notes the model its numbers were measured with.

TODAYS_KEYS = {
    "t0_ns",
    "v_m_ns",
    "v_stderr_m_ns",
    "rms_ns",
    "apex_trace",
    "points",
    "fitted_at",
    "zero_ns",
}


def _stored(depth: float = 0.1, **model: float) -> tuple[StoredFit, np.ndarray]:
    """A saved fit whose clicked points are two-leg times on a Time zero clock,
    one per trace of a 0.02 m ruler, and that ruler. The apex is clicked first,
    as the panel asks: it is the refit's apex guess."""
    distance = np.arange(500) * 0.02
    x, t = _two_leg_points(depth, n=15)
    traces = np.rint(x / 0.02).astype(int)
    traces = traces[np.argsort(np.abs(traces - 250), kind="stable")]
    x = distance[traces]
    t = two_leg_time_ns(x, APEX, depth, S, V) - LEAD
    fit = StoredFit(
        t0_ns=1.0,
        v_m_ns=0.1,
        v_stderr_m_ns=0.01,
        rms_ns=0.1,
        apex_trace=250,
        points=tuple((int(i), float(ti)) for i, ti in zip(traces, t)),
        fitted_at="2026-12-07T00:00:00+00:00",
        **model,
    )
    return fit, distance


def test_a_fit_without_separation_saves_todays_keys():
    fit, _ = _stored()
    assert set(fit.to_dict()) == TODAYS_KEYS
    assert StoredFit.from_dict(fit.to_dict()) == fit


def test_a_fit_with_separation_round_trips():
    fit, _ = _stored(antsep_m=S, lead_ns=LEAD)
    doc = fit.to_dict()
    assert set(doc) == TODAYS_KEYS | {"antsep_m", "lead_ns"}
    assert (doc["antsep_m"], doc["lead_ns"]) == (S, LEAD)
    assert StoredFit.from_dict(doc) == fit


def test_a_separation_without_a_lead_saves_only_the_separation():
    fit, _ = _stored(antsep_m=S)
    assert set(fit.to_dict()) == TODAYS_KEYS | {"antsep_m"}
    assert StoredFit.from_dict(fit.to_dict()) == fit


def test_fit_at_zero_measures_with_the_given_separation_and_records_it():
    fit, distance = _stored()
    again = fit_at_zero(fit, distance, 0.0, antsep_m=S, lead_ns=LEAD)
    assert again.v_m_ns == pytest.approx(V, rel=1e-6)
    assert (again.antsep_m, again.lead_ns) == (S, LEAD)
    assert again.apex_trace == 250
    today = fit_at_zero(fit, distance, 0.0)
    assert today.v_m_ns > 1.1 * V  # the zero-offset fit reads fast on these points
    assert (today.antsep_m, today.lead_ns) == (0.0, 0.0)


def test_fit_at_zero_follows_the_given_model_not_the_recorded_one():
    """A fit follows its line's current separation; what it recorded is only
    what its stored numbers were measured with."""
    fit, distance = _stored(antsep_m=S, lead_ns=LEAD)
    assert fit_at_zero(fit, distance, 0.0).antsep_m == 0.0
    assert refit(fit, distance, 0.0).antsep_m == 0.0
    assert refit(fit, distance, 0.0, antsep_m=S, lead_ns=LEAD).v_m_ns == pytest.approx(V, rel=1e-6)
