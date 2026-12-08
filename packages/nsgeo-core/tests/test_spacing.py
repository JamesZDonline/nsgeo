"""The one gap rule for GPS lines (M17c, #134)."""

from __future__ import annotations

import numpy as np
import pytest
from nsgeo.geometry.spacing import (
    CARRY_RATIO,
    carry_windows,
    gap_steps,
    resample_even,
    sample_back,
    squeezed,
    usual_step,
)


def test_the_usual_step_is_the_median_step():
    assert usual_step(np.array([0.0, 0.02, 0.04, 0.06, 1.0, 1.02])) == pytest.approx(0.02)


def test_a_step_over_ten_usual_steps_is_a_gap():
    d = np.concatenate([np.arange(10) * 0.02, 0.18 + 0.6 + np.arange(10) * 0.02])
    assert gap_steps(d).tolist() == [False] * 9 + [True] + [False] * 9


def test_the_threshold_is_strictly_longer_than_ten_usual_steps():
    base = np.arange(20) * 0.1  # usual step 0.1 m, so Gap over 1.0 m
    assert not gap_steps(np.append(base, base[-1] + 0.999)).any()
    assert gap_steps(np.append(base, base[-1] + 1.001))[-1]


def test_a_falling_distance_has_the_same_gaps_as_its_reverse():
    d = np.array([0.0, 0.02, 0.04, 0.5, 1.0, 1.5, 1.52, 1.54])
    assert gap_steps(-d).tolist() == gap_steps(d).tolist()


@pytest.mark.filterwarnings("error")
def test_a_line_with_no_spacing_has_no_gaps():
    d = np.full(10, 3.0)
    assert usual_step(d) == 0.0
    assert not gap_steps(d).any()


def test_fewer_than_two_traces():
    one = np.array([1.0])
    assert gap_steps(one).tolist() == []
    none = np.array([])
    assert gap_steps(none).size == 0
    assert usual_step(one) == 0.0 and usual_step(none) == 0.0


def test_a_lift_at_either_end_leaves_the_end_trace_drawn():
    d = np.concatenate([[0.0], 1.0 + np.arange(10) * 0.02, [2.0]])
    assert gap_steps(d)[0] and gap_steps(d)[-1]


def _with_gap():
    """1.0 m of 0.02 m steps, a 1.011 m gap, 1.0 m more. The right block starts
    off the 0.02 m grid on purpose, so an edge trace is never on a column."""
    left = np.arange(0.0, 1.0001, 0.02)
    right = left + 2.011
    return np.concatenate([left, right])


def test_nothing_is_invented_inside_a_gap():
    x = _with_gap()
    data = np.ones((4, x.size))
    even, x0, step = resample_even(data, x)
    cols = x0 + np.arange(even.shape[1]) * step
    edge_l, edge_r = 1.0, 2.011
    far = (np.abs(cols - edge_l) >= step - 1e-9) & (np.abs(cols - edge_r) >= step - 1e-9)
    inside = (cols > edge_l) & (cols < edge_r) & far
    assert inside.sum() > 40
    assert not even[:, inside].any()
    near = (cols > edge_l) & (cols < edge_r) & ~far
    assert (even[:, near] > 0).all()


def test_a_lone_trace_between_two_gaps_survives_the_round_trip():
    x = _with_gap()
    x = np.insert(x, 51, 1.5)  # alone in the middle of the gap: gaps on both sides
    data = np.ones((3, x.size))
    g = gap_steps(x)
    assert g[50] and g[51]  # gaps on both sides of trace 51
    even, x0, step = resample_even(data, x)
    back = sample_back(even, x0, step, x)
    np.testing.assert_allclose(back[:, 51], 1.0, atol=1e-9)
    np.testing.assert_allclose(back, 1.0, atol=1e-9)


def test_sample_back_returns_each_trace_at_its_own_distance():
    x = _with_gap()
    x = np.insert(x, 51, 1.5)  # a lone trace in the gap as well
    x = np.insert(x, 10, x[10])  # and a repeated distance: the cart stood still
    rows = np.array([[1.0], [3.0]])
    data = rows + 0.7 * x[None, :]
    even, x0, step = resample_even(data, x)
    back = sample_back(even, x0, step, x)
    np.testing.assert_allclose(back, data, atol=1e-9)
    assert np.isfinite(back).all()


def test_a_falling_distance_resamples_like_its_reverse():
    x = _with_gap()
    data = np.random.default_rng(0).normal(size=(3, x.size))
    a, a0, astep = resample_even(data, x)
    b, b0, bstep = resample_even(data[:, ::-1], x[::-1])
    np.testing.assert_allclose(a, b, atol=1e-12)
    assert (a0, astep) == (b0, bstep)


def test_a_line_with_no_usual_step_cannot_be_resampled():
    with pytest.raises(ValueError):
        resample_even(np.ones((2, 5)), np.full(5, 3.0))


def test_a_line_ending_in_a_near_zero_step_does_not_blow_up():
    x = np.arange(0.0, 1.0001, 0.02)
    data = 1.0 + 0.5 * x[None, :] * np.ones((3, 1))
    longer = np.append(x, x[-1] + 1e-5)
    more = np.append(data, data[:, -1:] + 0.3, axis=1)
    even, _, _ = resample_even(more, longer)
    assert even.max() <= 1.8
    assert even.min() >= 0.9


def _line_with_run(steps_m: list[float]) -> np.ndarray:
    """A line of 2 cm steps with a run of the given long steps in the middle."""
    steps = [0.02] * 10 + steps_m + [0.02] * 10
    return np.concatenate([[0.0], np.cumsum(steps)])


def test_a_run_of_long_steps_under_half_a_metre_is_no_gap():
    d = _line_with_run([0.245, 0.245])  # 0.49 m
    assert not gap_steps(d).any()


def test_a_run_of_exactly_half_a_metre_is_a_gap():
    d = _line_with_run([0.25, 0.25])
    assert gap_steps(d)[10:12].all() and gap_steps(d).sum() == 2


def test_one_long_step_of_0_6_m_is_a_gap():
    d = _line_with_run([0.6])
    assert gap_steps(d)[10]


def test_two_short_runs_apart_stay_two_non_gaps():
    d = np.concatenate([[0.0], np.cumsum([0.02] * 10 + [0.3] + [0.02] * 10 + [0.3] + [0.02] * 10)])
    assert not gap_steps(d).any()  # 0.6 m of long steps in all, but never 0.5 m together


def test_a_falling_distance_gives_the_same_minimum_result():
    for run in ([0.245, 0.245], [0.25, 0.25]):
        d = _line_with_run(run)
        assert gap_steps(-d).tolist() == gap_steps(d).tolist()


def test_resample_even_treats_a_short_run_as_ordinary_steps():
    d = _line_with_run([0.2, 0.2])  # 0.4 m: no gap
    data = np.ones((4, d.size))
    even, _x0, _step = resample_even(data, d)
    assert (even == 1.0).all()  # nothing zeroed


def test_resample_even_forced_gap():
    # Traces 2 cm apart, a one-trace jump of 4 cm (a trimmed trace), then 2 cm again.
    x = np.concatenate([np.arange(6) * 0.02, 0.10 + 0.04 + np.arange(6) * 0.02])
    data = np.ones((3, x.size))
    plain, _x0, _step = resample_even(data, x)
    assert (plain == 1.0).all()  # 4 cm is no gap: the span is interpolated
    forced = np.zeros(x.size - 1, dtype=bool)
    forced[5] = True
    even, x0, step = resample_even(data, x, gap_after=forced)
    middle = int(round((0.12 - x0) / step))  # the column in the middle of the jump
    assert (even[:, middle] == 0.0).all()
    assert (np.delete(even, middle, axis=1) == 1.0).all()


def test_resample_even_forced_gap_needs_one_flag_per_step():
    x = np.arange(6) * 0.02
    with pytest.raises(ValueError):
        resample_even(np.ones((3, 6)), x, gap_after=np.zeros(3, dtype=bool))


def test_a_half_metre_step_that_floats_a_hair_short_is_still_a_gap():
    d = np.concatenate([np.arange(10) * 0.02, 0.18 + 0.5 + np.arange(10) * 0.02])
    assert gap_steps(d)[9]


def _squeezed_line(n_short: int, short_step: float = 0.004) -> np.ndarray:
    """2 cm steps, then `n_short` steps of `short_step`, then 2 cm steps again."""
    steps = [0.02] * 30 + [short_step] * n_short + [0.02] * 30
    return np.concatenate([[0.0], np.cumsum(steps)])


def test_nine_squeezed_traces_are_not_a_stretch_ten_are():
    assert squeezed(_squeezed_line(8)) == []  # 9 traces
    assert squeezed(_squeezed_line(9)) == [(30, 39)]  # 10 traces


def test_a_step_of_exactly_a_quarter_of_the_usual_step_is_not_squeezed():
    assert squeezed(_squeezed_line(20, short_step=0.005)) == []
    assert squeezed(_squeezed_line(20, short_step=0.0049)) == [(30, 50)]


def test_squeezed_does_not_depend_on_gap_over_and_reads_a_falling_line():
    d = _squeezed_line(12)
    assert squeezed(-d) == squeezed(d) == [(30, 42)]


def test_a_line_with_no_usual_step_has_no_squeezed_stretch():
    assert squeezed(np.zeros(30)) == []
    assert squeezed(np.array([0.0])) == []


def test_two_squeezed_runs_apart_are_two_stretches():
    steps = [0.02] * 30 + [0.001] * 12 + [0.02] * 30 + [0.001] * 12 + [0.02] * 30
    d = np.concatenate([[0.0], np.cumsum(steps)])
    assert squeezed(d) == [(30, 42), (72, 84)]


def test_resample_even_refuses_a_distance_that_turns_back():
    d = _line_with_run([0.6])
    d[5] = d[3]  # a step backwards
    with pytest.raises(ValueError, match="turns back"):
        resample_even(np.ones((2, d.size)), d)
    # a falling line is fine
    resample_even(np.ones((2, d.size)), -_line_with_run([0.6]))


def test_carry_ratio_is_two():
    assert CARRY_RATIO == 2.0


def test_carry_windows_need_both_the_excess_and_the_ratio():
    traces = [0, 20, 28, 48, 1248]
    xy = [(0.0, 0.0), (0.34, 0.0), (2.44, 0.0), (2.78, 0.0), (23.38, 0.0)]
    # 8 traces over 2.1 m is a carry; 1200 traces (20 m) over 20.6 m is slip (ratio 1.03)
    assert carry_windows(traces, xy, 60.0, [False] * 4) == [(20, 28)]
    # an RTK bridge is never a carry; a line with no wheel has none
    assert carry_windows(traces, xy, 60.0, [False, True, False, False]) == []
    assert carry_windows(traces, xy, 0.0, [False] * 4) == []


def test_wheel_with_carries_takes_given_flags():
    from nsgeo.geometry.spacing import wheel_with_carries

    d = np.concatenate([np.arange(10) * 0.02, 0.18 + 0.6 + np.arange(10) * 0.02])
    assert gap_steps(d).any()
    none = np.zeros(d.size - 1, dtype=bool)
    metres, flags = wheel_with_carries(d, 60.0, none)
    np.testing.assert_allclose(np.diff(metres), 1 / 60.0)
    assert not flags.any()
    with pytest.raises(ValueError):
        wheel_with_carries(d, 60.0, np.zeros(d.size, dtype=bool))


def test_ordinary_steps_break_a_run():
    u = 0.02
    d = np.concatenate([[0.0], np.cumsum([u] * 12 + [0.3, 0.3] + [u] * 12)])
    both = gap_steps(d)
    assert both[12:14].all() and both.sum() == 2
    ordinary = np.zeros(d.size - 1, dtype=bool)
    ordinary[12] = True
    assert not gap_steps(d, ordinary).any()  # the 0.3 m left over is under MIN_GAP_M
    np.testing.assert_array_equal(gap_steps(d, None), both)
    with pytest.raises(ValueError):
        gap_steps(d, np.zeros(d.size, dtype=bool))
