"""Measure on the six real Grad601 grids (M19b Plan B). The files are gitignored, so every
test skips on CI; a skipped test validated nothing.

These are the tests `MAG_TUNING` was tuned against (see `tuning.py`). The six grids are
60 traverses of 240 readings, measured here on a 30 x 30 m mag grid with the default
setup: axis y, 0.5 m apart, 8 readings per metre, two sensors, zigzag.

Injected moves are made on example1's traverse 54 (index 53), and on 54 and 55 together,
as GPR's are on one vetted line (`test_destagger_lines.py`). Real traverses sit off their
neighbours by up to about 0.3 m along part of their length, so a move is only visible
where both halves of a traverse match its neighbours clearly and agree: 54 and 55 do
(0.03 m and 0.00 m apart), and so do their neighbours' results. As on GPR (spec 10,
C14), a moved traverse's own value corrects everything that is off on it, so the target
for a move of m is (the grid value) + m - r0, with r0 its residual before the move, read
by the solver itself.
"""

from __future__ import annotations

from dataclasses import replace
from functools import cache

import numpy as np
import pytest
from nsgeo.destagger import LineStatus, MagLine, measure_mag, per_line, traverse_lines
from nsgeo.destagger.measure import UNCLEAR
from nsgeo.geometry.grid import Grid
from nsgeo.mag import MagFile, MagSetup

from tests.mag_data import neighbour_lag
from tests.real_data import MAG_FILES

pytestmark = pytest.mark.skipif(not MAG_FILES, reason="no real mag files under tests/data/local")

CRS = "EPSG:32616"

#: Each grid's value with the final MAG_TUNING (tuning.py records the spread and counts).
RECORDED = {
    "example1.dat": -0.25,
    "example2.dat": -0.17,
    "example3.dat": -0.28,
    "example4.dat": -0.29,
    "example5.dat": -0.34,
    "example6.dat": -0.26,
}

#: Per grid, the traverses with their own value, changing partway along, and with no
#: clear match, with the final MAG_TUNING.
NOTES = {
    "example1.dat": (4, 4, 0),
    "example2.dat": (9, 0, 0),
    "example3.dat": (8, 4, 1),
    "example4.dat": (5, 1, 0),
    "example5.dat": (10, 4, 0),
    "example6.dat": (9, 10, 0),
}


def mag_of(name, setup=None):
    (path,) = [p for p in MAG_FILES if p.name == name]
    grid = Grid("M", (0.0, 0.0), 0.0, 30.0, 30.0, CRS, 0.5, instrument="mag")
    return MagFile.open(path, "M", setup or MagSetup()), grid


def lines_of(name, setup=None):
    return traverse_lines(*mag_of(name, setup))


@cache
def measured(name):
    return measure_mag(lines_of(name))


def value_of(name, setup=None):
    (axis,) = measure_mag(lines_of(name, setup)).axes.values()
    return axis.destagger


def moved(line: MagLine, m: float) -> MagLine:
    """The traverse placed `m` back along its travel, so it needs `m` more destagger."""
    ruler = line.ruled
    return replace(line, ruled=replace(ruler, distance=ruler.distance - ruler.direction * m))


def slipped(line: MagLine, m: float) -> MagLine:
    """The traverse with its second half (by reading) placed `m` further along its travel,
    with a break at the join: it changes partway along by `m`."""
    half = line.ruled.distance.size // 2
    distance = line.ruled.distance.copy()
    distance[half:] += line.ruled.direction * m
    carries = line.ruled.carries.copy()
    carries[half - 1] = True
    return replace(line, ruled=replace(line.ruled, distance=distance, carries=carries))


def skewed(lines, per_traverse):
    """Each traverse moved `r * per_traverse` along the grid (not along its travel), r its
    rank in offset order: a baseline that is not square, as GPR's `lines_for(skew=)`."""
    ranked = sorted(lines, key=lambda ln: ln.ruled.offset)
    rank = {ln.key: r for r, ln in enumerate(ranked)}
    return [
        replace(
            ln, ruled=replace(ln.ruled, distance=ln.ruled.distance + rank[ln.key] * per_traverse)
        )
        for ln in lines
    ]


def grid_value(result):
    (axis,) = result.axes.values()
    return axis.destagger


#: The traverse moved (0-based): example1's traverse 54. See the module docstring.
K = 53


def measure_with_solver(lines):
    """`measure_mag`, and the per-line solver it used, to read traverses as it does."""
    solvers = []
    run = per_line._Solver.run

    def spy(self):
        solvers.append(self)
        return run(self)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(per_line._Solver, "run", spy)
        result = measure_mag(lines)
    (solver,) = solvers
    return result, solver


@cache
def residuals():
    """Each traverse of example1's residual before any move, as the solver reads it
    against its corrected neighbours (every traverse is measured, so the solver's
    numbering is the lines' order)."""
    result, solver = measure_with_solver(lines_of("example1.dat"))
    grid = grid_value(result)
    own = np.array(
        [
            ln.destagger - grid if ln.status is LineStatus.OWN else 0.0
            for ln in result.lines.values()
        ]
    )
    assert own.size == solver.dirs.size
    return [solver.residual(k, own) for k in range(own.size)]


def target(k, move):
    return grid_value(measured("example1.dat")) + move - residuals()[k]


def test_the_moved_traverses_keep_the_grid_value_unmoved():
    base, lines = measured("example1.dat"), lines_of("example1.dat")
    for j in (K - 1, K, K + 1, K + 2):
        assert base.lines[lines[j].key].status is LineStatus.GRID, j


@pytest.mark.parametrize("name", sorted(RECORDED))
def test_each_real_grid_measures_its_recorded_value(name):
    (axis,) = measured(name).axes.values()
    print(f"{name}: {axis.destagger:+.3f} +-{axis.spread_m:.3f}, {axis.lines_used} used")
    assert axis.destagger == pytest.approx(RECORDED[name], abs=0.03)
    assert -0.40 <= axis.destagger <= -0.10 and axis.spread_m <= 0.06


def test_example1_measures_minus_a_quarter_metre():
    assert grid_value(measured("example1.dat")) == pytest.approx(-0.25, abs=0.03)


@pytest.mark.parametrize("name", sorted(RECORDED))
def test_the_measured_value_lines_up_real_neighbours(name):
    mag, grid = mag_of(name)
    before = neighbour_lag(mag, grid, 0.0, signed=True)
    after = neighbour_lag(mag, grid, grid_value(measured(name)), signed=True)
    print(f"{name}: signed neighbour lag {before:+.4f} -> {after:+.4f}")
    assert before >= 0.3  # spike: 0.375 to 0.69
    assert abs(after) <= 0.125  # spike: -0.0625 to 0.125


def test_unrelated_traverses_have_no_clear_match():
    """example1's even traverses with example2's odd ones (spike: peak 0.034)."""
    one, two = lines_of("example1.dat"), lines_of("example2.dat")
    mixed = [a if r % 2 == 0 else b for r, (a, b) in enumerate(zip(one, two))]
    (axis,) = measure_mag(mixed).axes.values()
    assert axis.destagger is None and axis.reason == UNCLEAR


def test_orientation_does_not_change_the_value():  # Review Focus 1
    base = grid_value(measured("example1.dat"))
    for setup in (MagSetup(axis="x", far_y=True), MagSetup(far_x=True), MagSetup(far_y=True)):
        assert value_of("example1.dat", setup) == pytest.approx(base, abs=0.005), setup


def test_example3_is_measured_on_its_near_half():  # Review Focus 2
    (axis,) = measured("example3.dat").axes.values()
    assert axis.lines_used >= 52


@pytest.mark.parametrize("move", [0.30, -0.50])
def test_a_real_traverse_moved_gets_its_own_value(move):
    lines = lines_of("example1.dat")
    lines[K] = moved(lines[K], move)
    got = measure_mag(lines).lines[lines[K].key]
    assert got.status is LineStatus.OWN
    assert got.destagger == pytest.approx(target(K, move), abs=0.10)


def test_two_adjacent_moved_traverses_are_both_recovered():
    lines = lines_of("example1.dat")
    lines[K], lines[K + 1] = moved(lines[K], 0.30), moved(lines[K + 1], 0.30)
    result = measure_mag(lines)
    for j in (K, K + 1):
        got = result.lines[lines[j].key]
        assert got.status is LineStatus.OWN, j
        assert got.destagger == pytest.approx(target(j, 0.30), abs=0.10), j


def test_the_neighbours_of_a_moved_traverse_keep_their_status():
    lines = lines_of("example1.dat")
    lines[K] = moved(lines[K], 0.30)
    result, base = measure_mag(lines), measured("example1.dat")
    for j in (K - 1, K + 1):
        before, after = base.lines[lines[j].key], result.lines[lines[j].key]
        assert after.status is before.status, j
        assert after.destagger == pytest.approx(before.destagger, abs=0.05), j


@pytest.mark.parametrize("slip", [0.8, -0.8])
def test_a_traverse_that_changes_partway_along_is_named(slip):
    """A slip clearly beyond what real traverses' halves already disagree by (up to about
    0.6 m, `change_m` in tuning.py) is named. Smaller slips are not told apart from a
    walker's uneven pace, and keep the grid value with no note."""
    lines = lines_of("example1.dat")
    lines[K] = slipped(lines[K], slip)
    assert measure_mag(lines).lines[lines[K].key].status is LineStatus.CHANGES


def test_a_skew_creates_no_own_values():
    """As GPR's P9: the skew creates and removes no own value 0.20 m or more from the grid
    value, and moves the grid value by under 0.01 m."""
    base = measured("example1.dat")
    result = measure_mag(skewed(lines_of("example1.dat"), 0.02))
    assert grid_value(result) == pytest.approx(grid_value(base), abs=0.01)
    for key, before in base.lines.items():
        after = result.lines[key]
        if before.status is LineStatus.OWN and after.status is not LineStatus.OWN:
            assert abs(before.destagger - grid_value(base)) < 0.20, key
        elif after.status is LineStatus.OWN and before.status is not LineStatus.OWN:
            assert abs(after.destagger - grid_value(result)) < 0.20, key


def test_clipped_readings_are_kept():
    """example5's dipole reads about +-100 nT; clipping it at +-50 nT barely moves the value,
    so the readings are measured as they are."""
    lines = lines_of("example5.dat")
    clipped = [replace(ln, readings=np.clip(ln.readings, -50.0, 50.0)) for ln in lines]
    assert grid_value(measure_mag(clipped)) == pytest.approx(
        grid_value(measured("example5.dat")), abs=0.01
    )


def _counts(result):
    statuses = [r.status for r in result.lines.values()]
    return tuple(
        statuses.count(s) for s in (LineStatus.OWN, LineStatus.CHANGES, LineStatus.NO_MATCH)
    )


@pytest.mark.parametrize("name", sorted(RECORDED))
def test_the_per_traverse_notes_are_as_recorded(name):
    counts = _counts(measured(name))
    print(f"{name}: own, changes, no match = {counts}")
    assert counts == NOTES[name]
