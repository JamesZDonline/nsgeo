"""A grid's elevation setting, a line's stored ground, and the stamp that says
whether that ground still belongs to the line (M20, #216)."""

from __future__ import annotations

import dataclasses
import json
import math

import numpy as np
import pytest
from nsgeo.elevation import GPS, RASTER, ElevationSetting, Ground, ground_stamp
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.geometry.track import TrackFix, TrackPlacement
from nsgeo.model.survey import Line
from nsgeo.velocity import VelocityModel

from tests.synthetic import write_dzt

GRID = Grid(
    id="G1",
    origin=(500.0, 700.0),
    azimuth=0.0,
    size_x=10.0,
    size_y=10.0,
    crs="EPSG:32616",
    default_spacing=0.5,
)
SETTING = ElevationSetting(on=True, raster_name="DEM", raster_path="/dem/a.tif")


@pytest.mark.parametrize(
    "bad",
    [
        {"source": "survey"},
        {"unit": "yd"},
        {"fill_m": -0.1},
        {"fill_m": math.nan},
        {"fill_m": math.inf},
        {"antenna_m": math.nan},
        {"antenna_m": math.inf},
    ],
)
def test_a_setting_refuses_bad_values(bad):
    with pytest.raises(ValueError):
        ElevationSetting(**bad)


def test_the_read_key_follows_only_what_the_ground_depends_on():
    raster = dataclasses.replace(SETTING, source=RASTER)
    for change in ({"on": False}, {"datum": "NAVD88"}, {"raster_name": "b"}, {"antenna_m": 1.0}):
        assert dataclasses.replace(raster, **change).read_key() == raster.read_key(), change
    for change in ({"raster_path": "/dem/b.tif"}, {"unit": "ft"}, {"fill_m": 3.0}):
        assert dataclasses.replace(raster, **change).read_key() != raster.read_key(), change

    gps = dataclasses.replace(SETTING, source=GPS)
    for change in ({"antenna_m": 1.0}, {"fill_m": 3.0}):
        assert dataclasses.replace(gps, **change).read_key() != gps.read_key(), change
    for change in (
        {"on": False},
        {"raster_name": "b"},
        {"raster_path": "/dem/b.tif"},
        {"unit": "ft"},
        {"datum": "NAVD88"},
    ):
        assert dataclasses.replace(gps, **change).read_key() == gps.read_key(), change
    assert gps.read_key() != raster.read_key()


def _ground(values, filled=None) -> Ground:
    values = np.asarray(values, dtype=float)
    if filled is None:
        filled = np.zeros(values.size, dtype=bool)
    return Ground.build(values, filled, RASTER, "stamp")


def _entries(ground: Ground) -> int:
    return sum(len(run) for run in ground.runs)


def test_the_ground_is_rebuilt_within_a_millimetre():
    d = 0.018 * np.arange(862)
    values = 166 + 0.077 * d + 0.05 * np.sin(d / 1.7)
    ground = _ground(values)
    assert np.max(np.abs(ground.at_traces() - values)) <= 0.001
    assert _entries(ground) < 100


def test_a_gap_splits_the_runs_and_stays_a_gap():
    values = 100 + 0.01 * np.arange(40)
    values[10:15] = np.nan
    filled = np.zeros(40, dtype=bool)
    filled[[8, 9, 15, 30]] = True
    filled[12] = True  # a trace with no ground is not a filled one
    ground = _ground(values, filled)
    assert len(ground.runs) == 2
    assert np.flatnonzero(np.isnan(ground.at_traces())).tolist() == [10, 11, 12, 13, 14]
    assert ground.filled == ((8, 9), (15, 15), (30, 30))


def test_no_ground_at_all_is_an_empty_record():
    ground = _ground(np.full(7, np.nan))
    assert ground.runs == () and ground.filled == ()
    assert ground.n_traces == 7
    assert np.isnan(ground.at_traces()).all() and ground.at_traces().shape == (7,)


def test_a_run_of_one_trace():
    values = np.full(5, np.nan)
    values[2] = 12.34567
    ground = _ground(values)
    assert ground.runs == (((2, 12.3457),),)
    np.testing.assert_allclose(ground.at_traces()[2], 12.3457)


def test_what_is_in_memory_is_what_is_saved():
    d = 0.018 * np.arange(300)
    values = 166 + 0.077 * d + 0.05 * np.sin(d / 1.7)
    values[40:50] = np.nan
    filled = np.zeros(300, dtype=bool)
    filled[50:53] = True
    ground = _ground(values, filled)
    back = Ground.from_dict(json.loads(json.dumps(ground.to_dict())))
    assert back == ground
    assert back.at_traces().tobytes() == ground.at_traces().tobytes()


@pytest.fixture
def tape(tmp_path) -> Line:
    path = tmp_path / "L0.DZT"
    write_dzt(path, np.zeros((64, 40), dtype=np.int32))
    return Line.open(path, GridPlacement("G1", "y", 0.0, label="L0"))


def _fixes(alt=200.0):
    return tuple(
        TrackFix(trace=t, x=500.0 + t / 60.0, y=700.0, lat=45.0, lon=10.0, alt_m=alt + 0.01 * t)
        for t in (0, 20, 39)
    )


@pytest.fixture
def walked(tape) -> Line:
    return dataclasses.replace(tape, placement=TrackPlacement(_fixes(), "EPSG:32616", "G1"))


def _stamp(line, grid=GRID, setting=SETTING) -> str:
    return ground_stamp(line, {grid.id: grid}, setting)


def _placed(line: Line, **change) -> Line:
    return dataclasses.replace(line, placement=dataclasses.replace(line.placement, **change))


def test_the_stamp_follows_what_places_the_line(tape):
    base = _stamp(tape)
    assert base == _stamp(tape)
    for change in (
        {"offset": 0.5},
        {"start_along": 0.1},
        {"direction": -1},
        {"scale": 0.95},
        {"travel_shift": 0.2},
        {"axis": "x"},
    ):
        assert _stamp(_placed(tape, **change)) != base, change
    assert _stamp(tape, grid=dataclasses.replace(GRID, origin=(501.0, 700.0))) != base
    assert _stamp(tape, grid=dataclasses.replace(GRID, azimuth=1.0)) != base
    assert _stamp(_placed(tape, label="other")) == base
    velocity = dataclasses.replace(GRID, velocity=VelocityModel.constant(0.07))
    assert _stamp(tape, grid=velocity) == base
    assert _stamp(tape, grid=dataclasses.replace(GRID, size_x=20.0, size_y=30.0)) == base


def test_the_stamp_of_a_gps_line(walked):
    base = _stamp(walked)
    assert _stamp(_placed(walked, travel_shift=0.2)) != base
    assert _stamp(_placed(walked, even=True)) != base
    assert _stamp(_placed(walked, not_carries=((0, 20),))) != base
    assert _stamp(_placed(walked, fixes=_fixes(alt=201.0))) != base
    assert _stamp(walked, grid=dataclasses.replace(GRID, origin=(501.0, 700.0))) == base
    assert _stamp(walked, grid=dataclasses.replace(GRID, azimuth=1.0)) == base


def test_the_stamp_follows_the_settings_read_key(tape):
    base = _stamp(tape)
    assert _stamp(tape, setting=dataclasses.replace(SETTING, fill_m=3.0)) != base
    assert _stamp(tape, setting=dataclasses.replace(SETTING, on=False)) == base


def test_an_integer_offset_stamps_as_a_float(tape):
    assert _stamp(_placed(tape, offset=1)) == _stamp(_placed(tape, offset=1.0))


def test_a_grid_and_a_line_have_neither_by_default(tape):
    assert GRID.elevation is None
    assert tape.ground is None
