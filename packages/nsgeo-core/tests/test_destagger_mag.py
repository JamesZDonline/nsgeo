"""Measure on magnetometer traverses (M19b Plan B): one comparison path with GPR.

Synthetic data: a zigzag of traverses over a field of blobs, each traverse recording the
field a known stagger away from where it is placed. Real files are in
`test_destagger_mag_real_files.py`.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from nsgeo.destagger import (
    MAG_TUNING,
    LineStatus,
    MagLine,
    MeasureStopped,
    measure_destagger,
    measure_mag,
    traverse_lines,
)
from nsgeo.destagger.measure import NO_NEIGHBOUR, ONE_WAY, TOO_SHORT
from nsgeo.destagger.profiles import STEP_M, line_profiles
from nsgeo.geometry import RuledLine
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.mag import MagFile, MagSetup

from tests.mag_data import write_grad601

CRS = "EPSG:32616"

_rng = np.random.default_rng(0)
_CENTRES = _rng.uniform([0.0, 0.0], [20.0, 12.0], (40, 2))
_SIGMA = _rng.uniform(0.3, 0.8, 40)
_AMPLITUDE = _rng.uniform(5.0, 30.0, 40) * _rng.choice([-1.0, 1.0], 40)


def field(along: np.ndarray, offset: float) -> np.ndarray:
    """40 Gaussian blobs over 20 m along by 12 m across: amplitudes of 5 to 30 nT either
    sign, sigma 0.3 to 0.8 m, background 0."""
    d2 = (np.asarray(along)[:, None] - _CENTRES[:, 0]) ** 2 + (offset - _CENTRES[:, 1]) ** 2
    return (_AMPLITUDE * np.exp(-d2 / (2 * _SIGMA**2))).sum(axis=1)


def zigzag(stagger, rows=24, length=20.0, per_metre=8.0, directions=None, moved=None, gaps=None):
    """MagLines keyed 'traverse N': traverse r at offset 0.25 + 0.5 r, axis y, walked +1 for
    even r and -1 for odd r (or `directions`). Reading j sits at its placed metre
    p_j = placement.along(n, per_metre) with travel_shift 0, and records field(p_j + d *
    (stagger + moved.get(r, 0)), offset). So Measure should find `stagger`, and a moved
    traverse its own `stagger + moved[r]`. `gaps` maps r to a slice of readings set to NaN."""
    moved = moved or {}
    gaps = gaps or {}
    n = int(round(length * per_metre))
    out = []
    for r in range(rows):
        d = directions[r] if directions is not None else (1 if r % 2 == 0 else -1)
        offset = 0.25 + 0.5 * r
        start = 0.5 / per_metre if d > 0 else length - 0.5 / per_metre
        placement = GridPlacement("M", "y", offset, start_along=start, direction=d)
        p = placement.along(n, per_metre)
        readings = field(p + d * (stagger + moved.get(r, 0.0)), offset)
        if r in gaps:
            readings[gaps[r]] = np.nan
        ruled = RuledLine("y", d, offset, p, np.zeros(n - 1, dtype=bool))
        out.append(MagLine(f"traverse {r + 1}", readings, ruled))
    return out


@pytest.mark.parametrize("stagger", [-0.25, 0.0, 0.2])
def test_a_zigzag_grid_gives_its_stagger(stagger):
    result = measure_mag(zigzag(stagger))
    (axis,) = result.axes.values()
    assert axis.destagger == pytest.approx(stagger, abs=0.02)
    assert axis.lines_used == 24


def test_a_one_way_grid_has_no_stagger_to_measure():
    result = measure_mag(zigzag(-0.25, directions=[1] * 24))
    (axis,) = result.axes.values()
    assert axis.destagger is None and axis.reason == ONE_WAY
    assert all(r.reason == NO_NEIGHBOUR for r in result.lines.values())


def test_a_gap_splits_a_traverse_and_nothing_reads_across_it():
    lines = zigzag(-0.25, gaps={6: slice(70, 86)})  # 2 m missing mid-traverse, walked +1
    six = lines[6]
    assert six.along().size == 160 - 16 and int(six.breaks().sum()) == 1
    axis_m = np.arange(0.0, 20.0, STEP_M)
    _, valid = line_profiles(
        six.columns(), six.along(), axis_m, np.ones(1), np.arange(1), six.breaks(), MAG_TUNING
    )
    lo, hi = six.ruled.distance[69], six.ruled.distance[86]
    trim = MAG_TUNING.end_trim_m
    assert not valid[(axis_m > lo - trim) & (axis_m < hi + trim)].any()
    assert valid[axis_m < lo - trim].any() and valid[axis_m > hi + trim].any()
    result = measure_mag(lines)
    assert result.lines[six.key].status is not LineStatus.NOT_MEASURED
    assert next(iter(result.axes.values())).destagger == pytest.approx(-0.25, abs=0.02)


def test_a_traverse_with_no_readings_is_too_short():
    lines = zigzag(-0.25, gaps={3: slice(0, 160)})
    assert measure_mag(lines).lines[lines[3].key].reason == TOO_SHORT


def test_a_traverse_off_on_its_own_gets_its_own_value_per_the_tuning():
    lines = zigzag(-0.25, moved={11: 0.4})
    own = measure_mag(lines).lines[lines[11].key]
    assert own.status is LineStatus.OWN
    assert own.destagger == pytest.approx(0.15, abs=0.08)  # spike: 0.093
    strict = measure_mag(lines, tuning=replace(MAG_TUNING, min_own_m=1.0))
    assert strict.lines[lines[11].key].status is not LineStatus.OWN


def test_measure_mag_stops_when_asked():
    with pytest.raises(MeasureStopped):
        measure_mag(zigzag(-0.25), should_stop=lambda: True)


def test_the_two_inputs_are_never_mixed():
    with pytest.raises(TypeError):
        measure_mag([object()])
    with pytest.raises(TypeError):
        measure_destagger(zigzag(0.0)[:1])


def test_a_mag_line_must_match_its_ruler():
    with pytest.raises(ValueError, match="3 readings for 4 places"):
        MagLine("t", np.zeros(3), RuledLine("y", 1, 0.25, np.arange(4.0), np.zeros(3, bool)))


class Small:
    def __init__(self, mag: MagFile, grid: Grid) -> None:
        self.mag = mag
        self.grid = grid


@pytest.fixture
def small(tmp_path):
    """8 rows of 32 readings, row r holding 100 r + 0..31, on a 4 x 4 m mag grid."""
    values = 100.0 * np.arange(8)[:, None] + np.arange(32)[None, :]
    path = write_grad601(tmp_path / "small.dat", values)
    grid = Grid("M", (0.0, 0.0), 0.0, 4.0, 4.0, CRS, 0.25, instrument="mag")
    return Small(MagFile.open(path, "M", MagSetup()), grid)


def test_traverse_lines_read_each_row_in_walked_order(small):
    lines = traverse_lines(small.mag, small.grid)
    assert [ln.key for ln in lines] == [f"traverse {r + 1}" for r in range(8)]
    for t, ln in zip(small.mag.traverses(small.grid), lines):
        assert np.array_equal(ln.readings, t.walked(small.mag.readings()[t.row]))
        assert ln.ruled.direction == t.placement.direction
    assert any(t.reversed for t in small.mag.traverses(small.grid))


def test_traverse_lines_keep_the_scale_and_ignore_the_destagger(small):
    t = small.mag.traverses(small.grid)[2]
    typed = replace(t.placement, scale=1.1, travel_shift=0.4)
    (ln,) = traverse_lines(small.mag, small.grid, {"k": (2, typed)})
    assert np.allclose(ln.ruled.distance, replace(typed, travel_shift=0.0).along(32, 8.0))
    assert ln.ruled.distance.size == 32 and not ln.ruled.carries.any()
    assert ln.key == "k"
