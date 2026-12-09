"""The real Grad601 files (gitignored; every test skips on CI). Files are keyed by name."""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.mag import MagFile, MagSetup
from nsgeo.mag.grad601 import mark_missing, missing_summary, read_grad601
from nsgeo.mag.map import DEFAULT_CELL_M, grid_map, mosaic
from nsgeo.slices import FinishSettings, bilinear_taps, sample

from tests.real_data import MAG_FILES

pytestmark = pytest.mark.skipif(not MAG_FILES, reason="no real mag files under tests/data/local")

MISSING = {
    "example1.dat": 0,
    "example2.dat": 0,
    "example3.dat": 7273,
    "example4.dat": 24,
    "example5.dat": 0,
    "example6.dat": 24,
}
KEPT_ZEROS = {
    "example1.dat": 9,
    "example2.dat": 15,
    "example3.dat": 5,
    "example4.dat": 10,
    "example5.dat": 3,
    "example6.dat": 7,
}


def raw_of(name):
    (path,) = [p for p in MAG_FILES if p.name == name]
    return read_grad601(path)


def test_real_grids_are_60_traverses_of_240_readings():
    for name in MISSING:
        assert raw_of(name).shape == (60, 240), name


def test_real_missing_data_counts():
    for name in MISSING:
        marked = mark_missing(raw_of(name))
        assert int(np.isnan(marked).sum()) == MISSING[name], name
        assert int((marked == 0.0).sum()) == KEPT_ZEROS[name], name


def test_real_missing_blocks_are_where_section_3_says():
    m4 = mark_missing(raw_of("example4.dat"))
    assert np.isnan(m4[[49, 51], 29:41]).all()
    m6 = mark_missing(raw_of("example6.dat"))
    assert np.isnan(m6[[33, 35], 20:32]).all()
    m3 = mark_missing(raw_of("example3.dat"))
    assert np.isnan(m3[:, -1]).all()


def test_real_missing_summaries():
    assert missing_summary(mark_missing(raw_of("example4.dat"))) == (
        "24 readings are missing data, on traverses 50 and 52."
    )
    assert missing_summary(mark_missing(raw_of("example6.dat"))) == (
        "24 readings are missing data, on traverses 34 and 36."
    )
    assert missing_summary(mark_missing(raw_of("example3.dat"))) == (
        "7273 readings are missing data, on traverses 1, 2, 3, 4, 5, 6 and 54 more."
    )


def test_real_points_fill_the_grid():
    grid = Grid("M", (0.0, 0.0), 0.0, 30.0, 30.0, "EPSG:32616", 0.5, instrument="mag")
    for name in MISSING:
        (path,) = [p for p in MAG_FILES if p.name == name]
        xy, values = MagFile.open(path, "M", MagSetup()).points(grid)
        assert xy.shape == (14400 - MISSING[name], 2), name
        assert values.shape == (14400 - MISSING[name],), name
        assert np.isfinite(values).all(), name
        assert xy.min() >= 0.0 and xy.max() <= 30.0, name


FINISH = FinishSettings("kriging", 0.375, 1.0)
CRS = "EPSG:32616"
LAYOUT = {
    "example5.dat": (0.0, 30.0),
    "example2.dat": (30.0, 30.0),
    "example3.dat": (60.0, 30.0),
    "example4.dat": (0.0, 60.0),
    "example1.dat": (30.0, 60.0),
    "example6.dat": (60.0, 0.0),
}


def _map_of(name, origin, setup=None):
    (path,) = [p for p in MAG_FILES if p.name == name]
    grid = Grid(name, origin, 0.0, 30.0, 30.0, CRS, 0.5, instrument="mag")
    setup = setup or MagSetup(axis="x", far_y=True, far_x=False)
    return grid_map(MagFile.open(path, name, setup), grid, DEFAULT_CELL_M, FINISH)


def test_a_real_grid_map_covers_its_grid():
    _, one = _map_of("example1.dat", (0.0, 0.0), MagSetup())
    _, three = _map_of("example3.dat", (0.0, 0.0), MagSetup())
    assert np.isfinite(one).mean() >= 0.98
    assert 0.45 <= np.isfinite(three).mean() <= 0.55
    # Traverses run along Y, so the missing far end of each is the grid's far half in Y.
    half = three.shape[0] // 2
    assert np.isfinite(three[:half]).mean() > 0.75
    assert np.isfinite(three[half:]).mean() < 0.25


def _six():
    maps = {name: _map_of(name, origin) for name, origin in LAYOUT.items()}
    lattice, out = mosaic(
        list(maps.values()), DEFAULT_CELL_M, CRS, max_pixels=10**7, max_covered=10**7
    )
    return maps, lattice, out


def test_the_six_real_grids_land_where_the_layout_puts_them():
    maps, lattice, out = _six()
    centres = lattice.pixel_centres()
    x, y = centres[:, 0], centres[:, 1]
    flat = out.ravel()
    assert np.isnan(flat[(x > 0) & (x < 60) & (y > 0) & (y < 30)]).all()
    for name, (ox, oy) in LAYOUT.items():
        frame, values = maps[name]
        inside = (x >= ox + 0.5) & (x <= ox + 29.5) & (y >= oy + 0.5) & (y <= oy + 29.5)
        want = sample(values, bilinear_taps(frame, centres[inside]))
        got = flat[inside]
        np.testing.assert_allclose(got, want, atol=1e-4, equal_nan=True, err_msg=name)


def test_real_neighbours_join_along_their_traverses():
    _, lattice, out = _six()
    col = lambda x: int(round((x - lattice.x0) / lattice.pixel))  # noqa: E731
    row = lambda y: int(round((lattice.y1 - y) / lattice.pixel))  # noqa: E731
    seams = {"ex4|ex1": (30.0, 60.0), "ex5|ex2": (30.0, 30.0), "ex2|ex3": (60.0, 30.0)}
    for label, (sx, oy) in seams.items():
        rows = slice(row(oy + 30.0), row(oy))
        left = out[rows, col(sx) - 1]
        right = out[rows, col(sx)]
        ok = np.isfinite(left) & np.isfinite(right)
        assert ok.sum() > 100, label
        r = float(np.corrcoef(left[ok], right[ok])[0, 1])
        assert r >= 0.8, f"{label}: r={r:.3f}"


def test_real_missing_blocks_are_blank_on_the_map():
    """Each 1.5 m run on two traverses leaves two 1.5 x 0.5 m blocks blank (mag plan B, Q13)."""
    for name in ("example4.dat", "example6.dat"):
        origin = LAYOUT[name]
        (path,) = [p for p in MAG_FILES if p.name == name]
        grid = Grid(name, origin, 0.0, 30.0, 30.0, CRS, 0.5, instrument="mag")
        mag = MagFile.open(path, name, MagSetup(axis="x", far_y=True, far_x=False))
        for cell, blank in ((0.125, 96), (0.25, 24), (0.5, 6)):
            _, out = grid_map(mag, grid, cell, FINISH)
            assert int(np.isnan(out).sum()) == blank, (name, cell)


def _median_neighbour_lag(shift):
    """The median |lag| (m), over neighbouring traverse pairs of example1, that best lines
    the two up: both placed along positions are put on a 0.0625 m axis and correlated."""
    (path,) = [p for p in MAG_FILES if p.name == "example1.dat"]
    grid = Grid("M", (0.0, 0.0), 0.0, 30.0, 30.0, CRS, 0.5, instrument="mag")
    mag = MagFile.open(path, "M", MagSetup())
    mag = dataclasses.replace(mag, shifts=(shift,) * mag.n_rows)
    readings = mag.readings()
    per_metre = mag.setup.readings_per_metre
    along, series = [], []
    for t in mag.traverses(grid):
        pos = t.placement.along(mag.n_readings, per_metre)
        row = t.walked(readings[t.row])
        order = np.argsort(pos)
        along.append(pos[order])
        series.append(row[order])
    step = 0.0625
    axis = np.arange(0.0, 30.0, step)
    lags = np.arange(-int(1.0 / step), int(1.0 / step) + 1)
    found = []
    for a, b in zip(range(len(series) - 1), range(1, len(series))):
        x = np.interp(axis, along[a], np.nan_to_num(series[a]))
        y = np.interp(axis, along[b], np.nan_to_num(series[b]))
        x, y = x - x.mean(), y - y.mean()
        best = max(
            lags,
            key=lambda k: np.corrcoef(
                x[max(0, k) : len(x) + min(0, k)], y[max(0, -k) : len(y) - max(0, k)]
            )[0, 1],
        )
        found.append(abs(best) * step)
    return float(np.median(found))


def test_a_quarter_metre_destagger_lines_up_real_neighbours():
    unshifted = _median_neighbour_lag(0.0)
    plus = _median_neighbour_lag(0.25)
    minus = _median_neighbour_lag(-0.25)
    lags = f"example1's median |lag|: 0 -> {unshifted}, +0.25 -> {plus}, -0.25 -> {minus}"
    assert unshifted >= 0.375, lags
    assert min(plus, minus) <= 0.125, lags


def _marked(name):
    return mark_missing(raw_of(name))


def test_real_zero_the_grid_centres_every_grid():
    from nsgeo.mag import MagReadings, ZeroGrid

    for name in MISSING:
        out = ZeroGrid().apply(MagReadings(_marked(name), MagSetup())).data
        assert abs(np.nanmedian(out)) < 1e-9, name
        assert int(np.isnan(out).sum()) == MISSING[name], name


def test_real_destripe_groups_are_row_mod_4():
    from nsgeo.mag import Destripe, MagReadings, sensor_direction_groups

    setup = MagSetup()
    np.testing.assert_array_equal(sensor_direction_groups(setup, 60), np.arange(60) % 4)
    data = _marked("example1.dat")
    out = Destripe().apply(MagReadings(data, setup)).data

    def spread(a):
        means = [np.nanmean(a[g::4]) for g in range(4)]
        return max(means) - min(means)

    assert spread(data) > 1.0
    assert spread(out) < 0.3
    for g in range(4):
        assert abs(np.nanmedian(out[g::4])) < 1e-9


def _despike(name, **params):
    from nsgeo.mag import Despike, MagReadings

    data = _marked(name)
    return data, Despike(**params).apply(MagReadings(data, MagSetup())).data


def test_real_despike_defaults_spare_every_clipped_peak():
    for name, row in (("example3.dat", 14), ("example6.dat", 32), ("example2.dat", 24)):
        data, out = _despike(name)
        pinned = int(np.nanargmax(np.abs(data[row])))
        lo, hi = max(0, pinned - 5), pinned + 6
        np.testing.assert_array_equal(out[row, lo:hi], data[row, lo:hi], err_msg=name)
    data, out = _despike("example5.dat")
    np.testing.assert_array_equal(out[48:52, 220:233], data[48:52, 220:233])
    replaced = 0
    for name in MISSING:
        data, out = _despike(name)
        np.testing.assert_array_equal(np.isnan(out), np.isnan(data), err_msg=name)
        replaced += int(((out != data) & ~np.isnan(data)).sum())
    assert 1 <= replaced <= 10


def test_real_iron_needs_a_low_threshold_and_costs_about_a_tenth_of_the_grid():
    """At the default threshold no window up to 6 m removes example5's dipole (its
    flanks inflate the MAD). It goes only at a wide window with a low threshold, and
    that replaces about a tenth of the grid's other readings too (pinned: 1554 of
    14400 outside the dipole)."""
    data, out = _despike("example5.dat", window_m=4.0, threshold=1.5)
    assert (np.abs(data[48:52, 220:233]) >= 99).sum() == 25
    assert not (np.abs(out[48:52, 220:233]) >= 99).any()
    changed = (out != data) & ~np.isnan(data)
    changed[48:52, 220:233] = False
    assert int(changed.sum()) == 1554


@pytest.mark.xfail(strict=True, reason="spec 10: the default threshold never removes the dipole")
def test_real_default_threshold_does_not_remove_example5s_dipole_at_any_window():
    for window_m in (2.0, 3.0, 4.0, 6.0):
        _, out = _despike("example5.dat", window_m=window_m)
        assert not (np.abs(out[48:52, 220:233]) >= 99).any(), window_m
