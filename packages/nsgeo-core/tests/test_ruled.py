"""A line's place on its grid's ruler (M17c Plan B, spec §4.1-4.2)."""

from __future__ import annotations

import dataclasses
import math

import numpy as np
import pytest
from nsgeo.geometry import (
    Grid,
    GridPlacement,
    RuledLine,
    TrackPlacement,
    gap_steps,
    grid_run,
    monotonic_along,
    usual_step,
    wheel_on_ruler,
    wheel_with_carries,
)
from nsgeo.geometry.track import TrackFix
from nsgeo.model import Line

from tests.synthetic import write_dzt

N = 400
TPM = 60.0
STEP = 1.0 / TPM
GRID = Grid("g1", (0.0, 0.0), 0.0, 10.0, 30.0, "LOCAL", 0.5)


def test_monotonic_along_keeps_a_rising_projection():
    a = np.array([0, 0.1, 0.2, 0.3])
    np.testing.assert_array_equal(monotonic_along(a, 1), a)


def test_a_backward_step_is_spread_between_its_neighbours():
    a = np.array([0, 0.1, 0.2, 0.15, 0.12, 0.3, 0.4])
    out = monotonic_along(a, 1)
    expected = a.copy()
    expected[3:5] = 0.2 + (0.3 - 0.2) * np.array([1, 2]) / 3
    np.testing.assert_allclose(out, expected, rtol=0, atol=1e-12)


def test_a_flat_stretch_counts_as_behind():
    out = monotonic_along(np.array([0, 0.1, 0.1, 0.1, 0.4]), 1)
    np.testing.assert_allclose(out, [0, 0.1, 0.2, 0.3, 0.4], rtol=0, atol=1e-12)


def test_a_backward_step_at_the_end_runs_on_at_the_usual_step():
    a = np.array([0, 0.1, 0.2, 0.3, 0.25, 0.22])
    u = usual_step(a)
    out = monotonic_along(a, 1)
    np.testing.assert_allclose(out[:4], a[:4])
    np.testing.assert_allclose(out[4:], 0.3 + u * np.array([1, 2]), rtol=0, atol=1e-12)


def test_a_reversed_line_falls():
    a = np.array([0, 0.1, 0.2, 0.15, 0.12, 0.3, 0.4])
    np.testing.assert_allclose(monotonic_along(-a, -1), -monotonic_along(a, 1), atol=1e-12)


def test_a_line_with_no_step_comes_back_unchanged():
    a = np.full(5, 2.0)
    np.testing.assert_array_equal(monotonic_along(a, 1), a)


def _track(deg_from_y, length=10.0, x0=2.0, y0=5.0, n=50, reverse=False):
    t = np.linspace(0.0, length, n)
    rad = math.radians(deg_from_y)
    out = np.column_stack([x0 + t * math.sin(rad), y0 + t * math.cos(rad)])
    return out[::-1] if reverse else out


def test_grid_run():
    up = grid_run(_track(0))
    assert (up.axis, up.direction) == ("y", 1)
    assert up.offset == pytest.approx(2.0)
    down = grid_run(_track(0, reverse=True))
    assert (down.axis, down.direction) == ("y", -1)
    assert grid_run(_track(20)).axis == "y"  # exactly at ALONG_DEG counts
    assert grid_run(_track(30)).axis is None
    short = grid_run(_track(0, length=0.5))
    assert (short.axis, short.direction) == (None, 1)
    along_x = grid_run(np.column_stack([np.linspace(1, 9, 40), np.full(40, 7.0)]))
    assert (along_x.axis, along_x.direction) == ("x", 1)
    assert along_x.offset == pytest.approx(7.0)


def _line(tmp_path, placement, name="L0.DZT", n_traces=N):
    p = tmp_path / name
    write_dzt(p, np.zeros((64, n_traces), dtype=np.int32), traces_per_metre=TPM)
    return Line.open(p, placement)


def _gps(sign=-1, deg=0.0, carry=True, **kw):
    """A GPS line walked along -Y (sign -1) or +Y of GRID, one carry after trace 300."""
    dist = np.arange(N) * STEP
    if carry:
        dist = dist + np.where(np.arange(N) > 300, 1.2, 0.0)
    rad = math.radians(deg)
    x = 2.0 + dist * math.sin(rad)
    y = (28.0 if sign < 0 else 2.0) + sign * dist * math.cos(rad)
    anchors = [0, 100, 200, 300, 301, N - 1]
    fixes = tuple(
        TrackFix(trace=t, x=float(x[t]), y=float(y[t]), lat=45.2, lon=10.5, quality=4)
        for t in anchors
    )
    return TrackPlacement(fixes=fixes, crs="LOCAL", grid_id="g1", **kw)


def test_a_gps_line_on_a_grid_is_ruled(tmp_path):
    line = _line(tmp_path, _gps())
    ruled = line.ruled(GRID)
    assert isinstance(ruled, RuledLine)
    assert (ruled.axis, ruled.direction) == ("y", -1)
    assert ruled.offset == pytest.approx(2.0)
    assert np.all(np.diff(ruled.distance) <= 0)
    np.testing.assert_array_equal(ruled.carries, gap_steps(line.distance_along()))
    assert ruled.carries.sum() == 1
    first_local_y = GRID.to_local(line.trace_coords({"g1": GRID}))[0, 1]
    assert ruled.distance[0] == pytest.approx(first_local_y, abs=1e-9)
    assert ruled.distance.shape == (N,)


def test_an_even_gps_line_is_ruled_at_equal_steps(tmp_path):
    true = _line(tmp_path, _gps()).ruled(GRID)
    even = _line(tmp_path, _gps(even=True)).ruled(GRID)
    assert even is not None and true is not None
    steps = np.diff(even.distance)
    np.testing.assert_allclose(steps, steps[0], rtol=0, atol=1e-9)
    assert not even.carries.any()
    assert even.distance[0] == pytest.approx(true.distance[0])
    assert even.distance[-1] == pytest.approx(true.distance[-1])


def test_a_gps_line_at_an_angle_or_off_its_grid_is_not_ruled(tmp_path):
    assert _line(tmp_path, _gps(deg=30.0)).ruled(GRID) is None
    line = _line(tmp_path, _gps())
    other = dataclasses.replace(GRID, id="g2")
    assert line.ruled(other) is None
    assert line.ruled(None) is None


def test_a_gps_line_at_the_edge_of_the_angle_is_ruled(tmp_path):
    assert _line(tmp_path, _gps(deg=20.0)).ruled(GRID) is not None


def test_a_tape_line_is_ruled_as_placed(tmp_path):
    placement = GridPlacement("g1", "y", 3.0, start_along=20.0, direction=-1, travel_shift=0.1)
    line = _line(tmp_path, placement)
    ruled = line.ruled(None)
    assert ruled is not None
    assert (ruled.axis, ruled.direction, ruled.offset) == ("y", -1, 3.0)
    np.testing.assert_array_equal(ruled.distance, line.distance_along())
    assert not ruled.carries.any() and ruled.carries.shape == (N - 1,)


def test_wheel_on_ruler_starts_at_the_ruled_start_and_runs_its_way():
    walked = np.arange(100) * 0.02
    walked[50:] += 1.0  # a carry
    ruled = 12.0 - np.arange(100) * 0.02
    out = wheel_on_ruler(walked, ruled, TPM)
    wheel = wheel_with_carries(walked, TPM)
    assert out is not None and wheel is not None
    positions, flags = out
    assert positions[0] == ruled[0]
    assert np.all(np.diff(positions) < 0)
    np.testing.assert_allclose(np.abs(np.diff(positions)), np.abs(np.diff(wheel[0])))
    np.testing.assert_array_equal(flags, wheel[1])


def test_wheel_on_ruler_is_none_where_the_wheel_is():
    assert wheel_on_ruler(np.arange(5.0), np.arange(5.0), 0.0) is None


def test_a_destagger_moves_the_ruled_distance(tmp_path):
    base = _line(tmp_path, _gps(sign=1, carry=False)).ruled(GRID)
    moved = _line(tmp_path, _gps(sign=1, carry=False, travel_shift=0.3)).ruled(GRID)
    assert base is not None and moved is not None
    rise = (moved.distance - base.distance)[10:-10]
    np.testing.assert_allclose(rise, 0.3, rtol=0, atol=1e-6)


def test_a_rejected_carry_is_no_carry_on_the_ruler(tmp_path):
    plain = _line(tmp_path, _gps())
    np.testing.assert_array_equal(plain.ruled(GRID).carries, gap_steps(plain.distance_along()))
    assert plain.ruled(GRID).carries.any()
    line = _line(tmp_path, _gps(not_carries=((300, 301),)))
    assert line.placement.rejected_windows() == ((300, 301),)
    assert not line.ruled(GRID).carries.any()
