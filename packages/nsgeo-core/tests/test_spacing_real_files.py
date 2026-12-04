"""The gap rule against the real GPS surveys (gitignored; skips when absent).

Assertions are trace numbers, steps and counts only: never a coordinate.
"""

from __future__ import annotations

import numpy as np
import pytest
from nsgeo.geometry.spacing import gap_steps, resample_even, sample_back, squeezed
from nsgeo.geometry.track import track_from_log
from nsgeo.io import dzg_for, read_dzg, read_header, trace_count

from tests.dzg_data import local_xy
from tests.real_data import GPS_LINES, GRID2_LINES


def _distance(dzt) -> np.ndarray:
    header = read_header(dzt)
    n = trace_count(dzt, header)
    dzg = dzg_for(dzt)
    assert dzg is not None, f"no DZG beside {dzt.name}"
    log = read_dzg(dzg, n)
    first = next(f for f in log.fixes if f.quality == 4)
    track = track_from_log(log, local_xy(first.lat, first.lon), "LOCAL")
    return track.distance_along(n, header)


def _named(lines, stem):
    (found,) = [p for p in lines if p.stem == stem]
    return found


def _long_steps(d, lo, hi, limit=0.03):
    """The steps from trace `lo` to trace `hi` longer than `limit` m: index -> metres."""
    steps = np.diff(d)
    return {i: float(steps[i]) for i in range(lo, hi) if steps[i] > limit}


@pytest.mark.skipif(not GPS_LINES, reason="no real GPS surveys")
def test_file016_carry_places_its_traces_by_the_wheel():
    d = _distance(_named(GPS_LINES, "FILE__016"))
    # The anchors either side of trace 354 are 354 and 363: nine traces cover 2 m of ground.
    long = _long_steps(d, 354, 363)
    assert list(long) == [362] and long[362] >= 1.5
    assert gap_steps(d)[362] and gap_steps(d).sum() == 1


@pytest.mark.skipif(not GPS_LINES, reason="no real GPS surveys")
def test_file028_both_carries():
    d = _distance(_named(GPS_LINES, "FILE__028"))
    g = gap_steps(d)
    first = _long_steps(d, 841, 856)
    assert sorted(first) == [841, 855] and all(v >= 0.9 for v in first.values())
    second = _long_steps(d, 1268, 1276)
    assert sorted(second) == [1269, 1270, 1275]
    assert second[1269] >= 1.5 and second[1275] >= 0.5
    assert np.flatnonzero(g).tolist() == [841, 855, 1269, 1270, 1275]
    assert not g[1359]  # 0.14 m: under the 0.5 m minimum


@pytest.mark.skipif(not GPS_LINES, reason="no real GPS surveys")
def test_a_stretch_under_half_a_metre_is_not_a_gap():
    d11 = _distance(_named(GPS_LINES, "FILE__011"))
    assert np.flatnonzero(gap_steps(d11)).tolist() == [653]  # not step 651: 0.23 m


@pytest.mark.skipif(not GPS_LINES, reason="no real GPS surveys")
def test_the_gps_lines_with_a_gap_count():
    with_gap = sum(bool(gap_steps(_distance(dzt)).any()) for dzt in GPS_LINES)
    assert with_gap == 8


@pytest.mark.skipif(not GRID2_LINES, reason="no grid2 survey")
def test_the_grid2_lines_with_a_gap_count():
    with_gap = sum(bool(gap_steps(_distance(dzt)).any()) for dzt in GRID2_LINES)
    assert with_gap == 7  # carries now make gap steps; 3 before they were placed by the wheel


@pytest.mark.skipif(not GPS_LINES, reason="no real GPS surveys")
def test_squeezed_stretches_on_the_real_lines():
    assert squeezed(_distance(_named(GPS_LINES, "FILE__011"))) == []
    s16 = squeezed(_distance(_named(GPS_LINES, "FILE__016")))
    assert len(s16) == 1 and s16[0][0] == 363 and s16[0][1] - s16[0][0] + 1 >= 50
    s28 = squeezed(_distance(_named(GPS_LINES, "FILE__028")))
    assert 856 in [a for a, _ in s28]


@pytest.mark.skipif(not GPS_LINES, reason="no real GPS surveys")
def test_file028_trace_1270_between_two_gaps_survives_the_resample():
    d = _distance(_named(GPS_LINES, "FILE__028"))
    g = gap_steps(d)
    assert g[1269] and g[1270]  # trace 1270 has a gap on both sides
    even, x0, step = resample_even(np.ones((2, d.size)), d)
    back = sample_back(even, x0, step, d)
    assert back[:, 1270] == pytest.approx(1.0)
