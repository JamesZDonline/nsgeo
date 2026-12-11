import pytest
from nsgeo.velocity_spread import apex_trend, far_from_others, far_limit, fit_spread, trend_limit


def test_fit_spread_of_three():
    s = fit_spread([0.10, 0.12, 0.14])
    assert (s.n, s.lo, s.hi) == (3, 0.10, 0.14)
    assert s.mean == pytest.approx(0.12) and s.sd == pytest.approx(0.02)
    assert s.se == pytest.approx(0.011547005)


def test_fit_spread_of_one_has_no_sd():
    s = fit_spread([0.1])
    assert (s.n, s.mean, s.sd, s.se, s.lo, s.hi) == (1, 0.1, None, None, 0.1, 0.1)


def test_fit_spread_refuses_nothing_and_non_finite():
    for bad in ([], [0.1, float("nan")]):
        with pytest.raises(ValueError):
            fit_spread(bad)


def test_far_from_others_at_the_t_edge():
    # others of e: mean 0.115, sd 0.012910; limit 3.557 sd = 0.045920 -> e far past 0.16092
    assert far_from_others(dict(a=0.10, b=0.11, c=0.12, d=0.13, e=0.161)) == {"e"}
    assert far_from_others(dict(a=0.10, b=0.11, c=0.12, d=0.13, e=0.160)) == frozenset()


def test_far_limit_is_a_prediction_interval():
    assert far_limit(4) == pytest.approx(3.557, abs=1e-3)
    assert far_limit(18) == pytest.approx(2.168, abs=1e-3)
    with pytest.raises(ValueError):
        far_limit(1)


def test_trend_limit_is_students_t_and_steps_down_the_table():
    assert trend_limit(4) == 4.303
    assert trend_limit(19) == 2.110
    assert trend_limit(37) == 2.042  # df 35 uses the df 30 value
    assert trend_limit(500) == 1.980
    with pytest.raises(ValueError):
        trend_limit(2)


def test_four_points_between_two_and_the_t_bar_are_not_clear():
    # slope / error is 2.1: past a fixed 2, short of 4.303
    t = apex_trend([(1, 0.10), (2, 0.12), (3, 0.11), (4, 0.14)])
    assert 2 < abs(t.slope) / t.slope_se < trend_limit(4)
    assert t.n == 4 and not t.clear


def test_about_the_same_ratio_is_clear_with_enough_points():
    noise = [0.01, -0.01, 0.005, -0.005] * 5
    t = apex_trend([(i + 1, 0.10 + 0.0008 * (i + 1) + noise[i]) for i in range(20)])
    assert t.n == 20 and 2.1 < abs(t.slope) / t.slope_se < 2.2
    assert t.clear


def test_far_from_others_needs_five():
    assert far_from_others(dict(a=0.1, b=0.1, c=0.1, e=0.5)) == frozenset()


def test_zero_spread_others_flag_only_a_differing_fit():
    assert far_from_others(dict(a=0.1, b=0.1, c=0.1, d=0.1, e=0.12)) == {"e"}
    assert far_from_others(dict(a=0.1, b=0.1, c=0.1, d=0.1, e=0.1)) == frozenset()


def test_a_clear_rise_with_apex_time():
    t = apex_trend([(5, 0.100), (15, 0.112), (25, 0.118), (35, 0.131)])
    assert t.clear and t.slope == pytest.approx(0.00099)
    assert (t.t_lo, t.t_hi) == (5, 35)
    assert t.v_lo == pytest.approx(0.1004) and t.v_hi == pytest.approx(0.1301)


def test_a_slope_inside_its_error_is_not_clear():
    assert not apex_trend([(5, 0.110), (15, 0.125), (25, 0.105), (35, 0.122)]).clear
    assert not apex_trend([(2, 0.12), (4, 0.10), (6, 0.13), (8, 0.11)]).clear


def test_a_falling_trend_has_a_negative_slope():
    t = apex_trend([(5, 0.131), (15, 0.118), (25, 0.112), (35, 0.100)])
    assert t.clear and t.slope < 0


def test_no_trend_from_three_fits_or_one_apex_time():
    assert apex_trend([(5, 0.1), (15, 0.11), (25, 0.12)]) is None
    assert apex_trend([(5, 0.1), (5, 0.11), (5, 0.12), (5, 0.13)]) is None


def test_seven_equal_fits_flag_nothing_and_a_lone_differing_one_is_flagged():
    assert far_from_others({i: 0.1 for i in range(7)}) == frozenset()
    fits = {i: 0.1 for i in range(6)}
    fits[6] = 0.12
    assert far_from_others(fits) == {6}
