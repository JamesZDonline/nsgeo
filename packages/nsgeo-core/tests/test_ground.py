"""Working the ground out: sampling a raster, filling, smoothing and slope
(M20, #216). All ground here is synthetic."""

from __future__ import annotations

import dataclasses
import time

import numpy as np
import pytest
from nsgeo.elevation import GPS, ElevationSetting
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.geometry.track import TrackFix, TrackPlacement
from nsgeo.ground import (
    GPS_REACH_M,
    RASTER_REACH_M,
    bilinear,
    gps_problem,
    nearest_within,
    read_grounds,
    smooth_ground,
)
from nsgeo.io.dzt import read_header
from nsgeo.model.survey import Line

from tests.synthetic import write_dzt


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


GRID = Grid(
    id="G1",
    origin=(500.0, 700.0),
    azimuth=0.0,
    size_x=10.0,
    size_y=20.0,
    crs="EPSG:32616",
    default_spacing=0.5,
)
FRAMES = {"G1": GRID}
GPS_SETTING = ElevationSetting(on=True, source=GPS)
N = 161  # 16 m at 10 traces per meter


@pytest.fixture
def make(tmp_path):
    """A line of `N` traces running north, `x` meters east of the grid's origin."""

    def header(traces_per_metre):
        path = tmp_path / f"h{traces_per_metre}.DZT"
        write_dzt(path, np.zeros((64, 4), dtype=np.int32), traces_per_metre=traces_per_metre)
        return read_header(path)

    def line(placement, traces_per_metre=10.0):
        h = header(traces_per_metre)
        return Line(tmp_path / "L.DZT", h, placement, N)

    return line


def _tape_placement(x):
    return GridPlacement("G1", "y", x)


def _fix(x, trace, alt, quality=4):
    m = trace / 10.0
    return TrackFix(
        trace=trace,
        x=500.0 + x,
        y=700.0 + m,
        lat=45.0,
        lon=10.0,
        alt_m=alt,
        geoid_m=-30.0,
        quality=quality,
    )


def _walked_placement(x=0.0, traces=range(0, N, 5), base=200.0, **change):
    fixes = tuple(_fix(x, t, base + 0.08 * t / 10.0) for t in traces)
    return TrackPlacement(fixes, "EPSG:32616", "G1", **change)


METERS = np.arange(N) / 10.0


def test_raster_heights_are_converted_to_meters(make):
    asked = []

    def raster(points, crs, fill_m):
        asked.append((points.shape, crs, fill_m))
        return np.full(len(points), 100.0), np.zeros(len(points), dtype=bool)

    setting = ElevationSetting(on=True, unit="us-ft", fill_m=1.5)
    for antenna in (0.0, 1.5):
        reads = read_grounds(
            {"a": make(_tape_placement(0.0))},
            FRAMES,
            dataclasses.replace(setting, antenna_m=antenna),
            raster,
        )
        np.testing.assert_allclose(reads["a"].values, 100.0 * 1200 / 3937)
        assert reads["a"].covered and not reads["a"].filled.any()
    assert asked[0] == ((N, 2), "EPSG:32616", 1.5)


def test_a_line_partly_off_the_raster(make):
    def raster(points, crs, fill_m):
        values = np.full(len(points), 100.0)
        values[:6] = np.nan
        filled = np.zeros(len(points), dtype=bool)
        filled[6:9] = True
        return values, filled

    setting = ElevationSetting(on=True)
    read = read_grounds({"a": make(_tape_placement(0.0))}, FRAMES, setting, raster)["a"]
    assert np.flatnonzero(np.isnan(read.values)).tolist() == [0, 1, 2, 3, 4, 5]
    assert np.flatnonzero(read.filled).tolist() == [6, 7, 8]


def test_a_raster_setting_needs_a_reader(make):
    with pytest.raises(ValueError, match="raster"):
        read_grounds({"a": make(_tape_placement(0.0))}, FRAMES, ElevationSetting(on=True))


def test_a_line_with_no_distance_axis_gets_no_ground(make):
    def raster(points, crs, fill_m):
        return np.full(len(points), 100.0), np.zeros(len(points), dtype=bool)

    line = make(_tape_placement(0.0), traces_per_metre=0.0)
    for setting, reader in ((ElevationSetting(on=True), raster), (GPS_SETTING, None)):
        read = read_grounds({"a": line}, FRAMES, setting, reader)["a"]
        assert np.isnan(read.values).all() and read.values.shape == (N,)
        assert not read.covered and not read.filled.any()


def _gps_read(lines, **change):
    setting = dataclasses.replace(GPS_SETTING, **change)
    return read_grounds(lines, FRAMES, setting)


def test_gps_ground_is_altitude_minus_the_antenna(make):
    read = _gps_read({"a": make(_walked_placement())}, antenna_m=1.5)["a"]
    np.testing.assert_allclose(read.values, 198.5 + 0.08 * METERS, rtol=0, atol=0.001)
    assert not read.filled.any()


def test_gps_ground_belongs_to_the_place(make):
    line = make(_walked_placement(travel_shift=0.5))
    read = _gps_read({"a": line})["a"]
    own = METERS + 0.5 <= 16.0
    np.testing.assert_allclose(
        read.values[own], 200.0 + 0.08 * (METERS[own] + 0.5), rtol=0, atol=0.001
    )
    # Past the last altitude a trace takes the nearest ground.
    assert read.filled[~own].all() and not read.filled[own].any()


def test_only_rtk_altitudes_are_used(make):
    placement = _walked_placement()
    plain = _gps_read({"a": make(placement)})["a"].values
    odd = (
        _fix(0.0, 52, 200.0 + 0.08 * 5.2 + 3.0, quality=5),
        _fix(0.0, 82, None),
    )
    fixes = tuple(sorted(placement.fixes + odd, key=lambda f: f.trace))
    read = _gps_read({"a": make(dataclasses.replace(placement, fixes=fixes))})["a"]
    np.testing.assert_allclose(read.values, plain, rtol=0, atol=1e-6)


DROPOUT = (*range(0, 41, 5), *range(120, N, 5))  # no RTK between 4 m and 12 m


def test_a_long_dropout_is_not_bridged(make):
    read = _gps_read({"a": make(_walked_placement(traces=DROPOUT))})["a"]
    assert np.flatnonzero(np.isnan(read.values)).tolist() == list(range(61, 100))
    assert not read.filled.any()


def test_a_neighbor_lines_ground_fills_a_dropout(make):
    lines = {
        "a": make(_walked_placement(traces=DROPOUT)),
        "b": make(_walked_placement(x=0.5, base=210.0)),
    }
    read = _gps_read(lines)["a"]
    np.testing.assert_allclose(
        read.values[61:100], 210.0 + 0.08 * METERS[61:100], rtol=0, atol=0.001
    )
    assert np.flatnonzero(read.filled).tolist() == list(range(61, 100))


def test_a_tape_line_takes_the_nearest_gps_ground(make):
    lines = {
        "gps": make(_walked_placement()),
        "near": make(_tape_placement(0.5)),
        "far": make(_tape_placement(3.0)),
    }
    reads = _gps_read(lines)
    np.testing.assert_allclose(reads["near"].values, 200.0 + 0.08 * METERS, rtol=0, atol=0.005)
    assert reads["near"].filled.all()
    assert not reads["far"].covered and not reads["far"].filled.any()


def test_gps_problem_says_why(make):
    tape = make(_tape_placement(0.0))
    assert gps_problem([]) == "no GPS lines on this grid"
    assert gps_problem([tape]) == "no GPS lines on this grid"
    placement = _walked_placement()
    one = (placement.fixes[0],) + tuple(
        dataclasses.replace(f, alt_m=None) for f in placement.fixes[1:]
    )
    poor = make(dataclasses.replace(placement, fixes=one))
    assert gps_problem([tape, poor]) == "no line has two or more RTK-fixed altitudes"
    assert gps_problem([tape, poor, make(placement)]) == ""
