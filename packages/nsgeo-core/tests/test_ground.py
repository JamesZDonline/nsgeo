"""Working the ground out: sampling a raster, filling, smoothing and slope
(M20, #216). All ground here is synthetic."""

from __future__ import annotations

import time

import numpy as np
from nsgeo.ground import (
    GPS_REACH_M,
    RASTER_REACH_M,
    bilinear,
    nearest_within,
    smooth_ground,
)


def _plane(cols, rows):
    return 100.0 + 0.3 * cols - 0.2 * rows


def _cells(nrows=6, ncols=8):
    rows, cols = np.mgrid[0:nrows, 0:ncols].astype(float)
    return _plane(cols, rows)


def test_bilinear_is_exact_on_a_plane_and_at_cell_centers():
    cells = _cells()
    cols, rows = np.array([0.0, 2.0, 7.0, 3.25, 6.9]), np.array([0.0, 4.0, 5.0, 1.75, 0.5])
    np.testing.assert_allclose(bilinear(cells, cols, rows), _plane(cols, rows), atol=1e-9)


def test_bilinear_needs_the_points_own_cell():
    cells = _cells()
    cells[2, 3] = np.nan
    own = bilinear(cells, np.array([3.2]), np.array([2.1]))
    assert np.isnan(own[0])

    col, row = 2.25, 2.25  # own cell (2, 2); (3, 2) is the hole
    weights = {(2, 2): 0.75 * 0.75, (2, 3): 0.75 * 0.25, (3, 3): 0.25 * 0.25}
    expected = sum(w * _plane(c, r) for (c, r), w in weights.items()) / sum(weights.values())
    np.testing.assert_allclose(bilinear(cells, np.array([col]), np.array([row])), [expected])

    outside_cols = np.array([-0.6, 7.6, 1.0, 1.0, np.nan])
    outside_rows = np.array([1.0, 1.0, -0.6, 5.6, 1.0])
    assert np.isnan(bilinear(cells, outside_cols, outside_rows)).all()
    # Within half a cell of the edge the point still has its own cell.
    np.testing.assert_allclose(
        bilinear(cells, np.array([-0.4]), np.array([1.0])), [_plane(0.0, 1.0)]
    )


def test_nearest_within_honors_the_limit():
    sources = np.array([[1.0, 0.0], [3.0, 0.0]])
    values = np.array([10.0, 30.0])
    points = np.array([[0.0, 0.0], [1.9, 0.0], [2.1, 0.0], [5.0, 0.0], [5.001, 0.0], [-1.1, 0.0]])
    np.testing.assert_allclose(
        nearest_within(points, sources, values, 2.0), [10.0, 10.0, 30.0, 30.0, np.nan, np.nan]
    )
    assert np.isnan(nearest_within(points, np.zeros((0, 2)), np.zeros(0), 2.0)).all()


def test_nearest_within_is_quick_on_a_whole_grid():
    x, y = np.meshgrid(np.arange(40) * 0.5, np.arange(1500) * 0.01, indexing="ij")
    points = np.column_stack([x.ravel(), y.ravel()])
    values = points[:, 0] + points[:, 1]
    start = time.perf_counter()
    found = nearest_within(points, points, values, 2.0)
    assert time.perf_counter() - start < 5.0
    np.testing.assert_array_equal(found, values)


def test_smoothing_keeps_a_steady_slope():
    # 1 m cells of a plane rising 7.7 % eastward, sampled along a slanted line.
    rows, cols = np.mgrid[0:20, 0:20].astype(float)
    cells = 166.0 + 0.077 * cols
    distance = np.linspace(0.0, 15.5, 862)
    col, row = 2.0 + 0.8 * distance, 2.0 + 0.6 * distance
    sampled = bilinear(cells, col, row)
    smoothed = smooth_ground(distance, sampled, RASTER_REACH_M)
    np.testing.assert_allclose(smoothed, 166.0 + 0.077 * col, rtol=0, atol=0.001)


def test_smoothing_halves_gps_noise():
    rng = np.random.default_rng(1)
    distance = np.linspace(0.0, 15.5, 862)
    fixes = np.arange(0.0, 16.2, 0.6)
    truth = 0.08 * distance
    for noise, limit in ((0.02, 0.012), (0.01, 0.007)):
        errors = []
        for _ in range(150):
            heights = 0.08 * fixes + rng.normal(0.0, noise, fixes.size)
            ground = np.interp(distance, fixes, heights)
            errors.append(smooth_ground(distance, ground, GPS_REACH_M) - truth)
        assert np.std(errors) <= limit, noise


def test_a_sudden_break_is_rounded_within_the_limits():
    distance = np.linspace(0.0, 15.5, 862)
    ground = np.where(distance < 7.0, 0.0, 0.1 * (distance - 7.0))
    for reach, limit in ((RASTER_REACH_M, 0.020), (GPS_REACH_M, 0.035)):
        smoothed = smooth_ground(distance, ground, reach)
        assert np.max(np.abs(smoothed - ground)) <= limit, reach


def test_smoothing_steps_over_gaps_and_standing_still():
    distance = np.linspace(0.0, 10.0, 501)
    ground = 0.05 * distance
    ground[100:300] = np.nan  # wider than the reach
    smoothed = smooth_ground(distance, ground, RASTER_REACH_M)
    np.testing.assert_array_equal(np.isnan(smoothed), np.isnan(ground))
    np.testing.assert_allclose(smoothed[300:], ground[300:], atol=1e-9)

    still = smooth_ground(np.full(50, 3.0), np.arange(50.0), RASTER_REACH_M)
    np.testing.assert_allclose(still, 24.5)

    assert np.isnan(smooth_ground(distance, np.full(501, np.nan), RASTER_REACH_M)).all()
    assert smooth_ground(np.zeros(0), np.zeros(0), RASTER_REACH_M).shape == (0,)
