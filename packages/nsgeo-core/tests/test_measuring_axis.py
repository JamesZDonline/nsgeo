"""The measuring axis: a line's metres along for fits, the tracer and migration (#262, spec §4.1).

A GPS line is measured by the wheel (1 / traces per metre a trace), with each carry kept at
its GPS length and flagged as a break.
"""

from __future__ import annotations

import numpy as np
import pytest
from nsgeo.geometry import GridPlacement, MeasuringAxis, TrackPlacement, gap_steps, squeezed
from nsgeo.geometry.track import TrackFix
from nsgeo.model import Line

from tests.synthetic import write_dzt

N = 400
TPM = 60.0
STEP = 1.0 / TPM
CARRY_AT = 300  # the carry is the step from trace 300 to 301


def _line(tmp_path, placement, traces_per_metre=TPM, n_traces=N):
    p = tmp_path / "L0.DZT"
    write_dzt(p, np.zeros((64, n_traces), dtype=np.int32), traces_per_metre=traces_per_metre)
    return Line.open(p, placement)


def _gps(carry_from=290, **kw):
    """On the x axis at 60 traces/m. Over traces 100-260 the GPS covers 0.2 of the wheel's
    distance (it lags: a squeeze); anchors `carry_from` and 301 are 1.2 m apart, a carry: traces
    between them sit by the wheel and the step 300 -> 301 is the rest of the 1.2 m."""
    x100 = 100 * STEP
    x260 = x100 + 0.2 * 160 * STEP
    x_from = x260 + (carry_from - 260) * STEP
    x301 = x_from + 1.2
    anchors = ((0, 0.0), (100, x100), (260, x260), (carry_from, x_from), (301, x301))
    anchors += ((N - 1, x301 + (N - 1 - 301) * STEP),)
    fixes = tuple(TrackFix(trace=t, x=x, y=0.0, lat=45.2, lon=10.5, quality=4) for t, x in anchors)
    return TrackPlacement(fixes=fixes, crs="LOCAL", **kw)


class _Falling(TrackPlacement):
    """A GPS line whose distance falls along the trace numbers."""

    def distance_along(self, n_traces, header):
        return 50.0 - super().distance_along(n_traces, header)


def test_the_fixture_lags_and_has_one_carry(tmp_path):
    d = _line(tmp_path, _gps()).distance_along()
    assert np.diff(d)[180] == pytest.approx(0.2 * STEP)
    assert squeezed(d) == [(100, 260)]
    assert np.flatnonzero(gap_steps(d)).tolist() == [CARRY_AT]


def test_a_gps_line_on_true_distance_is_measured_by_the_wheel_with_carries(tmp_path):
    line = _line(tmp_path, _gps())
    d = line.distance_along()
    axis = line.measuring_axis()
    assert isinstance(axis, MeasuringAxis)
    steps = np.diff(axis.metres)
    expected = np.full(N - 1, STEP)
    expected[CARRY_AT] = np.diff(d)[CARRY_AT]
    np.testing.assert_allclose(steps, expected, rtol=0, atol=1e-9)
    assert steps[CARRY_AT] > 1.0
    assert axis.metres[0] == d[0]
    assert np.flatnonzero(axis.carries).tolist() == [CARRY_AT]
    assert axis.by_gps is False


def test_an_even_gps_line_is_measured_by_the_plain_wheel(tmp_path):
    line = _line(tmp_path, _gps(even=True, travel_shift=0.25))
    d = line.distance_along()
    axis = line.measuring_axis()
    np.testing.assert_allclose(np.diff(axis.metres), STEP, rtol=0, atol=1e-9)
    assert axis.carries.shape == (N - 1,)
    assert not axis.carries.any()
    assert axis.metres[0] == d[0] == 0.25
    assert axis.by_gps is False


@pytest.mark.parametrize("even", [False, True])
def test_a_reversed_gps_line_runs_the_same_way(tmp_path, even):
    forwards = _line(tmp_path, _gps(even=even)).measuring_axis()
    line = _line(tmp_path, _Falling(fixes=_gps().fixes, crs="LOCAL", even=even))
    d = line.distance_along()
    assert d[-1] < d[0]
    axis = line.measuring_axis()
    assert axis.metres[0] == d[0]
    assert np.all(np.diff(axis.metres) < 0)
    np.testing.assert_allclose(
        np.abs(np.diff(axis.metres)), np.diff(forwards.metres), rtol=0, atol=1e-9
    )
    assert axis.carries.tolist() == forwards.carries.tolist()


def test_a_gps_line_with_no_traces_per_metre_is_measured_by_its_gps(tmp_path):
    # With no wheel nothing is placed by it, so the carry is one GPS step: anchors 300, 301.
    line = _line(tmp_path, _gps(carry_from=300), traces_per_metre=0.0)
    d = line.distance_along()
    axis = line.measuring_axis()
    np.testing.assert_array_equal(axis.metres, d)
    assert axis.by_gps is True
    assert axis.carries.tolist() == gap_steps(d).tolist()
    assert axis.carries.any()


@pytest.mark.parametrize("even", [False, True])
def test_a_one_trace_gps_line_with_a_wheel_is_not_measured_by_its_gps(tmp_path, even):
    line = _line(tmp_path, _gps(even=even), n_traces=1)
    axis = line.measuring_axis()
    np.testing.assert_array_equal(axis.metres, line.distance_along())
    assert axis.carries.shape == (0,)
    assert axis.by_gps is False


def test_a_tape_line_is_measured_as_before(tmp_path):
    line = _line(tmp_path, GridPlacement(grid_id="G1", axis="y", offset=0.0, start_along=2.0))
    axis = line.measuring_axis()
    np.testing.assert_array_equal(axis.metres, line.distance_along())
    assert axis.carries.shape == (N - 1,)
    assert not axis.carries.any()
    assert axis.by_gps is False


def test_a_tape_line_with_no_wheel_raises_as_distance_along_does(tmp_path):
    line = _line(
        tmp_path,
        GridPlacement(grid_id="G1", axis="y", offset=0.0, start_along=0.0),
        traces_per_metre=0.0,
    )
    with pytest.raises(ValueError, match="traces_per_metre"):
        line.distance_along()
    with pytest.raises(ValueError, match="traces_per_metre"):
        line.measuring_axis()


def test_crosses_carry(tmp_path):
    axis = _line(tmp_path, _gps()).measuring_axis()
    assert axis.crosses_carry(290, 310) is True
    assert axis.crosses_carry(310, 290) is True
    assert axis.crosses_carry(301, 320) is False
    assert axis.crosses_carry(280, 300) is False


def test_crosses_carry_clamps_to_the_line():
    carries = np.zeros(9, dtype=bool)
    carries[[0, 8]] = True
    axis = MeasuringAxis(metres=np.arange(10.0), carries=carries)
    assert axis.crosses_carry(-5, 0) is False
    assert axis.crosses_carry(-5, 1) is True
    assert axis.crosses_carry(9, 40) is False
    assert axis.crosses_carry(8, 40) is True
    assert axis.crosses_carry(3, 3) is False


def test_a_rejected_carry_is_no_break(tmp_path):
    fixes = tuple(
        TrackFix(trace=t, x=x, y=0.0, lat=45.2, lon=10.5, quality=4)
        for t, x in ((0, 0.0), (20, 0.34), (28, 2.44), (48, 2.78))
    )
    placement = TrackPlacement(fixes=fixes, crs="LOCAL")
    line = _line(tmp_path, placement, n_traces=49)
    assert line.measuring_axis().carries[27]
    rejected = TrackPlacement(fixes=fixes, crs="LOCAL", not_carries=((20, 28),))
    axis = _line(tmp_path, rejected, n_traces=49).measuring_axis()
    assert not axis.carries.any()
    np.testing.assert_allclose(np.diff(axis.metres), STEP, rtol=0, atol=1e-9)
