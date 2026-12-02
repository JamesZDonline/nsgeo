from __future__ import annotations

import numpy as np
import pytest
from nsgeo.geometry import gap_steps, usual_step
from nsgeo_qgis.ui.trace_axis import TraceAxis, wheel_with_carries


def _with_gap(n_each: int = 10, step: float = 0.02, gap: float = 0.5) -> np.ndarray:
    a = np.arange(n_each) * step
    return np.concatenate([a, a[-1] + gap + a])


def test_an_even_axis_puts_trace_units_linearly():
    ax = TraceAxis.from_distance(np.arange(20) * 0.05)
    u = np.array([0.5, 3.0, 7.25, 19.5])
    assert ax.walk_at(u) == pytest.approx((u - 0.5) * 0.05)
    assert ax.units_at_walk(ax.walk_at(u)) == pytest.approx(u)


def test_each_trace_reaches_halfway_to_its_neighbours():
    ax = TraceAxis.from_distance([0.0, 0.02, 0.05])
    lo, hi = ax.drawn()
    assert lo[1] == pytest.approx(0.01)
    assert hi[1] == pytest.approx(0.035)
    assert hi[0] == pytest.approx(lo[1])
    assert lo[2] == pytest.approx(hi[1])


def test_a_trace_reaches_half_a_usual_step_into_a_gap():
    d = _with_gap()
    ax = TraceAxis.from_distance(d)
    lo, hi = ax.drawn()
    usual = usual_step(d)
    assert hi[9] - d[9] == pytest.approx(usual / 2)
    assert d[10] - lo[10] == pytest.approx(usual / 2)


def test_a_lone_trace_between_two_gaps_is_drawn():
    d = np.array([0.0, 0.02, 0.04, 0.06, 1.0, 1.02, 1.04, 1.06])
    d = np.insert(d, 4, 0.5)  # a lone trace in the gap: gaps both sides
    ax = TraceAxis.from_distance(d)
    lo, hi = ax.drawn()
    assert lo[4] < hi[4]  # nothing is left out: a carry's traces are placed by the wheel
    assert ax.trace_at_walk(0.3) is None
    assert ax.trace_at_walk(0.5) == 4
    assert ax.trace_at_walk(0.025) == 1


def test_runs_group_adjoining_equal_columns():
    even = TraceAxis.from_distance(np.arange(12) * 0.02)
    runs = even.runs()
    assert len(runs) == 1 and runs[0][:2] == (0, 11)
    assert runs[0][2] == pytest.approx(-0.01) and runs[0][3] == pytest.approx(0.23)
    assert len(TraceAxis.from_distance(_with_gap()).runs()) == 2
    two = np.concatenate([np.arange(6) * 0.02, 0.1 + np.arange(1, 7) * 0.03])
    runs = TraceAxis.from_distance(two).runs()
    assert [r[:2] for r in runs] == [(0, 4), (5, 5), (6, 11)]


def test_a_reversed_line_walks_the_same_way_as_its_forward_twin():
    d = np.array([0.0, 0.02, 0.05, 0.09, 0.14])
    fwd = TraceAxis.from_distance(d)
    rev = TraceAxis.from_distance(d[::-1].copy())
    assert np.all(np.diff(rev.walk_at(np.arange(5) + 0.5)) > 0)
    lo, hi = rev.drawn()
    flo, fhi = fwd.drawn()
    assert (hi - lo) == pytest.approx((fhi - flo)[::-1])


def test_repeated_distances_do_not_break_the_inverse():
    d = np.array([0.0, 0.02, 0.02, 0.02, 0.06, 0.08, 0.08])
    ax = TraceAxis.from_distance(d)
    lo, hi = ax.drawn()
    assert np.all(np.isfinite(lo)) and np.all(np.isfinite(hi))
    for w in (-1.0, 0.0, 0.02, 0.05, 0.08, 1.0):
        assert np.isfinite(ax.units_at_walk(w))
        assert np.isfinite(ax.walk_at(w))
    assert ax.trace_at_walk(0.02) in (1, 2, 3)
    assert 0 <= ax.nearest_drawn(0.02) < 7


def test_a_lift_at_the_first_step_draws_trace_0_half_a_step_wide():
    d = np.concatenate([[0.0], 1.0 + np.arange(10) * 0.02])
    ax = TraceAxis.from_distance(d)
    usual = usual_step(d)
    lo, hi = ax.drawn()
    assert hi[0] - lo[0] == pytest.approx(usual)
    assert hi[0] - d[0] == pytest.approx(usual / 2)  # inward, into the gap
    assert d[0] - lo[0] == pytest.approx(usual / 2)  # outward, capped likewise


def test_an_end_step_that_is_not_a_gap_reaches_halfway_outward_uncapped():
    d = np.concatenate([[0.0], 0.06 + np.arange(10) * 0.02])  # first step 3 usual, no gap
    ax = TraceAxis.from_distance(d)
    lo, hi = ax.drawn()
    assert d[0] - lo[0] == pytest.approx(1.5 * 0.02)
    assert hi[0] - d[0] == pytest.approx(1.5 * 0.02)


def test_a_line_with_no_length_is_refused():
    with pytest.raises(ValueError):
        TraceAxis.from_distance([1.0, 1.0, 1.0])


def test_the_axis_owns_read_only_copies():
    src = np.arange(5) * 0.1
    ax = TraceAxis(src)
    src[2] = 99.0
    assert ax.distance[2] == pytest.approx(0.2)
    lo, hi = ax.drawn()
    assert not lo.flags.writeable and not hi.flags.writeable
    assert not ax.distance.flags.writeable


def test_a_distance_that_turns_back_is_refused():
    with pytest.raises(ValueError):
        TraceAxis.from_distance([0.0, 0.1, 0.05, 0.2])
    with pytest.raises(ValueError):
        TraceAxis.from_distance([0.0])
    with pytest.raises(ValueError):
        TraceAxis.from_distance([0.0, float("nan"), 0.2])


def test_a_squeezed_stretch_has_its_extent_count_and_length():
    steps = [0.02] * 30 + [0.002] * 14 + [0.02] * 30
    d = np.concatenate([[0.0], np.cumsum(steps)])
    ax = TraceAxis.from_distance(d)
    ((a, b, lo_m, hi_m, n, length),) = ax.squeezed()
    lo, hi = ax.drawn()
    assert (a, b, n) == (30, 44, 15)
    assert lo_m == lo[30] and hi_m == hi[44]
    assert length == pytest.approx(0.028)


def test_an_even_line_has_no_squeezed_stretch():
    assert TraceAxis.from_distance(np.arange(40) * 0.02).squeezed() == []


# ---- wheel_with_carries (walkthrough F3: the Trim traces drawing) --------------------


def _spun_and_carried() -> np.ndarray:
    """0.02 m a trace, a spin the GPS squeezed (traces 5-15 at 0.001 m) and a 0.8 m carry
    between traces 20 and 21."""
    steps = np.full(30, 0.02)
    steps[5:15] = 0.001
    steps[20] = 0.8
    return 3.0 + np.concatenate([[0.0], np.cumsum(steps)])


def test_the_wheel_spaces_every_step_but_the_carries():
    d = _spun_and_carried()
    w, gaps = wheel_with_carries(d, 50.0)
    expected = np.full(30, 0.02)
    expected[20] = 0.8
    assert np.diff(w) == pytest.approx(expected)
    assert w[0] == d[0]
    assert gaps.tolist() == gap_steps(d).tolist()
    assert np.flatnonzero(gaps).tolist() == [20]


def test_a_falling_line_falls_on_the_wheel_too():
    d = _spun_and_carried()[::-1].copy()
    w, gaps = wheel_with_carries(d, 50.0)
    assert w[0] == d[0] and np.all(np.diff(w) < 0)
    assert np.flatnonzero(gaps).tolist() == [9]


def test_two_gap_steps_with_a_trace_between_stay_two_gaps():
    steps = np.full(30, 0.02)
    steps[10], steps[11] = 0.6, 0.25
    d = np.concatenate([[0.0], np.cumsum(steps)])
    w, gaps = wheel_with_carries(d, 50.0)
    assert np.flatnonzero(gaps).tolist() == [10, 11]
    assert np.diff(w)[[10, 11]] == pytest.approx([0.6, 0.25])


@pytest.mark.parametrize("tpm", [0.0, -1.0, float("nan"), float("inf")])
def test_no_wheel_without_a_usable_traces_per_metre(tpm):
    assert wheel_with_carries(_spun_and_carried(), tpm) is None


def test_no_wheel_for_a_distance_too_short_or_not_finite():
    assert wheel_with_carries(np.array([1.0]), 50.0) is None
    assert wheel_with_carries(np.array([0.0, np.nan, 1.0]), 50.0) is None


def test_the_wheel_axis_keeps_every_true_gap_step_even_one_under_ten_wheel_steps():
    # A run of gap steps at true distance (0.6 then 0.1 m, the GPS's usual step 0.005 m): the
    # 0.1 m step is a gap there (> 10 x 0.005 and in a run of >= 0.5 m) but is under ten wheel
    # steps (0.2 m at 50/m), so gap_steps on the wheel array would drop it. The axis takes
    # the true flags instead, so the lone trace between the two keeps only its own width.
    steps = np.full(40, 0.005)
    steps[20], steps[21] = 0.6, 0.1
    d = np.concatenate([[0.0], np.cumsum(steps)])
    assert np.flatnonzero(gap_steps(d)).tolist() == [20, 21]
    w, gaps = wheel_with_carries(d, 50.0)
    assert np.flatnonzero(gap_steps(w)).tolist() == [20]  # what re-deriving would give
    ax = TraceAxis.from_distance(w, gaps=gaps)
    lo, hi = ax.drawn()
    assert hi[21] - lo[21] == pytest.approx(0.02)  # one wheel step: a gap on both sides
    assert hi[22] - lo[22] == pytest.approx(0.02)


def test_gap_flags_of_the_wrong_length_are_refused():
    with pytest.raises(ValueError):
        TraceAxis.from_distance(np.arange(10) * 0.1, gaps=np.zeros(3, dtype=bool))
