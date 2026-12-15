import numpy as np
import pytest
from nsgeo.velocity_display import VELOCITY_DECIMALS
from nsgeo.velocity_fit import (
    StoredFit,
    applied_fit_note,
    fit_at_zero,
    fit_hyperbola,
    fit_number,
    poorly_constrained,
    radar_clock_note,
    refit,
    unusable_fit_note,
)


def test_points_on_an_analytic_hyperbola_recover_its_parameters():
    v, t0, x0 = 0.1, 20.0, 5.0
    x = np.array([2.0, 3.5, 5.0, 6.5, 8.0])
    t = np.sqrt(t0**2 + (4.0 / v**2) * (x - x0) ** 2)
    fit = fit_hyperbola(x, t, apex_guess_m=x0, search_m=0.0)
    assert fit.v_m_ns == pytest.approx(v, rel=1e-9)
    assert fit.t0_ns == pytest.approx(t0, rel=1e-9)
    assert fit.rms_ns == pytest.approx(0.0, abs=1e-9)
    assert fit.n_points == 5


def test_hyperbola_time_evaluates_the_fitted_curve():
    from nsgeo.velocity_fit import hyperbola_time

    v, t0, x0 = 0.1, 20.0, 5.0
    x = np.array([2.0, 3.5, 5.0, 6.5, 8.0])
    fit = fit_hyperbola(x, np.sqrt(t0**2 + (4.0 / v**2) * (x - x0) ** 2), x0, search_m=0.0)
    probe = np.array([0.0, 4.0, 5.0, 9.5])
    expected = np.sqrt(t0**2 + (4.0 / v**2) * (probe - x0) ** 2)
    assert hyperbola_time(fit, probe) == pytest.approx(expected, rel=1e-9)
    assert hyperbola_time(fit, probe)[2] == pytest.approx(t0)  # the apex time is t0


def _fit(apex_m: float, t0: float, v: float):
    from nsgeo.velocity_fit import HyperbolaFit

    return HyperbolaFit(
        apex_x_m=apex_m, t0_ns=t0, v_m_ns=v, v_stderr_m_ns=0.0, rms_ns=0.0, n_points=3
    )


def test_curve_samples_crowd_at_the_apex_and_include_it():
    """#278: sampled evenly along the line, a narrow hyperbola on a long line
    got two vertices on its bend and none at its peak. The numbers are the
    author's narrowest hand fit: half-width v*t0/2 = 6.8 traces at 60
    traces/m on a 1742-trace line, apex at trace 1100."""
    from nsgeo.velocity_fit import hyperbola_sample_x, hyperbola_time

    tpm, n = 60.0, 1742
    a_m = 6.8 / tpm
    t0 = 4.0
    fit = _fit(1100 / tpm, t0, 2 * a_m / t0)
    lo, hi = 0.0, (n - 1) / tpm
    x = hyperbola_sample_x(fit, lo, hi, 200)
    assert np.all(np.diff(x) > 0)
    assert (x[0], x[-1]) == (lo, hi)
    assert fit.apex_x_m in x  # the peak is a vertex, so nothing is cut off it
    assert x.size == 201
    # crowded at the bend, sparse along the straight legs
    gaps = np.diff(x)
    assert gaps.min() < a_m / 10 and gaps.max() > 50 * gaps.min()
    # drawn through these points, the curve stays on the hyperbola near its peak
    fine = np.linspace(fit.apex_x_m - 3 * a_m, fit.apex_x_m + 3 * a_m, 4001)
    drawn = np.interp(fine, x, hyperbola_time(fit, x))
    assert np.max(drawn - hyperbola_time(fit, fine)) < 0.01 * t0


def test_curve_samples_are_even_in_the_hyperbolas_parameter():
    from nsgeo.velocity_fit import hyperbola_sample_x

    fit = _fit(5.0, 20.0, 0.1)
    a = 0.1 * 20.0 / 2
    x = hyperbola_sample_x(fit, 7.0, 30.0, 50)  # apex outside: no extra point
    assert x.size == 50
    u = np.arcsinh((x - 5.0) / a)
    np.testing.assert_allclose(np.diff(u), np.diff(u)[0], rtol=1e-9)


def test_curve_samples_without_a_bend_are_even():
    """t0 = 0 is a V with no bend to crowd at: evenly spaced, as before."""
    from nsgeo.velocity_fit import hyperbola_sample_x

    x = hyperbola_sample_x(_fit(5.0, 0.0, 0.1), 0.0, 10.0, 11)
    np.testing.assert_allclose(x, np.linspace(0.0, 10.0, 11))


def test_a_wrong_apex_guess_is_recovered_by_the_search():
    v, t0, x0 = 0.1, 20.0, 5.0
    x = np.array([2.0, 3.5, 5.0, 6.5, 8.0])
    t = np.sqrt(t0**2 + (4.0 / v**2) * (x - x0) ** 2)
    fit = fit_hyperbola(x, t, apex_guess_m=5.4, search_m=0.5)
    assert fit.apex_x_m == pytest.approx(5.0, abs=0.011)  # grid step is 0.01 m
    assert fit.v_m_ns == pytest.approx(v, rel=1e-3)


def test_the_reported_sigma_brackets_the_error_under_noise():
    v, t0, x0 = 0.1, 20.0, 5.0
    x = np.linspace(2.0, 8.0, 9)
    t = np.sqrt(t0**2 + (4.0 / v**2) * (x - x0) ** 2)
    t = t + np.random.default_rng(0).normal(0.0, 0.2, size=t.size)
    fit = fit_hyperbola(x, t, apex_guess_m=x0, search_m=0.0)
    assert abs(fit.v_m_ns - v) <= 3.0 * fit.v_stderr_m_ns


def test_rms_is_in_nanoseconds_of_time_not_of_time_squared():
    v, t0, x0 = 0.1, 20.0, 5.0
    x = np.linspace(2.0, 8.0, 9)
    t = np.sqrt(t0**2 + (4.0 / v**2) * (x - x0) ** 2)
    t = t + np.random.default_rng(0).normal(0.0, 0.2, size=t.size)
    fit = fit_hyperbola(x, t, apex_guess_m=x0, search_m=0.0)
    # Independent of the implementation: the root-mean-square gap, in ns,
    # between each clicked time and the curve built from the fitted v and t0.
    curve = np.sqrt(fit.t0_ns**2 + (4.0 / fit.v_m_ns**2) * (x - x0) ** 2)
    expected = np.sqrt(np.sum((t - curve) ** 2) / t.size)
    assert 0.05 < expected < 0.5  # noise of 0.2 ns: ns, not ns squared
    assert fit.rms_ns == pytest.approx(expected, rel=1e-6)


def test_points_clustered_near_the_apex_report_a_large_sigma_while_the_residual_stays_quiet():
    v, t0, x0 = 0.1, 20.0, 5.0

    def noisy(x):
        t = np.sqrt(t0**2 + (4.0 / v**2) * (x - x0) ** 2)
        return t + np.random.default_rng(1).normal(0.0, 0.2, size=t.size)

    spread_x = np.array([2.0, 3.5, 5.0, 6.5, 8.0])
    tight_x = np.array([4.7, 4.85, 5.0, 5.15, 5.3])
    spread = fit_hyperbola(spread_x, noisy(spread_x), apex_guess_m=x0, search_m=0.0)
    tight = fit_hyperbola(tight_x, noisy(tight_x), apex_guess_m=x0, search_m=0.0)
    assert tight.v_stderr_m_ns > 5.0 * spread.v_stderr_m_ns  # sigma warns
    assert tight.rms_ns < 2.0 * spread.rms_ns  # the residual does not


def _good():
    x = np.array([2.0, 3.5, 5.0, 6.5, 8.0])
    return x, np.sqrt(20.0**2 + 400.0 * (x - 5.0) ** 2)


def test_two_points_are_refused():
    with pytest.raises(ValueError, match="at least 3 points"):
        fit_hyperbola(np.array([4.0, 5.0]), np.array([21.0, 20.0]), apex_guess_m=5.0)


def test_a_non_positive_time_is_refused():
    x, t = _good()
    t[1] = 0.0
    with pytest.raises(ValueError, match="positive"):
        fit_hyperbola(x, t, apex_guess_m=5.0)


def test_a_non_finite_time_is_refused():
    x, t = _good()
    t[1] = np.nan
    with pytest.raises(ValueError, match="finite"):
        fit_hyperbola(x, t, apex_guess_m=5.0)


def test_an_upward_opening_set_is_refused():
    x = np.array([2.0, 3.5, 5.0, 6.5, 8.0])
    t = np.sqrt(400.0 - 10.0 * (x - 5.0) ** 2)
    with pytest.raises(ValueError, match="open upward"):
        fit_hyperbola(x, t, apex_guess_m=5.0, search_m=0.0)


def test_a_superluminal_fit_is_refused():
    x = np.array([2.0, 3.5, 5.0, 6.5, 8.0])
    t = np.sqrt(20.0**2 + (4.0 / 0.5**2) * (x - 5.0) ** 2)
    with pytest.raises(ValueError, match="C_M_PER_NS"):
        fit_hyperbola(x, t, apex_guess_m=5.0, search_m=0.0)


def test_all_points_at_one_offset_are_refused():
    x = np.full(4, 5.0)
    t = np.array([20.0, 20.1, 19.9, 20.0])
    with pytest.raises(ValueError, match="same position"):
        fit_hyperbola(x, t, apex_guess_m=5.0)


def test_points_symmetric_about_the_apex_are_refused_as_having_no_lever_arm():
    # Different x, identical offset from the apex: the design matrix is singular.
    x = np.array([3.0, 7.0, 3.0, 7.0])
    t = np.array([30.0, 30.1, 29.9, 30.0])
    with pytest.raises(ValueError, match="same distance"):
        fit_hyperbola(x, t, apex_guess_m=5.0, search_m=0.0)


@pytest.mark.parametrize("search", [-0.5, float("nan"), float("inf")])
def test_a_negative_or_non_finite_search_is_refused(search):
    x, t = _good()
    with pytest.raises(ValueError, match="search"):
        fit_hyperbola(x, t, apex_guess_m=5.0, search_m=search)


def test_a_non_finite_apex_guess_is_refused_by_name():
    x, t = _good()
    with pytest.raises(ValueError, match="apex guess"):
        fit_hyperbola(x, t, apex_guess_m=float("nan"))


def test_two_dimensional_input_is_not_called_a_length_mismatch():
    x = np.zeros((2, 3))
    with pytest.raises(ValueError, match="one-dimensional"):
        fit_hyperbola(x, x + 20.0, apex_guess_m=0.0)


def test_a_searched_apex_needs_a_fourth_point():
    x, t = _good()
    with pytest.raises(ValueError, match="at least 4 points"):
        fit_hyperbola(x[:3], t[:3], apex_guess_m=5.0, search_m=0.25)


def test_the_reported_sigma_is_calibrated_over_many_noise_draws():
    v, t0, x0 = 0.1, 20.0, 5.0
    x = np.linspace(2.0, 8.0, 9)
    clean = np.sqrt(t0**2 + (4.0 / v**2) * (x - x0) ** 2)
    rng = np.random.default_rng(42)
    vs, sigmas = [], []
    for _ in range(2000):
        fit = fit_hyperbola(x, clean + rng.normal(0.0, 0.2, x.size), x0, search_m=0.0)
        vs.append(fit.v_m_ns)
        sigmas.append(fit.v_stderr_m_ns)
    ratio = np.mean(sigmas) / np.std(vs)
    assert 0.9 < ratio < 1.1


def _stored_on_the_radar_clock(zero_ns=-0.5):
    """A 9-point hyperbola (t0 20 ns, v 0.1) fitted on its own clock, stored with its
    times on the radar clock (each plus zero_ns). Traces are 1 cm apart."""
    traces = np.arange(0, 90, 10)
    distance = np.arange(100) * 0.01
    x = distance[traces]
    t = np.sqrt(20.0**2 + (4.0 / 0.1**2) * (x - x[4]) ** 2)
    fitted = fit_hyperbola(x, t, x[0])
    stored = StoredFit(
        fitted.t0_ns,
        fitted.v_m_ns,
        fitted.v_stderr_m_ns,
        fitted.rms_ns,
        4,
        tuple((int(tr), float(ti + zero_ns)) for tr, ti in zip(traces, t)),
        "2026-11-10T00:00:00+00:00",
        zero_ns,
    )
    return stored, distance, x, t


def test_refit_at_the_fits_own_zero_reproduces_it():
    stored, distance, _, _ = _stored_on_the_radar_clock()
    again = refit(stored, distance, -0.5)
    assert again.v_m_ns == pytest.approx(stored.v_m_ns, rel=1e-12)
    assert again.t0_ns == pytest.approx(stored.t0_ns, rel=1e-12)


def test_refit_at_a_moved_zero_equals_a_fresh_fit_of_the_shifted_points():
    stored, distance, x, _ = _stored_on_the_radar_clock()
    moved = refit(stored, distance, -2.0)
    radar_t = np.array([t for _, t in stored.points])
    fresh = fit_hyperbola(x, radar_t - (-2.0), x[0])
    assert moved.v_m_ns == pytest.approx(fresh.v_m_ns, rel=1e-12)
    assert moved.t0_ns == pytest.approx(fresh.t0_ns, rel=1e-12)


def test_fit_at_zero_at_its_own_zero_gives_its_numbers_and_at_a_moved_zero_refits():
    stored, distance, _, _ = _stored_on_the_radar_clock()
    same = fit_at_zero(stored, distance, stored.zero_ns)
    assert same.v_m_ns == pytest.approx(stored.v_m_ns, rel=1e-12)
    assert same.t0_ns == pytest.approx(stored.t0_ns, rel=1e-12)
    assert same.points == stored.points
    moved = fit_at_zero(stored, distance, -2.0)
    assert moved.zero_ns == -2.0
    assert moved.points == stored.points
    assert moved.apex_trace == int(
        np.argmin(np.abs(distance - refit(stored, distance, -2.0).apex_x_m))
    )


# A line 2 m long at 100 traces per metre; the wheel is the true ruler.
_WHEEL = np.arange(200) / 100.0
_CLICKS = np.arange(80, 121, 5)  # apex at trace 100, first click 0.2 m from it
_TRUE_V = 0.1


def _stored_on(distance, zero_ns=0.0):
    """A fit of the clicks on a 20 ns, 0.1 m/ns diffraction (times true to the
    wheel), measured and saved on `distance` as the plugin saves one."""
    t = np.sqrt(20.0**2 + (4.0 / _TRUE_V**2) * (_WHEEL[_CLICKS] - _WHEEL[100]) ** 2)
    x = distance[_CLICKS]
    fitted = fit_hyperbola(x, t, float(x[0]))
    return StoredFit(
        fitted.t0_ns,
        fitted.v_m_ns,
        fitted.v_stderr_m_ns,
        fitted.rms_ns,
        int(np.argmin(np.abs(distance - fitted.apex_x_m))),
        tuple((int(tr), float(ti + zero_ns)) for tr, ti in zip(_CLICKS, t)),
        "2026-11-10T00:00:00+00:00",
        zero_ns,
    )


def test_a_saved_gps_fit_reads_the_wheel_velocity():
    squeezed = 0.4 * _WHEEL  # a GPS that lags: 0.4 m for every metre wheeled
    fit = _stored_on(squeezed)
    assert fit.v_m_ns == pytest.approx(0.4 * _TRUE_V, rel=0.01)
    at = fit_at_zero(fit, _WHEEL, fit.zero_ns)
    assert at.v_m_ns == pytest.approx(_TRUE_V, rel=0.01)
    assert at.points == fit.points


def test_a_tape_fit_is_unchanged():
    fit = _stored_on(_WHEEL, zero_ns=-0.5)
    at = fit_at_zero(fit, _WHEEL, fit.zero_ns)
    assert at.v_m_ns == pytest.approx(fit.v_m_ns, abs=1e-9)
    assert at.t0_ns == pytest.approx(fit.t0_ns, abs=1e-9)
    assert at.apex_trace == fit.apex_trace
    assert at.zero_ns == fit.zero_ns


def test_a_scale_change_stretches_the_velocity_and_keeps_t0():
    # #161: a grid line's Scale multiplies every distance by one factor, so a
    # saved fit measured on the new spacing reads k times as fast, with the
    # same t0 and apex trace. Close, not exact: the apex is searched on a grid
    # of fixed metres around the first click, which does not stretch with k.
    fit = _stored_on(_WHEEL, zero_ns=-0.5)
    at = fit_at_zero(fit, 1.03 * _WHEEL, fit.zero_ns)
    assert at.v_m_ns == pytest.approx(1.03 * fit.v_m_ns, rel=1e-3)
    assert at.v_m_ns != pytest.approx(fit.v_m_ns, rel=1e-2)  # it did move
    assert at.t0_ns == pytest.approx(fit.t0_ns, abs=1e-3)
    assert at.apex_trace == fit.apex_trace
    assert at.points == fit.points


def _carry_after(trace):
    carries = np.zeros(_WHEEL.size - 1, dtype=bool)
    carries[trace] = True
    return carries


def test_a_saved_fit_across_a_carry_cannot_be_measured():
    fit = _stored_on(_WHEEL)
    carries = _carry_after(99)  # the cart was lifted between traces 99 and 100
    with pytest.raises(ValueError, match="crosses a carry"):
        fit_at_zero(fit, _WHEEL, fit.zero_ns, carries=carries)
    with pytest.raises(ValueError, match="crosses a carry"):
        refit(fit, _WHEEL, fit.zero_ns, carries=carries)


def test_the_carry_refusal_is_the_shared_copy():
    from nsgeo.velocity_fit import CROSSES_CARRY_FIT

    assert CROSSES_CARRY_FIT == "crosses a carry, so it cannot be measured"
    fit = _stored_on(_WHEEL)
    with pytest.raises(ValueError) as caught:
        fit_at_zero(fit, _WHEEL, fit.zero_ns, carries=_carry_after(99))
    assert str(caught.value) == CROSSES_CARRY_FIT


def test_a_carry_beside_the_fit_or_only_past_its_left_out_points_is_no_bar():
    fit = _stored_on(_WHEEL)
    # Beside the fit: the carry is after its last click.
    beside = fit_at_zero(fit, _WHEEL, fit.zero_ns, carries=_carry_after(150))
    assert beside.v_m_ns == pytest.approx(fit.v_m_ns, abs=1e-9)
    # Between the last two clicks, but the last click is on a trimmed trace.
    trimmed = fit_at_zero(fit, _WHEEL, fit.zero_ns, left_out={120}, carries=_carry_after(117))
    assert trimmed.v_m_ns == pytest.approx(_TRUE_V, rel=0.01)
    # No flags at all: as before.
    assert fit_at_zero(fit, _WHEEL, fit.zero_ns, carries=None).v_m_ns == pytest.approx(
        fit.v_m_ns, abs=1e-9
    )


def test_whether_a_fit_crosses_a_carry_needs_no_zero_and_follows_refit():
    from nsgeo.velocity_fit import fit_crosses_carry

    fit = _stored_on(_WHEEL)
    assert fit_crosses_carry(fit, _carry_after(99))
    assert not fit_crosses_carry(fit, _carry_after(150))  # beside the fit
    assert not fit_crosses_carry(fit, _carry_after(117), left_out={120})  # past a left-out click
    assert not fit_crosses_carry(fit, np.zeros(_WHEEL.size - 1, dtype=bool))


def test_a_click_past_the_line_end_counts_as_the_end_trace_for_a_carry():
    fit = _stored_on(_WHEEL)
    short = _WHEEL[:110]  # the line now ends at trace 109: clicks past it clamp there
    carries = np.zeros(short.size - 1, dtype=bool)
    carries[-1] = True  # between traces 108 and 109
    with pytest.raises(ValueError, match="crosses a carry"):
        refit(fit, short, fit.zero_ns, carries=carries)


def test_an_old_fit_reads_as_the_radar_clock():
    doc = {
        "t0_ns": 18.4,
        "v_m_ns": 0.0984,
        "v_stderr_m_ns": 0.0041,
        "rms_ns": 0.31,
        "apex_trace": 412,
        "points": [[389, 21.2], [412, 18.6], [437, 21.9]],
        "fitted_at": "2026-10-22T14:02:11Z",
    }
    assert StoredFit.from_dict(doc).zero_ns == 0.0


@pytest.mark.parametrize(
    "fb, quiet", [(-0.10, True), (0.108, True), (-0.48, False), (-11.0, False)]
)
def test_radar_clock_note_is_quiet_within_half_a_sample(fb, quiet):
    assert (radar_clock_note(fb, 0.2165, None, None) == "") is quiet


def test_radar_clock_note_names_the_first_break_and_the_corrected_velocity():
    text = radar_clock_note(-0.48, 0.2165, 0.0703, 0.0712)
    assert "first break is at -0.5 ns" in text
    assert f"{0.0712:.{VELOCITY_DECIMALS}f} m/ns (+1.3%)" in text  # as every strip readout
    assert text.endswith("Add a Time zero step to measure from it.")


def test_radar_clock_note_names_the_corrected_rdp():
    # RDP 18.19 at 0.0703 m/ns, 17.73 at 0.0712: the percent is the RDP's own change.
    text = radar_clock_note(-0.48, 0.2165, 0.0703, 0.0712, quantity="rdp")
    assert "this fit would be an RDP of 17.7 (-2.5%)." in text
    assert "m/ns" not in text


def test_radar_clock_note_without_velocities_has_no_middle_sentence():
    assert "Measured from" not in radar_clock_note(-0.48, 0.2165, None, 0.07)


def test_applied_fit_note_is_quiet_when_the_velocities_agree_at_3dp():
    assert applied_fit_note(0.07031, 0.07034) == ""
    assert applied_fit_note(0.0703, 0.0704) == ""
    # Neutral about the cause: a new time zero, or a new ruler (#262).
    assert applied_fit_note(0.0703, 0.0712) == "applied 0.070; now measures 0.071"


def test_unusable_fit_note_carries_the_reason():
    # Neutral about the cause: fits always refit, so one can fail with no new time zero (#262).
    assert unusable_fit_note("too flat") == "cannot be measured: too flat"


@pytest.mark.parametrize(
    ("fit_id", "n"),
    [
        ("fit-1", 1),
        ("fit-12", 12),
        ("fit-007", 7),
        ("f7", 0),
        ("fit-", 0),
        ("fit-2b", 0),
        ("xfit-3", 0),
    ],
)
def test_fit_number_reads_n_of_a_fit_n_id_and_0_otherwise(fit_id, n):
    assert fit_number(fit_id) == n


def test_poorly_constrained_is_strictly_over_a_fifth():
    assert not poorly_constrained(0.1, 0.02)
    assert poorly_constrained(0.1, 0.0201)
