import pytest
from nsgeo.velocity_spread import apex_trend, far_from_others, fit_spread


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


def test_far_from_others_at_the_two_sd_edge():
    # others of e: mean 0.115, sd 0.012910 -> e is far when |e - 0.115| > 0.025820
    assert far_from_others(dict(a=0.10, b=0.11, c=0.12, d=0.13, e=0.141)) == {"e"}
    assert far_from_others(dict(a=0.10, b=0.11, c=0.12, d=0.13, e=0.140)) == frozenset()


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
